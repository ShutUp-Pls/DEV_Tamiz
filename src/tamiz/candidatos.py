"""Propone pares de archivos que podrían compartir contenido, sin comparar todos con todos.

Índice invertido por los cuatro trozos de 16 bits de cada hash. Dos hashes a
distancia <= 3 comparten seguro algún trozo; para archivos con pocas muestras se
sondean además los trozos vecinos a un bit, lo que garantiza hasta distancia 7.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass, replace

import numpy as np

from tamiz.configuracion import Busqueda
from tamiz.huellas import COMPLETO, PRIMERA_DENSA, REGIONES, Firma, distancia
from tamiz.medios import IMAGEN

POCAS_MUESTRAS = 24
TODAS = float("inf")
HOLGURA_DE_IMAGEN = 2
"""Cuánto más lejos se busca una imagen: no tiene otros fotogramas que voten por ella."""
BLOQUE = 4_000_000
_SONDAS = np.concatenate([[0], 1 << np.arange(16)]).astype(np.uint16)

Combinacion = tuple[int, int, bool]
"""(región de A, región de B, A reflejado)."""


@dataclass(frozen=True)
class Candidato:
    a: int
    b: int
    votos: int
    combinaciones: tuple[Combinacion, ...]


@dataclass
class _Entradas:
    hashes: np.ndarray
    archivo: np.ndarray
    region: np.ndarray
    muestra: np.ndarray


def _reunir(
    firmas: Sequence[Firma], por_segundo: float, espejo: bool = False,
    regiones: Sequence[int] = range(len(REGIONES)), cuales: Collection[int] | None = None,
) -> _Entradas:
    """Muestras del índice, sin repetir los fotogramas consecutivos idénticos."""
    partes: list[tuple[np.ndarray, ...]] = []
    for numero, firma in enumerate(firmas):
        if cuales is not None and numero not in cuales:
            continue
        fuente = firma.espejos if espejo else firma.hashes
        paso = max(1, round(firma.fps / por_segundo)) if firma.fps else 1
        for region in regiones:
            indices = np.flatnonzero(firma.validos[region])
            indices = indices[indices % paso == 0] if len(indices) > POCAS_MUESTRAS else indices
            _anadir(partes, numero, region, indices, fuente[region][indices])
    return _juntar(partes)


def _reunir_densas(firmas: Sequence[Firma]) -> _Entradas:
    partes: list[tuple[np.ndarray, ...]] = []
    for numero, firma in enumerate(firmas):
        for region, (valores, validos) in enumerate(
            zip(firma.densos, firma.densos_validos, strict=True), PRIMERA_DENSA
        ):
            indices = np.flatnonzero(validos)
            _anadir(partes, numero, region, indices * firma.paso_denso, valores[indices])
    return _juntar(partes)


def _anadir(
    partes: list[tuple[np.ndarray, ...]], numero: int, region: int, indices: np.ndarray,
    valores: np.ndarray,
) -> None:
    if not len(indices):
        return
    nuevos = np.concatenate([[True], valores[1:] != valores[:-1]])
    indices, valores = indices[nuevos], valores[nuevos]
    partes.append((
        valores, np.full(len(indices), numero, np.int32),
        np.full(len(indices), region, np.int16), indices.astype(np.int32),
    ))


def _juntar(partes: list[tuple[np.ndarray, ...]]) -> _Entradas:
    if not partes:
        vacio = np.empty(0, np.int32)
        return _Entradas(np.empty(0, np.uint64), vacio, vacio.astype(np.int16), vacio)
    return _Entradas(*(np.concatenate(columna) for columna in zip(*partes, strict=True)))


def _trozo(hashes: np.ndarray, numero: int) -> np.ndarray:
    return ((hashes >> np.uint64(16 * numero)) & np.uint64(0xFFFF)).astype(np.uint16)


def _emparejar(
    consulta: _Entradas, elegidos: np.ndarray, indice: _Entradas, sondear: bool, cubeta: int
) -> Iterator[tuple[np.ndarray, np.ndarray]]:
    """Genera bloques (posición en consulta, posición en índice) con algún trozo común."""
    azar = np.random.default_rng(0)
    sondas = _SONDAS if sondear else _SONDAS[:1]
    for numero in range(4):
        claves = _trozo(indice.hashes, numero)
        orden = azar.permutation(len(claves))
        orden = orden[np.argsort(claves[orden], kind="stable")]
        ordenadas = claves[orden]
        propias = _trozo(consulta.hashes[elegidos], numero)
        for sonda in sondas:
            buscadas = propias ^ sonda
            inicio = np.searchsorted(ordenadas, buscadas, "left")
            # En cubetas enormes se muestrea en vez de descartar: un video muy viral
            # las llena él solo, y es justo el que interesa agrupar.
            cuantos = np.minimum(np.searchsorted(ordenadas, buscadas, "right") - inicio, cubeta)
            yield from _expandir(elegidos, inicio, cuantos, orden)


def _expandir(
    elegidos: np.ndarray, inicio: np.ndarray, cuantos: np.ndarray, orden: np.ndarray
) -> Iterator[tuple[np.ndarray, np.ndarray]]:
    acumulado = np.cumsum(cuantos)
    desde = 0
    while desde < len(cuantos):
        base = acumulado[desde - 1] if desde else 0
        hasta = max(desde + 1, int(np.searchsorted(acumulado, base + BLOQUE, "right")))
        n = cuantos[desde:hasta]
        total = int(n.sum())
        if total:
            saltos = np.repeat(np.cumsum(n) - n, n)
            posiciones = np.arange(total) - saltos + np.repeat(inicio[desde:hasta], n)
            yield np.repeat(elegidos[desde:hasta], n), orden[posiciones]
        desde = hasta


def _votar(
    consulta: _Entradas, indice: _Entradas, cortos: np.ndarray, tipos: np.ndarray,
    ajustes: Busqueda,
) -> np.ndarray:
    """Votos únicos: filas (a, b, región de a, región de b, muestra de a)."""
    es_corto = cortos[consulta.archivo]
    filas: list[np.ndarray] = []
    for elegidos, sondear in ((np.flatnonzero(~es_corto), False), (np.flatnonzero(es_corto), True)):
        if not len(elegidos) or not len(indice.hashes):
            continue
        for x, y in _emparejar(consulta, elegidos, indice, sondear, ajustes.max_cubeta):
            fa, fb = consulta.archivo[x], indice.archivo[y]
            ra, rb = consulta.region[x], indice.region[y]
            sirve = (fa != fb) & ((ra == rb) | (ra == COMPLETO) | (rb == COMPLETO))
            if not ajustes.cruzar_tipos:
                sirve &= tipos[fa] == tipos[fb]
            x, y = x[sirve], y[sirve]
            cerca = distancia(consulta.hashes[x], indice.hashes[y]) <= ajustes.distancia_candidato
            x, y = x[cerca], y[cerca]
            if len(x):
                bloque = np.stack([
                    consulta.archivo[x], indice.archivo[y], consulta.region[x],
                    indice.region[y], consulta.muestra[x],
                ], axis=1).astype(np.int32)
                filas.append(np.unique(bloque, axis=0))
    return np.unique(np.concatenate(filas), axis=0) if filas else np.empty((0, 5), np.int32)


def buscar(firmas: Sequence[Firma], tipos: Sequence[str], ajustes: Busqueda) -> list[Candidato]:
    codigos = np.array([0 if t == IMAGEN else 1 for t in tipos], np.int8)
    utiles = np.array([int(f.utiles.sum()) for f in firmas])
    votos: dict[tuple[int, int], dict[Combinacion, int]] = {}
    fijas, densas = _reunir(firmas, 1.0), _reunir_densas(firmas)
    imagenes = {n for n, t in enumerate(tipos) if t == IMAGEN} if ajustes.cruzar_tipos else set()
    videos = set(range(len(firmas))) - imagenes
    # De una imagen solo hay una muestra: hay que dar con su fotograma, no con uno cercano.
    todas = _reunir(firmas, TODAS, regiones=(COMPLETO,), cuales=videos if imagenes else ())
    amplios = replace(ajustes, distancia_candidato=ajustes.distancia_candidato + HOLGURA_DE_IMAGEN)
    for espejo in (False, True) if ajustes.espejo else (False,):
        pasadas = [
            (_reunir(firmas, 2.0, espejo), fijas, ajustes),
            (_reunir(firmas, 2.0, espejo, (COMPLETO,)), densas, ajustes),
        ]
        if imagenes and videos:
            pasadas.append((_reunir(firmas, TODAS, espejo, cuales=imagenes), todas, amplios))
        for consulta, indice, limites in pasadas:
            filas = _votar(consulta, indice, utiles <= POCAS_MUESTRAS, codigos, limites)
            _acumular(votos, filas, espejo)
    candidatos = []
    for (a, b), por_combinacion in votos.items():
        mejores = sorted(por_combinacion.items(), key=lambda x: (-x[1], x[0]))
        exigidos = min(ajustes.votos_minimos, max(1, int(min(utiles[a], utiles[b])) // 4))
        if mejores[0][1] >= exigidos:
            elegidas = _compatibles([c for c, _ in mejores])
            candidatos.append(Candidato(a, b, mejores[0][1], elegidas))
    return sorted(candidatos, key=lambda c: (c.a, c.b))


def _acumular(
    votos: dict[tuple[int, int], dict[Combinacion, int]], filas: np.ndarray, espejo: bool
) -> None:
    if not len(filas):
        return
    grupos, cuentas = np.unique(filas[:, :4], axis=0, return_counts=True)
    for (a, b, ra, rb), cuenta in zip(grupos.tolist(), cuentas.tolist(), strict=True):
        # Las regiones densas no guardan su reflejo, así que el orden importa con ellas.
        par, combinacion = ((a, b), (ra, rb, espejo)) if a < b else ((b, a), (rb, ra, espejo))
        propios = votos.setdefault(par, {})
        propios[combinacion] = max(propios.get(combinacion, 0), cuenta)


def _compatibles(combinaciones: list[Combinacion]) -> tuple[Combinacion, ...]:
    """Las tres mejores que comparten orientación y lado recortado con la primera."""
    def forma(c: Combinacion) -> tuple[bool, bool, bool]:
        return c[0] >= PRIMERA_DENSA, c[1] >= PRIMERA_DENSA, c[2]

    return tuple(c for c in combinaciones if forma(c) == forma(combinaciones[0]))[:3]
