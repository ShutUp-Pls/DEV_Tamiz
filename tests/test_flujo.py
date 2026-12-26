"""Recorrido completo sobre un dataset pequeño: analizar, aplicar, deshacer, exportar."""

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


def aceptar_sugerencias(almacen: Almacen):
    almacen.decidir([f.archivo.id for f in almacen.fichas() if f.sugerencia == "descartar"])


def test_agrupa_y_elige_las_mejores(almacen: Almacen):
    f = fichas_por_ruta(almacen)
    grupo_a = {"ig/video.mp4", "tiktok/video.mp4", "tiktok/marca.mp4", "x/fragmento.mp4"}
    assert {r for r, x in f.items() if x.grupo == f["ig/video.mp4"].grupo} == grupo_a
    assert f["x/b.mp4"].grupo == f["x/b_espejo.mp4"].grupo != f["ig/video.mp4"].grupo
    assert f["foto.jpg"].grupo == f["foto_baja.jpg"].grupo == f["x/foto.png"].grupo
    conservados = {r for r, x in f.items() if x.sugerencia == "conservar"}
    assert conservados == {"ig/video.mp4", "x/b.mp4", "x/unico.mp4", "foto.jpg", "otra.jpg"}
    assert "notas.txt" not in f and "roto.mp4" not in f


def test_reanalizar_no_repite_trabajo(dataset: Path, almacen: Almacen):
    antes = {r: (x.grupo, x.sugerencia) for r, x in fichas_por_ruta(almacen).items()}
    assert cli.principal(["analizar", str(dataset)]) == 0
    assert {r: (x.grupo, x.sugerencia) for r, x in fichas_por_ruta(almacen).items()} == antes


def test_aplicar_y_deshacer_dejan_todo_igual(dataset: Path, almacen: Almacen):
    antes = estado_del_disco(dataset)
    assert cli.principal(["aplicar", str(dataset), "--confirmar"]) == 0
    assert estado_del_disco(dataset) == antes, "una sugerencia no mueve nada"
    aceptar_sugerencias(almacen)
    assert cli.principal(["aplicar", str(dataset)]) == 0
    assert estado_del_disco(dataset) == antes, "sin --confirmar no se mueve nada"
    assert cli.principal(["aplicar", str(dataset), "--confirmar"]) == 0
    despues = estado_del_disco(dataset)
    assert set(antes) - set(despues) == {
        "tiktok/video.mp4", "tiktok/marca.mp4", "x/fragmento.mp4", "x/b_espejo.mp4",
        "foto_baja.jpg", "x/foto.png",
    }
    assert operaciones.aplicar(almacen) == ("", 0), "aplicar dos veces no repite el lote"
    assert cli.principal(["deshacer", str(dataset)]) == 0
    assert estado_del_disco(dataset) == antes


def test_deshacer_no_pisa_un_archivo_nuevo(dataset: Path, almacen: Almacen):
    aceptar_sugerencias(almacen)
    operaciones.aplicar(almacen)
    (dataset / "foto_baja.jpg").write_bytes(b"nuevo")
    with pytest.raises(ErrorOperacion):
        operaciones.deshacer(almacen)
    assert (dataset / "foto_baja.jpg").read_bytes() == b"nuevo"
    (dataset / "foto_baja.jpg").unlink()
    assert operaciones.deshacer(almacen)[1] == 6


def test_no_aplica_si_un_archivo_cambio(dataset: Path, almacen: Almacen):
    aceptar_sugerencias(almacen)
    os.utime(dataset / "x/fragmento.mp4")
    with pytest.raises(ErrorOperacion, match="cambió"):
        operaciones.aplicar(almacen)


def test_recupera_un_lote_interrumpido(dataset: Path, almacen: Almacen):
    aceptar_sugerencias(almacen)
    destino = f"{DIRECTORIO_TRABAJO}/cuarentena/lote/foto_baja.jpg"
    almacen.anotar_operaciones("lote", [("foto_baja.jpg", destino)])
    (dataset / destino).parent.mkdir(parents=True)
    os.link(dataset / "foto_baja.jpg", dataset / destino)  # corte entre enlazar y desvincular
    operaciones.aplicar(almacen)
    assert not (dataset / destino).exists()
    operaciones.deshacer(almacen)
    assert (dataset / "foto_baja.jpg").is_file()


def test_solo_se_descarta_lo_que_alguien_marca(almacen: Almacen):
    f = fichas_por_ruta(almacen)
    assert operaciones.por_descartar(almacen) == [] and not any(x.descartado for x in f.values())
    almacen.decidir([f["ig/video.mp4"].archivo.id, f["foto.jpg"].archivo.id])
    almacen.decidir(conservar=[f["foto.jpg"].archivo.id])
    assert [x.archivo.ruta for x in operaciones.por_descartar(almacen)] == ["ig/video.mp4"]
    assert fichas_por_ruta(almacen)["ig/video.mp4"].sugerencia == "conservar"


def test_separar_a_mano_se_respeta_al_reanalizar(dataset: Path, almacen: Almacen):
    f = fichas_por_ruta(almacen)
    almacen.separar(f["x/b.mp4"].archivo.contenido, [f["x/b_espejo.mp4"].archivo.contenido])
    assert cli.principal(["analizar", str(dataset)]) == 0
    f = fichas_por_ruta(almacen)
    assert f["x/b.mp4"].grupo != f["x/b_espejo.mp4"].grupo


def test_exporta_sin_descartes_ni_fugas(dataset: Path, almacen: Almacen, tmp_path: Path):
    aceptar_sugerencias(almacen)
    salida, enlaces = tmp_path / "limpio.jsonl", tmp_path / "enlaces"
    orden = ["exportar", str(dataset), str(salida), "--particion", "0.5,0.5", "--enlazar", str(enlaces)]
    assert cli.principal(orden) == 0
    filas = [json.loads(x) for x in salida.read_text().splitlines()]
    assert {x["ruta"] for x in filas} == {
        "ig/video.mp4", "x/b.mp4", "x/unico.mp4", "foto.jpg", "otra.jpg"
    }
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
    (tmp_path / "tamiz.toml").write_text("[decision]\nno_existe = 1\n")
    (tmp_path / DIRECTORIO_TRABAJO).mkdir()
    Almacen(tmp_path)
    assert cli.principal(["informe", str(tmp_path)]) == 1
