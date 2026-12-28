import json
import shutil
from pathlib import Path

import pytest

from tamiz import cli, grupos
from tamiz.almacen import CAJA_DE_IMAGENES, CAJA_DE_VIDEOS, CAJA_MIXTA, COMPILADOS, Almacen
from tamiz.configuracion import Calidad
from tamiz.errores import ErrorOperacion
from tamiz.web.servidor import crear_app


def ficha(almacen, ruta):
    return next(f for f in almacen.fichas() if f.archivo.ruta == ruta)


def rutas(almacen, numero):
    return {f.archivo.ruta for f in grupos.obtener(almacen, numero).fichas}


def pistas(almacen, numero):
    return {p["id"]: p for p in grupos.trazar(almacen, grupos.obtener(almacen, numero))}


def sin_los_que_se_fueron(trazado):
    """Las mismas cifras, pero un extremo que ya no está en el grupo no lleva a ninguna parte."""
    for cifra in (c for p in trazado.values() for c in p["cifras"]):
        cifra["rango"] = [[*e[:2], e[2] if e[2] in trazado else None] for e in cifra["rango"]]
    return trazado


def test_mover_congela_las_estadisticas_hasta_que_se_actualiza(almacen: Almacen):
    video, fragmento, b = (ficha(almacen, r) for r in ("ig/video.mp4", "x/fragmento.mp4", "x/b.mp4"))
    antes = pistas(almacen, video.grupo)
    assert grupos.mover(almacen, fragmento.archivo.id, b.grupo) == b.grupo
    for numero in (video.grupo, b.grupo):
        assert grupos.obtener(almacen, numero).desactualizado
    # Lo que queda sigue como estaba; el recién llegado aún no se compara con nadie.
    despues = pistas(almacen, video.grupo)
    assert despues.keys() == antes.keys() - {fragmento.archivo.id}
    del antes[fragmento.archivo.id]
    antes = sin_los_que_se_fueron(antes)
    assert all(despues[n]["cifras"] == antes[n]["cifras"] for n in despues)
    llegado = pistas(almacen, b.grupo)[fragmento.archivo.id]
    assert not llegado["alineada"] and all(c["marca"] is None for c in llegado["cifras"])
    # Mover no toca lo que cada archivo mide por sí solo.
    assert ficha(almacen, "x/fragmento.mp4").medicion == fragmento.medicion

    grupos.actualizar(almacen, b.grupo, Calidad())
    assert not grupos.obtener(almacen, b.grupo).desactualizado
    assert grupos.obtener(almacen, video.grupo).desactualizado, "cada grupo se actualiza por separado"
    assert pistas(almacen, b.grupo)[fragmento.archivo.id]["cifras"][0]["marca"] == "menor"
    assert sum(f.representante for f in grupos.obtener(almacen, b.grupo).fichas) == 1


def test_las_cifras_de_las_imagenes_tambien_se_congelan(almacen: Almacen):
    baja, foto = ficha(almacen, "foto_baja.jpg"), ficha(almacen, "foto.jpg")
    antes = pistas(almacen, foto.grupo)
    grupos.mover(almacen, baja.archivo.id, None)
    del antes[baja.archivo.id]
    assert pistas(almacen, foto.grupo) == sin_los_que_se_fueron(antes)
    (sola,) = pistas(almacen, ficha(almacen, "foto_baja.jpg").grupo).values()
    assert all(c["marca"] is None for c in sola["cifras"])
    grupos.actualizar(almacen, foto.grupo, Calidad())
    resolucion = pistas(almacen, foto.grupo)[foto.archivo.id]["cifras"][0]
    assert resolucion["marca"] is None and len(resolucion["rango"]) == 1


def test_lo_congelado_por_versiones_anteriores_sigue_valiendo(almacen: Almacen):
    fragmento, video, foto = (
        ficha(almacen, r) for r in ("x/fragmento.mp4", "ig/video.mp4", "foto.jpg")
    )
    grupos.mover(almacen, fragmento.archivo.id, None)
    grupos.mover(almacen, ficha(almacen, "foto_baja.jpg").archivo.id, None)
    # Antes solo se guardaban texto, marca y nota de cuatro cifras, y nada de las imágenes.
    ediciones = almacen.ediciones()
    viejas = [
        p | {"cifras": [{k: c[k] for k in ("texto", "marca", "nota")} for c in p["cifras"][:4]]}
        for p in json.loads(ediciones[video.grupo].congelado)
    ]
    ediciones[video.grupo].congelado, ediciones[foto.grupo].congelado = json.dumps(viejas), "[]"
    for numero in (video.grupo, foto.grupo):
        almacen.guardar_edicion(ediciones[numero])
    cifras = pistas(almacen, video.grupo)[video.archivo.id]["cifras"]
    assert [c["clave"] for c in cifras][:5] == ["duracion", "resolucion", "fps", "bitrate", "detalle"]
    assert [c["marca"] for c in cifras[:4]] == [
        c["marca"] for p in viejas if p["id"] == video.archivo.id for c in p["cifras"]
    ]
    assert pistas(almacen, foto.grupo)[foto.archivo.id]["cifras"][0]["texto"] == "800×480"


def test_en_un_grupo_caben_videos_e_imagenes(almacen: Almacen):
    foto, video = ficha(almacen, "foto_baja.jpg"), ficha(almacen, "x/fragmento.mp4")
    assert grupos.obtener(almacen, video.grupo).tipo == "video"
    grupos.mover(almacen, foto.archivo.id, video.grupo)
    assert grupos.obtener(almacen, video.grupo).tipo == "mixto"
    grupos.actualizar(almacen, video.grupo, Calidad())
    # Nadie sabe de qué fotograma es: va aparte, al principio.
    pista = pistas(almacen, video.grupo)[foto.archivo.id]
    assert not pista["alineada"] and pista["tramos"][0]["fin"] == 0
    nuevo = grupos.crear(almacen)
    assert grupos.obtener(almacen, nuevo).tipo is None
    grupos.mover_varios(almacen, [foto.archivo.id, video.archivo.id], nuevo)
    assert grupos.obtener(almacen, nuevo).tipo == "mixto"
    # Las cajas de un solo tipo y la sala son la excepción.
    for destino, intruso in ((CAJA_DE_VIDEOS, foto), (COMPILADOS, foto), (CAJA_DE_IMAGENES, video)):
        with pytest.raises(ErrorOperacion, match="solo admite"):
            grupos.mover(almacen, intruso.archivo.id, destino)


def test_los_nuevos_siguen_la_serie_a_la_vista(almacen: Almacen):
    visibles = [n for n, g in grupos.todos(almacen).items() if g.a_la_vista]
    sueltos = {f.archivo.ruta for f in almacen.fichas() if f.grupo not in visibles}
    assert sueltos == {"x/unico.mp4", "otra.jpg"}
    nuevo = grupos.crear(almacen)
    assert nuevo == max(visibles) + 1 and grupos.obtener(almacen, nuevo).nombre == f"Grupo {nuevo}"
    assert not rutas(almacen, nuevo)
    a_la_vista = {n for n, g in grupos.todos(almacen).items() if g.a_la_vista}
    assert {f.archivo.ruta for f in almacen.fichas() if f.grupo not in a_la_vista} == sueltos
    grupos.eliminar(almacen, nuevo)
    with pytest.raises(ErrorOperacion):
        grupos.obtener(almacen, nuevo)
    with pytest.raises(ErrorOperacion, match="vacío"):
        grupos.eliminar(almacen, visibles[0])


def test_lo_editado_sobrevive_a_un_nuevo_analisis(dataset: Path, almacen: Almacen):
    origen = ficha(almacen, "ig/video.mp4").grupo
    grupos.renombrar(almacen, origen, "  Mi   viral ")
    propio = grupos.mover(almacen, ficha(almacen, "tiktok/marca.mp4").archivo.id, None)
    shutil.copy(dataset / "x/fragmento.mp4", dataset / "x/fragmento_nuevo.mp4")
    assert cli.principal(["analizar", str(dataset)]) == 0
    assert grupos.obtener(almacen, origen).nombre == "Mi viral"
    assert rutas(almacen, propio) == {"tiktok/marca.mp4"}
    # La copia nueva entra en el grupo editado al que se parece.
    assert rutas(almacen, origen) == {
        "ig/video.mp4", "tiktok/video.mp4", "x/fragmento.mp4", "x/fragmento_nuevo.mp4"
    }
    todos = grupos.todos(almacen)
    assert not any(g.desactualizado for g in todos.values())
    assert sum(len(g.fichas) for g in todos.values()) == len(almacen.fichas())
    grupos.renombrar(almacen, origen, "")
    assert grupos.obtener(almacen, origen).nombre == f"Grupo {origen}"


def ids_de(almacen, *elegidas):
    return [ficha(almacen, r).archivo.id for r in elegidas]


def test_limpiar_manda_a_la_papelera_solo_lo_elegido(
    dataset: Path, almacen: Almacen, papelera: Path
):
    numero = ficha(almacen, "ig/video.mp4").grupo
    ids = ids_de(almacen, "tiktok/marca.mp4", "x/fragmento.mp4")
    original = (dataset / "tiktok/marca.mp4").read_bytes()
    hecho = grupos.limpiar(almacen, numero, ids)
    assert (hecho.movidos, hecho.quedan) == (2, 2)
    assert (papelera / "marca.mp4").read_bytes() == original
    assert not (dataset / "x/fragmento.mp4").exists() and (dataset / "foto_baja.jpg").exists()
    grupo = grupos.obtener(almacen, numero)
    assert rutas(almacen, numero) == {"ig/video.mp4", "tiktok/video.mp4"} and grupo.desactualizado
    assert len(pistas(almacen, numero)) == 2
    # Restaurado desde la papelera vuelve a su grupo.
    shutil.move(papelera / "marca.mp4", dataset / "tiktok/marca.mp4")
    assert "tiktok/marca.mp4" in rutas(almacen, numero)


def test_los_apartados_con_el_ojo_no_se_comparan(almacen: Almacen):
    video, baja = ficha(almacen, "ig/video.mp4"), ficha(almacen, "tiktok/video.mp4").archivo.id
    grupo = grupos.obtener(almacen, video.grupo)

    def marcas(fuera=()):
        trazado = grupos.trazar(almacen, grupos.obtener(almacen, grupo.numero), fuera)
        return {p["id"]: {c["clave"]: c["marca"] for c in p["cifras"]} for p in trazado}

    assert marcas()[baja]["resolucion"] == "menor"
    sin = marcas([baja])
    assert {x["resolucion"] for x in sin.values()} == {None} and set(sin[baja].values()) == {None}
    # Si el grupo cambia, se congela como se estaba viendo.
    otro = ficha(almacen, "x/fragmento.mp4").archivo.id
    grupos.mover_varios(almacen, [otro], None, [baja])
    del sin[otro]
    assert marcas() == sin


def test_el_contenido_propio_sale_de_lo_que_no_tiene_nadie_mas(dataset: Path, almacen: Almacen):
    numero = ficha(almacen, "ig/video.mp4").grupo
    enteros = ids_de(almacen, "ig/video.mp4", "tiktok/video.mp4", "tiktok/marca.mp4")
    (fragmento,) = ids_de(almacen, "x/fragmento.mp4")

    def propio(fuera=()):
        grupo = grupos.obtener(almacen, numero)
        trazado = grupos.trazar(almacen, grupo, fuera)
        return {p["id"]: next((c for c in p["cifras"] if c["clave"] == "propio"), None) for p in trazado}

    assert {c["texto"] for c in propio().values()} == {"0.0 s"}
    solo = propio(enteros[1:])
    assert solo[enteros[1]] is None and solo[fragmento]["marca"] is None
    assert solo[enteros[0]]["marca"] == "especial"
    assert float(solo[enteros[0]]["texto"].split()[0]) == pytest.approx(4, abs=0.6)


def test_lo_que_no_es_de_ningun_grupo_va_a_su_caja(dataset: Path, almacen: Almacen, papelera: Path):
    assert rutas(almacen, CAJA_DE_VIDEOS) == {"x/unico.mp4"}
    assert rutas(almacen, CAJA_DE_IMAGENES) == {"otra.jpg"}
    # El que se queda solo sin que nadie lo decida va con ellos.
    numero = ficha(almacen, "x/b.mp4").grupo
    shutil.move(dataset / "x/b.mp4", papelera / "b.mp4")
    assert not grupos.obtener(almacen, numero).a_la_vista
    espera = {f.archivo.ruta: f for f in grupos.obtener(almacen, CAJA_DE_VIDEOS).fichas}
    assert espera.keys() == {"x/unico.mp4", "x/b_espejo.mp4"}
    # No se ha quedado ahí: si su copia vuelve, vuelve el grupo.
    shutil.move(papelera / "b.mp4", dataset / "x/b.mp4")
    assert rutas(almacen, numero) == {"x/b.mp4", "x/b_espejo.mp4"}
    # Y una copia nueva lo saca de la caja al analizar.
    shutil.copy(dataset / "x/unico.mp4", dataset / "x/unico_2.mp4")
    assert cli.principal(["analizar", str(dataset)]) == 0
    assert rutas(almacen, CAJA_DE_VIDEOS) == set()
    assert rutas(almacen, ficha(almacen, "x/unico.mp4").grupo) == {"x/unico.mp4", "x/unico_2.mp4"}


def test_un_grupo_limpiado_se_queda_aunque_le_quede_uno(dataset: Path, almacen: Almacen, papelera: Path):
    numero = ficha(almacen, "x/b.mp4").grupo
    grupos.limpiar(almacen, numero, ids_de(almacen, "x/b.mp4"))
    grupo = grupos.obtener(almacen, numero)
    (queda,) = grupo.fichas
    # No queda nada que recalcular.
    assert queda.archivo.ruta == "x/b_espejo.mp4" and not grupo.desactualizado
    assert cli.principal(["analizar", str(dataset)]) == 0
    assert rutas(almacen, numero) == {"x/b_espejo.mp4"}
    shutil.move(papelera / "b.mp4", dataset / "x/b.mp4")
    assert cli.principal(["analizar", str(dataset)]) == 0
    assert rutas(almacen, numero) == {"x/b.mp4", "x/b_espejo.mp4"}


def test_de_una_caja_se_sale_a_mano(almacen: Almacen):
    unico = ficha(almacen, "x/unico.mp4").archivo.id
    b = ficha(almacen, "x/b.mp4").grupo
    grupos.mover(almacen, unico, b)
    assert "x/unico.mp4" in rutas(almacen, b) and not rutas(almacen, CAJA_DE_VIDEOS)


def test_limpiar_no_actua_si_algo_no_cuadra(dataset: Path, almacen: Almacen):
    numero = ficha(almacen, "x/b.mp4").grupo
    with pytest.raises(ErrorOperacion, match="nada seleccionado"):
        grupos.limpiar(almacen, numero, [])
    ids = ids_de(almacen, "x/b.mp4", "x/b_espejo.mp4")
    with pytest.raises(ErrorOperacion, match="ha cambiado"):
        grupos.limpiar(almacen, numero, [ids[0], *ids_de(almacen, "foto.jpg")])
    with pytest.raises(ErrorOperacion, match="sin ningún archivo"):
        grupos.limpiar(almacen, numero, ids)
    (dataset / "x/b_espejo.mp4").write_bytes(b"otra cosa")
    with pytest.raises(ErrorOperacion, match="mp4 cambió"):
        grupos.limpiar(almacen, numero, ids, vaciar=True)
    assert (dataset / "x/b.mp4").exists() and (dataset / "x/b_espejo.mp4").exists()
    assert not grupos.obtener(almacen, numero).desactualizado
    assert grupos.limpiar(almacen, numero, ids[:1]).movidos == 1


def test_en_la_caja_mixta_cabe_de_todo_y_nadie_se_compara(dataset: Path, almacen: Almacen):
    dentro = ["ig/video.mp4", "tiktok/marca.mp4", "foto.jpg", "x/foto.png"]
    copia = ficha(almacen, "x/foto.png").motivo or ficha(almacen, "foto.jpg").motivo
    assert copia.startswith("copia exacta de ")
    assert grupos.mover_varios(almacen, ids_de(almacen, *dentro), CAJA_MIXTA) == CAJA_MIXTA
    caja = grupos.obtener(almacen, CAJA_MIXTA)
    assert (caja.clase, caja.tipo, caja.nombre) == ("caja", "mixto", "Caja mixta") and not caja.compite
    vista = crear_app(almacen, 8051).test_client().get(
        f"/api/grupos/{CAJA_MIXTA}", base_url="http://127.0.0.1:8051"
    ).json
    assert vista["clase"] == "caja" and not vista["compilados"]
    # Tienen pista, como en cualquier sitio, pero cada uno empieza en la suya y no coincide con nadie.
    assert len(vista["pistas"]) == 4
    for p in vista["pistas"]:
        assert not p["alineada"] and not p["coincide"] and p["tramos"][0]["inicio"] == 0
    assert [a["ruta"] for a in vista["archivos"]] == sorted(dentro)
    for a in vista["archivos"]:
        assert not a["rasgos"] and not a["motivo"] and a["cifras"]
        assert all(c["marca"] is None and not c["rango"] and c["clave"] != "nota" for c in a["cifras"])
    # Ni se quita, ni se limpia, ni la vacía un análisis.
    with pytest.raises(ErrorOperacion):
        grupos.eliminar(almacen, CAJA_MIXTA)
    with pytest.raises(ErrorOperacion, match="De una caja"):
        grupos.limpiar(almacen, CAJA_MIXTA, ids_de(almacen, "foto.jpg"))
    assert cli.principal(["analizar", str(dataset)]) == 0
    assert rutas(almacen, CAJA_MIXTA) == set(dentro)
    # Al salir de ella vuelven a medirse entre sí.
    nuevo = grupos.mover_varios(almacen, ids_de(almacen, *dentro[:2]), None)
    grupos.actualizar(almacen, nuevo, Calidad())
    assert any(c["marca"] for p in pistas(almacen, nuevo).values() for c in p["cifras"])
