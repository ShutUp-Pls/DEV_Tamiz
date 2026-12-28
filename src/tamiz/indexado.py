"""Recorre el dataset y calcula la firma de cada contenido nuevo."""

from __future__ import annotations

import hashlib
import multiprocessing
import os
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

import cv2
from tqdm import tqdm

from tamiz import registro
from tamiz.almacen import Almacen, Archivo, Etapa
from tamiz.configuracion import DIRECTORIO_TRABAJO, Extraccion
from tamiz.errores import ErrorMedio
from tamiz.huellas import VERSION, Firma, calcular_firma
from tamiz.medios import IMAGEN, Metadatos, detectar_tipo, miniaturas_imagen, miniaturas_video

LOTE_GUARDADO = 64
INDEXAR = "indexar"
Avisar = Callable[[str, int, int], None]
"""Recibe qué se está haciendo, cuántos van y cuántos son, si se sabe. Puede lanzar para detenerlo."""
_log = registro.obtener("indexado")


@dataclass
class ResumenIndexado:
    nuevos: int = 0
    sin_cambios: int = 0
    desaparecidos: int = 0
    errores: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class Repaso:
    """En qué se distinguen el disco y el índice."""

    pendientes: list[tuple[Path, str]] = field(default_factory=list)
    """Nuevos o cambiados. Aún no se sabe si son videos o imágenes."""
    presentes: set[str] = field(default_factory=set)
    """Las rutas de los que siguen como se indexaron."""
    ausentes: list[int] = field(default_factory=list)


def receta(ajustes: Extraccion) -> str:
    """Identifica cómo se calculó una firma; si cambia, la caché deja de valer."""
    return f"v{VERSION}|fps={ajustes.fps:g}|max={ajustes.max_muestras}"


def huella_de_contenido(ruta: Path) -> str:
    with ruta.open("rb") as archivo:
        return hashlib.file_digest(archivo, lambda: hashlib.blake2b(digest_size=20)).hexdigest()


def firmar(ruta: Path, tipo: str, ajustes: Extraccion) -> tuple[Firma, Metadatos]:
    if tipo == IMAGEN:
        fotogramas, metadatos = miniaturas_imagen(ruta)
        return calcular_firma(fotogramas, 0.0, metadatos), metadatos
    fotogramas, fps, metadatos = miniaturas_video(
        ruta, ajustes.fps, ajustes.max_muestras, ajustes.hwaccel
    )
    return calcular_firma(fotogramas, fps, metadatos), metadatos


def indexar_uno(
    almacen: Almacen, ruta: Path, tipo: str, ajustes: Extraccion,
    leido: tuple[Firma, Metadatos] | None = None,
) -> Archivo:
    """Da de alta un archivo que acaba de crearse, sin recorrer el dataset. `leido`, si ya se firmó."""
    firma, metadatos = leido or firmar(ruta, tipo, ajustes)
    estado = ruta.stat()
    archivo = Archivo(
        0, ruta.relative_to(almacen.raiz).as_posix(), tipo, estado.st_size, estado.st_mtime_ns,
        huella_de_contenido(ruta), metadatos,
    )
    almacen.guardar_firma(archivo.contenido, receta(ajustes), firma)
    almacen.guardar_archivos([archivo])
    guardado = almacen.archivo_por_ruta(archivo.ruta)
    assert guardado is not None
    return guardado


def recorrer(raiz: Path) -> list[Path]:
    encontrados = []
    for directorio, subdirectorios, nombres in os.walk(raiz):
        subdirectorios[:] = [s for s in subdirectorios if not s.startswith(".")]
        if DIRECTORIO_TRABAJO in Path(directorio).parts:
            continue
        for nombre in nombres:
            ruta = Path(directorio) / nombre
            if not nombre.startswith(".") and ruta.is_file() and not ruta.is_symlink():
                encontrados.append(ruta)
    return sorted(encontrados)


def _preparar_proceso() -> None:
    cv2.setNumThreads(1)


def _analizar(
    ruta: Path, relativa: str, ajustes: Extraccion, conocidos: frozenset[str]
) -> tuple[Archivo, Firma | None] | None:
    tipo = detectar_tipo(ruta)
    if tipo is None:
        return None
    estado = ruta.stat()
    archivo = Archivo(
        0, relativa, tipo, estado.st_size, estado.st_mtime_ns, huella_de_contenido(ruta), Metadatos()
    )
    if archivo.contenido in conocidos:
        return archivo, None
    try:
        firma, archivo.metadatos = firmar(ruta, tipo, ajustes)
        if not firma.utiles.any():
            archivo.error = "imagen lisa: no hay nada que comparar"
        return archivo, firma
    except ErrorMedio as error:
        archivo.error = str(error)
        return archivo, None


def repasar(almacen: Almacen, archivos: list[Archivo], firmados: set[str]) -> Repaso:
    repaso = Repaso()
    previos = {a.ruta: a for a in archivos}
    vistos = set()
    for ruta in recorrer(almacen.raiz):
        relativa = ruta.relative_to(almacen.raiz).as_posix()
        vistos.add(relativa)
        previo = previos.get(relativa)
        estado = ruta.stat()
        igual = previo and (previo.tamano, previo.mtime_ns) == (estado.st_size, estado.st_mtime_ns)
        if igual and (previo.contenido in firmados or previo.error):
            repaso.presentes.add(relativa)
        else:
            repaso.pendientes.append((ruta, relativa))
    repaso.ausentes = [a.id for ruta, a in previos.items() if ruta not in vistos]
    return repaso


def olvidar_ausentes(almacen: Almacen) -> None:
    """Los que ya no están en el dataset, porque se borraron o se apartaron."""
    almacen.olvidar([
        a.id for a in almacen.archivos()
        if a.ruta.startswith(f"{DIRECTORIO_TRABAJO}/") or not almacen.ruta_absoluta(a).is_file()
    ])


def indexar(almacen: Almacen, ajustes: Extraccion, avisar: Avisar = lambda *_: None) -> ResumenIndexado:
    empieza, clave = time.time(), receta(ajustes)
    archivos, firmados = almacen.archivos(), almacen.contenidos_firmados(clave)
    repaso = repasar(almacen, archivos, firmados)
    almacen.olvidar(repaso.ausentes)
    resumen = ResumenIndexado(sin_cambios=len(repaso.presentes), desaparecidos=len(repaso.ausentes))
    if repaso.pendientes:
        previos = {a.ruta: a for a in archivos}
        _procesar(almacen, ajustes, clave, repaso.pendientes, firmados, previos, resumen, avisar)
    almacen.guardar_etapa(Etapa(
        INDEXAR, clave, cuantos=sum(not a.error for a in almacen.archivos()), hecha=time.time(),
        segundos=time.time() - empieza,
    ))
    return resumen


def _procesar(
    almacen: Almacen, ajustes: Extraccion, clave: str, pendientes: list[tuple[Path, str]],
    firmados: set[str], previos: dict[str, Archivo], resumen: ResumenIndexado, avisar: Avisar,
) -> None:
    metadatos = {a.contenido: a.metadatos for a in previos.values() if a.contenido in firmados}
    conocidos = frozenset(metadatos)
    lote: list[Archivo] = []
    # Nada de `fork`: si este proceso ya usó OpenCV, los hijos heredarían sus hilos bloqueados.
    contexto = multiprocessing.get_context("spawn")
    procesos = min(ajustes.procesos, len(pendientes))
    with ProcessPoolExecutor(procesos, contexto, _preparar_proceso) as grupo:
        tareas = {
            grupo.submit(_analizar, ruta, relativa, ajustes, conocidos): relativa
            for ruta, relativa in pendientes
        }
        try:
            avance = tqdm(as_completed(tareas), total=len(tareas), unit="arch", desc="Indexando")
            for van, tarea in enumerate(avance, 1):
                avisar("Leyendo los archivos", van, len(tareas))
                relativa = tareas[tarea]
                try:
                    resultado = tarea.result()
                except (OSError, ValueError, MemoryError, cv2.error) as error:
                    _log.debug("Fallo en %s", relativa, exc_info=True)
                    resumen.errores.append((relativa, f"{type(error).__name__}: {error}"))
                    continue
                if resultado is None:
                    continue
                archivo, firma = resultado
                if firma is not None:
                    almacen.guardar_firma(archivo.contenido, clave, firma)
                    metadatos[archivo.contenido] = archivo.metadatos
                elif not archivo.error:
                    archivo.metadatos = metadatos[archivo.contenido]
                if archivo.error:
                    resumen.errores.append((relativa, archivo.error))
                resumen.nuevos += 1
                lote.append(archivo)
                if len(lote) >= LOTE_GUARDADO:
                    almacen.guardar_archivos(lote)
                    lote = []
        except BaseException:
            # Al detenerlo no se empieza ninguno más. Los que ya estaban listos se guardan.
            grupo.shutdown(cancel_futures=True)
            raise
        finally:
            almacen.guardar_archivos(lote)
