"""Una foto fija dentro de un compilado cuenta como parte cubierta, igual que un trozo de video."""

import numpy as np
import pytest
from conftest import cobertura, fichas

from tamiz import grupos
from tamiz.alineacion import CONTENIDO, Relacion, Segmento
from tamiz.almacen import COMPILADOS, IMAGENES_EN_ESPERA, Almacen
from tamiz.compilados import CUBIERTA, HUECO
from tamiz.web.servidor import crear_app

BASE = "http://127.0.0.1:8051"


def test_las_fotos_cubren_su_parte_y_un_plano_quieto_no(con_fotos: Almacen):
    f = fichas(con_fotos)
    assert f["suma.mp4"].grupo == COMPILADOS
    c = cobertura(con_fotos)
    rutas = {x.archivo.id: ruta for ruta, x in f.items()}
    assert [(s.clase, rutas.get(s.fuente)) for s in c.secciones] == [
        (CUBIERTA, "a.mp4"), (CUBIERTA, "fija.jpg"), (CUBIERTA, "b.mp4"), (CUBIERTA, "cercana.png"),
        (HUECO, None),
    ], "lo que se mueve en el plano quieto no está en su captura"
    assert [s.inicio for s in c.secciones] == pytest.approx([0, 5, 9, 14, 17], abs=0.5)
    assert "de_a.png" not in {x.ficha.archivo.ruta for x in c.fuentes}
    # La foto lo necesita: se dice en ella, y lleva a su parte.
    (uso,) = f["fija.jpg"].usos
    assert uso.compilado == f["suma.mp4"].archivo.id and uso.inicio == pytest.approx(5, abs=0.5)


def test_una_foto_en_otro_sitio_o_en_ninguno(con_fotos: Almacen):
    f = fichas(con_fotos)
    foto = f["fija.jpg"].archivo.id
    assert f["fija.jpg"].grupo == IMAGENES_EN_ESPERA
    grupos.mover(con_fotos, foto, None)
    assert cobertura(con_fotos).huecos == 1 and fichas(con_fotos)["fija.jpg"].usos
    (con_fotos.raiz / "fija.jpg").unlink()
    assert cobertura(con_fotos).huecos == 2


def test_un_video_llevado_a_mano_ya_sabe_que_fotos_tiene(con_fotos: Almacen):
    f = fichas(con_fotos)
    grupos.mover(con_fotos, f["suma.mp4"].archivo.id, None)
    grupos.mover(con_fotos, f["suma.mp4"].archivo.id, COMPILADOS)
    assert cobertura(con_fotos).huecos == 1


def test_la_web_ensena_la_foto_como_fuente_y_la_compara(con_fotos: Almacen):
    cliente = crear_app(con_fotos, 8051).test_client()
    (c,) = cliente.get(f"/api/grupos/{COMPILADOS}", base_url=BASE).json["compilados"]
    foto = next(x for x in c["fuentes"] if x["ruta"] == "fija.jpg")
    assert foto["tipo"] == "imagen" and foto["tramos"][0]["hasta"] == 0
    assert [x["clave"] for x in foto["cifras"]] == ["resolucion"] == [
        x["clave"] for x in c["cifras"] if x["clave"] == "resolucion"]
    r = cliente.get(f"/api/compilados/{c['id']}/cotejo/{foto['id']}", base_url=BASE).json
    de_la_foto = {x["clave"]: x for x in r["fuente"]["cuadro"]}
    assert de_la_foto["efectivos"]["marca"] == "mayor" and "fps" not in de_la_foto


def test_una_imagen_no_respalda_a_un_video_aunque_lo_llene():
    entera = Relacion(1, 2, CONTENIDO, 1.0, 1.0, 1.0, False, [Segmento(0, 0, 0, 9, 1.0, 1.0)])
    assert entera.es_un_instante and entera.invertida().es_un_instante
    assert entera.instantes(5) == [(0, 4.5)] and np.isclose(entera.invertida().segundos, 9)
