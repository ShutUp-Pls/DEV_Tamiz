"""Une en grupos los archivos que comparten contenido, sin encadenar lo que no toca.

Una imagen que es un fotograma de un video va al grupo de ese video. Pero se une después y a uno solo:
dos videos distintos no acaban juntos porque una misma imagen salga en los dos.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field

from tamiz.alineacion import CONTRASTE_CLARO, SOLAPADO, Relacion
from tamiz.configuracion import Alineacion
from tamiz.huellas import Firma

RESTO_MINIMO_S = 1.5
SEGUNDOS_SEGUROS = 3.0
TANDA_MINIMA = 12
INTENTOS_POR_IMAGEN = 8
INSTANTES_POR_GRUPO = 3
MISMO_INSTANTE_S = 0.2

Verificador = Callable[[Sequence[Relacion]], Sequence[bool]]


@dataclass
class Agrupacion:
    grupos: list[list[int]]
    compilaciones: set[int] = field(default_factory=set)


class _Conjuntos:
    def __init__(self, cantidad: int) -> None:
        self._padre = list(range(cantidad))

    def raiz(self, x: int) -> int:
        while self._padre[x] != x:
            self._padre[x] = self._padre[self._padre[x]]
            x = self._padre[x]
        return x

    def unir(self, x: int, y: int) -> None:
        self._padre[self.raiz(y)] = self.raiz(x)


def diverge(relacion: Relacion, a: Firma, b: Firma) -> bool:
    """¿Hay un montaje? Lo hay si, al acabar un tramo común, ambos siguen por separado.

    Un fragmento o una continuación se agota en al menos uno de los dos archivos.
    """
    if not relacion.segmentos or not a.fps or not b.fps:
        return False
    fin_a, fin_b = a.muestras / a.fps, b.muestras / b.fps
    primero, ultimo = relacion.segmentos[0], relacion.segmentos[-1]
    antes = min(primero.a0, primero.b0) >= RESTO_MINIMO_S
    despues = min(fin_a - ultimo.a1, fin_b - ultimo.b1) >= RESTO_MINIMO_S
    return antes or despues


def detectar_compilaciones(relaciones: Sequence[Relacion], firmas: Sequence[Firma]) -> set[int]:
    """Archivos que montan trozos de al menos dos fuentes sin relación entre sí."""
    relacionados = {frozenset((r.a, r.b)) for r in relaciones}
    trozos: dict[int, list[tuple[int, float, float]]] = defaultdict(list)
    for r in relaciones:
        if not r.segmentos or not diverge(r, firmas[r.a], firmas[r.b]):
            continue
        if r.cobertura_a < 0.7:
            trozos[r.a].append((r.b, r.segmentos[0].a0, r.segmentos[-1].a1))
        if r.cobertura_b < 0.7:
            inicio = min(s.b0 for s in r.segmentos)
            trozos[r.b].append((r.a, inicio, max(s.b1 for s in r.segmentos)))
    return {
        archivo for archivo, partes in trozos.items()
        if any(
            frozenset((x, y)) not in relacionados and min(x1, y1) - max(x0, y0) < 0.5
            for i, (x, x0, x1) in enumerate(partes) for y, y0, y1 in partes[i + 1 :]
        )
    }


def es_debil(relacion: Relacion, ajustes: Alineacion) -> bool:
    """¿Podría ser casual? Un plano fijo o una sola imagen no dan prueba temporal.

    Buscar entre muchas velocidades da muchas ocasiones de acertar por azar, así que
    una copia acelerada o ralentizada siempre se comprueba.
    """
    if relacion.recorte or any(abs(s.velocidad - 1) > 0.03 for s in relacion.segmentos):
        return True
    if relacion.es_un_instante:
        return True
    if relacion.distancia <= ajustes.distancia_imagen_segura:
        return 0 < relacion.segundos < 1
    return relacion.segundos < SEGUNDOS_SEGUROS or relacion.contraste < CONTRASTE_CLARO


def agrupar(
    relaciones: Sequence[Relacion], firmas: Sequence[Firma], ajustes: Alineacion,
    verificar: Verificador, separados: set[frozenset[int]] | None = None,
    sabidas: Collection[int] = (),
) -> Agrupacion:
    """`sabidas` son las compilaciones que alguien señaló, se detecten o no."""
    relaciones, compilaciones = _separar_compilaciones(relaciones, firmas, ajustes, verificar, sabidas)
    conjuntos = _Conjuntos(len(firmas))
    dudosas, de_imagen = [], []
    for r in relaciones:
        if frozenset((r.a, r.b)) in (separados or ()) or not _puede_unir(r, firmas, compilaciones):
            continue
        if r.es_un_instante:
            de_imagen.append(r if not firmas[r.a].fps else r.invertida())
        elif es_debil(r, ajustes):
            dudosas.append(r)
        else:
            conjuntos.unir(r.a, r.b)
    _unir_dudosas(dudosas, conjuntos, verificar)
    _unir_imagenes(de_imagen, conjuntos, verificar)
    miembros: dict[int, list[int]] = defaultdict(list)
    for archivo in range(len(firmas)):
        miembros[conjuntos.raiz(archivo)].append(archivo)
    return Agrupacion(sorted(miembros.values(), key=lambda g: (-len(g), g[0])), compilaciones)


def _separar_compilaciones(
    relaciones: Sequence[Relacion], firmas: Sequence[Firma], ajustes: Alineacion,
    verificar: Verificador, sabidas: Collection[int],
) -> tuple[Sequence[Relacion], set[int]]:
    """Compilaciones sostenidas por relaciones firmes, y las relaciones que quedan en pie."""
    supuestas = detectar_compilaciones(relaciones, firmas) | set(sabidas)
    apoyos = [
        r for r in relaciones
        if {r.a, r.b} & supuestas and not r.es_un_instante and es_debil(r, ajustes)
    ]
    if not apoyos:
        return relaciones, supuestas
    falsas = {
        (r.a, r.b) for r, cierta in zip(apoyos, verificar(apoyos), strict=True) if not cierta
    }
    relaciones = [r for r in relaciones if (r.a, r.b) not in falsas]
    return relaciones, detectar_compilaciones(relaciones, firmas) | set(sabidas)


def _puede_unir(r: Relacion, firmas: Sequence[Firma], compilaciones: set[int]) -> bool:
    a, b = firmas[r.a], firmas[r.b]
    if r.a in compilaciones or r.b in compilaciones:
        return False
    # Compartir un trozo a mitad de camino (una cortinilla, un gag) no es ser copia.
    comparten_poco = max(r.cobertura_a, r.cobertura_b) < 0.6
    return not (r.tipo == SOLAPADO and comparten_poco and diverge(r, a, b))


def _unir_dudosas(
    dudosas: list[Relacion], conjuntos: _Conjuntos, verificar: Verificador
) -> None:
    """Comprueba por rondas solo las que aún juntarían dos grupos, la mejor de cada par."""
    pendientes = sorted(dudosas, key=lambda r: r.distancia)
    while pendientes:
        ronda: dict[frozenset[int], Relacion] = {}
        resto = []
        for r in pendientes:
            raices = frozenset((conjuntos.raiz(r.a), conjuntos.raiz(r.b)))
            if len(raices) == 1:
                continue
            if raices in ronda:
                resto.append(r)
            else:
                ronda[raices] = r
        # Una ronda corta desaprovecha los hilos: se completa con las siguientes mejores.
        elegidas = [*ronda.values(), *resto[: max(0, TANDA_MINIMA - len(ronda))]]
        resto = resto[max(0, TANDA_MINIMA - len(ronda)) :]
        for r, confirmada in zip(elegidas, verificar(elegidas), strict=True):
            if confirmada:
                conjuntos.unir(r.a, r.b)
        pendientes = resto


def _unir_imagenes(relaciones: list[Relacion], conjuntos: _Conjuntos, verificar: Verificador) -> None:
    """Cada imagen, con sus copias, al grupo del video que mejor la muestra. Ella es el lado A.

    Se prueba por rondas: la más parecida de cada una y, si los fotogramas la desmienten, la siguiente.
    """
    opciones: dict[int, list[Relacion]] = defaultdict(list)
    for r in sorted(relaciones, key=lambda r: r.distancia):
        propias = opciones[conjuntos.raiz(r.a)]
        # Los videos de un grupo muestran lo mismo, pero el instante más parecido puede no ser el bueno.
        del_grupo = [x for x in propias if conjuntos.raiz(x.b) == conjuntos.raiz(r.b)]
        t = r.segmentos[0].b0
        if len(del_grupo) < INSTANTES_POR_GRUPO and all(
            abs(x.segmentos[0].b0 - t) > MISMO_INSTANTE_S for x in del_grupo
        ):
            propias.append(r)
    for intento in range(INTENTOS_POR_IMAGEN):
        ronda = [o[intento] for o in opciones.values() if len(o) > intento]
        confirmadas = verificar(ronda) if ronda else []
        for r, confirmada in zip(ronda, confirmadas, strict=True):
            if confirmada:
                del opciones[conjuntos.raiz(r.a)]
                conjuntos.unir(r.b, r.a)
