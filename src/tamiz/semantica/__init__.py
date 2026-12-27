"""Funciones opcionales con redes neuronales. El resto de Tamiz no depende de ellas."""

from __future__ import annotations

from importlib.util import find_spec

from tamiz.errores import ErrorDependencia


def faltan_para_ia() -> list[str]:
    return [paquete for paquete in ("torch", "transformers") if find_spec(paquete) is None]


def comprobar_torch() -> None:
    faltan = faltan_para_ia()
    if faltan:
        raise ErrorDependencia(f"Falta {' y '.join(faltan)}. Instala el extra: tamiz[ia]")
