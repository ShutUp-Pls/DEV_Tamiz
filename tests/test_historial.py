"""Volver atrás, y otra vez adelante, en lo que se hace con los grupos."""

import contextlib
import json
import shutil
import sqlite3
from pathlib import Path

import pytest
from conftest import fichas

from tamiz import carpetas, cli, clips, disco, grupos, historial, papelera
from tamiz.almacen import COMPILADOS, VIDEOS_EN_ESPERA, Almacen
from tamiz.configuracion import DIRECTORIO_TRABAJO, Configuracion
from tamiz.errores import ErrorOperacion
from tamiz.web.servidor import crear_app

BASE = "http://127.0.0.1:8051"
AJUSTES = Configuracion()


def retrato(almacen: Almacen) -> dict:
    """Todo lo que se ve: los grupos, quién hay en cada uno y qué se dice de ellos."""
    return {
        n: (g.nombre, g.padre, g.carpeta, g.lugar, g.desactualizado,
            {f.archivo.ruta: json.dumps(vars(f.medicion), default=vars) for f in g.fichas},
            json.dumps(grupos.trazar(almacen, g)))
        for n, g in grupos.todos(almacen).items() if g.a_la_vista
    }


def en_disco(raiz: Path) -> dict[str, bytes]:
    return {p.relative_to(raiz).as_posix(): p.read_bytes()
            for p in raiz.rglob("*") if p.is_file() and DIRECTORIO_TRABAJO not in p.parts}


def ids(almacen: Almacen, *rutas: str) -> list[int]:
    todas = fichas(almacen)
    return [todas[r].archivo.id for r in rutas]


def tirar(almacen: Almacen, *rutas: str, vaciar: bool = False) -> None:
    numero = fichas(almacen)[rutas[0]].grupo
    with historial.anotar(almacen, f"tirar {', '.join(rutas)}"):
        grupos.limpiar(almacen, numero, ids(almacen, *rutas), vaciar)


def llevar(almacen: Almacen, destino: int | None, *rutas: str) -> int:
    with historial.anotar(almacen, f"llevar {', '.join(rutas)}"):
        return grupos.mover_varios(almacen, ids(almacen, *rutas), destino)


def rehacer(almacen: Almacen, numero: int) -> historial.Vuelta:
    return historial.volver(almacen, numero, historial.de_grupo(almacen, numero)[0].id)


def test_lo_eliminado_vuelve_de_la_papelera_como_estaba(
    dataset: Path, almacen: Almacen, papelera: Path
):
    antes, archivos = retrato(almacen), en_disco(dataset)
    numero, tirados = fichas(almacen)["ig/video.mp4"].grupo, set(papelera.glob("*"))
    tirar(almacen, "ig/video.mp4", "x/fragmento.mp4")
    despues = retrato(almacen)
    assert len(en_disco(dataset)) == len(archivos) - 2 and despues[numero][4]
    vuelta = historial.deshacer(almacen)
    assert (vuelta.pasos, vuelta.grupo, vuelta.fallos) == (
        ["tirar ig/video.mp4, x/fragmento.mp4"], numero, [])
    assert retrato(almacen) == antes and en_disco(dataset) == archivos
    assert set(papelera.glob("*")) == tirados, "no deja nada atrás"
    with pytest.raises(ErrorOperacion, match="nada que deshacer"):
        historial.deshacer(almacen)
    rehacer(almacen, numero)
    assert retrato(almacen) == despues and len(en_disco(dataset)) == len(archivos) - 2


def test_se_vuelve_a_cualquier_paso_de_un_grupo(dataset: Path, almacen: Almacen):
    numero = fichas(almacen)["ig/video.mp4"].grupo
    estados = [retrato(almacen)]
    with historial.anotar(almacen, "nombrar"):
        grupos.renombrar(almacen, numero, "Playa")
    estados.append(retrato(almacen))
    tirar(almacen, "tiktok/marca.mp4")
    estados.append(retrato(almacen))
    llevar(almacen, None, "x/fragmento.mp4", "tiktok/video.mp4")
    estados.append(retrato(almacen))
    pasos = historial.de_grupo(almacen, numero)
    assert [p.texto.split()[0] for p in pasos] == ["llevar", "tirar", "nombrar"]
    puntos = [0, *(p.id for p in reversed(pasos))]
    for i in (1, 3, 0, 2, 3):
        vuelta = historial.volver(almacen, numero, puntos[i])
        assert not vuelta.fallos and retrato(almacen) == estados[i], i
    assert not any(p.deshecho for p in historial.de_grupo(almacen, numero))


def test_un_grupo_vuelve_atras_sin_tocar_los_demas(almacen: Almacen):
    f = fichas(almacen)
    a, fotos = f["ig/video.mp4"].grupo, f["foto.jpg"].grupo
    tirar(almacen, "tiktok/marca.mp4")
    tirar(almacen, "foto_baja.jpg")
    solo_a = historial.planear(almacen, a, 0)[0]
    assert [p.texto for p in solo_a] == ["tirar tiktok/marca.mp4"]
    historial.volver(almacen, a, 0)
    assert "tiktok/marca.mp4" in fichas(almacen) and "foto_baja.jpg" not in fichas(almacen)
    # Si lo de uno depende de lo del otro, va detrás, y se puede saber antes de hacerlo.
    llevar(almacen, fotos, "x/b.mp4")
    llevar(almacen, a, "x/b.mp4")
    atras, _ = historial.planear(almacen, fotos, historial.de_grupo(almacen, fotos)[-1].id)
    assert [p.texto for p in atras] == ["llevar x/b.mp4", "llevar x/b.mp4"]
    nuevo = llevar(almacen, None, "tiktok/video.mp4")
    ajenos = [p for p in historial.planear(almacen, a, 0)[0] if a not in p.grupos]
    assert not ajenos
    llevar(almacen, VIDEOS_EN_ESPERA, "tiktok/video.mp4")
    ajenos = [p for p in historial.planear(almacen, a, 0)[0] if a not in p.grupos]
    assert len(ajenos) == 1 and nuevo in ajenos[0].grupos


def test_al_seguir_por_otro_camino_se_olvida_lo_deshecho(almacen: Almacen):
    a, fotos = (fichas(almacen)[r].grupo for r in ("ig/video.mp4", "foto.jpg"))
    tirar(almacen, "tiktok/marca.mp4")
    tirar(almacen, "foto_baja.jpg")
    historial.volver(almacen, a, 0)
    historial.volver(almacen, fotos, 0)
    tirar(almacen, "tiktok/video.mp4")
    assert [(p.texto, p.deshecho) for p in historial.de_grupo(almacen, a)] == [
        ("tirar tiktok/video.mp4", False)]
    assert [p.deshecho for p in historial.de_grupo(almacen, fotos)] == [True], "ese no se toca"
    rehacer(almacen, fotos)
    assert "foto_baja.jpg" not in fichas(almacen)


def test_si_se_analiza_entre_medias_tambien_vuelve(dataset: Path, almacen: Almacen):
    antes = {g: x[5].keys() for g, x in retrato(almacen).items()}
    f = fichas(almacen)
    numero, medicion = f["ig/video.mp4"].grupo, f["tiktok/marca.mp4"].medicion
    tirar(almacen, "tiktok/marca.mp4", "x/fragmento.mp4")
    tirar(almacen, "x/b.mp4")
    assert cli.principal(["analizar", str(dataset)]) == 0
    assert almacen.archivo_por_ruta("tiktok/marca.mp4") is None, "el índice ya no lo conoce"
    assert not historial.deshacer(almacen).fallos and not historial.deshacer(almacen).fallos
    assert {g: x[5].keys() for g, x in retrato(almacen).items()} == antes
    assert fichas(almacen)["tiktok/marca.mp4"].medicion == medicion
    trazado = grupos.trazar(almacen, grupos.obtener(almacen, numero))
    grupos.actualizar(almacen, numero, AJUSTES.calidad)
    trazado = grupos.trazar(almacen, grupos.obtener(almacen, numero))
    assert len(trazado) == 4 and all(p["alineada"] for p in trazado), "sin volver a analizar"
    assert cli.principal(["analizar", str(dataset)]) == 0
    assert {g: x[5].keys() for g, x in retrato(almacen).items()} == antes


def test_lo_creado_y_lo_sustituido_se_deshace(raiz: Path, indice: Almacen):
    antes, archivos = retrato(indice), en_disco(raiz)
    nada, suma = contextlib.nullcontext(), fichas(indice)["suma.mp4"].archivo
    clips.crear(indice, AJUSTES, suma, [(0, 2), (5, 7)], None, nada)
    clips.extraer_fotograma(indice, AJUSTES, suma, 1.0, None, nada)
    clips.sustituir(indice, AJUSTES, suma, [(0, 4)], True, nada)
    recortado = (raiz / "suma.mp4").read_bytes()
    pasos = indice.pasos()
    assert [p.texto for p in pasos] == [
        "Crear 2 clips de «suma.mp4»", "Extraer un fotograma de «suma.mp4»", "Recortar «suma.mp4»"]
    assert not historial.deshacer(indice).fallos
    assert (raiz / "suma.mp4").read_bytes() == archivos["suma.mp4"]
    assert retrato(indice)[COMPILADOS][5] == antes[COMPILADOS][5]
    for _ in range(2):
        assert not historial.deshacer(indice).fallos
    assert en_disco(raiz) == archivos and retrato(indice) == antes
    rehacer(indice, COMPILADOS)
    assert (raiz / "suma.mp4").read_bytes() == recortado
    historial.volver(indice, COMPILADOS, 0)
    assert en_disco(raiz) == archivos and retrato(indice) == antes


def test_las_carpetas_y_su_orden_se_deshacen_tambien_en_el_disco(dataset: Path, almacen: Almacen):
    f, archivos = fichas(almacen), en_disco(dataset)
    a, b = f["ig/video.mp4"].grupo, f["x/b.mp4"].grupo
    disco.activar(almacen, True)
    disco.sincronizar(almacen)
    antes = retrato(almacen)
    with historial.anotar(almacen, "carpeta"):
        numero = carpetas.crear(almacen, [a, b])
        carpetas.ordenar(almacen, [b], [b, a])
    disco.sincronizar(almacen)
    movidos = en_disco(dataset)
    assert movidos.keys() != archivos.keys()
    # Lo que se tira desde una carpeta vuelve aunque después ya no exista.
    tirar(almacen, *[r for r in fichas(almacen) if r.endswith("b_espejo.mp4")])
    disco.sincronizar(almacen)
    historial.deshacer(almacen)
    disco.sincronizar(almacen)
    assert en_disco(dataset) == movidos
    historial.deshacer(almacen)
    disco.sincronizar(almacen)
    assert en_disco(dataset) == archivos and retrato(almacen) == antes
    assert numero not in grupos.todos(almacen)
    assert not any(p.is_dir() and not any(p.iterdir()) for p in dataset.iterdir())


def test_no_pisa_lo_que_haya_en_su_sitio(dataset: Path, almacen: Almacen):
    contenido = (dataset / "foto_baja.jpg").read_bytes()
    tirar(almacen, "foto_baja.jpg")
    (dataset / "foto_baja.jpg").write_bytes(b"otra cosa")
    assert not historial.deshacer(almacen).fallos
    assert (dataset / "foto_baja.jpg").read_bytes() == b"otra cosa"
    assert (dataset / "foto_baja_2.jpg").read_bytes() == contenido
    grupo = grupos.obtener(almacen, fichas(almacen)["foto.jpg"].grupo)
    assert "foto_baja_2.jpg" in {f.archivo.ruta for f in grupo.fichas}


def test_lo_que_ya_no_se_puede_recuperar_se_dice(dataset: Path, almacen: Almacen, papelera: Path):
    numero = fichas(almacen)["ig/video.mp4"].grupo
    habia = set(papelera.glob("*"))
    tirar(almacen, "tiktok/marca.mp4", "x/fragmento.mp4")
    (perdido,) = [p for p in set(papelera.glob("*")) - habia if p.name.startswith("marca")]
    perdido.unlink()
    (fallo,) = historial.deshacer(almacen).fallos
    assert "marca.mp4 ya no está en la papelera" in fallo
    assert {f.archivo.ruta for f in grupos.obtener(almacen, numero).fichas} == {
        "ig/video.mp4", "tiktok/video.mp4", "x/fragmento.mp4"}


def test_restaurado_a_mano_tampoco_estorba(dataset: Path, almacen: Almacen, papelera: Path):
    antes, habia = retrato(almacen), set(papelera.glob("*"))
    tirar(almacen, "tiktok/marca.mp4")
    (tirado,) = set(papelera.glob("*")) - habia
    shutil.move(tirado, dataset / "tiktok/marca.mp4")
    assert not historial.deshacer(almacen).fallos and retrato(almacen) == antes


def test_un_grupo_nuevo_no_hereda_lo_de_otro(almacen: Almacen):
    nuevo = llevar(almacen, None, "x/fragmento.mp4")
    historial.deshacer(almacen)
    assert nuevo not in {n for n, g in grupos.todos(almacen).items() if g.a_la_vista}
    otro = grupos.crear(almacen)
    assert otro != nuevo, "ese número es del que se puede rehacer"
    assert historial.de_grupo(almacen, otro) == []


def test_solo_se_recuerda_lo_que_cambia_algo(almacen: Almacen):
    f = fichas(almacen)
    with historial.anotar(almacen, "nada"):
        grupos.mover_varios(almacen, [f["x/b.mp4"].archivo.id], f["x/b.mp4"].grupo)
    with historial.anotar(almacen, "fijar"):
        grupos.fijar(almacen, f["x/b.mp4"].grupo, True)
    assert almacen.pasos() == []
    with pytest.raises(ErrorOperacion), historial.anotar(almacen, "imposible"):
        grupos.mover_varios(almacen, [99999], None)
    assert almacen.pasos() == []


def test_hay_un_limite(almacen: Almacen, monkeypatch):
    monkeypatch.setattr(historial, "MAXIMO", 3)
    numero = fichas(almacen)["x/b.mp4"].grupo
    for i in range(5):
        with historial.anotar(almacen, f"paso {i}"):
            grupos.renombrar(almacen, numero, f"Nombre {i}")
    assert [p.texto for p in historial.de_grupo(almacen, numero)] == ["paso 4", "paso 3", "paso 2"]
    historial.volver(almacen, numero, 0)
    assert grupos.obtener(almacen, numero).nombre == "Nombre 1"


def test_donde_no_se_puede_mirar_la_papelera_se_explica(almacen: Almacen, monkeypatch):
    monkeypatch.setattr(papelera.sys, "platform", "win32")
    tirar(almacen, "tiktok/marca.mp4")
    (fallo,) = historial.deshacer(almacen).fallos
    assert "Restáuralo desde ella" in fallo


def test_un_indice_anterior_empieza_sin_historial(almacen: Almacen):
    with sqlite3.connect(almacen.directorio / "indice.db") as c:
        c.execute("DROP TABLE pasos")
        c.execute("DROP TABLE tirados")
    abierto = Almacen(almacen.raiz)
    assert abierto.pasos() == []
    tirar(abierto, "tiktok/marca.mp4")
    assert not historial.deshacer(abierto).fallos


def test_desde_la_web(dataset: Path, almacen: Almacen):
    cliente = crear_app(almacen, 8051).test_client()

    def enviar(ruta, **cuerpo):
        return cliente.post(ruta, json=cuerpo, base_url=BASE, headers={"Origin": BASE})

    def pasos(numero):
        r = cliente.get(f"/api/historial?grupo={numero}", base_url=BASE).json["pasos"]
        return [(p["texto"], p["deshecho"]) for p in r]

    assert enviar("/api/historial").status_code == 409, "aún no hay nada"
    assert cliente.post("/api/historial", json={}, base_url=BASE).status_code == 403
    f = fichas(almacen)
    a, b = f["ig/video.mp4"].grupo, f["x/b.mp4"].grupo
    enviar(f"/api/grupos/{a}/limpiar", archivos=[f["tiktok/marca.mp4"].archivo.id])
    enviar(f"/api/grupos/{a}/renombrar", nombre=" La  playa ")
    trozo = f["x/fragmento.mp4"].archivo.id
    enviar("/api/mover", archivos=[trozo], grupo=b)
    enviar("/api/mover", archivos=[trozo], grupo=VIDEOS_EN_ESPERA)
    assert pasos(a) == [
        (f"Llevar «fragmento.mp4» a «Grupo {b}»", False), (f"Llamar «La playa» a «Grupo {a}»", False),
        ("Mover «marca.mp4» a la papelera", False),
    ]
    # Volver al principio arrastra lo que se hizo después en otro grupo: se avisa antes.
    r = enviar("/api/historial", grupo=a, hasta=0).json
    assert r == {"ajenos": ["Llevar «fragmento.mp4» a «Videos en espera»"]}
    assert not any(deshecho for _, deshecho in pasos(a))
    r = enviar("/api/historial", grupo=a, hasta=0, confirmado=True).json
    assert len(r["pasos"]) == 4 and r["grupo"] == a and not r["fallos"]
    assert (dataset / "tiktok/marca.mp4").is_file() and all(x for _, x in pasos(a))
    assert enviar("/api/historial", grupo=a, hasta=99999).status_code == 409
    nuevo = enviar("/api/grupos").json["grupo"]
    assert enviar("/api/historial").json["pasos"] == ["Crear un grupo"]
    assert nuevo not in {g["grupo"] for g in cliente.get("/api/grupos", base_url=BASE).json}
