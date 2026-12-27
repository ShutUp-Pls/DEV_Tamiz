import contextlib
import json
import os
from pathlib import Path

import pytest

from tamiz import carpetas, cli, clips, disco, grupos
from tamiz.almacen import IMAGENES_EN_ESPERA, VIDEOS_EN_ESPERA, Almacen, _con_rutas_nuevas
from tamiz.configuracion import Configuracion
from tamiz.errores import ErrorOperacion
from tamiz.web.servidor import crear_app

BASE = "http://127.0.0.1:8051"
ORIGEN = {"Origin": BASE}


def ficha(almacen, ruta):
    return next(f for f in almacen.fichas() if f.archivo.ruta == ruta)


def padres(almacen):
    return {n: g.padre for n, g in grupos.todos(almacen).items() if g.padre is not None}


def en_disco(raiz: Path) -> set[str]:
    return {
        r.relative_to(raiz).as_posix() for r in raiz.rglob("*")
        if r.is_file() and ".tamiz" not in r.parts
    }


@pytest.fixture
def abf(almacen: Almacen) -> tuple[int, int, int]:
    """Los grupos de A (cuatro videos), de B (dos) y de la foto (tres imágenes)."""
    return tuple(ficha(almacen, r).grupo for r in ("ig/video.mp4", "x/b.mp4", "foto.jpg"))


def aplicar(almacen: Almacen, si: bool = True) -> disco.Resultado:
    disco.activar(almacen, si)
    return disco.sincronizar(almacen)


def test_grupos_dentro_de_grupos(almacen: Almacen, abf):
    a, b, f = abf
    viajes = carpetas.crear(almacen, [a, b])
    assert padres(almacen) == {a: viajes, b: viajes}
    assert grupos.obtener(almacen, viajes).nombre == f"Carpeta {viajes}"
    # Con uno que contiene a otro elegido, solo cuenta el de fuera.
    todo = carpetas.crear(almacen, [viajes, a, f])
    assert padres(almacen) == {a: viajes, b: viajes, viajes: todo, f: todo}
    # Uno nuevo queda dentro del más cercano que los tiene a todos.
    dentro = carpetas.crear(almacen, [a, b])
    assert padres(almacen) == {a: dentro, b: dentro, dentro: viajes, viajes: todo, f: todo}
    mezcla = carpetas.crear(almacen, [a, f])
    assert padres(almacen)[mezcla] == todo
    for destino in (dentro, viajes, todo):
        with pytest.raises(ErrorOperacion, match="dentro de sí misma"):
            carpetas.meter(almacen, [todo], destino)
    with pytest.raises(ErrorOperacion, match="siempre está aparte"):
        carpetas.crear(almacen, [a, VIDEOS_EN_ESPERA])
    with pytest.raises(ErrorOperacion, match="ya no existe"):
        carpetas.meter(almacen, [a], b)
    # Se sale de nivel en nivel.
    carpetas.sacar(almacen, [b])
    assert padres(almacen)[b] == viajes
    carpetas.sacar(almacen, [b, viajes])
    assert padres(almacen)[b] == viajes and viajes not in padres(almacen)
    with pytest.raises(ErrorOperacion, match="tiene grupos dentro"):
        grupos.eliminar(almacen, viajes)
    carpetas.sacar(almacen, [b, dentro])
    grupos.eliminar(almacen, viajes)
    assert viajes not in grupos.todos(almacen)


def test_solo_se_analiza_lo_de_su_raiz(almacen: Almacen, abf):
    a, b, _ = abf
    numero = carpetas.crear(almacen, [a, b])
    vacio = grupos.obtener(almacen, numero)
    assert (vacio.fichas, vacio.tipo, vacio.sobrantes) == ([], None, [])
    antes = json.dumps(grupos.trazar(almacen, grupos.obtener(almacen, a)))
    sueltas = [ficha(almacen, r).archivo.id for r in ("foto.jpg", "foto_baja.jpg")]
    grupos.mover_varios(almacen, sueltas, numero)
    grupos.actualizar(almacen, numero, Configuracion().calidad)
    propio = grupos.obtener(almacen, numero)
    assert propio.tipo == "imagen" and propio.compite
    assert {p["id"] for p in grupos.trazar(almacen, propio)} == set(sueltas)
    assert sum(x.representante for x in propio.fichas) == 1
    assert json.dumps(grupos.trazar(almacen, grupos.obtener(almacen, a))) == antes


def test_la_jerarquia_y_el_orden_sobreviven_a_otro_analisis(dataset: Path, almacen: Almacen, abf):
    a, b, f = abf
    numero = carpetas.crear(almacen, [b, f])
    grupos.renombrar(almacen, numero, "Viajes")
    carpetas.ordenar(almacen, [f], [f, a, b, 999, VIDEOS_EN_ESPERA])
    assert almacen.lugares() == {f: 0, a: 1, b: 2}
    dentro = {f.archivo.ruta for f in grupos.obtener(almacen, b).fichas}
    assert cli.principal(["analizar", str(dataset)]) == 0
    assert padres(almacen) == {b: numero, f: numero}
    assert {f.archivo.ruta for f in grupos.obtener(almacen, b).fichas} == dentro
    assert grupos.obtener(almacen, numero).nombre == "Viajes"
    assert [grupos.obtener(almacen, n).lugar for n in (f, a, b)] == [0, 1, 2]


def test_las_carpetas_llegan_al_disco_y_se_deshacen(dataset: Path, almacen: Almacen, abf):
    a, b, _ = abf
    original = en_disco(dataset)
    marcado = ficha(almacen, "tiktok/video.mp4").archivo
    almacen.decidir(descartar=[marcado.id])
    dentro = carpetas.crear(almacen, [a])
    fuera = carpetas.crear(almacen, [dentro, b])
    grupos.renombrar(almacen, fuera, "Viajes: 2024/25")
    grupos.renombrar(almacen, dentro, ".Playa ")
    assert disco.sincronizar(almacen).movidos == 0 and en_disco(dataset) == original
    hecho = aplicar(almacen)
    assert (hecho.movidos, hecho.fallidos) == (6, [])
    assert en_disco(dataset) == {
        "foto.jpg", "foto_baja.jpg", "otra.jpg", "x/foto.png", "x/unico.mp4", "notas.txt", "roto.mp4",
        "Viajes- 2024-25/b.mp4", "Viajes- 2024-25/b_espejo.mp4", "Viajes- 2024-25/Playa/video.mp4",
        "Viajes- 2024-25/Playa/video_2.mp4", "Viajes- 2024-25/Playa/marca.mp4",
        "Viajes- 2024-25/Playa/fragmento.mp4",
    }
    # Todo lo decidido va con cada archivo, y repetirlo no mueve nada.
    assert [x.archivo.id for x in almacen.fichas() if x.descartado] == [marcado.id]
    assert len(grupos.obtener(almacen, a).fichas) == 4
    assert disco.sincronizar(almacen).movidos == 0
    # Tampoco al analizar, que reconoce los archivos en su sitio nuevo.
    antes = {x.archivo.id: x.archivo.ruta for x in almacen.fichas()}
    assert cli.principal(["analizar", str(dataset)]) == 0
    assert {x.archivo.id: x.archivo.ruta for x in almacen.fichas()} == antes
    assert padres(almacen) == {a: dentro, dentro: fuera, b: fuera}
    # Cambiar de nombre o de sitio se nota en el disco, y no deja carpetas vacías.
    grupos.renombrar(almacen, dentro, "Costa")
    carpetas.sacar(almacen, [dentro, b])
    assert disco.sincronizar(almacen).movidos == 6
    assert not (dataset / "Viajes- 2024-25").exists() and (dataset / "Costa/marca.mp4").is_file()
    assert (dataset / "x/b.mp4").is_file(), "quien sale de todos vuelve a su sitio"
    aplicar(almacen, False)
    assert en_disco(dataset) == original and not (dataset / "Costa").exists()
    assert padres(almacen) == {a: dentro}, "la jerarquía sigue en Tamiz"
    assert not almacen.origenes() and not almacen.creadas()


def test_las_carpetas_no_pisan_ni_borran_nada(dataset: Path, almacen: Almacen, abf):
    a, b, f = abf
    (dataset / "Fotos").mkdir()
    (dataset / "Fotos/foto.jpg").write_text("de otra persona")
    (dataset / "Enlace").symlink_to(dataset / "ig")
    (dataset / "Video").write_text("no es una carpeta")
    for grupo, nombre in ((f, "Fotos"), (b, "Enlace"), (a, "video")):
        grupos.renombrar(almacen, carpetas.crear(almacen, [grupo]), nombre)
    suelta = grupos.mover(almacen, ficha(almacen, "otra.jpg").archivo.id, None)
    otro = carpetas.crear(almacen, [suelta])
    grupos.renombrar(almacen, otro, "FOTOS")
    aplicar(almacen)
    assert (dataset / "Fotos/foto.jpg").read_text() == "de otra persona"
    assert (dataset / "Fotos/foto_2.jpg").is_file() and (dataset / "FOTOS (2)/otra.jpg").is_file()
    assert (dataset / "Enlace (2)/b.mp4").is_file() and (dataset / "video/marca.mp4").is_file()
    # Mientras tanto alguien ocupa un sitio y deja algo en una carpeta de Tamiz.
    (dataset / "x/b.mp4").write_text("otro")
    (dataset / "video/lista.txt").write_text("mía")
    aplicar(almacen, False)
    assert (dataset / "x/b.mp4").read_text() == "otro" and (dataset / "x/b_2.mp4").is_file()
    assert (dataset / "video/lista.txt").is_file() and (dataset / "Fotos/foto.jpg").is_file()
    assert not (dataset / "Enlace (2)").exists()
    # El que ha tenido que cambiar de nombre se queda ahí.
    assert disco.sincronizar(almacen).movidos == 0


def test_un_traslado_interrumpido_se_resuelve(dataset: Path, almacen: Almacen, abf, monkeypatch):
    _, b, f = abf
    grupos.renombrar(almacen, carpetas.crear(almacen, [b]), "B")
    uno, dos = (ficha(almacen, r).archivo.id for r in ("x/b.mp4", "x/b_espejo.mp4"))
    # Uno llegó a moverse; del otro solo se creó el segundo nombre.
    almacen.recordar_creadas(["B"])
    almacen.anotar_traslados([(uno, "x/b.mp4", "B/b.mp4"), (dos, "x/b_espejo.mp4", "B/b_espejo.mp4")])
    (dataset / "B").mkdir()
    (dataset / "x/b.mp4").rename(dataset / "B/b.mp4")
    os.link(dataset / "x/b_espejo.mp4", dataset / "B/b_espejo.mp4")
    disco.reconciliar(almacen)
    assert (almacen.archivo(uno).ruta, almacen.archivo(dos).ruta) == ("B/b.mp4", "x/b_espejo.mp4")
    assert not (dataset / "B/b_espejo.mp4").exists() and not almacen.traslados()
    assert len(grupos.obtener(almacen, b).fichas) == 2
    # Lo que falla se cuenta y no impide mover lo demás.
    mover = disco.mover_sin_pisar

    def fallar(desde: Path, hacia: Path) -> None:
        if desde.name == "foto.jpg":
            raise PermissionError(13, "Permiso denegado")
        mover(desde, hacia)

    monkeypatch.setattr(disco, "mover_sin_pisar", fallar)
    carpetas.crear(almacen, [f])
    hecho = aplicar(almacen)
    assert hecho.fallidos == ["foto.jpg: Permiso denegado"] and hecho.movidos == 3
    monkeypatch.undo()
    assert disco.sincronizar(almacen).movidos == 1
    aplicar(almacen, False)
    assert (dataset / "x/b.mp4").is_file() and not (dataset / "B").exists()


def test_lo_que_se_crea_en_una_carpeta_tiene_su_sitio(dataset: Path, almacen: Almacen, abf):
    _, b, f = abf
    numero = carpetas.crear(almacen, [b])
    grupos.renombrar(almacen, numero, "B")
    aplicar(almacen)
    video = ficha(almacen, "B/b.mp4").archivo
    nada = contextlib.nullcontext()
    ruta = clips.extraer_fotograma(almacen, Configuracion(), video, 1.0, None, nada)
    imagen = almacen.archivo_por_ruta(ruta).id
    disco.sincronizar(almacen)
    # Está en espera, que no es de ninguna carpeta: junto al original del que salió.
    assert almacen.archivo(imagen).ruta == "x/b_fotograma_00m01s0.png"
    grupos.mover(almacen, imagen, numero)
    disco.sincronizar(almacen)
    assert almacen.archivo(imagen).ruta == "B/b_fotograma_00m01s0.png"
    suya = next(x for x in almacen.fichas() if x.archivo.id == imagen)
    assert "recortado de B/b.mp4, fotograma" in suya.motivo or suya.motivo.startswith("estaba en")
    # Las copias exactas nombran al original por su ruta, que ha cambiado.
    carpetas.meter(almacen, [f], numero)
    disco.sincronizar(almacen)
    copia = next(x for x in almacen.fichas() if x.motivo.startswith("copia exacta de "))
    assert (dataset / copia.motivo.removeprefix("copia exacta de ")).is_file()


def test_desde_la_web(almacen: Almacen, dataset: Path, abf):
    a, b, f = abf
    cliente = crear_app(almacen, 8051).test_client()

    def enviar(ruta, **cuerpo):
        return cliente.post(ruta, json=cuerpo, base_url=BASE, headers=ORIGEN)

    def lista():
        return {g["grupo"]: g for g in cliente.get("/api/grupos", base_url=BASE).json}

    numero = enviar("/api/carpetas", grupos=[a, b]).json["grupo"]
    assert lista()[numero]["carpeta"] and lista()[a]["padre"] == numero
    detalle = cliente.get(f"/api/grupos/{numero}", base_url=BASE).json
    assert (detalle["carpeta"], detalle["dentro"], detalle["archivos"]) == (True, 2, [])
    assert enviar("/api/colocar", grupos=[f], carpeta=numero, orden=[a, b, f]).status_code == 200
    assert (lista()[f]["padre"], lista()[f]["lugar"]) == (numero, 2)
    assert enviar("/api/colocar", grupos=[f], sacar=True).status_code == 200
    assert (lista()[f]["padre"], lista()[f]["lugar"]) == (None, 2), "sacar no cambia el orden"
    r = enviar("/api/colocar", grupos=[numero], carpeta=numero)
    assert r.status_code == 409 and "sí misma" in r.json["error"]
    assert enviar("/api/carpetas", grupos=[IMAGENES_EN_ESPERA]).status_code == 409

    assert cliente.get("/api/disco", base_url=BASE).json == {"aplicadas": False, "fallidos": []}
    lineas = [json.loads(x) for x in enviar("/api/disco", aplicar=True).data.splitlines()]
    assert lineas[-1] == {"hecho": {"movidos": 6, "fallidos": []}}
    assert cliente.get("/api/disco", base_url=BASE).json["aplicadas"]
    # Desde entonces cada cambio llega al disco.
    enviar(f"/api/grupos/{numero}/renombrar", nombre="Viajes")
    assert (dataset / "Viajes/b.mp4").is_file()
    enviar("/api/mover", archivos=[ficha(almacen, "otra.jpg").archivo.id], grupo=numero)
    assert (dataset / "Viajes/otra.jpg").is_file()
    video = ficha(almacen, "Viajes/b.mp4").archivo.id
    creado = enviar("/api/fotogramas", archivo=video, milesimas=1000, zona=None).json["ruta"]
    assert creado == "x/b_fotograma_00m01s0.png" and (dataset / creado).is_file()
    enviar("/api/colocar", grupos=[b], sacar=True)
    assert (dataset / "x/b.mp4").is_file()
    assert enviar("/api/disco", aplicar=False).data.count(b"hecho") == 1
    assert not (dataset / "Viajes").exists() and (dataset / "otra.jpg").is_file()


def test_una_ruta_con_comas_en_el_motivo():
    rutas = {"a, b (en c).mp4": "Z/a.mp4"}
    assert _con_rutas_nuevas("copia exacta de a, b (en c).mp4 (en Otro)", rutas) == (
        "copia exacta de Z/a.mp4 (en Otro)"
    )
    assert _con_rutas_nuevas("recortado de a, b (en c).mp4, de 0:01 a 0:02", rutas) == (
        "recortado de Z/a.mp4, de 0:01 a 0:02"
    )
    assert _con_rutas_nuevas("copia exacta de otro.mp4", rutas) == "copia exacta de otro.mp4"


def test_un_indice_anterior_conserva_sus_carpetas(almacen: Almacen, abf):
    a, b, _ = abf
    viajes = carpetas.crear(almacen, [a, b])
    grupos.renombrar(almacen, viajes, "Viajes")
    aplicar(almacen)
    antes = (padres(almacen), almacen.carpetas(), almacen.creadas(), almacen.origenes())
    archivos = en_disco(almacen.raiz)
    assert all(antes)
    with almacen._conexion() as c:
        c.execute("ALTER TABLE carpetas RENAME TO supragrupos")
        c.execute("ALTER TABLE creadas RENAME TO carpetas")
        c.execute("ALTER TABLE padres RENAME COLUMN carpeta TO supragrupo")
        c.execute("UPDATE ajustes SET clave = 'carpetas' WHERE clave = 'disco'")
    for _ in range(2):
        abierto = Almacen(almacen.raiz)
        assert (padres(abierto), abierto.carpetas(), abierto.creadas(), abierto.origenes()) == antes
        assert grupos.obtener(abierto, viajes).nombre == "Viajes"
        assert disco.aplicadas(abierto)
        assert disco.sincronizar(abierto).movidos == 0 and en_disco(almacen.raiz) == archivos
