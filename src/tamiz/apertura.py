"""Abre un archivo fuera del navegador: los videos en VLC si está; lo demás, donde diga el sistema."""

from __future__ import annotations

import mimetypes
import shutil
import subprocess
import sys
from pathlib import Path

from tamiz.errores import ErrorOperacion

# Un lanzador que falla lo hace enseguida; un reproductor sigue abierto y no hay que esperarlo.
ESPERA_S = 1.5


def _orden(ruta: Path, tipo: str) -> list[str]:
    vlc = shutil.which("vlc") if tipo == "video" else None
    if vlc:
        return [vlc, "--started-from-file", str(ruta)]
    # El sistema elige el programa por la extensión, y la de un archivo descargado puede mentir:
    # una imagen llamada «.html» se abriría como página.
    genero = mimetypes.guess_type(ruta.name)[0] or ""
    if not genero.startswith(("video/", "image/")) or "svg" in genero:
        raise ErrorOperacion(f"{ruta.name} no se abre: su extensión no es de imagen ni de video.")
    lanzador = shutil.which("open" if sys.platform == "darwin" else "xdg-open")
    if lanzador is None:
        raise ErrorOperacion("No se encontró con qué abrir archivos en este equipo.")
    return [lanzador, str(ruta)]


def abrir(ruta: Path, tipo: str) -> None:
    orden = _orden(ruta, tipo)
    # En sesión propia: cerrar Tamiz no cierra lo que se haya abierto.
    proceso = subprocess.Popen(
        orden, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        fallo = proceso.wait(ESPERA_S)
    except subprocess.TimeoutExpired:
        return
    if fallo:
        raise ErrorOperacion(f"{Path(orden[0]).name} no pudo abrir {ruta.name}.")
