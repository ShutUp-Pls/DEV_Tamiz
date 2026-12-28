"""Quién pasa a ser la mejor copia de un grupo cuando se marca la que lo era.

Marcar algo para descartar es también una pregunta: «y si no contara con esta, ¿cuál?». Se responde
repitiendo la decisión con lo que el análisis ya guardó, sin abrir archivos ni guardar nada: al
desmarcar, todo vuelve a estar como estaba.

Solo se toca lo que cambia por lo marcado. Lo guardado se decidió con más detalle, así que se compara la
decisión con todos y sin los marcados, y donde las dos coinciden manda lo que ya se decía.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection
from dataclasses import replace

from tamiz.alineacion import Relacion
from tamiz.almacen import Almacen, Ficha
from tamiz.configuracion import Decision
from tamiz.decision import DESCARTAR, SIN_CONFIRMAR, Miembro, Veredicto, decidir
from tamiz.grupos import Grupo


def sin_contar(almacen: Almacen, grupo: Grupo, fuera: Collection[int], ajustes: Decision) -> bool:
    """Rehace las sugerencias del grupo como si los archivos de `fuera` no estuvieran.

    Cambia las fichas, no el índice. Devuelve si había algo que rehacer.
    """
    if not grupo.compite or grupo.desactualizado or not fuera:
        return False
    juntas = _por_contenido(grupo.fichas, fuera)
    primeras = [iguales[0] for iguales in juntas.values()]
    vivas = [n for n, f in enumerate(primeras) if f.archivo.id not in fuera]
    firmas = [almacen.firma(f.archivo.contenido) for f in primeras]
    if not vivas or None in firmas:
        return False
    relaciones = _relaciones(almacen, [f.archivo.id for f in grupo.fichas], list(juntas))

    def juzgar(con: Collection[int]) -> dict[int, Veredicto]:
        miembros = [
            # Al decidir se apunta en cada medición su puesto, que aquí no debe cambiar.
            Miembro(n, firmas[n], replace(f.medicion), SIN_CONFIRMAR not in f.motivo)
            for n, f in enumerate(primeras)
        ]
        veredictos = decidir(
            [m for m in miembros if m.archivo in con], lambda a, b: relaciones.get(frozenset((a, b))),
            ajustes, [m for m in miembros if m.archivo not in con],
        )
        for v in veredictos:
            mediciones[v.archivo] = miembros[v.archivo].medicion
        return {v.archivo: v for v in veredictos}

    mediciones: dict[int, object] = {}
    con_todos = juzgar(range(len(primeras)))
    ahora = juzgar(vivas)
    titular = next((n for n, i in enumerate(juntas.values()) if any(f.representante for f in i)), None)
    sigue = titular in vivas
    for n, (primera, *copias) in enumerate(juntas.values()):
        nuevo, relevado = ahora[n], n == titular and not sigue
        if nuevo.representante and sigue and n != titular:
            continue  # La mejor sigue ahí: no puede haber dos.
        # Entre copias exactas también hay relevo: si se marca una, habla por ellas la que queda.
        otra_voz = primera.motivo.startswith("copia exacta de ")
        distinto = (nuevo.estado, nuevo.motivo) != (con_todos[n].estado, con_todos[n].motivo)
        if relevado or otra_voz or distinto or (nuevo.representante and not sigue):
            primera.sugerencia, primera.motivo = nuevo.estado, nuevo.motivo
            primera.medicion = mediciones[n]
        primera.representante = n == titular if sigue else nuevo.representante
        for copia in copias:
            copia.sugerencia, copia.representante = DESCARTAR, False
            copia.motivo = f"copia exacta de {primera.archivo.ruta}"
    return True


def _por_contenido(fichas: Collection[Ficha], fuera: Collection[int]) -> dict[str, list[Ficha]]:
    """Las copias exactas, juntas. Habla por todas una que se quede y, si puede ser, la de siempre."""
    def turno(f: Ficha) -> tuple:
        ruta = f.archivo.ruta
        return f.archivo.id in fuera, f.motivo.startswith("copia exacta de "), len(ruta), ruta

    juntas: dict[str, list[Ficha]] = defaultdict(list)
    for ficha in sorted(fichas, key=turno):
        juntas[ficha.archivo.contenido].append(ficha)
    return juntas


def _relaciones(
    almacen: Almacen, archivos: Collection[int], contenidos: list[str]
) -> dict[frozenset[int], Relacion]:
    """Lo que se sabe de cada pareja, por el número de su contenido en la lista."""
    propios = set(archivos)
    numero = {
        a.id: contenidos.index(a.contenido) for a in map(almacen.archivo, propios) if a is not None
    }
    return {
        frozenset((numero[r.a], numero[r.b])): replace(r, a=numero[r.a], b=numero[r.b])
        for r in almacen.relaciones()
        if r.a in propios and r.b in propios and numero[r.a] != numero[r.b]
    }
