import sys
from pathlib import Path

import pytest

from tamiz import apertura
from tamiz.errores import ErrorOperacion


@pytest.fixture
def programas(tmp_path: Path, monkeypatch):
    """Un equipo con solo los programas que se le pongan; cada uno anota lo que le piden abrir."""
    carpeta = tmp_path / "bin"
    carpeta.mkdir()
    monkeypatch.setenv("PATH", str(carpeta))
    monkeypatch.setattr(sys, "platform", "linux")

    def poner(nombre: str, final: str = "exit 0") -> Path:
        anotado = tmp_path / f"{nombre}.txt"
        programa = carpeta / nombre
        programa.write_text(f'#!/bin/sh\nfor x in "$@"; do echo "$x"; done > "{anotado}"\n{final}\n')
        programa.chmod(0o755)
        return anotado

    return poner


def test_los_videos_van_a_vlc_y_las_imagenes_al_predeterminado(programas):
    vlc, sistema = programas("vlc"), programas("xdg-open")
    apertura.abrir(Path("/datos/-un video.mkv"), "video")
    assert vlc.read_text().splitlines() == ["--started-from-file", "/datos/-un video.mkv"]
    assert not sistema.exists()
    apertura.abrir(Path("/datos/foto.jpg"), "imagen")
    assert sistema.read_text().splitlines() == ["/datos/foto.jpg"]


def test_sin_vlc_los_videos_van_al_predeterminado(programas):
    sistema = programas("xdg-open")
    apertura.abrir(Path("/datos/video.mp4"), "video")
    assert sistema.read_text().splitlines() == ["/datos/video.mp4"]


@pytest.mark.parametrize("nombre", ["foto.html", "foto.svg", "foto.desktop", "foto"])
def test_no_abre_una_extension_que_no_es_de_imagen(programas, nombre):
    sistema = programas("xdg-open")
    with pytest.raises(ErrorOperacion, match="extensión"):
        apertura.abrir(Path("/datos") / nombre, "imagen")
    assert not sistema.exists()


def test_avisa_si_no_hay_con_que_abrir_o_falla(programas):
    with pytest.raises(ErrorOperacion, match="con qué abrir"):
        apertura.abrir(Path("/datos/foto.jpg"), "imagen")
    programas("xdg-open", "exit 4")
    with pytest.raises(ErrorOperacion, match="no pudo abrir"):
        apertura.abrir(Path("/datos/foto.jpg"), "imagen")


def test_no_espera_a_que_se_cierre_el_programa(programas, monkeypatch):
    monkeypatch.setattr(apertura, "ESPERA_S", 0.05)
    programas("vlc", "/bin/sleep 0.4")
    apertura.abrir(Path("/datos/video.mp4"), "video")
