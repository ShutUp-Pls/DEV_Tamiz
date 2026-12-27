"""Vuelve a juzgar los grupos tal como están ahora, después de mover, crear o limpiar.

Las razones para conservar un archivo hablan de sus compañeros. Al cambiarlo de grupo siguen siendo
las de antes, y rehacerlas exige volver a abrir los archivos: hay que comparar parejas que el análisis
nunca puso juntas. Aquí se repite solo esa parte, y solo en los grupos que han cambiado; quién va en
cada uno no se toca.
"""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from dataclasses import dataclass, field

import numpy as np

from tamiz import calidad, grupos, registro
from tamiz.alineacion import IDENTICO, Relacion
from tamiz.almacen import Almacen, Ficha
from tamiz.analisis import HILOS, evaluar_aparte, firmas_de_plantillas
from tamiz.configuracion import Configuracion
from tamiz.decision import CONSERVAR, DESCARTAR, SIN_COPIAS, Veredicto
from tamiz.errores import ErrorMedio
from tamiz.grupos import Grupo

_log = registro.obtener("reevaluacion")

Avance = Callable[[int, int], None]
"""Recibe cuántos archivos van y cuántos son."""
Parejas = Mapping[str, Mapping[str, Relacion]]
"""Las relaciones guardadas, por el contenido de cada lado."""


@dataclass
class Reevaluacion:
    evaluados: int = 0
    """Cuántos de los que se ven en la lista."""
    fallidos: list[str] = field(default_factory=list)
    """Los grupos que se han quedado como estaban porque algún archivo no se pudo leer."""


@dataclass
class _Juicio:
    fichas: dict[int, tuple[Veredicto, calidad.Medicion]]
    relaciones: list[Relacion]


def reevaluar(
    almacen: Almacen, ajustes: Configuracion, cerrojo: AbstractContextManager, avisar: Avance
) -> Reevaluacion:
    """El cerrojo, que detiene las demás ediciones, solo se toma al guardar.

    Un grupo que haya cambiado mientras tanto no se guarda: sigue pendiente para la próxima vez.
    """
    pendientes = cambiados(grupos.todos(almacen).values(), almacen.sellos(), ajustes)
    total = sum(len(_por_contenido(g.fichas)) for g in pendientes)
    hechos, cuenta = 0, threading.Lock()

    def contar(cuantos: int = 1) -> None:
        nonlocal hechos
        with cuenta:
            hechos += cuantos
            avisar(min(hechos, total), total)

    avisar(0, total)
    parejas = _emparejar(almacen) if pendientes else {}
    plantillas = firmas_de_plantillas(almacen, ajustes)

    def intentar(grupo: Grupo) -> _Juicio | None:
        try:
            return _juzgar(almacen, ajustes, grupo, parejas, plantillas, contar)
        except ErrorMedio as error:
            _log.warning("%s se queda como estaba: %s", grupo.nombre, error)
            return None

    with ThreadPoolExecutor(HILOS) as hilos:
        juicios = list(hilos.map(intentar, pendientes))
    resultado = Reevaluacion()
    with cerrojo:
        actuales = grupos.todos(almacen)
        for grupo, juicio in zip(pendientes, juicios, strict=True):
            if juicio is None:
                resultado.fallidos.append(grupo.nombre)
                continue
            actual = actuales.get(grupo.numero)
            if actual is None or {f.archivo.id for f in actual.fichas} != juicio.fichas.keys():
                continue
            for ficha in actual.fichas:
                veredicto, ficha.medicion = juicio.fichas[ficha.archivo.id]
                ficha.sugerencia, ficha.motivo = veredicto.estado, veredicto.motivo
                ficha.representante = veredicto.representante
            grupos.asentar(almacen, actual, juicio.relaciones, ajustes)
            resultado.evaluados += actual.a_la_vista
    return resultado


def cambiados(
    todos: Iterable[Grupo], sellos: Mapping[int, str], ajustes: Configuracion
) -> list[Grupo]:
    """Los grupos que ya no son como cuando se juzgaron."""
    return [g for g in todos if g.compite and not _al_dia(g, sellos.get(g.numero), ajustes)]


def _al_dia(grupo: Grupo, sello: str | None, ajustes: Configuracion) -> bool:
    if len(grupo.fichas) > 1:
        return sello == grupos.sello_de(grupo, ajustes)
    # Los que nunca tuvieron copias son casi todos los de un dataset: no hay nada que mirar.
    return all(f.representante and f.motivo == SIN_COPIAS for f in grupo.fichas)


def _por_contenido(fichas: Sequence[Ficha]) -> dict[str, list[Ficha]]:
    """Las copias exactas, juntas. La primera habla por todas: la de la ruta más corta."""
    juntas: dict[str, list[Ficha]] = defaultdict(list)
    for ficha in sorted(fichas, key=lambda f: (len(f.archivo.ruta), f.archivo.ruta)):
        juntas[ficha.archivo.contenido].append(ficha)
    return juntas


def _emparejar(almacen: Almacen) -> Parejas:
    contenido = {a.id: a.contenido for a in almacen.archivos()}
    parejas: dict[str, dict[str, Relacion]] = defaultdict(dict)
    for r in almacen.relaciones():
        parejas[contenido[r.a]][contenido[r.b]] = r
    return parejas


def _juzgar(
    almacen: Almacen, ajustes: Configuracion, grupo: Grupo, parejas: Parejas, plantillas: np.ndarray,
    contar: Callable[..., None],
) -> _Juicio:
    juntas = _por_contenido(grupo.fichas)
    archivos = [iguales[0].archivo for iguales in juntas.values()]
    relaciones: list[Relacion] = []
    if len(juntas) > 1:
        conocidas = {
            (a, b): r for a in juntas for b, r in parejas.get(a, {}).items() if b in juntas and a != b
        }
        veredictos, relaciones = evaluar_aparte(
            almacen, ajustes, archivos, conocidas, plantillas, contar
        )
    else:
        # No hay con qué compararlo: vale lo que ya se midió, y la nota es respecto a sí mismo.
        unico = grupo.fichas[0]
        if unico.medicion.pixeles:
            calidad.puntuar([unico.medicion], ajustes.calidad)
        motivo = SIN_COPIAS if len(grupo.fichas) == 1 else "mejor copia del grupo"
        propio = Veredicto(unico.archivo.id, CONSERVAR, motivo, True)
        veredictos = {unico.archivo.contenido: (propio, unico.medicion)}
        contar()
    fichas = {}
    for contenido, (primera, *copias) in juntas.items():
        veredicto, medicion = veredictos[contenido]
        fichas[primera.archivo.id] = veredicto, medicion
        for copia in copias:
            motivo = f"copia exacta de {primera.archivo.ruta}"
            fichas[copia.archivo.id] = Veredicto(copia.archivo.id, DESCARTAR, motivo), medicion
            relaciones.append(Relacion(primera.archivo.id, copia.archivo.id, IDENTICO, 1.0, 1.0, 0.0))
    return _Juicio(fichas, relaciones)
