"""Búsqueda puntual de copias de un archivo, esté o no dentro del dataset."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from tamiz.agrupacion import es_debil
from tamiz.alineacion import IDENTICO, relacionar
from tamiz.almacen import Almacen
from tamiz.candidatos import buscar
from tamiz.configuracion import Configuracion
from tamiz.errores import ErrorTamiz
from tamiz.indexado import firmar, huella_de_contenido, receta
from tamiz.medios import detectar_tipo


@dataclass
class Parecido:
    ruta: str
    tipo: str
    cobertura_propia: float
    cobertura_ajena: float
    dudoso: bool = False


def similares(almacen: Almacen, configuracion: Configuracion, ruta: Path) -> list[Parecido]:
    if not ruta.is_file():
        raise ErrorTamiz(f"No existe {ruta}")
    tipo = detectar_tipo(ruta)
    if tipo is None:
        raise ErrorTamiz(f"{ruta} no es una imagen ni un video reconocible")
    contenido = huella_de_contenido(ruta)
    guardadas = almacen.firmas(receta(configuracion.extraccion))
    propia = guardadas.get(contenido) or firmar(ruta, tipo, configuracion.extraccion)[0]
    absoluta = ruta.resolve()
    resultado, archivos = [], []
    for archivo in almacen.archivos():
        if almacen.ruta_absoluta(archivo) == absoluta or archivo.error:
            continue
        if archivo.contenido == contenido:
            resultado.append(Parecido(archivo.ruta, IDENTICO, 1.0, 1.0))
        elif archivo.contenido in guardadas:
            archivos.append(archivo)
    firmas = [propia, *(guardadas[a.contenido] for a in archivos)]
    tipos = [tipo, *(a.tipo for a in archivos)]
    for c in buscar(firmas, tipos, configuracion.busqueda):
        if c.a != 0:
            continue
        r = relacionar(0, c.b, propia, firmas[c.b], c.combinaciones, configuracion.alineacion)
        if r is not None:
            parecido = Parecido(archivos[c.b - 1].ruta, r.tipo, r.cobertura_a, r.cobertura_b)
            parecido.dudoso = es_debil(r, configuracion.alineacion)
            resultado.append(parecido)
    return sorted(resultado, key=lambda p: (p.dudoso, -(p.cobertura_propia + p.cobertura_ajena)))
