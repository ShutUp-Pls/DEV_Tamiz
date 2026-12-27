"""Con cuál de los dos se quedaría Tamiz: con la parte del compilado o con el video que la cubre.

Es la misma regla que entre copias (`decision`), aplicada solo a los segundos que comparten. Da una
razón y nada más: no marca ni descarta.
"""

from __future__ import annotations

from dataclasses import dataclass

from tamiz.almacen import Almacen
from tamiz.analisis import medir_par
from tamiz.calidad import Medicion, parte_de_grano
from tamiz.comparativa import FPS_EQUIVALENTES, VENTAJA_CLARA, texto_mp, texto_pct
from tamiz.configuracion import Configuracion
from tamiz.errores import ErrorMedio, ErrorOperacion
from tamiz.pistas import con_segmentos

COMPILADO, FUENTE = "compilado", "fuente"
ROTULOS_VISIBLES = 0.01
GRANO_VISIBLE = 0.1
DIFERENCIA_DE_ENCUADRE = 0.95


@dataclass
class Cotejo:
    gana: str | None
    """`compilado`, `fuente` o, si no se han podido comparar, ninguno."""
    razon: str


def cotejar(almacen: Almacen, ajustes: Configuracion, compilado: int, fuente: int) -> Cotejo:
    pares = [r if r.a == compilado else r.invertida() for r in almacen.relaciones(compilado)]
    relacion = next((r for r in pares if r.b == fuente), None)
    archivos = [almacen.archivo(n) for n in (compilado, fuente)]
    if relacion is None or None in archivos:
        raise ErrorOperacion("Ese video no comparte nada con el compilado.")
    relacion = con_segmentos(relacion, {a.id: a.metadatos.duracion for a in archivos})
    # Por contenido y no por número, que se reutiliza al rehacer el índice.
    clave = (*(a.contenido for a in archivos), repr(relacion.segmentos))
    if clave not in _hechos:
        try:
            _hechos[clave] = juzgar(*medir_par(almacen, ajustes, relacion), ajustes)
        except ErrorMedio as error:
            return Cotejo(None, f"No se han podido comparar: {error}.")
    return _hechos[clave]


_hechos: dict[tuple[str, ...], Cotejo] = {}


def juzgar(
    del_compilado: Medicion, de_la_fuente: Medicion, encajan: bool, ajustes: Configuracion
) -> Cotejo:
    """La fuente basta si no pierde ni encuadre ni calidad. Si no, vale más el compilado."""
    c, f, limites = del_compilado, de_la_fuente, ajustes.decision
    basta = (
        f.encuadre >= limites.encuadre_minimo * c.encuadre
        and f.puntaje >= c.puntaje - limites.tolerancia_calidad
    )
    ganador, perdedor = (f, c) if basta else (c, f)
    nombre, del_otro = ("la fuente", "del compilado") if basta else ("el compilado", "de la fuente")
    una, otra = f"{ganador.puntaje:.2f}", f"{perdedor.puntaje:.2f}"
    notas = f"nota {una} frente a {otra}"
    a_favor, en_contra = _ventajas(ganador, perdedor), _ventajas(perdedor, ganador)
    if basta and una == otra:
        razon = f"Se quedaría con {nombre}: valen lo mismo (nota {una}) y ya está suelta"
    elif basta and f.puntaje < c.puntaje:
        razon = f"Se quedaría con {nombre}: casi iguala al compilado ({notas}) y ya está suelta"
    else:
        razon = f"Se quedaría con {nombre} ({notas})"
    if a_favor:
        razon += f": {', '.join(a_favor)}" if ": " not in razon else f"; {', '.join(a_favor)}"
    if en_contra:
        razon += f". A favor {del_otro}: {', '.join(en_contra)}"
    if not encajan:
        razon += ". No se han podido superponer las dos imágenes: rótulos y encuadre van sin comparar"
    return Cotejo(FUENTE if basta else COMPILADO, razon + ".")


def _ventajas(uno: Medicion, otro: Medicion) -> list[str]:
    ventajas = []
    if uno.pixeles_efectivos > VENTAJA_CLARA * otro.pixeles_efectivos:
        cuanto = f"{texto_mp(uno.pixeles_efectivos)} frente a {texto_mp(otro.pixeles_efectivos)}"
        ventajas.append(f"más detalle real ({cuanto})")
    if otro.superposicion - uno.superposicion > ROTULOS_VISIBLES:
        ventajas.append(f"menos rótulos o bandas encima ({texto_pct(otro.superposicion)} en el otro)")
    de_uno, del_otro = (x.nota.grano if x.nota else 0.0 for x in (uno, otro))
    if parte_de_grano(del_otro) - parte_de_grano(de_uno) > GRANO_VISIBLE:
        ventajas.append("menos grano")
    if otro.relleno and not uno.relleno:
        ventajas.append("sin fondo de relleno")
    if otro.encuadre < DIFERENCIA_DE_ENCUADRE * uno.encuadre:
        ventajas.append(f"más encuadre (el otro muestra el {texto_pct(otro.encuadre / uno.encuadre)})")
    if 0 < otro.fps < FPS_EQUIVALENTES * uno.fps:
        ventajas.append(f"más fluido ({uno.fps:.0f} fps distintos frente a {otro.fps:.0f})")
    return ventajas
