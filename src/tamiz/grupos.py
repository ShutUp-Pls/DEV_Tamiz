"""Grupos editados a mano: nombres, altas, traslados entre ellos y limpieza.

El análisis numera los grupos de nuevo cada vez. En cuanto alguien toca uno, se registra
con sus miembros y deja de depender de eso: conserva número, nombre y contenido.

Mover o quitar un archivo no recalcula nada. Lo que cada archivo mide por sí solo no cambia, y lo que
depende del grupo (pistas, cifras que destacan, nota) se congela como estaba hasta que se
pide actualizarlo. Las razones para conservar cada uno sí exigen volver a mirar los archivos: de
eso se encarga `reevaluacion`.

Un grupo puede tener videos, imágenes o las dos cosas. Tres existen siempre y son la excepción. En dos
esperan los videos y las imágenes que no son de ningún grupo, sin que compitan: solo se ve lo que mide
cada uno. En el tercero caen los compilados, que se rigen por `compilados`: ningún otro grupo sabe de
ellos.

Una carpeta es un grupo más, con otros dentro. Lo que se diga de ella solo cuenta con los archivos de su
raíz: de quién está dentro de quién se encarga `carpetas`.

Quien está solo no se guarda como en espera: se deduce cada vez. Si aparece una copia suya, o se
restaura la que había, vuelve a tener grupo sin que nadie lo mueva.
"""

from __future__ import annotations

import itertools
import json
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import asdict, astuple, dataclass
from hashlib import sha256

from tamiz import calidad, compilados, operaciones
from tamiz.alineacion import Relacion
from tamiz.almacen import (
    COMPILADOS,
    IMAGENES_EN_ESPERA,
    VIDEOS_EN_ESPERA,
    Almacen,
    Edicion,
    Ficha,
)
from tamiz.calidad import Medicion
from tamiz.comparativa import Cifra, comparar
from tamiz.compilados import COMPILADO
from tamiz.configuracion import Calidad, Configuracion, Decision
from tamiz.decision import CONSERVAR, SIN_COPIAS, tramos_de
from tamiz.errores import ErrorOperacion
from tamiz.medios import IMAGEN, VIDEO
from tamiz.pistas import Pista, Tramo, ordenar_pistas, situar_imagenes

LARGO_MAXIMO = 80
COBERTURA_SIN_ANALISIS = 0.9
REGLAS = 2
"""Se sube al cambiar cómo se puntúa o se decide: así los grupos ya evaluados se vuelven a evaluar."""
POR_DEFECTO = {
    VIDEOS_EN_ESPERA: ("Videos en espera", VIDEO),
    IMAGENES_EN_ESPERA: ("Imágenes en espera", IMAGEN),
    COMPILADOS: ("Compilados", COMPILADO),
}
MIXTO = "mixto"
ADMITEN = {VIDEOS_EN_ESPERA: VIDEO, IMAGENES_EN_ESPERA: IMAGEN, COMPILADOS: VIDEO}
"""De qué tipo son los archivos de los grupos que no los admiten todos."""


@dataclass
class Limpieza:
    movidos: int
    octetos: int
    quedan: int


@dataclass
class Grupo:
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
    def por_defecto(self) -> bool:
        return self.numero in POR_DEFECTO

    @property
    def nombre_de_serie(self) -> str:
        if self.por_defecto:
            return POR_DEFECTO[self.numero][0]
        return f"{'Carpeta' if self.carpeta else 'Grupo'} {self.numero}"

    @property
    def nombre(self) -> str:
        return (self.edicion and self.edicion.nombre) or self.nombre_de_serie

    @property
    def tipo(self) -> str | None:
        """La categoría: la de sus archivos, o la suya si es de los que existen siempre."""
        if self.por_defecto:
            return POR_DEFECTO[self.numero][1]
        tipos = {f.archivo.tipo for f in self.fichas}
        return MIXTO if len(tipos) > 1 else next(iter(tipos), None)

    @property
    def de_compilados(self) -> bool:
        return self.numero == COMPILADOS

    @property
    def en_espera(self) -> bool:
        return self.por_defecto and not self.de_compilados

    @property
    def compite(self) -> bool:
        """¿Se comparan sus archivos entre sí para quedarse con los mejores?"""
        return not self.por_defecto

    @property
    def desactualizado(self) -> bool:
        return bool(self.fichas and self.compite and self.edicion and self.edicion.desactualizado)

    @property
    def sobrantes(self) -> list[Ficha]:
        """Lo que se puede descartar según la sugerencia."""
        return [] if self.en_espera else [f for f in self.fichas if not f.conviene]

    @property
    def a_la_vista(self) -> bool:
        return self.por_defecto or self.edicion is not None or bool(self.fichas)

    def comprobar_admision(self, tipos: Iterable[str]) -> None:
        admitido = ADMITEN.get(self.numero)
        if admitido and set(tipos) - {admitido}:
            cuales = "videos" if admitido == VIDEO else "imágenes"
            raise ErrorOperacion(f"«{self.nombre}» solo admite {cuales}.")


def todos(almacen: Almacen) -> dict[int, Grupo]:
    ediciones, fijados = almacen.ediciones(), almacen.fijados()
    grupos = {
        n: Grupo(n, [], ediciones.get(n), fijado=n in fijados) for n in {*POR_DEFECTO, *ediciones}
    }
    fichas = almacen.fichas()
    compilados.completar(almacen, fichas)
    presentes = Counter(f.grupo for f in fichas if f.presente)
    for ficha in fichas:
        grupo = grupos.setdefault(ficha.grupo, Grupo(ficha.grupo, []))
        if not ficha.presente:
            grupo.ausentes += 1
        elif presentes[ficha.grupo] > 1 or grupo.edicion or grupo.por_defecto or ficha.descartado:
            grupo.fichas.append(ficha)
        else:
            grupos[_poner_en_espera(ficha)].fichas.append(ficha)
    carpetas, padres, lugares = almacen.carpetas(), almacen.padres(), almacen.lugares()
    for numero, grupo in grupos.items():
        grupo.carpeta, grupo.lugar = numero in carpetas, lugares.get(numero)
        grupo.padre = padres.get(numero) if padres.get(numero) in carpetas else None
        if len(grupo.fichas) == 1 and grupo.ausentes and grupo.compite and not grupo.desactualizado:
            _sin_compania(grupo.fichas[0])
    for n in (VIDEOS_EN_ESPERA, IMAGENES_EN_ESPERA):
        grupos[n].fichas.sort(key=lambda f: f.archivo.ruta)
    return dict(sorted(grupos.items()))


def _poner_en_espera(ficha: Ficha) -> int:
    ficha.grupo = VIDEOS_EN_ESPERA if ficha.archivo.tipo == VIDEO else IMAGENES_EN_ESPERA
    _sin_compania(ficha)
    return ficha.grupo


def _sin_compania(ficha: Ficha) -> None:
    """Lo que se dijo de él hablaba de unas copias que ya no están. No se guarda, por si vuelven."""
    ficha.sugerencia, ficha.motivo, ficha.representante = CONSERVAR, SIN_COPIAS, True


def obtener(almacen: Almacen, numero: int) -> Grupo:
    grupo = todos(almacen).get(numero)
    if grupo is None:
        raise ErrorOperacion(f"El grupo {numero} no existe.")
    return grupo


def crear(almacen: Almacen) -> int:
    """Sigue la serie de los grupos a la vista, no la de todos los archivos sin copias."""
    grupos = todos(almacen)
    numero = max(0, *(n for n, g in grupos.items() if g.a_la_vista)) + 1
    if numero in grupos:
        almacen.renumerar_grupo(numero, max(grupos) + 1)
    almacen.borrar_edicion(numero)  # Pudo quedar algo de otro que tuvo antes ese número.
    almacen.guardar_edicion(Edicion(numero))
    return numero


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
    if fijado and not grupo.por_defecto:
        registrar(almacen, grupo)
    almacen.fijar(numero, fijado)


def eliminar(almacen: Almacen, numero: int) -> None:
    grupo = obtener(almacen, numero)
    if grupo.fichas or grupo.por_defecto:
        raise ErrorOperacion("Solo se puede quitar un grupo vacío que hayas creado tú.")
    if any(g.padre == numero for g in todos(almacen).values()):
        raise ErrorOperacion(f"«{grupo.nombre}» tiene grupos dentro: sácalos antes.")
    almacen.borrar_edicion(numero)


def mover(almacen: Almacen, archivo: int, destino: int | None) -> int:
    return mover_varios(almacen, [archivo], destino)


def mover_varios(almacen: Almacen, archivos: Collection[int], destino: int | None) -> int:
    """Traslada los archivos, a un grupo nuevo si no hay destino. Los grupos quedan desactualizados.

    O van todos o no va ninguno: se comprueba antes de tocar nada. Llevar un video a Compilados, o
    sacarlo, corrige lo que el análisis no supo ver.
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
            _congelar(almacen, origen)
    receptor = _preparar_receptor(almacen, destino)
    for origen, ficha in traslados:
        _trasladar(almacen, origen, ficha, receptor)
    return receptor.numero


def agregar(
    almacen: Almacen, archivo: int, destino: int | None, motivo: str, medicion: Medicion,
    relaciones: Collection[Relacion],
) -> int:
    """Mete en un grupo un archivo que acaba de crearse. Sin destino, en uno nuevo."""
    receptor = _preparar_receptor(almacen, destino)
    almacen.agregar(archivo, receptor.numero, motivo, medicion, relaciones)
    return receptor.numero


def _preparar_receptor(almacen: Almacen, destino: int | None) -> Grupo:
    receptor = obtener(almacen, crear(almacen) if destino is None else destino)
    if receptor.compite:
        _congelar(almacen, receptor)
    return receptor


def _trasladar(almacen: Almacen, origen: Grupo, ficha: Ficha, receptor: Grupo) -> None:
    if origen.de_compilados or (origen.en_espera and ficha.motivo == SIN_COPIAS):
        motivo = f"estaba en {origen.nombre}"
    else:
        # El motivo hablaba de sus antiguos compañeros.
        motivo = ficha.motivo if " (en " in ficha.motivo else f"{ficha.motivo} (en {origen.nombre})"
    if receptor.por_defecto or origen.de_compilados:
        # Se marcó para descartar por razones que aquí ya no valen.
        almacen.decidir(conservar=[ficha.archivo.id])
    almacen.trasladar(ficha.archivo.id, receptor.numero, motivo)


def limpiar(
    almacen: Almacen, numero: int, vistos: Collection[int], vaciar: bool = False, directos: bool = False,
    ajustes: Decision | None = None,
) -> Limpieza:
    """Manda a la papelera los descartados del grupo o, si son `directos`, los `vistos`, marcados o no.

    `vistos` son los que tenía delante quien lo pide: si ya no coinciden, no se toca nada. Sin
    `vaciar` tampoco se pierde contenido: ni la última copia ni un compilado sin cubrir del todo.

    Las cifras se quedan como estaban, pero si se va la mejor copia, la que se enseñaba como siguiente
    lo sigue siendo.
    """
    from tamiz import relevo

    grupo = obtener(almacen, numero)
    if grupo.en_espera:
        raise ErrorOperacion("Los archivos en espera no se limpian: muévelos antes a otro grupo.")
    pedidos = set(vistos)
    descartados = [f for f in grupo.fichas if (f.archivo.id in pedidos if directos else f.descartado)]
    if {f.archivo.id for f in descartados} != pedidos:
        raise ErrorOperacion("La selección cambió mientras tanto. Recarga la página y revísala.")
    if not descartados:
        raise ErrorOperacion("No hay nada seleccionado en este grupo.")
    quedan = len(grupo.fichas) - len(descartados)
    incompletos = [f for f in descartados if grupo.de_compilados and f.conviene]
    if incompletos and not vaciar:
        ficha = incompletos[0]
        raise ErrorOperacion(f"{ficha.archivo.ruta} no se puede disolver aún: {ficha.motivo}.")
    if not quedan and not vaciar and grupo.compite:
        raise ErrorOperacion("El grupo se quedaría sin ningún archivo.")
    operaciones.comprobar_vigencia(almacen, descartados)
    cambia = quedan > 1 and relevo.sin_contar(almacen, grupo, pedidos, ajustes or Decision())
    if grupo.compite and quedan == 1 and not grupo.desactualizado:
        # Ya está decidido: un grupo es un contenido, y ahora es ese archivo. No hay nada que comparar.
        registrar(almacen, grupo)
    elif grupo.compite and (grupo.edicion or quedan):
        _congelar(almacen, grupo)
    movidos = operaciones.a_la_papelera(almacen, descartados)
    if cambia:
        almacen.guardar_medidas(f for f in grupo.fichas if f.archivo.id not in pedidos)
    return Limpieza(len(movidos), sum(f.archivo.tamano for f in movidos), quedan)


def actualizar(almacen: Almacen, numero: int, ajustes: Calidad) -> None:
    """Rehace lo que depende del grupo con lo ya medido, sin volver a abrir ningún archivo."""
    grupo = obtener(almacen, numero)
    if not grupo.compite:
        return
    huerfanos = sin_respaldo(almacen, grupo)
    edicion = registrar(almacen, grupo)
    calidad.puntuar([f.medicion for f in grupo.fichas if f.medicion.pixeles], ajustes)
    titulares = (
        [f for f in grupo.fichas if f.representante]
        or [f for f in grupo.fichas if f.sugerencia == CONSERVAR]
        or grupo.fichas
    )
    # Un video enseña más que cualquiera de sus fotogramas.
    titular = max(
        titulares, key=lambda f: (f.archivo.tipo == VIDEO, f.medicion.puntaje), default=None
    )
    for ficha in grupo.fichas:
        ficha.representante = ficha is titular
    for ficha in huerfanos:
        ficha.sugerencia, ficha.motivo = CONSERVAR, "la copia por la que sobraba ya no está"
    if titular and not any(f.sugerencia == CONSERVAR for f in grupo.fichas):
        titular.sugerencia, titular.motivo = CONSERVAR, "la mejor nota de las que quedan en el grupo"
    almacen.guardar_medidas(grupo.fichas)
    edicion.desactualizado, edicion.congelado = False, None
    almacen.guardar_edicion(edicion)


def actualizar_los_de(almacen: Almacen, archivos: Collection[int], ajustes: Calidad) -> list[int]:
    """Los grupos desactualizados que contienen alguno. Los demás ya están al día."""
    pedidos = set(archivos)
    numeros = [
        g.numero for g in todos(almacen).values()
        if g.desactualizado and any(f.archivo.id in pedidos for f in g.fichas)
    ]
    for numero in numeros:
        actualizar(almacen, numero, ajustes)
    return numeros


def actualizar_todos(almacen: Almacen, ajustes: Calidad) -> int:
    """Pone al día los desactualizados. Devuelve cuántos."""
    numeros = [g.numero for g in todos(almacen).values() if g.desactualizado]
    for numero in numeros:
        actualizar(almacen, numero, ajustes)
    return len(numeros)


def sello(contenidos: Iterable[str], ajustes: Configuracion) -> str:
    """Resume de qué dependen las razones de un grupo: si no cambia, evaluarlo daría lo mismo."""
    datos = (REGLAS, sorted(contenidos), astuple(ajustes.calidad), astuple(ajustes.decision))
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


def sin_respaldo(almacen: Almacen, grupo: Grupo) -> list[Ficha]:
    """Lo que habría que volver a conservar porque ya no está la copia por la que sobraba.

    De mejor a peor, y cada uno respalda a los siguientes: si falta el original y quedan tres
    copias iguales, basta con una.
    """
    if not grupo.compite or (not grupo.desactualizado and not grupo.ausentes):
        return []  # Tal como lo dejó el análisis, que lo comprueba con más detalle.
    propios = {f.archivo.id for f in grupo.fichas}
    # Un compilado no respalda a nadie: se quiere poder disolver.
    respaldos = {
        f.archivo.id: f.archivo.contenido
        for g in todos(almacen).values() if not g.de_compilados for f in g.fichas
        if f.conviene and (f.archivo.id in propios or not f.descartado)
    }
    huerfanos = []
    for ficha in sorted(
        (f for f in grupo.fichas if not f.conviene),
        key=lambda f: -f.medicion.puntaje * max(f.archivo.metadatos.duracion, 0.1) ** 0.5,
    ):
        if not _esta_cubierto(almacen, ficha, respaldos):
            huerfanos.append(ficha)
            respaldos[ficha.archivo.id] = ficha.archivo.contenido
    return huerfanos


def _esta_cubierto(almacen: Almacen, ficha: Ficha, respaldos: Mapping[int, str]) -> bool:
    propio = ficha.archivo
    if propio.contenido in respaldos.values():
        return True
    tramos: list[tuple[float, float]] = []
    for r in almacen.relaciones(propio.id):
        if (r.b if r.a == propio.id else r.a) not in respaldos:
            continue
        if not r.segmentos or not propio.metadatos.duracion:
            return True
        if r.es_un_instante:
            continue  # Una imagen no puede sustituir a un video, ni en parte.
        tramos += tramos_de(r, propio.id)
    cubierto, hasta = 0.0, 0.0
    for inicio, fin in sorted(tramos):
        cubierto += max(0.0, fin - max(inicio, hasta))
        hasta = max(hasta, fin)
    return cubierto >= COBERTURA_SIN_ANALISIS * propio.metadatos.duracion


def trazar(almacen: Almacen, grupo: Grupo) -> list[dict]:
    """Lo que depende del grupo: las cifras de cada archivo y, si hay algún video, sus pistas.

    Si está desactualizado, es lo congelado.
    """
    fichas = {f.archivo.id: f for f in grupo.fichas}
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
    if not duraciones and grupo.en_espera:
        return [_sin_comparar(f) for f in grupo.fichas]
    if not duraciones:
        return [_a_dict(n, cifras) for n, cifras in comparar(grupo.fichas).items()]
    relaciones = [r for r in almacen.relaciones() if r.a in fichas and r.b in fichas]
    if grupo.en_espera:
        # Casi todos están solos: colocar solo los que comparten algo es lo que lo hace rápido.
        juntos = {n for r in relaciones for n in (r.a, r.b)}
        pistas = ordenar_pistas({n: d for n, d in duraciones.items() if n in juntos}, relaciones)
        return [_a_dict(p.archivo, comparar([fichas[p.archivo]], [p])[p.archivo], p) for p in pistas] + [
            _sin_comparar(f) for n, f in fichas.items() if n not in juntos
        ]
    pistas = ordenar_pistas(duraciones, relaciones)
    cifras = comparar(grupo.fichas, pistas)
    pistas += situar_imagenes(fichas.keys() - duraciones.keys(), pistas, relaciones)
    return [_a_dict(p.archivo, cifras[p.archivo], p) for p in pistas]


def respetar(almacen: Almacen, filas: Sequence[tuple]) -> list[tuple]:
    """Aplica los grupos editados al resultado de un análisis, cuyas filas son (id, grupo, …).

    Lo nuevo que se parezca a un grupo editado entra en él; el resto se numera alrededor. Los que
    existen siempre no atraen a nadie: lo que hay dentro no tiene por qué parecerse.
    """
    ediciones, fijos = almacen.ediciones(), almacen.miembros()
    if not ediciones and not fijos:
        return list(filas)
    libres = (n for n in itertools.count(1) if n not in ediciones)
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
    if not grupo.por_defecto:
        almacen.fijar_miembros(grupo.numero, [f.archivo.id for f in grupo.fichas])
    return edicion


def _congelar(almacen: Almacen, grupo: Grupo) -> None:
    edicion = registrar(almacen, grupo)
    if not grupo.desactualizado:
        edicion.congelado = json.dumps(trazar(almacen, grupo))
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


def _completar(previa: dict, ficha: Ficha) -> dict:
    """Las versiones anteriores solo congelaban las cuatro primeras cifras, y sin clave."""
    if all("clave" in c for c in previa["cifras"]):
        return previa
    cifras = _sin_comparar(ficha)["cifras"]
    for cifra, congelada in zip(cifras, previa["cifras"], strict=False):
        cifra |= congelada
    return previa | {"cifras": cifras}
