import cv2
import numpy as np
from conftest import escena, lienzo

from tamiz import calidad, geometria
from tamiz.calidad import Medicion
from tamiz.configuracion import Calidad, Geometria


def test_un_reescalado_no_pasa_por_alta_resolucion():
    original = lienzo(1)[:540, :960]
    inflada = cv2.resize(cv2.resize(original, (320, 180), interpolation=cv2.INTER_AREA), (960, 540),
                         interpolation=cv2.INTER_CUBIC)
    assert calidad.probar_detalle(inflada).escala < 0.7 * calidad.probar_detalle(original).escala


def test_el_encaje_mide_el_encuadre_perdido():
    original = lienzo(1)[:540, :960]
    recorte = cv2.resize(original[54:432, 96:768], (800, 450))
    encaje = geometria.encajar(original, recorte, False, Geometria())
    assert abs(encaje.encuadre_a - 0.49) < 0.03
    assert encaje.encuadre_b > 0.97


def test_la_marca_de_agua_se_atribuye_a_quien_la_lleva():
    limpios = [escena(1, 1)[0], escena(1, 4)[-1], escena(1, 8)[-1]]
    marcados = [f.copy() for f in limpios]
    for f in marcados:
        cv2.rectangle(f, (40, 30), (200, 90), (255, 255, 255), -1)
        cv2.putText(f, "@cuenta", (50, 70), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 0), 3)
    encaje = geometria.encajar(limpios[0], marcados[0], False, Geometria())
    en_limpio, en_marcado = geometria.superposiciones(
        list(zip(limpios, marcados, strict=True)), encaje, False
    )
    assert en_limpio == 0
    assert 0.02 < en_marcado < 0.15


def test_dos_videos_en_la_misma_plantilla_no_se_parecen():
    def montar(fotograma: np.ndarray) -> np.ndarray:
        marco = lienzo(50)[:700, :900].copy()
        marco[200:560, 130:770] = fotograma
        return marco

    a = [montar(f) for f in escena(1, 6)[[5, 35, 65]]]
    b = [montar(f) for f in escena(2, 6)[[5, 35, 65]]]
    encaje = geometria.encajar(a[0], b[0], False, Geometria())
    assert encaje is not None  # la plantilla sí encaja
    assert geometria.parecido(a[0], b[0], encaje, False, a[1:]) < 0.3
    assert geometria.parecido(a[0], a[0], encaje, False, a[1:]) > 0.9


def test_fondo_borroso_es_relleno_y_escena_ampliada_no():
    escenas = [escena(1, 6)[i] for i in (0, 30, 60)]
    zona = np.array([[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]])
    rellenos = []
    for f in escenas:
        fondo = cv2.GaussianBlur(f, (0, 0), 25)
        fondo[72:288, 128:512] = cv2.resize(f, (384, 216))
        rellenos.append(fondo)
    assert geometria.es_relleno(rellenos, zona)
    assert not geometria.es_relleno(escenas, zona)


def test_la_nota_premia_detalle_limpieza_y_castiga_lo_alterado():
    buena = Medicion(pixeles=1e6, compresion=1, fps=30)
    pequena = Medicion(pixeles=1e5, compresion=1, fps=30)
    marcada = Medicion(pixeles=1e6, compresion=1, fps=30, superposicion=0.05)
    reflejada = Medicion(pixeles=1e6, compresion=1, fps=30)
    grupo = [buena, pequena, marcada, reflejada]
    calidad.marcar_alteradas(grupo, [False, False, False, True], [None] * 4)
    calidad.puntuar(grupo, Calidad())
    assert reflejada.alterada and not buena.alterada
    assert buena.puntaje > max(pequena.puntaje, marcada.puntaje, reflejada.puntaje)
