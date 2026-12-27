"""Grupos de grupos, con la profundidad que haga falta, y el orden en que se ven.

Un grupo es un contenido repetido; un supragrupo reúne varios, como una carpeta. También es un grupo: se
nombra, se le mueven archivos y se analiza igual, pero solo con los de su raíz. Lo que tengan los de
dentro no cuenta, y puede no tener ninguno propio.

Quién está dentro de quién y dónde se ve cada uno son cosas distintas: dos grupos del mismo supragrupo
pueden estar separados en la lista. Llevarlo todo a carpetas de verdad es cosa de `carpetas`.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence

from tamiz import grupos
from tamiz.almacen import Almacen
from tamiz.errores import ErrorOperacion
from tamiz.grupos import Grupo


def ascendientes(todos: Mapping[int, Grupo], numero: int) -> list[int]:
    """Los supragrupos que lo contienen, del más cercano al de fuera."""
    cadena: list[int] = []
    padre = todos[numero].padre
    while padre is not None and padre not in cadena:
        cadena.append(padre)
        padre = todos[padre].padre
    return cadena


def crear(almacen: Almacen, numeros: Collection[int]) -> int:
    """Reúne los grupos en un supragrupo nuevo, que queda en el más cercano que los contenga a todos."""
    todos, cimas = _elegir(almacen, numeros)
    comunes = [a for a in ascendientes(todos, cimas[0])
               if all(a in ascendientes(todos, n) for n in cimas)]
    numero = grupos.crear(almacen)
    almacen.marcar_supragrupo(numero)
    almacen.meter({numero: comunes[0] if comunes else None} | dict.fromkeys(cimas, numero))
    return numero


def meter(almacen: Almacen, numeros: Collection[int], destino: int) -> None:
    todos, cimas = _elegir(almacen, numeros)
    if destino not in todos or not todos[destino].supragrupo:
        raise ErrorOperacion("Ese supragrupo ya no existe.")
    if {destino, *ascendientes(todos, destino)} & set(cimas):
        raise ErrorOperacion("Un supragrupo no puede estar dentro de sí mismo.")
    almacen.meter(dict.fromkeys(cimas, destino))


def sacar(almacen: Almacen, numeros: Collection[int]) -> None:
    """Un nivel hacia fuera: lo que estaba en un supragrupo pasa al que contiene a ese, si lo hay."""
    todos, cimas = _elegir(almacen, numeros)
    almacen.meter({n: todos[p].padre for n in cimas if (p := todos[n].padre) is not None})


def ordenar(almacen: Almacen, movidos: Collection[int], orden: Sequence[int]) -> None:
    """Guarda el orden de la lista entera. Los que alguien ha movido conservan su número al analizar."""
    todos, _ = _elegir(almacen, movidos)
    almacen.ordenar_grupos(n for n in dict.fromkeys(orden) if n in todos and not todos[n].por_defecto)


def _elegir(almacen: Almacen, numeros: Collection[int]) -> tuple[dict[int, Grupo], list[int]]:
    """Todos los grupos y, de los pedidos, los de más arriba: los que contienen ya van con ellos."""
    todos, pedidos = grupos.todos(almacen), set(numeros)
    if not pedidos or not pedidos <= todos.keys():
        raise ErrorOperacion("Alguno de esos grupos ya no existe. Recarga la página.")
    for numero in sorted(pedidos):
        if todos[numero].por_defecto:
            nombre = todos[numero].nombre
            raise ErrorOperacion(f"«{nombre}» siempre está aparte: no se agrupa ni se mueve.")
    cimas = [n for n in sorted(pedidos) if not pedidos & set(ascendientes(todos, n))]
    for numero in cimas:
        grupos.registrar(almacen, todos[numero])
    return todos, cimas
