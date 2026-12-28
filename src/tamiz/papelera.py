"""La papelera del sistema: manda archivos a ella y los trae de vuelta.

La librería que los tira no dice dónde los deja. En Linux cada uno lleva una ficha con la ruta de la que
salió (la especificación de freedesktop.org), y así se encuentra. En otros sistemas no se puede buscar:
hay que restaurarlo desde la propia papelera, y Tamiz lo reconoce al verlo en su sitio.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from urllib.parse import unquote

from send2trash import send2trash

from tamiz import registro
from tamiz.almacen import Almacen, Archivo, Ficha
from tamiz.errores import ErrorOperacion
from tamiz.operaciones import mover_sin_pisar

FICHAS, FICHEROS, SUFIJO = "info", "files", ".trashinfo"
MARGEN_S = 2.0
"""Un reloj de archivos puede ir algo por detrás del del sistema."""
_log = registro.obtener("papelera")


def comprobar_vigencia(almacen: Almacen, fichas: list[Ficha]) -> None:
    """Lo que se decidió era sobre archivos concretos: si cambiaron, ya no vale."""
    for ficha in fichas:
        ruta = almacen.ruta_absoluta(ficha.archivo)
        if not ruta.is_file():
            raise ErrorOperacion(f"Ya no existe {ficha.archivo.ruta}. Vuelve a analizar.")
        if not es_el(ruta, ficha.archivo):
            raise ErrorOperacion(f"{ficha.archivo.ruta} cambió. Vuelve a analizar.")


def llevar(almacen: Almacen, fichas: list[Ficha]) -> None:
    """Todos a la papelera. El índice no los olvida: al volver a su sitio, vuelven a su grupo."""
    comprobar_vigencia(almacen, fichas)
    for van, ficha in enumerate(fichas):
        try:
            tirar(almacen, ficha.archivo)
        except OSError as error:
            raise ErrorOperacion(
                f"No se pudo mover {ficha.archivo.ruta} a la papelera: {error}. "
                f"Antes se movieron {van} de {len(fichas)}."
            ) from error


def tirar(almacen: Almacen, archivo: Archivo) -> None:
    """Lo manda a la papelera y apunta dónde ha quedado, si se puede saber."""
    ruta = almacen.ruta_absoluta(archivo)
    desde = time.time()
    send2trash(ruta)
    sitio = _localizar(ruta, desde)
    if sitio is None:
        _log.debug("No se sabe en qué parte de la papelera está %s", archivo.ruta)
        almacen.olvidar_tirado(archivo.contenido, archivo.ruta)
    else:
        almacen.recordar_tirado(archivo.contenido, archivo.ruta, str(sitio))


def recuperar(almacen: Almacen, archivo: Archivo) -> str:
    """Lo devuelve a su sitio. Da la ruta en la que queda: es otra si alguien ha ocupado la suya."""
    ruta = almacen.ruta_absoluta(archivo)
    if es_el(ruta, archivo):
        return archivo.ruta  # Ya lo ha restaurado alguien.
    guardado = almacen.sitio_del_tirado(archivo.contenido, archivo.ruta)
    if guardado is None:
        raise ErrorOperacion(
            f"{archivo.ruta}: no se sabe dónde lo ha dejado la papelera del sistema. Restáuralo desde "
            "ella y volverá a su grupo."
        )
    sitio = Path(guardado)
    if not es_el(sitio, archivo):
        raise ErrorOperacion(f"{archivo.ruta} ya no está en la papelera del sistema.")
    destino, n = ruta, 1
    while destino.exists() or destino.is_symlink():
        n += 1
        destino = ruta.with_stem(f"{ruta.stem}_{n}")
    # Si su carpeta ya no está, se vuelve a hacer, y Tamiz la quitará si se queda vacía.
    almacen.recordar_creadas(
        c.relative_to(almacen.raiz).as_posix() for c in destino.parents
        if almacen.raiz in c.parents and not c.exists()
    )
    try:
        mover_sin_pisar(sitio, destino)
    except OSError as error:
        raise ErrorOperacion(f"No se ha podido recuperar {archivo.ruta}: {error}.") from error
    ficha = sitio.parent.parent / FICHAS / f"{sitio.name}{SUFIJO}"
    ficha.unlink(missing_ok=True)
    almacen.olvidar_tirado(archivo.contenido, archivo.ruta)
    return destino.relative_to(almacen.raiz).as_posix()


def es_el(ruta: Path, archivo: Archivo) -> bool:
    """¿Está ahí tal como se indexó? Mover un archivo conserva su fecha."""
    if not ruta.is_file() or ruta.is_symlink():
        return False
    estado = ruta.stat()
    return (estado.st_size, estado.st_mtime_ns) == (archivo.tamano, archivo.mtime_ns)


def _localizar(ruta: Path, desde: float) -> Path | None:
    if sys.platform in ("win32", "darwin"):
        return None
    recientes: list[tuple[float, Path]] = []
    for papelera, base in _papeleras(ruta):
        try:
            with os.scandir(papelera / FICHAS) as entradas:
                fichas = [(e.stat().st_mtime, Path(e.path)) for e in entradas if e.name.endswith(SUFIJO)]
        except OSError:
            continue
        for momento, ficha in fichas:
            if momento >= desde - MARGEN_S and _origen(ficha, base) == ruta:
                recientes.append((momento, papelera / FICHEROS / ficha.name.removesuffix(SUFIJO)))
    return max((x for x in recientes if x[1].is_file()), default=(0.0, None))[1]


def _papeleras(ruta: Path) -> list[tuple[Path, Path]]:
    """Cada papelera en la que ha podido caer, con la carpeta desde la que cuenta sus rutas relativas."""
    datos = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    volumen = ruta.parent
    while not volumen.is_mount():
        volumen = volumen.parent
    propio = os.getuid()
    return [
        (datos / "Trash", datos), (volumen / ".Trash" / str(propio), volumen),
        (volumen / f".Trash-{propio}", volumen),
    ]


def _origen(ficha: Path, base: Path) -> Path | None:
    try:
        lineas = ficha.read_text(encoding="utf-8", errors="surrogateescape").splitlines()
    except OSError:
        return None
    for linea in lineas:
        if linea.startswith("Path="):
            return base / unquote(linea.removeprefix("Path="), errors="surrogateescape")
    return None
