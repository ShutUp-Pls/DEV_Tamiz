"""Mide la fidelidad de una copia.

Las cifras solo se comparan dentro de un grupo, donde todas las copias muestran lo
mismo: entre contenidos distintos, la nitidez habla de la escena y no del archivo.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from tamiz.configuracion import Calidad
from tamiz.huellas import Caja
from tamiz.medios import VIDEO, Metadatos

EFICIENCIA_CODEC = {
    "av1": 2.0, "hevc": 1.6, "vp9": 1.5, "h264": 1.0, "vp8": 0.8, "mpeg4": 0.6,
    "mpeg2video": 0.4, "webp": 1.5, "heic": 1.8, "avif": 2.2, "jpg": 1.0, "jpeg": 1.0,
    "png": 0.25, "bmp": 0.05, "gif": 0.2,
}
BITS_POR_PIXEL_BUENO = {"video": 0.10, "imagen": 2.0}
ESCALAS = (0.9, 0.8, 0.7, 0.6, 0.5, 0.42, 0.35, 0.3, 0.25)
ERROR_RELATIVO = 0.035
PENALIZACION_BANDAS = 0.1
PENALIZACION_ALTERADA = 0.05
PESO_NOMINAL = 0.25
DESVIO_DE_COLOR = 10.0


@dataclass
class Medicion:
    """`encuadre` es el área de escena visible respecto a la referencia del grupo.

    `alterada` señala un reflejo o un filtro de color que la mayoría de las copias no tiene.
    """

    pixeles: float = 0.0
    detalle: float = 1.0
    compresion: float = 0.0
    fps: float = 0.0
    superposicion: float = 0.0
    encuadre: float = 1.0
    relleno: bool = False
    alterada: bool = False
    puntaje: float = 0.0

    @property
    def pixeles_efectivos(self) -> float:
        return self.pixeles * self.detalle**2


def escala_real(fotograma: np.ndarray) -> float:
    """Menor escala a la que el fotograma se puede reducir y reconstruir sin pérdida.

    Un 540p reescalado a 1080p sobrevive al viaje de ida y vuelta por 0.5; un 1080p
    auténtico no. Se mira el error del bloque típico, para que un rótulo muy nítido
    no haga pasar por nítida toda la imagen, y relativo al contraste, para que
    tampoco lo haga un filtro.
    """
    gris = cv2.cvtColor(fotograma, cv2.COLOR_BGR2GRAY)
    alto, ancho = gris.shape
    y, x = max(0, (alto - 1024) // 2), max(0, (ancho - 1024) // 2)
    gris = gris[y : y + 1024, x : x + 1024].astype(np.float32)
    alto, ancho = gris.shape
    if min(alto, ancho) < 64:
        return 1.0
    limite = ERROR_RELATIVO * max(10.0, float(gris.std()))
    escala_previa, error_previo = 1.0, 0.0
    for escala in ESCALAS:
        tamano = (max(8, round(ancho * escala)), max(8, round(alto * escala)))
        reducido = cv2.resize(gris, tamano, interpolation=cv2.INTER_AREA)
        vuelta = cv2.resize(reducido, (ancho, alto), interpolation=cv2.INTER_CUBIC)
        rejilla = (ancho // 32, alto // 32)
        bloques = cv2.resize((gris - vuelta) ** 2, rejilla, interpolation=cv2.INTER_AREA)
        error = float(np.sqrt(np.percentile(bloques, 70)))
        if error > limite:
            avance = (limite - error_previo) / max(1e-6, error - error_previo)
            return escala_previa + avance * (escala - escala_previa)
        escala_previa, error_previo = escala, error
    return ESCALAS[-1]


def medir(
    tipo: str, metadatos: Metadatos, tamano: int, caja: Caja, detalle: float, fps_reales: float
) -> Medicion:
    util = (caja[2] - caja[0]) * (caja[3] - caja[1])
    pixeles = metadatos.ancho * metadatos.alto
    if tipo == VIDEO:
        bitrate = metadatos.bitrate or tamano * 8 / max(metadatos.duracion, 0.1)
        bits = bitrate / max(1.0, pixeles * max(fps_reales, 1.0))
    else:
        bits = tamano * 8 / max(1, pixeles)
    bits *= EFICIENCIA_CODEC.get(metadatos.codec, 1.0)
    return Medicion(
        superposicion=PENALIZACION_BANDAS * (1 - util),
        pixeles=pixeles * util,
        detalle=detalle,
        compresion=min(1.0, bits / BITS_POR_PIXEL_BUENO[tipo]),
        fps=fps_reales,
    )


def quitar_bandas(fotograma: np.ndarray, caja: Caja) -> np.ndarray:
    alto, ancho = fotograma.shape[:2]
    recorte = fotograma[
        round(caja[1] * alto) : round(caja[3] * alto), round(caja[0] * ancho) : round(caja[2] * ancho)
    ]
    return recorte if recorte.size else fotograma


def puntuar(mediciones: list[Medicion], ajustes: Calidad) -> None:
    """Asigna a cada medición un puntaje de 0 a 1 relativo a la mejor del grupo."""
    # Se comparan píxeles por área de escena: un recorte no gana por ir ampliado.
    densidades = [m.pixeles_efectivos / max(m.encuadre, 0.05) for m in mediciones]
    mejor_densidad = max(densidades, default=1.0) or 1.0
    # En una escena desenfocada el detalle no distingue el original de su versión pequeña;
    # la resolución nominal pesa lo justo para no tirar el original en ese empate.
    nominales = [m.pixeles / max(m.encuadre, 0.05) for m in mediciones]
    mejor_nominal = max(nominales, default=1.0) or 1.0
    mejor_fps = max((m.fps for m in mediciones), default=0.0)
    total = (
        ajustes.peso_detalle + ajustes.peso_limpieza
        + ajustes.peso_compresion + ajustes.peso_fluidez
    )
    for medicion, densidad, nominal in zip(mediciones, densidades, nominales, strict=True):
        detalle = (1 - PESO_NOMINAL) * (densidad / mejor_densidad) ** 0.5
        detalle += PESO_NOMINAL * (nominal / mejor_nominal) ** 0.5
        fluidez = min(1.0, medicion.fps / min(mejor_fps, 30.0)) if mejor_fps else 1.0
        limpieza = 1.0 - min(1.0, medicion.superposicion / ajustes.superposicion_maxima)
        limpieza = 0.0 if medicion.relleno else limpieza
        medicion.puntaje = (
            ajustes.peso_detalle * detalle
            + ajustes.peso_limpieza * limpieza
            + ajustes.peso_compresion * medicion.compresion**0.5
            + ajustes.peso_fluidez * fluidez
        ) / total - PENALIZACION_ALTERADA * medicion.alterada


def tono(fotogramas: list[np.ndarray]) -> np.ndarray:
    """Media y contraste de cada canal: suficiente para notar un filtro."""
    medias = [np.concatenate([x.ravel() for x in cv2.meanStdDev(f)]) for f in fotogramas]
    return np.mean(medias, axis=0)


def marcar_alteradas(
    mediciones: list[Medicion], espejos: list[bool], tonos: list[np.ndarray | None]
) -> None:
    """Sin el original delante, lo raro es lo que solo hace una minoría.

    `espejos` y `tonos` son respecto a la referencia; un tono es None si el encuadre
    cambia demasiado para comparar colores.
    """
    reflejadas = sum(espejos)
    minoria_reflejada = 2 * reflejadas < len(espejos)
    empate = 2 * reflejadas == len(espejos)
    for medicion, espejo in zip(mediciones, espejos, strict=True):
        medicion.alterada = not empate and espejo == minoria_reflejada
    conocidos = [t for t in tonos if t is not None]
    if len(conocidos) < 3:
        return
    tipico = np.median(conocidos, axis=0)
    for medicion, propio in zip(mediciones, tonos, strict=True):
        if propio is not None and np.abs(propio - tipico).max() > DESVIO_DE_COLOR:
            medicion.alterada = True
