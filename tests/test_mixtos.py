"""Una imagen que es un fotograma de un video va al grupo de ese video."""

from types import SimpleNamespace

import pytest
from conftest import fichas

from tamiz import calidad, cli, grupos
from tamiz.agrupacion import agrupar
from tamiz.alineacion import CONTENIDO, DUPLICADO, Relacion, Segmento
from tamiz.almacen import IMAGENES_EN_ESPERA, Almacen
from tamiz.configuracion import Alineacion, Configuracion
from tamiz.explicacion import explicar
from tamiz.pistas import Pista, Tramo, situar_imagenes
from tamiz.web.servidor import crear_app

BASE = "http://127.0.0.1:8051"


def de_un_instante(imagen, video, t, distancia=2.0, espejo=False):
    segmento = Segmento(0.0, 0.0, t, t, 1.0, distancia)
    return Relacion(imagen, video, CONTENIDO, 1.0, 0.0, distancia, espejo, [segmento])


def test_cada_imagen_va_con_el_video_del_que_salio(mixto: Almacen):
    f = fichas(mixto)
    grupo = {r: x.grupo for r, x in f.items()}
    assert grupo["a.mp4"] == grupo["a_baja.mp4"] == grupo["captura.png"] == grupo["captura_baja.jpg"] > 0
    assert grupo["b.mp4"] == grupo["de_b.jpg"] > 0 and grupo["a.mp4"] != grupo["b.mp4"]
    assert grupo["ajena.jpg"] == IMAGENES_EN_ESPERA
    assert grupos.obtener(mixto, grupo["a.mp4"]).tipo == "mixto"
    # El video se queda: enseña más que su fotograma, y lo contiene.
    assert f["a.mp4"].representante and f["b.mp4"].representante
    assert f["captura_baja.jpg"].sugerencia == "descartar"
    assert "copia mejor o igual" in f["captura_baja.jpg"].motivo


def test_la_pista_de_una_imagen_es_el_instante_de_su_fotograma(mixto: Almacen):
    f = fichas(mixto)
    por_id = {x.archivo.id: ruta for ruta, x in f.items()}

    def trazar(ruta):
        trazado = grupos.trazar(mixto, grupos.obtener(mixto, f[ruta].grupo))
        return {por_id[p["id"]]: p for p in trazado}

    de_a = trazar("a.mp4")
    for ruta in ("captura.png", "captura_baja.jpg"):
        (tramo,) = de_a[ruta]["tramos"]
        assert tramo["inicio"] == tramo["fin"] == pytest.approx(40 / 12, abs=0.05)
        assert de_a[ruta]["alineada"]
    assert set(list(de_a)[-2:]) == {"captura.png", "captura_baja.jpg"}, "después de los videos"
    assert {c["clave"] for c in de_a["captura.png"]["cifras"]}.isdisjoint({"fps", "duracion", "bitrate"})
    de_b = trazar("b.mp4")
    assert de_b["de_b.jpg"]["espejo"] != de_b["b.mp4"]["espejo"]
    assert de_b["de_b.jpg"]["tramos"][0]["inicio"] == pytest.approx(70 / 12, abs=0.05)


def test_un_grupo_mixto_se_explica_actualiza_y_limpia(mixto: Almacen):
    f = fichas(mixto)
    numero = f["a.mp4"].grupo
    calculo = explicar(mixto, f["captura.png"].archivo.id, Configuracion())
    titulos = [a["titulo"] for a in calculo["apartados"]]
    assert "Resolución" in titulos and not {"Fotogramas", "Bitrate", "Duración"} & set(titulos)
    # Sin el video, las imágenes ya no están en ninguna parte: vuelve a hacer falta una.
    videos = [f[r].archivo.id for r in ("a.mp4", "a_baja.mp4")]
    mixto.decidir(videos)
    grupos.limpiar(mixto, numero, videos)
    assert grupos.obtener(mixto, numero).tipo == "imagen"
    grupos.actualizar(mixto, numero, Configuracion().calidad)
    quedan = grupos.obtener(mixto, numero).fichas
    assert sum(x.sugerencia == "conservar" for x in quedan) >= 1


def test_una_imagen_no_pierde_nota_por_no_moverse(mixto: Almacen):
    f = fichas(mixto)
    captura, video = f["captura.png"], f["a.mp4"]
    assert captura.medicion.nota.fluidez == 1 and captura.medicion.nota.tope_fps == 0
    assert captura.medicion.puntaje == pytest.approx(video.medicion.puntaje, abs=0.05)
    apartados = explicar(mixto, captura.archivo.id, Configuracion())["apartados"]
    nota = next(a for a in apartados if a["titulo"] == "Nota")
    assert "no se aplica a imágenes" in str(nota["tabla"])


def test_una_foto_mas_definida_que_su_video_se_conserva():
    video, foto = calidad.Medicion(pixeles=1e6, fps=30.0), calidad.Medicion(pixeles=4e6)
    ajustes = Configuracion()
    calidad.puntuar([video, foto], ajustes.calidad)
    assert foto.puntaje == 1 and foto.puntaje - video.puntaje > ajustes.decision.tolerancia_calidad


def test_la_web_sirve_un_grupo_mixto(mixto: Almacen):
    cliente = crear_app(mixto, 8051).test_client()
    numero = fichas(mixto)["a.mp4"].grupo
    r = cliente.get(f"/api/grupos/{numero}", base_url=BASE).json
    assert r["tipo"] == "mixto" and len(r["pistas"]) == len(r["archivos"]) == 4
    assert {a["ruta"]: a["tipo"] for a in r["archivos"]}["captura.png"] == "imagen"


def test_se_puede_apagar(mixto: Almacen):
    (mixto.raiz / "tamiz.toml").write_text("[busqueda]\ncruzar_tipos = false\n")
    assert cli.principal(["analizar", str(mixto.raiz)]) == 0
    f = fichas(mixto)
    assert f["captura.png"].grupo == f["captura_baja.jpg"].grupo != f["a.mp4"].grupo
    assert f["de_b.jpg"].grupo == IMAGENES_EN_ESPERA


def test_una_imagen_no_junta_dos_videos_distintos():
    firmas = [SimpleNamespace(fps=fps, muestras=40) for fps in (4.0, 4.0, 0.0, 0.0)]
    relaciones = [
        de_un_instante(2, 0, 5.0, 3.0), de_un_instante(2, 1, 1.0, 2.0),
        Relacion(2, 3, DUPLICADO, 1.0, 1.0, 1.0),
    ]
    todo = agrupar(relaciones, firmas, Alineacion(), lambda rs: [True] * len(rs))
    assert todo.grupos == [[1, 2, 3], [0]], "va al más parecido, con sus copias"
    # Si el fotograma del más parecido lo desmiente, se prueba el siguiente.
    otro = agrupar(relaciones, firmas, Alineacion(), lambda rs: [1 not in (r.a, r.b) for r in rs])
    assert otro.grupos == [[0, 2, 3], [1]]
    ninguno = agrupar(relaciones, firmas, Alineacion(), lambda rs: [False] * len(rs))
    assert ninguno.grupos == [[2, 3], [0], [1]]


def test_si_un_instante_no_es_el_bueno_se_prueba_con_otro_del_mismo_grupo():
    firmas = [SimpleNamespace(fps=fps, muestras=40) for fps in (4.0, 4.0, 0.0)]
    relaciones = [
        Relacion(0, 1, DUPLICADO, 1.0, 1.0, 1.0),
        de_un_instante(2, 0, 4.0, 4.0), de_un_instante(2, 1, 3.1, 6.0),
    ]
    todo = agrupar(relaciones, firmas, Alineacion(), lambda rs: [1 in (r.a, r.b) for r in rs])
    assert todo.grupos == [[0, 1, 2]]


def test_las_imagenes_siguen_a_su_video_en_la_linea_comun():
    pistas = [Pista(1, [Tramo(0, 10, 0, 10)]), Pista(2, [Tramo(0, 5, 20, 30)], espejo=True)]
    relaciones = [
        de_un_instante(3, 2, 2.0, espejo=True), Relacion(4, 3, DUPLICADO, 1.0, 1.0, 1.0),
        de_un_instante(5, 1, 7.0),
    ]
    situadas = {p.archivo: p for p in situar_imagenes([3, 4, 5, 6], pistas, relaciones)}
    assert list(situadas) == [5, 3, 4, 6]
    assert [situadas[n].inicio for n in (3, 4, 5)] == [24, 24, 7]
    assert (situadas[3].espejo, situadas[4].espejo, situadas[6].alineada) == (False, False, False)
