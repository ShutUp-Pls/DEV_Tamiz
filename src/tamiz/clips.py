"""Saca de un video archivos nuevos: clips, copias sin algunas partes y fotogramas.

Cada uno se escribe junto al original, que no cambia salvo que se pida sustituirlo, y entra en el índice
al momento, ya medido y relacionado con lo que muestra: si era lo que le faltaba a un compilado, deja de
faltarle sin esperar al siguiente análisis.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import tempfile
import threading
import uuid
from collections.abc import Callable, Collection, Iterator, Sequence
from contextlib import AbstractContextManager
from dataclasses import replace
from pathlib import Path, PurePosixPath

import cv2
import numpy as np

from tamiz import disco, grupos, historial, papelera
from tamiz.alineacion import CONTENIDO, SOLAPADO, Relacion, Segmento, clasificar, relacionar
from tamiz.almacen import IMAGENES_EN_ESPERA, Almacen, Archivo
from tamiz.analisis import TODAS_LAS_COMBINACIONES, medir_solo
from tamiz.compilados import unir
from tamiz.configuracion import Configuracion
from tamiz.errores import ErrorMedio, ErrorOperacion, ErrorTamiz
from tamiz.huellas import Firma
from tamiz.indexado import firmar, indexar_uno
from tamiz.medios import (
    IMAGEN,
    TIEMPO_LIMITE_S,
    VIDEO,
    Metadatos,
    leer_fotograma,
    saltar,
    tiene_sonido,
)
from tamiz.pistas import con_segmentos

MINIMO_S = 0.3
COMUN_MINIMO_S = 0.5
RESTO_MINIMO_S = 0.1
"""Al quitar partes, lo que queda entre dos y dura menos no es una escena: es un borde mal ajustado."""
RECORTE_MINIMO_PX = 16
MAXIMO_A_COMPARAR = 60
"""Con más archivos en el grupo, lo demás queda para el siguiente análisis."""

PARTE_DE_CORTAR = 0.8
"""Lo que se lleva cortar cada clip, de lo que se tarda en total. El resto es indexarlo y medirlo."""

Intervalo = tuple[float, float]
Zona = tuple[int, int, int, int]
"""Izquierda, arriba, derecha y abajo, en píxeles del fotograma."""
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
    cuales = "un clip" if total == 1 else f"{total} clips"
    texto, lote = f"Crear {cuales} de «{ruta_corta(archivo)}»", uuid.uuid4().hex
    for i, intervalo in enumerate(intervalos):
        def avanzar(parte: float, i: int = i) -> None:
            avisar((i + parte) / total, i + 1, total)

        avanzar(0.0)
        nombre = f"clip_{_en_nombre(intervalo)}"
        ruta = _cortar(
            almacen, archivo, [intervalo], nombre, lambda x, f=avanzar: f(PARTE_DE_CORTAR * x)
        )
        avanzar(PARTE_DE_CORTAR)
        with cerrojo, historial.anotar(almacen, texto, lote):
            numero = _incorporar(
                almacen, ajustes, archivo, [intervalo], ruta, numero, f"de {_leible(intervalo)}"
            )
        rutas.append(ruta.relative_to(almacen.raiz).as_posix())
    assert numero is not None
    return numero, rutas


def montar(
    almacen: Almacen, ajustes: Configuracion, archivo: Archivo, intervalos: Sequence[Intervalo],
    quitar: bool, destino: int | None, cerrojo: AbstractContextManager,
    avisar: Callable[[float], None] = lambda _: None,
) -> tuple[int, str]:
    """Una copia del video sin esos intervalos o, si no se quitan, solo con ellos y seguidos.

    Devuelve en qué grupo queda y su ruta.
    """
    piezas, nombre, detalle = _repartir(almacen, archivo, intervalos, quitar, destino)
    ruta = _cortar(almacen, archivo, piezas, nombre, lambda x: avisar(PARTE_DE_CORTAR * x))
    avisar(PARTE_DE_CORTAR)
    with cerrojo, historial.anotar(almacen, f"Crear una copia recortada de «{ruta_corta(archivo)}»"):
        numero = _incorporar(almacen, ajustes, archivo, piezas, ruta, destino, detalle)
    return numero, ruta.relative_to(almacen.raiz).as_posix()


def sustituir(
    almacen: Almacen, ajustes: Configuracion, archivo: Archivo, intervalos: Sequence[Intervalo],
    quitar: bool, cerrojo: AbstractContextManager, avisar: Callable[[float], None] = lambda _: None,
) -> tuple[int, str]:
    """Lo mismo que `montar`, pero el resultado ocupa el sitio del video, en su grupo y con su nombre.

    El original no se pierde: va a la papelera del sistema, y solo cuando el nuevo ya está escrito y se
    ha podido leer.
    """
    piezas, _, detalle = _repartir(almacen, archivo, intervalos, quitar, None)
    origen = almacen.ruta_absoluta(archivo)
    permisos = origen.stat().st_mode & 0o666
    with tempfile.TemporaryDirectory(dir=almacen.directorio) as carpeta:
        nuevo = _escribir(origen, piezas, Path(carpeta), lambda x: avisar(PARTE_DE_CORTAR * x))
        avisar(PARTE_DE_CORTAR)
        leido = firmar(nuevo, VIDEO, ajustes.extraccion)
        texto = f"Recortar «{ruta_corta(archivo)}»"
        with cerrojo, historial.anotar(almacen, texto, cambia=archivo.id):
            ficha = next((f for g in grupos.todos(almacen).values() for f in g.fichas
                          if f.archivo.id == archivo.id), None)
            if ficha is None or ficha.archivo.contenido != archivo.contenido:
                raise ErrorOperacion("El video cambió mientras tanto. Recarga la página.")
            papelera.llevar(almacen, [ficha])
            # Siempre se escribe en MP4: con otra extensión, el nombre mentiría.
            ruta = _reservar(origen if origen.suffix.lower() == ".mp4" else origen.with_suffix(".mp4"))
            nuevo.replace(ruta)
            ruta.chmod(permisos)
            return (
                _incorporar(almacen, ajustes, archivo, piezas, ruta, ficha.grupo, detalle, leido),
                ruta.relative_to(almacen.raiz).as_posix(),
            )


def ruta_corta(archivo: Archivo) -> str:
    return PurePosixPath(archivo.ruta).name


def _repartir(
    almacen: Almacen, archivo: Archivo, intervalos: Sequence[Intervalo], quitar: bool,
    destino: int | None,
) -> tuple[list[Intervalo], str, str]:
    """Con qué piezas se monta, cómo se llama y cómo se cuenta."""
    _comprobar(almacen, archivo, intervalos, destino)
    elegidos = unir(intervalos)
    piezas = _lo_que_queda(elegidos, archivo.metadatos.duracion) if quitar else elegidos
    if not piezas:
        raise ErrorOperacion("No quedaría nada: has seleccionado el video entero.")
    cuales = "_".join(map(_en_nombre, elegidos)) if len(elegidos) <= 2 else f"{len(elegidos)}_partes"
    palabra = "sin" if quitar else "solo"
    return piezas, f"{palabra}_{cuales}", f"{palabra} {', '.join(map(_leible, elegidos))}"


def _lo_que_queda(quitados: Sequence[Intervalo], duracion: float) -> list[Intervalo]:
    bordes = [0.0, *(t for par in quitados for t in par), duracion]
    piezas = zip(bordes[::2], bordes[1::2], strict=True)
    return [(inicio, fin) for inicio, fin in piezas if fin - inicio >= RESTO_MINIMO_S]


def ver_fotograma(almacen: Almacen, archivo: Archivo, segundo: float) -> np.ndarray:
    """El que enseña un reproductor detenido en ese segundo, a su tamaño original."""
    duracion = archivo.metadatos.duracion
    if archivo.tipo != VIDEO or not 0 <= segundo <= duracion + 0.1:
        raise ErrorOperacion("Ese instante no está en el video.")
    paso = 1 / (archivo.metadatos.fps or 30.0)
    # Se lee el primero que empieza desde un instante, y el que se ve empezó hasta un paso antes.
    antes = max(0.0, segundo - paso + 0.001)
    for t in (antes, max(0.0, min(antes, duracion - 2 * paso)), max(0.0, duracion - 0.5)):
        # El último puede faltar: hay videos que acaban algo antes de lo que declaran.
        with contextlib.suppress(ErrorMedio):
            return leer_fotograma(almacen.ruta_absoluta(archivo), VIDEO, t)
    raise ErrorMedio("no se pudo leer ese fotograma")


def extraer_fotograma(
    almacen: Almacen, ajustes: Configuracion, archivo: Archivo, segundo: float, zona: Zona | None,
    cerrojo: AbstractContextManager,
) -> str:
    """Guarda un fotograma, entero o recortado, en Imágenes en espera. Devuelve su ruta.

    Va en PNG, sin perder nada: se saca de un video porque se ve mejor que la captura que ya había.
    """
    fotograma = ver_fotograma(almacen, archivo, segundo)
    alto, ancho = fotograma.shape[:2]
    x0, y0, x1, y1 = zona or (0, 0, ancho, alto)
    if not (x0 >= 0 and x1 <= ancho and y0 >= 0 and y1 <= alto
            and min(x1 - x0, y1 - y0) >= RECORTE_MINIMO_PX):
        raise ErrorOperacion(f"El recorte debe medir al menos {RECORTE_MINIMO_PX} píxeles por lado.")
    _, datos = cv2.imencode(".png", fotograma[y0:y1, x0:x1])
    origen = almacen.ruta_absoluta(archivo)
    with tempfile.TemporaryDirectory(dir=almacen.directorio) as carpeta:
        provisional = Path(carpeta) / "fotograma.png"
        provisional.write_bytes(datos.tobytes())
        ruta = _colocar(provisional, origen, f"fotograma_{_instante_en_nombre(segundo)}")
    texto = f"Extraer un fotograma de «{ruta_corta(archivo)}»"
    with cerrojo, historial.anotar(almacen, texto), _sin_dejar_restos(ruta):
        imagen = indexar_uno(almacen, ruta, IMAGEN, ajustes.extraccion)
        disco.heredar_origen(almacen, archivo, imagen)
        grupos.agregar(
            almacen, imagen.id, IMAGENES_EN_ESPERA,
            f"recortado de {archivo.ruta}, fotograma en {_instante_leible(segundo)}",
            medir_solo(almacen, ajustes, imagen),
            _relacionar_fotograma(almacen, ajustes, archivo, segundo, imagen),
        )
    return ruta.relative_to(almacen.raiz).as_posix()


def _relacionar_fotograma(
    almacen: Almacen, ajustes: Configuracion, origen: Archivo, segundo: float, imagen: Archivo
) -> list[Relacion]:
    """Con los videos se sabe por su origen de qué instante es; con las imágenes, por sus huellas."""
    def en(video: Archivo, t: float, espejo: bool = False) -> Relacion:
        instante = Segmento(0.0, 0.0, t, t, 1.0, 0.0)
        return Relacion(imagen.id, video.id, CONTENIDO, 1.0, 0.0, 0.0, espejo, [instante])

    relaciones = [en(origen, segundo)]
    propia = almacen.firma(imagen.contenido)
    for r, otro in _parientes(almacen, origen):
        if otro.tipo == VIDEO:
            for s in r.segmentos:
                if s.a0 <= segundo <= s.a1 and s.duracion > 0:
                    t = s.b0 + (segundo - s.a0) * (s.b1 - s.b0) / s.duracion
                    relaciones.append(en(otro, t, r.espejo))
                    break
            continue
        suya = almacen.firma(otro.contenido)
        if propia is None or suya is None:
            continue
        copia = relacionar(
            imagen.id, otro.id, propia, suya, TODAS_LAS_COMBINACIONES, ajustes.alineacion
        )
        if copia:
            relaciones.append(copia)
    return relaciones


def _parientes(almacen: Almacen, origen: Archivo) -> Iterator[tuple[Relacion, Archivo]]:
    """Con quién comparte algo, y qué. Él es siempre el lado A."""
    for r in almacen.relaciones(origen.id):
        r = r if r.a == origen.id else r.invertida()
        otro = almacen.archivo(r.b)
        if otro is not None:
            largos = {x.id: x.metadatos.duracion for x in (origen, otro)}
            yield con_segmentos(r, largos), otro


@contextlib.contextmanager
def _sin_dejar_restos(ruta: Path) -> Iterator[None]:
    """Si no se puede dar de alta, el archivo recién creado no se queda en el dataset."""
    try:
        yield
    except ErrorTamiz:
        ruta.unlink()
        raise


def _comprobar(
    almacen: Almacen, archivo: Archivo, intervalos: Sequence[Intervalo], destino: int | None
) -> None:
    if archivo.tipo != VIDEO or not intervalos:
        raise ErrorOperacion("Elige qué parte del video quieres recortar.")
    for inicio, fin in intervalos:
        # Escrito así, también rechaza lo que no es un número.
        if not (inicio >= 0 and fin <= archivo.metadatos.duracion + 0.1 and fin - inicio >= MINIMO_S):
            raise ErrorOperacion(
                f"Cada parte debe durar al menos {MINIMO_S:g} s y no salirse del video."
            )
    if destino is not None:
        grupos.obtener(almacen, destino).comprobar_admision([VIDEO])


def _cortar(
    almacen: Almacen, archivo: Archivo, piezas: Sequence[Intervalo], nombre: str,
    avisar: Callable[[float], None],
) -> Path:
    """Escribe las piezas, una tras otra, en un video en su sitio definitivo, sin pisar nada.

    Se recodifica, porque sin hacerlo solo se puede cortar en los fotogramas clave, que van cada
    varios segundos. Con este ajuste la pérdida no se aprecia.
    """
    origen = almacen.ruta_absoluta(archivo)
    with tempfile.TemporaryDirectory(dir=almacen.directorio) as carpeta:
        return _colocar(_escribir(origen, piezas, Path(carpeta), avisar), origen, nombre)


def _escribir(
    origen: Path, piezas: Sequence[Intervalo], carpeta: Path, avisar: Callable[[float], None]
) -> Path:
    entradas, filtro, salidas = _encadenar(origen, piezas)
    provisional = carpeta / "clip.mp4"
    orden = [
        "ffmpeg", "-v", "error", "-nostdin", "-progress", "pipe:1", *entradas,
        "-filter_complex", filtro, *salidas,
        "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        f"file:{provisional}",
    ]
    segundos = sum(fin - inicio for inicio, fin in piezas)
    if _seguir(orden, segundos, avisar) or not provisional.is_file():
        raise ErrorMedio("ffmpeg no pudo recortar esa parte")
    return provisional


def _encadenar(origen: Path, piezas: Sequence[Intervalo]) -> tuple[list[str], str, list[str]]:
    """Las entradas de ffmpeg, su filtro y qué sale de él.

    El video se abre una vez por pieza: así cada una se busca por el índice, sin decodificar lo que hay
    entre medias.
    """
    con_sonido = tiene_sonido(origen)
    entradas: list[str] = []
    pasos: list[str] = []
    for i, (inicio, fin) in enumerate(piezas):
        entrada, sobra = saltar(origen, inicio)
        entradas += ["-t", f"{sobra + fin - inicio + 1:.3f}", *entrada]
        trozo = f"start={sobra:.3f}:duration={fin - inicio:.3f}"
        pasos.append(f"[{i}:v:0]trim={trozo},setpts=PTS-STARTPTS,crop=trunc(iw/2)*2:trunc(ih/2)*2[v{i}]")
        if con_sonido:
            pasos.append(f"[{i}:a:0]atrim={trozo},asetpts=PTS-STARTPTS[a{i}]")
    pares = "".join(f"[v{i}][a{i}]" if con_sonido else f"[v{i}]" for i in range(len(piezas)))
    salidas = ["-map", "[v]", *(["-map", "[a]"] if con_sonido else [])]
    pasos.append(
        f"{pares}concat=n={len(piezas)}:v=1:a={int(con_sonido)}[v]{'[a]' if con_sonido else ''}"
    )
    return entradas, ";".join(pasos), salidas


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
    almacen: Almacen, ajustes: Configuracion, origen: Archivo, piezas: Sequence[Intervalo], ruta: Path,
    destino: int | None, detalle: str, leido: tuple[Firma, Metadatos] | None = None,
) -> int:
    """Indexa el video y lo mete en el grupo. Devuelve cuál, por si es nuevo."""
    with _sin_dejar_restos(ruta):
        clip = indexar_uno(almacen, ruta, VIDEO, ajustes.extraccion, leido)
        disco.heredar_origen(almacen, origen, clip)
        grupo = grupos.obtener(almacen, destino) if destino is not None else None
        vecinos = [f.archivo for f in grupo.fichas if f.archivo.tipo == VIDEO] if grupo else []
        relaciones = _relacionar(almacen, ajustes, origen, piezas, clip, vecinos)
        if clip.id == origen.id:  # Ha ocupado su sitio: lo que se sabía era del contenido anterior.
            almacen.olvidar_relaciones(clip.id)
        return grupos.agregar(
            almacen, clip.id, destino, f"recortado de {origen.ruta}, {detalle}",
            medir_solo(almacen, ajustes, clip), relaciones,
        )


def _colocar(provisional: Path, origen: Path, nombre: str) -> Path:
    ruta = _reservar(origen.with_name(f"{origen.stem}_{nombre}{provisional.suffix}"))
    provisional.replace(ruta)
    ruta.chmod(origen.stat().st_mode & 0o666)
    return ruta


def _reservar(base: Path) -> Path:
    """Ese nombre o, si está cogido, el siguiente libre. `replace` a secas pisaría el que hubiera."""
    for n in range(1, 1000):
        ruta = base if n == 1 else base.with_stem(f"{base.stem}_{n}")
        try:
            os.close(os.open(ruta, os.O_CREAT | os.O_EXCL))
        except FileExistsError:
            continue
        return ruta
    raise ErrorOperacion("Ya hay demasiados archivos de esa misma parte.")


def _instante_en_nombre(segundos: float) -> str:
    decimas = round(segundos * 10)
    return f"{decimas // 600:02d}m{decimas % 600 // 10:02d}s{decimas % 10}"


def _en_nombre(intervalo: Intervalo) -> str:
    return "-".join(map(_instante_en_nombre, intervalo))


def _instante_leible(segundos: float) -> str:
    return f"{int(segundos // 60)}:{segundos % 60:04.1f}"


def _leible(intervalo: Intervalo) -> str:
    return " a ".join(map(_instante_leible, intervalo))


def _relacionar(
    almacen: Almacen, ajustes: Configuracion, origen: Archivo, piezas: Sequence[Intervalo],
    clip: Archivo, vecinos: Collection[Archivo],
) -> list[Relacion]:
    """Con el original no hay nada que buscar: se sabe qué partes son. De ahí sale lo que comparte con
    los que ya se parecían a él; con los demás del grupo se comparan las huellas."""
    situadas = _situar(piezas, clip.metadatos.duracion)
    propios = [Segmento(inicio, fin, b0, b1, 1.0, 0.0) for inicio, fin, b0, b1 in situadas]
    total = max(origen.metadatos.duracion, 0.1)
    relaciones = {origen.id: Relacion(
        origen.id, clip.id, CONTENIDO, min(1.0, sum(s.duracion for s in propios) / total), 1.0, 0.0,
        segmentos=propios,
    )} if clip.id != origen.id else {}
    for r, otro in _parientes(almacen, origen):
        if otro.id == clip.id:
            continue
        heredada = _heredar(r, otro, situadas, clip, ajustes)
        if heredada:
            relaciones[otro.id] = heredada
    firma = almacen.firma(clip.contenido)
    faltan = [v for v in vecinos if v.id not in relaciones and v.id != clip.id]
    for vecino in faltan[:MAXIMO_A_COMPARAR]:
        suya = almacen.firma(vecino.contenido)
        if firma is None or suya is None:
            continue
        r = relacionar(vecino.id, clip.id, suya, firma, TODAS_LAS_COMBINACIONES, ajustes.alineacion)
        if r:
            relaciones[vecino.id] = r
    return list(relaciones.values())


def _situar(piezas: Sequence[Intervalo], duracion: float) -> list[tuple[float, float, float, float]]:
    """Qué parte del original es cada pieza y dónde ha quedado en el video nuevo."""
    situadas, hasta = [], 0.0
    for inicio, fin in piezas:
        situadas.append((inicio, fin, hasta, hasta + fin - inicio))
        hasta += fin - inicio
    # Lo que se ha escrito acaba en un fotograma entero, no en el instante pedido.
    inicio, fin, desde, _ = situadas[-1]
    situadas[-1] = (inicio, fin, desde, max(desde, duracion))
    return situadas


def _heredar(
    r: Relacion, otro: Archivo, situadas: Sequence[tuple[float, float, float, float]], clip: Archivo,
    ajustes: Configuracion,
) -> Relacion | None:
    segmentos = []
    for inicio, fin, desde, _ in situadas:
        for s in r.segmentos:
            a0, a1 = max(s.a0, inicio), min(s.a1, fin)
            un_instante = s.duracion <= 0 and inicio <= s.a0 < fin
            if not un_instante and a1 - a0 < min(COMUN_MINIMO_S, fin - inicio):
                continue
            ritmo = 0.0 if un_instante else (s.b1 - s.b0) / s.duracion
            b0, b1 = (s.b0 + (t - s.a0) * ritmo for t in (a0, a1))
            # Vista desde el otro archivo: el clip es siempre el lado B.
            segmentos.append(replace(
                s, a0=b0, a1=b1, b0=desde + a0 - inicio, b1=desde + a1 - inicio,
                velocidad=1 / s.velocidad,
            ))
    segundos = sum(s.b1 - s.b0 for s in segmentos)
    if not segmentos:
        return None
    if otro.tipo == IMAGEN:
        parte = min(1.0, segundos / max(clip.metadatos.duracion, 0.1))
        return Relacion(otro.id, clip.id, CONTENIDO, 1.0, parte, r.distancia, r.espejo, segmentos)
    del_otro = min(1.0, sum(s.duracion for s in segmentos) / max(otro.metadatos.duracion, 0.1))
    del_clip = min(1.0, segundos / max(clip.metadatos.duracion, 0.1))
    tipo = clasificar(del_otro, del_clip, segundos, ajustes.alineacion) or SOLAPADO
    return Relacion(
        otro.id, clip.id, tipo, del_otro, del_clip, r.distancia, r.espejo,
        sorted(segmentos, key=lambda s: s.a0),
    )
