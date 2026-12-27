"""Aparta archivos sin borrarlos nunca: a la papelera del sistema o a la cuarentena.

La cuarentena vive en el dataset, lleva un diario previo y se deshace con una orden.
"""

from __future__ import annotations

import errno
import os
import shutil
import time
import uuid
from pathlib import Path

from send2trash import send2trash

from tamiz import registro
from tamiz.almacen import Almacen, Ficha
from tamiz.configuracion import DIRECTORIO_TRABAJO
from tamiz.errores import ErrorOperacion

CUARENTENA = "cuarentena"
PENDIENTE, HECHA, DESHECHA, ANULADA = "pendiente", "hecha", "deshecha", "anulada"
_log = registro.obtener("operaciones")


def por_descartar(almacen: Almacen) -> list[Ficha]:
    """Lo que alguien marcó para descartar. Las sugerencias del análisis no cuentan."""
    return [f for f in almacen.fichas() if f.descartado and f.presente]


def comprobar_vigencia(almacen: Almacen, fichas: list[Ficha]) -> None:
    """Lo que se decidió era sobre archivos concretos: si cambiaron, ya no vale."""
    for ficha in fichas:
        ruta = almacen.ruta_absoluta(ficha.archivo)
        if not ruta.is_file():
            raise ErrorOperacion(f"Ya no existe {ficha.archivo.ruta}. Vuelve a analizar.")
        estado = ruta.stat()
        if (estado.st_size, estado.st_mtime_ns) != (ficha.archivo.tamano, ficha.archivo.mtime_ns):
            raise ErrorOperacion(f"{ficha.archivo.ruta} cambió. Vuelve a analizar.")


def a_la_papelera(almacen: Almacen, fichas: list[Ficha]) -> list[Ficha]:
    """Usa la papelera del sistema: se restauran desde ella, y entonces vuelven a su grupo."""
    comprobar_vigencia(almacen, fichas)
    movidos: list[Ficha] = []
    for ficha in fichas:
        try:
            send2trash(almacen.ruta_absoluta(ficha.archivo))
        except OSError as error:
            raise ErrorOperacion(
                f"No se pudo mover {ficha.archivo.ruta} a la papelera: {error}. "
                f"Antes se movieron {len(movidos)} de {len(fichas)}."
            ) from error
        # Quien lo restaure lo quiere de vuelta: que no aparezca otra vez marcado.
        almacen.decidir(conservar=[ficha.archivo.id])
        movidos.append(ficha)
    return movidos


def aplicar(almacen: Almacen) -> tuple[str, int]:
    _reconciliar(almacen)
    fichas = por_descartar(almacen)
    if not fichas:
        return "", 0
    comprobar_vigencia(almacen, fichas)
    lote = f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"
    base = Path(DIRECTORIO_TRABAJO) / CUARENTENA / lote
    pares = [(f.archivo.ruta, (base / f.archivo.ruta).as_posix()) for f in fichas]
    almacen.anotar_operaciones(lote, pares)
    return lote, _ejecutar(almacen, lote, PENDIENTE, HECHA, invertir=False)


def deshacer(almacen: Almacen, lote: str | None = None) -> tuple[str, int]:
    _reconciliar(almacen)
    vigentes = [nombre for nombre, _, hechas in almacen.lotes() if hechas]
    if not vigentes:
        raise ErrorOperacion("No hay ninguna operación que deshacer.")
    lote = lote or vigentes[-1]
    if lote not in vigentes:
        raise ErrorOperacion(f"El lote {lote} no existe o ya se deshizo.")
    return lote, _ejecutar(almacen, lote, HECHA, DESHECHA, invertir=True)


def _reconciliar(almacen: Almacen) -> None:
    """Resuelve lo que un corte de luz dejó anotado como pendiente, mirando el disco."""
    for lote, _, _ in almacen.lotes():
        for identificador, origen, destino in almacen.operaciones(lote, PENDIENTE):
            desde, hacia = almacen.raiz / origen, almacen.raiz / destino
            if hacia.exists() and not desde.exists():
                almacen.completar_operacion(identificador, HECHA, origen, destino)
                continue
            if hacia.exists() and desde.samefile(hacia):
                hacia.unlink()
            almacen.completar_operacion(identificador, ANULADA, origen, origen)


def _ejecutar(almacen: Almacen, lote: str, previo: str, final: str, invertir: bool) -> int:
    hechas: list[tuple[int, str, str]] = []
    for identificador, origen, destino in almacen.operaciones(lote, previo):
        desde, hacia = (destino, origen) if invertir else (origen, destino)
        try:
            mover_sin_pisar(almacen.raiz / desde, almacen.raiz / hacia)
        except OSError as error:
            _revertir(almacen, hechas, DESHECHA if not invertir else HECHA)
            raise ErrorOperacion(f"No se pudo mover {desde}: {error}. Se revirtió el lote.") from error
        almacen.completar_operacion(identificador, final, desde, hacia)
        hechas.append((identificador, desde, hacia))
    return len(hechas)


def _revertir(almacen: Almacen, hechas: list[tuple[int, str, str]], estado: str) -> None:
    for identificador, desde, hacia in reversed(hechas):
        try:
            mover_sin_pisar(almacen.raiz / hacia, almacen.raiz / desde)
            almacen.completar_operacion(identificador, estado, hacia, desde)
        except OSError as error:
            _log.error("No se pudo devolver %s a %s: %s", hacia, desde, error)


def mover_sin_pisar(desde: Path, hacia: Path) -> None:
    """Enlaza y luego desvincula: `rename` sobrescribiría en silencio un destino existente."""
    hacia.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(desde, hacia)
    except OSError as error:
        if error.errno not in (errno.EPERM, errno.EXDEV, errno.ENOTSUP, errno.EMLINK):
            raise
        if hacia.exists():
            raise FileExistsError(errno.EEXIST, "el destino ya existe", str(hacia)) from error
        shutil.move(desde, hacia)
        return
    desde.unlink()
