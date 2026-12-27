"""Qué parte de cada video de la sección Compilados está ya en otros grupos, y en cuáles.

Las partes pueden ser videos o fotos: un montaje a veces enseña una imagen fija unos segundos.

Ser compilado no es una propiedad del archivo: aquí llega lo que el análisis supone que es un montaje, o
lo que alguien trae a mano, y a todo se le da el mismo trato.

Un compilado sobra cuando todo lo que muestra está, por separado, en archivos que se quedan. Mientras
le falte un trozo, no: puede ser lo único que queda de él.

Todo sale de las relaciones que guardó el análisis y se rehace en cada consulta. Es lo prudente:
una fuente que se marca o se va a la papelera deja de cubrir en ese mismo momento.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

import numpy as np

from tamiz.almacen import COMPILADOS, Almacen, Ficha, Uso
from tamiz.comparativa import MAYOR, MENOR, bitrate_de, comparar
from tamiz.decision import CONSERVAR, DESCARTAR
from tamiz.medios import IMAGEN
from tamiz.pistas import Pista, Tramo, con_segmentos

COMPILADO = "compilado"
"""La categoría de la sección. Sus archivos siguen siendo videos."""

JUNTA_S = 1.0
"""Lo que puede quedar entre dos secciones sin contar como contenido: el corte entre ellas y lo que
yerran las huellas, que van de cuarto en cuarto de segundo."""
EMPATE_S = 0.5
"""Con menos diferencia, dos copias cubren lo mismo y decide la calidad."""

CUBIERTA, HUECO, VACIA = "cubierta", "hueco", "vacia"

Zona = tuple[float, float]


@dataclass
class Fuente:
    """Un archivo que contiene trozos del compilado: `inicio` y `fin` de sus tramos son del compilado.

    Si es una imagen, `desde` y `hasta` valen cero: se ve la misma todo el tramo.
    """

    ficha: Ficha
    tramos: list[Tramo]
    espejo: bool = False

    @property
    def zonas(self) -> list[Zona]:
        return [(x.inicio, x.fin) for x in self.tramos]

    @property
    def segundos(self) -> float:
        return medir(self.zonas)


@dataclass
class Seccion:
    inicio: float
    fin: float
    clase: str
    fuente: int | None = None
    """El archivo que la cubre."""
    otros: list[str] = field(default_factory=list)
    """En un hueco, los otros compilados que también lo muestran."""


@dataclass
class Cobertura:
    ficha: Ficha
    fuentes: list[Fuente]
    secciones: list[Seccion]

    @property
    def falta(self) -> float:
        return sum(s.fin - s.inicio for s in self.secciones if s.clase == HUECO)

    @property
    def huecos(self) -> int:
        return sum(s.clase == HUECO for s in self.secciones)

    @property
    def completo(self) -> bool:
        return bool(self.fuentes) and not self.huecos

    @property
    def cubierto(self) -> float:
        return 1 - self.falta / max(self.ficha.archivo.metadatos.duracion, 0.1)


def unir(zonas: Iterable[Zona]) -> list[Zona]:
    unidas: list[Zona] = []
    for inicio, fin in sorted(zonas):
        if unidas and inicio <= unidas[-1][1]:
            unidas[-1] = (unidas[-1][0], max(unidas[-1][1], fin))
        else:
            unidas.append((inicio, fin))
    return unidas


def medir(zonas: Iterable[Zona]) -> float:
    return sum(fin - inicio for inicio, fin in unir(zonas))


def elegir(candidatas: Sequence[Fuente]) -> list[Fuente]:
    """De un grupo, la copia que más cubre, y solo las que le añadan algo.

    Con la que más cubre hacen falta menos piezas para reunir el compilado entero.
    """
    elegidas: list[Fuente] = []
    cubierto: list[Zona] = []
    resto = [f for f in candidatas if f.segundos > 0]
    while resto:
        antes = medir(cubierto)
        aportes = [medir([*cubierto, *f.zonas]) - antes for f in resto]
        tope = max(aportes)
        if elegidas and tope < JUNTA_S:
            break
        i = min(
            (i for i, x in enumerate(aportes) if x >= tope - min(EMPATE_S, tope / 2)),
            key=lambda i: (resto[i].ficha.sugerencia != CONSERVAR,
                           -resto[i].ficha.medicion.puntaje, -aportes[i]),
        )
        elegidas.append(resto.pop(i))
        cubierto += elegidas[-1].zonas
    return elegidas


def completar(almacen: Almacen, fichas: Sequence[Ficha]) -> None:
    """Pone a cada compilado su sugerencia, y señala las copias que necesita alguno."""
    propios = [f for f in fichas if f.grupo == COMPILADOS]
    if not propios:
        return
    todas = _reunir_fuentes(almacen, propios, fichas)
    vistos: dict[str, Ficha] = {}
    for ficha in propios:
        ficha.representante = False
        if not ficha.presente:
            continue
        cobertura = _cubrir(almacen, ficha, todas[ficha.archivo.id])
        gemelo = vistos.get(ficha.archivo.contenido)
        if cobertura.completo:
            cuantos = len(cobertura.fuentes)
            ficha.sugerencia = DESCARTAR
            ficha.motivo = f"ya está entero en {cuantos} {'archivo' if cuantos == 1 else 'archivos'}"
        elif gemelo:
            ficha.sugerencia = DESCARTAR
            ficha.motivo = f"copia exacta de {gemelo.archivo.ruta}"
        else:
            ficha.sugerencia = CONSERVAR
            ficha.motivo = f"{cobertura.falta:.1f} s no están en ningún otro archivo"
        if not ficha.descartado:
            vistos.setdefault(ficha.archivo.contenido, ficha)
        nombre = Path(ficha.archivo.ruta).name
        for candidatas in _por_grupo(todas[ficha.archivo.id]):
            for i, fuente in enumerate(elegir(candidatas)):
                papel = "la que más cubre" if not i else "cubre lo que a las demás les falta"
                inicio = fuente.tramos[0].inicio
                fuente.ficha.usos.append(Uso(ficha.archivo.id, ficha.grupo, nombre, inicio, papel))


def cubrir(
    almacen: Almacen, propios: Sequence[Ficha], fichas: Sequence[Ficha]
) -> dict[int, Cobertura]:
    """La cobertura de los compilados `propios`. `fichas` son todas las del dataset."""
    todas = _reunir_fuentes(almacen, propios, fichas)
    coberturas = {
        f.archivo.id: _cubrir(almacen, f, todas[f.archivo.id]) for f in propios
    }
    _buscar_en_otros(almacen, coberturas, fichas)
    return coberturas


def enfrentar(ficha: Ficha, fuente: Ficha) -> tuple[list[dict], list[dict]]:
    """Resolución, fps y bitrate de los dos, con el color de cuál tiene más.

    Del compilado no se mide el detalle real, así que se dice que es solo lo que declara. Con una imagen
    solo se puede comparar la resolución.
    """
    m, o = ficha.archivo.metadatos, fuente.archivo.metadatos
    pares = {
        "resolucion": (m.ancho * m.alto, o.ancho * o.alto), "fps": (round(m.fps), round(o.fps)),
        "bitrate": (round(bitrate_de(ficha), -5), round(bitrate_de(fuente), -5)),
    }
    if fuente.archivo.tipo == IMAGEN:
        pares = {"resolucion": pares["resolucion"]}
    lados = []
    for lado, x in enumerate((ficha, fuente)):
        n, duracion = x.archivo.id, max(x.archivo.metadatos.duracion, 0.1)
        cifras = comparar([x], [Pista(n, [Tramo(0.0, duracion, 0.0, duracion)])])[n]
        suyas = []
        for c in cifras:
            if c.clave not in pares:
                continue
            propio, ajeno = pares[c.clave][lado], pares[c.clave][1 - lado]
            marca = None if propio == ajeno else MAYOR if propio > ajeno else MENOR
            otro = "el compilado" if lado else "la fuente"
            nota = f"{'más' if marca == MAYOR else 'menos'} que {otro}"
            if not lado and marca == MAYOR:
                nota += "; es lo que declara, no se ha medido si el detalle es real"
            suyas.append({"clave": c.clave, "nombre": c.nombre, "texto": c.texto, "marca": marca,
                          "nota": nota if marca else ""})
        lados.append(suyas)
    return lados[0], lados[1]


def _reunir_fuentes(
    almacen: Almacen, propios: Iterable[Ficha], fichas: Iterable[Ficha]
) -> dict[int, list[Fuente]]:
    """Los archivos presentes que comparten algo con cada compilado, estén marcados o no."""
    normales = {
        f.archivo.id: f for f in fichas
        if f.presente and f.grupo != COMPILADOS
    }
    duraciones = {f.archivo.id: f.archivo.metadatos.duracion for f in propios}
    fuentes: dict[int, list[Fuente]] = {n: [] for n in duraciones}
    for relacion in almacen.relaciones_de_compilados():
        for r in (relacion, relacion.invertida()):
            ficha = normales.get(r.b)
            if r.a not in duraciones or ficha is None:
                continue
            largo = {r.a: duraciones[r.a], r.b: ficha.archivo.metadatos.duracion}
            es_imagen = ficha.archivo.tipo == IMAGEN
            tramos = [
                Tramo(s.b0, s.b1, s.a0, s.a1) for s in con_segmentos(r, largo).segmentos
                if s.a1 > s.a0 and (es_imagen or s.b1 > s.b0)
            ]
            if tramos:
                fuentes[r.a].append(Fuente(ficha, sorted(tramos, key=lambda x: x.inicio), r.espejo))
    return fuentes


def _por_grupo(fuentes: Iterable[Fuente]) -> list[list[Fuente]]:
    """En los grupos fijos se juntan archivos sin relación: ahí cada uno va por su cuenta."""
    grupos: dict[tuple[int, int], list[Fuente]] = defaultdict(list)
    for f in fuentes:
        grupos[f.ficha.grupo, 0 if f.ficha.grupo > 0 else f.ficha.archivo.id].append(f)
    return list(grupos.values())


def _cubrir(almacen: Almacen, ficha: Ficha, candidatas: Sequence[Fuente]) -> Cobertura:
    # Lo marcado para descartar está a punto de irse: no cubre nada.
    firmes = [f for f in candidatas if not f.ficha.descartado]
    fuentes = [f for grupo in _por_grupo(firmes) for f in elegir(grupo)]
    fuentes.sort(key=lambda f: (f.tramos[0].inicio, -f.segundos))
    duracion = ficha.archivo.metadatos.duracion
    return Cobertura(ficha, fuentes, _seccionar(almacen, ficha.archivo.contenido, duracion, fuentes))


def _seccionar(
    almacen: Almacen, contenido: str, duracion: float, fuentes: Sequence[Fuente]
) -> list[Seccion]:
    """Parte el compilado de principio a fin. Donde coinciden dos fuentes va la del tramo más largo."""
    tramos = [(x, f.ficha.archivo.id) for f in fuentes for x in f.tramos]
    cortes = sorted({0.0, duracion} | {
        min(max(t, 0.0), duracion) for x, _ in tramos for t in (x.inicio, x.fin)
    })
    trozos: list[tuple[float, float, Tramo | None, int | None]] = []
    for inicio, fin in pairwise(cortes):
        centro = (inicio + fin) / 2
        encima = [(x, n) for x, n in tramos if x.inicio <= centro <= x.fin]
        tramo, n = max(encima, key=lambda e: e[0].fin - e[0].inicio, default=(None, None))
        if trozos and trozos[-1][2] is tramo:
            trozos[-1] = (trozos[-1][0], fin, tramo, n)
        else:
            trozos.append((inicio, fin, tramo, n))
    secciones: list[Seccion] = []
    pendiente = 0.0
    for inicio, fin, tramo, n in trozos:
        if tramo is not None:
            secciones.append(Seccion(inicio - pendiente, fin, CUBIERTA, n))
            pendiente = 0.0
        elif fin - inicio >= JUNTA_S:
            secciones += _partir_hueco(almacen, contenido, inicio, fin)
        elif secciones:
            secciones[-1].fin = fin
        else:
            pendiente = fin - inicio
    if not secciones:
        # Más corto que una junta: no hay prueba de que esté en otro sitio.
        return [Seccion(0.0, duracion, HUECO)]
    return secciones


_imagenes: dict[str, tuple[float, np.ndarray] | None] = {}


def _partir_hueco(almacen: Almacen, contenido: str, inicio: float, fin: float) -> list[Seccion]:
    """Aparta los fundidos y las pantallas de un solo color: que nadie los tenga no importa."""
    if contenido not in _imagenes:
        firma = almacen.firma(contenido)
        _imagenes[contenido] = (firma.fps, firma.utiles) if firma and firma.fps else None
    guardada = _imagenes[contenido]
    if guardada is None:
        return [Seccion(inicio, fin, HUECO)]
    fps, utiles = guardada
    muestras = utiles[int(inicio * fps) : int(np.ceil(fin * fps))]
    bordes = np.flatnonzero(np.diff(muestras.astype(np.int8))) + 1
    partes: list[Seccion] = []
    for a, b in pairwise([0, *bordes.tolist(), len(muestras)]):
        clase = VACIA if not muestras[a] and (b - a) / fps >= JUNTA_S else HUECO
        if partes and partes[-1].clase == clase:
            partes[-1].fin = inicio + b / fps
        else:
            partes.append(Seccion(inicio + a / fps, inicio + b / fps, clase))
    for parte in partes:
        if parte.clase == HUECO and parte.fin - parte.inicio < JUNTA_S:
            parte.clase = VACIA
    unidas = partes[:1]
    for parte in partes[1:]:
        if parte.clase == unidas[-1].clase:
            unidas[-1].fin = parte.fin
        else:
            unidas.append(parte)
    if not unidas:
        return [Seccion(inicio, fin, HUECO)]
    unidas[0].inicio, unidas[-1].fin = inicio, fin
    return unidas


def _buscar_en_otros(
    almacen: Almacen, coberturas: dict[int, Cobertura], fichas: Iterable[Ficha]
) -> None:
    """Un hueco puede salir también en otro compilado: sirve de pista para dar con el original."""
    compilados = {f.archivo.id: f for f in fichas if f.grupo == COMPILADOS and f.presente}
    for relacion in almacen.relaciones_de_compilados():
        for r in (relacion, relacion.invertida()):
            if r.a not in coberturas or r.b not in compilados:
                continue
            for s in coberturas[r.a].secciones:
                comun = sum(max(0.0, min(s.fin, x.a1) - max(s.inicio, x.a0)) for x in r.segmentos)
                if s.clase == HUECO and comun >= JUNTA_S:
                    s.otros.append(compilados[r.b].archivo.ruta)
