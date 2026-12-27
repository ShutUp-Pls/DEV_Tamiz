"""Coloca los videos de un grupo en una línea de tiempo común, para verlos coordinados.

Las imágenes ocupan un solo instante: el del fotograma del que salieron.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field

from tamiz.alineacion import IDENTICO, Relacion, Segmento

TOLERANCIA_S = 0.5
"""Desvío que aún se considera el mismo instante: las huellas van de cuarto en cuarto de segundo."""
COSTE_CORTE_S = 2.0
"""Lo que debe aportar un tramo para partir una pista: un parecido casual no merece un hueco."""
ANCLA_MINIMA_S = 0.05


@dataclass
class Tramo:
    """El trozo `desde`-`hasta` del archivo ocupa `inicio`-`fin` de la línea común."""

    desde: float
    hasta: float
    inicio: float
    fin: float

    @property
    def escala(self) -> float:
        largo = self.hasta - self.desde
        return (self.fin - self.inicio) / largo if largo else 1.0

    def situar(self, t: float) -> float:
        return self.inicio + (t - self.desde) * self.escala


@dataclass
class Pista:
    archivo: int
    tramos: list[Tramo]
    espejo: bool = False
    alineada: bool = True
    coincide: list[tuple[float, float]] = field(default_factory=list)
    """Zonas de la línea común donde otra pista muestra lo mismo a la vez."""
    saltos: int = 0

    @property
    def inicio(self) -> float:
        return self.tramos[0].inicio

    @property
    def fin(self) -> float:
        return self.tramos[-1].fin

    def situar(self, t: float) -> float | None:
        return next((x.situar(t) for x in self.tramos if x.desde <= t <= x.hasta), None)


def ordenar_pistas(duraciones: Mapping[int, float], relaciones: Sequence[Relacion]) -> list[Pista]:
    """Pistas en orden de entrada y, si entran a la vez, de la más larga a la más corta.

    Parte del video más largo y va colgando los demás de quien más comparta con ellos. Así,
    varias partes que se solapan reconstruyen el recorrido aunque falte el video completo.
    """
    duraciones = {a: d for a, d in duraciones.items() if d > 0}
    vinculos: dict[int, dict[int, Relacion]] = {a: {} for a in duraciones}
    for r in relaciones:
        if r.a in duraciones and r.b in duraciones and (r.segmentos or r.tipo == IDENTICO):
            r = con_segmentos(r, duraciones)
            vinculos[r.a][r.b], vinculos[r.b][r.a] = r, r.invertida()
    familias, pendientes = [], set(duraciones)
    while pendientes:
        familia = _colocar_familia(pendientes, duraciones, vinculos)
        familias.append(familia)
        pendientes -= familia.keys()
    familias.sort(key=lambda f: (-len(f), -max(duraciones[a] for a in f)))
    pistas = []
    for numero, familia in enumerate(familias):
        origen = min(p.inicio for p in familia.values())
        for pista in familia.values():
            pista.alineada = numero == 0
            for x in pista.tramos:
                x.inicio, x.fin = x.inicio - origen, x.fin - origen
        for pista in familia.values():
            pista.coincide = _coincidencias(pista, familia, vinculos[pista.archivo])
        pistas += sorted(
            familia.values(),
            key=lambda p: (
                round(p.inicio / TOLERANCIA_S), -round((p.fin - p.inicio) / TOLERANCIA_S),
                -duraciones[p.archivo], p.archivo,
            ),
        )
    return pistas


def situar_imagenes(
    imagenes: Collection[int], pistas: Sequence[Pista], relaciones: Sequence[Relacion]
) -> list[Pista]:
    """Una pista de un instante por imagen: donde la muestra un video o, si no, donde esté otra igual."""
    vinculos: dict[int, list[Relacion]] = {n: [] for n in imagenes}
    for r in sorted(relaciones, key=lambda r: r.distancia):
        for x in (r, r.invertida()):
            if x.a in vinculos:
                vinculos[x.a].append(x)
    colocadas = {p.archivo: p for p in pistas}
    propias: dict[int, Pista] = {}
    # Primero las que tienen video. Las demás heredan el sitio de su copia, y esta de la suya.
    avanza = True
    while avanza:
        avanza = False
        for n in vinculos.keys() - propias.keys():
            apoyos = [(r, colocadas[r.b]) for r in vinculos[n] if r.b in colocadas]
            if not apoyos:
                continue
            r, apoyo = min(apoyos, key=lambda x: (not x[1].alineada, x[0].distancia))
            # Si el video la enseña un rato, en mitad de él.
            t = r.instantes(1)[0][1] if r.segmentos else apoyo.tramos[0].desde
            instante = apoyo.situar(t)
            instante = apoyo.fin if instante is None else instante
            propias[n] = Pista(
                n, [Tramo(0.0, 0.0, instante, instante)], apoyo.espejo != r.espejo, apoyo.alineada
            )
            avanza = True
        colocadas |= propias
    sueltas = [
        Pista(n, [Tramo(0.0, 0.0, 0.0, 0.0)], alineada=False) for n in vinculos.keys() - propias.keys()
    ]
    return sorted(
        [*propias.values(), *sueltas], key=lambda p: (not p.alineada, p.inicio, p.archivo)
    )


def con_segmentos(r: Relacion, duraciones: Mapping[int, float]) -> Relacion:
    """Dos archivos idénticos se guardan sin tramos: es uno solo, de principio a fin."""
    if r.segmentos:
        return r
    fin = min(duraciones[r.a], duraciones[r.b])
    entero = Segmento(0.0, fin, 0.0, fin, 1.0, 0.0)
    return Relacion(r.a, r.b, r.tipo, 1.0, 1.0, 0.0, r.espejo, [entero])


def _colocar_familia(
    pendientes: set[int], duraciones: Mapping[int, float],
    vinculos: Mapping[int, Mapping[int, Relacion]],
) -> dict[int, Pista]:
    raiz = min(pendientes, key=lambda a: (-duraciones[a], -len(vinculos[a]), a))
    entera = Tramo(0.0, duraciones[raiz], 0.0, duraciones[raiz])
    colocadas = {raiz: Pista(raiz, [entera])}
    # Para cada archivo sin colocar, sus vínculos con los ya colocados.
    opciones: dict[int, list[Relacion]] = {}
    ultima = raiz
    while True:
        for vecino, r in vinculos[ultima].items():
            if vecino not in colocadas:
                opciones.setdefault(vecino, []).append(r.invertida())
        if not opciones:
            return colocadas
        ultima = max(opciones, key=lambda a: (max(r.segundos for r in opciones[a]), -a))
        candidatas = opciones.pop(ultima)
        # A igual apoyo, cuanto más cerca de la raíz menos errores se acumulan.
        suficiente = 0.9 * max(r.segundos for r in candidatas)
        elegida = min(
            (r for r in candidatas if r.segundos >= suficiente),
            key=lambda r: (colocadas[r.b].saltos, -r.segundos),
        )
        apoyo = colocadas[elegida.b]
        anclas = _elegir_anclas(_anclar(elegida.segmentos, apoyo.tramos, duraciones[ultima]))
        colocadas[ultima] = Pista(
            ultima, _extender(anclas, duraciones[ultima]) if anclas
            else [Tramo(0.0, duraciones[ultima], 0.0, duraciones[ultima])],
            espejo=apoyo.espejo != elegida.espejo, saltos=apoyo.saltos + 1,
        )


def _anclar(segmentos: Sequence[Segmento], apoyo: Sequence[Tramo], duracion: float) -> list[Tramo]:
    """Lleva los tramos comunes con un archivo ya colocado (el lado B) a la línea común."""
    anclas = []
    for s in segmentos:
        # Los extremos llegan recortados al límite del archivo; el centro apenas lo nota.
        ta, tb = (s.a0 + s.a1) / 2, (s.b0 + s.b1) / 2
        for x in apoyo:
            desde = max(0.0, s.a0, ta + (max(s.b0, x.desde) - tb) / s.velocidad)
            hasta = min(duracion, s.a1, ta + (min(s.b1, x.hasta) - tb) / s.velocidad)
            if hasta - desde > ANCLA_MINIMA_S:
                inicio, fin = (x.situar(tb + (t - ta) * s.velocidad) for t in (desde, hasta))
                anclas.append(Tramo(desde, hasta, inicio, fin))
    return sorted(anclas, key=lambda a: a.desde)


def _hueco(x: Tramo, y: Tramo) -> float:
    """Tiempo libre en la línea entre dos anclas tras poner lo que el archivo muestra entre ellas."""
    return y.inicio - x.situar(y.desde)


def _elegir_anclas(anclas: Sequence[Tramo]) -> list[Tramo]:
    """La cadena con más segundos que se puede respetar sin saltarse ni solapar nada del archivo."""
    mejores: list[tuple[float, list[Tramo]]] = []
    for i, ancla in enumerate(anclas):
        previa: tuple[float, list[Tramo]] = (0.0, [])
        for valor, cadena in mejores[:i]:
            hueco = _hueco(cadena[-1], ancla)
            if ancla.desde < cadena[-1].hasta - ANCLA_MINIMA_S or hueco < -TOLERANCIA_S:
                continue
            coste = COSTE_CORTE_S if hueco > TOLERANCIA_S else 0.0
            if valor - coste > previa[0]:
                previa = (valor - coste, cadena)
        mejores.append((previa[0] + ancla.hasta - ancla.desde, [*previa[1], ancla]))
    return max(mejores, key=lambda m: m[0])[1] if mejores else []


def _extender(anclas: Sequence[Tramo], duracion: float) -> list[Tramo]:
    """Completa la pista con lo que no coincide: el archivo se ve entero, una vez y en orden."""
    piezas = [Tramo(a.desde, a.hasta, a.inicio, a.fin) for a in anclas[:1]]
    for ancla in anclas[1:]:
        ultima = piezas[-1]
        if _hueco(ultima, ancla) <= TOLERANCIA_S:
            ultima.hasta, ultima.fin = ancla.hasta, ancla.fin
        else:
            ultima.hasta, ultima.fin = ancla.desde, ultima.situar(ancla.desde)
            piezas.append(Tramo(ancla.desde, ancla.hasta, ancla.inicio, ancla.fin))
    primera, final = piezas[0], piezas[-1]
    primera.desde, primera.inicio = 0.0, primera.situar(0.0)
    final.hasta, final.fin = duracion, final.situar(duracion)
    return piezas


def _coincidencias(
    pista: Pista, familia: Mapping[int, Pista], vinculos: Mapping[int, Relacion]
) -> list[tuple[float, float]]:
    zonas = []
    for otro, r in vinculos.items():
        for ancla in _anclar(r.segmentos, familia[otro].tramos, pista.tramos[-1].hasta):
            for x in pista.tramos:
                desde, hasta = max(ancla.desde, x.desde), min(ancla.hasta, x.hasta)
                centro = (desde + hasta) / 2
                if hasta > desde and abs(ancla.situar(centro) - x.situar(centro)) <= TOLERANCIA_S:
                    zonas.append((x.situar(desde), x.situar(hasta)))
    unidas: list[tuple[float, float]] = []
    for inicio, fin in sorted(zonas):
        if unidas and inicio <= unidas[-1][1] + ANCLA_MINIMA_S:
            unidas[-1] = (unidas[-1][0], max(unidas[-1][1], fin))
        else:
            unidas.append((inicio, fin))
    return unidas
