"""Verificación geométrica entre dos fotogramas que se suponen de la misma escena.

Sirve para tres cosas: confirmar parejas dudosas, medir quién conserva el encuadre
más amplio y localizar elementos superpuestos (marcas de agua, rótulos) que solo
están en una de las copias.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from tamiz.configuracion import Geometria

AREA_MINIMA = 0.002


@dataclass
class Encaje:
    """`matriz` lleva puntos normalizados de A a puntos normalizados de B."""

    matriz: np.ndarray
    inliers: int
    encuadre_a: float
    encuadre_b: float


def reducir(imagen: np.ndarray, lado: int) -> np.ndarray:
    escala = lado / max(imagen.shape[:2])
    if escala >= 1:
        return imagen
    return cv2.resize(imagen, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)


def _rasgos(gris: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
    puntos, descriptores = cv2.SIFT_create(nfeatures=1200).detectAndCompute(gris, None)
    if descriptores is None or len(puntos) < 4:
        return np.empty((0, 2), np.float32), None
    descriptores = np.sqrt(descriptores / (descriptores.sum(axis=1, keepdims=True) + 1e-7))
    coordenadas = np.array([p.pt for p in puntos], np.float32) / np.array(gris.shape[::-1])
    return coordenadas.astype(np.float32), descriptores.astype(np.float32)


def encajar(a: np.ndarray, b: np.ndarray, espejo: bool, ajustes: Geometria) -> Encaje | None:
    ga, gb = _gris(reducir(a, ajustes.lado)), _gris(reducir(b, ajustes.lado))
    if espejo:
        ga = cv2.flip(ga, 1)
    pa, da = _rasgos(ga)
    pb, db = _rasgos(gb)
    if da is None or db is None or len(da) < 2 or len(db) < 2:
        return None
    parejas = cv2.BFMatcher(cv2.NORM_L2).knnMatch(da, db, k=2)
    buenas = [m for m, *n in parejas if n and m.distance < 0.8 * n[0].distance]
    if len(buenas) < ajustes.inliers_minimos:
        return None
    lado = float(ajustes.lado)
    origen = np.array([pa[m.queryIdx] for m in buenas]) * lado
    destino = np.array([pb[m.trainIdx] for m in buenas]) * lado
    matriz, dentro = cv2.estimateAffine2D(
        origen, destino, method=cv2.RANSAC, ransacReprojThreshold=5.0, maxIters=3000
    )
    if matriz is None or not _es_plausible(matriz):
        return None
    inliers = int(dentro.sum())
    if inliers < ajustes.inliers_minimos or inliers < ajustes.proporcion_inliers * len(buenas):
        return None
    matriz = matriz.copy()
    matriz[:, 2] /= lado
    encuadre_a, encuadre_b = _encuadres(matriz)
    return Encaje(matriz, inliers, encuadre_a, encuadre_b)


def tiene_textura(imagen: np.ndarray, ajustes: Geometria) -> bool:
    """Sin puntos de interés suficientes, no encajar no demuestra nada."""
    return len(_rasgos(_gris(reducir(imagen, ajustes.lado)))[0]) >= 8 * ajustes.inliers_minimos


def _es_plausible(matriz: np.ndarray) -> bool:
    """Las copias se recortan y estiran, pero no rotan ni se cizallan apenas."""
    escala_x, escala_y = matriz[0, 0], matriz[1, 1]
    if not (0.15 < escala_x < 7 and 0.15 < escala_y < 7):
        return False
    return abs(matriz[0, 1]) < 0.15 * escala_y and abs(matriz[1, 0]) < 0.15 * escala_x


def _encuadres(matriz: np.ndarray) -> tuple[float, float]:
    """Fracción de A visible en B y de B visible en A."""
    unidad = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], np.float32)
    proyectado = (unidad @ matriz[:, :2].T + matriz[:, 2]).astype(np.float32)
    area_proyectada = abs(cv2.contourArea(proyectado))
    comun, _ = cv2.intersectConvexConvex(proyectado, unidad)
    if area_proyectada <= 0:
        return 0.0, 0.0
    return min(1.0, comun / area_proyectada), min(1.0, comun)


def es_relleno(fotogramas: list[np.ndarray], zona: np.ndarray) -> bool:
    """¿Lo que rodea a `zona` es adorno (fondo borroso, marco fijo) y no escena real?

    `zona` es un polígono en coordenadas normalizadas.
    """
    lado = 256
    grises = [cv2.resize(_gris(f), (lado, lado), interpolation=cv2.INTER_AREA) for f in fotogramas]
    dentro = np.zeros((lado, lado), np.uint8)
    cv2.fillPoly(dentro, [np.round(zona * lado).astype(np.int32)], 1)
    nucleo = np.ones((9, 9), np.uint8)
    interior = cv2.erode(dentro, nucleo).astype(bool)
    exterior = ~cv2.dilate(dentro, nucleo).astype(bool)
    if exterior.sum() < 0.03 * lado**2 or not interior.any():
        return False
    bordes = np.median([_energia_de_bordes(g) for g in grises], axis=0)
    # El percentil alto distingue un fondo borroso (<= 0.25) de uno solo desenfocado (>= 0.5).
    if np.percentile(bordes[exterior], 90) < 0.33 * np.percentile(bordes[interior], 90):
        return True
    if len(grises) < 3:
        return False
    movimiento = np.std(np.stack(grises).astype(np.float32), axis=0)
    return bool(movimiento[exterior].mean() < 0.15 * movimiento[interior].mean())


def zona_comun(matriz: np.ndarray, en_a: bool) -> np.ndarray:
    """Parte de A (o de B) que también aparece en la otra copia, normalizada."""
    unidad = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], np.float64)
    if en_a:
        completa = np.linalg.inv(np.vstack([matriz, [0, 0, 1]]))
        puntos = unidad @ completa[:2, :2].T + completa[:2, 2]
    else:
        puntos = unidad @ matriz[:, :2].T + matriz[:, 2]
    return np.clip(puntos, 0, 1)


def parecido(
    a: np.ndarray, b: np.ndarray, encaje: Encaje, espejo: bool,
    otros_de_a: Sequence[np.ndarray] = (),
) -> float:
    """Fracción de bloques con textura que coinciden tras superponer B sobre A.

    Distingue la misma toma de dos momentos de un mismo plano: el fondo encaja en
    ambos casos, pero lo que se mueve solo coincide si el instante es el mismo. Con
    `otros_de_a` se sabe qué se mueve, y solo eso cuenta: dos videos distintos
    metidos en la misma plantilla comparten casi todo lo demás.
    """
    ga, gb, comun = _superponer(a, b, encaje, espejo, 256)
    ga, gb = (cv2.GaussianBlur(g, (0, 0), 1.5).astype(np.float32) for g in (ga, gb))
    ventana = (21, 21)
    ma, mb = cv2.boxFilter(ga, -1, ventana), cv2.boxFilter(gb, -1, ventana)
    va = np.maximum(cv2.boxFilter(ga * ga, -1, ventana) - ma * ma, 0)
    vb = np.maximum(cv2.boxFilter(gb * gb, -1, ventana) - mb * mb, 0)
    covarianza = cv2.boxFilter(ga * gb, -1, ventana) - ma * mb
    texturados = comun & (np.maximum(va, vb) > 25)
    if texturados.sum() < 0.02 * texturados.size:
        return 0.0
    if otros_de_a:
        moviles = texturados & _se_mueve(ga, otros_de_a, espejo)
        if moviles.sum() >= 0.02 * moviles.size:
            texturados = moviles
    correlacion = covarianza / np.sqrt(np.maximum(va, 4) * np.maximum(vb, 4))
    return float((correlacion[texturados] > 0.7).mean())


def _se_mueve(ga: np.ndarray, otros: Sequence[np.ndarray], espejo: bool) -> np.ndarray:
    cambio = np.zeros_like(ga)
    for otro in otros:
        gris = cv2.resize(_gris(otro), ga.shape[::-1], interpolation=cv2.INTER_AREA)
        gris = cv2.GaussianBlur(cv2.flip(gris, 1) if espejo else gris, (0, 0), 1.5)
        cambio = np.maximum(cambio, cv2.boxFilter(np.abs(ga - gris), -1, (21, 21)))
    return cambio > 8


def _superponer(
    a: np.ndarray, b: np.ndarray, encaje: Encaje, espejo: bool, alto: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A y B en grises sobre el lienzo de A, y la máscara de lo que ambos muestran."""
    ancho = int(np.clip(round(alto * a.shape[1] / a.shape[0]), alto // 3, alto * 3))
    escala = np.diag([ancho, alto, 1.0])
    directa = (escala @ np.vstack([encaje.matriz, [0, 0, 1]]) @ np.linalg.inv(escala))[:2]
    opciones = cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
    ga = cv2.resize(_gris(a), (ancho, alto), interpolation=cv2.INTER_AREA)
    ga = cv2.flip(ga, 1) if espejo else ga
    gb = cv2.resize(_gris(b), (ancho, alto), interpolation=cv2.INTER_AREA)
    gb = cv2.warpAffine(gb, directa, (ancho, alto), flags=opciones)
    unos = np.full((alto, ancho), 255, np.uint8)
    comun = (cv2.warpAffine(unos, directa, (ancho, alto), flags=opciones) > 250).astype(np.uint8)
    comun = cv2.copyMakeBorder(comun, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
    comun = cv2.erode(comun, np.ones((9, 9), np.uint8))[1:-1, 1:-1]
    return ga, gb, comun.astype(bool)


def superposiciones(
    parejas: list[tuple[np.ndarray, np.ndarray]], encaje: Encaje, espejo: bool
) -> tuple[float, float]:
    """Fracción de A y de B ocupada por elementos que la otra copia no tiene.

    Se comparan bordes, no colores: un filtro o una recompresión altera todo el
    fotograma, mientras que un rótulo cambia los bordes de una zona concreta. Un rótulo
    opaco también tapa los bordes que había debajo, así que cada zona distinta se
    atribuye entera a una sola copia.
    """
    capas = [_superponer(a, b, encaje, espejo, 360) for a, b in parejas]
    comun = capas[0][2]
    if comun.sum() < 0.05 * comun.size:
        return 0.0, 0.0
    bordes_a = np.median([_energia_de_bordes(ga) for ga, _, _ in capas], axis=0)
    bordes_b = np.median([_energia_de_bordes(gb) for _, gb, _ in capas], axis=0)
    ganancia = np.median(bordes_a[comun] + 1) / np.median(bordes_b[comun] + 1)
    bordes_b = bordes_b * np.clip(ganancia, 0.5, 2.0)
    distinto = np.maximum(bordes_a, bordes_b) > 2.0 * np.minimum(bordes_a, bordes_b) + 25
    mascara = cv2.morphologyEx((distinto & comun).astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5)))
    mascara = cv2.morphologyEx(mascara, cv2.MORPH_CLOSE, np.ones((21, 21)))
    movimiento_a = np.std([ga.astype(np.float32) for ga, _, _ in capas], axis=0)
    movimiento_b = np.std([gb.astype(np.float32) for _, gb, _ in capas], axis=0)
    areas = [0.0, 0.0]
    cantidad, etiquetas, datos, _ = cv2.connectedComponentsWithStats(mascara)
    for zona in range(1, cantidad):
        area = datos[zona, cv2.CC_STAT_AREA] / comun.sum()
        if area < AREA_MINIMA:
            continue
        dentro = etiquetas == zona
        ma, mb = movimiento_a[dentro].mean(), movimiento_b[dentro].mean()
        if min(ma, mb) < 0.5 * max(ma, mb) and max(ma, mb) > 6:
            areas[0 if ma < mb else 1] += area  # el rótulo es lo que se queda quieto
        else:
            areas[0 if bordes_a[dentro].mean() > bordes_b[dentro].mean() else 1] += area
    return min(1.0, areas[0]), min(1.0, areas[1])


def _gris(imagen: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(imagen, cv2.COLOR_BGR2GRAY)


def _energia_de_bordes(gris: np.ndarray) -> np.ndarray:
    suave = cv2.GaussianBlur(gris, (0, 0), 1.0).astype(np.float32)
    modulo = cv2.magnitude(cv2.Sobel(suave, cv2.CV_32F, 1, 0), cv2.Sobel(suave, cv2.CV_32F, 0, 1))
    return cv2.boxFilter(modulo, -1, (11, 11))
