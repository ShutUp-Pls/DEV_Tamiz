from tamiz.almacen import Archivo, Ficha
from tamiz.calidad import Medicion
from tamiz.comparativa import comparar
from tamiz.medios import Metadatos
from tamiz.pistas import Pista, Tramo

DURACION, RESOLUCION, FPS, BITRATE = range(4)


def marcas(columna, *videos):
    """Cada video es un dict con lo que se aparta de un 720p normal; devuelve sus marcas y notas."""
    fichas, pistas = [], []
    for n, v in enumerate(videos):
        ancho, alto = v.get("medida", (1280, 720))
        duracion, fps = v.get("duracion", 10.0), v.get("fps", 30.0)
        metadatos = Metadatos(ancho, alto, duracion, fps, v.get("bitrate", 2e6), v.get("codec", "h264"))
        medicion = Medicion(ancho * alto, v.get("detalle", 1.0), fps=v.get("reales", fps))
        archivo = Archivo(n, f"{n}.mp4", "video", 1000, 0, str(n), metadatos)
        fichas.append(Ficha(archivo, 1, "conservar", "", n == 0, False, medicion))
        pistas.append(Pista(n, [Tramo(0, duracion, 0, duracion * v.get("escala", 1.0))]))
    cifras = comparar(fichas, pistas)
    return [cifras[n][columna].marca for n in cifras], [cifras[n][columna].nota for n in cifras]


def test_solo_destaca_lo_que_difiere():
    for columna in range(4):
        assert marcas(columna, {}, {}, {})[0] == [None] * 3
        assert marcas(columna, {})[0] == [None]
    assert marcas(DURACION, {"duracion": 9}, {"duracion": 40}, {"duracion": 40.01}, {})[0] == [
        "menor", "mayor", "mayor", None
    ]
    assert marcas(FPS, {"fps": 29.97}, {"fps": 30}, {"fps": 24})[0] == ["mayor", "mayor", "menor"]
    assert marcas(BITRATE, {"bitrate": 2.51e6}, {"bitrate": 2.52e6}, {"bitrate": 4e5})[0] == [
        "mayor", "mayor", "menor"
    ]


def test_duracion_que_solo_cambia_por_la_velocidad():
    lento, normal, corto = {"duracion": 50, "escala": 0.8}, {"duracion": 40}, {"duracion": 12}
    assert marcas(DURACION, lento, normal, corto)[0] == ["especial", "mayor", "menor"]
    rapido = {"duracion": 20, "escala": 2.0}
    estado, notas = marcas(DURACION, rapido, normal)
    assert estado == ["especial", "mayor"] and "×0.50" in notas[0]


def test_resolucion():
    medidas = (1920, 1080), (640, 360), (2560, 720), (608, 1080)
    hd, sd, ancha, vertical = ({"medida": m} for m in medidas)
    assert marcas(RESOLUCION, hd, {}, sd)[0] == ["mayor", None, "menor"]
    # Superior solo a lo ancho o solo a lo alto; sin una menor en ambos lados, cuentan los píxeles.
    assert marcas(RESOLUCION, hd, ancha, sd)[0] == ["especial", "especial", "menor"]
    assert marcas(RESOLUCION, ancha, vertical, {"medida": (700, 700)})[0] == [
        "especial", "especial", "menor"
    ]


def test_resolucion_inflada_cede_el_puesto_a_la_autentica():
    inflada = {"medida": (1920, 1080), "detalle": 0.4}
    estado, notas = marcas(RESOLUCION, inflada, {}, {"medida": (640, 360)})
    assert estado == ["especial", "mayor", "menor"]
    assert "768×432" in notas[0] and "1280×720" in notas[0]
    ancha = {"medida": (2560, 720), "detalle": 0.3}
    estado, notas = marcas(RESOLUCION, inflada, ancha, {}, {"medida": (640, 360)})
    assert estado == ["especial", "especial", "mayor", "menor"]
    assert all(n.startswith("engaña") for n in notas[:2])
    assert marcas(RESOLUCION, inflada, {})[0] == ["especial", None]
    # Si todas están igual de borrosas, la culpa es de la escena.
    borrosa = {"detalle": 0.4}
    assert marcas(RESOLUCION, inflada, borrosa)[0] == ["mayor", "menor"]


def test_fps_con_fotogramas_repetidos():
    assert marcas(FPS, {"fps": 60, "reales": 30}, {}, {"fps": 24})[0] == ["especial", "mayor", "menor"]
    assert marcas(FPS, {"fps": 60, "reales": 30}, {}, {})[0] == ["especial", None, None]
    # Una escena quieta tiene pocos fotogramas distintos en todas las copias.
    assert marcas(FPS, {"fps": 60, "reales": 20}, {"reales": 10})[0] == ["mayor", "menor"]


def test_bitrate_que_no_se_traduce_en_calidad():
    alto, medio, bajo = {"bitrate": 8e6}, {"bitrate": 4e6}, {"bitrate": 1e6}
    assert marcas(BITRATE, alto, medio, bajo)[0] == ["mayor", None, "menor"]
    assert marcas(BITRATE, {**alto, "detalle": 0.5}, medio, bajo)[0] == ["especial", "mayor", "menor"]
    viejo, moderno = {"bitrate": 5e6, "codec": "mpeg4"}, {"bitrate": 4e6, "codec": "hevc"}
    estado, notas = marcas(BITRATE, viejo, moderno)
    assert estado == ["especial", "especial"]
    assert "mpeg4" in notas[0] and "parece poco" in notas[1]
