"""Grupos editados a mano: nombres, altas, traslados entre ellos y limpieza.

El análisis numera los grupos de nuevo cada vez. En cuanto alguien toca uno, se registra
con sus miembros y deja de depender de eso: conserva número, nombre y contenido.

Mover o quitar un archivo no recalcula nada. Lo que cada archivo mide por sí solo no cambia, y lo que
depende del grupo (pistas, cifras que destacan, nota) se congela como estaba hasta que se
pide actualizarlo. Las razones para conservar cada uno sí exigen volver a mirar los archivos: de
eso se encarga `reevaluacion`.

Tres grupos existen siempre. En dos se dejan videos e imágenes en espera, sin que compitan: solo se ve
lo que mide cada uno. En el tercero caen los compilados, que se rigen por `compilados`.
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
from tamiz.configuracion import Calidad, Configuracion
from tamiz.decision import CONSERVAR, tramos_de
from tamiz.errores import ErrorOperacion
from tamiz.medios import IMAGEN, VIDEO
from tamiz.pistas import Pista, Tramo, ordenar_pistas

LARGO_MAXIMO = 80
COBERTURA_SIN_ANALISIS = 0.9
REGLAS = 1
"""Se sube al cambiar cómo se puntúa o se decide: así los grupos ya evaluados se vuelven a evaluar."""
POR_DEFECTO = {
    VIDEOS_EN_ESPERA: ("Videos en espera", VIDEO),
    IMAGENES_EN_ESPERA: ("Imágenes en espera", IMAGEN),
    COMPILADOS: ("Compilados", COMPILADO),
}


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
    dedicado: bool = False
    """A compilados. Uno vacío lo sigue estando hasta que le llega otra cosa."""
    fijado: bool = False

    @property
    def por_defecto(self) -> bool:
        return self.numero in POR_DEFECTO

    @property
    def nombre_de_serie(self) -> str:
        return POR_DEFECTO[self.numero][0] if self.por_defecto else f"Grupo {self.numero}"

    @property
    def nombre(self) -> str:
        return (self.edicion and self.edicion.nombre) or self.nombre_de_serie

    @property
    def tipo(self) -> str | None:
        """La categoría: la de sus archivos, salvo que sean compilados."""
        if self.por_defecto:
            return POR_DEFECTO[self.numero][1]
        if not self.fichas:
            return None
        return COMPILADO if self.dedicado else self.fichas[0].archivo.tipo

    @property
    def de_compilados(self) -> bool:
        return self.tipo == COMPILADO

    @property
    def en_espera(self) -> bool:
        return self.por_defecto and not self.de_compilados

    @property
    def compite(self) -> bool:
        """¿Se comparan sus archivos entre sí para quedarse con los mejores?"""
        return not self.por_defecto and not self.de_compilados

    @property
    def desactualizado(self) -> bool:
        return bool(self.fichas and self.compite and self.edicion and self.edicion.desactualizado)

    @property
    def sobrantes(self) -> list[Ficha]:
        """Lo que se puede descartar según la sugerencia."""
        return [] if self.en_espera else [f for f in self.fichas if not f.conviene]

    @property
    def a_la_vista(self) -> bool:
        return self.por_defecto or self.edicion is not None or len(self.fichas) > 1


def todos(almacen: Almacen) -> dict[int, Grupo]:
    ediciones, dedicados, fijados = (
        almacen.ediciones(), almacen.grupos_de_compilados(), almacen.fijados()
    )
    grupos = {
        n: Grupo(n, [], ediciones.get(n), dedicado=n in dedicados, fijado=n in fijados)
        for n in {*POR_DEFECTO, *ediciones}
    }
    fichas = almacen.fichas()
    compilados.completar(almacen, fichas)
    for ficha in fichas:
        grupo = grupos.setdefault(ficha.grupo, Grupo(ficha.grupo, []))
        if ficha.presente:
            grupo.fichas.append(ficha)
        else:
            grupo.ausentes += 1
    return dict(sorted(grupos.items()))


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
    almacen.guardar_edicion(Edicion(numero))
    return numero


def renombrar(almacen: Almacen, numero: int, nombre: str) -> None:
    """Sin nombre vuelve al de serie."""
    grupo = obtener(almacen, numero)
    edicion = _registrar(almacen, grupo)
    nombre = " ".join(nombre.split())[:LARGO_MAXIMO]
    edicion.nombre = nombre if nombre != grupo.nombre_de_serie else ""
    almacen.guardar_edicion(edicion)


def fijar(almacen: Almacen, numero: int, fijado: bool) -> None:
    """Fijado conserva su número en los análisis siguientes: si no, al volver señalaría a otro."""
    grupo = obtener(almacen, numero)
    if fijado and not grupo.por_defecto:
        _registrar(almacen, grupo)
    almacen.fijar(numero, fijado)


def eliminar(almacen: Almacen, numero: int) -> None:
    grupo = obtener(almacen, numero)
    if grupo.fichas or grupo.por_defecto:
        raise ErrorOperacion("Solo se puede quitar un grupo vacío que hayas creado tú.")
    almacen.borrar_edicion(numero)


def mover(almacen: Almacen, archivo: int, destino: int | None) -> int:
    return mover_varios(almacen, [archivo], destino)


def mover_varios(almacen: Almacen, archivos: Collection[int], destino: int | None) -> int:
    """Traslada los archivos, a un grupo nuevo si no hay destino. Los grupos quedan desactualizados.

    O van todos o no va ninguno: se comprueba antes de tocar nada.

    Un video que entra en un grupo de compilados pasa a serlo, y al revés: así se corrige lo que
    el análisis no supo ver.
    """
    pedidos = set(archivos)
    traslados = [
        (g, f) for g in todos(almacen).values() for f in g.fichas if f.archivo.id in pedidos
    ]
    if not pedidos or len(traslados) != len(pedidos):
        raise ErrorOperacion("El archivo no está en ningún grupo.")
    tipos = {g.tipo == IMAGEN for g, _ in traslados}
    if destino is not None:
        receptor = obtener(almacen, destino)
        tipos |= {receptor.tipo == IMAGEN} if receptor.tipo else set()
    if len(tipos) > 1:
        raise ErrorOperacion("Solo se puede mover entre grupos del mismo tipo.")
    traslados = [(g, f) for g, f in traslados if g.numero != destino]
    if not traslados:
        return destino
    for origen in {g.numero: g for g, _ in traslados}.values():
        if origen.compite:
            _congelar(almacen, origen)
    receptor = _preparar_receptor(almacen, destino, traslados[0][0].de_compilados)
    for origen, ficha in traslados:
        _trasladar(almacen, origen, ficha, receptor)
    return receptor.numero


def agregar(
    almacen: Almacen, archivo: int, destino: int | None, motivo: str, medicion: Medicion,
    relaciones: Collection[Relacion],
) -> int:
    """Mete en un grupo un video que acaba de crearse. Sin destino, en uno nuevo."""
    receptor = _preparar_receptor(almacen, destino, dedicado=False)
    almacen.agregar(archivo, receptor.numero, motivo, medicion, relaciones)
    return receptor.numero


def _preparar_receptor(almacen: Almacen, destino: int | None, dedicado: bool) -> Grupo:
    """`dedicado` decide si es de compilados un grupo que aún está vacío."""
    receptor = obtener(almacen, crear(almacen) if destino is None else destino)
    if receptor.tipo is None:
        receptor.dedicado = dedicado
        almacen.dedicar_a_compilados(receptor.numero, dedicado)
    if not receptor.dedicado and receptor.compite:
        _congelar(almacen, receptor)
    return receptor


def _trasladar(almacen: Almacen, origen: Grupo, ficha: Ficha, receptor: Grupo) -> None:
    if origen.de_compilados:
        motivo = f"estaba en {origen.nombre}"
    else:
        # El motivo hablaba de sus antiguos compañeros.
        motivo = ficha.motivo if " (en " in ficha.motivo else f"{ficha.motivo} (en {origen.nombre})"
    if receptor.en_espera or receptor.dedicado != origen.de_compilados:
        # Se marcó para descartar por razones que aquí ya no valen.
        almacen.decidir(conservar=[ficha.archivo.id])
    almacen.trasladar(ficha.archivo.id, receptor.numero, motivo)


def limpiar(almacen: Almacen, numero: int, vistos: Collection[int], vaciar: bool = False) -> Limpieza:
    """Manda a la papelera los descartados del grupo.

    `vistos` son los que tenía delante quien lo pide: si ya no coinciden, no se toca nada. Sin
    `vaciar` tampoco se pierde contenido: ni la última copia ni un compilado sin cubrir del todo.
    """
    grupo = obtener(almacen, numero)
    if grupo.en_espera:
        raise ErrorOperacion("Los archivos en espera no se limpian: muévelos antes a otro grupo.")
    descartados = [f for f in grupo.fichas if f.descartado]
    if {f.archivo.id for f in descartados} != set(vistos):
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
    # Con uno solo ya no hay nada que comparar: no merece quedarse como desactualizado.
    if grupo.compite and (grupo.edicion or quedan > 1):
        _congelar(almacen, grupo)
    movidos = operaciones.a_la_papelera(almacen, descartados)
    return Limpieza(len(movidos), sum(f.archivo.tamano for f in movidos), quedan)


def actualizar(almacen: Almacen, numero: int, ajustes: Calidad) -> None:
    """Rehace lo que depende del grupo con lo ya medido, sin volver a abrir ningún archivo."""
    grupo = obtener(almacen, numero)
    if not grupo.compite:
        return
    huerfanos = sin_respaldo(almacen, grupo)
    edicion = _registrar(almacen, grupo)
    calidad.puntuar([f.medicion for f in grupo.fichas if f.medicion.pixeles], ajustes)
    titulares = (
        [f for f in grupo.fichas if f.representante]
        or [f for f in grupo.fichas if f.sugerencia == CONSERVAR]
        or grupo.fichas
    )
    titular = max(titulares, key=lambda f: f.medicion.puntaje, default=None)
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
        tramos += tramos_de(r, propio.id)
    cubierto, hasta = 0.0, 0.0
    for inicio, fin in sorted(tramos):
        cubierto += max(0.0, fin - max(inicio, hasta))
        hasta = max(hasta, fin)
    return cubierto >= COBERTURA_SIN_ANALISIS * propio.metadatos.duracion


def trazar(almacen: Almacen, grupo: Grupo) -> list[dict]:
    """Lo que depende del grupo: las cifras de cada archivo y, si son videos, sus pistas.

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
        return [_completar(p, fichas[p["id"]]) for p in previas] + [
            _sin_comparar(f) for n, f in fichas.items() if n in llegados
        ]
    if grupo.tipo != VIDEO and grupo.en_espera:
        return [_sin_comparar(f) for f in grupo.fichas]
    if grupo.tipo != VIDEO:
        return [_a_dict(n, cifras) for n, cifras in comparar(grupo.fichas).items()]
    relaciones = [r for r in almacen.relaciones() if r.a in fichas and r.b in fichas]
    pistas = ordenar_pistas({n: f.archivo.metadatos.duracion for n, f in fichas.items()}, relaciones)
    if grupo.en_espera:
        return [_a_dict(p.archivo, comparar([fichas[p.archivo]], [p])[p.archivo], p) for p in pistas]
    cifras = comparar(grupo.fichas, pistas)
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


def _registrar(almacen: Almacen, grupo: Grupo) -> Edicion:
    edicion = grupo.edicion or Edicion(grupo.numero)
    almacen.guardar_edicion(edicion)
    if not grupo.por_defecto:
        almacen.fijar_miembros(grupo.numero, [f.archivo.id for f in grupo.fichas])
    return edicion


def _congelar(almacen: Almacen, grupo: Grupo) -> None:
    edicion = _registrar(almacen, grupo)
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
