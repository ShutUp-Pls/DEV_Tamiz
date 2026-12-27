import json
import shutil
import sqlite3
from pathlib import Path

import pytest
from conftest import cobertura, escena, fichas, guardar_video

from tamiz import cli, grupos
from tamiz.almacen import COMPILADOS, IMAGENES_EN_ESPERA, VIDEOS_EN_ESPERA, Almacen, Ficha
from tamiz.calidad import Medicion
from tamiz.compilados import CUBIERTA, HUECO, VACIA, Fuente, elegir
from tamiz.configuracion import Calidad
from tamiz.decision import desglosar_motivo
from tamiz.errores import ErrorOperacion
from tamiz.pistas import Tramo
from tamiz.web.servidor import crear_app

BASE = "http://127.0.0.1:8051"


def test_se_ve_que_seccion_esta_en_cada_grupo_y_cual_en_ninguno(indice: Almacen):
    f = fichas(indice)
    assert f["suma.mp4"].grupo == COMPILADOS and f["a.mp4"].grupo != f["b.mp4"].grupo
    c = cobertura(indice)
    rutas = {x.archivo.id: ruta for ruta, x in f.items()}
    assert [(s.clase, rutas.get(s.fuente)) for s in c.secciones] == [
        (CUBIERTA, "a.mp4"), (CUBIERTA, "b.mp4"), (VACIA, None), (HUECO, None)
    ]
    assert [s.inicio for s in c.secciones] == pytest.approx([0, 5, 10, 12], abs=0.5)
    assert c.secciones[-1].fin == f["suma.mp4"].archivo.metadatos.duracion
    assert c.falta == pytest.approx(4, abs=0.5) and not c.completo
    # Cada tramo dice qué parte del original es: aquí, los segundos 1 a 6 de A.
    (tramo,) = c.fuentes[0].tramos
    assert (tramo.desde, tramo.hasta) == pytest.approx((1, 6), abs=0.5)


def test_solo_se_ofrece_disolver_lo_que_esta_entero(raiz: Path, indice: Almacen, papelera: Path):
    f = fichas(indice)
    suma = f["suma.mp4"].archivo.id
    assert f["suma.mp4"].conviene and "no están en ningún otro" in f["suma.mp4"].motivo
    indice.decidir([suma])
    with pytest.raises(ErrorOperacion, match="disolver aún"):
        grupos.limpiar(indice, COMPILADOS, [suma])
    guardar_video(raiz / "c.mp4", escena(3), 20)
    assert cli.principal(["analizar", str(raiz)]) == 0
    f = fichas(indice)
    assert cobertura(indice).completo and not f["suma.mp4"].conviene
    # Si una fuente se marca para descartar, deja de contar en ese momento.
    indice.decidir([f["c.mp4"].archivo.id])
    assert fichas(indice)["suma.mp4"].conviene
    with pytest.raises(ErrorOperacion, match="disolver aún"):
        grupos.limpiar(indice, COMPILADOS, [suma])
    indice.decidir(conservar=[f["c.mp4"].archivo.id])
    assert grupos.limpiar(indice, COMPILADOS, [suma]).movidos == 1
    assert (papelera / "suma.mp4").exists() and not grupos.obtener(indice, COMPILADOS).fichas


def test_la_copia_que_mas_cubre_lleva_estrella_aunque_no_sea_la_mejor(indice: Almacen):
    f = fichas(indice)
    assert f["a.mp4"].conviene and "cubre del compilado suma.mp4" in f["a.mp4"].razon
    # Como si el análisis prefiriera el trozo, más corto, y descartara las dos copias enteras.
    with sqlite3.connect(indice.directorio / "indice.db") as c:
        for ruta, estado in (("a.mp4", "descartar"), ("a_trozo.mp4", "conservar")):
            c.execute("UPDATE veredictos SET estado = ? WHERE archivo = ?", (estado, f[ruta].archivo.id))
    f = fichas(indice)
    assert f["a.mp4"].sugerencia == "descartar" and f["a.mp4"].conviene
    assert f["a.mp4"].razon == "la que más cubre del compilado suma.mp4"
    assert not f["a_baja.mp4"].conviene, "cubre lo mismo, pero con peor nota"
    # La estrella no se guarda: solo dura mientras exista el compilado.
    indice.decidir([f["suma.mp4"].archivo.id])
    grupos.limpiar(indice, COMPILADOS, [f["suma.mp4"].archivo.id], vaciar=True)
    assert not fichas(indice)["a.mp4"].conviene


def test_solo_la_seccion_compilados_trata_a_un_video_como_tal(raiz: Path, indice: Almacen):
    f = fichas(indice)
    suma, b = f["suma.mp4"].archivo.id, f["b.mp4"].archivo.id

    def en_la_seccion():
        return {x.archivo.ruta for x in grupos.obtener(indice, COMPILADOS).fichas}

    grupos.mover(indice, b, COMPILADOS)
    assert en_la_seccion() == {"suma.mp4", "b.mp4"} and not fichas(indice)["a.mp4"].grupo < 0
    # A los dos se les da el mismo trato: buscar en otros grupos lo que muestran.
    assert [s.clase for s in cobertura(indice).secciones] == [CUBIERTA, HUECO, VACIA, HUECO]
    assert cobertura(indice, "b.mp4").falta == pytest.approx(8, abs=0.5)
    assert cli.principal(["analizar", str(raiz)]) == 0
    assert en_la_seccion() == {"suma.mp4", "b.mp4"}
    # Fuera de ella es un video más, aunque el análisis lo detectara, y sirve de fuente.
    nuevo = grupos.mover(indice, suma, None)
    assert grupos.obtener(indice, nuevo).tipo == "video" and grupos.obtener(indice, nuevo).compite
    assert fichas(indice)["suma.mp4"].motivo == "estaba en Compilados"
    assert [s.clase for s in cobertura(indice, "b.mp4").secciones] == [HUECO, CUBIERTA, HUECO]
    assert cli.principal(["analizar", str(raiz)]) == 0
    assert fichas(indice)["suma.mp4"].grupo == nuevo and en_la_seccion() == {"b.mp4"}
    grupos.mover_varios(indice, [suma], COMPILADOS)
    grupos.mover(indice, b, nuevo)
    assert [s.clase for s in cobertura(indice).secciones][:2] == [CUBIERTA, CUBIERTA]


def test_en_espera_no_se_compite(indice: Almacen, raiz: Path):
    f = fichas(indice)
    indice.decidir([f["a_baja.mp4"].archivo.id])
    for ruta in ("a_baja.mp4", "b.mp4"):
        assert grupos.mover(indice, f[ruta].archivo.id, VIDEOS_EN_ESPERA) == VIDEOS_EN_ESPERA
    espera = grupos.obtener(indice, VIDEOS_EN_ESPERA)
    assert not espera.desactualizado and not espera.sobrantes
    assert not any(x.descartado for x in espera.fichas), "aquí no se marca nada"
    cifras = [c for p in grupos.trazar(indice, espera) for c in p["cifras"]]
    assert cifras and all(c["marca"] is None and not c["rango"] for c in cifras)
    with pytest.raises(ErrorOperacion, match="en espera"):
        grupos.limpiar(indice, VIDEOS_EN_ESPERA, [])
    with pytest.raises(ErrorOperacion, match="solo admite imágenes"):
        grupos.mover(indice, f["a.mp4"].archivo.id, IMAGENES_EN_ESPERA)
    with pytest.raises(ErrorOperacion):
        grupos.eliminar(indice, IMAGENES_EN_ESPERA)
    # Lo que espera sigue cubriendo su parte del compilado, y el análisis no se lo lleva.
    assert [s.clase for s in cobertura(indice).secciones][:2] == [CUBIERTA, CUBIERTA]
    shutil.copy(raiz / "b.mp4", raiz / "b_nuevo.mp4")
    assert cli.principal(["analizar", str(raiz)]) == 0
    nuevas = fichas(indice)
    assert nuevas["a_baja.mp4"].grupo == VIDEOS_EN_ESPERA, "alguien la llevó"
    assert nuevas["a.mp4"].grupo > 0, "los grupos fijos no atraen a sus copias"
    # B estaba ahí porque no era de ningún grupo. Ahora tiene una copia.
    assert nuevas["b.mp4"].grupo == nuevas["b_nuevo.mp4"].grupo > 0


def test_lo_que_espera_no_forma_una_familia_al_exportar(dataset: Path, almacen: Almacen, tmp_path: Path):
    f = fichas(almacen)
    for ruta in ("x/unico.mp4", "x/b.mp4"):
        grupos.mover(almacen, f[ruta].archivo.id, VIDEOS_EN_ESPERA)
    assert cli.principal(["exportar", str(dataset), str(tmp_path / "s.jsonl")]) == 0
    filas = [json.loads(x) for x in (tmp_path / "s.jsonl").read_text().splitlines()]
    familias = {x["ruta"]: x["familia"] for x in filas}
    assert familias["x/unico.mp4"] != familias["x/b.mp4"] == familias["x/b_espejo.mp4"]


def test_un_grupo_fijado_conserva_su_numero(raiz: Path, indice: Almacen):
    numero = fichas(indice)["a.mp4"].grupo
    grupos.fijar(indice, numero, True)
    grupos.fijar(indice, COMPILADOS, True)
    assert cli.principal(["analizar", str(raiz)]) == 0
    assert {n for n, g in grupos.todos(indice).items() if g.fijado} == {numero, COMPILADOS}
    assert fichas(indice)["a.mp4"].grupo == numero
    grupos.fijar(indice, numero, False)
    assert not grupos.obtener(indice, numero).fijado
    grupos.actualizar(indice, COMPILADOS, Calidad())


def test_la_web_traza_el_compilado(indice: Almacen):
    cliente = crear_app(indice, 8051).test_client()
    r = cliente.get(f"/api/grupos/{COMPILADOS}", base_url=BASE).json
    (c,) = r["compilados"]
    assert r["tipo"] == "compilado" and c["id"] == r["archivos"][0]["id"] and not r["pistas"]
    assert [f["ruta"] for f in c["fuentes"]] == ["a.mp4", "b.mp4"] and c["fuentes"][0]["sugerido"]
    assert [x["clave"] for x in c["fuentes"][0]["cifras"]] == ["resolucion", "fps", "bitrate"]
    vista = cliente.get(c["secciones"][1]["miniatura"], base_url=BASE)
    assert vista.mimetype == "image/jpeg"
    fuera = c["secciones"][1]["miniatura"].rsplit("/", 1)[0] + "/99999"
    assert cliente.get(fuera, base_url=BASE).status_code == 404
    calculo = cliente.get(f"/api/archivos/{c['id']}/calculo", base_url=BASE).json
    assert calculo["sugerido"] is None


def fuente(n: int, *zonas, nota: float = 0.5, estrella: bool = False) -> Fuente:
    ficha = Ficha(None, 1, "conservar" if estrella else "descartar", "", False, False,
                  Medicion(puntaje=nota))
    ficha.numero = n
    return Fuente(ficha, [Tramo(0, b - a, a, b) for a, b in zonas])


def test_se_elige_la_que_mas_cubre_y_solo_lo_que_anade():
    def numeros(*candidatas):
        return [f.ficha.numero for f in elegir(candidatas)]

    corta, larga = fuente(1, (0, 5), nota=0.9, estrella=True), fuente(2, (0, 10))
    assert numeros(corta, larga) == [2]
    casi = fuente(3, (0, 9.7), estrella=True)
    assert numeros(larga, casi) == [3], "una diferencia menor que el error de medida no cuenta"
    assert numeros(larga, fuente(4, (8, 14))) == [2, 4], "dos trozos que se completan van los dos"
    assert numeros(larga, fuente(5, (0, 10), nota=0.8)) == [5]


def test_cada_razon_lleva_su_simbolo():
    def clases(motivo):
        return [clase for clase, _ in desglosar_motivo(motivo)]

    assert clases("mejor copia del grupo") == ["mejor"]
    assert clases("aporta 3.0 s que no están en otra copia; muestra un encuadre más amplio; "
                  "tiene mejor calidad (en Grupo 2)") == ["calidad", "encuadre", "propio"]
    assert desglosar_motivo("tiene mejor calidad (en Grupo 2)") == [
        ("calidad", "tiene mejor calidad (en Grupo 2)")]
    assert clases("parece una copia, pero la geometría no lo confirma") == ["duda"]
    assert clases("recortado de a; b (en c).mp4, de 0:01.0 a 0:02.0") == ["duda"]
