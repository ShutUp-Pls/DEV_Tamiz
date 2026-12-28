"""Compara una parte de un compilado con el video o la imagen que la cubre.

Son las mismas cifras y explicaciones que entre las copias de un grupo, medidas solo en los segundos que
comparten. Dice en qué destaca cada uno y nada más.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from tamiz import explicacion
from tamiz.almacen import Almacen, Ficha
from tamiz.analisis import medir_par
from tamiz.calidad import Medicion
from tamiz.comparativa import comparar
from tamiz.configuracion import Configuracion
from tamiz.errores import ErrorMedio, ErrorOperacion
from tamiz.grupos import Grupo
from tamiz.medios import VIDEO
from tamiz.pistas import Pista, Tramo, con_segmentos

DE_CADA_ARCHIVO = ("duracion", "propio")
"""Lo que habla del archivo entero, y no de la parte que se compara."""
SIN_ENCAJAR = "No se han podido superponer las dos imágenes: los rótulos y el encuadre van sin comparar."

_hechos: dict[tuple[str, ...], tuple[Medicion, Medicion, bool]] = {}


def cotejar(almacen: Almacen, ajustes: Configuracion, compilado: int, fuente: int) -> dict:
    """Los datos de cada uno frente al otro. Si no se han podido medir, `aviso` dice por qué."""
    pares = [r if r.a == compilado else r.invertida() for r in almacen.relaciones(compilado)]
    relacion = next((r for r in pares if r.b == fuente), None)
    archivos = [almacen.archivo(n) for n in (compilado, fuente)]
    if relacion is None or None in archivos:
        raise ErrorOperacion("Ese video no comparte nada con el compilado.")
    relacion = con_segmentos(relacion, {a.id: a.metadatos.duracion for a in archivos})
    # Por contenido y no por número, que se reutiliza al rehacer el índice.
    clave = (*(a.contenido for a in archivos), repr(relacion.segmentos), repr(ajustes.calidad))
    if clave not in _hechos:
        try:
            _hechos[clave] = medir_par(almacen, ajustes, relacion)
        except ErrorMedio as error:
            return {"aviso": f"No se han podido comparar: {error}.", "compilado": None, "fuente": None}
    del_compilado, de_la_fuente, encajan = deepcopy(_hechos[clave])
    par = Grupo(0, [
        Ficha(a, 0, "", False, m) for a, m in zip(archivos, (del_compilado, de_la_fuente), strict=True)
    ])
    aviso = "" if encajan else SIN_ENCAJAR
    lados = [
        {**x, "frente": "Frente al otro, en lo que comparten", "avisos": [aviso] if aviso else []}
        for x in enfrentar(almacen, ajustes, par)
    ]
    return {"aviso": aviso, "compilado": lados[0], "fuente": lados[1]}


def enfrentar(almacen: Almacen, ajustes: Configuracion, par: Grupo) -> list[dict]:
    pistas = []
    for f in par.fichas:
        if f.archivo.tipo == VIDEO:
            duracion = max(f.archivo.metadatos.duracion, 0.1)
            pistas.append(Pista(f.archivo.id, [Tramo(0.0, duracion, 0.0, duracion)]))
    cifras = {
        n: {c.clave: vars(c) for c in suyas} for n, suyas in comparar(par.fichas, pistas).items()
    }
    return [
        _entre_dos(explicacion.contar(almacen, par, f, ajustes, cifras, sin=DE_CADA_ARCHIVO))
        for f in par.fichas
    ]


def _entre_dos(dato: Any) -> Any:
    """Los textos se escriben para un grupo, y aquí son dos."""
    if isinstance(dato, str):
        return dato.replace("la referencia del grupo", "el compilado").replace("del grupo", "de los dos")
    if isinstance(dato, dict):
        return {clave: _entre_dos(x) for clave, x in dato.items()}
    return [_entre_dos(x) for x in dato] if isinstance(dato, list) else dato
