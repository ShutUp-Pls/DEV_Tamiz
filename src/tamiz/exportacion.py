"""Manifiesto del dataset limpio, listo para entrenar."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from tamiz import compilados
from tamiz.almacen import Almacen, Ficha
from tamiz.decision import CONSERVAR, DESCARTAR
from tamiz.errores import ErrorOperacion

NOMBRES = ("entrenamiento", "validacion", "prueba")


def asignar_particion(clave: str, fracciones: tuple[float, ...]) -> str:
    """Reparto estable: depende del contenido, no del orden ni del azar."""
    posicion = int.from_bytes(hashlib.blake2b(clave.encode(), digest_size=8).digest()) / 2**64
    acumulado = 0.0
    for nombre, fraccion in zip(NOMBRES, fracciones, strict=False):
        acumulado += fraccion
        if posicion < acumulado:
            return nombre
    return NOMBRES[len(fracciones) - 1]


def _familias(almacen: Almacen, fichas: list[Ficha]) -> dict[int, str]:
    """Clave común para todo lo que comparte algún contenido, aunque sea de otro grupo.

    Si una compilación cae en validación y sus fuentes en entrenamiento, la métrica
    de validación miente.
    """
    padre = {f.archivo.id: f.archivo.id for f in fichas}

    def raiz(x: int) -> int:
        while padre[x] != x:
            padre[x] = padre[padre[x]]
            x = padre[x]
        return x

    primero: dict[int, int] = {}
    for f in fichas:
        # Los grupos que existen siempre reúnen archivos sin nada en común.
        if f.grupo > 0:
            padre[raiz(f.archivo.id)] = raiz(primero.setdefault(f.grupo, f.archivo.id))
    for r in almacen.relaciones():
        if r.a in padre and r.b in padre:
            padre[raiz(r.a)] = raiz(r.b)
    contenidos: dict[int, str] = {}
    for f in fichas:
        r = raiz(f.archivo.id)
        contenidos[r] = min(contenidos.get(r, f.archivo.contenido), f.archivo.contenido)
    return {f.archivo.id: contenidos[raiz(f.archivo.id)] for f in fichas}


def exportar(
    almacen: Almacen, salida: Path, fracciones: tuple[float, ...], enlaces: Path | None = None
) -> Counter[str]:
    fichas = almacen.fichas()
    compilados.completar(almacen, fichas)
    familias = _familias(almacen, fichas)
    cuentas: Counter[str] = Counter()
    salida.parent.mkdir(parents=True, exist_ok=True)
    with salida.open("w", encoding="utf-8") as archivo:
        for ficha in fichas:
            ruta = almacen.ruta_absoluta(ficha.archivo)
            if ficha.descartado or not ficha.presente:
                continue
            familia = familias[ficha.archivo.id]
            particion = asignar_particion(familia, fracciones)
            cuentas[particion] += 1
            m = ficha.archivo.metadatos
            fila = {
                "ruta": ficha.archivo.ruta, "tipo": ficha.archivo.tipo, "particion": particion,
                "familia": familia, "sugerencia": CONSERVAR if ficha.conviene else DESCARTAR,
                "ancho": m.ancho, "alto": m.alto,
                "duracion": round(m.duracion, 3), "fps": round(m.fps, 3),
                "contenido": ficha.archivo.contenido,
            }
            archivo.write(json.dumps(fila, ensure_ascii=False) + "\n")
            if enlaces:
                _enlazar(ruta, enlaces / particion / ficha.archivo.ruta)
    return cuentas


def _enlazar(ruta: Path, destino: Path) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    if destino.is_symlink() and destino.readlink() == ruta:
        return
    if destino.exists() or destino.is_symlink():
        raise ErrorOperacion(f"{destino} ya existe y no es un enlace de Tamiz")
    destino.symlink_to(ruta)
