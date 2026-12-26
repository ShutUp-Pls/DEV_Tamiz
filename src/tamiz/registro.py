from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

RAIZ = "tamiz"


def obtener(nombre: str) -> logging.Logger:
    return logging.getLogger(f"{RAIZ}.{nombre}")


def configurar(directorio: Path | None = None, detallado: bool = False) -> None:
    registrador = logging.getLogger(RAIZ)
    registrador.setLevel(logging.DEBUG)
    registrador.handlers.clear()
    consola = logging.StreamHandler(sys.stderr)
    consola.setLevel(logging.DEBUG if detallado else logging.INFO)
    consola.setFormatter(logging.Formatter("%(message)s"))
    registrador.addHandler(consola)
    if directorio:
        archivo = RotatingFileHandler(
            directorio / "tamiz.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8"
        )
        archivo.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        registrador.addHandler(archivo)
