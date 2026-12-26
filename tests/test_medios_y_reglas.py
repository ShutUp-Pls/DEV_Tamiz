from pathlib import Path

import numpy as np
import pytest
from conftest import escena, guardar_video

from tamiz.configuracion import cargar
from tamiz.errores import ErrorConfiguracion, ErrorMedio
from tamiz.medios import IMAGEN, VIDEO, detectar_tipo, leer_fotogramas
from tamiz.semantica.atraer import umbral_de
from tamiz.semantica.reglas import cargar_reglas, etiquetar


def test_el_tipo_sale_del_contenido_y_no_del_nombre(tmp_path: Path):
    casos = {
        "foto.mp4": (b"\xff\xd8\xff\xe0" + b"0" * 400, IMAGEN),
        "video.jpg": (b"\x00\x00\x00\x18ftypisom" + b"0" * 400, VIDEO),
        "web.txt": (b"RIFF0000WEBPVP8 " + b"0" * 400, IMAGEN),
        "pagina.jpg": (b"<html>no disponible</html>", None),
    }
    for nombre, (datos, esperado) in casos.items():
        (tmp_path / nombre).write_bytes(datos)
        assert detectar_tipo(tmp_path / nombre) == esperado, nombre


def test_lee_los_fotogramas_pedidos(tmp_path: Path):
    fotogramas = escena(4, 9)
    guardar_video(tmp_path / "v.mp4", fotogramas, 12)
    # Cercanos (una pasada) y lejanos (otra búsqueda).
    leidos = leer_fotogramas(tmp_path / "v.mp4", VIDEO, [0.5, 1.0, 1.5, 8.5])
    for leido, indice in zip(leidos, (6, 12, 18, 102), strict=True):
        errores = [np.abs(leido.astype(int) - fotogramas[i]).mean() for i in (indice - 3, indice)]
        assert errores[1] < errores[0] and errores[1] < 8
    with pytest.raises(ErrorMedio):
        leer_fotogramas(tmp_path / "v.mp4", VIDEO, [60.0])


def test_reglas_en_cascada(tmp_path: Path):
    ruta = tmp_path / "reglas.toml"
    ruta.write_text(
        '[[regla]]\netiqueta="captura"\nsi=["a"]\nno=["b"]\numbral=0.8\n'
        '[[regla]]\netiqueta="escena"\nsi=["a"]\nno=["b"]\n'
        '[[regla]]\netiqueta="deporte"\nsi=["a"]\nno=["b"]\ndentro_de="escena"\n'
    )
    reglas = cargar_reglas(ruta)
    puntos = {"captura": 0.7, "escena": 0.9, "deporte": 0.6}
    assert etiquetar(reglas, lambda r: puntos[r.etiqueta]) == "escena/deporte"
    puntos["captura"] = 0.9
    assert etiquetar(reglas, lambda r: puntos[r.etiqueta]) == "captura"
    assert etiquetar(reglas, lambda r: 0.0) is None
    ruta.write_text('[[regla]]\netiqueta="x"\nsi=["a"]\nno=["b"]\ndentro_de="nadie"\n')
    with pytest.raises(ErrorConfiguracion):
        cargar_reglas(ruta)


def test_el_umbral_de_ejemplos_aguanta_uno_raro():
    azar = np.random.default_rng(0)
    vectores = np.ones((20, 16)) + azar.normal(0, 0.1, (20, 16))
    vectores[0] = -1
    vectores /= np.linalg.norm(vectores, axis=1, keepdims=True)
    assert umbral_de(vectores) > 0.5


def test_configuracion_estricta(tmp_path: Path):
    (tmp_path / "tamiz.toml").write_text("[extraccion]\nfps = 2\n")
    assert cargar(tmp_path).extraccion.fps == 2.0
    for malo in ("[extraccion]\nfps = 'dos'\n", "[extracion]\nfps = 2\n", "[extraccion\n"):
        (tmp_path / "tamiz.toml").write_text(malo)
        with pytest.raises(ErrorConfiguracion):
            cargar(tmp_path)
