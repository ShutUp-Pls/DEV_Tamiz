import os
import subprocess
from pathlib import Path

import pytest
from conftest import FPS, escena, guardar_video

from tamiz import reproduccion
from tamiz.almacen import Almacen
from tamiz.errores import ErrorMedio
from tamiz.medios import leer_fotograma
from tamiz.web.servidor import crear_app

BASE = "http://127.0.0.1:8051"


def fotogramas(ruta: Path) -> int:
    orden = ["ffprobe", "-v", "error", "-count_frames", "-show_entries",
             "stream=codec_name,nb_read_frames", "-of", "csv=p=0", str(ruta)]
    codec, cuantos = subprocess.run(orden, capture_output=True, text=True, check=True).stdout.split(",")
    assert codec == "h264"
    return int(cuantos)


def test_se_convierte_por_trozos_y_se_guardan(almacen: Almacen):
    cliente = crear_app(almacen, 8051).test_client()
    video = almacen.archivo_por_ruta("x/b_espejo.mp4")
    datos = cliente.get(f"/api/archivos/{video.id}/conversion", base_url=BASE).json
    assert datos["duracion"] == pytest.approx(8, abs=0.1) and datos["codec"] == "h264"
    origen = {"Origin": "http://localhost:8051"}
    r = cliente.get(f"/trozo/{video.id}/1", base_url=BASE, headers=origen)
    assert r.mimetype == "video/mp4" and b"moof" in r.data
    # La página lo pide por el otro nombre local, pero ninguna otra web puede leerlo.
    assert r.headers["Access-Control-Allow-Origin"] == origen["Origin"]
    r = cliente.get(f"/trozo/{video.id}/1", base_url=BASE, headers={"Origin": "http://malo.example"})
    assert "Access-Control-Allow-Origin" not in r.headers
    assert cliente.get(f"/trozo/{video.id}/2", base_url=BASE).status_code == 204, "ahí ya no hay video"
    assert cliente.get("/trozo/99999/0", base_url=BASE).status_code == 404
    cuenta = [fotogramas(reproduccion.trozo(almacen, video, n)) for n in (0, 1)]
    assert cuenta == [4 * FPS, 4 * FPS], "ni falta ni se repite ninguno entre un trozo y otro"


def test_lo_guardado_no_crece_sin_limite(almacen: Almacen):
    video = almacen.archivo_por_ruta("x/b.mp4")
    primero, segundo = (reproduccion.trozo(almacen, video, n) for n in (0, 1))
    os.utime(primero, (1, 1))
    reproduccion.recortar_guardado(almacen, maximo=segundo.stat().st_size)
    assert not primero.exists() and segundo.exists()
    assert reproduccion.trozo(almacen, video, 0) == primero, "si vuelve a hacer falta, se rehace"


def test_un_archivo_estropeado_lo_dice(almacen: Almacen):
    roto = almacen.archivo_por_ruta("roto.mp4")
    with pytest.raises(ErrorMedio):
        reproduccion.trozo(almacen, roto, 0)


def test_un_ts_se_lee_desde_cualquier_punto(tmp_path: Path):
    """No lleva índice: al saltar entre dos fotogramas clave no salía ninguna imagen."""
    guardar_video(tmp_path / "a.mp4", escena(1), 20)
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(tmp_path / "a.mp4"), "-c", "copy",
                    str(tmp_path / "a.ts")], check=True)
    for segundo in (3.0, 7.0):
        ts, mp4 = (leer_fotograma(tmp_path / n, "video", segundo).astype(int) for n in ("a.ts", "a.mp4"))
        assert abs(ts - mp4).mean() < 1
