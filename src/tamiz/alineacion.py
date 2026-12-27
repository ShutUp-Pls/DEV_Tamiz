"""Alinea dos archivos en el tiempo y describe qué parte de cada uno está en el otro."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np

from tamiz.candidatos import Combinacion
from tamiz.configuracion import Alineacion
from tamiz.huellas import PRIMERA_DENSA, Firma, distancia

IDENTICO = "identico"
DUPLICADO = "duplicado"
CONTENIDO = "contenido"
SOLAPADO = "solapado"

MAX_CELDAS = 6_000_000
MAX_SEGMENTOS = 8
SIN_COINCIDENCIA = 64
FOTO_MINIMA_S = 1.0
"""Lo que debe durar una imagen fija en un video para contar como parte de él."""
CONTRASTE_CLARO = 4.0


@dataclass
class Segmento:
    """Tramo común. Un instante t de A corresponde a `velocidad * t + desfase` de B."""

    a0: float
    a1: float
    b0: float
    b1: float
    velocidad: float
    distancia: float
    contraste: float = 0.0
    """Cuánto empeora la distancia si se desplaza la alineación: 0 en un plano fijo."""

    @property
    def duracion(self) -> float:
        return self.a1 - self.a0

    def invertido(self) -> Segmento:
        return Segmento(
            self.b0, self.b1, self.a0, self.a1, 1 / self.velocidad, self.distancia, self.contraste
        )


@dataclass
class Relacion:
    a: int
    b: int
    tipo: str
    cobertura_a: float
    cobertura_b: float
    distancia: float
    espejo: bool = False
    segmentos: list[Segmento] = field(default_factory=list)
    recorte: bool = False
    quietos: list[tuple[float, float]] = field(default_factory=list)
    """Entre una imagen y un video, los ratos en los que él podría estar enseñándola fija."""

    @property
    def contraste(self) -> float:
        if not self.segundos:
            return 0.0
        return sum(s.contraste * s.duracion for s in self.segmentos) / self.segundos

    @property
    def segundos(self) -> float:
        return sum(s.duracion for s in self.segmentos)

    @property
    def es_un_instante(self) -> bool:
        """Entre una imagen y un video: comparten un solo fotograma, aunque él lo muestre un rato."""
        del_otro = sum(s.b1 - s.b0 for s in self.segmentos)
        return bool(self.segmentos) and min(self.segundos, del_otro) <= 0

    def instantes(self, cantidad: int) -> list[tuple[float, float]]:
        """Pares de tiempos equivalentes, repartidos por los tramos comunes.

        Los de A caen en múltiplos de medio segundo cuando se puede, para que quien
        compare A con muchos archivos relea siempre los mismos fotogramas.
        """
        if self.es_un_instante:
            s = max(self.segmentos, key=lambda s: max(s.a1 - s.a0, s.b1 - s.b0))
            return [((s.a0 + s.a1) / 2, (s.b0 + s.b1) / 2)]
        total = self.segundos
        if total <= 0:
            return [(0.0, 0.0)]
        pares = []
        for objetivo in (np.arange(cantidad) + 0.5) / cantidad * total:
            resto = float(objetivo)
            for s in self.segmentos:
                if resto <= s.duracion or s is self.segmentos[-1]:
                    redondo = round((s.a0 + resto) * 2) / 2
                    ta = redondo if s.a0 < redondo < s.a1 else s.a0 + min(resto, s.duracion)
                    pares.append((ta, s.b0 + (ta - s.a0) / s.duracion * (s.b1 - s.b0)))
                    break
                resto -= s.duracion
        return sorted(set(pares))

    def invertida(self) -> Relacion:
        return Relacion(
            self.b, self.a, self.tipo, self.cobertura_b, self.cobertura_a, self.distancia,
            self.espejo, sorted((s.invertido() for s in self.segmentos), key=lambda s: s.a0),
            self.recorte, self.quietos,
        )


def _hashes_en(
    firma: Firma, region: int, espejo: bool, indices: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    if region < PRIMERA_DENSA:
        fuente = firma.espejos if espejo else firma.hashes
        return fuente[region][indices], firma.validos[region][indices]
    densa, posicion = region - PRIMERA_DENSA, indices // firma.paso_denso
    hay = (indices % firma.paso_denso == 0) & firma.densos_validos[densa][posicion]
    return firma.densos[densa][posicion], hay


def matriz_distancias(
    a: Firma, b: Firma, combinaciones: Sequence[Combinacion], ia: np.ndarray, ib: np.ndarray
) -> np.ndarray:
    resultado = np.full((len(ia), len(ib)), SIN_COINCIDENCIA, np.uint8)
    for ra, rb, espejo in combinaciones:
        # Reflejar A equivale a reflejar B; se refleja el lado que guarda sus reflejos.
        ha, va = _hashes_en(a, ra, espejo and ra < PRIMERA_DENSA, ia)
        hb, vb = _hashes_en(b, rb, espejo and ra >= PRIMERA_DENSA, ib)
        d = distancia(ha[:, None], hb[None, :])
        d[~va] = SIN_COINCIDENCIA
        d[:, ~vb] = SIN_COINCIDENCIA
        np.minimum(resultado, d, out=resultado)
    return resultado


def _mejor_recta(
    ta: np.ndarray, tb: np.ndarray, paso: float, ajustes: Alineacion, probar_velocidades: bool
) -> tuple[float, float, int]:
    """Recta tb = v * ta + d con más coincidencias (votación tipo Hough)."""
    def votar(velocidad: float) -> tuple[int, float]:
        desfases = tb - velocidad * ta
        base = desfases.min()
        casillas = np.round((desfases - base) / paso).astype(np.int64)
        cuenta = np.bincount(casillas)
        # Las esquinas de la votación reparten una misma recta entre dos casillas.
        suma = cuenta + np.append(cuenta[1:], 0)
        mejor = int(suma.argmax())
        cerca = (casillas == mejor) | (casillas == mejor + 1)
        return int(suma[mejor]), float(np.median(desfases[cerca]))

    votos, desfase = votar(1.0)
    elegida = (1.0, desfase, votos)
    if not probar_velocidades:
        return elegida
    for velocidad in np.arange(ajustes.velocidad_minima, ajustes.velocidad_maxima + 1e-6, 0.01):
        nuevos, desfase = votar(float(velocidad))
        if nuevos > max(elegida[2], 1.15 * votos):
            elegida = (float(velocidad), desfase, nuevos)
    return elegida


def _tramos(
    aciertos: np.ndarray, neutros: np.ndarray, dentro: np.ndarray, hueco: int
) -> list[tuple[int, int]]:
    """Rachas de aciertos uniendo huecos cortos; las muestras neutras ni cortan ni cuentan."""
    posiciones = np.flatnonzero(aciertos)
    if not len(posiciones):
        return []
    fallos = np.cumsum(~aciertos & ~neutros)
    cortes = np.flatnonzero(np.diff(fallos[posiciones]) > hueco)
    inicios = posiciones[np.concatenate([[0], cortes + 1])]
    finales = posiciones[np.concatenate([cortes, [len(posiciones) - 1]])]
    ampliables = neutros & dentro
    tramos = []
    for inicio, fin in zip(inicios.tolist(), finales.tolist(), strict=True):
        while fin + 1 < len(aciertos) and ampliables[fin + 1]:
            fin += 1
        while inicio > 0 and ampliables[inicio - 1]:
            inicio -= 1
        tramos.append((inicio, fin))
    return tramos


def alinear(
    a: Firma, b: Firma, combinaciones: Sequence[Combinacion], ajustes: Alineacion
) -> list[Segmento]:
    """Tramos comunes a A y B, en el orden de A."""
    salto = max(1, int(np.ceil(np.sqrt(a.muestras * b.muestras / MAX_CELDAS))))
    if salto > 1 and max(combinaciones[0][:2]) >= PRIMERA_DENSA:
        # El salto debe caer sobre las muestras densas.
        salto = max(a.paso_denso, b.paso_denso) * -(-salto // max(a.paso_denso, b.paso_denso))
    ia, ib = np.arange(0, a.muestras, salto), np.arange(0, b.muestras, salto)
    d = matriz_distancias(a, b, combinaciones, ia, ib)
    util = min(float(a.utiles.sum()) / a.fps, float(b.utiles.sum()) / b.fps)
    minimo = min(ajustes.segmento_minimo_s, 0.6 * util)
    # Quien tiene muestras densas (1 por segundo) va en las filas: ahí los huecos
    # entre muestras son neutros y no se confunden con fallos.
    if combinaciones[0][1] >= PRIMERA_DENSA:
        segmentos = _extraer(d.T.copy(), ib / b.fps, ia / a.fps, minimo, ajustes)
        segmentos = [s.invertido() for s in segmentos]
    else:
        segmentos = _extraer(d, ia / a.fps, ib / b.fps, minimo, ajustes)
    return sorted(segmentos, key=lambda s: s.a0)


def _extraer(
    d: np.ndarray, ta: np.ndarray, tb: np.ndarray, minimo: float, ajustes: Alineacion
) -> list[Segmento]:
    neutros = (d == SIN_COINCIDENCIA).all(axis=1)
    limite = ajustes.distancia_fotograma
    segmentos: list[Segmento] = []
    for _ in range(MAX_SEGMENTOS):
        filas, columnas = np.nonzero(d <= limite)
        if len(np.unique(filas)) < 2:
            break
        nuevos = _segmentos_de_recta(d, neutros, ta, tb, filas, columnas, minimo, ajustes)
        if not nuevos:
            break
        segmentos += nuevos
        for s in nuevos:
            # Un instante solo puede corresponder a otro: sin esto, un plano fijo
            # "contiene" muchas veces cualquier otro plano fijo parecido.
            d[(ta >= s.a0 - 1e-9) & (ta < s.a1 - 1e-9)] = SIN_COINCIDENCIA
            d[:, (tb >= s.b0 - 1e-9) & (tb < s.b1 - 1e-9)] = SIN_COINCIDENCIA
    return segmentos


def _segmentos_de_recta(
    d: np.ndarray, neutros: np.ndarray, ta: np.ndarray, tb: np.ndarray,
    filas: np.ndarray, columnas: np.ndarray, minimo: float, ajustes: Alineacion,
) -> list[Segmento]:
    paso_a = float(ta[1] - ta[0]) if len(ta) > 1 else 1.0
    paso_b = float(tb[1] - tb[0]) if len(tb) > 1 else 1.0
    puntos = ta[filas], tb[columnas], max(paso_a, paso_b)
    v, desfase, _ = _mejor_recta(*puntos, ajustes, False)
    normales = _recorrer(d, neutros, ta, tb, v, desfase, minimo, ajustes)
    cubierto = sum(s.duracion for s in normales)
    if cubierto >= 0.9 * min(ta[-1] + paso_a, tb[-1] + paso_b):
        return normales
    v, desfase, _ = _mejor_recta(*puntos, ajustes, True)
    if v == 1.0:
        return normales
    # En un plano fijo cualquier velocidad encaja: solo se cree si hay movimiento.
    otros = [
        s for s in _recorrer(d, neutros, ta, tb, v, desfase, minimo, ajustes)
        if s.contraste >= CONTRASTE_CLARO
    ]
    return otros if sum(s.duracion for s in otros) > 1.1 * cubierto else normales


def _recorrer(
    d: np.ndarray, neutros: np.ndarray, ta: np.ndarray, tb: np.ndarray,
    v: float, desfase: float, minimo: float, ajustes: Alineacion,
) -> list[Segmento]:
    paso_a = float(ta[1] - ta[0]) if len(ta) > 1 else 1.0
    paso_b = float(tb[1] - tb[0]) if len(tb) > 1 else 1.0
    en_recta, dentro = _sobre_recta(d, ta, paso_b, v, desfase)
    aciertos = en_recta <= ajustes.distancia_fotograma
    segmentos = []
    for inicio, fin in _tramos(aciertos, neutros, dentro, int(ajustes.hueco_maximo_s / paso_a)):
        a0, a1 = float(ta[inicio]), float(ta[fin]) + paso_a
        tramo = slice(inicio, fin + 1)
        medidos = en_recta[tramo][aciertos[tramo]]
        if a1 - a0 < minimo or len(medidos) < 0.5 * (~neutros[tramo]).sum():
            continue
        limite = float(tb[-1]) + paso_b
        b0 = min(max(0.0, v * a0 + desfase), limite)
        b1 = min(max(b0, v * a1 + desfase), limite)
        media = float(medidos.mean())
        contraste = _contraste(d, ta, paso_b, v, desfase, tramo, media)
        segmentos.append(Segmento(a0, a1, b0, b1, v, media, contraste))
    return segmentos


def _sobre_recta(
    d: np.ndarray, ta: np.ndarray, paso_b: float, v: float, desfase: float
) -> tuple[np.ndarray, np.ndarray]:
    centros = np.round((v * ta + desfase) / paso_b).astype(np.int64)
    dentro = (centros >= 0) & (centros < d.shape[1])
    resultado = np.full(len(ta), SIN_COINCIDENCIA, np.uint8)
    posiciones = np.flatnonzero(dentro)
    for vecino in (-1, 0, 1):
        j = np.clip(centros[posiciones] + vecino, 0, d.shape[1] - 1)
        resultado[posiciones] = np.minimum(resultado[posiciones], d[posiciones, j])
    return resultado, dentro


def _contraste(
    d: np.ndarray, ta: np.ndarray, paso_b: float, v: float, desfase: float, tramo: slice,
    media: float,
) -> float:
    """Se queda con el desvío que mejor encaja: basta uno para que haya ambigüedad."""
    fuera = []
    for desvio in (-2.0, -1.0, 1.0, 2.0):
        valores, _ = _sobre_recta(d, ta, paso_b, v, desfase + desvio)
        utiles = valores[tramo][valores[tramo] < SIN_COINCIDENCIA]
        if len(utiles):
            fuera.append(float(utiles.mean()))
    return max(0.0, min(fuera) - media) if fuera else 0.0


def mascara_cubierta(firma: Firma, tramos: Sequence[tuple[float, float]]) -> np.ndarray:
    tiempos = np.arange(firma.muestras) / firma.fps
    cubierta = np.zeros(firma.muestras, bool)
    holgura = 0.5 / firma.fps
    for inicio, fin in tramos:
        cubierta |= (tiempos >= inicio - holgura) & (tiempos < fin + holgura)
    return cubierta


def cobertura(firma: Firma, tramos: Sequence[tuple[float, float]]) -> float:
    """Fracción del contenido útil (sin fundidos ni pantallas lisas) dentro de los tramos."""
    utiles = firma.utiles
    if not utiles.any():
        return 0.0
    return float((mascara_cubierta(firma, tramos) & utiles).sum() / utiles.sum())


def relacionar(
    ia: int, ib: int, a: Firma, b: Firma, combinaciones: Sequence[Combinacion], ajustes: Alineacion
) -> Relacion | None:
    espejo = combinaciones[0][2]
    recorte = all(max(ra, rb) >= PRIMERA_DENSA for ra, rb, _ in combinaciones)
    if a.fps == 0 or b.fps == 0:
        relacion = _con_imagen(ia, ib, a, b, combinaciones, ajustes)
        if relacion:
            relacion.recorte = recorte
        return relacion
    segmentos = alinear(a, b, combinaciones, ajustes)
    if not segmentos:
        return None
    ca = cobertura(a, [(s.a0, s.a1) for s in segmentos])
    cb = cobertura(b, [(s.b0, s.b1) for s in segmentos])
    segundos = sum(s.duracion for s in segmentos)
    tipo = clasificar(ca, cb, segundos, ajustes)
    if tipo is None:
        return None
    media = sum(s.distancia * s.duracion for s in segmentos) / segundos
    return Relacion(ia, ib, tipo, ca, cb, media, espejo, segmentos, recorte)


def _con_imagen(
    ia: int, ib: int, a: Firma, b: Firma, combinaciones: Sequence[Combinacion], ajustes: Alineacion
) -> Relacion | None:
    d = matriz_distancias(a, b, combinaciones, np.arange(a.muestras), np.arange(b.muestras))
    menor = float(d.min())
    if menor > ajustes.distancia_imagen:
        return None
    espejo = combinaciones[0][2]
    if a.fps == b.fps:
        return Relacion(ia, ib, DUPLICADO, 1.0, 1.0, menor, espejo)
    i, j = np.unravel_index(int(d.argmin()), d.shape)
    ta, tb = float(i / a.fps if a.fps else 0), float(j / b.fps if b.fps else 0)
    instante = Segmento(ta, ta, tb, tb, 1.0, menor)
    ca, cb = (1.0, 0.0) if a.fps == 0 else (0.0, 1.0)
    por_muestra = d.min(axis=0 if a.fps == 0 else 1)
    quietos = _ratos_parecidos(por_muestra <= ajustes.distancia_imagen, a.fps or b.fps)
    return Relacion(ia, ib, CONTENIDO, ca, cb, menor, espejo, [instante], quietos=quietos)


def _ratos_parecidos(parecidas: np.ndarray, fps: float) -> list[tuple[float, float]]:
    """Donde el video se parece a la imagen el tiempo suficiente. Un fallo suelto no corta."""
    nada = np.zeros(len(parecidas), bool)
    return [
        (i / fps, (j + 1) / fps) for i, j in _tramos(parecidas, nada, nada, 1)
        if (j + 1 - i) / fps >= FOTO_MINIMA_S
    ]


def clasificar(ca: float, cb: float, segundos: float, ajustes: Alineacion) -> str | None:
    completa = ajustes.cobertura_completa
    if ca >= completa and cb >= completa:
        return DUPLICADO
    if ca >= completa or cb >= completa:
        return CONTENIDO
    if max(ca, cb) >= ajustes.cobertura_minima and segundos >= ajustes.solape_minimo_s:
        return SOLAPADO
    return None
