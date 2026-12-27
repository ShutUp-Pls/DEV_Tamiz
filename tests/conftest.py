"""Medios sintéticos: escenas con textura y movimiento propios, sin archivos en el repositorio."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import cv2
import numpy as np
import pytest

# Antes de importar Tamiz: las pruebas nunca deben usar la papelera de quien las ejecuta.
PAPELERA = Path(tempfile.mkdtemp(prefix="tamiz-papelera-"))
os.environ["XDG_DATA_HOME"] = str(PAPELERA)

from tamiz import cli, compilados, grupos  # noqa: E402
from tamiz.almacen import Almacen, Ficha  # noqa: E402

FPS = 12
ANCHO, ALTO = 640, 360


def lienzo(semilla: int, alto: int = 700, ancho: int = 1100) -> np.ndarray:
    """Ruido a varias escalas con figuras nítidas: rico en detalle y único por semilla."""
    azar = np.random.default_rng(semilla)
    imagen = np.zeros((alto, ancho, 3), np.float32)
    for celdas, peso in ((4, 90), (12, 60), (40, 40), (140, 25)):
        ruido = azar.uniform(-1, 1, (celdas, celdas, 3)).astype(np.float32)
        imagen += peso * cv2.resize(ruido, (ancho, alto), interpolation=cv2.INTER_CUBIC)
    imagen = np.clip(imagen + 128, 0, 255).astype(np.uint8)
    for _ in range(60):
        centro = (int(azar.integers(ancho)), int(azar.integers(alto)))
        color = tuple(int(c) for c in azar.integers(0, 255, 3))
        cv2.circle(imagen, centro, int(azar.integers(8, 45)), color, int(azar.choice([-1, 3])))
    return imagen


def escena(semilla: int, segundos: float = 8.0) -> np.ndarray:
    """Cámara que recorre un lienzo con cambios de ritmo y un objeto que lo cruza."""
    azar = np.random.default_rng(semilla + 1000)
    fondo = lienzo(semilla)
    cantidad = int(segundos * FPS)
    t = np.linspace(0, 1, cantidad)
    fases = azar.uniform(0, 6.28, 4)
    x = (np.sin(5 * t + fases[0]) + 1) / 2 * (fondo.shape[1] - ANCHO - 1)
    y = (np.sin(7 * t + fases[1]) + 1) / 2 * (fondo.shape[0] - ALTO - 1)
    ox = (np.sin(9 * t + fases[2]) + 1) / 2 * ANCHO
    oy = (np.sin(6 * t + fases[3]) + 1) / 2 * ALTO
    fotogramas = []
    for i in range(cantidad):
        cuadro = fondo[int(y[i]) : int(y[i]) + ALTO, int(x[i]) : int(x[i]) + ANCHO].copy()
        cv2.rectangle(cuadro, (int(ox[i]) - 40, int(oy[i]) - 40), (int(ox[i]) + 40, int(oy[i]) + 40),
                      (20, 20, 230), -1)
        fotogramas.append(cuadro)
    return np.stack(fotogramas)


def guardar_video(ruta: Path, fotogramas: np.ndarray, crf: int = 20, filtro: str = "null") -> None:
    alto, ancho = fotogramas.shape[1:3]
    ruta.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
         "-s", f"{ancho}x{alto}", "-r", str(FPS), "-i", "-", "-vf", filtro, "-c:v", "libx264",
         "-preset", "ultrafast", "-threads", "2", "-crf", str(crf), "-pix_fmt", "yuv420p", str(ruta)],
        input=fotogramas.tobytes(), check=True,
    )


@pytest.fixture(scope="session")
def dataset_analizado(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Dos escenas con copias, una sin ellas, y nombres repetidos en carpetas distintas."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("hace falta ffmpeg")
    raiz = tmp_path_factory.mktemp("dataset")
    a, b, c = escena(1), escena(2), escena(3)
    guardar_video(raiz / "ig/video.mp4", a, 18)
    guardar_video(raiz / "tiktok/video.mp4", a, 32, "scale=320:-2")
    guardar_video(raiz / "tiktok/marca.mp4", a, 22, "drawbox=x=40:y=30:w=150:h=50:color=white:t=fill")
    guardar_video(raiz / "x/fragmento.mp4", a[24:72], 24)
    guardar_video(raiz / "x/b.mp4", b, 18)
    guardar_video(raiz / "x/b_espejo.mp4", b, 26, "hflip,scale=400:-2")
    guardar_video(raiz / "x/unico.mp4", c, 20)
    foto = lienzo(9)[:480, :800]
    cv2.imwrite(str(raiz / "foto.jpg"), foto)
    reducida = cv2.resize(foto, (400, 240), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(raiz / "foto_baja.jpg"), reducida)
    cv2.imwrite(str(raiz / "otra.jpg"), lienzo(10)[:480, :800])
    shutil.copy(raiz / "foto.jpg", raiz / "x/foto.png")
    (raiz / "notas.txt").write_text("esto no es un medio")
    (raiz / "roto.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
    assert cli.principal(["analizar", str(raiz)]) == 0
    return raiz


@pytest.fixture
def dataset(dataset_analizado: Path, tmp_path: Path) -> Path:
    """Copia desechable del dataset ya analizado."""
    destino = tmp_path / "dataset"
    shutil.copytree(dataset_analizado, destino)
    return destino


@pytest.fixture(scope="session", autouse=True)
def papelera() -> Iterator[Path]:
    yield PAPELERA / "Trash/files"
    shutil.rmtree(PAPELERA)


@pytest.fixture
def almacen(dataset: Path) -> Almacen:
    return Almacen(dataset)


def cortar(fotogramas, desde, hasta):
    return fotogramas[int(desde * FPS) : int(hasta * FPS)]


@pytest.fixture(scope="session")
def con_compilados_analizado(tmp_path_factory) -> Path:
    """`suma` monta A y B, un fundido a negro y un trozo de C, cuyo original no está."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("hace falta ffmpeg")
    raiz = tmp_path_factory.mktemp("compilados")
    a, b, c = escena(1), escena(2), escena(3)
    negro = np.zeros_like(cortar(a, 0, 2))
    suma = np.concatenate([cortar(a, 1, 6), cortar(b, 2, 7), negro, cortar(c, 0, 4)])
    guardar_video(raiz / "suma.mp4", suma, 22)
    guardar_video(raiz / "a.mp4", a, 18)
    guardar_video(raiz / "a_baja.mp4", a, 30, "scale=400:-2")
    guardar_video(raiz / "a_trozo.mp4", cortar(a, 3, 8), 18)
    guardar_video(raiz / "b.mp4", b, 18)
    assert cli.principal(["analizar", str(raiz)]) == 0
    return raiz


@pytest.fixture(scope="session")
def con_fotos_analizado(tmp_path_factory) -> Path:
    """`suma` monta A, una foto fija, B, una foto que se acerca y un plano quieto donde algo se mueve."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("hace falta ffmpeg")
    raiz = tmp_path_factory.mktemp("fotos")
    a, b = escena(1), escena(2)
    fija, cercana, fondo = (lienzo(n)[:720, :1100] for n in (21, 22, 23))
    reducida = cv2.resize(fija, (ANCHO, ALTO), interpolation=cv2.INTER_AREA)
    acercada = []
    for i in range(3 * FPS):
        parte = 1 - 0.004 * i
        alto, ancho = round(parte * cercana.shape[0]), round(parte * cercana.shape[1])
        y, x = (cercana.shape[0] - alto) // 2, (cercana.shape[1] - ancho) // 2
        trozo = cercana[y : y + alto, x : x + ancho]
        acercada.append(cv2.resize(trozo, (ANCHO, ALTO), interpolation=cv2.INTER_AREA))
    quieto = np.stack([cv2.resize(fondo, (ANCHO, ALTO), interpolation=cv2.INTER_AREA)] * 4 * FPS)
    for i, cuadro in enumerate(quieto):
        cv2.circle(cuadro, (300 + i, 180), 12, (0, 0, 255), -1)
    suma = np.concatenate([
        cortar(a, 1, 6), np.stack([reducida] * 4 * FPS), cortar(b, 2, 7), np.stack(acercada), quieto,
    ])
    guardar_video(raiz / "suma.mp4", suma, 22)
    guardar_video(raiz / "a.mp4", a, 18)
    guardar_video(raiz / "b.mp4", b, 18)
    cv2.imwrite(str(raiz / "fija.jpg"), fija)
    cv2.imwrite(str(raiz / "cercana.png"), cercana)
    cv2.imwrite(str(raiz / "de_a.png"), a[40])
    cv2.imwrite(str(raiz / "del_plano.png"), quieto[24])
    assert cli.principal(["analizar", str(raiz)]) == 0
    return raiz


@pytest.fixture
def con_fotos(con_fotos_analizado: Path, tmp_path: Path) -> Almacen:
    destino = tmp_path / "dataset"
    shutil.copytree(con_fotos_analizado, destino)
    return Almacen(destino)


@pytest.fixture(scope="session")
def con_fotogramas_analizado(tmp_path_factory) -> Path:
    """Imágenes sacadas de un video, junto a otras que no lo son."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("hace falta ffmpeg")
    raiz = tmp_path_factory.mktemp("fotogramas")
    a, b = escena(1), escena(2)
    guardar_video(raiz / "a.mp4", a, 18)
    guardar_video(raiz / "a_baja.mp4", a, 28, "scale=400:-2")
    guardar_video(raiz / "b.mp4", b, 18)
    # El fotograma 40 es el segundo 3,33, que no cae en ninguna muestra de las huellas.
    cv2.imwrite(str(raiz / "captura.png"), a[40])
    reducida = cv2.resize(a[40], (320, 180), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(raiz / "captura_baja.jpg"), reducida)
    cv2.imwrite(str(raiz / "de_b.jpg"), cv2.flip(b[70], 1))
    cv2.imwrite(str(raiz / "ajena.jpg"), lienzo(10)[:480, :800])
    assert cli.principal(["analizar", str(raiz)]) == 0
    return raiz


@pytest.fixture
def mixto(con_fotogramas_analizado: Path, tmp_path: Path) -> Almacen:
    destino = tmp_path / "dataset"
    shutil.copytree(con_fotogramas_analizado, destino)
    return Almacen(destino)


@pytest.fixture
def raiz(con_compilados_analizado: Path, tmp_path: Path) -> Path:
    destino = tmp_path / "dataset"
    shutil.copytree(con_compilados_analizado, destino)
    return destino


@pytest.fixture
def indice(raiz: Path) -> Almacen:
    return Almacen(raiz)


def fichas(almacen: Almacen) -> dict[str, Ficha]:
    return {f.archivo.ruta: f for g in grupos.todos(almacen).values() for f in g.fichas}


def cobertura(almacen: Almacen, ruta: str = "suma.mp4") -> compilados.Cobertura:
    todas = fichas(almacen)
    (unica,) = compilados.cubrir(almacen, [todas[ruta]], list(todas.values())).values()
    return unica
