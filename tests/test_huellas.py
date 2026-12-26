import numpy as np
from conftest import escena, lienzo

from tamiz.alineacion import CONTENIDO, DUPLICADO, IDENTICO, relacionar
from tamiz.analisis import TODAS_LAS_COMBINACIONES
from tamiz.configuracion import Alineacion
from tamiz.huellas import SIN_RECORTE, Firma, calcular_firma, detectar_caja, distancia, hash_lote
from tamiz.medios import LADO_HUELLA, Metadatos


def miniaturas(fotogramas: np.ndarray, paso: int = 3) -> np.ndarray:
    import cv2

    return np.stack([
        cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (LADO_HUELLA, LADO_HUELLA),
                   interpolation=cv2.INTER_AREA)
        for f in fotogramas[::paso]
    ])


def firma_de(fotogramas: np.ndarray, fps: float = 4.0) -> Firma:
    return calcular_firma(miniaturas(fotogramas), fps, Metadatos(640, 360))


def test_el_hash_espejado_es_el_del_reflejo():
    parche = miniaturas(lienzo(1)[None], 1)[:, :32, :32].astype(np.float32)
    normal, espejo = hash_lote(parche)
    reflejado, _ = hash_lote(parche[:, :, ::-1])
    assert distancia(espejo, reflejado)[0] <= 2
    assert distancia(normal, reflejado)[0] > 10


def test_quita_bandas_negras():
    mini = miniaturas(escena(1, 3))
    con_bandas = np.zeros((len(mini), 128, 128), np.uint8)
    con_bandas[:, 32:96] = mini[:, ::2]
    x0, y0, x1, y1 = detectar_caja(con_bandas)
    assert (x0, x1) == (0.0, 1.0)
    assert abs(y0 - 0.25) < 0.02 and abs(y1 - 0.75) < 0.02


def test_quita_una_plantilla_fija():
    mini = miniaturas(escena(1, 4))
    plantilla = np.repeat(miniaturas(lienzo(50)[None], 1), len(mini), axis=0)
    plantilla[:, 40:104, 10:118] = mini[:, 32:96, 10:118]
    x0, y0, x1, y1 = detectar_caja(plantilla)
    np.testing.assert_allclose((x0, y0, x1, y1), (10 / 128, 40 / 128, 118 / 128, 104 / 128), atol=0.03)


def test_una_silueta_ante_camara_fija_no_es_una_plantilla():
    import cv2

    fijo = np.repeat(miniaturas(lienzo(5)[None], 1), 16, axis=0)
    for i, fotograma in enumerate(fijo):
        cv2.circle(fotograma, (40 + 3 * i, 64), 16, 255, -1)
    assert detectar_caja(fijo) == SIN_RECORTE


def test_firma_sobrevive_al_guardado():
    firma = firma_de(escena(1, 3))
    leida = Firma.desde_bytes(firma.a_bytes())
    np.testing.assert_array_equal(leida.hashes, firma.hashes)
    np.testing.assert_array_equal(leida.densos, firma.densos)
    assert leida.caja == firma.caja and leida.fps == firma.fps


def test_relaciona_fragmento_y_acelerado_pero_no_lo_ajeno():
    completo = escena(1, 12)
    a = firma_de(completo)
    ajustes = Alineacion()

    def con(b: Firma):
        return relacionar(0, 1, a, b, TODAS_LAS_COMBINACIONES, ajustes)

    assert con(firma_de(completo)).tipo in (IDENTICO, DUPLICADO)
    trozo = con(firma_de(completo[36:96]))
    assert trozo.tipo == CONTENIDO
    assert trozo.cobertura_b > 0.9 and abs(trozo.segmentos[0].a0 - 3.0) < 0.6
    rapido = con(calcular_firma(miniaturas(completo, 4), 4.0, Metadatos(640, 360)))
    assert rapido is not None and abs(rapido.segmentos[0].velocidad - 0.75) < 0.05
    assert con(firma_de(escena(2, 12))) is None
