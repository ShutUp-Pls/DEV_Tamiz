"""Mide la fidelidad de una copia.

Las cifras solo se comparan dentro de un grupo, donde todas las copias muestran lo
mismo: entre contenidos distintos, la nitidez habla de la escena y no del archivo.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from typing import Any

import cv2
import numpy as np

from tamiz.configuracion import Calidad
from tamiz.huellas import Caja
from tamiz.medios import Metadatos

EFICIENCIA_CODEC = {
    "av1": 2.0, "hevc": 1.6, "vp9": 1.5, "h264": 1.0, "vp8": 0.8, "mpeg4": 0.6,
    "mpeg2video": 0.4, "webp": 1.5, "heic": 1.8, "avif": 2.2, "jpg": 1.0, "jpeg": 1.0,
    "png": 0.25, "bmp": 0.05, "gif": 0.2,
}
ESCALAS = (0.9, 0.8, 0.7, 0.6, 0.5, 0.42, 0.35, 0.3, 0.25)
ERROR_RELATIVO = 0.035
PENALIZACION_BANDAS = 0.1
PENALIZACION_ALTERADA = 0.05
PESO_NOMINAL = 0.25
DESVIO_DE_COLOR = 10.0


@dataclass
class Prueba:
    """Cuánto aguanta un fotograma: `errores` lleva pares (escala, error) hasta pasar el límite."""

    escala: float = 1.0
    limite: float = 0.0
    errores: list[tuple[float, float]] = field(default_factory=list)


@dataclass
class Nota:
    """De dónde sale el puntaje. Se guarda porque depende de con quién se comparó."""

    densidad: float
    mejor_densidad: float
    nominal: float
    mejor_nominal: float
    tope_fps: float
    detalle: float
    limpieza: float
    fluidez: float
    pesos: list[float]

    @property
    def total(self) -> float:
        valores = (self.detalle, self.limpieza, self.fluidez)
        return sum(v * p for v, p in zip(valores, self.pesos, strict=True))


@dataclass
class Puesto:
    """Con qué se ordenaron las copias para elegir la mejor."""

    nota: float
    completitud: float
    amplitud: float

    @property
    def valor(self) -> float:
        return self.nota * (self.completitud * self.amplitud) ** 0.5


@dataclass
class Medicion:
    """`encuadre` es el área de escena visible respecto a la referencia del grupo.

    `alterada` señala un reflejo o un filtro de color que la mayoría de las copias no tiene.
    Desde `util`, lo que sigue no decide nada: son los pasos, para poder explicar el resultado.
    """

    pixeles: float = 0.0
    detalle: float = 1.0
    fps: float = 0.0
    superposicion: float = 0.0
    encuadre: float = 1.0
    relleno: bool = False
    alterada: bool = False
    puntaje: float = 0.0
    util: float | None = None
    detalles: list[float] = field(default_factory=list)
    ajuste: float = 1.0
    referencia: int | None = None
    prueba: Prueba | None = None
    nota: Nota | None = None
    puesto: Puesto | None = None

    @property
    def pixeles_efectivos(self) -> float:
        return self.pixeles * self.detalle**2

    @classmethod
    def desde_dict(cls, datos: dict[str, Any]) -> Medicion:
        if "compresion" in datos:
            datos = _sin_compresion(datos)
        partes = {"prueba": Prueba, "nota": Nota, "puesto": Puesto}
        return cls(**datos | {k: t(**datos[k]) for k, t in partes.items() if datos.get(k)})


def _sin_compresion(datos: dict[str, Any]) -> dict[str, Any]:
    """Los índices anteriores la contaban en la nota. Sus otras partes están guardadas: se rehace."""
    datos = {k: v for k, v in datos.items() if k != "compresion"}
    if datos.get("nota"):
        nota = {k: v for k, v in datos["nota"].items() if k in {f.name for f in fields(Nota)}}
        detalle, limpieza, _, fluidez = nota["pesos"]
        total = detalle + limpieza + fluidez
        nota["pesos"] = [p / total for p in (detalle, limpieza, fluidez)]
        # El puesto se decidió con la nota de antes: ya no la explica.
        datos |= {"nota": nota, "puesto": None}
        datos["puntaje"] = Nota(**nota).total - PENALIZACION_ALTERADA * bool(datos.get("alterada"))
    return datos


def probar_detalle(fotograma: np.ndarray) -> Prueba:
    """Menor escala a la que el fotograma se puede reducir y reconstruir sin pérdida.

    Un 540p reescalado a 1080p sobrevive al viaje de ida y vuelta por 0.5; un 1080p
    auténtico no. Se mira el error del bloque típico, para que un rótulo muy nítido
    no haga pasar por nítida toda la imagen, y relativo al contraste, para que
    tampoco lo haga un filtro.
    """
    gris = cv2.cvtColor(fotograma, cv2.COLOR_BGR2GRAY)
    alto, ancho = gris.shape
    y, x = max(0, (alto - 1024) // 2), max(0, (ancho - 1024) // 2)
    gris = gris[y : y + 1024, x : x + 1024].astype(np.float32)
    alto, ancho = gris.shape
    if min(alto, ancho) < 64:
        return Prueba()
    limite = ERROR_RELATIVO * max(10.0, float(gris.std()))
    escala_previa, error_previo = 1.0, 0.0
    errores: list[tuple[float, float]] = []
    for escala in ESCALAS:
        tamano = (max(8, round(ancho * escala)), max(8, round(alto * escala)))
        reducido = cv2.resize(gris, tamano, interpolation=cv2.INTER_AREA)
        vuelta = cv2.resize(reducido, (ancho, alto), interpolation=cv2.INTER_CUBIC)
        rejilla = (ancho // 32, alto // 32)
        bloques = cv2.resize((gris - vuelta) ** 2, rejilla, interpolation=cv2.INTER_AREA)
        error = float(np.sqrt(np.percentile(bloques, 70)))
        errores.append((escala, error))
        if error > limite:
            avance = (limite - error_previo) / max(1e-6, error - error_previo)
            return Prueba(escala_previa + avance * (escala - escala_previa), limite, errores)
        escala_previa, error_previo = escala, error
    return Prueba(ESCALAS[-1], limite, errores)


def medir(metadatos: Metadatos, caja: Caja, pruebas: list[Prueba], fps_reales: float) -> Medicion:
    util = (caja[2] - caja[0]) * (caja[3] - caja[1])
    detalle = float(np.median([p.escala for p in pruebas]))
    return Medicion(
        superposicion=PENALIZACION_BANDAS * (1 - util),
        pixeles=metadatos.ancho * metadatos.alto * util,
        detalle=detalle,
        fps=fps_reales,
        util=util,
        detalles=[p.escala for p in pruebas],
        prueba=min(pruebas, key=lambda p: abs(p.escala - detalle)),
    )


def quitar_bandas(fotograma: np.ndarray, caja: Caja) -> np.ndarray:
    alto, ancho = fotograma.shape[:2]
    recorte = fotograma[
        round(caja[1] * alto) : round(caja[3] * alto), round(caja[0] * ancho) : round(caja[2] * ancho)
    ]
    return recorte if recorte.size else fotograma


def puntuar(mediciones: list[Medicion], ajustes: Calidad) -> None:
    """Asigna a cada medición un puntaje de 0 a 1 relativo a la mejor del grupo."""
    for medicion, nota in zip(mediciones, desglosar(mediciones, ajustes), strict=True):
        medicion.nota = nota
        medicion.puntaje = nota.total - PENALIZACION_ALTERADA * medicion.alterada


def desglosar(mediciones: list[Medicion], ajustes: Calidad) -> list[Nota]:
    # Se comparan píxeles por área de escena: un recorte no gana por ir ampliado.
    densidades = [m.pixeles_efectivos / max(m.encuadre, 0.05) for m in mediciones]
    mejor_densidad = max(densidades, default=1.0) or 1.0
    # En una escena desenfocada el detalle no distingue el original de su versión pequeña;
    # la resolución nominal pesa lo justo para no tirar el original en ese empate.
    nominales = [m.pixeles / max(m.encuadre, 0.05) for m in mediciones]
    mejor_nominal = max(nominales, default=1.0) or 1.0
    mejor_fps = max((m.fps for m in mediciones), default=0.0)
    tope_fps = min(mejor_fps, 30.0)
    pesos = [ajustes.peso_detalle, ajustes.peso_limpieza, ajustes.peso_fluidez]
    pesos = [p / sum(pesos) for p in pesos]
    notas = []
    for medicion, densidad, nominal in zip(mediciones, densidades, nominales, strict=True):
        detalle = (1 - PESO_NOMINAL) * (densidad / mejor_densidad) ** 0.5
        detalle += PESO_NOMINAL * (nominal / mejor_nominal) ** 0.5
        fluidez = min(1.0, medicion.fps / tope_fps) if tope_fps else 1.0
        limpieza = 1.0 - min(1.0, medicion.superposicion / ajustes.superposicion_maxima)
        limpieza = 0.0 if medicion.relleno else limpieza
        notas.append(Nota(
            densidad, mejor_densidad, nominal, mejor_nominal, tope_fps,
            detalle, limpieza, fluidez, pesos,
        ))
    return notas


def tono(fotogramas: list[np.ndarray]) -> np.ndarray:
    """Media y contraste de cada canal: suficiente para notar un filtro."""
    medias = [np.concatenate([x.ravel() for x in cv2.meanStdDev(f)]) for f in fotogramas]
    return np.mean(medias, axis=0)


def marcar_alteradas(
    mediciones: list[Medicion], espejos: list[bool], tonos: list[np.ndarray | None]
) -> None:
    """Sin el original delante, lo raro es lo que solo hace una minoría.

    `espejos` y `tonos` son respecto a la referencia; un tono es None si el encuadre
    cambia demasiado para comparar colores.
    """
    reflejadas = sum(espejos)
    minoria_reflejada = 2 * reflejadas < len(espejos)
    empate = 2 * reflejadas == len(espejos)
    for medicion, espejo in zip(mediciones, espejos, strict=True):
        medicion.alterada = not empate and espejo == minoria_reflejada
    conocidos = [t for t in tonos if t is not None]
    if len(conocidos) < 3:
        return
    tipico = np.median(conocidos, axis=0)
    for medicion, propio in zip(mediciones, tonos, strict=True):
        if propio is not None and np.abs(propio - tipico).max() > DESVIO_DE_COLOR:
            medicion.alterada = True
