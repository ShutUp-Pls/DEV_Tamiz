"""Interfaz de línea de órdenes."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from tamiz import __version__, configuracion, disco, grupos, registro
from tamiz.almacen import Almacen, Ficha
from tamiz.configuracion import DIRECTORIO_TRABAJO, Configuracion
from tamiz.decision import CONSERVAR, DESCARTAR
from tamiz.errores import ErrorTamiz
from tamiz.medios import comprobar_ffmpeg

_log = registro.obtener("cli")


def _abrir(argumentos: argparse.Namespace, crear: bool = False) -> tuple[Almacen, Configuracion]:
    raiz: Path = argumentos.dataset
    if not raiz.is_dir():
        raise ErrorTamiz(f"No existe el directorio {raiz}")
    if not crear and not (raiz / DIRECTORIO_TRABAJO / "indice.db").is_file():
        raise ErrorTamiz(f"{raiz} no está analizado. Ejecuta antes: tamiz analizar {raiz}")
    almacen = Almacen(raiz)
    registro.configurar(almacen.directorio, argumentos.detallado)
    disco.reconciliar(almacen)
    return almacen, configuracion.cargar(raiz, argumentos.config)


def _mb(octetos: float) -> str:
    return f"{octetos / 1e6:,.1f} MB"


def _describir(ficha: Ficha, en_espera: bool = False) -> str:
    m = ficha.archivo.metadatos
    datos = f"{m.ancho}x{m.alto}"
    if m.duracion:
        datos += f", {m.duracion:.1f} s"
    marca = "★" if ficha.conviene and not en_espera else " "
    estado = " [descartado por ti]" if ficha.descartado else ""
    nota = f", nota {ficha.medicion.puntaje:.2f}" if ficha.medicion.puntaje else ""
    return (
        f"  {marca} {ficha.archivo.ruta}{estado}  "
        f"({datos}, {_mb(ficha.archivo.tamano)}{nota})" + ("" if en_espera else f": {ficha.razon}")
    )


def orden_analizar(argumentos: argparse.Namespace) -> None:
    from tamiz.analisis import Analizador
    from tamiz.indexado import indexar

    comprobar_ffmpeg()
    almacen, ajustes = _abrir(argumentos, crear=True)
    if argumentos.neuronal:
        from tamiz.semantica import comprobar_torch

        comprobar_torch()
    indexado = indexar(almacen, ajustes.extraccion)
    _log.info(
        "Indexados %d nuevos, %d sin cambios, %d desaparecidos, %d con error.",
        indexado.nuevos, indexado.sin_cambios, indexado.desaparecidos, len(indexado.errores),
    )
    for ruta, motivo in indexado.errores[:20]:
        _log.warning("  %s: %s", ruta, motivo)
    resumen = Analizador(almacen, ajustes).ejecutar(argumentos.neuronal)
    _log.info(
        "%d archivos, %d grupos con copias, %d compilados. Sugerencia: conservar %d y descartar %d.",
        resumen.archivos, resumen.grupos, resumen.compilaciones,
        resumen.estados[CONSERVAR], resumen.estados[DESCARTAR],
    )
    ahorro = sum(f.archivo.tamano for g in grupos.todos(almacen).values() for f in g.sobrantes)
    _log.info("Espacio recuperable: %s. No se ha tocado ningún archivo: decides tú.", _mb(ahorro))
    _log.info("Siguiente paso: tamiz revisar %s", argumentos.dataset)


def orden_informe(argumentos: argparse.Namespace) -> None:
    almacen, _ = _abrir(argumentos)
    for grupo in grupos.todos(almacen).values():
        cuantos = len(grupo.fichas)
        if not cuantos:
            continue
        if grupo.en_espera and not argumentos.todos:
            sys.stdout.write(f"\n{grupo.nombre}: {cuantos}. Con --todos se ven uno a uno.\n")
            continue
        sys.stdout.write(f"\n{grupo.nombre} ({cuantos} {'archivo' if cuantos == 1 else 'archivos'})\n")
        for ficha in grupo.fichas:
            sys.stdout.write(_describir(ficha, grupo.en_espera) + "\n")


def orden_similares(argumentos: argparse.Namespace) -> None:
    from tamiz.consulta import similares

    almacen, ajustes = _abrir(argumentos)
    parecidos = similares(almacen, ajustes, argumentos.archivo)
    if not parecidos:
        sys.stdout.write("Sin coincidencias.\n")
    for p in parecidos:
        nota = " (por confirmar)" if p.dudoso else ""
        sys.stdout.write(
            f"{p.ruta}\t{p.tipo}{nota}\tcubre el {100 * p.cobertura_propia:.0f} % del archivo; "
            f"el archivo cubre su {100 * p.cobertura_ajena:.0f} %\n"
        )


def orden_revisar(argumentos: argparse.Namespace) -> None:
    from tamiz.web.servidor import servir

    comprobar_ffmpeg()
    # Sin analizar también se abre: el circuito de la revisión lleva paso a paso hasta ella.
    almacen, ajustes = _abrir(argumentos, crear=True)
    servir(
        almacen, argumentos.puerto, ajustes,
        lambda: configuracion.cargar(argumentos.dataset, argumentos.config),
    )


def orden_aplicar(argumentos: argparse.Namespace) -> None:
    from tamiz import operaciones

    almacen, _ = _abrir(argumentos)
    if not argumentos.confirmar:
        fichas = operaciones.por_descartar(almacen)
        for ficha in fichas:
            sys.stdout.write(_describir(ficha) + "\n")
        total = _mb(sum(f.archivo.tamano for f in fichas))
        _log.info("Simulación: %d archivos (%s) irían a cuarentena.", len(fichas), total)
        _log.info("Repite con --confirmar para moverlos.")
        return
    lote, cantidad = operaciones.aplicar(almacen)
    if not cantidad:
        _log.info("No has descartado nada. Se hace con: tamiz revisar %s", argumentos.dataset)
        return
    _log.info(
        "%d archivos en %s. Se deshace con: tamiz deshacer %s",
        cantidad, almacen.directorio / operaciones.CUARENTENA / lote, argumentos.dataset,
    )


def orden_deshacer(argumentos: argparse.Namespace) -> None:
    from tamiz import operaciones

    almacen, _ = _abrir(argumentos)
    lote, cantidad = operaciones.deshacer(almacen, argumentos.lote)
    _log.info("Lote %s deshecho: %d archivos devueltos a su sitio.", lote, cantidad)


def orden_exportar(argumentos: argparse.Namespace) -> None:
    from tamiz.exportacion import exportar

    almacen, _ = _abrir(argumentos)
    cuentas = exportar(almacen, argumentos.salida, argumentos.particion, argumentos.enlazar)
    detalle = ", ".join(f"{k}: {v}" for k, v in cuentas.items())
    _log.info("Manifiesto escrito en %s (%s).", argumentos.salida, detalle)


def orden_atraer(argumentos: argparse.Namespace) -> None:
    from tamiz.semantica.atraer import atraer

    almacen, ajustes = _abrir(argumentos)
    for parecido, ruta in atraer(
        almacen, ajustes.semantica, argumentos.ejemplos, argumentos.texto, argumentos.maximo,
        argumentos.umbral,
    ):
        sys.stdout.write(f"{parecido:.3f}\t{ruta}\n")


def orden_clasificar(argumentos: argparse.Namespace) -> None:
    from tamiz.semantica.reglas import clasificar

    almacen, ajustes = _abrir(argumentos)
    for ruta, etiqueta in clasificar(almacen, ajustes.semantica, argumentos.reglas):
        sys.stdout.write(f"{etiqueta or '-'}\t{ruta}\n")


def _particion(texto: str) -> tuple[float, ...]:
    try:
        partes = tuple(float(x) for x in texto.split(","))
    except ValueError as error:
        raise argparse.ArgumentTypeError("usa números separados por comas") from error
    if not 1 <= len(partes) <= 3 or min(partes) < 0 or abs(sum(partes) - 1) > 1e-6:
        raise argparse.ArgumentTypeError("deben ser de una a tres fracciones que sumen 1")
    return partes


def construir_analizador() -> argparse.ArgumentParser:
    comunes = argparse.ArgumentParser(add_help=False)
    comunes.add_argument("dataset", type=Path, help="directorio del dataset")
    comunes.add_argument("--config", type=Path, help="TOML alternativo a <dataset>/tamiz.toml")
    comunes.add_argument("-d", "--detallado", action="store_true", help="mensajes de depuración")
    principal = argparse.ArgumentParser(prog="tamiz", description="Sanea datasets multimedia.")
    principal.add_argument("--version", action="version", version=__version__)
    ordenes = principal.add_subparsers(dest="orden", required=True)

    def nueva(nombre: str, ayuda: str, funcion) -> argparse.ArgumentParser:
        orden = ordenes.add_parser(nombre, help=ayuda, description=ayuda, parents=[comunes])
        orden.set_defaults(funcion=funcion)
        return orden

    o = nueva("analizar", "Indexa, agrupa y sugiere qué conservar. No mueve nada.", orden_analizar)
    o.add_argument("--neuronal", action="store_true", help="añade rescate con SSCD (extra 'ia')")
    o = nueva("informe", "Muestra los grupos y lo que se sugiere (★ conservar).", orden_informe)
    o.add_argument("--todos", action="store_true", help="incluye los que están en espera, sin grupo")
    o = nueva("revisar", "Abre la revisión en el navegador, esté o no analizado.", orden_revisar)
    o.add_argument("--puerto", type=int, default=8051)
    o = nueva("aplicar", "Mueve a cuarentena lo que descartaste en todos los grupos.", orden_aplicar)
    o.add_argument("--confirmar", action="store_true", help="sin esto solo simula")
    o = nueva("deshacer", "Devuelve un lote de la cuarentena a su sitio.", orden_deshacer)
    o.add_argument("lote", nargs="?", help="por defecto, el último")
    o = nueva("similares", "Busca en el dataset copias de un archivo.", orden_similares)
    o.add_argument("archivo", type=Path)
    o = nueva("exportar", "Escribe el manifiesto del dataset limpio.", orden_exportar)
    o.add_argument("salida", type=Path)
    o.add_argument(
        "--particion", type=_particion, default=(1.0,),
        help="fracciones entrenamiento,validación,prueba (p. ej. 0.9,0.05,0.05)",
    )
    o.add_argument("--enlazar", type=Path, help="crea además un árbol de enlaces simbólicos aquí")
    o = nueva("atraer", "Busca por significado: ejemplos o texto (extra 'ia').", orden_atraer)
    grupo = o.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--ejemplos", type=Path, help="carpeta con ejemplos")
    grupo.add_argument("--texto", help="descripción, mejor en inglés")
    o.add_argument("--maximo", type=int, default=50)
    o.add_argument("--umbral", type=float, help="por defecto, el que cumplen los ejemplos")
    o = nueva("clasificar", "Etiqueta con reglas en cascada (extra 'ia').", orden_clasificar)
    o.add_argument("reglas", type=Path, help="archivo TOML de reglas")
    return principal


def principal(argumentos: Sequence[str] | None = None) -> int:
    opciones = construir_analizador().parse_args(argumentos)
    registro.configurar(detallado=opciones.detallado)
    try:
        opciones.funcion(opciones)
    except ErrorTamiz as error:
        _log.error("Error: %s", error)
        return 1
    except KeyboardInterrupt:
        _log.error("Cancelado. Lo ya indexado queda guardado.")
        return 130
    except BrokenPipeError:
        return 0
    return 0
