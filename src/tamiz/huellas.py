"""Huellas perceptuales multirregión.

Cada fotograma genera varios hashes de 64 bits, uno por región. Comparar regiones
distintas entre sí (el centro de A contra B completo) permite reconocer recortes,
bandas y cambios de formato 16:9 <-> 9:16 que un pHash global no ve.

Una vez por segundo se añade una rejilla densa de recortes posibles. Con solo las
regiones fijas, un recorte cualquiera del 70-95 % queda a distancia <= 7 de alguna
región el 6 % de las veces; con la rejilla, el 68 %.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

import cv2
import numpy as np

from tamiz.medios import LADO_HUELLA, Metadatos

VERSION = 3
LADO_DCT = 32
DESVIACION_MINIMA = 6.0
MUESTRAS_PLANTILLA = 8
REGIONES = ("completo", "centro", "arriba", "abajo", "cuadrado", "opuesto")
COMPLETO = 0
PRIMERA_DENSA = len(REGIONES)

Caja = tuple[float, float, float, float]
SIN_RECORTE: Caja = (0.0, 0.0, 1.0, 1.0)


def _matriz_dct(n: int) -> np.ndarray:
    k, i = np.arange(n)[:, None], np.arange(n)[None, :]
    return np.cos(np.pi * (2 * i + 1) * k / (2 * n)).astype(np.float32)


def _frecuencias_bajas(cantidad: int) -> tuple[np.ndarray, np.ndarray]:
    """Las `cantidad` frecuencias más bajas sin la continua, que no aporta información."""
    pares = [(u, v) for u in range(LADO_DCT) for v in range(LADO_DCT) if u or v]
    pares.sort(key=lambda p: (p[0] ** 2 + p[1] ** 2, p[0]))
    u, v = zip(*pares[:cantidad], strict=True)
    return np.array(u), np.array(v)


_DCT = _matriz_dct(LADO_DCT)
_U, _V = _frecuencias_bajas(64)
_SIGNO_ESPEJO = np.where(_V % 2 == 1, -1.0, 1.0).astype(np.float32)
_PESOS = np.uint64(1) << np.arange(64, dtype=np.uint64)


def distancia(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.bitwise_count(np.bitwise_xor(a, b))


@dataclass
class Firma:
    """Huella de un archivo. `hashes` y `espejos` tienen forma (regiones, muestras).

    `densos` tiene forma (recortes, muestras / paso_denso).
    """

    fps: float
    hashes: np.ndarray
    espejos: np.ndarray
    validos: np.ndarray
    densos: np.ndarray
    densos_validos: np.ndarray
    paso_denso: int = 1
    caja: Caja = SIN_RECORTE

    @property
    def muestras(self) -> int:
        return self.hashes.shape[1]

    @property
    def utiles(self) -> np.ndarray:
        return self.validos[COMPLETO]

    def a_bytes(self) -> bytes:
        destino = io.BytesIO()
        np.savez_compressed(
            destino, fps=self.fps, hashes=self.hashes, espejos=self.espejos,
            validos=self.validos, densos=self.densos, densos_validos=self.densos_validos,
            paso_denso=self.paso_denso, caja=np.array(self.caja),
        )
        return destino.getvalue()

    @staticmethod
    def desde_bytes(datos: bytes) -> Firma:
        with np.load(io.BytesIO(datos), allow_pickle=False) as z:
            caja = tuple(float(x) for x in z["caja"])
            return Firma(
                float(z["fps"]), z["hashes"], z["espejos"], z["validos"], z["densos"],
                z["densos_validos"], int(z["paso_denso"]), caja,
            )


def hash_lote(parches: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """pHash de (n, 32, 32) y el de su reflejo horizontal.

    Reflejar una imagen solo cambia el signo de las frecuencias horizontales
    impares de su DCT, así que el hash espejado sale gratis.
    """
    coeficientes = (_DCT @ parches.astype(np.float32) @ _DCT.T)[:, _U, _V]
    return _binarizar(coeficientes), _binarizar(coeficientes * _SIGNO_ESPEJO)


def _binarizar(coeficientes: np.ndarray) -> np.ndarray:
    bits = coeficientes > np.median(coeficientes, axis=1, keepdims=True)
    return (bits * _PESOS).sum(axis=1, dtype=np.uint64)


def detectar_caja(fotogramas: np.ndarray, tolerancia: float = 5.0) -> Caja:
    """Zona con contenido: sin bandas de color uniforme ni plantillas fijas alrededor.

    Se decide con el video entero: fotograma a fotograma, una escena oscura
    recortaría distinto que la siguiente y rompería la comparación.
    """
    paso = max(1, len(fotogramas) // 60)
    muestra = fotogramas[::paso].astype(np.float32)
    filas = muestra.transpose(1, 0, 2).reshape(LADO_HUELLA, -1).std(axis=1) > tolerancia
    columnas = muestra.transpose(2, 0, 1).reshape(LADO_HUELLA, -1).std(axis=1) > tolerancia
    if not filas.any() or not columnas.any():
        return SIN_RECORTE
    y0, y1 = np.flatnonzero(filas)[[0, -1]].tolist()
    x0, x1 = np.flatnonzero(columnas)[[0, -1]].tolist()
    if y1 - y0 < LADO_HUELLA // 6 or x1 - x0 < LADO_HUELLA // 6:
        return SIN_RECORTE
    if len(muestra) >= MUESTRAS_PLANTILLA:
        dx0, dy0, dx1, dy1 = _ventana_movil(muestra[:, y0 : y1 + 1, x0 : x1 + 1])
        x0, x1, y0, y1 = x0 + dx0, x0 + dx1, y0 + dy0, y0 + dy1
    margen = 1 / LADO_HUELLA
    return (
        0.0 if x0 == 0 else (x0 + 0.5) * margen,
        0.0 if y0 == 0 else (y0 + 0.5) * margen,
        1.0 if x1 == LADO_HUELLA - 1 else (x1 + 0.5) * margen,
        1.0 if y1 == LADO_HUELLA - 1 else (y1 + 0.5) * margen,
    )


def _ventana_movil(muestra: np.ndarray) -> tuple[int, int, int, int]:
    """Rectángulo que se mueve dentro de un marco congelado (primer y último píxel).

    Alguien moviéndose ante una cámara fija también deja un entorno quieto, pero su
    silueta apenas roza los lados del rectángulo; un video incrustado los llena.
    """
    alto, ancho = muestra.shape[1:]
    movil = muestra.std(axis=0) > 5.0
    todo = (0, 0, ancho - 1, alto - 1)
    filas = np.flatnonzero(movil.mean(axis=1) > 0.05)
    columnas = np.flatnonzero(movil.mean(axis=0) > 0.05)
    if not len(filas) or not len(columnas):
        return todo
    (y0, y1), (x0, x1) = filas[[0, -1]].tolist(), columnas[[0, -1]].tolist()
    if min(y1 - y0, x1 - x0) < LADO_HUELLA // 6:
        return todo
    dentro = movil[y0 : y1 + 1, x0 : x1 + 1]
    lados = [
        (y0 > 1, dentro[1]), (y1 < alto - 2, dentro[-2]),
        (x0 > 1, dentro[:, 1]), (x1 < ancho - 2, dentro[:, -2]),
    ]
    if any(recortado and linea.mean() < 0.6 for recortado, linea in lados):
        return todo
    return x0, y0, x1, y1


def cajas_regiones(aspecto: float) -> list[Caja]:
    """Regiones relativas al contenido, según su relación ancho/alto."""
    if aspecto >= 1:
        cuadrado = _franja_vertical(1 / aspecto)
        opuesto = _franja_vertical(min(1.0, (9 / 16) / aspecto))
    else:
        cuadrado = _franja_horizontal(aspecto)
        opuesto = _franja_horizontal(min(1.0, aspecto / (16 / 9)))
    return [
        SIN_RECORTE,
        (0.125, 0.125, 0.875, 0.875),
        (0.0, 0.0, 1.0, 0.7),
        (0.0, 0.3, 1.0, 1.0),
        cuadrado,
        opuesto,
    ]


def cajas_densas(aspecto: float) -> list[Caja]:
    """Recortes del 70, 80 y 90 % en 5x5 posiciones, y franjas de otro formato descentradas."""
    cajas = [
        (x, y, x + lado, y + lado)
        for lado in (0.9, 0.8, 0.7)
        for x in np.linspace(0, 1 - lado, 5).tolist()
        for y in np.linspace(0, 1 - lado, 5).tolist()
    ]
    franja = _franja_vertical if aspecto >= 1 else _franja_horizontal
    mayor = max(aspecto, 1 / aspecto)
    for formato, posiciones in ((1.0, (0.0, 1.0)), (9 / 16, (0.0, 0.25, 0.75, 1.0))):
        cajas += [franja(min(1.0, formato / mayor), p) for p in posiciones]
    return cajas


def _franja_vertical(ancho: float, posicion: float = 0.5) -> Caja:
    x = posicion * (1 - ancho)
    return (x, 0.0, x + ancho, 1.0)


def _franja_horizontal(alto: float, posicion: float = 0.5) -> Caja:
    y = posicion * (1 - alto)
    return (0.0, y, 1.0, y + alto)


def _recortar(fotogramas: np.ndarray, caja: Caja) -> np.ndarray:
    alto, ancho = fotogramas.shape[1:]
    x0, y0 = round(caja[0] * ancho), round(caja[1] * alto)
    x1, y1 = max(x0 + 8, round(caja[2] * ancho)), max(y0 + 8, round(caja[3] * alto))
    return fotogramas[:, y0:y1, x0:x1]


def componer(externa: Caja, interna: Caja) -> Caja:
    ancho, alto = externa[2] - externa[0], externa[3] - externa[1]
    return (
        externa[0] + interna[0] * ancho, externa[1] + interna[1] * alto,
        externa[0] + interna[2] * ancho, externa[1] + interna[3] * alto,
    )


def _hashes_de(
    fotogramas: np.ndarray, cajas: list[Caja]
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    normales, espejos, validos = [], [], []
    for caja in cajas:
        parches = np.stack([
            cv2.resize(f, (LADO_DCT, LADO_DCT), interpolation=cv2.INTER_AREA)
            for f in _recortar(fotogramas, caja)
        ]).astype(np.float32)
        normal, espejo = hash_lote(parches)
        normales.append(normal)
        espejos.append(espejo)
        validos.append(parches.reshape(len(parches), -1).std(axis=1) > DESVIACION_MINIMA)
    return np.stack(normales), np.stack(espejos), np.stack(validos)


def calcular_firma(fotogramas: np.ndarray, fps: float, metadatos: Metadatos) -> Firma:
    caja = detectar_caja(fotogramas)
    ancho = max(1.0, metadatos.ancho * (caja[2] - caja[0]))
    alto = max(1.0, metadatos.alto * (caja[3] - caja[1]))
    aspecto = ancho / alto
    hashes, espejos, validos = _hashes_de(
        fotogramas, [componer(caja, r) for r in cajas_regiones(aspecto)]
    )
    paso = max(1, round(fps))
    densos, _, densos_validos = _hashes_de(
        fotogramas[::paso], [componer(caja, r) for r in cajas_densas(aspecto)]
    )
    return Firma(fps, hashes, espejos, validos, densos, densos_validos, paso, caja)


def firma_de_zona(fotogramas: np.ndarray, fps: float, caja: Caja) -> Firma:
    """Firma de una sola región, para comparar zonas ya localizadas por otros medios."""
    hashes, espejos, validos = _hashes_de(fotogramas, [caja])
    nada = np.empty((0, 0))
    return Firma(
        fps, hashes, espejos, validos, nada.astype(np.uint64), nada.astype(bool),
        max(1, round(fps)), caja,
    )
