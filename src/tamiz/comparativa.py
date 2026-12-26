"""Señala qué cifras de un video destacan en su grupo, y cuáles engañan.

Lo mayor y lo menor saltan a la vista, pero una cifra alta no siempre es mejor: un 1080p
puede ser un 480p inflado, y 60 fps, 30 repetidos. Esos casos se marcan como especiales.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

from tamiz.almacen import Ficha
from tamiz.calidad import EFICIENCIA_CODEC
from tamiz.pistas import Pista

MAYOR = "mayor"
MENOR = "menor"
ESPECIAL = "especial"
VENTAJA_CLARA = 1.15
"""Cuánto debe ganar otra copia para llamar engañosa a una cifra: las medidas tienen ruido."""
FPS_DISTINTOS = 0.8
"""Fracción de los fps declarados que deben ser distintos para no sospechar."""
FPS_EQUIVALENTES = 0.9
"""Fracción de los fotogramas distintos con la que otra copia se considera igual de fluida."""

Sospecha = Callable[[int], str | None]
Marcas = dict[int, tuple[str, str]]


@dataclass
class Cifra:
    texto: str
    marca: str | None = None
    nota: str = ""


def comparar(fichas: Sequence[Ficha], pistas: Sequence[Pista]) -> dict[int, list[Cifra]]:
    """Duración, resolución, fps y bitrate de cada video, en ese orden."""
    grupo = {f.archivo.id: f for f in fichas}
    escalas = {p.archivo: p.tramos[0].escala for p in pistas}
    grupo = {n: f for n, f in grupo.items() if n in escalas}
    bitrates = {n: _bitrate(f) for n, f in grupo.items()}
    columnas = (
        ({n: f"{f.archivo.metadatos.duracion:.1f} s" for n, f in grupo.items()},
         _marcar_duracion(grupo, escalas)),
        ({n: f"{f.archivo.metadatos.ancho}×{f.archivo.metadatos.alto}" for n, f in grupo.items()},
         _marcar_resolucion(grupo)),
        ({n: f"{f.archivo.metadatos.fps:.2f}".rstrip("0").rstrip(".") + " fps"
          for n, f in grupo.items()}, _marcar_fps(grupo)),
        ({n: texto_bitrate(b) for n, b in bitrates.items()}, _marcar_bitrate(grupo, bitrates)),
    )
    return {n: [Cifra(textos[n], *marcas.get(n, ())) for textos, marcas in columnas] for n in grupo}


def _bitrate(ficha: Ficha) -> float:
    m = ficha.archivo.metadatos
    return m.bitrate or ficha.archivo.tamano * 8 / max(m.duracion, 0.1)


def texto_bitrate(bitrate: float) -> str:
    return f"{bitrate / 1e6:.1f} Mbps" if bitrate >= 999_500 else f"{bitrate / 1e3:.0f} kbps"


def _nada(_: int) -> None:
    return None


def _marcar_extremos(
    valores: Mapping[int, float], arriba: Sospecha = _nada, abajo: Sospecha = _nada
) -> Marcas:
    """Marca el mayor y el menor. Si uno es sospechoso, queda como especial y se busca el siguiente.

    Si todo lo que hay por encima engaña, no se marca ningún menor: sería señalar al bueno.
    """
    marcas: Marcas = {}
    niveles = sorted(set(valores.values()))
    for orden, sospecha, marca, nota in (
        (niveles[:0:-1], arriba, MAYOR, "el valor más alto del grupo"),
        (niveles[:-1], abajo, MENOR, "el valor más bajo del grupo"),
    ):
        for nivel in orden:
            iguales = [n for n, v in valores.items() if v == nivel]
            if any(n in marcas for n in iguales):
                break
            motivos = {n: sospecha(n) for n in iguales}
            hay_mayor = any(m == MAYOR for m, _ in marcas.values())
            for n, motivo in motivos.items():
                if motivo:
                    marcas[n] = (ESPECIAL, motivo)
                elif marca == MAYOR or hay_mayor:
                    marcas[n] = (marca, nota)
            if not all(motivos.values()):
                break
    return marcas


def _marcar_duracion(grupo: Mapping[int, Ficha], escalas: Mapping[int, float]) -> Marcas:
    valores = {n: round(f.archivo.metadatos.duracion, 1) for n, f in grupo.items()}
    # Lo que duraría cada uno a la velocidad del grupo.
    contenido = {n: valores[n] * escalas[n] for n in grupo}

    def solo_por_lento(n: int) -> str | None:
        if escalas[n] > 0.98 or not any(
            valores[o] < valores[n] and contenido[o] >= 0.98 * contenido[n] for o in grupo
        ):
            return None
        return f"dura más porque va más lento (×{1 / escalas[n]:.2f}), no porque muestre más"

    def solo_por_rapido(n: int) -> str | None:
        if escalas[n] < 1.02 or not any(
            valores[o] > valores[n] and contenido[o] <= 1.02 * contenido[n] for o in grupo
        ):
            return None
        return f"dura menos porque va más rápido (×{1 / escalas[n]:.2f}), no porque le falte algo"

    return _marcar_extremos(valores, solo_por_lento, solo_por_rapido)


def _marcar_resolucion(grupo: Mapping[int, Ficha]) -> Marcas:
    medidas = {n: (f.archivo.metadatos.ancho, f.archivo.metadatos.alto) for n, f in grupo.items()}
    if len(set(medidas.values())) < 2:
        return {}
    menor = tuple(min(lado) for lado in zip(*medidas.values(), strict=True))
    marcas: Marcas = {
        n: (MENOR, "la resolución más baja del grupo") for n, m in medidas.items() if m == menor
    }
    resto = {n: m for n, m in medidas.items() if n not in marcas}
    while resto:
        ancho, alto = (max(lado) for lado in zip(*resto.values(), strict=True))
        cimas = [n for n, (a, b) in resto.items() if a == ancho or b == alto]
        infladas = {n: (ESPECIAL, nota) for n in cimas if (nota := inflada(grupo[n], grupo.values()))}
        if infladas:
            marcas |= infladas
            resto = {n: m for n, m in resto.items() if n not in infladas}
            continue
        for n in cimas:
            if resto[n] == (ancho, alto):
                marcas[n] = (MAYOR, "la resolución más alta del grupo")
            elif resto[n][0] == ancho:
                marcas[n] = (ESPECIAL, f"la más ancha, pero otra es más alta ({alto} px)")
            else:
                marcas[n] = (ESPECIAL, f"la más alta, pero otra es más ancha ({ancho} px)")
        break
    if not resto:
        # Todas las que la superan están infladas: no es peor que ellas.
        return {n: m for n, m in marcas.items() if m[0] != MENOR}
    if not any(marca == MENOR for marca, _ in marcas.values()):
        # Ninguna es la menor en ambos lados: decide el número de píxeles.
        area = min(a * b for a, b in medidas.values())
        for n, (a, b) in medidas.items():
            if a * b == area and n not in marcas:
                marcas[n] = (MENOR, "la que menos píxeles tiene del grupo")
    return marcas


def inflada(ficha: Ficha, grupo: Iterable[Ficha]) -> str | None:
    """¿Hay otra más pequeña con más detalle de verdad?"""
    propia, m = ficha.medicion, ficha.archivo.metadatos
    nominal = m.ancho * m.alto
    if not propia.pixeles or not nominal:
        return None
    for otra in grupo:
        o = otra.archivo.metadatos
        if (
            o.ancho * o.alto < nominal
            and otra.medicion.pixeles_efectivos > VENTAJA_CLARA * propia.pixeles_efectivos
        ):
            lado = (propia.pixeles_efectivos / nominal) ** 0.5
            return (
                f"engaña: su detalle real equivale a unos {m.ancho * lado:.0f}×{m.alto * lado:.0f}, "
                f"menos que otra de {o.ancho}×{o.alto}"
            )
    return None


def _marcar_fps(grupo: Mapping[int, Ficha]) -> Marcas:
    # 29,97 y 30 son la misma cadencia.
    valores = {n: round(f.archivo.metadatos.fps) for n, f in grupo.items()}

    def repetidos(n: int) -> str | None:
        reales = grupo[n].medicion.fps
        if not reales or reales >= FPS_DISTINTOS * valores[n]:
            return None
        if any(
            valores[o] < valores[n] and f.medicion.fps >= FPS_EQUIVALENTES * reales
            for o, f in grupo.items()
        ):
            return f"engaña: repite fotogramas, solo unos {reales:.0f} por segundo son distintos"
        return None

    return _marcar_extremos(valores, repetidos)


def _marcar_bitrate(grupo: Mapping[int, Ficha], bitrates: Mapping[int, float]) -> Marcas:
    # Se comparan como se leen: dos cifras iguales en pantalla no pueden llevar distinto color.
    valores = {n: round(b / 1e5) * 1e5 if b >= 999_500 else round(b, -3) for n, b in bitrates.items()}
    codecs = {n: f.archivo.metadatos.codec for n, f in grupo.items()}
    rinde = {n: b * EFICIENCIA_CODEC.get(codecs[n], 1.0) for n, b in bitrates.items()}
    detalle = {n: f.medicion.pixeles_efectivos for n, f in grupo.items()}

    def malgastado(n: int) -> str | None:
        for o in grupo:
            if valores[o] >= valores[n]:
                continue
            otro = texto_bitrate(bitrates[o])
            if detalle[n] and detalle[o] > VENTAJA_CLARA * detalle[n]:
                return f"engaña: la imagen tiene menos detalle real que otra de {otro}"
            if rinde[o] > VENTAJA_CLARA * rinde[n]:
                return f"engaña: en {codecs[n]} rinde menos que los {otro} en {codecs[o]} de otra copia"
        return None

    def eficiente(n: int) -> str | None:
        for o in grupo:
            if valores[o] > valores[n] and rinde[n] > VENTAJA_CLARA * rinde[o]:
                return (
                    f"parece poco, pero en {codecs[n]} rinde más que los {texto_bitrate(bitrates[o])} "
                    f"en {codecs[o]} de otra copia"
                )
        return None

    return _marcar_extremos(valores, malgastado, eficiente)
