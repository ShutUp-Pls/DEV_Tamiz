"""Configuración tipada. Los valores por defecto se calibraron con banco/banco.py."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any

from tamiz.errores import ErrorConfiguracion

DIRECTORIO_TRABAJO = ".tamiz"
ARCHIVO_CONFIGURACION = "tamiz.toml"
RETIRADAS = {"calidad.peso_compresion"}
"""Las que ya no hacen nada. Se aceptan para no romper un tamiz.toml que aún las lleve."""


@dataclass
class Extraccion:
    fps: float = 4.0
    max_muestras: int = 7200
    procesos: int = field(default_factory=lambda: max(1, (os.cpu_count() or 2) // 2))
    hwaccel: str = ""
    plantillas: str = ""


@dataclass
class Busqueda:
    distancia_candidato: int = 8
    max_cubeta: int = 400
    votos_minimos: int = 3
    espejo: bool = True
    cruzar_tipos: bool = False


@dataclass
class Alineacion:
    distancia_fotograma: int = 14
    distancia_imagen: int = 10
    distancia_imagen_segura: int = 4
    segmento_minimo_s: float = 1.5
    hueco_maximo_s: float = 1.0
    cobertura_completa: float = 0.9
    cobertura_minima: float = 0.3
    solape_minimo_s: float = 4.0
    velocidad_minima: float = 0.5
    velocidad_maxima: float = 2.0


@dataclass
class Geometria:
    inliers_minimos: int = 14
    proporcion_inliers: float = 0.25
    lado: int = 640
    fotogramas: int = 5
    parecido_minimo: float = 0.65


@dataclass
class Calidad:
    peso_detalle: float = 0.45
    peso_limpieza: float = 0.25
    peso_fluidez: float = 0.15
    superposicion_maxima: float = 0.10


@dataclass
class Decision:
    cobertura_descarte: float = 0.95
    tolerancia_calidad: float = 0.10
    encuadre_minimo: float = 0.85


@dataclass
class Semantica:
    modelo_copia: str = (
        "https://dl.fbaipublicfiles.com/sscd-copy-detection/sscd_disc_mixup.torchscript.pt"
    )
    modelo_texto: str = "openai/clip-vit-base-patch32"
    similitud_copia: float = 0.5
    fotogramas: int = 12
    lote: int = 32


@dataclass
class Configuracion:
    extraccion: Extraccion = field(default_factory=Extraccion)
    busqueda: Busqueda = field(default_factory=Busqueda)
    alineacion: Alineacion = field(default_factory=Alineacion)
    geometria: Geometria = field(default_factory=Geometria)
    calidad: Calidad = field(default_factory=Calidad)
    decision: Decision = field(default_factory=Decision)
    semantica: Semantica = field(default_factory=Semantica)


def _aplicar(destino: Any, valores: dict[str, Any], prefijo: str = "") -> None:
    conocidos = {f.name for f in fields(destino)}
    for clave, valor in valores.items():
        nombre = f"{prefijo}{clave}"
        if nombre in RETIRADAS:
            continue
        if clave not in conocidos:
            raise ErrorConfiguracion(f"Opción desconocida: {nombre}")
        actual = getattr(destino, clave)
        if is_dataclass(actual):
            if not isinstance(valor, dict):
                raise ErrorConfiguracion(f"{nombre} debe ser una sección")
            _aplicar(actual, valor, f"{nombre}.")
            continue
        if isinstance(actual, float) and type(valor) is int:
            valor = float(valor)
        if type(valor) is not type(actual):
            raise ErrorConfiguracion(f"{nombre} debe ser de tipo {type(actual).__name__}")
        setattr(destino, clave, valor)


def cargar(raiz: Path, explicita: Path | None = None) -> Configuracion:
    configuracion = Configuracion()
    ruta = explicita or raiz / ARCHIVO_CONFIGURACION
    if explicita and not ruta.is_file():
        raise ErrorConfiguracion(f"No existe el archivo de configuración: {ruta}")
    if ruta.is_file():
        try:
            _aplicar(configuracion, tomllib.loads(ruta.read_text(encoding="utf-8")))
        except tomllib.TOMLDecodeError as error:
            raise ErrorConfiguracion(f"{ruta}: {error}") from error
    if not 0 < configuracion.extraccion.fps <= 60:
        raise ErrorConfiguracion("extraccion.fps debe estar entre 0 y 60")
    return configuracion
