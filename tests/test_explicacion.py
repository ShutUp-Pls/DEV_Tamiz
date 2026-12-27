import json
import sqlite3

import pytest

from tamiz import calidad, grupos
from tamiz.almacen import Almacen
from tamiz.configuracion import Configuracion
from tamiz.explicacion import explicar


def ficha(almacen, ruta):
    return next(f for f in almacen.fichas() if f.archivo.ruta == ruta)


def calcular(almacen, ruta):
    return explicar(almacen, ficha(almacen, ruta).archivo.id, Configuracion())


def liso(trozos):
    return "".join(texto for texto, _ in trozos)


def apartados(almacen, ruta):
    """Sin colores."""
    r = calcular(almacen, ruta)
    return {
        a["titulo"]: {
            "resultado": liso(a["resultado"]), "lineas": [liso(x) for x in a["lineas"]],
            "tabla": [[liso(x) for x in fila] for fila in a["tabla"]],
        }
        for a in r["apartados"]
    }, r["avisos"]


def test_el_cuadro_y_las_explicaciones_comparten_colores(almacen: Almacen):
    r = calcular(almacen, "foto_baja.jpg")
    otra = ficha(almacen, "foto.jpg").archivo.id
    cuadro = {c["clave"]: c for c in r["cuadro"]}
    assert list(cuadro) == ["nota", "resolucion", "detalle", "efectivos", "limpieza", "encuadre"]
    assert cuadro["resolucion"]["rango"] == [["400×240", "menor", None], ["800×480", "mayor", otra]]
    # Casi todo su detalle es de verdad, pero de muchos menos píxeles.
    assert (cuadro["detalle"]["marca"], cuadro["nota"]["marca"]) == ("especial", "menor")
    partes = {a["titulo"]: a for a in r["apartados"]}
    assert partes["Resolución"]["resultado"] == [["400×240", "menor"]]
    assert partes["Nota"]["resultado"][0] == [cuadro["nota"]["texto"], "menor"]
    detalle = [cuadro["detalle"]["texto"], "especial"]
    assert partes["Detalle real"]["resultado"][0] == detalle
    assert any(detalle in linea for linea in partes["Detalle real"]["lineas"])
    # La otra copia que se cita lleva los suyos.
    assert ["800×480", "mayor"] in partes["Resolución"]["lineas"][1]
    video = [c["clave"] for c in calcular(almacen, "tiktok/video.mp4")["cuadro"]]
    assert {"fps", "bitrate", "duracion"} < set(video)
    # Sin copias no hay con qué comparar, pero se ve lo que declara.
    solo = calcular(almacen, "x/unico.mp4")["cuadro"]
    assert solo and all(c["marca"] is None and c["rango"] == [] for c in solo)


def test_los_pasos_guardados_dan_la_cifra_que_se_ensena(almacen: Almacen):
    medidas = [f for f in almacen.fichas() if f.medicion.pixeles]
    assert len(medidas) == 9
    for f in medidas:
        m = f.medicion
        suma = m.nota.total - calidad.PENALIZACION_ALTERADA * m.alterada
        assert suma == pytest.approx(m.puntaje)
        assert sorted(m.detalles)[len(m.detalles) // 2] * m.ajuste == pytest.approx(m.detalle, abs=0.05)
        assert m.prueba.escala in m.detalles and m.puesto.nota == m.puntaje
        # La tabla de la nota suma lo que dice su última fila.
        tabla = apartados(almacen, f.archivo.ruta)[0]["Nota"]["tabla"]
        sumandos = [float(x[-1].replace("−", "-")) for x in tabla[1:-1]]
        assert sum(sumandos) == pytest.approx(float(tabla[-1][-1]), abs=0.003)


def test_explica_un_video_que_sobra(almacen: Almacen):
    partes, avisos = apartados(almacen, "tiktok/video.mp4")
    assert "bordes" in partes["Detalle real"]["lineas"][0] and not partes["Detalle real"]["tabla"]
    assert any(x.startswith("Grano:") for x in partes["Limpieza y encuadre"]["lineas"])
    assert avisos == [] and list(partes) == [
        "Sugerencia", "Nota", "Detalle real", "Resolución", "Fotogramas", "Bitrate",
        "Limpieza y encuadre", "Duración",
    ]
    assert partes["Sugerencia"]["resultado"] == "se puede descartar"
    assert partes["Sugerencia"]["tabla"][1][:2] == ["ig/video.mp4", "100 %"]
    assert partes["Resolución"]["resultado"] == "320×180"
    assert "la resolución más baja del grupo" in partes["Resolución"]["lineas"][-1]


def test_explica_imagenes_y_archivos_sin_copias(almacen: Almacen):
    partes, _ = apartados(almacen, "foto_baja.jpg")
    assert "Fotogramas" not in partes and "Duración" not in partes
    assert "imágenes" in partes["Nota"]["tabla"][3][1]
    partes, avisos = apartados(almacen, "x/unico.mp4")
    assert not partes and "tienen copias" in avisos[1], "está en espera"


def test_avisa_de_lo_que_falta(almacen: Almacen):
    f = ficha(almacen, "x/b.mp4")
    grupos.mover(almacen, ficha(almacen, "x/fragmento.mp4").archivo.id, f.grupo)
    assert "desactualizado" in apartados(almacen, "x/b.mp4")[1][0]
    # Un índice de antes solo tiene los resultados.
    nuevos = ("util", "detalles", "ajuste", "referencia", "prueba", "nota", "puesto")
    with sqlite3.connect(almacen.directorio / "indice.db") as c:
        for n, texto in c.execute("SELECT archivo, medicion FROM veredictos").fetchall():
            viejo = {k: v for k, v in json.loads(texto).items() if k not in nuevos}
            c.execute("UPDATE veredictos SET medicion = ? WHERE archivo = ?", (json.dumps(viejo), n))
    partes, avisos = apartados(almacen, "foto_baja.jpg")
    assert "versión anterior" in avisos[0]
    assert partes["Nota"]["tabla"][-1][0] == "Total", "la nota se puede rehacer"
