"""Recorrido completo sobre un dataset pequeño: analizar, deshacer, exportar."""

import json
import os
from pathlib import Path

import pytest

from tamiz import cli, operaciones
from tamiz.almacen import Almacen
from tamiz.configuracion import DIRECTORIO_TRABAJO
from tamiz.errores import ErrorOperacion


def estado_del_disco(raiz: Path) -> dict[str, bytes]:
    return {
        p.relative_to(raiz).as_posix(): p.read_bytes()
        for p in raiz.rglob("*") if p.is_file() and DIRECTORIO_TRABAJO not in p.parts
    }


def fichas_por_ruta(almacen: Almacen):
    return {f.archivo.ruta: f for f in almacen.fichas()}


def apartar(raiz: Path, almacen: Almacen, *rutas: str, enlazar: bool = False) -> str:
    """Lo que dejaba en el dataset la cuarentena de las versiones anteriores."""
    carpeta = f"{DIRECTORIO_TRABAJO}/cuarentena/lote"
    almacen.anotar_operaciones("lote", [(r, f"{carpeta}/{r}") for r in rutas])
    for n, origen, destino in almacen.operaciones("lote", operaciones.PENDIENTE):
        (raiz / destino).parent.mkdir(parents=True, exist_ok=True)
        os.link(raiz / origen, raiz / destino)
        if not enlazar:
            (raiz / origen).unlink()
            almacen.completar_operacion(n, operaciones.HECHA, origen, destino)
    return carpeta


def test_agrupa_las_copias(almacen: Almacen):
    f = fichas_por_ruta(almacen)
    grupo_a = {"ig/video.mp4", "tiktok/video.mp4", "tiktok/marca.mp4", "x/fragmento.mp4"}
    assert {r for r, x in f.items() if x.grupo == f["ig/video.mp4"].grupo} == grupo_a
    assert f["x/b.mp4"].grupo == f["x/b_espejo.mp4"].grupo != f["ig/video.mp4"].grupo
    assert f["foto.jpg"].grupo == f["foto_baja.jpg"].grupo == f["x/foto.png"].grupo
    portadas = {r for r, x in f.items() if x.representante}
    assert portadas == {"ig/video.mp4", "x/b.mp4", "x/unico.mp4", "foto.jpg", "otra.jpg"}
    assert {r: x.motivo for r, x in f.items() if x.motivo} == {"x/foto.png": "copia exacta de foto.jpg"}
    assert "notas.txt" not in f and "roto.mp4" not in f


def test_reanalizar_no_repite_trabajo(dataset: Path, almacen: Almacen):
    antes = {r: (x.grupo, x.representante) for r, x in fichas_por_ruta(almacen).items()}
    assert cli.principal(["analizar", str(dataset)]) == 0
    assert {r: (x.grupo, x.representante) for r, x in fichas_por_ruta(almacen).items()} == antes


def test_lo_apartado_por_versiones_anteriores_se_devuelve(dataset: Path, almacen: Almacen):
    antes = estado_del_disco(dataset)
    apartar(dataset, almacen, "foto_baja.jpg", "x/fragmento.mp4")
    assert len(estado_del_disco(dataset)) == len(antes) - 2
    (dataset / "foto_baja.jpg").write_bytes(b"nuevo")
    with pytest.raises(ErrorOperacion):
        operaciones.deshacer(almacen)
    assert (dataset / "foto_baja.jpg").read_bytes() == b"nuevo", "no pisa un archivo nuevo"
    (dataset / "foto_baja.jpg").unlink()
    assert cli.principal(["deshacer", str(dataset)]) == 0
    assert estado_del_disco(dataset) == antes


def test_un_corte_a_medias_se_resuelve_al_deshacer(dataset: Path, almacen: Almacen):
    carpeta = apartar(dataset, almacen, "foto_baja.jpg", enlazar=True)
    with pytest.raises(ErrorOperacion, match="ninguna"):
        operaciones.deshacer(almacen)
    assert not (dataset / carpeta / "foto_baja.jpg").exists()
    assert (dataset / "foto_baja.jpg").is_file()


def test_separar_a_mano_se_respeta_al_reanalizar(dataset: Path, almacen: Almacen):
    f = fichas_por_ruta(almacen)
    almacen.separar(f["x/b.mp4"].archivo.contenido, [f["x/b_espejo.mp4"].archivo.contenido])
    assert cli.principal(["analizar", str(dataset)]) == 0
    f = fichas_por_ruta(almacen)
    assert f["x/b.mp4"].grupo != f["x/b_espejo.mp4"].grupo


def test_exporta_sin_ausentes_ni_fugas(dataset: Path, almacen: Almacen, tmp_path: Path):
    for ruta in ("tiktok/video.mp4", "foto_baja.jpg"):
        (dataset / ruta).unlink()
    salida, enlaces = tmp_path / "limpio.jsonl", tmp_path / "enlaces"
    orden = ["exportar", str(dataset), str(salida), "--particion", "0.5,0.5", "--enlazar", str(enlaces)]
    assert cli.principal(orden) == 0
    filas = [json.loads(x) for x in salida.read_text().splitlines()]
    assert {x["ruta"] for x in filas} == {
        "ig/video.mp4", "tiktok/marca.mp4", "x/fragmento.mp4", "x/b.mp4", "x/b_espejo.mp4",
        "x/unico.mp4", "foto.jpg", "x/foto.png", "otra.jpg",
    }
    particiones = {}
    for fila in filas:
        particiones.setdefault(fila["familia"], set()).add(fila["particion"])
    assert all(len(x) == 1 for x in particiones.values()), "una familia no se reparte"
    for fila in filas:
        assert (enlaces / fila["particion"] / fila["ruta"]).resolve().is_file()


def test_similares_encuentra_copias_de_un_archivo_externo(dataset: Path, tmp_path: Path, capsys):
    externo = tmp_path / "descarga.mp4"
    externo.write_bytes((dataset / "x/fragmento.mp4").read_bytes())
    (dataset / "x/fragmento.mp4").unlink()
    assert cli.principal(["similares", str(dataset), str(externo)]) == 0
    texto = capsys.readouterr().out
    assert "ig/video.mp4" in texto and "x/b.mp4" not in texto and "unico" not in texto


def test_errores_previstos_no_muestran_traza(tmp_path: Path):
    assert cli.principal(["informe", str(tmp_path)]) == 1
    (tmp_path / "tamiz.toml").write_text("[calidad]\nno_existe = 1\n")
    (tmp_path / DIRECTORIO_TRABAJO).mkdir()
    Almacen(tmp_path)
    assert cli.principal(["informe", str(tmp_path)]) == 1
