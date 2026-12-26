import contextlib
import json
import subprocess
from pathlib import Path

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


def test_la_web_recorta_y_coteja(indice: Almacen):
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
    cuerpo["intervalos"] = [[5, 5.1]]
    r = cliente.post("/api/clips", json=cuerpo, base_url=BASE, headers={"Origin": BASE})
    assert "al menos" in json.loads(r.text.splitlines()[-1])["error"]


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
    with pytest.raises(ErrorOperacion, match="mismo tipo"):
        grupos.mover_varios(almacen, [a, foto], None)
    with pytest.raises(ErrorOperacion):
        grupos.mover_varios(almacen, [a, 99999], VIDEOS_EN_ESPERA)
    assert fichas(almacen)["ig/video.mp4"].grupo == f["ig/video.mp4"].grupo
    nuevo = grupos.mover_varios(almacen, [a, b], None)
    assert {x.archivo.id for x in grupos.obtener(almacen, nuevo).fichas} == {a, b}
    for ruta in ("ig/video.mp4", "x/b.mp4"):
        assert grupos.obtener(almacen, f[ruta].grupo).desactualizado
    assert grupos.mover_varios(almacen, [a, b], nuevo) == nuevo
