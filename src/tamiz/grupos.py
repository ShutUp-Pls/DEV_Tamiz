"""Grupos editados a mano: nombres, altas, traslados entre ellos y limpieza.

El análisis numera los grupos de nuevo cada vez. En cuanto alguien toca uno, se registra
con sus miembros y deja de depender de eso: conserva número, nombre y contenido.

Mover o quitar un archivo no recalcula nada. Lo que cada archivo mide por sí solo no cambia, y lo que
depende del grupo (pistas, cifras que destacan, nota) se congela como estaba hasta que se
pide actualizarlo. Medir unos frente a otros a los que nunca estuvieron juntos sí exige volver a mirar
los archivos: de eso se encarga `reevaluacion`.

Un grupo puede tener videos, imágenes o las dos cosas, y es donde los archivos se miden unos frente a
otros. Hay otras dos clases de sitio, que ni se crean ni se quitan:

- Una caja solo guarda. De cada archivo se dice lo que es él, nunca cómo queda frente a los demás. A la
  de videos y a la de imágenes llega solo lo que no es de ningún grupo; a la mixta, lo que alguien lleve.
- En una sala se hace algo con lo que entra, y cada una tiene sus reglas y su vista. La única que hay es
  la de compilados, que se rige por `compilados`.

Una carpeta es un grupo más, con otros dentro. Lo que se diga de ella solo cuenta con los archivos de su
raíz: de quién está dentro de quién se encarga `carpetas`.

Que alguien esté solo no se guarda: se deduce cada vez, y se le ve en su caja. Si aparece una copia suya,
o se restaura la que había, vuelve a tener grupo sin que nadie lo mueva.
"""

from __future__ import annotations

import itertools
import json
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import asdict, astuple, dataclass
from hashlib import sha256

from tamiz import calidad, compilados, papelera
from tamiz.alineacion import Relacion
from tamiz.almacen import (
    CAJA_DE_IMAGENES,
    CAJA_DE_VIDEOS,
    CAJA_MIXTA,
    COMPILADOS,
    Almacen,
    Edicion,
    Ficha,
)
from tamiz.calidad import Medicion
from tamiz.comparativa import DE_LA_COMPARACION, Cifra, comparar
from tamiz.compilados import COMPILADO
from tamiz.configuracion import Calidad, Configuracion
from tamiz.errores import ErrorOperacion
from tamiz.medios import IMAGEN, VIDEO
from tamiz.pistas import Pista, Tramo, ordenar_pistas, situar_imagenes

LARGO_MAXIMO = 80
REGLAS = 2
"""Se sube al cambiar cómo se puntúa: así los grupos ya evaluados se vuelven a evaluar."""
RETIRADO_DEL_SELLO = (0.95, 0.10, 0.85)
"""Con qué se sugería antes qué conservar. Ya no se usa, pero sin ello todos los grupos parecerían
pendientes, y volver a medirlos daría lo mismo."""
MIXTO = "mixto"
GRUPO, CAJA, SALA = "grupo", "caja", "sala"


@dataclass(frozen=True)
class Sitio:
    """Una caja o una sala."""

    clase: str
    nombre: str
    tipo: str
    admite: str | None = None
    """De qué tipo deben ser sus archivos, si no vale cualquiera."""


PERMANENTES = {
    CAJA_DE_VIDEOS: Sitio(CAJA, "Caja de videos", VIDEO, VIDEO),
    CAJA_DE_IMAGENES: Sitio(CAJA, "Caja de imágenes", IMAGEN, IMAGEN),
    CAJA_MIXTA: Sitio(CAJA, "Caja mixta", MIXTO),
    COMPILADOS: Sitio(SALA, "Compilados", COMPILADO, VIDEO),
}


@dataclass
class Limpieza:
    movidos: int
    octetos: int
    quedan: int


@dataclass
class Grupo:
    """Un grupo, o una caja o una sala, que se guardan igual que él."""

    numero: int
    fichas: list[Ficha]
    edicion: Edicion | None = None
    ausentes: int = 0
    fijado: bool = False
    carpeta: bool = False
    padre: int | None = None
    """La carpeta en la que está."""
    lugar: int | None = None
    """Su sitio en la lista, si alguien la ha ordenado a mano."""

    @property
    def permanente(self) -> bool:
        """¿Existe siempre? Entonces ni se crea, ni se quita, ni va en una carpeta."""
        return self.numero in PERMANENTES

    @property
    def clase(self) -> str:
        return PERMANENTES[self.numero].clase if self.permanente else GRUPO

    @property
    def admite(self) -> str | None:
        return PERMANENTES[self.numero].admite if self.permanente else None

    @property
    def nombre_de_serie(self) -> str:
        if self.permanente:
            return PERMANENTES[self.numero].nombre
        return f"{'Carpeta' if self.carpeta else 'Grupo'} {self.numero}"

    @property
    def nombre(self) -> str:
        return (self.edicion and self.edicion.nombre) or self.nombre_de_serie

    @property
    def tipo(self) -> str | None:
        """La categoría: la de sus archivos, o la suya si es una caja o una sala."""
        if self.permanente:
            return PERMANENTES[self.numero].tipo
        tipos = {f.archivo.tipo for f in self.fichas}
        return MIXTO if len(tipos) > 1 else next(iter(tipos), None)

    @property
    def de_compilados(self) -> bool:
        return self.numero == COMPILADOS

    @property
    def es_caja(self) -> bool:
        return self.clase == CAJA

    @property
    def compite(self) -> bool:
        """¿Se comparan sus archivos entre sí?"""
        return self.clase == GRUPO

    @property
    def desactualizado(self) -> bool:
        return bool(self.fichas and self.compite and self.edicion and self.edicion.desactualizado)

    @property
    def a_la_vista(self) -> bool:
        return self.permanente or self.edicion is not None or bool(self.fichas)

    def comprobar_admision(self, tipos: Iterable[str]) -> None:
        if self.admite and set(tipos) - {self.admite}:
            cuales = "videos" if self.admite == VIDEO else "imágenes"
            raise ErrorOperacion(f"«{self.nombre}» solo admite {cuales}.")


def todos(almacen: Almacen) -> dict[int, Grupo]:
    ediciones, fijados = almacen.ediciones(), almacen.fijados()
    grupos = {
        n: Grupo(n, [], ediciones.get(n), fijado=n in fijados) for n in {*PERMANENTES, *ediciones}
    }
    fichas = almacen.fichas()
    compilados.completar(almacen, fichas)
    presentes = Counter(f.grupo for f in fichas if f.presente)
    for ficha in fichas:
        grupo = grupos.setdefault(ficha.grupo, Grupo(ficha.grupo, []))
        if not ficha.presente:
            grupo.ausentes += 1
        elif presentes[ficha.grupo] > 1 or grupo.edicion or grupo.permanente:
            grupo.fichas.append(ficha)
        else:
            grupos[_guardar_en_su_caja(ficha)].fichas.append(ficha)
    carpetas, padres, lugares = almacen.carpetas(), almacen.padres(), almacen.lugares()
    for numero, grupo in grupos.items():
        grupo.carpeta, grupo.lugar = numero in carpetas, lugares.get(numero)
        grupo.padre = padres.get(numero) if padres.get(numero) in carpetas else None
        if grupo.es_caja:
            grupo.fichas.sort(key=lambda f: f.archivo.ruta)
    return dict(sorted(grupos.items()))


def _guardar_en_su_caja(ficha: Ficha) -> int:
    ficha.grupo = CAJA_DE_VIDEOS if ficha.archivo.tipo == VIDEO else CAJA_DE_IMAGENES
    return ficha.grupo


def obtener(almacen: Almacen, numero: int) -> Grupo:
    grupo = todos(almacen).get(numero)
    if grupo is None:
        raise ErrorOperacion(f"El grupo {numero} no existe.")
    return grupo


def crear(almacen: Almacen) -> int:
    """Sigue la serie de los grupos a la vista, no la de todos los archivos sin copias."""
    grupos = todos(almacen)
    citados = almacen.numeros_en_historial()
    numero = max(0, *(n for n, g in grupos.items() if g.a_la_vista)) + 1
    while numero in citados:
        numero += 1
    if numero in grupos:
        almacen.renumerar_grupo(numero, numero_libre(almacen, {numero}))
    almacen.borrar_edicion(numero)  # Pudo quedar algo de otro que tuvo antes ese número.
    almacen.guardar_edicion(Edicion(numero))
    return numero


def numero_libre(almacen: Almacen, ocupados: Collection[int] = ()) -> int:
    """Por encima de todos los que se usan o se podrían volver a usar al deshacer algo."""
    usados = {*almacen.puestos().values(), *almacen.ediciones(), *almacen.numeros_en_historial()}
    return max(0, *usados, *ocupados) + 1


def renombrar(almacen: Almacen, numero: int, nombre: str) -> None:
    """Sin nombre vuelve al de serie."""
    grupo = obtener(almacen, numero)
    edicion = registrar(almacen, grupo)
    nombre = " ".join(nombre.split())[:LARGO_MAXIMO]
    edicion.nombre = nombre if nombre != grupo.nombre_de_serie else ""
    almacen.guardar_edicion(edicion)


def fijar(almacen: Almacen, numero: int, fijado: bool) -> None:
    """Fijado conserva su número en los análisis siguientes: si no, al volver señalaría a otro."""
    grupo = obtener(almacen, numero)
    if fijado and not grupo.permanente:
        registrar(almacen, grupo)
    almacen.fijar(numero, fijado)


def eliminar(almacen: Almacen, numero: int) -> None:
    grupo = obtener(almacen, numero)
    if grupo.fichas or grupo.permanente:
        raise ErrorOperacion("Solo se puede quitar un grupo vacío que hayas creado tú.")
    if any(g.padre == numero for g in todos(almacen).values()):
        raise ErrorOperacion(f"«{grupo.nombre}» tiene grupos dentro: sácalos antes.")
    almacen.borrar_edicion(numero)


def mover(almacen: Almacen, archivo: int, destino: int | None) -> int:
    return mover_varios(almacen, [archivo], destino)


def mover_varios(
    almacen: Almacen, archivos: Collection[int], destino: int | None, fuera: Collection[int] = (),
) -> int:
    """Traslada los archivos, a un grupo nuevo si no hay destino. Los grupos quedan desactualizados.

    O van todos o no va ninguno: se comprueba antes de tocar nada. Llevar un video a Compilados, o
    sacarlo, corrige lo que el análisis no supo ver. `fuera` son los que no se estaban comparando.
    """
    pedidos = set(archivos)
    traslados = [
        (g, f) for g in todos(almacen).values() for f in g.fichas if f.archivo.id in pedidos
    ]
    if not pedidos or len(traslados) != len(pedidos):
        raise ErrorOperacion("El archivo no está en ningún grupo.")
    if destino is not None:
        obtener(almacen, destino).comprobar_admision(f.archivo.tipo for _, f in traslados)
    traslados = [(g, f) for g, f in traslados if g.numero != destino]
    if not traslados:
        return destino
    for origen in {g.numero: g for g, _ in traslados}.values():
        if origen.compite:
            congelar(almacen, origen, fuera)
    receptor = _preparar_receptor(almacen, destino, fuera)
    for _, ficha in traslados:
        almacen.trasladar(ficha.archivo.id, receptor.numero)
    return receptor.numero


def agregar(
    almacen: Almacen, archivo: int, destino: int | None, motivo: str, medicion: Medicion,
    relaciones: Collection[Relacion],
) -> int:
    """Mete en un grupo un archivo que acaba de crearse. Sin destino, en uno nuevo."""
    receptor = _preparar_receptor(almacen, destino)
    almacen.agregar(archivo, receptor.numero, motivo, medicion, relaciones)
    return receptor.numero


def _preparar_receptor(almacen: Almacen, destino: int | None, fuera: Collection[int] = ()) -> Grupo:
    receptor = obtener(almacen, crear(almacen) if destino is None else destino)
    if receptor.compite:
        congelar(almacen, receptor, fuera)
    return receptor


def limpiar(
    almacen: Almacen, numero: int, elegidos: Collection[int], vaciar: bool = False,
    fuera: Collection[int] = (),
) -> Limpieza:
    """Manda a la papelera los elegidos del grupo. O van todos o no va ninguno.

    Si alguno ya no está en él, es que algo cambió mientras tanto y no se toca nada. Sin `vaciar` tampoco
    se pierde contenido: ni la última copia ni un compilado con partes que no tiene nadie más.
    """
    grupo = obtener(almacen, numero)
    if grupo.es_caja:
        raise ErrorOperacion("De una caja no se elimina nada: lleva antes los archivos a un grupo.")
    pedidos = set(elegidos)
    if not pedidos:
        raise ErrorOperacion("No hay nada seleccionado en este grupo.")
    tirados = [f for f in grupo.fichas if f.archivo.id in pedidos]
    if len(tirados) != len(pedidos):
        raise ErrorOperacion("El grupo ha cambiado mientras tanto. Recarga la página y revísalo.")
    quedan = [f for f in grupo.fichas if f.archivo.id not in pedidos]
    if grupo.de_compilados and not vaciar:
        a_salvo = {f.archivo.contenido for f in quedan}
        for ficha in tirados:
            if ficha.falta and ficha.archivo.contenido not in a_salvo:
                raise ErrorOperacion(
                    f"{ficha.archivo.ruta} tiene {ficha.falta:.1f} s que no están en ningún otro "
                    "archivo."
                )
    if not quedan and not vaciar and grupo.compite:
        raise ErrorOperacion("El grupo se quedaría sin ningún archivo.")
    papelera.comprobar_vigencia(almacen, tirados)
    if grupo.compite and len(quedan) == 1 and not grupo.desactualizado:
        # Un grupo es un contenido, y ahora es ese archivo: no queda nada que comparar.
        registrar(almacen, grupo)
        almacen.romper_sello(numero)
    elif grupo.compite and (grupo.edicion or quedan):
        congelar(almacen, grupo, fuera)
    papelera.llevar(almacen, tirados)
    return Limpieza(len(tirados), sum(f.archivo.tamano for f in tirados), len(quedan))


def actualizar(almacen: Almacen, numero: int, ajustes: Calidad) -> None:
    """Rehace lo que depende del grupo con lo ya medido, sin volver a abrir ningún archivo."""
    grupo = obtener(almacen, numero)
    if not grupo.compite:
        return
    edicion = registrar(almacen, grupo)
    calidad.puntuar([f.medicion for f in grupo.fichas if f.medicion.pixeles], ajustes)
    titular = max(grupo.fichas, key=_para_portada, default=None)
    for ficha in grupo.fichas:
        ficha.representante = ficha is titular
    almacen.guardar_medidas(grupo.fichas)
    edicion.desactualizado, edicion.congelado = False, None
    almacen.guardar_edicion(edicion)


def _para_portada(ficha: Ficha) -> tuple[bool, float]:
    """Un video enseña más que cualquiera de sus fotogramas, y uno entero, más que un trozo."""
    duracion = max(ficha.archivo.metadatos.duracion, 0.1)
    return ficha.archivo.tipo == VIDEO, ficha.medicion.puntaje * duracion**0.5


def actualizar_todos(almacen: Almacen, ajustes: Calidad) -> int:
    """Pone al día los desactualizados. Devuelve cuántos."""
    numeros = [g.numero for g in todos(almacen).values() if g.desactualizado]
    for numero in numeros:
        actualizar(almacen, numero, ajustes)
    return len(numeros)


def sello(contenidos: Iterable[str], ajustes: Configuracion) -> str:
    """Resume de qué dependen las medidas de un grupo: si no cambia, evaluarlo daría lo mismo."""
    datos = (REGLAS, sorted(contenidos), astuple(ajustes.calidad), RETIRADO_DEL_SELLO)
    return sha256(repr(datos).encode()).hexdigest()


def sello_de(grupo: Grupo, ajustes: Configuracion) -> str:
    return sello((f.archivo.contenido for f in grupo.fichas), ajustes)


def asentar(
    almacen: Almacen, grupo: Grupo, relaciones: Iterable[Relacion], ajustes: Configuracion
) -> None:
    """Guarda lo que se acaba de evaluar del grupo, que queda al día."""
    almacen.agregar_relaciones(relaciones)
    almacen.guardar_medidas(grupo.fichas)
    if grupo.edicion:
        grupo.edicion.desactualizado, grupo.edicion.congelado = False, None
        almacen.guardar_edicion(grupo.edicion)
    almacen.sellar([(grupo.numero, sello_de(grupo, ajustes))])


def trazar(almacen: Almacen, grupo: Grupo, fuera: Collection[int] = ()) -> list[dict]:
    """Lo que depende del grupo: las cifras de cada archivo y, si hay algún video, sus pistas.

    Los de `fuera` no se comparan. Si está desactualizado, es lo congelado, que ya los tuvo en cuenta.
    """
    fichas = {f.archivo.id: f for f in grupo.fichas}
    if grupo.es_caja:
        return [_a_solas(f) for f in grupo.fichas]
    if grupo.de_compilados:
        return [_sin_comparar(f) for f in grupo.fichas]
    if grupo.desactualizado and grupo.edicion and grupo.edicion.congelado is not None:
        previas = [p for p in json.loads(grupo.edicion.congelado) if p["id"] in fichas]
        for extremo in (e for p in previas for c in p["cifras"] for e in c.get("rango", [])):
            # El que la tenía puede haberse ido, y antes no se guardaba quién era.
            extremo[2:] = [extremo[2] if len(extremo) > 2 and extremo[2] in fichas else None]
        llegados = fichas.keys() - {p["id"] for p in previas}
        trazado = [_completar(p, fichas[p["id"]]) for p in previas] + [
            _sin_comparar(f) for n, f in fichas.items() if n in llegados
        ]
        # A un grupo de imágenes le puede haber llegado un video, y entonces todas llevan pista.
        return trazado if grupo.tipo == IMAGEN else [_sin_colocar() | p for p in trazado]
    duraciones = {
        n: max(f.archivo.metadatos.duracion, 0.1)
        for n, f in fichas.items() if f.archivo.tipo == VIDEO
    }
    if not duraciones:
        return [_a_dict(n, cifras) for n, cifras in comparar(grupo.fichas, fuera=fuera).items()]
    relaciones = [r for r in almacen.relaciones() if r.a in fichas and r.b in fichas]
    pistas = ordenar_pistas(duraciones, relaciones)
    cifras = comparar(grupo.fichas, pistas, fuera, relaciones)
    pistas += situar_imagenes(fichas.keys() - duraciones.keys(), pistas, relaciones)
    return [_a_dict(p.archivo, cifras[p.archivo], p) for p in pistas]


def respetar(almacen: Almacen, filas: Sequence[tuple]) -> list[tuple]:
    """Aplica los grupos editados al resultado de un análisis, cuyas filas son (id, grupo, …).

    Lo nuevo que se parezca a un grupo editado entra en él; el resto se numera alrededor. Las cajas y
    las salas no atraen a nadie: lo que hay dentro no tiene por qué parecerse.
    """
    ediciones, fijos = almacen.ediciones(), almacen.miembros()
    ocupados = ediciones.keys() | almacen.numeros_en_historial()
    if not ocupados and not fijos:
        return list(filas)
    libres = (n for n in itertools.count(1) if n not in ocupados)
    reunidas: dict[int, list[tuple]] = defaultdict(list)
    for fila in filas:
        reunidas[fila[1]].append(fila)
    resultado = []
    for grupo in reunidas.values():
        editados = Counter(fijos[f[0]] for f in grupo if fijos.get(f[0], 0) > 0)
        if editados:
            comun = editados.most_common(1)[0][0]
        else:
            comun = COMPILADOS if grupo[0][1] == COMPILADOS else next(libres)
        resultado += [(f[0], fijos.get(f[0], comun), *f[2:]) for f in grupo]
    return resultado


def actualizar_editados(almacen: Almacen, ajustes: Calidad) -> None:
    for numero in almacen.ediciones():
        actualizar(almacen, numero, ajustes)


def registrar(almacen: Almacen, grupo: Grupo) -> Edicion:
    """Desde ahora conserva su número y sus miembros, aunque se vuelva a analizar."""
    edicion = grupo.edicion or Edicion(grupo.numero)
    almacen.guardar_edicion(edicion)
    if not grupo.permanente:
        almacen.fijar_miembros(grupo.numero, [f.archivo.id for f in grupo.fichas])
    return edicion


def congelar(almacen: Almacen, grupo: Grupo, fuera: Collection[int] = ()) -> None:
    """Va a cambiar: hasta que se ponga al día, se sigue enseñando lo que decía."""
    edicion = registrar(almacen, grupo)
    if not grupo.desactualizado:
        edicion.congelado = json.dumps(trazar(almacen, grupo, fuera))
    edicion.desactualizado = True
    almacen.guardar_edicion(edicion)
    almacen.romper_sello(grupo.numero)


def _a_dict(archivo: int, cifras: Sequence[Cifra], pista: Pista | None = None) -> dict:
    propio = {"id": archivo, "cifras": [asdict(c) for c in cifras]}
    if pista is None:
        return propio
    return propio | {
        "espejo": pista.espejo, "alineada": pista.alineada,
        "tramos": [asdict(x) for x in pista.tramos], "coincide": pista.coincide,
    }


def _sin_colocar() -> dict:
    """La pista de una imagen de la que no se sabe a qué instante corresponde."""
    suelta = _a_dict(0, [], Pista(0, [Tramo(0.0, 0.0, 0.0, 0.0)], alineada=False))
    return {k: v for k, v in suelta.items() if k not in ("id", "cifras")}


def _sin_comparar(ficha: Ficha) -> dict:
    n = ficha.archivo.id
    if ficha.archivo.tipo != VIDEO:
        return _a_dict(n, comparar([ficha])[n])
    duracion = max(ficha.archivo.metadatos.duracion, 0.1)
    pista = Pista(n, [Tramo(0.0, duracion, 0.0, duracion)], alineada=False)
    return _a_dict(n, comparar([ficha], [pista])[n], pista)


def _a_solas(ficha: Ficha) -> dict:
    """En una caja: solo lo que el archivo es por sí mismo."""
    propio = _sin_comparar(ficha)
    return propio | {"cifras": [c for c in propio["cifras"] if c["clave"] not in DE_LA_COMPARACION]}


def _completar(previa: dict, ficha: Ficha) -> dict:
    """Las versiones anteriores solo congelaban las cuatro primeras cifras, y sin clave."""
    if all("clave" in c for c in previa["cifras"]):
        return previa
    cifras = _sin_comparar(ficha)["cifras"]
    for cifra, congelada in zip(cifras, previa["cifras"], strict=False):
        cifra |= congelada
    return previa | {"cifras": cifras}
