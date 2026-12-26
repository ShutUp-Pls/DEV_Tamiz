"""Saca clips de un video y los mete en un grupo, ya medidos y relacionados con lo que muestran.

El clip es un archivo nuevo junto al original, que no cambia. Entra en el índice al momento: si era lo
que le faltaba a un compilado, deja de faltarle sin esperar al siguiente análisis.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import threading
from collections.abc import Callable, Collection, Sequence
from contextlib import AbstractContextManager
from dataclasses import replace
from pathlib import Path

from tamiz import grupos
from tamiz.alineacion import CONTENIDO, SOLAPADO, Relacion, Segmento, clasificar, relacionar
from tamiz.almacen import Almacen, Archivo
from tamiz.analisis import TODAS_LAS_COMBINACIONES, medir_solo
from tamiz.configuracion import Configuracion
from tamiz.errores import ErrorMedio, ErrorOperacion, ErrorTamiz
from tamiz.indexado import indexar_uno
from tamiz.medios import IMAGEN, TIEMPO_LIMITE_S, VIDEO, saltar
from tamiz.pistas import con_segmentos

MINIMO_S = 0.3
COMUN_MINIMO_S = 0.5
MAXIMO_A_COMPARAR = 60
"""Con más archivos en el grupo, lo demás queda para el siguiente análisis."""

PARTE_DE_CORTAR = 0.8
"""Lo que se lleva cortar cada clip, de lo que se tarda en total. El resto es indexarlo y medirlo."""

Intervalo = tuple[float, float]
Avance = Callable[[float, int, int], None]
"""Recibe la parte hecha, de 0 a 1, qué clip va y cuántos son."""


def crear(
    almacen: Almacen, ajustes: Configuracion, archivo: Archivo, intervalos: Sequence[Intervalo],
    destino: int | None, cerrojo: AbstractContextManager, avisar: Avance = lambda *_: None,
) -> tuple[int, list[str]]:
    """Un clip por intervalo, todos al mismo grupo. Devuelve cuál y las rutas.

    Recortar tarda: el cerrojo, que detiene las demás ediciones, solo se toma para darlos de alta.
    """
    _comprobar(almacen, archivo, intervalos, destino)
    numero, rutas, total = destino, [], len(intervalos)
    for i, intervalo in enumerate(intervalos):
        def avanzar(parte: float, i: int = i) -> None:
            avisar((i + parte) / total, i + 1, total)

        avanzar(0.0)
        ruta = _cortar(almacen, archivo, intervalo, lambda x, f=avanzar: f(PARTE_DE_CORTAR * x))
        avanzar(PARTE_DE_CORTAR)
        try:
            with cerrojo:
                numero = _incorporar(almacen, ajustes, archivo, intervalo, ruta, numero)
        except ErrorTamiz:
            ruta.unlink()
            raise
        rutas.append(ruta.relative_to(almacen.raiz).as_posix())
    assert numero is not None
    return numero, rutas


def _comprobar(
    almacen: Almacen, archivo: Archivo, intervalos: Sequence[Intervalo], destino: int | None
) -> None:
    if archivo.tipo != VIDEO or not intervalos:
        raise ErrorOperacion("Elige qué parte del video quieres recortar.")
    for inicio, fin in intervalos:
        # Escrito así, también rechaza lo que no es un número.
        if not (inicio >= 0 and fin <= archivo.metadatos.duracion + 0.1 and fin - inicio >= MINIMO_S):
            raise ErrorOperacion(
                f"El clip debe durar al menos {MINIMO_S:g} s y no salirse del video."
            )
    if destino is not None and grupos.obtener(almacen, destino).tipo == IMAGEN:
        raise ErrorOperacion("Un clip no puede ir a un grupo de imágenes.")


def _cortar(
    almacen: Almacen, archivo: Archivo, intervalo: Intervalo, avisar: Callable[[float], None]
) -> Path:
    """Escribe el clip en su sitio definitivo, sin pisar nada.

    Se recodifica, porque sin hacerlo solo se puede cortar en los fotogramas clave, que van cada
    varios segundos. Con este ajuste la pérdida no se aprecia.
    """
    inicio, fin = intervalo
    origen = almacen.ruta_absoluta(archivo)
    entrada, sobra = saltar(origen, inicio)
    with tempfile.TemporaryDirectory(dir=almacen.directorio) as carpeta:
        provisional = Path(carpeta) / "clip.mp4"
        orden = [
            "ffmpeg", "-v", "error", "-nostdin", "-progress", "pipe:1", *entrada, "-ss", f"{sobra:.3f}",
            "-t", f"{fin - inicio:.3f}", "-map", "0:v:0", "-map", "0:a:0?",
            "-vf", "crop=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            f"file:{provisional}",
        ]
        if _seguir(orden, fin - inicio, avisar) or not provisional.is_file():
            raise ErrorMedio("ffmpeg no pudo recortar esa parte")
        return _colocar(provisional, origen, f"{_en_nombre(inicio)}-{_en_nombre(fin)}")


def _seguir(orden: Sequence[str], segundos: float, avisar: Callable[[float], None]) -> int:
    """Ejecuta ffmpeg y va contando por dónde va. Devuelve su código de salida."""
    with subprocess.Popen(
        orden, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True
    ) as proceso:
        limite = threading.Timer(TIEMPO_LIMITE_S, proceso.kill)
        limite.start()
        try:
            for linea in proceso.stdout or ():
                clave, _, valor = linea.strip().partition("=")
                # Al empezar todavía no lo sabe y escribe «N/A».
                if clave == "out_time_us" and valor.lstrip("-").isdigit():
                    avisar(min(1.0, max(0.0, int(valor) / 1e6 / segundos)))
        finally:
            limite.cancel()
    return proceso.returncode


def _incorporar(
    almacen: Almacen, ajustes: Configuracion, origen: Archivo, intervalo: Intervalo, ruta: Path,
    destino: int | None,
) -> int:
    """Indexa el clip y lo mete en el grupo. Devuelve cuál, por si es nuevo."""
    clip = indexar_uno(almacen, ruta, ajustes.extraccion)
    grupo = grupos.obtener(almacen, destino) if destino is not None else None
    vecinos = [f.archivo for f in grupo.fichas] if grupo else []
    return grupos.agregar(
        almacen, clip.id, destino, f"recortado de {origen.ruta}, de {_leible(intervalo)}",
        medir_solo(almacen, ajustes, clip),
        _relacionar(almacen, ajustes, origen, intervalo, clip, vecinos),
    )


def _colocar(provisional: Path, origen: Path, tramo: str) -> Path:
    base = origen.with_name(f"{origen.stem}_clip_{tramo}.mp4")
    for n in range(1, 1000):
        ruta = base if n == 1 else base.with_stem(f"{base.stem}_{n}")
        try:
            # Reserva el nombre: `replace` a secas pisaría en silencio uno que ya existiera.
            os.close(os.open(ruta, os.O_CREAT | os.O_EXCL))
        except FileExistsError:
            continue
        provisional.replace(ruta)
        ruta.chmod(origen.stat().st_mode & 0o666)
        return ruta
    raise ErrorOperacion("Ya hay demasiados clips de esa misma parte.")


def _en_nombre(segundos: float) -> str:
    decimas = round(segundos * 10)
    return f"{decimas // 600:02d}m{decimas % 600 // 10:02d}s{decimas % 10}"


def _leible(intervalo: Intervalo) -> str:
    return " a ".join(f"{int(t // 60)}:{t % 60:04.1f}" for t in intervalo)


def _relacionar(
    almacen: Almacen, ajustes: Configuracion, origen: Archivo, intervalo: Intervalo, clip: Archivo,
    vecinos: Collection[Archivo],
) -> list[Relacion]:
    """Con el original no hay nada que buscar: se sabe qué parte es. De ahí sale lo que comparte con
    los que ya se parecían a él; con los demás del grupo se comparan las huellas."""
    inicio, fin = intervalo
    largo = clip.metadatos.duracion
    propio = Segmento(inicio, fin, 0.0, largo, 1.0, 0.0)
    total = max(origen.metadatos.duracion, 0.1)
    relaciones = {origen.id: Relacion(
        origen.id, clip.id, CONTENIDO, min(1.0, (fin - inicio) / total), 1.0, 0.0, segmentos=[propio],
    )}
    for r in almacen.relaciones(origen.id):
        r = r if r.a == origen.id else r.invertida()
        otro = almacen.archivo(r.b)
        if otro is None or otro.id == clip.id or otro.tipo != VIDEO:
            continue
        heredada = _heredar(r, origen, otro, intervalo, clip, ajustes)
        if heredada:
            relaciones[otro.id] = heredada
    firma = almacen.firma(clip.contenido)
    for vecino in [v for v in vecinos if v.id not in relaciones][:MAXIMO_A_COMPARAR]:
        suya = almacen.firma(vecino.contenido)
        if firma is None or suya is None:
            continue
        r = relacionar(vecino.id, clip.id, suya, firma, TODAS_LAS_COMBINACIONES, ajustes.alineacion)
        if r:
            relaciones[vecino.id] = r
    return list(relaciones.values())


def _heredar(
    r: Relacion, origen: Archivo, otro: Archivo, intervalo: Intervalo, clip: Archivo,
    ajustes: Configuracion,
) -> Relacion | None:
    inicio, fin = intervalo
    largos = {origen.id: origen.metadatos.duracion, otro.id: otro.metadatos.duracion}
    segmentos = []
    for s in con_segmentos(r, largos).segmentos:
        a0, a1 = max(s.a0, inicio), min(s.a1, fin)
        if a1 - a0 < min(COMUN_MINIMO_S, fin - inicio):
            continue
        ritmo = (s.b1 - s.b0) / s.duracion
        b0, b1 = (s.b0 + (t - s.a0) * ritmo for t in (a0, a1))
        # Vista desde el otro archivo: el clip es siempre el lado B.
        segmentos.append(replace(
            s, a0=b0, a1=b1, b0=a0 - inicio, b1=a1 - inicio, velocidad=1 / s.velocidad,
        ))
    segundos = sum(s.b1 - s.b0 for s in segmentos)
    if not segmentos:
        return None
    del_otro = min(1.0, sum(s.duracion for s in segmentos) / max(otro.metadatos.duracion, 0.1))
    del_clip = min(1.0, segundos / max(clip.metadatos.duracion, 0.1))
    tipo = clasificar(del_otro, del_clip, segundos, ajustes.alineacion) or SOLAPADO
    return Relacion(
        otro.id, clip.id, tipo, del_otro, del_clip, r.distancia, r.espejo,
        sorted(segmentos, key=lambda s: s.a0),
    )
