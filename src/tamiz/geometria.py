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
RUIDO_DE_TEXTURA = 4.0
"""Si las dos copias varían más que esto en un sitio, lo que hay ahí es textura."""
EN_CASI_TODAS = 20
"""El porcentaje de zonas lisas en las que puede faltar el grano.

Medido con 16 escenas de una película: un original frente a una copia muy comprimida, que ha perdido
texturas, da menos de 0,5 en la mitad de ellas, y con un grano leve añadido, 1,2. Con la media de todas
las zonas salían 1,3 y 1,7: no se distinguían.
"""
CAMBIO_QUIETO, CAMBIO_SUPERPUESTO = 2.0, 5.0
"""Niveles de gris que puede cambiar el bloque que más cambia si se está viendo una foto fija.

Medido con una película: una foto recomprimida no pasa de 0,6 y el plano más quieto cambia 5,9 en un
segundo. Con la foto acercándose despacio hay que superponer los fotogramas: 2,5 frente a 15.
"""
FOTO_ENTERA = 0.9
"""Parte del fotograma que debe estar en la foto para darla por la misma aunque se mueva."""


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


def correlacion(a: np.ndarray, b: np.ndarray, espejo: bool) -> float:
    """Cuánto se parecen dos imágenes con el mismo encuadre, de -1 a 1, tengan el tamaño que tengan."""
    ga, gb = (cv2.resize(_gris(x), (96, 96), interpolation=cv2.INTER_AREA) for x in (a, b))
    ga = cv2.flip(ga, 1) if espejo else ga
    return float(cv2.matchTemplate(ga, gb, cv2.TM_CCOEFF_NORMED)[0, 0])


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
    directa = _en_pixeles(encaje, (alto, ancho))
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


def rato_fijo(
    foto: np.ndarray, fotogramas: Sequence[np.ndarray], centro: int, espejo: bool, ajustes: Geometria
) -> tuple[int, int]:
    """Del primero al último de los fotogramas seguidos, alrededor de `centro`, que son la misma foto.

    Un video quieto también se parece a uno de sus fotogramas, y darlo por visto con una foto perdería
    lo que se mueve. Por eso se mira el bloque que más cambia, y no la media.
    """
    grises = [cv2.GaussianBlur(_gris(f), (0, 0), 1.5) for f in fotogramas]
    capas: dict[int, tuple[np.ndarray, np.ndarray] | None] = {}

    def superpuesto(i: int) -> tuple[np.ndarray, np.ndarray] | None:
        if i not in capas:
            encaje = encajar(foto, fotogramas[i], espejo, ajustes)
            capas[i] = None
            if encaje and encaje.encuadre_b >= FOTO_ENTERA:
                _, gris, comun = _superponer(foto, fotogramas[i], encaje, espejo, 256)
                capas[i] = cv2.GaussianBlur(gris, (0, 0), 2.0), comun
        return capas[i]

    def es_la_misma(i: int) -> bool:
        todo = np.ones(grises[i].shape, bool)
        if _mayor_cambio(grises[centro], grises[i], todo) <= CAMBIO_QUIETO:
            return True
        una, otra = superpuesto(centro), superpuesto(i)
        if not una or not otra:
            return False
        return _mayor_cambio(una[0], otra[0], una[1] & otra[1]) <= CAMBIO_SUPERPUESTO

    primero = ultimo = centro
    while primero > 0 and es_la_misma(primero - 1):
        primero -= 1
    while ultimo + 1 < len(fotogramas) and es_la_misma(ultimo + 1):
        ultimo += 1
    return primero, ultimo


def _mayor_cambio(a: np.ndarray, b: np.ndarray, donde: np.ndarray, lado: int = 8) -> float:
    """La diferencia media del bloque que más cambia, sin los que casi no se ven."""
    alto, ancho = (x // lado for x in a.shape)
    diferencia = cv2.absdiff(a, b).astype(np.float32) * donde

    def por_bloque(x: np.ndarray) -> np.ndarray:
        return x[: alto * lado, : ancho * lado].reshape(alto, lado, ancho, lado).sum((1, 3))

    vistos = por_bloque(donde.astype(np.float32))
    sirven = vistos > lado * lado / 2
    return float((por_bloque(diferencia)[sirven] / vistos[sirven]).max()) if sirven.any() else np.inf


def superposiciones(
    parejas: list[tuple[np.ndarray, np.ndarray]], encaje: Encaje, espejo: bool
) -> tuple[float, float, np.ndarray | None]:
    """Fracción de A y de B ocupada por elementos que la otra copia no tiene.

    Lo último es dónde muestran las dos lo mismo, sobre el lienzo de A; None si apenas hay zona común.

    Se comparan bordes, no colores: un filtro o una recompresión altera todo el
    fotograma, mientras que un rótulo cambia los bordes de una zona concreta. Un rótulo
    opaco también tapa los bordes que había debajo, así que cada zona distinta se
    atribuye entera a una sola copia.
    """
    capas = [_superponer(a, b, encaje, espejo, 360) for a, b in parejas]
    comun = capas[0][2]
    if comun.sum() < 0.05 * comun.size:
        return 0.0, 0.0, None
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
    igual = comun.copy()
    cantidad, etiquetas, datos, _ = cv2.connectedComponentsWithStats(mascara)
    for zona in range(1, cantidad):
        area = datos[zona, cv2.CC_STAT_AREA] / comun.sum()
        if area < AREA_MINIMA:
            continue
        dentro = etiquetas == zona
        igual &= cv2.dilate(dentro.astype(np.uint8), np.ones((15, 15))) == 0
        ma, mb = movimiento_a[dentro].mean(), movimiento_b[dentro].mean()
        if min(ma, mb) < 0.5 * max(ma, mb) and max(ma, mb) > 6:
            areas[0 if ma < mb else 1] += area  # el rótulo es lo que se queda quieto
        else:
            areas[0 if bordes_a[dentro].mean() > bordes_b[dentro].mean() else 1] += area
    return min(1.0, areas[0]), min(1.0, areas[1]), igual


def en_cada_copia(
    zona: np.ndarray, encaje: Encaje, espejo: bool
) -> tuple[np.ndarray, np.ndarray]:
    """Una zona del lienzo de A, tal como cae en el fotograma de A y en el de B."""
    zona = zona.astype(np.uint8)
    propia = cv2.flip(zona, 1) if espejo else zona
    ajena = cv2.warpAffine(
        zona, _en_pixeles(encaje, zona.shape), zona.shape[::-1], flags=cv2.INTER_NEAREST
    )
    return propia, ajena


def _en_pixeles(encaje: Encaje, forma: tuple[int, ...]) -> np.ndarray:
    escala = np.diag([forma[1], forma[0], 1.0])
    return (escala @ np.vstack([encaje.matriz, [0, 0, 1]]) @ np.linalg.inv(escala))[:2]


def diferencia_de_ruido(
    parejas: Sequence[tuple[np.ndarray, np.ndarray]], encaje: Encaje, espejo: bool
) -> float | None:
    """Cuánto más varían las zonas lisas de B que las de A, en niveles de gris al cuadrado.

    Es negativo si la del grano es A, y None si no hay zonas lisas que comparar. El grano está en todas:
    si solo varían algunas, es una textura que la compresión borró de la otra, y no cuenta.

    Cada una se recorta por su lado: superponerlas suavizaría solo la que se deforma, y parecería la más
    limpia.
    """
    valores = []
    for a, b in parejas:
        a = cv2.flip(a, 1) if espejo else a
        zonas = [_recortar(a, encaje, en_a=True), _recortar(b, encaje, en_a=False)]
        lado = min(480, *(min(z.shape[:2]) for z in zonas))
        if lado < 120:
            continue
        alto, ancho = zonas[0].shape[:2]
        tamano = (round(lado * ancho / min(alto, ancho)), round(lado * alto / min(alto, ancho)))
        lisura, energia = zip(*(_por_bloques(z, tamano) for z in zonas), strict=True)
        relieve = np.maximum(*lisura)
        lisos = (relieve <= np.percentile(relieve, 40)) & (np.minimum(*energia) < RUIDO_DE_TEXTURA)
        if lisos.mean() < 0.05:
            continue
        diferencias = (energia[1] - energia[0])[lisos]
        menor, mayor = np.percentile(diferencias, [EN_CASI_TODAS, 100 - EN_CASI_TODAS])
        valores.append(float(max(menor, 0) + min(mayor, 0)))
    return float(np.median(valores)) if valores else None


def _recortar(imagen: np.ndarray, encaje: Encaje, en_a: bool) -> np.ndarray:
    """La parte que también se ve en la otra copia, con un margen por si el encaje no es exacto."""
    zona = zona_comun(encaje.matriz, en_a)
    (x0, y0), (x1, y1) = np.sort(zona, axis=0)[[1, 2]] + [[0.02, 0.02], [-0.02, -0.02]]
    alto, ancho = imagen.shape[:2]
    recorte = imagen[round(y0 * alto) : round(y1 * alto), round(x0 * ancho) : round(x1 * ancho)]
    return recorte if min(recorte.shape[:2]) else imagen


def _por_bloques(imagen: np.ndarray, tamano: tuple[int, int]) -> tuple[np.ndarray, np.ndarray]:
    """El relieve de cada bloque visto de lejos, y lo que varía de cerca."""
    gris = _gris(cv2.resize(imagen, tamano, interpolation=cv2.INTER_AREA)).astype(np.float32)
    lejos = cv2.GaussianBlur(gris, (0, 0), 3.0)
    relieve = cv2.magnitude(cv2.Sobel(lejos, cv2.CV_32F, 1, 0), cv2.Sobel(lejos, cv2.CV_32F, 0, 1))
    cerca = (gris - cv2.GaussianBlur(gris, (0, 0), 1.5)) ** 2
    rejilla = (tamano[0] // 16, tamano[1] // 16)
    return (
        cv2.resize(relieve, rejilla, interpolation=cv2.INTER_AREA),
        cv2.resize(cerca, rejilla, interpolation=cv2.INTER_AREA),
    )


def _gris(imagen: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(imagen, cv2.COLOR_BGR2GRAY)


def _energia_de_bordes(gris: np.ndarray) -> np.ndarray:
    suave = cv2.GaussianBlur(gris, (0, 0), 1.0).astype(np.float32)
    modulo = cv2.magnitude(cv2.Sobel(suave, cv2.CV_32F, 1, 0), cv2.Sobel(suave, cv2.CV_32F, 0, 1))
    return cv2.boxFilter(modulo, -1, (11, 11))
