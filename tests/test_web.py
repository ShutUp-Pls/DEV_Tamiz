import pytest

from tamiz.almacen import Almacen
from tamiz.web.servidor import crear_app

BASE = "http://127.0.0.1:8051"
ORIGEN = {"Origin": BASE}


@pytest.fixture
def cliente(almacen: Almacen):
    return crear_app(almacen, 8051).test_client()


def test_lista_y_detalla_grupos(cliente):
    grupos = cliente.get("/api/grupos", base_url=BASE).json
    assert sorted(g["archivos"] for g in grupos) == [2, 3, 4]
    detalle = cliente.get(f"/api/grupos/{grupos[0]['grupo']}", base_url=BASE).json
    assert sum(a["representante"] for a in detalle["archivos"]) == 1
    assert cliente.get("/api/grupos/9999", base_url=BASE).status_code == 404


def test_sirve_medios_por_id_y_con_rangos(cliente, almacen: Almacen):
    video = almacen.archivo_por_ruta("ig/video.mp4")
    r = cliente.get(f"/medio/{video.id}", base_url=BASE, headers={"Range": "bytes=0-9"})
    assert r.status_code == 206 and len(r.data) == 10
    r = cliente.get(f"/miniatura/{video.id}", base_url=BASE)
    assert r.mimetype == "image/jpeg" and r.data[:2] == b"\xff\xd8"
    assert cliente.get("/medio/99999", base_url=BASE).status_code == 404


def test_rechaza_otros_anfitriones_y_origenes(cliente):
    assert cliente.get("/api/grupos", base_url="http://malo.example:8051").status_code == 403
    cuerpo = {"id": 1, "estado": "descartar"}
    assert cliente.post("/api/decidir", json=cuerpo, base_url=BASE).status_code == 403
    ajeno = {"Origin": "http://malo.example"}
    assert cliente.post("/api/decidir", json=cuerpo, base_url=BASE, headers=ajeno).status_code == 403


def test_decidir_y_volver_a_automatico(cliente, almacen: Almacen):
    ficha = next(f for f in almacen.fichas() if f.archivo.ruta == "x/b.mp4")

    def decidir(estado):
        cuerpo = {"id": ficha.archivo.id, "estado": estado}
        return cliente.post("/api/decidir", json=cuerpo, base_url=BASE, headers=ORIGEN).status_code

    def actual():
        return next(f for f in almacen.fichas() if f.archivo.id == ficha.archivo.id)

    assert decidir("revisar") == 200 and actual().estado == "revisar" and actual().manual
    assert decidir(None) == 200 and actual().estado == "conservar" and not actual().manual
    assert decidir("borrar") == 400
