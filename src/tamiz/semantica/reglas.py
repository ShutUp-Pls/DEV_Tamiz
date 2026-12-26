"""Etiqueta el dataset con reglas en cascada escritas en lenguaje natural.

    [[regla]]
    etiqueta = "captura"
    si = ["a screenshot of a phone app"]
    no = ["a photo", "a video frame of a real scene"]
    umbral = 0.7

    [[regla]]
    etiqueta = "deporte"
    dentro_de = "escena"      # solo se prueba con lo ya etiquetado como "escena"
    ...

En cada nivel gana la primera regla que se cumple, así que el orden importa.
"""

from __future__ import annotations

import tomllib
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from tamiz.almacen import Almacen
from tamiz.configuracion import Semantica
from tamiz.errores import ErrorConfiguracion
from tamiz.semantica import comprobar_torch

TEMPERATURA = 100.0
_CAMPOS = {"etiqueta", "si", "no", "umbral", "dentro_de"}


@dataclass(frozen=True)
class Regla:
    etiqueta: str
    si: tuple[str, ...]
    no: tuple[str, ...]
    umbral: float = 0.5
    dentro_de: str = ""


def cargar_reglas(ruta: Path) -> list[Regla]:
    try:
        crudas = tomllib.loads(ruta.read_text(encoding="utf-8")).get("regla", [])
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ErrorConfiguracion(f"{ruta}: {error}") from error
    reglas: list[Regla] = []
    for cruda in crudas:
        sobran = cruda.keys() - _CAMPOS
        if sobran or not cruda.get("etiqueta") or not cruda.get("si") or not cruda.get("no"):
            raise ErrorConfiguracion(
                f"{ruta}: cada regla necesita 'etiqueta', 'si' y 'no'"
                + (f"; sobra {', '.join(sorted(sobran))}" if sobran else "")
            )
        regla = Regla(
            cruda["etiqueta"], tuple(cruda["si"]), tuple(cruda["no"]),
            float(cruda.get("umbral", 0.5)), cruda.get("dentro_de", ""),
        )
        if regla.dentro_de and regla.dentro_de not in {r.etiqueta for r in reglas}:
            raise ErrorConfiguracion(f"{ruta}: '{regla.dentro_de}' debe definirse antes de usarse")
        reglas.append(regla)
    if not reglas:
        raise ErrorConfiguracion(f"{ruta} no contiene ninguna [[regla]]")
    return reglas


def etiquetar(reglas: Sequence[Regla], puntuar: Callable[[Regla], float]) -> str | None:
    """Ruta de etiquetas, de la más general a la más concreta ('escena/deporte')."""
    camino: list[str] = []
    while True:
        nivel = [r for r in reglas if r.dentro_de == (camino[-1] if camino else "")]
        elegida = next((r for r in nivel if puntuar(r) >= r.umbral), None)
        if elegida is None or elegida.etiqueta in camino:
            return "/".join(camino) or None
        camino.append(elegida.etiqueta)


def clasificar(
    almacen: Almacen, ajustes: Semantica, ruta_reglas: Path
) -> Iterator[tuple[str, str | None]]:
    reglas = cargar_reglas(ruta_reglas)
    comprobar_torch()
    from tamiz.semantica.incrustador import RedDeTexto, incrustar_archivos

    red = RedDeTexto(ajustes)
    archivos = almacen.archivos()
    vectores = incrustar_archivos(almacen, archivos, red.imagenes, ajustes.modelo_texto, ajustes)
    frases = {regla: red.textos([*regla.si, *regla.no]) for regla in reglas}

    def probabilidad(regla: Regla, fotogramas: np.ndarray) -> float:
        logitos = TEMPERATURA * fotogramas @ frases[regla].T
        exponenciales = np.exp(logitos - logitos.max(axis=1, keepdims=True))
        repartidas = exponenciales / exponenciales.sum(axis=1, keepdims=True)
        return float(repartidas[:, : len(regla.si)].sum(axis=1).mean())

    for archivo in archivos:
        propios = vectores.get(archivo.contenido)
        if propios is not None:
            yield archivo.ruta, etiquetar(reglas, lambda r, p=propios: probabilidad(r, p))
