import json
import sqlite3
import threading

import pytest

from tamiz import calidad, grupos
from tamiz.almacen import Almacen
from tamiz.configuracion import Configuracion, cargar
from tamiz.reevaluacion import reevaluar

AJUSTES = Configuracion()


def rehacer(almacen: Almacen, ajustes: Configuracion = AJUSTES):
    pasos: list[tuple[int, int]] = []
    hecho = reevaluar(almacen, ajustes, threading.Lock(), lambda *paso: pasos.append(paso))
    return hecho, pasos


def fichas(almacen: Almacen):
    return {f.archivo.ruta: f for f in almacen.fichas()}


def test_sin_cambios_no_hay_nada_que_hacer(almacen: Almacen):
    hecho, pasos = rehacer(almacen)
    assert hecho.evaluados == 0 and pasos == [(0, 0)]


def test_da_lo_mismo_que_el_analisis(almacen: Almacen):
    """Es la misma cuenta: sin haber movido nada, no puede salir otra cosa."""
    antes = fichas(almacen)
    # Con otros ajustes todo está pendiente, y estos no cambian el resultado de ninguno.
    ajustes = Configuracion()
    ajustes.decision.cobertura_descarte = 0.94
    hecho, pasos = rehacer(almacen, ajustes)
    assert hecho.evaluados == 3, "los que tienen copias, no los sueltos"
    assert not hecho.fallidos and pasos[-1][0] == pasos[-1][1] > 0
    for ruta, f in fichas(almacen).items():
        previa = antes[ruta]
        assert (f.sugerencia, f.motivo, f.representante) == (
            previa.sugerencia, previa.motivo, previa.representante
        )
        assert f.medicion.puntaje == pytest.approx(previa.medicion.puntaje, abs=0.02)
    assert rehacer(almacen, ajustes)[0].evaluados == 0


def test_las_razones_pasan_a_ser_las_del_grupo_actual(almacen: Almacen):
    f = fichas(almacen)
    b, baja, marca = (f[r] for r in ("x/b.mp4", "tiktok/video.mp4", "tiktok/marca.mp4"))
    nuevo = grupos.mover_varios(almacen, [baja.archivo.id, marca.archivo.id], None)
    grupos.mover(almacen, b.archivo.id, nuevo)
    assert " (en " in fichas(almacen)["x/b.mp4"].motivo
    grupos.actualizar(almacen, nuevo, AJUSTES.calidad)
    assert " (en " in fichas(almacen)["x/b.mp4"].motivo, "actualizar no vuelve a juzgar"

    marcada = f["foto_baja.jpg"].archivo.id
    almacen.decidir([marcada])
    hecho, _ = rehacer(almacen)
    # El nuevo y los dos de los que salió algo. El de las fotos no ha cambiado.
    assert hecho.evaluados == 3
    f = fichas(almacen)
    assert not any(" (en " in x.motivo for x in f.values())
    assert sum(x.representante for x in f.values() if x.grupo == nuevo) == 1
    # B no se parece a los otros dos: aporta algo. De las dos copias de A sobra la peor.
    assert "aporta" in f["x/b.mp4"].motivo or f["x/b.mp4"].representante
    assert f["tiktok/marca.mp4"].conviene or f["tiktok/video.mp4"].conviene
    assert f["x/b_espejo.mp4"].motivo == "sin copias" and f["x/b_espejo.mp4"].representante
    assert not any(g.desactualizado for g in grupos.todos(almacen).values())
    assert f["foto_baja.jpg"].descartado and f["x/b.mp4"].grupo == nuevo, "ni marcas ni sitios cambian"
    assert rehacer(almacen)[0].evaluados == 0


def test_dos_parecidos_reunidos_a_mano_se_comparan(almacen: Almacen):
    """El análisis no los había relacionado: hay que buscar qué comparten."""
    f = fichas(almacen)
    entero, trozo = f["ig/video.mp4"].archivo.id, f["x/fragmento.mp4"].archivo.id
    nuevo = grupos.mover_varios(almacen, [entero, trozo], None)
    with sqlite3.connect(almacen.directorio / "indice.db") as c:
        c.execute("DELETE FROM relaciones")
    rehacer(almacen)
    f = fichas(almacen)
    assert f["ig/video.mp4"].representante and f["x/fragmento.mp4"].sugerencia == "descartar"
    trazado = grupos.trazar(almacen, grupos.obtener(almacen, nuevo))
    assert all(p["alineada"] for p in trazado)


def test_si_algo_no_se_puede_leer_ese_grupo_se_queda_igual(almacen: Almacen):
    f = fichas(almacen)
    nuevo = grupos.mover_varios(almacen, [f["x/b.mp4"].archivo.id, f["ig/video.mp4"].archivo.id], None)
    with sqlite3.connect(almacen.directorio / "indice.db") as c:
        c.execute("DELETE FROM firmas WHERE contenido = ?", (f["x/b.mp4"].archivo.contenido,))
    antes = fichas(almacen)["ig/video.mp4"]
    hecho, _ = rehacer(almacen)
    assert hecho.fallidos == [f"Grupo {nuevo}"] and hecho.evaluados == 2
    assert fichas(almacen)["ig/video.mp4"] == antes


def test_la_compresion_ya_no_cuenta(almacen: Almacen, tmp_path):
    """Los índices anteriores la llevaban en la nota: al leerlos se quita."""
    esperada = {r: f.medicion for r, f in fichas(almacen).items() if f.medicion.nota}
    assert all(len(m.nota.pesos) == 3 for m in esperada.values())
    with sqlite3.connect(almacen.directorio / "indice.db") as c:
        for n, texto in c.execute("SELECT archivo, medicion FROM veredictos").fetchall():
            datos = json.loads(texto) | {"compresion": 0.2}
            if datos["nota"]:
                datos["nota"] |= {"compresion": 0.45, "pesos": [0.45, 0.25, 0.15, 0.15]}
                datos["puntaje"] = 0.1
            c.execute("UPDATE veredictos SET medicion = ? WHERE archivo = ?", (json.dumps(datos), n))
    for ruta, medida in esperada.items():
        leida = fichas(almacen)[ruta].medicion
        assert leida.puntaje == pytest.approx(medida.puntaje) and leida.puesto is None
    calidad.puntuar([m for m in esperada.values()], AJUSTES.calidad)
    ajustes = tmp_path / "viejo.toml"
    ajustes.write_text("[calidad]\npeso_compresion = 0.15\n")
    assert cargar(tmp_path, ajustes) == cargar(tmp_path)
