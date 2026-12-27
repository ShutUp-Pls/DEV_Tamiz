import cv2
import numpy as np
import pytest
from conftest import escena, lienzo

from tamiz import calidad, geometria
from tamiz.calidad import Medicion
from tamiz.configuracion import Calidad, Geometria
from tamiz.medios import Metadatos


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
    en_limpio, en_marcado, _ = geometria.superposiciones(
        list(zip(limpios, marcados, strict=True)), encaje, False
    )
    assert en_limpio == 0
    assert 0.02 < en_marcado < 0.15


def test_un_logo_nitido_no_cuenta_como_detalle():
    limpios = [cv2.GaussianBlur(escena(1, 8)[i], (0, 0), 2.5) for i in (0, 30, 60)]
    marcados = [f.copy() for f in limpios]
    for f in marcados:
        for y in range(20, 120, 12):
            cv2.rectangle(f, (30, y), (260, y + 6), (255, 255, 255), -1)
    encaje = geometria.encajar(limpios[0], marcados[0], False, Geometria())
    *_, igual = geometria.superposiciones(list(zip(limpios, marcados, strict=True)), encaje, False)
    propia, ajena = geometria.en_cada_copia(igual, encaje, False)
    limpio, marcado = (calidad.trazar_bordes(x[0]) for x in (limpios, marcados))
    assert calidad.medir_bordes(marcado).escala > 1.2 * calidad.medir_bordes(limpio).escala
    assert calidad.medir_bordes(marcado, ajena).escala == pytest.approx(
        calidad.medir_bordes(limpio, propia).escala, rel=0.05
    )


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
    buena = Medicion(pixeles=1e6, fps=30)
    pequena = Medicion(pixeles=1e5, fps=30)
    marcada = Medicion(pixeles=1e6, fps=30, superposicion=0.05)
    reflejada = Medicion(pixeles=1e6, fps=30)
    grupo = [buena, pequena, marcada, reflejada]
    calidad.marcar_alteradas(grupo, [False, False, False, True], [None] * 4)
    calidad.puntuar(grupo, Calidad())
    assert reflejada.alterada and not buena.alterada
    assert buena.puntaje > max(pequena.puntaje, marcada.puntaje, reflejada.puntaje)


def test_una_copia_reducida_no_gana_a_su_original():
    for semilla in (1, 2, 9):
        original = lienzo(semilla)[:480, :800]
        suyo = calidad.probar_detalle(original).escala
        for escala in (0.75, 0.5):
            menor = cv2.resize(original, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
            assert escala * calidad.probar_detalle(menor).escala < suyo


def test_ampliar_y_meter_grano_no_sube_la_nota():
    """El caso que lo motivó: la copia granulada declaraba más píxeles y ganaba a la lisa y definida."""
    escenas = [lienzo(4)[:720, :1080], lienzo(5)[:720, :1080], lienzo(6)[:720, :1080]]
    azar = np.random.default_rng(0)
    lisas = [cv2.resize(e, (720, 480), interpolation=cv2.INTER_AREA) for e in escenas]
    infladas = []
    for e in escenas:
        poca = cv2.resize(e, (480, 320), interpolation=cv2.INTER_AREA)
        grande = cv2.resize(poca, (1080, 720), interpolation=cv2.INTER_CUBIC).astype(np.float32)
        infladas.append(np.clip(grande + azar.normal(0, 8, (720, 1080, 1)), 0, 255).astype(np.uint8))
    parejas = list(zip(lisas, infladas, strict=True))
    encaje = geometria.encajar(*parejas[0], False, Geometria())
    ruido = geometria.diferencia_de_ruido(parejas, encaje, False)
    mediciones = []
    for fotogramas, propio in ((lisas, 0.0), (infladas, ruido)):
        alto, ancho = fotogramas[0].shape[:2]
        pruebas = [calidad.probar_detalle(f) for f in fotogramas]
        medicion = calidad.medir(Metadatos(ancho, alto), (0, 0, 1, 1), pruebas, 30)
        medicion.ruido = propio
        mediciones.append(medicion)
    lisa, inflada = mediciones
    calidad.puntuar(mediciones, Calidad())
    assert lisa.pixeles_efectivos > inflada.pixeles_efectivos and ruido > 0
    assert lisa.puntaje > inflada.puntaje + 0.05 and lisa.nota.grano == 0


def test_una_textura_borrada_no_es_grano():
    """Comprimir mucho deja lisos el suelo o la ropa: quien los conserva no es el granulado."""
    escena = np.clip(cv2.GaussianBlur(lienzo(4)[:480, :800], (0, 0), 6).astype(np.float32), 20, 235)
    motas = np.random.default_rng(0).normal(0, 4, (480, 800, 1)).astype(np.float32)
    con_suelo, granulada = escena.copy(), escena + motas
    con_suelo[200:] += motas[200:]  # Algo más de la mitad de abajo tiene textura; el cielo, no.
    lisa, con_suelo, granulada = (
        np.clip(x, 0, 255).astype(np.uint8) for x in (escena, con_suelo, granulada)
    )
    encaje = geometria.Encaje(np.array([[1.0, 0, 0], [0, 1.0, 0]]), 99, 1.0, 1.0)

    def ruido(a, b):
        return geometria.diferencia_de_ruido([(a, b)], encaje, False)

    assert ruido(lisa, granulada) > 5 and ruido(granulada, lisa) < -5
    assert abs(ruido(lisa, con_suelo)) < 0.5 and abs(ruido(con_suelo, lisa)) < 0.5


def test_el_grano_solo_se_juzga_frente_a_copias_igual_de_definidas():
    def granos(*datos):
        mediciones = [Medicion(pixeles=p, ruido=r) for p, r in datos]
        calidad.puntuar(mediciones, Calidad())
        return [round(m.nota.grano, 1) for m in mediciones]

    assert granos((1e6, 0.0), (1e6, 4.0)) == [0, 2]
    # Frente a una mucho menos definida, puede ser textura que a ella le falta.
    assert granos((2e5, 0.0), (1e6, 4.0)) == [0, 0]
    assert granos((1e6, 0.0), (1e6, None)) == [0, 0]
