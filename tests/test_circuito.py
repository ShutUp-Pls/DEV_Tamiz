import json
import shutil
import sqlite3
import threading
from pathlib import Path

import pytest
from conftest import escena, guardar_video

from tamiz import circuito, cli, configuracion, grupos
from tamiz.almacen import Almacen
from tamiz.circuito import Circuito
from tamiz.disco import Resultado
from tamiz.errores import ErrorOperacion
from tamiz.parecidos import Buscador
from tamiz.web import servidor
from tamiz.web.servidor import crear_app

BASE = "http://127.0.0.1:8051"
ORIGEN = {"Origin": BASE}


def montar(almacen: Almacen) -> Circuito:
    ajustes = configuracion.cargar(almacen.raiz)
    return Circuito(almacen, ajustes, Buscador(almacen, ajustes), threading.Lock(),
                    lambda *_: Resultado(), [], lambda: configuracion.cargar(almacen.raiz))


def mirar(c: Circuito) -> dict[str, dict]:
    return {p["clave"]: p for p in c.mirar()["piezas"]}


def estados(c: Circuito, *claves: str) -> list[str]:
    piezas = mirar(c)
    return [piezas[clave]["estado"] for clave in claves]


def pasar(c: Circuito, hasta: str | None = None) -> list[str]:
    return c.pasar(hasta, lambda **_: None)["hechos"]


def resultado(almacen: Almacen) -> dict:
    """Los grupos por sus miembros: el número no significa nada."""
    todas = almacen.fichas()
    miembros: dict[int, list[str]] = {}
    for f in todas:
        miembros.setdefault(f.grupo, []).append(f.archivo.ruta)
    return {
        f.archivo.ruta: (sorted(miembros[f.grupo]), f.sugerencia, f.motivo, f.representante)
        for f in todas
    }


@pytest.fixture
def sin_analizar(dataset: Path) -> Path:
    shutil.rmtree(dataset / ".tamiz")
    return dataset


def test_paso_a_paso_se_llega_a_lo_mismo_que_analizando(sin_analizar: Path, dataset_analizado: Path):
    almacen = Almacen(sin_analizar)
    c = montar(almacen)
    assert c.mirar()["vacio"]
    assert estados(c, "indexar", "buscar", "rescatar", "agrupar", "evaluar", "revision") == [
        "pendiente", "espera", "apagado", "espera", "espera", "espera"
    ]
    assert mirar(c)["evaluar"]["pasos"] == 4
    for clave in ("indexar", "buscar", "agrupar", "evaluar"):
        assert c.mirar()["vacio"] and estados(c, clave) == ["pendiente"]
        assert pasar(c, clave) == [clave]
        pieza = mirar(c)[clave]
        assert pieza["estado"] == "al-dia" and pieza["hecha"] and pieza["segundos"] is not None
    assert not c.mirar()["vacio"] and c.mirar()["pendientes"] == 0
    assert resultado(almacen) == resultado(Almacen(dataset_analizado))
    assert pasar(c) == [], "todo está al día"


def test_lo_que_espera_a_otros_los_pasa_antes(sin_analizar: Path):
    c = montar(Almacen(sin_analizar))
    assert pasar(c, "agrupar") == ["indexar", "buscar", "agrupar"]
    assert estados(c, "evaluar") == ["pendiente"]


def test_un_archivo_nuevo_deja_pendiente_la_cadena(almacen: Almacen):
    c = montar(almacen)
    assert c.mirar()["pendientes"] == 0
    guardar_video(almacen.raiz / "nuevo.mp4", escena(4))
    (almacen.raiz / "apuntes.txt").write_text("no es un medio")
    assert mirar(c)["indexar"]["notas"] == ["nuevo.mp4"]
    assert estados(c, "buscar", "evaluar", "revision") == ["espera", "espera", "al-dia"]
    assert c.mirar()["pendientes"] == 4
    # Aunque no se parezca a nada tiene que llegar a la revisión.
    assert pasar(c) == ["indexar", "buscar", "agrupar", "evaluar"]
    assert c.mirar()["pendientes"] == 0 and resultado(almacen)["nuevo.mp4"][0] == ["nuevo.mp4"]


def test_una_copia_identica_solo_hay_que_evaluarla(almacen: Almacen):
    c = montar(almacen)
    shutil.copy(almacen.raiz / "x/b.mp4", almacen.raiz / "b_otra_vez.mp4")
    assert pasar(c) == ["indexar", "evaluar"]
    assert "x/b.mp4" in resultado(almacen)["b_otra_vez.mp4"][0]
    assert c.mirar()["pendientes"] == 0


def test_los_cambios_a_mano_piden_volver_a_evaluar(almacen: Almacen):
    c = montar(almacen)
    foto = next(f for f in almacen.fichas() if f.archivo.ruta == "foto_baja.jpg")
    grupos.mover(almacen, foto.archivo.id, None)
    assert estados(c, "cambios", "reevaluar", "cifras", "evaluar") == [
        "al-dia", "pendiente", "pendiente", "al-dia"
    ]
    assert len(mirar(c)["cambios"]["notas"]) == 2
    assert pasar(c, "cifras") == ["cifras"]
    assert estados(c, "reevaluar", "cifras") == ["pendiente", "al-dia"]
    assert pasar(c) == ["reevaluar"] and c.mirar()["pendientes"] == 0


def test_volver_a_evaluar_incluye_las_cifras(almacen: Almacen):
    c = montar(almacen)
    foto = next(f for f in almacen.fichas() if f.archivo.ruta == "foto_baja.jpg")
    grupos.mover(almacen, foto.archivo.id, None)
    assert pasar(c) == ["reevaluar"]


def test_senalar_un_compilado_pide_agrupar(indice: Almacen):
    c = montar(indice)
    b = next(f for f in indice.fichas() if f.archivo.ruta == "b.mp4")
    grupos.mover(indice, b.archivo.id, grupos.COMPILADOS)
    pieza = mirar(c)["agrupar"]
    assert (pieza["estado"], pieza["texto"]) == ("pendiente", "Has movido compilados")
    assert estados(c, "indexar", "buscar") == ["al-dia", "al-dia"]


def test_los_ajustes_se_releen_con_la_revision_abierta(almacen: Almacen):
    c = montar(almacen)
    propios = almacen.raiz / "tamiz.toml"
    propios.write_text("[decision]\ncobertura_descarte = 0.9\n")
    assert estados(c, "indexar", "buscar", "agrupar", "evaluar") == [
        "al-dia", "al-dia", "al-dia", "pendiente"
    ]
    assert mirar(c)["ajustes"]["texto"] == "tamiz.toml"
    propios.write_text("[decision\n")
    pieza = mirar(c)["ajustes"]
    assert pieza["estado"] == "fallo" and "tamiz.toml" in pieza["notas"][0]
    propios.unlink()
    assert estados(c, "ajustes", "evaluar") == ["al-dia", "al-dia"]


def test_un_indice_de_antes_de_las_etapas_se_da_por_bueno(almacen: Almacen):
    antes = resultado(almacen)
    with sqlite3.connect(almacen.directorio / "indice.db") as conexion:
        conexion.execute("DELETE FROM etapas")
    c = montar(Almacen(almacen.raiz))
    assert c.mirar()["pendientes"] == 0
    # Al cambiar algo no hay datos intermedios de los que seguir: se repite desde la búsqueda.
    (almacen.raiz / "tamiz.toml").write_text("[decision]\ncobertura_descarte = 0.94\n")
    assert estados(c, "indexar", "buscar", "evaluar") == ["al-dia", "pendiente", "espera"]
    assert pasar(c) == ["buscar", "agrupar", "evaluar"]
    assert resultado(almacen) == antes


def test_se_puede_detener_y_seguir(sin_analizar: Path, dataset_analizado: Path):
    almacen = Almacen(sin_analizar)
    c = montar(almacen)

    def parar_a_medias(clave: str, van: int, **_) -> None:
        if clave == "indexar" and van >= 3:
            c.detener()

    hecho = c.pasar(None, parar_a_medias)
    assert hecho == {"hechos": [], "avisos": [], "detenido": True}
    assert c.mirar()["enMarcha"] is None and estados(c, "indexar") == ["pendiente"]
    assert almacen.archivos(), "lo leído antes de parar se conserva"
    assert pasar(c) == ["indexar", "buscar", "agrupar", "evaluar"]
    assert resultado(almacen) == resultado(Almacen(dataset_analizado))


def test_solo_trabaja_uno_a_la_vez(sin_analizar: Path):
    c = montar(Almacen(sin_analizar))
    vistos = []

    def estorbar(**paso) -> None:
        if not vistos:
            vistos.append(c.mirar()["enMarcha"])
            with pytest.raises(ErrorOperacion, match="Ya hay un proceso"):
                pasar(c)
            with pytest.raises(ErrorOperacion):
                c.mover_palanca("rescatar", False)

    c.pasar("indexar", estorbar)
    assert vistos[0]["clave"] == "indexar"
    assert c.mirar()["enMarcha"] is None


def test_un_fallo_no_deja_el_circuito_ocupado(almacen: Almacen, monkeypatch: pytest.MonkeyPatch):
    c = montar(almacen)
    foto = next(f for f in almacen.fichas() if f.archivo.ruta == "foto_baja.jpg")
    grupos.mover(almacen, foto.archivo.id, None)
    with monkeypatch.context() as m:
        m.setattr(circuito.grupos, "actualizar_todos", lambda *_: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            pasar(c, "cifras")
    assert c.mirar()["enMarcha"] is None and pasar(c, "cifras") == ["cifras"]


def test_la_palanca_del_rescate(almacen: Almacen, monkeypatch: pytest.MonkeyPatch):
    c = montar(almacen)
    monkeypatch.setattr(circuito, "hay_ia", lambda: False)
    assert mirar(c)["rescatar"]["palanca"] == {"puesta": False, "disponible": False}
    with pytest.raises(ErrorOperacion, match="IA"):
        c.mover_palanca("rescatar", True)
    monkeypatch.setattr(circuito, "hay_ia", lambda: True)
    c.mover_palanca("rescatar", True)
    assert estados(c, "rescatar", "agrupar") == ["pendiente", "espera"]
    monkeypatch.setattr(circuito, "hay_ia", lambda: False)
    piezas = mirar(c)
    assert piezas["rescatar"]["estado"] == "fallo" and piezas["evaluar"]["pasos"] == 0
    assert piezas["rescatar"]["palanca"]["disponible"], "sin el extra se tiene que poder quitar"
    c.mover_palanca("rescatar", False)
    assert c.mirar()["pendientes"] == 0
    with pytest.raises(ErrorOperacion):
        c.mover_palanca("indexar", True)


def test_una_carpeta_sin_medios_no_se_puede_analizar(tmp_path: Path):
    c = montar(Almacen(tmp_path))
    assert estados(c, "archivos", "indexar", "evaluar") == ["fallo", "espera", "espera"]
    assert c.mirar()["pendientes"] == 0 and pasar(c) == []


def test_desde_la_web(sin_analizar: Path):
    cliente = crear_app(Almacen(sin_analizar), 8051).test_client()

    def enviar(ruta: str, **cuerpo):
        return cliente.post(ruta, json=cuerpo, base_url=BASE, headers=ORIGEN)

    for ruta in ("/api/circuito", "/api/circuito/detener", "/api/circuito/palanca"):
        assert cliente.post(ruta, json={}, base_url=BASE).status_code == 403
    assert cliente.get("/api/circuito", base_url=BASE).json["vacio"]
    *pasos, ultimo = [json.loads(x) for x in enviar("/api/circuito", hasta=None).text.splitlines()]
    assert list(dict.fromkeys(p["clave"] for p in pasos)) == ["indexar", "buscar", "agrupar", "evaluar"]
    assert ultimo["hecho"]["hechos"] == ["indexar", "buscar", "agrupar", "evaluar"]
    assert "roto.mp4" in ultimo["hecho"]["avisos"][0]
    assert not cliente.get("/api/circuito", base_url=BASE).json["vacio"]
    assert "error" in json.loads(enviar("/api/circuito", hasta="inventado").text.splitlines()[-1])
    assert enviar("/api/circuito/palanca", pieza="indexar", puesta=True).status_code == 409


def test_revisar_se_abre_sin_analizar(sin_analizar: Path, monkeypatch: pytest.MonkeyPatch):
    abiertos = []
    monkeypatch.setattr(servidor, "servir", lambda almacen, *_: abiertos.append(almacen))
    assert cli.principal(["revisar", str(sin_analizar)]) == 0
    assert abiertos and not abiertos[0].fichas()
