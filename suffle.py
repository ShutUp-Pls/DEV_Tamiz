#!/usr/bin/env python3
"""Desordena un directorio renombrando sus archivos con nombres aleatorios."""

import argparse
import os
import random
import secrets
import sys
from pathlib import Path

BYTES_NOMBRE = 8  # 8 bytes = 16 caracteres hexadecimales


def listar_archivos(directorio: Path) -> list[Path]:
    """Devuelve los archivos visibles del directorio, sin incluir este script."""
    script = Path(__file__).resolve()
    return [
        p
        for p in directorio.iterdir()
        if p.is_file()
        and not p.is_symlink()
        and not p.name.startswith(".")
        and p.resolve() != script
    ]


def nombre_libre(archivo: Path) -> Path:
    """Genera una ruta aleatoria que no exista, conservando la extensión."""
    while True:
        destino = archivo.with_name(secrets.token_hex(BYTES_NOMBRE) + archivo.suffix)
        if not destino.exists():
            return destino


def mezclar_mtimes(archivos: list[Path]) -> None:
    """Reparte al azar las fechas de modificación existentes entre los archivos."""
    tiempos = [(s.st_atime_ns, s.st_mtime_ns) for s in (p.stat() for p in archivos)]
    random.shuffle(tiempos)
    for archivo, tiempo in zip(archivos, tiempos):
        os.utime(archivo, ns=tiempo)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directorio", type=Path, help="directorio a desordenar")
    parser.add_argument(
        "--mtime",
        action="store_true",
        help="mezclar también las fechas de modificación entre los archivos",
    )
    args = parser.parse_args()

    if not args.directorio.is_dir():
        print(f"Error: '{args.directorio}' no es un directorio", file=sys.stderr)
        return 1

    archivos = listar_archivos(args.directorio)
    random.shuffle(archivos)

    renombrados = [archivo.rename(nombre_libre(archivo)) for archivo in archivos]

    if args.mtime:
        mezclar_mtimes(renombrados)

    print(f"{len(renombrados)} archivos renombrados en '{args.directorio}'")
    return 0


if __name__ == "__main__":
    sys.exit(main())
