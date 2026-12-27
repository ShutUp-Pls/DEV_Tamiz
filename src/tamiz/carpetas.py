"""Convierte los supragrupos en carpetas del dataset, y lo deshace.

Mientras está activado, los archivos de los grupos que están en un supragrupo viven en su carpeta, y cada
cambio en la jerarquía se repite en el disco. Un grupo no tiene carpeta propia: es un solo contenido. Los
que no están en ningún supragrupo no se tocan. Al desactivarlo, o al sacar un grupo, cada archivo vuelve
al sitio del que salió.

Nunca se pisa ni se borra un archivo. Lo que se va a mover se anota antes: si algo se interrumpe,
`reconciliar` mira el disco y termina de apuntar lo que falte.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from tamiz import grupos, registro, supragrupos
from tamiz.almacen import Almacen, Archivo
from tamiz.grupos import Grupo
from tamiz.operaciones import mover_sin_pisar

CLAVE = "carpetas"
LOTE = 64
MAX_OCTETOS = 200
"""Un nombre de carpeta admite 255, y hay que dejar sitio para numerarlo."""
Avisar = Callable[[int, int], None]
_log = registro.obtener("carpetas")


@dataclass
class Resultado:
    movidos: int = 0
    fallidos: list[str] = field(default_factory=list)


def aplicadas(almacen: Almacen) -> bool:
    return almacen.ajuste(CLAVE) == "si"


def activar(almacen: Almacen, si: bool) -> None:
    """No mueve nada por sí solo: lo hace `sincronizar`."""
    almacen.ajustar(CLAVE, "si" if si else "no")


def sincronizar(almacen: Almacen, avisar: Avisar = lambda *_: None) -> Resultado:
    """Deja el disco como dice la jerarquía o, si no se aplica, como estaba antes. No toca nada más."""
    reconciliar(almacen)
    activas, resultado = aplicadas(almacen), Resultado()
    if not activas and not almacen.origenes():
        return resultado
    plan = _planear(almacen, activas)
    for desde in range(0, len(plan), LOTE):
        avisar(desde, len(plan))
        _mover_lote(almacen, plan[desde : desde + LOTE], activas, resultado)
    _quitar_vacias(almacen)
    return resultado


def reconciliar(almacen: Almacen) -> None:
    """Resuelve los traslados que un corte dejó a medias."""
    hechos, sobran = [], []
    for traslado in almacen.traslados():
        numero, antes, despues = traslado
        desde, hacia = almacen.raiz / antes, almacen.raiz / despues
        if hacia.is_file() and not desde.exists():
            hechos.append(traslado)
            continue
        if hacia.is_file() and desde.samefile(hacia):
            try:
                hacia.unlink()  # Es el mismo archivo con dos nombres: queda el de siempre.
            except OSError as error:
                _log.warning("%s sigue también en %s: %s", antes, despues, error)
                continue
        sobran.append(numero)
    if hechos:
        almacen.completar_traslados(hechos)
    if sobran:
        almacen.olvidar_traslados(sobran)


def heredar_origen(almacen: Almacen, de: Archivo, nuevo: Archivo) -> None:
    """Lo que se crea junto a un archivo que está en una carpeta de Tamiz tiene el mismo sitio que él."""
    if ruta := almacen.origenes().get(de.id):
        propia = PurePosixPath(ruta).with_name(PurePosixPath(nuevo.ruta).name)
        almacen.recordar_origen(nuevo.id, propia.as_posix())


def _planear(almacen: Almacen, activas: bool) -> list[tuple[int, str, str]]:
    todos, origenes = grupos.todos(almacen), almacen.origenes()
    sitios = nombrar(almacen.raiz, todos) if activas else {}
    plan: list[tuple[int, str, str]] = []
    ocupadas: set[str] = set()
    for grupo in todos.values():
        carpeta = sitios.get(grupo.numero if grupo.supragrupo else grupo.padre)
        for archivo in (f.archivo for f in grupo.fichas):
            casa = origenes.get(archivo.id)
            if carpeta is None and casa is None:
                continue
            if carpeta is not None and PurePosixPath(archivo.ruta).parent == carpeta:
                continue
            nombre = PurePosixPath(casa or archivo.ruta)
            hacia = _libre(almacen.raiz, nombre if carpeta is None else carpeta / nombre.name, ocupadas)
            ocupadas.add(hacia.casefold())
            plan.append((archivo.id, archivo.ruta, hacia))
    return plan


def _libre(raiz: Path, deseada: PurePosixPath, ocupadas: set[str]) -> str:
    """Dos archivos de carpetas distintas pueden llamarse igual: el segundo se numera."""
    ruta, n = deseada, 1
    while ruta.as_posix().casefold() in ocupadas or (raiz / ruta).exists() or (raiz / ruta).is_symlink():
        n += 1
        ruta = deseada.with_stem(f"{deseada.stem}_{n}")
    return ruta.as_posix()


def nombrar(raiz: Path, todos: Mapping[int, Grupo]) -> dict[int, PurePosixPath]:
    """La carpeta de cada supragrupo, dentro de la del que lo contiene."""
    propios = [g for g in todos.values() if g.supragrupo]
    sitios: dict[int, PurePosixPath] = {}
    usadas: set[str] = set()
    # Primero los de fuera, que dan nombre a la ruta de los demás.
    propios.sort(key=lambda g: (len(supragrupos.ascendientes(todos, g.numero)), g.numero))
    for grupo in propios:
        base = PurePosixPath() if grupo.padre is None else sitios[grupo.padre]
        nombre, n = _nombre_valido(grupo.nombre) or grupo.nombre_de_serie, 1
        ruta = base / nombre
        while ruta.as_posix().casefold() in usadas or not _sirve(raiz / ruta):
            n += 1
            ruta = base / f"{nombre} ({n})"
        usadas.add(ruta.as_posix().casefold())
        sitios[grupo.numero] = ruta
    return sitios


def _sirve(ruta: Path) -> bool:
    """El índice no sigue enlaces: lo que se moviera a uno desaparecería de Tamiz."""
    return not ruta.is_symlink() and (ruta.is_dir() or not ruta.exists())


def _nombre_valido(nombre: str) -> str:
    """Sin lo que algún sistema no admite, ni el punto inicial, que lo ocultaría también para Tamiz."""
    limpio = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+', "-", unicodedata.normalize("NFC", nombre))
    limpio = limpio.encode()[:MAX_OCTETOS].decode(errors="ignore").lstrip(" .").rstrip(" .")
    # Windows reserva estos nombres, y el dataset puede estar en un disco compartido.
    return f"{limpio}_" if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", limpio) else limpio


def _mover_lote(
    almacen: Almacen, lote: list[tuple[int, str, str]], activas: bool, resultado: Resultado
) -> None:
    if activas:
        # Antes de crearlas: si se interrumpe, no queda ninguna sin apuntar.
        nuevas = _por_crear(almacen.raiz, {PurePosixPath(hacia).parent for _, _, hacia in lote})
        almacen.recordar_carpetas(nuevas)
    almacen.anotar_traslados(lote)
    hechos = []
    for traslado in lote:
        _, desde, hacia = traslado
        try:
            mover_sin_pisar(almacen.raiz / desde, almacen.raiz / hacia)
        except OSError as error:
            resultado.fallidos.append(f"{desde}: {error.strerror or error}")
        else:
            hechos.append(traslado)
    almacen.completar_traslados(hechos)
    # Lo que falló a medias, con sus dos nombres, vuelve a tener solo uno.
    reconciliar(almacen)
    resultado.movidos += len(hechos)


def _por_crear(raiz: Path, carpetas: set[PurePosixPath]) -> set[str]:
    return {
        c.as_posix() for carpeta in carpetas for c in (carpeta, *carpeta.parents)
        if c != PurePosixPath() and not (raiz / c).exists()
    }


def _quitar_vacias(almacen: Almacen) -> None:
    """Solo las que creó Tamiz. Si alguien ha dejado algo dentro, se quedan."""
    quitadas = []
    for ruta in sorted(almacen.carpetas(), key=lambda r: -r.count("/")):
        try:
            (almacen.raiz / ruta).rmdir()
        except FileNotFoundError:
            pass
        except OSError:
            continue
        quitadas.append(ruta)
    almacen.olvidar_carpetas(quitadas)
