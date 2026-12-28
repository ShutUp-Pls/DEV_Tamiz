import contextlib
import json
import subprocess
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest
from conftest import cobertura, fichas

from tamiz import cli, clips, cotejo, grupos
from tamiz.almacen import COMPILADOS, IMAGENES_EN_ESPERA, VIDEOS_EN_ESPERA, Almacen
from tamiz.calidad import Medicion
from tamiz.compilados import CUBIERTA, HUECO
from tamiz.configuracion import Configuracion
from tamiz.errores import ErrorOperacion
from tamiz.web.servidor import crear_app

BASE = "http://127.0.0.1:8051"
AJUSTES = Configuracion()


def recortar(almacen: Almacen, destino, *intervalos, de="suma.mp4"):
    archivo = fichas(almacen)[de].archivo
    return clips.crear(almacen, AJUSTES, archivo, intervalos, destino, contextlib.nullcontext())


def test_un_clip_del_hueco_deja_entero_el_compilado(raiz: Path, indice: Almacen):
    (hueco,) = [s for s in cobertura(indice).secciones if s.clase == HUECO]
    original = fichas(indice)["suma.mp4"].archivo
    numero, (ruta,) = recortar(indice, VIDEOS_EN_ESPERA, (hueco.inicio, hueco.fin))
    f = fichas(indice)
    clip = f[ruta]
    assert numero == clip.grupo == VIDEOS_EN_ESPERA and ruta.startswith("suma_clip_00m12s0")
    assert clip.archivo.metadatos.duracion == pytest.approx(hueco.fin - hueco.inicio, abs=0.1)
    assert clip.motivo.startswith("recortado de suma.mp4") and clip.medicion.pixeles
    assert cobertura(indice).completo and not f["suma.mp4"].conviene
    # Sabe volver a su sitio, y ahí no compite por ello.
    (uso,) = clip.usos
    assert uso.compilado == original.id and uso.inicio == pytest.approx(hueco.inicio)
    assert not clip.esencial
    estado = (raiz / "suma.mp4").stat()
    assert (estado.st_size, estado.st_mtime_ns) == (original.tamano, original.mtime_ns)
    # El análisis siguiente lo respeta y llega a lo mismo por su cuenta.
    assert cli.principal(["analizar", str(raiz)]) == 0
    assert fichas(indice)[ruta].grupo == VIDEOS_EN_ESPERA and cobertura(indice).completo


def test_un_clip_se_coloca_junto_a_las_copias_del_grupo(indice: Almacen):
    a = fichas(indice)["a.mp4"].grupo
    numero, rutas = recortar(indice, a, (1, 4), (2, 3))
    grupo = grupos.obtener(indice, a)
    assert numero == a and grupo.desactualizado and set(rutas) <= {f.archivo.ruta for f in grupo.fichas}
    grupos.actualizar(indice, a, AJUSTES.calidad)
    por_id = {f.archivo.id: f.archivo.ruta for f in grupo.fichas}
    pistas = {por_id[p["id"]]: p for p in grupos.trazar(indice, grupos.obtener(indice, a))}
    # Del segundo 1 al 4 del compilado son los segundos 2 a 5 de A.
    tramo = pistas[rutas[0]]["tramos"][0]
    assert pistas[rutas[0]]["alineada"]
    assert (tramo["inicio"], tramo["fin"]) == pytest.approx((2, 5), abs=0.3)


def test_un_clip_puede_ir_a_compilados_o_a_un_grupo_nuevo(indice: Almacen):
    _, (ruta,) = recortar(indice, COMPILADOS, (0, 10))
    assert [s.clase for s in cobertura(indice, ruta).secciones] == [CUBIERTA, CUBIERTA]
    numero, _ = recortar(indice, None, (0, 5))
    nuevo = grupos.obtener(indice, numero)
    assert len(nuevo.fichas) == 1 and not nuevo.de_compilados
    _, (otra,) = recortar(indice, numero, (0, 5))
    assert otra.endswith("_2.mp4"), "no pisa el que ya hay"


def quitar(almacen: Almacen, *intervalos, de="suma.mp4") -> str:
    archivo = fichas(almacen)[de].archivo
    return clips.montar(
        almacen, AJUSTES, archivo, intervalos, True, VIDEOS_EN_ESPERA, contextlib.nullcontext()
    )[1]


def test_al_quitar_lo_cubierto_queda_solo_lo_que_no_tiene_nadie(raiz: Path, indice: Almacen):
    f = fichas(indice)
    original = f["suma.mp4"].archivo
    (hueco,) = [s for s in cobertura(indice).secciones if s.clase == HUECO]
    antes = (raiz / "suma.mp4").stat()
    ruta = quitar(indice, (2, hueco.inicio), (0, 3))
    resto = fichas(indice)[ruta]
    assert ruta == "suma_sin_00m00s0-00m12s0.mp4", "los que se pisan son uno"
    assert resto.grupo == VIDEOS_EN_ESPERA and "sin 0:00.0 a 0:12.0" in resto.motivo
    assert resto.archivo.metadatos.duracion == pytest.approx(original.metadatos.duracion - 12, abs=0.1)
    assert [u.compilado for u in resto.usos] == [original.id]
    assert cobertura(indice).completo, "entre los grupos y lo que queda está todo"
    ahora = (raiz / "suma.mp4").stat()
    assert (ahora.st_size, ahora.st_mtime_ns) == (antes.st_size, antes.st_mtime_ns)


def test_al_quitar_de_en_medio_cada_pieza_sabe_de_donde_es(raiz: Path, indice: Almacen):
    ids = {r: f.archivo.id for r, f in fichas(indice).items()}
    ruta = quitar(indice, (3, 7))
    resto = fichas(indice)[ruta].archivo
    relaciones = {frozenset((r.a, r.b)): r for r in indice.relaciones(resto.id)}
    propia = relaciones[frozenset((resto.id, ids["suma.mp4"]))]
    propia = propia if propia.b == resto.id else propia.invertida()
    tramos = [(s.a0, s.a1, s.b0, s.b1) for s in propia.segmentos]
    fin = fichas(indice)["suma.mp4"].archivo.metadatos.duracion
    assert tramos[0] == pytest.approx((0, 3, 0, 3), abs=0.05)
    assert tramos[1] == pytest.approx((7, fin, 3, fin - 4), abs=0.1)
    # Lo que ya se sabía de las fuentes pasa a la copia, también partido.
    con_a = relaciones[frozenset((resto.id, ids["a.mp4"]))]
    assert con_a.segmentos
    assert not list(raiz.glob("*_sin_*_2.mp4"))


def test_no_se_puede_quitar_todo(raiz: Path, indice: Almacen):
    antes = sorted(p.name for p in raiz.iterdir())
    largo = fichas(indice)["suma.mp4"].archivo.metadatos.duracion
    with pytest.raises(ErrorOperacion, match="No quedaría nada"):
        quitar(indice, (0, 8), (8, largo))
    with pytest.raises(ErrorOperacion, match="al menos"):
        quitar(indice, (4, 4.1))
    assert sorted(p.name for p in raiz.iterdir()) == antes


def test_dejar_solo_unas_partes_las_une_en_un_video(indice: Almacen):
    archivo = fichas(indice)["suma.mp4"].archivo
    numero, ruta = clips.montar(
        indice, AJUSTES, archivo, [(8, 10), (1, 4), (3, 5)], False, None, contextlib.nullcontext()
    )
    solo = fichas(indice)[ruta]
    assert ruta == "suma_solo_00m01s0-00m05s0_00m08s0-00m10s0.mp4" and solo.grupo == numero > 0
    assert solo.archivo.metadatos.duracion == pytest.approx(6, abs=0.15)
    assert "solo 0:01.0 a 0:05.0, 0:08.0 a 0:10.0" in solo.motivo


@pytest.mark.parametrize("quitar_lo_elegido", [True, False])
def test_sustituir_deja_el_original_en_la_papelera(
    raiz: Path, indice: Almacen, papelera: Path, quitar_lo_elegido: bool
):
    antes = fichas(indice)["suma.mp4"]
    (hueco,) = [s for s in cobertura(indice).secciones if s.clase == HUECO]
    bytes_antes, nombres = (raiz / "suma.mp4").read_bytes(), sorted(p.name for p in raiz.iterdir())
    elegido = (0, hueco.inicio) if quitar_lo_elegido else (hueco.inicio, hueco.fin)
    habia = set(papelera.glob("*"))
    numero, ruta = clips.sustituir(
        indice, AJUSTES, antes.archivo, [elegido], quitar_lo_elegido, contextlib.nullcontext()
    )
    assert (numero, ruta) == (COMPILADOS, "suma.mp4")
    assert sorted(p.name for p in raiz.iterdir()) == nombres
    (tirado,) = set(papelera.glob("*")) - habia
    assert tirado.name.startswith("suma") and tirado.read_bytes() == bytes_antes
    ahora = fichas(indice)["suma.mp4"]
    largo = antes.archivo.metadatos.duracion
    esperado = largo - hueco.inicio if quitar_lo_elegido else hueco.fin - hueco.inicio
    assert ahora.grupo == COMPILADOS and not ahora.descartado
    assert ahora.archivo.contenido != antes.archivo.contenido
    assert ahora.archivo.metadatos.duracion == pytest.approx(esperado, abs=0.15)
    assert all(r.a != r.b for r in indice.relaciones(ahora.archivo.id))
    # Lo que se sabía de lo que ya no está tampoco se queda.
    assert not [s for s in cobertura(indice).secciones if s.clase == CUBIERTA]
    assert cli.principal(["analizar", str(raiz)]) == 0
    assert fichas(indice)["suma.mp4"].grupo == COMPILADOS


def test_sustituir_no_toca_nada_si_el_video_cambio(raiz: Path, indice: Almacen, papelera: Path):
    archivo = fichas(indice)["a.mp4"].archivo
    antes = sorted(p.name for p in raiz.iterdir())
    habia = set(papelera.glob("*"))
    pasado = replace(archivo, contenido="otro")
    with pytest.raises(ErrorOperacion, match="cambió"):
        clips.sustituir(indice, AJUSTES, pasado, [(0, 1)], True, contextlib.nullcontext())
    assert sorted(p.name for p in raiz.iterdir()) == antes and set(papelera.glob("*")) == habia


def test_sustituir_otro_formato_lo_deja_en_mp4(raiz: Path, indice: Almacen, papelera: Path):
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(raiz / "b.mp4"), "-c", "copy",
                    str(raiz / "peli.mkv")], check=True)
    assert cli.principal(["analizar", str(raiz)]) == 0
    antes = fichas(indice)["peli.mkv"]
    numero, ruta = clips.sustituir(
        indice, AJUSTES, antes.archivo, [(0, 1)], True, contextlib.nullcontext()
    )
    assert (numero, ruta) == (antes.grupo, "peli.mp4") and (papelera / "peli.mkv").exists()
    assert fichas(indice)["peli.mp4"].grupo == antes.grupo and "peli.mkv" not in fichas(indice)


def sacar(almacen: Almacen, segundo: float, zona=None, de="suma.mp4") -> str:
    archivo = fichas(almacen)[de].archivo
    return clips.extraer_fotograma(almacen, AJUSTES, archivo, segundo, zona, contextlib.nullcontext())


def test_un_fotograma_se_queda_en_imagenes_en_espera(raiz: Path, indice: Almacen):
    f = fichas(indice)
    suma = f["suma.mp4"].archivo
    ruta = sacar(indice, 2.0)
    foto = fichas(indice)[ruta]
    assert ruta == "suma_fotograma_00m02s0.png" and foto.grupo == IMAGENES_EN_ESPERA
    assert foto.motivo.startswith("recortado de suma.mp4") and foto.medicion.pixeles
    meta = foto.archivo.metadatos
    assert (meta.ancho, meta.alto) == (suma.metadatos.ancho, suma.metadatos.alto)
    # Es, píxel a píxel, lo que enseña el video en ese instante.
    guardada = cv2.imread(str(raiz / ruta))
    (cifras,) = [x["cifras"] for x in grupos.trazar(indice, grupos.obtener(indice, IMAGENES_EN_ESPERA))
                 if x["id"] == foto.archivo.id]
    assert "detalle" in (claves := {c["clave"] for c in cifras}) and "nota" not in claves
    assert np.array_equal(guardada, clips.ver_fotograma(indice, suma, 2.0))
    # Se sabe de qué instante es, en su video y en la copia que ya se conocía.
    instantes = {(r.b if r.a == foto.archivo.id else r.a): r for r in indice.relaciones(foto.archivo.id)}
    assert {suma.id, f["a.mp4"].archivo.id} <= set(instantes)
    assert cli.principal(["analizar", str(raiz)]) == 0
    assert fichas(indice)[ruta].grupo == IMAGENES_EN_ESPERA


def test_el_fotograma_se_puede_recortar(raiz: Path, indice: Almacen):
    suma = fichas(indice)["suma.mp4"].archivo
    entero = clips.ver_fotograma(indice, suma, 5.0)
    ruta = sacar(indice, 5.0, (20, 10, 120, 90))
    assert np.array_equal(cv2.imread(str(raiz / ruta)), entero[10:90, 20:120])
    assert sacar(indice, 5.0).endswith("_2.png"), "no pisa el que ya hay"
    antes = sorted(p.name for p in raiz.iterdir())
    for mala in ((0, 0, 10, 100), (0, 0, 9999, 100), (-1, 0, 100, 100), (50, 50, 20, 90)):
        with pytest.raises(ErrorOperacion, match="píxeles"):
            sacar(indice, 5.0, mala)
    for fuera in (-1, 999, float("nan")):
        with pytest.raises(ErrorOperacion, match="instante"):
            sacar(indice, fuera)
    assert sorted(p.name for p in raiz.iterdir()) == antes


def test_el_ultimo_instante_tambien_tiene_fotograma(indice: Almacen):
    largo = fichas(indice)["suma.mp4"].archivo.metadatos.duracion
    assert sacar(indice, largo)
    assert sacar(indice, 0.0)


def test_lo_que_no_se_puede_recortar(raiz: Path, indice: Almacen):
    antes = sorted(p.name for p in raiz.iterdir())
    for malo in ((5, 5.1), (3, 2), (-1, 4), (10, 99), (float("nan"), 3)):
        with pytest.raises(ErrorOperacion, match="al menos"):
            recortar(indice, VIDEOS_EN_ESPERA, malo)
    with pytest.raises(ErrorOperacion, match="imágenes"):
        recortar(indice, IMAGENES_EN_ESPERA, (0, 3))
    with pytest.raises(ErrorOperacion):
        recortar(indice, VIDEOS_EN_ESPERA)
    assert sorted(p.name for p in raiz.iterdir()) == antes


def test_el_clip_conserva_el_sonido(raiz: Path, indice: Almacen):
    sonoro = raiz / "sonoro.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(raiz / "b.mp4"), "-f", "lavfi", "-i", "sine",
                    "-shortest", "-c:v", "copy", "-c:a", "aac", str(sonoro)], check=True)
    assert cli.principal(["analizar", str(raiz)]) == 0
    _, (ruta,) = recortar(indice, VIDEOS_EN_ESPERA, (1, 4), de="sonoro.mp4")
    orden = ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0",
             str(raiz / ruta)]
    assert subprocess.run(orden, capture_output=True, text=True).stdout.split() == ["video", "audio"]
    # Y al quitar un trozo, imagen y sonido siguen durando lo mismo.
    orden = ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "csv=p=0",
             str(raiz / quitar(indice, (2, 4), de="sonoro.mp4"))]
    pares = [x.split(",") for x in subprocess.run(orden, capture_output=True, text=True).stdout.split()]
    largos = {tipo: float(x) for tipo, x in pares}
    assert largos["video"] == pytest.approx(largos["audio"], abs=0.1)


def test_la_web_recorta_y_coteja(indice: Almacen, papelera: Path):
    cliente = crear_app(indice, 8051).test_client()
    f = fichas(indice)
    suma, a = f["suma.mp4"].archivo.id, f["a.mp4"].archivo.id
    r = cliente.get(f"/api/compilados/{suma}/cotejo/{a}", base_url=BASE).json
    assert r["gana"] in ("fuente", "compilado") and "nota" in r["razon"]
    assert not any(x.descartado for x in fichas(indice).values()), "opinar no marca nada"
    b_en_a = cliente.get(f"/api/compilados/{a}/cotejo/{f['b.mp4'].archivo.id}", base_url=BASE)
    assert b_en_a.status_code == 409
    cuerpo = {"archivo": suma, "grupo": None, "intervalos": [[0, 2], [5, 7]]}
    assert cliente.post("/api/clips", json=cuerpo, base_url=BASE).status_code == 403
    r = cliente.post("/api/clips", json=cuerpo, base_url=BASE, headers={"Origin": BASE})
    *pasos, ultimo = map(json.loads, r.text.splitlines())
    partes = [p["parte"] for p in pasos]
    assert partes == sorted(partes) and 0 <= partes[0] < partes[-1] < 1
    assert {(p["van"], p["total"]) for p in pasos} == {(1, 2), (2, 2)}
    hecho = ultimo["hecho"]
    assert len(hecho["rutas"]) == 2
    grupo = cliente.get(f"/api/grupos/{hecho['grupo']}", base_url=BASE).json
    assert [x["senas"][0]["clase"] for x in grupo["archivos"]] == ["duda", "duda"]
    assert all(x["usos"][0]["compilado"] == suma for x in grupo["archivos"])
    sin = cuerpo | {"montar": "quitar", "grupo": VIDEOS_EN_ESPERA}
    r = cliente.post("/api/clips", json=sin, base_url=BASE, headers={"Origin": BASE})
    hecho = json.loads(r.text.splitlines()[-1])["hecho"]
    assert hecho["grupo"] == VIDEOS_EN_ESPERA and len(hecho["rutas"]) == 1
    solo = cuerpo | {"montar": "dejar", "sustituir": True}
    r = cliente.post("/api/clips", json=solo, base_url=BASE, headers={"Origin": BASE})
    assert json.loads(r.text.splitlines()[-1])["hecho"] == {"grupo": COMPILADOS, "rutas": ["suma.mp4"]}
    mal = cuerpo | {"montar": "otra cosa"}
    assert cliente.post(
        "/api/clips", json=mal, base_url=BASE, headers={"Origin": BASE}
    ).status_code == 400
    cuerpo["intervalos"] = [[5, 5.1]]
    r = cliente.post("/api/clips", json=cuerpo, base_url=BASE, headers={"Origin": BASE})
    assert "al menos" in json.loads(r.text.splitlines()[-1])["error"]


def test_la_web_ensena_y_guarda_un_fotograma(raiz: Path, indice: Almacen):
    cliente = crear_app(indice, 8051).test_client()
    suma = fichas(indice)["suma.mp4"].archivo
    ruta = f"/fotograma/{suma.id}/{suma.contenido}/2000"
    r = cliente.get(ruta, base_url=BASE)
    vista = cv2.imdecode(np.frombuffer(r.data, np.uint8), cv2.IMREAD_COLOR)
    meta = suma.metadatos
    assert r.mimetype == "image/jpeg" and vista.shape[1::-1] == (meta.ancho, meta.alto)
    assert cliente.get(f"/fotograma/{suma.id}/otro/2000", base_url=BASE).status_code == 404
    assert cliente.get(f"/fotograma/{suma.id}/{suma.contenido}/999000", base_url=BASE).status_code == 409
    cuerpo = {"archivo": suma.id, "milesimas": 2000, "zona": [0, 0, 100, 60]}
    assert cliente.post("/api/fotogramas", json=cuerpo, base_url=BASE).status_code == 403
    r = cliente.post("/api/fotogramas", json=cuerpo, base_url=BASE, headers={"Origin": BASE})
    assert (raiz / r.json["ruta"]).is_file()
    espera = cliente.get(f"/api/grupos/{IMAGENES_EN_ESPERA}", base_url=BASE).json
    assert r.json["ruta"] in [a["ruta"] for a in espera["archivos"]]


def test_con_cual_se_quedaria():
    def medicion(nota, pixeles=1e6, **mas):
        return Medicion(pixeles=pixeles, puntaje=nota, fps=30, **mas)

    def juzgar(compilado, fuente):
        return cotejo.juzgar(compilado, fuente, True, AJUSTES)

    mejor = juzgar(medicion(0.6, 3e5), medicion(0.9))
    assert mejor.gana == "fuente" and "más detalle real" in mejor.razon
    casi = juzgar(medicion(0.9), medicion(0.85))
    assert casi.gana == "fuente" and "casi iguala" in casi.razon
    peor = juzgar(medicion(0.9), medicion(0.5, 2e5))
    assert peor.gana == "compilado" and "más detalle real" in peor.razon
    recortada = juzgar(medicion(0.9), medicion(0.95, encuadre=0.6))
    assert recortada.gana == "compilado" and "encuadre" in recortada.razon


def test_varios_van_juntos_o_no_va_ninguno(dataset: Path, almacen: Almacen):
    f = fichas(almacen)
    a, b, foto = (f[r].archivo.id for r in ("ig/video.mp4", "x/b.mp4", "foto.jpg"))
    with pytest.raises(ErrorOperacion, match="solo admite"):
        grupos.mover_varios(almacen, [a, foto], VIDEOS_EN_ESPERA)
    with pytest.raises(ErrorOperacion):
        grupos.mover_varios(almacen, [a, 99999], VIDEOS_EN_ESPERA)
    assert fichas(almacen)["ig/video.mp4"].grupo == f["ig/video.mp4"].grupo
    nuevo = grupos.mover_varios(almacen, [a, b], None)
    assert {x.archivo.id for x in grupos.obtener(almacen, nuevo).fichas} == {a, b}
    for ruta in ("ig/video.mp4", "x/b.mp4"):
        assert grupos.obtener(almacen, f[ruta].grupo).desactualizado
    assert grupos.mover_varios(almacen, [a, b], nuevo) == nuevo
