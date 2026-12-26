"""Mueve archivos a la cuarentena con diario previo, sin sobrescribir ni borrar nunca."""

from __future__ import annotations

import errno
import os
import shutil
import time
import uuid
from collections import defaultdict
from pathlib import Path

from tamiz import registro
from tamiz.almacen import Almacen, Ficha
from tamiz.configuracion import DIRECTORIO_TRABAJO
from tamiz.decision import CONSERVAR, DESCARTAR, tramos_de
from tamiz.errores import ErrorOperacion

CUARENTENA = "cuarentena"
COBERTURA_SIN_ANALISIS = 0.9
PENDIENTE, HECHA, DESHECHA, ANULADA = "pendiente", "hecha", "deshecha", "anulada"
_log = registro.obtener("operaciones")


def por_descartar(almacen: Almacen) -> list[Ficha]:
    """Descartes vigentes. Ningún grupo puede quedarse sin nada que conservar.

    Un descarte automático se apoya en las copias que se iban a conservar. Si alguien
    descarta una de ellas a mano, los demás se vuelven a justificar o se quedan.
    """
    grupos: dict[int, list[Ficha]] = defaultdict(list)
    for ficha in almacen.fichas():
        grupos[ficha.grupo].append(ficha)
    elegidas = []
    for grupo, fichas in grupos.items():
        descartes = [f for f in fichas if f.estado == DESCARTAR]
        automaticos = [f for f in descartes if not f.manual]
        if automaticos and not any(f.estado == CONSERVAR for f in fichas):
            raise ErrorOperacion(
                f"El grupo {grupo} se quedaría sin ninguna copia conservada. Revísalo antes."
            )
        if any(f.manual and f.estado != CONSERVAR for f in fichas):
            descartes = _con_respaldo(almacen, fichas, descartes)
        elegidas += descartes
    return elegidas


def _con_respaldo(almacen: Almacen, fichas: list[Ficha], descartes: list[Ficha]) -> list[Ficha]:
    conservados = {f.archivo.id for f in fichas if f.estado == CONSERVAR}
    respaldados = []
    for ficha in descartes:
        if ficha.manual or _esta_cubierto(almacen, ficha, conservados):
            respaldados.append(ficha)
        else:
            _log.warning(
                "%s se queda: tras tus cambios, ninguna copia conservada lo cubre.", ficha.archivo.ruta
            )
    return respaldados


def _esta_cubierto(almacen: Almacen, ficha: Ficha, conservados: set[int]) -> bool:
    tramos: list[tuple[float, float]] = []
    for r in almacen.relaciones(ficha.archivo.id):
        if (r.b if r.a == ficha.archivo.id else r.a) not in conservados:
            continue
        if not r.segmentos or not ficha.archivo.metadatos.duracion:
            return True
        tramos += tramos_de(r, ficha.archivo.id)
    cubierto, hasta = 0.0, 0.0
    for inicio, fin in sorted(tramos):
        cubierto += max(0.0, fin - max(inicio, hasta))
        hasta = max(hasta, fin)
    return cubierto >= COBERTURA_SIN_ANALISIS * ficha.archivo.metadatos.duracion


def comprobar_vigencia(almacen: Almacen, fichas: list[Ficha]) -> None:
    """El análisis describe archivos concretos: si cambiaron, sus veredictos no valen."""
    grupos = {f.grupo for f in fichas}
    for ficha in almacen.fichas():
        if ficha.grupo not in grupos:
            continue
        ruta = almacen.ruta_absoluta(ficha.archivo)
        if not ruta.is_file():
            raise ErrorOperacion(f"Ya no existe {ficha.archivo.ruta}. Vuelve a analizar.")
        estado = ruta.stat()
        if (estado.st_size, estado.st_mtime_ns) != (ficha.archivo.tamano, ficha.archivo.mtime_ns):
            raise ErrorOperacion(f"{ficha.archivo.ruta} cambió. Vuelve a analizar.")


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
            _mover(almacen.raiz / desde, almacen.raiz / hacia)
        except OSError as error:
            _revertir(almacen, hechas, DESHECHA if not invertir else HECHA)
            raise ErrorOperacion(f"No se pudo mover {desde}: {error}. Se revirtió el lote.") from error
        almacen.completar_operacion(identificador, final, desde, hacia)
        hechas.append((identificador, desde, hacia))
    return len(hechas)


def _revertir(almacen: Almacen, hechas: list[tuple[int, str, str]], estado: str) -> None:
    for identificador, desde, hacia in reversed(hechas):
        try:
            _mover(almacen.raiz / hacia, almacen.raiz / desde)
            almacen.completar_operacion(identificador, estado, hacia, desde)
        except OSError as error:
            _log.error("No se pudo devolver %s a %s: %s", hacia, desde, error)


def _mover(desde: Path, hacia: Path) -> None:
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
