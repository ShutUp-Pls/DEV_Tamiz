"""Busca en el dataset lo que se parece por significado a unos ejemplos o a una frase."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import numpy as np

from tamiz.almacen import Almacen
from tamiz.configuracion import Semantica
from tamiz.errores import ErrorMedio, ErrorTamiz
from tamiz.indexado import recorrer
from tamiz.medios import detectar_tipo, sondear_video
from tamiz.semantica import comprobar_torch

VECINOS = 3
PERCENTIL_UMBRAL = 10


def _afinidad(consulta: np.ndarray, ejemplos: np.ndarray, excluir_propio: bool = False) -> np.ndarray:
    """Media de los vecinos más cercanos.

    Frente a un centroide con radio máximo, admite ejemplos de varios tipos y no
    se rompe porque uno de ellos sea raro.
    """
    similitudes = consulta @ ejemplos.T
    if excluir_propio:
        np.fill_diagonal(similitudes, -np.inf)
    vecinos = min(VECINOS, len(ejemplos) - excluir_propio)
    return np.sort(similitudes, axis=1)[:, -vecinos:].mean(axis=1)


def umbral_de(ejemplos: np.ndarray) -> float:
    """El que superan casi todos los ejemplos al compararlos con los demás."""
    if len(ejemplos) < 3:
        return -1.0
    return float(np.percentile(_afinidad(ejemplos, ejemplos, True), PERCENTIL_UMBRAL))


def _resumir(vectores: np.ndarray) -> np.ndarray:
    media = vectores.mean(axis=0)
    return media / np.linalg.norm(media)


def atraer(
    almacen: Almacen, ajustes: Semantica, ejemplos: Path | None, texto: str | None,
    maximo: int, umbral: float | None,
) -> Iterator[tuple[float, str]]:
    comprobar_torch()
    from tamiz.semantica.incrustador import RedDeTexto, incrustar_archivos

    if ejemplos is not None and not ejemplos.is_dir():
        raise ErrorTamiz(f"No existe la carpeta de ejemplos {ejemplos}")
    red = RedDeTexto(ajustes)
    archivos = almacen.archivos()
    vectores = incrustar_archivos(almacen, archivos, red.imagenes, ajustes.modelo_texto, ajustes)
    if not vectores:
        return
    contenidos = list(vectores)
    matriz = np.stack([_resumir(vectores[c]) for c in contenidos])
    if texto is not None:
        puntos = (matriz @ red.textos([texto]).T)[:, 0]
        umbral = -1.0 if umbral is None else umbral
    else:
        assert ejemplos is not None
        muestras = _incrustar_ejemplos(ejemplos, red, ajustes)
        puntos = _afinidad(matriz, muestras)
        umbral = umbral_de(muestras) if umbral is None else umbral
    por_contenido = dict(zip(contenidos, puntos.tolist(), strict=True))
    elegidos = sorted(
        ((por_contenido[a.contenido], a.ruta) for a in archivos if a.contenido in por_contenido),
        key=lambda x: (-x[0], x[1]),
    )
    yield from (e for e in elegidos[:maximo] if e[0] >= umbral)


def _incrustar_ejemplos(carpeta: Path, red, ajustes: Semantica) -> np.ndarray:
    from tamiz.medios import IMAGEN, leer_fotogramas

    resumenes = []
    for ruta in recorrer(carpeta):
        tipo = detectar_tipo(ruta)
        if tipo is None:
            continue
        try:
            duracion = 0.0 if tipo == IMAGEN else sondear_video(ruta).duracion
            tiempos = [duracion * parte for parte in (0.2, 0.5, 0.8)] if duracion else [0.0]
            resumenes.append(_resumir(red.imagenes(leer_fotogramas(ruta, tipo, tiempos))))
        except ErrorMedio:
            continue
    if not resumenes:
        raise ErrorTamiz(f"No hay ejemplos legibles en {carpeta}")
    return np.stack(resumenes)
