"""Mueve archivos sin pisar nunca nada, y devuelve los que apartó una versión anterior.

Aquella tenía una cuarentena propia dentro del dataset, con un diario previo. Ya no se usa, porque se
limpia mandando a la papelera del sistema, pero lo que siga en ella se puede devolver con una orden.
"""

from __future__ import annotations

import errno
import os
import shutil
from pathlib import Path

from tamiz import registro
from tamiz.almacen import Almacen
from tamiz.errores import ErrorOperacion

PENDIENTE, HECHA, DESHECHA, ANULADA = "pendiente", "hecha", "deshecha", "anulada"
_log = registro.obtener("operaciones")


def deshacer(almacen: Almacen, lote: str | None = None) -> tuple[str, int]:
    _reconciliar(almacen)
    vigentes = [nombre for nombre, _, hechas in almacen.lotes() if hechas]
    if not vigentes:
        raise ErrorOperacion("No hay ninguna operación que deshacer.")
    lote = lote or vigentes[-1]
    if lote not in vigentes:
        raise ErrorOperacion(f"El lote {lote} no existe o ya se deshizo.")
    return lote, _devolver(almacen, lote)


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


def _devolver(almacen: Almacen, lote: str) -> int:
    hechas: list[tuple[int, str, str]] = []
    for identificador, origen, apartado in almacen.operaciones(lote, HECHA):
        try:
            mover_sin_pisar(almacen.raiz / apartado, almacen.raiz / origen)
        except OSError as error:
            _revertir(almacen, hechas)
            raise ErrorOperacion(
                f"No se pudo mover {apartado}: {error}. Se revirtió el lote."
            ) from error
        almacen.completar_operacion(identificador, DESHECHA, apartado, origen)
        hechas.append((identificador, apartado, origen))
    return len(hechas)


def _revertir(almacen: Almacen, hechas: list[tuple[int, str, str]]) -> None:
    for identificador, apartado, origen in reversed(hechas):
        try:
            mover_sin_pisar(almacen.raiz / origen, almacen.raiz / apartado)
            almacen.completar_operacion(identificador, HECHA, origen, apartado)
        except OSError as error:
            _log.error("No se pudo devolver %s a %s: %s", origen, apartado, error)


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
