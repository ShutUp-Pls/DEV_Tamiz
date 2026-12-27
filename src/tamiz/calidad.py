"""Mide la fidelidad de una copia.

Las cifras solo se comparan dentro de un grupo, donde todas las copias muestran lo
mismo: entre contenidos distintos, la nitidez habla de la escena y no del archivo.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from statistics import median_low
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
LADO_DE_PRUEBA = 2048
BORDE_NITIDO = 0.5
"""El ancho de un borde sin ninguna pérdida, como desviación en píxeles."""
MARGEN_DE_BORDE = (1.3, 1.9)
"""Hasta dónde se mide bien un borde sin reducir la imagen, y desde dónde ya no se mide."""
BORDES_MINIMOS = 40
PARTE_MEDIDA, PARTE_GUARDADA = 10, 20
"""El porcentaje de la imagen con los cambios más fuertes: el que se mide y el que se guarda, por si al
descartar una zona hay que bajar el listón."""
CUANTILES = (25, 50)
"""Se promedia la definición de los bordes nítidos y la de los típicos. Con una sola, si hay un fondo
desenfocado saltaría de unos a otros según el tamaño de la copia."""
VARIANZA_DEL_FILTRO = 1 / 3
"""Lo que ensancha un borde el propio filtro que lo mide, que resta píxeles a dos de distancia."""
DEFINICION_MINIMA = 0.8
"""Una copia con menos de esta parte de la definición de otra no dice nada de su grano."""
GRANO_INVISIBLE, GRANO_MAXIMO = 0.2, 1.6
"""Lo que varían las zonas lisas, en niveles de gris: desde cuándo se nota y cuándo no puede ser peor."""
PENALIZACION_BANDAS = 0.1
PENALIZACION_ALTERADA = 0.05
PESO_NOMINAL = 0.05
DESVIO_DE_COLOR = 10.0


@dataclass
class Prueba:
    """El detalle por lado de un fotograma, y el ancho de sus bordes en píxeles, como desviación.

    Sin `borde`, no tenía ninguno que medir y se da por bueno.
    """

    escala: float = 1.0
    borde: float | None = None


@dataclass
class Bordes:
    """Los de un fotograma, para medirlos en cualquier zona sin volver a leerlo.

    `lejos` es la fuerza de los cambios en la imagen reducida. Cada nivel mira el fotograma a la mitad
    que el anterior y guarda dónde cae cada borde en `lejos` y el cuadrado de su ancho.
    """

    lejos: np.ndarray
    minimo: float
    niveles: list[tuple[np.ndarray, np.ndarray]]
    caja: Caja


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
    grano: float = 0.0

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
    `ruido` es lo que varían sus zonas lisas por encima de las de la referencia, y puede ser negativo;
    None si no se han podido comparar.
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
    ruido: float | None = None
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
        if "errores" in (datos.get("prueba") or {}):
            datos = datos | {"prueba": None}  # De cuando el detalle se medía de otra forma.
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
    """Cuántos píxeles ocupa el paso de un lado a otro en los bordes más marcados.

    Un 540p ampliado a 1080p declara el doble por lado, pero sus bordes ocupan el doble. Se miran
    solo los bordes de los contornos grandes: ahí el grano y los defectos de compresión apenas
    influyen, y son los mismos en todas las copias, tengan la resolución que tengan.
    """
    return medir_bordes(trazar_bordes(fotograma))


def trazar_bordes(fotograma: np.ndarray) -> Bordes | None:
    gris = cv2.cvtColor(fotograma, cv2.COLOR_BGR2GRAY)
    alto, ancho = gris.shape
    y, x = max(0, (alto - LADO_DE_PRUEBA) // 2), max(0, (ancho - LADO_DE_PRUEBA) // 2)
    gris = gris[y : y + LADO_DE_PRUEBA, x : x + LADO_DE_PRUEBA].astype(np.float32)
    if min(gris.shape) < 64:
        return None
    caja = (x / ancho, y / alto, (x + gris.shape[1]) / ancho, (y + gris.shape[0]) / alto)
    escala = 360 / min(gris.shape)
    modo = cv2.INTER_AREA if escala < 1 else cv2.INTER_LINEAR
    lejos = _gradiente(cv2.resize(gris, None, fx=escala, fy=escala, interpolation=modo), 1.5)
    minimo = _umbral(lejos, PARTE_GUARDADA)
    niveles = []
    for nivel in range(6):
        hallados = _bordes_a_escala(gris, lejos, minimo, 2**nivel)
        if hallados is None:
            break
        niveles.append(hallados)
    return Bordes(lejos, minimo, niveles, caja)


def medir_bordes(bordes: Bordes | None, donde: np.ndarray | None = None) -> Prueba:
    """El detalle de un fotograma, entero o solo `donde`: una máscara suya de cualquier tamaño.

    El ancho sale de cuánto se debilita el borde al suavizarlo un poco más: el que ya era ancho
    apenas lo nota. Si es muy ancho, se usa la imagen a la mitad, donde se mide mejor.
    """
    if bordes is None:
        return Prueba()
    valen = np.ones(bordes.lejos.shape, bool)
    if donde is not None:
        alto, ancho = bordes.lejos.shape
        parte = quitar_bandas(donde.astype(np.uint8), bordes.caja)
        valen = cv2.resize(parte, (ancho, alto), interpolation=cv2.INTER_NEAREST) > 0
        if not valen.any():
            return Prueba()
    umbral = max(bordes.minimo, _umbral(bordes.lejos[valen], PARTE_MEDIDA))
    contornos = ((bordes.lejos >= umbral) & valen).ravel()
    seguro, holgado = MARGEN_DE_BORDE
    suma, pendiente = np.zeros(len(CUANTILES)), np.ones(len(CUANTILES))
    ultimos = None
    for nivel, (lugares, cuadrados) in enumerate(bordes.niveles):
        elegidos = cuadrados[contornos[lugares]]
        if len(elegidos) < BORDES_MINIMOS or not pendiente.any():
            break
        reduccion = 2**nivel
        propios = np.maximum(0.0, np.percentile(elegidos, CUANTILES) - VARIANZA_DEL_FILTRO)
        ultimos = np.maximum(0.0, propios - (1 - 1 / reduccion**2) / 12) ** 0.5 * reduccion
        # Entre dos escalas se reparte: dos copias casi iguales no pueden salir muy distintas.
        medido = np.clip((holgado - propios**0.5) / (holgado - seguro), 0, 1)
        suma += pendiente * medido * ultimos
        pendiente *= 1 - medido
    if ultimos is None:
        return Prueba()
    suma += pendiente * ultimos
    escala = float(np.minimum(1.0, BORDE_NITIDO / np.maximum(suma, 1e-3)).mean())
    return Prueba(escala, BORDE_NITIDO / escala)


def _umbral(lejos: np.ndarray, parte: float) -> float:
    """Desde dónde un cambio es de los más fuertes, visto de lejos: igual para cualquier resolución."""
    return max(4.0, float(np.percentile(lejos, 100 - parte)))


def _bordes_a_escala(
    gris: np.ndarray, lejos: np.ndarray, minimo: float, reduccion: int
) -> tuple[np.ndarray, np.ndarray] | None:
    """Dónde cae cada borde en `lejos` y el cuadrado de su ancho, en píxeles reducidos."""
    alto, ancho = (x // reduccion for x in gris.shape)
    if min(alto, ancho) < 24:
        return None
    if reduccion > 1:
        gris = cv2.resize(gris, (ancho, alto), interpolation=cv2.INTER_AREA)
    fino, grueso = _gradiente(gris, 1.0), _gradiente(gris, 2.0)
    # Solo la cresta: a los lados del borde la proporción entre los dos gradientes ya es otra.
    por_filas = (grueso >= np.roll(grueso, 1, 1)) & (grueso > np.roll(grueso, -1, 1))
    por_columnas = (grueso >= np.roll(grueso, 1, 0)) & (grueso > np.roll(grueso, -1, 0))
    en_x, en_y = _derivadas(gris, 2.0)
    cresta = np.where(np.abs(en_x) >= np.abs(en_y), por_filas, por_columnas)
    cresta[:4] = cresta[-4:] = cresta[:, :4] = cresta[:, -4:] = False
    filas, columnas = np.nonzero(cresta & (grueso > 2))
    lugares = (filas * lejos.shape[0] // alto) * lejos.shape[1] + columnas * lejos.shape[1] // ancho
    fuertes = lejos.ravel()[lugares] >= minimo
    filas, columnas, lugares = filas[fuertes], columnas[fuertes], lugares[fuertes]
    if len(lugares) < BORDES_MINIMOS:
        return None
    # Un borde de desviación s suavizado con una de k tiene un gradiente de 1 / √(s² + k²).
    razon = np.maximum(fino[filas, columnas] / grueso[filas, columnas], 1.0001) ** 2
    return lugares.astype(np.int32), ((4 - razon) / (razon - 1)).astype(np.float32)


def _derivadas(gris: np.ndarray, suavizado: float) -> tuple[np.ndarray, np.ndarray]:
    suave = cv2.GaussianBlur(gris, (0, 0), suavizado)
    return cv2.Sobel(suave, cv2.CV_32F, 1, 0), cv2.Sobel(suave, cv2.CV_32F, 0, 1)


def _gradiente(gris: np.ndarray, suavizado: float) -> np.ndarray:
    return cv2.magnitude(*_derivadas(gris, suavizado))


def medir(metadatos: Metadatos, caja: Caja, pruebas: list[Prueba], fps_reales: float) -> Medicion:
    util = (caja[2] - caja[0]) * (caja[3] - caja[1])
    pruebas = [p for p in pruebas if p.borde is not None] or pruebas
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
    # En una escena desenfocada, el original y su versión pequeña están igual de definidos: la
    # resolución nominal solo desempata.
    nominales = [m.pixeles / max(m.encuadre, 0.05) for m in mediciones]
    mejor_nominal = max(nominales, default=1.0) or 1.0
    mejor_fps = max((m.fps for m in mediciones), default=0.0)
    tope_fps = min(mejor_fps, 30.0)
    pesos = [ajustes.peso_detalle, ajustes.peso_limpieza, ajustes.peso_fluidez]
    pesos = [p / sum(pesos) for p in pesos]
    granos = _granos(mediciones, densidades)
    notas = []
    for medicion, densidad, nominal, grano in zip(
        mediciones, densidades, nominales, granos, strict=True
    ):
        detalle = (1 - PESO_NOMINAL) * (densidad / mejor_densidad) ** 0.5
        detalle += PESO_NOMINAL * (nominal / mejor_nominal) ** 0.5
        # Una imagen junto a videos no es un video que se mueva poco: ahí no pierde nada.
        tope = tope_fps if medicion.fps else 0.0
        fluidez = min(1.0, medicion.fps / tope) if tope else 1.0
        limpieza = 1.0 - min(1.0, medicion.superposicion / ajustes.superposicion_maxima)
        limpieza *= 1.0 - parte_de_grano(grano)
        limpieza = 0.0 if medicion.relleno else limpieza
        notas.append(Nota(
            densidad, mejor_densidad, nominal, mejor_nominal, tope,
            detalle, limpieza, fluidez, pesos, grano,
        ))
    return notas


def _granos(mediciones: list[Medicion], densidades: list[float]) -> list[float]:
    """Lo que varía cada una en zonas que las otras muestran lisas.

    Cuanto menos definida está la otra, menos cuenta: puede ser textura de verdad que ha perdido. Y
    se compara con la típica, no con la más lisa, porque la compresión fuerte también borra texturas.
    """
    granos = []
    for i, (medicion, densidad) in enumerate(zip(mediciones, densidades, strict=True)):
        excesos = []
        for j, (otra, suya) in enumerate(zip(mediciones, densidades, strict=True)):
            definicion = (suya / densidad) ** 0.5 if densidad else 0.0
            credito = min(1.0, (definicion - DEFINICION_MINIMA) / (1 - DEFINICION_MINIMA))
            if j != i and credito > 0 and None not in (medicion.ruido, otra.ruido):
                excesos.append(credito * max(0.0, medicion.ruido - otra.ruido))
        granos.append(median_low(excesos) ** 0.5 if excesos else 0.0)
    return granos


def parte_de_grano(grano: float) -> float:
    """Qué parte de la limpieza se pierde por él."""
    return min(1.0, max(0.0, grano - GRANO_INVISIBLE) / (GRANO_MAXIMO - GRANO_INVISIBLE))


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
