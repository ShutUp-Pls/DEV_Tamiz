import json
import sqlite3

import pytest

from tamiz.almacen import Almacen
from tamiz.web import servidor
from tamiz.web.servidor import crear_app

BASE = "http://127.0.0.1:8051"
ORIGEN = {"Origin": BASE}


@pytest.fixture
def cliente(almacen: Almacen):
    return crear_app(almacen, 8051).test_client()


def test_lista_y_detalla_grupos(cliente):
    todos = cliente.get("/api/grupos", base_url=BASE).json
    assert [(g["grupo"], g["tipo"], g["archivos"]) for g in todos if g["porDefecto"]] == [
        (-3, "compilado", 0), (-2, "imagen", 1), (-1, "video", 1)
    ]
    solo = cliente.get("/api/grupos/-1", base_url=BASE).json
    assert [a["ruta"] for a in solo["archivos"]] == ["x/unico.mp4"] and len(solo["pistas"]) == 1
    assert next(g for g in todos if g["grupo"] == -1)["rutas"] == ["x/unico.mp4"]
    grupos = [g for g in todos if not g["porDefecto"]]
    assert sorted(g["archivos"] for g in grupos) == [2, 3, 4]
    assert sorted(g["tipo"] for g in grupos) == ["imagen", "video", "video"]
    detalle = cliente.get(f"/api/grupos/{grupos[0]['grupo']}", base_url=BASE).json
    assert sum(a["representante"] for a in detalle["archivos"]) == 1
    assert cliente.get("/api/grupos/9999", base_url=BASE).status_code == 404


def test_sirve_medios_por_id_y_con_rangos(cliente, almacen: Almacen, monkeypatch):
    video = almacen.archivo_por_ruta("ig/video.mp4")
    r = cliente.get(f"/medio/{video.id}", base_url=BASE, headers={"Range": "bytes=0-9"})
    assert r.status_code == 206 and len(r.data) == 10
    monkeypatch.setattr(servidor, "MAX_TROZO", 100)
    r = cliente.get(f"/medio/{video.id}", base_url=BASE, headers={"Range": "bytes=50-"})
    assert r.headers["Content-Range"] == f"bytes 50-149/{video.tamano}" and len(r.data) == 100
    r = cliente.get(f"/miniatura/{video.id}/{video.contenido}", base_url=BASE)
    assert r.mimetype == "image/jpeg" and r.data[:2] == b"\xff\xd8"
    assert cliente.get("/medio/99999", base_url=BASE).status_code == 404


def test_la_direccion_de_una_miniatura_es_de_un_solo_contenido(cliente, almacen: Almacen):
    """El navegador las guarda: si solo llevara el número, al rehacer el índice saldría la de otro."""
    grupos = cliente.get("/api/grupos", base_url=BASE).json
    vistas = {}
    for g in grupos:
        for a in cliente.get(f"/api/grupos/{g['grupo']}", base_url=BASE).json["archivos"]:
            vistas[a["id"]] = a["miniatura"]
    assert {g["portada"] for g in grupos if g["archivos"]} <= set(vistas.values())
    for numero, direccion in vistas.items():
        assert direccion.endswith(almacen.archivo(numero).contenido)
    uno, otro = list(vistas)[:2]
    cruzada = f"/miniatura/{uno}/{almacen.archivo(otro).contenido}"
    assert almacen.archivo(uno).contenido != almacen.archivo(otro).contenido
    assert cliente.get(cruzada, base_url=BASE).status_code == 404


def test_rechaza_otros_anfitriones_y_origenes(cliente):
    assert cliente.get("/api/grupos", base_url="http://malo.example:8051").status_code == 403
    cuerpo = {"id": 1, "estado": "descartar"}
    assert cliente.post("/api/decidir", json=cuerpo, base_url=BASE).status_code == 403
    ajeno = {"Origin": "http://malo.example"}
    assert cliente.post("/api/decidir", json=cuerpo, base_url=BASE, headers=ajeno).status_code == 403


def test_los_videos_pueden_venir_por_el_otro_nombre_local(cliente, almacen: Almacen):
    politica = cliente.get("/", base_url=BASE).headers["Content-Security-Policy"]
    medios = next(d for d in politica.split("; ") if d.startswith("media-src")).split()[1:]
    puerto = BASE.rsplit(":", 1)[1]
    assert medios.pop(0) == "blob:", "lo convertido al momento no tiene dirección propia"
    assert medios == [f"http://127.0.0.1:{puerto}", f"http://localhost:{puerto}"]
    video = almacen.archivo_por_ruta("ig/video.mp4")
    assert [cliente.get(f"/medio/{video.id}", base_url=m).status_code for m in medios] == [200, 200]


def test_nada_sale_marcado_y_se_marca_y_desmarca(cliente, almacen: Almacen):
    grupo = next(f for f in almacen.fichas() if f.archivo.ruta == "foto.jpg").grupo

    def archivos():
        r = cliente.get(f"/api/grupos/{grupo}", base_url=BASE).json
        return {a["id"]: a for a in r["archivos"]}

    def decidir(**cuerpo):
        return cliente.post("/api/decidir", json=cuerpo, base_url=BASE, headers=ORIGEN).status_code

    antes = archivos()
    assert not any(a["descartado"] for a in antes.values())
    (sugerido,) = [n for n, a in antes.items() if a["sugerido"]]
    otros = [n for n in antes if n != sugerido]
    assert decidir(descartar=[sugerido]) == 200 and archivos()[sugerido]["descartado"]
    # Todos menos el sugerido, de una vez.
    assert decidir(descartar=otros, conservar=[sugerido]) == 200
    assert {n for n, a in archivos().items() if a["descartado"]} == set(otros)
    assert archivos()[sugerido]["sugerido"], "marcar no cambia la sugerencia"
    assert decidir(conservar=list(antes)) == 200
    assert not any(a["descartado"] for a in archivos().values())
    assert decidir(descartar=[99999]) == 404


def test_marcar_pone_al_dia_las_cifras_del_grupo(cliente, almacen: Almacen):
    f = {x.archivo.ruta: x for x in almacen.fichas()}
    entero, marca = f["ig/video.mp4"], f["tiktok/marca.mp4"]
    baja = f["tiktok/video.mp4"].archivo.id

    def decidir(**cuerpo):
        return cliente.post("/api/decidir", json=cuerpo, base_url=BASE, headers=ORIGEN).json

    def resoluciones():
        r = cliente.get(f"/api/grupos/{entero.grupo}", base_url=BASE).json
        return {a["id"]: a["cifras"][1]["marca"] for a in r["archivos"]}

    assert resoluciones()[baja] == "menor"
    assert decidir(descartar=[baja]) == {"rehechos": []}
    assert set(resoluciones().values()) == {None}, "las que quedan miden lo mismo"
    assert entero.grupo not in almacen.ediciones(), "marcar no cuenta como editar el grupo"
    assert decidir(conservar=[baja]) == {"rehechos": []} and resoluciones()[baja] == "menor"
    # Tras un traslado las cifras están congeladas: marcar las rehace.
    cuerpo = {"archivos": [marca.archivo.id], "grupo": None}
    cliente.post("/api/mover", json=cuerpo, base_url=BASE, headers=ORIGEN)
    assert decidir(descartar=[baja]) == {"rehechos": [entero.grupo]}
    assert set(resoluciones().values()) == {None}


def test_marcar_la_mejor_pasa_la_sugerencia_a_la_siguiente(cliente, almacen: Almacen):
    mejor = next(x for x in almacen.fichas() if x.archivo.ruta == "ig/video.mp4")

    def estrellas():
        r = cliente.get(f"/api/grupos/{mejor.grupo}", base_url=BASE).json
        return {a["ruta"] for a in r["archivos"] if any(s["clase"] == "mejor" for s in a["senas"])}

    def decidir(**cuerpo):
        cliente.post("/api/decidir", json=cuerpo, base_url=BASE, headers=ORIGEN)

    assert estrellas() == {"ig/video.mp4"}
    decidir(descartar=[mejor.archivo.id])
    (siguiente,) = estrellas()
    assert siguiente != "ig/video.mp4"
    calculo = cliente.get(f"/api/archivos/{mejor.archivo.id}/calculo", base_url=BASE)
    assert "no cuenta" in calculo.text
    decidir(conservar=[mejor.archivo.id])
    assert estrellas() == {"ig/video.mp4"}


def test_volver_a_evaluar_desde_la_web(cliente, almacen: Almacen):
    def reevaluar():
        cuerpo = {"hasta": "reevaluar"}
        r = cliente.post("/api/circuito", json=cuerpo, base_url=BASE, headers=ORIGEN)
        return [json.loads(x) for x in r.text.splitlines()]

    assert cliente.post("/api/circuito", json={}, base_url=BASE).status_code == 403
    assert reevaluar()[-1] == {"hecho": {"hechos": [], "avisos": [], "detenido": False}}
    foto = next(f for f in almacen.fichas() if f.archivo.ruta == "foto_baja.jpg")
    cuerpo = {"archivos": [foto.archivo.id], "grupo": None}
    nuevo = cliente.post("/api/mover", json=cuerpo, base_url=BASE, headers=ORIGEN).json["grupo"]
    _, *pasos, ultimo = reevaluar()
    assert [p["van"] for p in pasos] == sorted(p["van"] for p in pasos)
    assert (pasos[0]["parte"], pasos[-1]["parte"]) == (0, 1)
    assert ultimo["hecho"]["hechos"] == ["reevaluar"]
    (sola,) = cliente.get(f"/api/grupos/{nuevo}", base_url=BASE).json["archivos"]
    assert sola["motivo"] == "sin copias"


def test_limpiar_un_grupo_desde_la_web(cliente, almacen: Almacen, dataset, papelera):
    f = next(f for f in almacen.fichas() if f.archivo.ruta == "x/b_espejo.mp4")

    def limpiar(**cuerpo):
        ruta = f"/api/grupos/{f.grupo}/limpiar"
        return cliente.post(ruta, json=cuerpo, base_url=BASE, headers=ORIGEN)

    assert limpiar(archivos=[f.archivo.id]).status_code == 409, "sin marcar no se mueve nada"
    almacen.decidir([f.archivo.id])
    assert cliente.post(f"/api/grupos/{f.grupo}/limpiar", json={}, base_url=BASE).status_code == 403
    r = limpiar(archivos=[f.archivo.id])
    assert r.json == {"movidos": 1, "octetos": f.archivo.tamano, "quedan": 1}
    assert not (dataset / "x/b_espejo.mp4").exists() and (papelera / "b_espejo.mp4").exists()
    # Sigue en la lista con lo que se ha conservado, para poder reunirlo con otros.
    queda = next(g for g in cliente.get("/api/grupos", base_url=BASE).json if g["grupo"] == f.grupo)
    assert (queda["rutas"], queda["desactualizado"], queda["sobran"]) == (["x/b.mp4"], False, 0)


def test_lo_que_un_indice_antiguo_dejo_por_revisar_se_conserva(cliente, almacen: Almacen):
    unico = next(f for f in almacen.fichas() if f.archivo.ruta == "x/unico.mp4")
    assert unico.grupo not in {g["grupo"] for g in cliente.get("/api/grupos", base_url=BASE).json}
    with sqlite3.connect(almacen.directorio / "indice.db") as c:
        c.execute(
            "UPDATE veredictos SET estado = 'revisar', representante = 0 WHERE archivo = ?",
            (unico.archivo.id,),
        )
    unico = next(f for f in almacen.fichas() if f.archivo.ruta == "x/unico.mp4")
    assert unico.sugerencia == "conservar"


def test_los_compilados_de_un_indice_antiguo_se_reunen(cliente, almacen: Almacen):
    """Antes cada uno tenía su propio grupo, y solo se distinguían por el motivo."""
    unico = next(f for f in almacen.fichas() if f.archivo.ruta == "x/unico.mp4")
    with sqlite3.connect(almacen.directorio / "indice.db") as c:
        c.execute("UPDATE veredictos SET motivo = 'compilación; el 40 % no está en otros archivos' "
                  "WHERE archivo = ?", (unico.archivo.id,))
    Almacen(almacen.raiz)
    grupo = cliente.get("/api/grupos/-3", base_url=BASE).json
    assert [a["ruta"] for a in grupo["archivos"]] == ["x/unico.mp4"]


def test_las_pistas_situan_el_fragmento_y_marcan_el_espejo(cliente, almacen: Almacen):
    def pistas(ruta):
        ficha = next(f for f in almacen.fichas() if f.archivo.ruta == ruta)
        r = cliente.get(f"/api/grupos/{ficha.grupo}", base_url=BASE).json
        rutas = {a["id"]: a["ruta"] for a in r["archivos"]}
        return [(rutas[p["id"]], p) for p in r["pistas"]]

    completas = pistas("ig/video.mp4")
    assert len(completas) == 4 and all(p["alineada"] for _, p in completas)
    ruta, fragmento = completas[-1]
    (tramo,) = fragmento["tramos"]
    assert ruta == "x/fragmento.mp4"
    assert (tramo["inicio"], tramo["fin"]) == pytest.approx((2, 6), abs=0.25)
    assert sorted(p["espejo"] for _, p in pistas("x/b.mp4")) == [False, True]
    assert pistas("foto.jpg") == []
    cifras = {ruta: p["cifras"] for ruta, p in completas}
    assert [c["texto"] for c in cifras["x/fragmento.mp4"]][:3] == ["4.0 s", "640×360", "12 fps"]
    assert cifras["x/fragmento.mp4"][0]["marca"] == "menor"
    assert cifras["tiktok/video.mp4"][1]["marca"] == "menor"
    assert all(c[2]["marca"] is None for c in cifras.values())
    foto = next(f for f in almacen.fichas() if f.archivo.ruta == "foto_baja.jpg")
    r = cliente.get(f"/api/grupos/{foto.grupo}", base_url=BASE).json
    marcas = {a["ruta"]: a["cifras"][0]["marca"] for a in r["archivos"]}
    assert (marcas["foto_baja.jpg"], marcas["foto.jpg"]) == ("menor", "mayor")


def test_editar_grupos_desde_la_web(cliente, almacen: Almacen):
    def enviar(ruta, **cuerpo):
        return cliente.post(ruta, json=cuerpo, base_url=BASE, headers=ORIGEN)

    def lista():
        return {g["grupo"]: g for g in cliente.get("/api/grupos", base_url=BASE).json}

    foto = next(f for f in almacen.fichas() if f.archivo.ruta == "foto_baja.jpg")
    nuevo = enviar("/api/grupos").json["grupo"]
    assert lista()[nuevo] == {
        "grupo": nuevo, "nombre": f"Grupo {nuevo}", "tipo": None, "portada": None, "archivos": 0,
        "desactualizado": False, "recuperable": 0, "fijado": False, "porDefecto": False,
        "enEspera": False, "sobran": 0, "rutas": [], "ids": [], "carpeta": False, "padre": None,
        "lugar": None,
    }
    assert cliente.get(f"/api/grupos/{nuevo}", base_url=BASE).json["archivos"] == []
    assert enviar(f"/api/grupos/{nuevo}/renombrar", nombre="Fotos").status_code == 200
    assert enviar("/api/mover", archivos=[foto.archivo.id], grupo=nuevo).json == {"grupo": nuevo}
    assert lista()[nuevo]["nombre"] == "Fotos" and lista()[nuevo]["tipo"] == "imagen"
    assert lista()[nuevo]["desactualizado"] and lista()[foto.grupo]["desactualizado"]
    assert '"hechos": ["cifras"]' in enviar("/api/circuito", hasta="cifras").text
    assert not lista()[nuevo]["desactualizado"]
    video = next(f for f in almacen.fichas() if f.archivo.tipo == "video")
    r = enviar("/api/mover", archivos=[video.archivo.id], grupo=-2)
    assert r.status_code == 409 and "solo admite" in r.json["error"]
    assert enviar("/api/mover", archivos=[video.archivo.id], grupo=nuevo).status_code == 200
    detalle = cliente.get(f"/api/grupos/{nuevo}", base_url=BASE).json
    assert detalle["tipo"] == "mixto" and len(detalle["pistas"]) == 2
    assert sorted(a["tipo"] for a in detalle["archivos"]) == ["imagen", "video"]
    assert enviar(f"/api/grupos/{nuevo}/eliminar").status_code == 409
    assert enviar(f"/api/grupos/{nuevo}/otra").status_code == 404


def test_abre_un_archivo_fuera_del_navegador(cliente, almacen: Almacen, monkeypatch):
    abiertos = []
    monkeypatch.setattr(servidor.apertura, "abrir", lambda ruta, tipo: abiertos.append((ruta, tipo)))
    video = almacen.archivo_por_ruta("ig/video.mp4")
    ruta = f"/api/archivos/{video.id}/abrir"
    assert cliente.post(ruta, json={}, base_url=BASE).status_code == 403, "otra web no puede abrir nada"
    assert cliente.get(ruta, base_url=BASE).status_code == 405
    assert not abiertos
    assert cliente.post(ruta, json={}, base_url=BASE, headers=ORIGEN).status_code == 200
    assert abiertos == [(almacen.ruta_absoluta(video), "video")]
    otra = "/api/archivos/99999/abrir"
    assert cliente.post(otra, json={}, base_url=BASE, headers=ORIGEN).status_code == 404
