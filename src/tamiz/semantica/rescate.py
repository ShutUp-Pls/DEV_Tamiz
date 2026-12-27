"""Recupera copias que las huellas no ven: recortes extremos, collages, marcos.

La red solo propone. Una pareja entra si la geometría encuentra la zona común y, al
volver a calcular las huellas dentro de ella, las dos líneas de tiempo se alinean.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

import numpy as np
import torch
from tqdm import tqdm

from tamiz import registro
from tamiz.alineacion import DUPLICADO, Relacion, relacionar
from tamiz.errores import ErrorMedio
from tamiz.geometria import Encaje, encajar, parecido, zona_comun
from tamiz.huellas import COMPLETO, Caja, Firma, componer, firma_de_zona
from tamiz.medios import IMAGEN, VIDEO, miniaturas_video
from tamiz.semantica.incrustador import (
    cargar_red_de_copia,
    dispositivo,
    incrustar_archivos,
    instantes_de,
)

if TYPE_CHECKING:
    from tamiz.analisis import Analizador

INTENTOS_POR_PAREJA = 3
LADO_MINIMO = 0.2
_log = registro.obtener("rescate")

Coincidencia = tuple[float, int, int]


def rescatar(
    analizador: Analizador, encontradas: Sequence[Relacion],
    avisar: Callable[[str, int, int], None] = lambda *_: None,
) -> list[Relacion]:
    ajustes = analizador.configuracion.semantica
    avisar("Cargando la red", 0, 0)
    vectores = incrustar_archivos(
        analizador.almacen, analizador.archivos, cargar_red_de_copia(ajustes), "sscd", ajustes,
        lambda van, total: avisar("Mirando los fotogramas", van, total),
    )
    conocidas = {(r.a, r.b) for r in encontradas}
    parejas = {
        par: puntos for par, puntos in _emparejar(analizador, vectores, ajustes.similitud_copia).items()
        if par not in conocidas
    }
    if not parejas:
        return []
    with ThreadPoolExecutor(8) as hilos:
        intentos = hilos.map(lambda p: _confirmar(analizador, *p), parejas.items())
        rescatadas = []
        for van, r in enumerate(tqdm(intentos, total=len(parejas), desc="Rescatando"), 1):
            avisar("Confirmando las parejas", van, len(parejas))
            rescatadas += [r] if r else []
    _log.info("SSCD propuso %d parejas nuevas; %d confirmadas.", len(parejas), len(rescatadas))
    return rescatadas


def _emparejar(
    analizador: Analizador, vectores: dict[str, np.ndarray], minimo: float
) -> dict[tuple[int, int], list[Coincidencia]]:
    """Por cada pareja de archivos del mismo tipo, sus fotogramas más parecidos."""
    archivos = analizador.archivos
    presentes = [n for n, a in enumerate(archivos) if a.contenido in vectores]
    parejas: dict[tuple[int, int], list[Coincidencia]] = {}
    for tipo in (IMAGEN, VIDEO):
        numeros = [n for n in presentes if archivos[n].tipo == tipo]
        if len(numeros) < 2:
            continue
        matrices = [vectores[archivos[n].contenido] for n in numeros]
        duenos = np.repeat(numeros, [len(m) for m in matrices])
        posiciones = np.concatenate([np.arange(len(m)) for m in matrices])
        todos = torch.from_numpy(np.concatenate(matrices)).to(dispositivo())
        for inicio in range(0, len(todos), 2048):
            similitudes = todos[inicio : inicio + 2048] @ todos.T
            filas, columnas = torch.nonzero(similitudes >= minimo, as_tuple=True)
            valores = similitudes[filas, columnas].cpu().numpy()
            x, y = filas.cpu().numpy() + inicio, columnas.cpu().numpy()
            for i in np.flatnonzero(duenos[x] < duenos[y]):
                par = (int(duenos[x[i]]), int(duenos[y[i]]))
                punto = (float(valores[i]), int(posiciones[x[i]]), int(posiciones[y[i]]))
                parejas.setdefault(par, []).append(punto)
    return {p: sorted(c, reverse=True)[:INTENTOS_POR_PAREJA] for p, c in parejas.items()}


def _confirmar(
    analizador: Analizador, par: tuple[int, int], puntos: list[Coincidencia]
) -> Relacion | None:
    a, b = par
    cantidad = analizador.configuracion.semantica.fotogramas
    ajustes = analizador.configuracion.geometria
    es_video = analizador.archivos[a].tipo == VIDEO
    tiempos_a = instantes_de(analizador.archivos[a], cantidad)
    tiempos_b = instantes_de(analizador.archivos[b], cantidad)
    for _, i, j in puntos:
        try:
            imagen_a = analizador.tomas(a, [tiempos_a[i]])[0].imagen
            imagen_b = analizador.tomas(b, [tiempos_b[j]])[0].imagen
            for espejo in (False, True):
                encaje = encajar(imagen_a, imagen_b, espejo, ajustes)
                if encaje is None:
                    continue
                if es_video:
                    return _alinear_en_zona(analizador, a, b, encaje, espejo)
                if parecido(imagen_a, imagen_b, encaje, espejo) >= ajustes.parecido_minimo:
                    return Relacion(a, b, DUPLICADO, 1.0, 1.0, 0.0, espejo, recorte=True)
        except ErrorMedio as error:
            _log.debug("Pareja ilegible: %s", error)
    return None


def _alinear_en_zona(
    analizador: Analizador, a: int, b: int, encaje: Encaje, espejo: bool
) -> Relacion | None:
    zona_a = _a_caja(zona_comun(encaje.matriz, en_a=True))
    zona_b = _a_caja(zona_comun(encaje.matriz, en_a=False))
    if zona_a is None or zona_b is None:
        return None
    if espejo:
        # La matriz parte de A ya reflejada; las huellas se calculan sobre A sin reflejar.
        zona_a = (1 - zona_a[2], zona_a[1], 1 - zona_a[0], zona_a[3])
    relacion = relacionar(
        a, b, _firma_en(analizador, a, zona_a), _firma_en(analizador, b, zona_b),
        [(COMPLETO, COMPLETO, espejo)], analizador.configuracion.alineacion,
    )
    if relacion:
        relacion.recorte = True  # obliga a comprobarla fotograma a fotograma antes de unir
    return relacion


def _a_caja(poligono: np.ndarray) -> Caja | None:
    (x0, y0), (x1, y1) = poligono.min(axis=0).tolist(), poligono.max(axis=0).tolist()
    return (x0, y0, x1, y1) if min(x1 - x0, y1 - y0) >= LADO_MINIMO else None


def _firma_en(analizador: Analizador, numero: int, zona: Caja) -> Firma:
    extraccion = analizador.configuracion.extraccion
    fotogramas, fps, _ = miniaturas_video(
        analizador.ruta(numero), extraccion.fps, extraccion.max_muestras, extraccion.hwaccel
    )
    return firma_de_zona(fotogramas, fps, componer(analizador.firmas[numero].caja, zona))
