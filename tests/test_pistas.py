import pytest

from tamiz.alineacion import CONTENIDO, DUPLICADO, IDENTICO, SOLAPADO, Relacion, Segmento
from tamiz.pistas import ordenar_pistas


def vincular(a, b, *tramos, tipo=SOLAPADO, espejo=False):
    """Cada tramo es (a0, a1, b0) y, si no va a la misma velocidad, (a0, a1, b0, velocidad)."""
    segmentos = [
        Segmento(a0, a1, b0, b0 + (a1 - a0) * (v[0] if v else 1), v[0] if v else 1.0, 2.0)
        for a0, a1, b0, *v in tramos
    ]
    return Relacion(a, b, tipo, 1.0, 1.0, 2.0, espejo, segmentos)


def dibujar(pistas):
    return {
        p.archivo: [tuple(round(v, 2) for v in (x.desde, x.hasta, x.inicio, x.fin)) for x in p.tramos]
        for p in pistas
    }


def test_iguales_a_la_par_y_el_fragmento_en_su_sitio():
    pistas = ordenar_pistas({1: 8, 2: 4, 3: 10, 4: 10}, [
        vincular(3, 4, tipo=IDENTICO), vincular(3, 1, (0, 8, 0), tipo=CONTENIDO),
        vincular(2, 3, (0, 4, 5), tipo=CONTENIDO),
    ])
    assert [p.archivo for p in pistas] == [3, 4, 1, 2]
    assert dibujar(pistas) == {
        3: [(0, 10, 0, 10)], 4: [(0, 10, 0, 10)], 1: [(0, 8, 0, 8)], 2: [(0, 4, 5, 9)]
    }


def test_partes_solapadas_reconstruyen_el_recorrido_sin_video_completo():
    pistas = ordenar_pistas({1: 10, 2: 12, 3: 10}, [
        vincular(1, 2, (6, 10, 0)), vincular(2, 3, (8, 12, 0)),
    ])
    assert dibujar(pistas) == {
        1: [(0, 10, 0, 10)], 2: [(0, 12, 6, 18)], 3: [(0, 10, 14, 24)]
    }
    assert [p.archivo for p in pistas] == [1, 2, 3]
    assert pistas[1].coincide == [(6, 10), (14, 18)]


def test_una_sola_escena_comun_coordina_solo_esa_escena():
    pistas = ordenar_pistas({1: 30, 2: 20}, [vincular(1, 2, (12, 18, 5))])
    assert dibujar(pistas) == {1: [(0, 30, 0, 30)], 2: [(0, 20, 7, 27)]}
    assert all(p.coincide == [(12, 18)] for p in pistas)


def test_un_corte_deja_hueco_y_quien_cuelga_de_el_lo_hereda():
    pistas = ordenar_pistas({1: 30, 2: 20, 3: 19}, [
        vincular(1, 2, (0, 10, 0), (20, 30, 10)), vincular(2, 3, (1, 20, 0)),
    ])
    d = dibujar(pistas)
    assert d[2] == [(0, 10, 0, 10), (10, 20, 20, 30)]
    assert d[3] == [(0, 9, 1, 10), (9, 19, 20, 30)]


def test_lo_que_no_cabe_no_se_salta_ni_se_solapa():
    # El segundo intercala 5 s propios entre dos tramos que el primero tiene seguidos.
    pistas = ordenar_pistas({1: 40, 2: 25}, [vincular(1, 2, (0, 12, 0), (12, 20, 17))])
    assert dibujar(pistas)[2] == [(0, 25, 0, 25)]
    assert next(p for p in pistas if p.archivo == 2).coincide == [(0, 12)]


def test_un_parecido_breve_no_parte_la_pista():
    pistas = ordenar_pistas({1: 40, 2: 12}, [vincular(1, 2, (0, 10, 0), (30, 31.5, 10.5))])
    assert dibujar(pistas)[2] == [(0, 12, 0, 12)]


def test_velocidad_y_espejo_se_componen():
    pistas = ordenar_pistas({1: 20, 2: 10, 3: 10}, [
        vincular(1, 2, (0, 20, 0, 0.5), tipo=DUPLICADO, espejo=True),
        vincular(2, 3, (0, 10, 0), tipo=DUPLICADO, espejo=True),
    ])
    assert dibujar(pistas) == {n: [(0, d, 0, 20)] for n, d in ((1, 20), (2, 10), (3, 10))}
    assert {p.archivo: p.espejo for p in pistas} == {1: False, 2: True, 3: False}


def test_sin_relacion_queda_aparte_y_sin_duracion_no_entra():
    pistas = ordenar_pistas({1: 9, 2: 8, 3: 50, 4: 0}, [vincular(1, 2, (1, 9, 0))])
    assert [(p.archivo, p.alineada) for p in pistas] == [(1, True), (2, True), (3, False)]
    assert ordenar_pistas({}, []) == []


@pytest.mark.parametrize("cantidad", [150])
def test_grupo_grande_es_rapido(cantidad):
    relaciones = [
        vincular(a, b, (0, 8, 0), tipo=DUPLICADO)
        for a in range(cantidad) for b in range(a + 1, cantidad)
    ]
    pistas = ordenar_pistas(dict.fromkeys(range(cantidad), 8.0), relaciones)
    assert all(p.coincide == [(0, 8)] for p in pistas)
