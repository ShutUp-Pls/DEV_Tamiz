from tamiz import calidad
from tamiz.almacen import Archivo, Ficha
from tamiz.calidad import Medicion
from tamiz.comparativa import comparar
from tamiz.configuracion import Calidad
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


def de_imagenes(clave, *imagenes):
    """Como `marcas`, con imágenes: cada una se aparta de una de 1000×1000 en jpg."""
    fichas = []
    for n, v in enumerate(imagenes):
        ancho, alto = v.get("medida", (1000, 1000))
        metadatos = Metadatos(ancho, alto, 0.0, 0.0, 0.0, v.get("codec", "jpg"))
        medicion = Medicion(
            ancho * alto if v.get("medida_real", True) else 0.0, v.get("detalle", 1.0), puntaje=0.5
        )
        archivo = Archivo(n, f"{n}.jpg", "imagen", 1_000_000, 0, str(n), metadatos)
        fichas.append(Ficha(archivo, 1, "conservar", "", n == 0, v.get("marcada", False), medicion))
    cifras = [{c.clave: c for c in propias}.get(clave) for propias in comparar(fichas).values()]
    return [c and c.marca for c in cifras], cifras


def test_las_imagenes_se_marcan_como_los_videos():
    pequena, inflada = {"medida": (500, 500)}, {"medida": (2000, 2000), "detalle": 0.4}
    estado, cifras = de_imagenes("resolucion", inflada, {}, pequena)
    assert estado == ["especial", "mayor", "menor"]
    assert "800×800" in cifras[0].nota and "sin contar" in cifras[1].nota
    assert cifras[1].rango == [["500×500", "menor", 2], ["2000×2000", "especial", 0]]
    assert de_imagenes("peso", {}, pequena)[1] == [None, None], "lo que ocupa no dice nada de la imagen"


def test_una_imagen_y_un_video_se_comparan_en_lo_que_tienen_los_dos():
    video = Ficha(Archivo(0, "0.mp4", "video", 1, 0, "0", Metadatos(1280, 720, 10.0, 30.0, 2e6, "h264")),
                  1, "conservar", "", True, False, Medicion(1280 * 720, fps=30))
    foto = Ficha(Archivo(1, "1.jpg", "imagen", 1, 0, "1", Metadatos(1920, 1080, codec="jpg")),
                 1, "conservar", "", False, False, Medicion(1920 * 1080))
    cifras = comparar([video, foto], [Pista(0, [Tramo(0, 10, 0, 10)])])
    del_video, de_la_foto = ({c.clave: c for c in cifras[n]} for n in (0, 1))
    assert (del_video["resolucion"].marca, de_la_foto["resolucion"].marca) == ("menor", "mayor")
    assert del_video.keys() - de_la_foto.keys() == {"duracion", "fps", "bitrate"}
    assert del_video["fps"].rango == [], "no tiene con quién compararse"


def test_se_dice_si_es_por_el_grano():
    limpia, granulada = Medicion(1e6, ruido=0.0), Medicion(1e6, ruido=1.5)
    calidad.puntuar([limpia, granulada], Calidad())
    assert granulada.puntaje < limpia.puntaje
    fichas = [
        Ficha(Archivo(n, f"{n}.jpg", "imagen", 1, 0, str(n), Metadatos(1000, 1000)), 1, "conservar", "",
              n == 0, False, m)
        for n, m in enumerate((limpia, granulada))
    ]
    cifras = {c.clave: c for c in comparar(fichas)[1]}
    assert cifras["limpieza"].marca == "menor" and "más grano" in cifras["limpieza"].nota


def test_el_porcentaje_de_detalle_engana_segun_el_tamano():
    grande, pequena = {"medida": (2000, 2000), "detalle": 0.7}, {"medida": (500, 500)}
    estado, cifras = de_imagenes("detalle", grande, pequena)
    assert estado == ["especial", "especial"]
    assert "1.96 MP" in cifras[0].nota and "0.25 MP" in cifras[1].nota
    assert de_imagenes("efectivos", grande, pequena)[0] == ["mayor", "menor"]
    assert de_imagenes("detalle", {}, {"detalle": 0.7})[0] == ["mayor", "menor"]


def test_lo_marcado_para_descartar_no_compite():
    grande, media, pequena = {"medida": (2000, 2000)}, {}, {"medida": (500, 500)}
    assert de_imagenes("resolucion", grande, media, pequena)[0] == ["mayor", None, "menor"]
    estado, cifras = de_imagenes("resolucion", grande | {"marcada": True}, media, pequena)
    assert estado == [None, "mayor", "menor"]
    # Se ve lo suyo, frente a los que quedan; los demás ya no lo tienen de extremo.
    assert cifras[0].texto == "2000×2000" and cifras[0].nota == ""
    assert cifras[0].rango == [["500×500", "menor", 2], ["1000×1000", "mayor", 1]]
    assert cifras[1].rango == [["500×500", "menor", 2], ["1000×1000", "mayor", None]]
    # Tampoco sirve para decir que otra engaña.
    inflada = {"medida": (2000, 2000), "detalle": 0.4}
    assert de_imagenes("resolucion", inflada, media, pequena)[0] == ["especial", "mayor", "menor"]
    estado = de_imagenes("resolucion", inflada, media | {"marcada": True}, pequena)[0]
    assert estado == ["mayor", None, "menor"]
    todas = de_imagenes("nota", *[x | {"marcada": True} for x in (grande, media)])[1]
    assert all(x.marca is None and x.rango == [] for x in todas)


def test_iguales_solas_o_sin_medir():
    for clave in ("resolucion", "detalle", "efectivos", "encuadre", "nota"):
        estado, cifras = de_imagenes(clave, {}, {})
        assert estado == [None, None] and len(cifras[0].rango) == 1
        assert de_imagenes(clave, {})[1][0].rango == []
    # Llegó de otro grupo sin haberse medido: no puede ser la peor.
    estado, cifras = de_imagenes("detalle", {}, {"detalle": 0.6}, {"medida_real": False})
    assert estado == ["mayor", "menor", None] and cifras[2] is None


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
