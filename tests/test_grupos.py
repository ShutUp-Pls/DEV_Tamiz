import json
import shutil
from pathlib import Path

import pytest

from tamiz import cli, grupos, relevo
from tamiz.almacen import COMPILADOS, IMAGENES_EN_ESPERA, VIDEOS_EN_ESPERA, Almacen
from tamiz.configuracion import Calidad, Decision
from tamiz.errores import ErrorOperacion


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
    # Mover no toca lo que cada archivo mide por sí solo ni lo decidido sobre él.
    assert ficha(almacen, "x/fragmento.mp4").medicion == fragmento.medicion
    assert ficha(almacen, "x/fragmento.mp4").sugerencia == fragmento.sugerencia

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
    # Los que existen siempre son la excepción.
    for destino, intruso in ((VIDEOS_EN_ESPERA, foto), (COMPILADOS, foto), (IMAGENES_EN_ESPERA, video)):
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


def test_al_actualizar_siempre_hay_una_sugerida(almacen: Almacen):
    nuevo = grupos.mover(almacen, ficha(almacen, "tiktok/video.mp4").archivo.id, None)
    grupos.mover(almacen, ficha(almacen, "tiktok/marca.mp4").archivo.id, nuevo)
    assert {f.sugerencia for f in grupos.obtener(almacen, nuevo).fichas} == {"descartar"}
    grupos.actualizar(almacen, nuevo, Calidad())
    (sugerida,) = [f for f in grupos.obtener(almacen, nuevo).fichas if f.sugerencia == "conservar"]
    assert sugerida.representante and "mejor nota" in sugerida.motivo


def marcar(almacen, *elegidas):
    ids = [ficha(almacen, r).archivo.id for r in elegidas]
    almacen.decidir(ids)
    return ids


def test_limpiar_manda_a_la_papelera_solo_lo_marcado_en_ese_grupo(
    dataset: Path, almacen: Almacen, papelera: Path
):
    numero = ficha(almacen, "ig/video.mp4").grupo
    ids = marcar(almacen, "tiktok/marca.mp4", "x/fragmento.mp4")
    marcar(almacen, "foto_baja.jpg")
    original = (dataset / "tiktok/marca.mp4").read_bytes()
    hecho = grupos.limpiar(almacen, numero, ids)
    assert (hecho.movidos, hecho.quedan) == (2, 2)
    assert (papelera / "marca.mp4").read_bytes() == original
    assert not (dataset / "x/fragmento.mp4").exists() and (dataset / "foto_baja.jpg").exists()
    grupo = grupos.obtener(almacen, numero)
    assert rutas(almacen, numero) == {"ig/video.mp4", "tiktok/video.mp4"} and grupo.desactualizado
    assert len(pistas(almacen, numero)) == 2
    # Restaurado desde la papelera vuelve a su grupo, y sin la marca.
    shutil.move(papelera / "marca.mp4", dataset / "tiktok/marca.mp4")
    assert "tiktok/marca.mp4" in rutas(almacen, numero)
    assert not ficha(almacen, "tiktok/marca.mp4").descartado


def con_marcas(almacen, numero):
    """El grupo como se enseña: con las sugerencias al día de lo marcado."""
    grupo = grupos.obtener(almacen, numero)
    relevo.sin_contar(almacen, grupo, {f.archivo.id for f in grupo.fichas if f.descartado}, Decision())
    return {f.archivo.ruta: f for f in grupo.fichas}


def la_mejor(fichas):
    (mejor,) = [ruta for ruta, f in fichas.items() if f.representante]
    assert fichas[mejor].conviene and fichas[mejor].motivo == "mejor copia del grupo"
    return mejor


def test_marcar_la_mejor_ensena_la_siguiente_y_desmarcarla_la_devuelve(almacen: Almacen):
    numero = ficha(almacen, "ig/video.mp4").grupo
    antes = con_marcas(almacen, numero)
    assert la_mejor(antes) == "ig/video.mp4"
    vistas = []
    while len(vistas) < len(antes):
        ahora = con_marcas(almacen, numero)
        vistas.append(la_mejor(ahora))
        assert not ahora[vistas[-1]].descartado, "la mejor es siempre de las que quedan"
        assert not any(ahora[r].representante for r in vistas[:-1])
        marcar(almacen, *vistas)
    assert sorted(vistas) == sorted(antes), "marcando una tras otra se recorren todas"
    # Con todo marcado no hay siguiente: se queda lo que se decidió.
    assert la_mejor(con_marcas(almacen, numero)) == "ig/video.mp4"
    almacen.decidir(conservar=[f.archivo.id for f in antes.values()])
    despues = con_marcas(almacen, numero)
    assert {r: (f.sugerencia, f.motivo) for r, f in despues.items()} == {
        r: (f.sugerencia, f.motivo) for r, f in antes.items()
    }


def test_marcar_una_que_no_es_la_mejor_no_mueve_la_estrella(almacen: Almacen):
    numero = ficha(almacen, "ig/video.mp4").grupo
    antes = {r: (f.sugerencia, f.motivo) for r, f in con_marcas(almacen, numero).items()}
    marcar(almacen, "x/fragmento.mp4")
    ahora = con_marcas(almacen, numero)
    assert la_mejor(ahora) == "ig/video.mp4"
    assert {r: (f.sugerencia, f.motivo) for r, f in ahora.items()} == antes


def test_entre_copias_exactas_habla_la_que_no_esta_marcada(dataset: Path, almacen: Almacen):
    (dataset / "otra").mkdir()
    shutil.copy2(dataset / "ig/video.mp4", dataset / "otra/copia.mp4")
    assert cli.principal(["analizar", str(dataset)]) == 0
    numero = ficha(almacen, "ig/video.mp4").grupo
    mejor = la_mejor(con_marcas(almacen, numero))
    (copia,) = {"ig/video.mp4", "otra/copia.mp4"} - {mejor}
    marcar(almacen, mejor)
    ahora = con_marcas(almacen, numero)
    assert la_mejor(ahora) == copia and ahora[mejor].motivo == f"copia exacta de {copia}"


def test_al_limpiar_la_mejor_se_queda_la_estrella_donde_se_ensenaba(almacen: Almacen):
    numero = ficha(almacen, "ig/video.mp4").grupo
    ids = marcar(almacen, "ig/video.mp4")
    siguiente = la_mejor(con_marcas(almacen, numero))
    grupos.limpiar(almacen, numero, ids)
    grupo = grupos.obtener(almacen, numero)
    assert la_mejor({f.archivo.ruta: f for f in grupo.fichas}) == siguiente and grupo.desactualizado
    assert grupos.sin_respaldo(almacen, grupo) == []


def test_a_la_papelera_sin_marcar_primero(dataset: Path, almacen: Almacen, papelera: Path):
    numero = ficha(almacen, "ig/video.mp4").grupo
    elegido = ficha(almacen, "x/fragmento.mp4").archivo.id
    marcar(almacen, "tiktok/marca.mp4")
    ajeno = ficha(almacen, "x/b.mp4").archivo.id
    with pytest.raises(ErrorOperacion, match="cambió"):
        grupos.limpiar(almacen, numero, [elegido, ajeno], directos=True)
    hecho = grupos.limpiar(almacen, numero, [elegido], directos=True)
    assert (hecho.movidos, hecho.quedan) == (1, 3) and (papelera / "fragmento.mp4").exists()
    assert (dataset / "tiktok/marca.mp4").exists() and ficha(almacen, "tiktok/marca.mp4").descartado
    todos = [f.archivo.id for f in grupos.obtener(almacen, numero).fichas]
    with pytest.raises(ErrorOperacion, match="sin ningún"):
        grupos.limpiar(almacen, numero, todos, directos=True)


def test_si_la_mejor_desaparece_la_estrella_vuelve_a_quien_dependia_de_ella(
    dataset: Path, almacen: Almacen, papelera: Path
):
    numero = ficha(almacen, "ig/video.mp4").grupo
    assert grupos.sin_respaldo(almacen, grupos.obtener(almacen, numero)) == []
    shutil.move(dataset / "ig/video.mp4", papelera / "video.mp4")
    (huerfano,) = grupos.sin_respaldo(almacen, grupos.obtener(almacen, numero))
    # Basta una de las copias enteras; el fragmento está dentro de ella.
    assert huerfano.archivo.ruta in {"tiktok/video.mp4", "tiktok/marca.mp4"}
    grupos.actualizar(almacen, numero, Calidad())
    grupo = grupos.obtener(almacen, numero)
    (sugerida,) = [f for f in grupo.fichas if f.sugerencia == "conservar"]
    assert sugerida.archivo.ruta == huerfano.archivo.ruta
    assert grupos.sin_respaldo(almacen, grupo) == []


def test_mover_no_deja_sin_respaldo_si_la_copia_sigue_en_otro_grupo(almacen: Almacen):
    origen = ficha(almacen, "x/b.mp4").grupo
    grupos.mover(almacen, ficha(almacen, "x/b.mp4").archivo.id, None)
    assert grupos.sin_respaldo(almacen, grupos.obtener(almacen, origen)) == []
    marcar(almacen, "x/b.mp4")
    assert len(grupos.sin_respaldo(almacen, grupos.obtener(almacen, origen))) == 1


def test_lo_que_no_es_de_ningun_grupo_espera(dataset: Path, almacen: Almacen, papelera: Path):
    assert rutas(almacen, VIDEOS_EN_ESPERA) == {"x/unico.mp4"}
    assert rutas(almacen, IMAGENES_EN_ESPERA) == {"otra.jpg"}
    # El que se queda solo sin que nadie lo decida, aunque no fuera el sugerido, va con ellos.
    numero = ficha(almacen, "x/b.mp4").grupo
    shutil.move(dataset / "x/b.mp4", papelera / "b.mp4")
    assert not grupos.obtener(almacen, numero).a_la_vista
    espera = {f.archivo.ruta: f for f in grupos.obtener(almacen, VIDEOS_EN_ESPERA).fichas}
    assert espera.keys() == {"x/unico.mp4", "x/b_espejo.mp4"}
    assert espera["x/b_espejo.mp4"].motivo == "sin copias" and espera["x/b_espejo.mp4"].conviene
    # No se ha quedado ahí: si su copia vuelve, vuelve el grupo.
    shutil.move(papelera / "b.mp4", dataset / "x/b.mp4")
    assert rutas(almacen, numero) == {"x/b.mp4", "x/b_espejo.mp4"}
    # Y una copia nueva lo saca de la espera al analizar.
    shutil.copy(dataset / "x/unico.mp4", dataset / "x/unico_2.mp4")
    assert cli.principal(["analizar", str(dataset)]) == 0
    assert rutas(almacen, VIDEOS_EN_ESPERA) == set()
    assert rutas(almacen, ficha(almacen, "x/unico.mp4").grupo) == {"x/unico.mp4", "x/unico_2.mp4"}


def test_un_grupo_limpiado_se_queda_aunque_le_quede_uno(dataset: Path, almacen: Almacen, papelera: Path):
    numero = ficha(almacen, "x/b.mp4").grupo
    grupos.limpiar(almacen, numero, marcar(almacen, "x/b.mp4"))
    grupo = grupos.obtener(almacen, numero)
    (queda,) = grupo.fichas
    # Ya no hay copia mejor, y no queda nada que recalcular.
    assert queda.archivo.ruta == "x/b_espejo.mp4" and not grupo.desactualizado
    assert (queda.motivo, queda.conviene, queda.representante) == ("sin copias", True, True)
    assert cli.principal(["analizar", str(dataset)]) == 0
    assert rutas(almacen, numero) == {"x/b_espejo.mp4"}
    shutil.move(papelera / "b.mp4", dataset / "x/b.mp4")
    assert cli.principal(["analizar", str(dataset)]) == 0
    assert rutas(almacen, numero) == {"x/b.mp4", "x/b_espejo.mp4"}


def test_de_la_espera_se_sale_a_mano(almacen: Almacen):
    unico = ficha(almacen, "x/unico.mp4").archivo.id
    b = ficha(almacen, "x/b.mp4").grupo
    grupos.mover(almacen, unico, b)
    assert "x/unico.mp4" in rutas(almacen, b) and not rutas(almacen, VIDEOS_EN_ESPERA)
    assert ficha(almacen, "x/unico.mp4").motivo == "estaba en Videos en espera"


def test_limpiar_no_actua_si_algo_no_cuadra(dataset: Path, almacen: Almacen):
    numero = ficha(almacen, "x/b.mp4").grupo
    with pytest.raises(ErrorOperacion, match="nada seleccionado"):
        grupos.limpiar(almacen, numero, [])
    ids = marcar(almacen, "x/b.mp4", "x/b_espejo.mp4")
    with pytest.raises(ErrorOperacion, match="cambió mientras"):
        grupos.limpiar(almacen, numero, ids[:1])
    with pytest.raises(ErrorOperacion, match="sin ningún archivo"):
        grupos.limpiar(almacen, numero, ids)
    (dataset / "x/b_espejo.mp4").write_bytes(b"otra cosa")
    with pytest.raises(ErrorOperacion, match="mp4 cambió"):
        grupos.limpiar(almacen, numero, ids, vaciar=True)
    assert (dataset / "x/b.mp4").exists() and (dataset / "x/b_espejo.mp4").exists()
    assert not grupos.obtener(almacen, numero).desactualizado
    almacen.decidir(conservar=[ids[1]])
    assert grupos.limpiar(almacen, numero, ids[:1]).movidos == 1
