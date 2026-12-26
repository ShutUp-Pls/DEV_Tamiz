"""El rescate con una red falsa: comprueba la geometría sin descargar pesos."""

from pathlib import Path

import numpy as np
import pytest
from conftest import escena, guardar_video

pytest.importorskip("torch")

from tamiz import configuracion
from tamiz.almacen import Almacen
from tamiz.analisis import Analizador
from tamiz.indexado import indexar


def test_une_un_recorte_extremo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    a, b = escena(1), escena(2)
    guardar_video(tmp_path / "a.mp4", a)
    guardar_video(tmp_path / "a_zoom.mp4", a, 22, "crop=iw*0.45:ih*0.45:iw*0.3:ih*0.2,scale=640:-2")
    guardar_video(tmp_path / "b.mp4", b)
    monkeypatch.setattr(
        "tamiz.semantica.rescate.cargar_red_de_copia",
        lambda _: lambda fotogramas: np.ones((len(fotogramas), 4), np.float32) / 2,
    )
    almacen, ajustes = Almacen(tmp_path), configuracion.cargar(tmp_path)
    indexar(almacen, ajustes.extraccion)
    Analizador(almacen, ajustes).ejecutar(neuronal=True)
    grupo = {f.archivo.ruta: f.grupo for f in almacen.fichas()}
    assert grupo["a.mp4"] == grupo["a_zoom.mp4"] != grupo["b.mp4"]
    assert next(f for f in almacen.fichas() if f.archivo.ruta == "a.mp4").sugerencia == "conservar"
