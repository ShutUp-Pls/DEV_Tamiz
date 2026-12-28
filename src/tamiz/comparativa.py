"""Señala qué cifras de un archivo destacan en su grupo, y cuáles engañan.

Lo mayor y lo menor saltan a la vista, pero una cifra alta no siempre es mejor: un 1080p
puede ser un 480p inflado, y 60 fps, 30 repetidos. Esos casos se marcan como especiales.

Todas se eligen para que más sea mejor: así el color dice lo mismo en cualquiera.

Lo que alguien aparta con el ojo no entra en la comparación: interesa cómo quedan los demás sin él.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from tamiz.alineacion import Relacion
from tamiz.almacen import Ficha
from tamiz.calidad import EFICIENCIA_CODEC, Medicion, parte_de_grano
from tamiz.medios import VIDEO
from tamiz.pistas import Pista, con_segmentos

MAYOR = "mayor"
MENOR = "menor"
ESPECIAL = "especial"
VENTAJA_CLARA = 1.15
"""Cuánto debe ganar otra copia para llamar engañosa a una cifra: las medidas tienen ruido."""
FPS_DISTINTOS = 0.8
"""Fracción de los fps declarados que deben ser distintos para no sospechar."""
FPS_EQUIVALENTES = 0.9
"""Fracción de los fotogramas distintos con la que otra copia se considera igual de fluida."""
PROPIO_MINIMO_S = 1.0
"""Lo que yerran las huellas y los cortes entre escenas: menos de esto no es contenido."""
PROPIO_MINIMO = 0.02
"""Y qué parte del video debe ser, para que en uno largo no cuente lo que se pierde al alinear."""
APARTE = ", sin contar los casos especiales"

DE_LA_COMPARACION = {"nota", "limpieza", "encuadre", "propio"}
"""Lo que no significa nada sin otras copias con las que compararse."""

Sospecha = Callable[[int], str | None]
Marcas = dict[int, tuple[str, str]]
Extremo = list[str | int | None]
"""Su texto, su marca y el archivo que lo tiene, o None si es el mismo que se está mirando."""


@dataclass
class Cifra:
    clave: str
    nombre: str
    texto: str
    marca: str | None = None
    nota: str = ""
    rango: list[Extremo] = field(default_factory=list)
    """La menor y la mayor de las que se comparan; una sola si todas son iguales."""


@dataclass
class _Columna:
    """Una cifra en todos los archivos que la tienen. `valores` es por lo que se comparan."""

    clave: str
    nombre: str
    valores: Mapping[int, float]
    textos: Mapping[int, str]
    marcas: Marcas
    codecs: Mapping[int, str] = field(default_factory=dict)

    def cifra(self, n: int) -> Cifra:
        nombre = f"{self.nombre} · {self.codecs[n]}" if self.codecs else self.nombre
        return Cifra(self.clave, nombre, self.textos[n], *self.marcas.get(n, (None, "")), self.rango(n))

    def rango(self, n: int) -> list[Extremo]:
        """Los extremos vistos desde el archivo `n`, que puede no estar entre los comparados."""
        if len(self.valores) < 2:
            return []
        extremos = dict.fromkeys((min(self.valores.values()), max(self.valores.values())))
        return [self._extremo(v, n) for v in extremos]

    def _extremo(self, valor: float, visto_desde: int) -> Extremo:
        iguales = [n for n, v in self.valores.items() if v == valor]
        marcas = {self.marcas[n][0] for n in iguales if n in self.marcas}
        marca = next((m for m in (MAYOR, MENOR, ESPECIAL) if m in marcas), None)
        return [self.textos[iguales[0]], marca, None if visto_desde in iguales else iguales[0]]


def comparar(
    fichas: Sequence[Ficha], pistas: Sequence[Pista] = (), fuera: Collection[int] = (),
    relaciones: Sequence[Relacion] = (),
) -> dict[int, list[Cifra]]:
    """Las cifras de cada archivo. Los videos necesitan sus pistas, por la velocidad de cada uno.

    Los de `fuera` conservan sus cifras, sin marcas, y las de los demás no cuentan con ellos.
    """
    escalas = {p.archivo: p.tramos[0].escala for p in pistas}
    grupo = {f.archivo.id: f for f in fichas if f.archivo.tipo != VIDEO or f.archivo.id in escalas}
    comparados = {n: f for n, f in grupo.items() if n not in fuera}
    columnas = _comparadas(comparados, escalas)
    if videos := {n: f for n, f in comparados.items() if f.archivo.tipo == VIDEO}:
        columnas += [_propio(videos, grupo, relaciones)] if len(videos) > 1 else []
    cifras = {}
    for n, ficha in grupo.items():
        if n in fuera:
            cifras[n] = [c.cifra(n) for c in _comparadas({n: ficha}, escalas) if n in c.valores]
            rangos = {c.clave: c.rango(n) for c in columnas}
            for cifra in cifras[n]:
                cifra.rango = rangos.get(cifra.clave, [])
        else:
            cifras[n] = [c.cifra(n) for c in columnas if n in c.valores]
    return cifras


def _comparadas(grupo: Mapping[int, Ficha], escalas: Mapping[int, float]) -> list[_Columna]:
    """Los videos y las imágenes de un grupo se comparan en lo que tienen los dos."""
    videos = {n: f for n, f in grupo.items() if f.archivo.tipo == VIDEO}
    duracion, *resto = _de_video(videos, escalas)
    return [duracion, _resolucion(grupo), *resto, *_de_calidad(grupo)]


def _propio(
    videos: Mapping[int, Ficha], grupo: Mapping[int, Ficha], relaciones: Sequence[Relacion]
) -> _Columna:
    """Los segundos de cada uno que no muestra ningún otro de los que se comparan."""
    duraciones = {n: f.archivo.metadatos.duracion for n, f in videos.items()}
    # Lo que se sabe de un archivo vale para sus copias exactas, aunque a él lo hayan apartado.
    iguales = defaultdict(list)
    for n, f in videos.items():
        iguales[f.archivo.contenido].append(n)
    comunes = {
        n: [(0.0, d)] if len(iguales[videos[n].archivo.contenido]) > 1 else []
        for n, d in duraciones.items()
    }
    for r in relaciones:
        if r.a not in grupo or r.b not in grupo:
            continue
        de_a, de_b = (iguales.get(grupo[n].archivo.contenido, []) for n in (r.a, r.b))
        if de_a and de_b:
            for x in con_segmentos(r, {r.a: duraciones[de_a[0]], r.b: duraciones[de_b[0]]}).segmentos:
                for n in de_a:
                    comunes[n].append((x.a0, x.a1))
                for n in de_b:
                    comunes[n].append((x.b0, x.b1))
    valores = {}
    for n, duracion in duraciones.items():
        solo = duracion - _cubierto(comunes[n])
        valores[n] = round(solo, 1) if solo >= max(PROPIO_MINIMO_S, PROPIO_MINIMO * duracion) else 0.0
    return _Columna(
        "propio", "Contenido propio", valores, {n: f"{x:.1f} s" for n, x in valores.items()},
        {n: (ESPECIAL, f"{x:.1f} s suyos no están en ningún otro video de los que se comparan")
         for n, x in valores.items() if x},
    )


def _cubierto(zonas: Iterable[tuple[float, float]]) -> float:
    total = hasta = 0.0
    for inicio, fin in sorted(zonas):
        total += max(0.0, fin - max(inicio, hasta))
        hasta = max(hasta, fin)
    return total


def _de_video(grupo: Mapping[int, Ficha], escalas: Mapping[int, float]) -> list[_Columna]:
    metadatos = {n: f.archivo.metadatos for n, f in grupo.items()}
    duraciones = {n: round(m.duracion, 1) for n, m in metadatos.items()}
    bitrates = {n: bitrate_de(f) for n, f in grupo.items()}
    legibles = {n: round(b / 1e5) * 1e5 if b >= 999_500 else round(b, -3) for n, b in bitrates.items()}
    return [
        _Columna("duracion", "Duración", duraciones, {n: f"{d:.1f} s" for n, d in duraciones.items()},
                 _marcar_duracion(grupo, escalas)),
        # 29,97 y 30 son la misma cadencia.
        _Columna("fps", "Fps", {n: round(m.fps) for n, m in metadatos.items()},
                 {n: f"{m.fps:.2f}".rstrip("0").rstrip(".") + " fps" for n, m in metadatos.items()},
                 _marcar_fps(grupo)),
        # Se compara como se lee: dos cifras iguales en pantalla no pueden llevar distinto color.
        _Columna("bitrate", "Bitrate", legibles, {n: texto_bitrate(b) for n, b in bitrates.items()},
                 _marcar_bitrate(grupo, bitrates, legibles),
                 {n: m.codec for n, m in metadatos.items()}),
    ]


def _de_calidad(grupo: Mapping[int, Ficha]) -> list[_Columna]:
    """Lo que mide el análisis, que solo abre los archivos con copias."""
    medidas = {n: f.medicion for n, f in grupo.items() if f.medicion.pixeles}
    efectivos = {n: round(m.pixeles_efectivos / 1e6, 2) for n, m in medidas.items()}
    # Los análisis antiguos no guardaban el desglose de la nota.
    limpieza = {n: m.nota.limpieza for n, m in medidas.items() if m.nota}
    encuadres = {n: m.encuadre for n, m in medidas.items()}
    # Un clip o un fotograma recién sacados están medidos, pero aún no se han comparado con nadie.
    notas = {n: round(m.puntaje, 2) for n, m in medidas.items() if m.puntaje}
    return [
        _porcentaje("detalle", "Detalle real", {n: m.detalle for n, m in medidas.items()},
                    _marcar_detalle(medidas)),
        _Columna("efectivos", "Píxeles efectivos", efectivos,
                 {n: texto_mp(m.pixeles_efectivos) for n, m in medidas.items()},
                 _marcar_extremos(efectivos, notas=(
                     "la que más píxeles de verdad tiene del grupo",
                     "la que menos píxeles de verdad tiene del grupo"))),
        _porcentaje("limpieza", "Limpieza", limpieza, _marcar_limpieza(medidas, limpieza)),
        _porcentaje("encuadre", "Encuadre", encuadres, _marcar_extremos(
            {n: round(100 * x) for n, x in encuadres.items()},
            notas=("la que más escena muestra del grupo", "la que menos escena muestra del grupo"))),
        _Columna("nota", "Nota", notas, {n: f"{x:.2f}" for n, x in notas.items()},
                 _marcar_extremos(notas, notas=("la mejor nota del grupo", "la peor nota del grupo"))),
    ]


def _resolucion(grupo: Mapping[int, Ficha]) -> _Columna:
    metadatos = {n: f.archivo.metadatos for n, f in grupo.items()}
    return _Columna("resolucion", "Resolución", {n: m.ancho * m.alto for n, m in metadatos.items()},
                    {n: f"{m.ancho}×{m.alto}" for n, m in metadatos.items()}, _marcar_resolucion(grupo))


def _porcentaje(clave: str, nombre: str, partes: Mapping[int, float], marcas: Marcas) -> _Columna:
    return _Columna(clave, nombre, {n: round(100 * x) for n, x in partes.items()},
                    {n: texto_pct(x) for n, x in partes.items()}, marcas)


def bitrate_de(ficha: Ficha) -> float:
    m = ficha.archivo.metadatos
    return m.bitrate or ficha.archivo.tamano * 8 / max(m.duracion, 0.1)


def texto_bitrate(bitrate: float) -> str:
    return f"{bitrate / 1e6:.1f} Mbps" if bitrate >= 999_500 else f"{bitrate / 1e3:.0f} kbps"


def texto_pct(x: float) -> str:
    return f"{100 * x:.0f} %"


def texto_mp(pixeles: float) -> str:
    return f"{pixeles / 1e6:.2f} MP"


def _nada(_: int) -> None:
    return None


def _marcar_extremos(
    valores: Mapping[int, float], arriba: Sospecha = _nada, abajo: Sospecha = _nada,
    notas: tuple[str, str] = ("el valor más alto del grupo", "el valor más bajo del grupo"),
) -> Marcas:
    """Marca el mayor y el menor. Si uno es sospechoso, queda como especial y se busca el siguiente.

    Si todo lo que hay por encima engaña, no se marca ningún menor: sería señalar al bueno.
    """
    marcas: Marcas = {}
    niveles = sorted(set(valores.values()))
    for orden, sospecha, marca, nota in (
        (niveles[:0:-1], arriba, MAYOR, notas[0]),
        (niveles[:-1], abajo, MENOR, notas[1]),
    ):
        for nivel in orden:
            iguales = [n for n, v in valores.items() if v == nivel]
            if any(n in marcas for n in iguales):
                break
            if nivel != orden[0]:
                nota = nota.removesuffix(APARTE) + APARTE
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
                aparte = APARTE if any(m == ESPECIAL for m, _ in marcas.values()) else ""
                marcas[n] = (MAYOR, f"la resolución más alta del grupo{aparte}")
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


def _marcar_bitrate(
    grupo: Mapping[int, Ficha], bitrates: Mapping[int, float], valores: Mapping[int, float]
) -> Marcas:
    """Gastar más no siempre se nota."""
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


def _marcar_detalle(medidas: Mapping[int, Medicion]) -> Marcas:
    """El detalle es una parte de los píxeles: el 100 % de una imagen pequeña puede ser muy poco."""
    valores = {n: round(100 * m.detalle) for n, m in medidas.items()}
    efectivos = {n: m.pixeles_efectivos for n, m in medidas.items()}

    def de_pocos(n: int) -> str | None:
        menores = [o for o in medidas if valores[o] < valores[n]]
        otra = max(menores, key=efectivos.__getitem__, default=None)
        if otra is None or efectivos[otra] <= VENTAJA_CLARA * efectivos[n]:
            return None
        return (
            f"engaña: es el {valores[n]} % de pocos píxeles, {texto_mp(efectivos[n])} efectivos; "
            f"otra al {valores[otra]} % tiene {texto_mp(efectivos[otra])}"
        )

    def de_muchos(n: int) -> str | None:
        demas = max((e for o, e in efectivos.items() if o != n), default=0.0)
        if efectivos[n] <= VENTAJA_CLARA * demas:
            return None
        return (
            f"parece poco, pero lo es de muchos píxeles: {texto_mp(efectivos[n])} efectivos, "
            f"más que ninguna otra ({texto_mp(demas)} la siguiente)"
        )

    return _marcar_extremos(valores, de_pocos, de_muchos, (
        "la que más detalle conserva para su tamaño", "la que menos detalle conserva para su tamaño",
    ))


def _marcar_limpieza(medidas: Mapping[int, Medicion], limpieza: Mapping[int, float]) -> Marcas:
    marcas = _marcar_extremos({n: round(100 * x) for n, x in limpieza.items()}, notas=(
        "la más limpia del grupo", "la que más rótulos, bandas o grano lleva del grupo",
    ))

    def motivo(n: int, nota: str) -> str:
        if medidas[n].relleno:
            return "rellena el marco con un fondo borroso o fijo"
        grano = parte_de_grano(medidas[n].nota.grano)
        # Por el grano sola ya sería casi igual de poco limpia.
        return "la que más grano tiene del grupo" if grano > 0.8 * (1 - limpieza[n]) else nota

    return {
        n: (marca, motivo(n, nota) if marca == MENOR else nota) for n, (marca, nota) in marcas.items()
    }
