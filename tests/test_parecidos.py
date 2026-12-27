import json

import cv2
import numpy as np
import pytest
from conftest import fichas, lienzo

from tamiz import cli, grupos, parecidos
from tamiz.almacen import IMAGENES_EN_ESPERA, VIDEOS_EN_ESPERA, Almacen
from tamiz.configuracion import Configuracion
from tamiz.errores import ErrorOperacion
from tamiz.web.servidor import crear_app

BASE = "http://127.0.0.1:8051"
AJUSTES = Configuracion()


@pytest.fixture(autouse=True)
def sin_ia(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parecidos, "hay_ia", lambda: False)


def claves(almacen: Almacen, ruta: str) -> list[str]:
    archivo = fichas(almacen)[ruta].archivo
    return [c["clave"] for c in parecidos.Buscador(almacen, AJUSTES).criterios(archivo)]


def ordenar(almacen: Almacen, ruta: str, criterio: str) -> list[dict]:
    return parecidos.Buscador(almacen, AJUSTES).ordenar(fichas(almacen)[ruta].archivo, criterio)


def test_el_reflejo_se_calcula_sin_volver_a_mirar():
    foto = cv2.resize(lienzo(9)[:480, :800], (400, 240), interpolation=cv2.INTER_AREA)
    gris = cv2.cvtColor(foto, cv2.COLOR_BGR2GRAY)
    vuelta = cv2.flip(gris, 1)
    deducida = parecidos._reflejar_composicion(parecidos._composicion(gris)[None])[0]
    directa = parecidos._composicion(vuelta)
    assert deducida @ directa > 0.98
    assert parecidos._composicion(gris) @ directa < 0.7
    puntos, reflejados = (parecidos._puntos(g)[0].astype(float) / 255 for g in (gris, vuelta))
    tal_cual = (puntos @ reflejados.T).max(axis=1)
    girados = (puntos[:, parecidos._ESPEJO_DE_PUNTO] @ reflejados.T).max(axis=1)
    assert np.median(girados) > 0.95 > np.median(tal_cual)


@pytest.mark.parametrize("criterio", ["general", "huella", "detalles", "composicion", "color"])
def test_lo_apartado_vuelve_a_encontrar_su_grupo(mixto: Almacen, criterio: str):
    f = fichas(mixto)
    suyo, captura = f["a.mp4"].grupo, f["captura.png"].archivo
    grupos.mover(mixto, captura.id, IMAGENES_EN_ESPERA)
    primero, *resto = ordenar(mixto, "captura.png", criterio)
    assert primero["grupo"] == suyo and primero["archivo"] in ("a.mp4", "a_baja.mp4", "captura_baja.jpg")
    assert primero["parecido"] > 0.8 and all(r["parecido"] <= primero["parecido"] for r in resto)
    assert "captura.png" not in {r["archivo"] for r in resto}, "él mismo no cuenta"


def test_un_espejo_tambien_se_reconoce(mixto: Almacen):
    f = fichas(mixto)
    grupos.mover(mixto, f["de_b.jpg"].archivo.id, IMAGENES_EN_ESPERA)
    for criterio in ("huella", "detalles", "composicion"):
        assert ordenar(mixto, "de_b.jpg", criterio)[0]["archivo"] == "b.mp4", criterio


def test_los_detalles_encuentran_lo_que_la_huella_no_ve(dataset, almacen: Almacen):
    """Un trozo de una foto, con otros colores: se le ve de quién es."""
    foto = cv2.imread(str(dataset / "foto.jpg"))
    trozo = cv2.resize(foto[40:360, 60:560], None, fx=1.6, fy=1.6, interpolation=cv2.INTER_CUBIC)
    cv2.imwrite(str(dataset / "detalle.jpg"), trozo[:, :, ::-1])
    assert cli.principal(["analizar", str(dataset)]) == 0
    f = fichas(almacen)
    grupos.mover(almacen, f["detalle.jpg"].archivo.id, IMAGENES_EN_ESPERA)
    assert ordenar(almacen, "detalle.jpg", "detalles")[0]["grupo"] == f["foto.jpg"].grupo


def test_solo_se_ofrecen_los_criterios_que_dicen_algo(dataset, almacen: Almacen):
    foto = cv2.imread(str(dataset / "otra.jpg"))
    cv2.imwrite(str(dataset / "gris.png"), cv2.cvtColor(foto, cv2.COLOR_BGR2GRAY))
    rampa = np.linspace(40, 220, 500).astype(np.uint8)
    lisa = np.dstack([np.tile(canal, (300, 1)) for canal in (rampa, rampa, rampa[::-1])])
    cv2.imwrite(str(dataset / "lisa.png"), lisa)
    assert cli.principal(["analizar", str(dataset)]) == 0
    assert claves(almacen, "otra.jpg") == ["general", "huella", "detalles", "composicion", "color"]
    assert claves(almacen, "ig/video.mp4") == ["general", "huella", "detalles", "composicion", "color"]
    assert "color" not in claves(almacen, "gris.png")
    assert "detalles" not in claves(almacen, "lisa.png")
    with pytest.raises(ErrorOperacion, match="no sirve"):
        ordenar(almacen, "gris.png", "color")


def test_lo_ya_mirado_no_se_vuelve_a_mirar(almacen: Almacen, monkeypatch: pytest.MonkeyPatch):
    pasos = []
    archivo = fichas(almacen)["ig/video.mp4"].archivo
    primera = parecidos.Buscador(almacen, AJUSTES).ordenar(
        archivo, "general", lambda van, total, _: pasos.append((van, total))
    )
    # El archivo se mira al preguntar por sus criterios; los demás, después.
    assert pasos[-1][0] == pasos[-1][1] > 5
    monkeypatch.setattr(parecidos, "leer_fotogramas", lambda *_: pytest.fail("ya se había leído"))
    assert parecidos.Buscador(almacen, AJUSTES).ordenar(archivo, "general") == primera


def test_el_grupo_propio_sale_por_los_demas(almacen: Almacen):
    f = fichas(almacen)
    lista = ordenar(almacen, "ig/video.mp4", "general")
    assert lista[0]["grupo"] == f["ig/video.mp4"].grupo and lista[0]["archivo"] != "ig/video.mp4"
    ocupados = {n for n, g in grupos.todos(almacen).items() if g.fichas}
    assert {x["grupo"] for x in lista} == ocupados
    # Quien está solo en su grupo no lo hace aparecer: no hay con quién compararlo.
    nuevo = grupos.mover(almacen, f["x/b.mp4"].archivo.id, None)
    assert nuevo not in {x["grupo"] for x in ordenar(almacen, "x/b.mp4", "general")}


def test_la_web_ordena_los_grupos(almacen: Almacen):
    cliente = crear_app(almacen, 8051).test_client()
    f = fichas(almacen)
    grupos.mover(almacen, f["tiktok/marca.mp4"].archivo.id, VIDEOS_EN_ESPERA)
    ruta = f"/api/archivos/{f['tiktok/marca.mp4'].archivo.id}"
    r = cliente.get(f"{ruta}/criterios", base_url=BASE).json
    assert not r["ia"] and r["criterios"][0]["clave"] == "general"
    assert all(c["nombre"] and c["detalle"] for c in r["criterios"])

    def pedir(criterio: str) -> list[dict]:
        r = cliente.post(f"{ruta}/parecidos", json={"criterio": criterio}, base_url=BASE,
                         headers={"Origin": BASE})
        return [json.loads(x) for x in r.text.splitlines()]

    *pasos, ultimo = pedir("general")
    assert pasos and all(p["texto"] and 0 <= p["parte"] <= 1 for p in pasos)
    assert ultimo["hecho"]["grupos"][0]["grupo"] == f["ig/video.mp4"].grupo
    assert "no sirve" in pedir("nada")[-1]["error"]
    assert cliente.post(f"{ruta}/parecidos", json={}, base_url=BASE).status_code == 403


def test_puntos_iguales_en_sitios_distintos_no_son_la_misma_imagen():
    azar = np.random.default_rng(3)
    unos = azar.uniform(-180, 180, (30, 2)).astype(np.float32)
    assert parecidos._cuantos_encajan(unos, unos * 0.5 + 20) == 30
    assert parecidos._cuantos_encajan(unos, azar.permutation(unos)) <= parecidos.PAREJAS_AJENAS + 1
    assert parecidos._cuantos_encajan(unos, np.zeros_like(unos)) == 0
