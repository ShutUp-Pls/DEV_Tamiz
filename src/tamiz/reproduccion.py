"""Hace que se vea en el navegador lo que él no sabe decodificar.

Los navegadores leen pocos formatos: ni HEVC (lo que da TikTok), ni AVI, WMV, FLV, TS o GIF como
video. ffmpeg lleva los mismos decodificadores que VLC, así que se convierte con él lo que haga falta.

Se convierte por trozos cortos y solo los que se van a ver: un compilado de una hora empieza igual de
rápido que un clip, y se puede saltar a cualquier punto. El archivo original no se toca.
"""

from __future__ import annotations

import itertools
import os
import subprocess
import tempfile
import threading
from pathlib import Path

from tamiz.almacen import Almacen, Archivo
from tamiz.errores import ErrorMedio
from tamiz.medios import saltar

PASO_S = 4.0
"""Lo que dura cada trozo."""
LADO_MAXIMO = 1920
MAXIMO_GUARDADO = 2 << 30
REVISAR_CADA = 200
TIPO = 'video/mp4; codecs="avc1.640033"'
CARPETA = "reproducibles"

_turno = threading.Semaphore(max(2, (os.cpu_count() or 4) // 2))
_hechos = itertools.count(1)


def trozo(almacen: Almacen, archivo: Archivo, numero: int) -> Path | None:
    """El trozo `numero` en MP4 fragmentado, sin sonido. None si el video acaba antes."""
    guardado = almacen.directorio / CARPETA / archivo.contenido / f"{numero}.mp4"
    if guardado.is_file():
        os.utime(guardado)
        return guardado
    with _turno:
        if not guardado.is_file():
            datos = _convertir(almacen.ruta_absoluta(archivo), numero * PASO_S)
            if b"moof" not in datos:
                return None
            _guardar(guardado, datos)
            if next(_hechos) % REVISAR_CADA == 0:
                recortar_guardado(almacen)
    return guardado


def _convertir(ruta: Path, inicio: float) -> bytes:
    escala = (
        f"scale=w='min(iw,{LADO_MAXIMO})':h='min(ih,{LADO_MAXIMO})'"
        ":force_original_aspect_ratio=decrease:force_divisible_by=2"
    )
    entrada, sobra = saltar(ruta, inicio)
    orden = [
        "ffmpeg", "-v", "error", "-nostdin", "-threads", "4", *entrada,
        "-ss", f"{sobra:.3f}", "-t", f"{PASO_S:.3f}", "-map", "0:v:0", "-vf", escala,
        "-c:v", "libx264", "-preset", "ultrafast",
        "-crf", "20", "-bf", "0", "-threads", "2", "-pix_fmt", "yuv420p",
        "-movflags", "frag_keyframe+empty_moov+default_base_moof", "-f", "mp4", "-",
    ]
    try:
        proceso = subprocess.run(orden, capture_output=True, timeout=120, check=False)
    except subprocess.TimeoutExpired as error:
        raise ErrorMedio("tiempo de conversión agotado") from error
    if proceso.returncode and b"moof" not in proceso.stdout:
        raise ErrorMedio("ffmpeg no pudo convertirlo")
    return proceso.stdout


def _guardar(destino: Path, datos: bytes) -> None:
    """De una vez: otra petición podría estar leyendo el mismo trozo."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destino.parent, delete=False) as provisional:
        provisional.write(datos)
    Path(provisional.name).replace(destino)


def recortar_guardado(almacen: Almacen, maximo: int = MAXIMO_GUARDADO) -> None:
    """Quita los trozos que hace más tiempo que no se ven. Se rehacen solos si vuelven a hacer falta."""
    trozos = []
    for ruta in (almacen.directorio / CARPETA).glob("*/*"):
        estado = ruta.stat()
        trozos.append((estado.st_mtime, estado.st_size, ruta))
    ocupado = 0
    for _, tamano, ruta in sorted(trozos, reverse=True, key=lambda t: t[0]):
        ocupado += tamano
        if ocupado > maximo:
            ruta.unlink(missing_ok=True)
