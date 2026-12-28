"""Sugiere qué copias conservar. Quien descarta es siempre una persona.

Regla única: un archivo solo se descarta si lo que muestra sigue estando, en tiempo,
encuadre y calidad, dentro de archivos que sí se conservan.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from tamiz.alineacion import Relacion, mascara_cubierta
from tamiz.calidad import Medicion, Puesto
from tamiz.configuracion import Decision
from tamiz.huellas import Firma

CONSERVAR = "conservar"
DESCARTAR = "descartar"

SIN_CONFIRMAR = "la geometría no lo confirma"
SIN_COPIAS = "sin copias"
"""El motivo de quien está solo: no hay con qué compararlo."""

DISTANCIA_INEQUIVOCA = 3.0

MEJOR, CALIDAD, ENCUADRE, PROPIO, DUDA = "mejor", "calidad", "encuadre", "propio", "duda"
"""Las razones para conservar un archivo. Puede tener varias, y cada una lleva su símbolo."""
_CLASES = (
    ("mejor copia", MEJOR), ("la mejor nota", MEJOR), ("tiene mejor calidad", CALIDAD),
    ("muestra un encuadre", ENCUADRE), ("parece una copia", DUDA),
)
_SIN_COMPARAR = ("estaba en ", "recortado de ")
"""Llegaron al grupo sin que nadie los comparase con el resto."""

Relacionador = Callable[[int, int], Relacion | None]


@dataclass
class Miembro:
    archivo: int
    firma: Firma
    medicion: Medicion
    encaje_confirmado: bool = False


@dataclass
class Veredicto:
    archivo: int
    estado: str
    motivo: str
    representante: bool = False
    cubierto_por: list[int] = field(default_factory=list)


def desglosar_motivo(motivo: str) -> list[tuple[str, str]]:
    """Las razones de un motivo guardado, cada una con su clase. Las demás son contenido propio."""
    if motivo.startswith(_SIN_COMPARAR):
        return [(DUDA, motivo)]
    texto, en, lugar = motivo.partition(" (en ")
    razones = [
        (next((c for inicio, c in _CLASES if razon.startswith(inicio)), PROPIO), razon + en + lugar)
        for razon in texto.split("; ")
    ]
    orden = (MEJOR, CALIDAD, ENCUADRE, PROPIO, DUDA)
    return sorted(razones, key=lambda r: orden.index(r[0]))


def _segundos_utiles(firma: Firma) -> float:
    return float(firma.utiles.sum()) / firma.fps if firma.fps else 1.0


def tramos_de(relacion: Relacion, archivo: int) -> list[tuple[float, float]]:
    if relacion.a == archivo:
        return [(s.a0, s.a1) for s in relacion.segmentos]
    return [(s.b0, s.b1) for s in relacion.segmentos]


def valorar(miembros: Sequence[Miembro]) -> list[Puesto]:
    mas_largo = max(_segundos_utiles(m.firma) for m in miembros) or 1.0
    mas_amplio = max(m.medicion.encuadre for m in miembros) or 1.0
    return [
        Puesto(
            m.medicion.puntaje, _segundos_utiles(m.firma) / mas_largo, m.medicion.encuadre / mas_amplio
        )
        for m in miembros
    ]


def decidir(
    miembros: Sequence[Miembro], relacionar: Relacionador, ajustes: Decision,
    aparte: Sequence[Miembro] = (),
) -> list[Veredicto]:
    """Los de `aparte` no compiten ni respaldan a nadie: solo se dice qué se perdería sin ellos."""
    puestos = valorar(miembros)
    for miembro, puesto in zip(miembros, puestos, strict=True):
        miembro.medicion.puesto = puesto
    orden = sorted(zip(miembros, puestos, strict=True), key=lambda x: -x[1].valor)
    ordenados = [m for m, _ in orden]
    primero = ordenados[0]
    veredictos = [Veredicto(primero.archivo, CONSERVAR, "mejor copia del grupo", True)]
    conservados = [primero]
    for miembro in ordenados[1:]:
        veredicto = _juzgar(miembro, conservados, relacionar, ajustes)
        veredictos.append(veredicto)
        # Quien se queda solo por falta de pruebas no sirve de respaldo a los demás.
        if veredicto.estado == CONSERVAR and not veredicto.cubierto_por:
            conservados.append(miembro)
    return veredictos + [_juzgar(m, conservados, relacionar, ajustes) for m in aparte]


def _juzgar(
    miembro: Miembro, conservados: Sequence[Miembro], relacionar: Relacionador, ajustes: Decision
) -> Veredicto:
    en_tiempo: list[tuple[float, float]] = []
    en_todo: list[tuple[float, float]] = []
    responsables: list[int] = []
    razones: set[str] = set()
    distancias: list[float] = []
    imagen_cubierta = False
    for otro in conservados:
        if miembro.firma.fps and not otro.firma.fps:
            continue  # Una imagen no puede sustituir a un video, ni en parte.
        relacion = relacionar(miembro.archivo, otro.archivo)
        if relacion is None:
            continue
        tramos = tramos_de(relacion, miembro.archivo)
        en_tiempo += tramos
        if otro.medicion.encuadre < ajustes.encuadre_minimo * miembro.medicion.encuadre:
            razones.add("muestra un encuadre más amplio")
            continue
        if otro.medicion.puntaje < miembro.medicion.puntaje - ajustes.tolerancia_calidad:
            razones.add("tiene mejor calidad")
            continue
        en_todo += tramos
        imagen_cubierta = True
        responsables.append(otro.archivo)
        distancias.append(relacion.distancia)
    if miembro.firma.fps == 0:
        cubierto = 1.0 if imagen_cubierta else 0.0
        falta = 0.0 if imagen_cubierta or razones else 1.0
    else:
        cubierto = _fraccion(miembro.firma, en_todo)
        falta = 1.0 - _fraccion(miembro.firma, en_tiempo)
    if cubierto >= ajustes.cobertura_descarte:
        return _descarte(miembro, responsables, max(distancias))
    if falta > 1.0 - ajustes.cobertura_descarte:
        segundos = falta * _segundos_utiles(miembro.firma)
        razones.add(
            f"aporta {segundos:.1f} s que no están en otra copia" if miembro.firma.fps
            else "ninguna copia conservada la contiene"
        )
    return Veredicto(miembro.archivo, CONSERVAR, "; ".join(sorted(razones)) or "contenido propio")


def _fraccion(firma: Firma, tramos: Sequence[tuple[float, float]]) -> float:
    utiles = firma.utiles
    if not utiles.any():
        return 0.0
    return float((mascara_cubierta(firma, tramos) & utiles).sum() / utiles.sum())


def _descarte(miembro: Miembro, responsables: list[int], peor_distancia: float) -> Veredicto:
    if miembro.encaje_confirmado or peor_distancia <= DISTANCIA_INEQUIVOCA:
        return Veredicto(
            miembro.archivo, DESCARTAR, "su contenido ya está en una copia mejor o igual",
            cubierto_por=responsables,
        )
    return Veredicto(
        miembro.archivo, CONSERVAR, f"parece una copia, pero {SIN_CONFIRMAR}",
        cubierto_por=responsables,
    )
