from pathlib import Path

from tamiz.configuracion import Configuracion, cargar


def test_el_ejemplo_documenta_los_valores_reales(tmp_path: Path):
    ejemplo = Path(__file__).parents[1] / "tamiz.ejemplo.toml"
    assert cargar(tmp_path, ejemplo) == Configuracion()
