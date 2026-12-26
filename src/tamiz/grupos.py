"""Grupos editados a mano: nombres, altas, traslados entre ellos y limpieza.

El análisis numera los grupos de nuevo cada vez. En cuanto alguien toca uno, se registra
con sus miembros y deja de depender de eso: conserva número, nombre y contenido.

Mover o quitar un archivo no recalcula nada. Lo que cada archivo mide por sí solo no cambia, y lo que
depende del grupo (pistas, cifras que destacan, nota) se congela como estaba hasta que se
pide actualizarlo.
"""

from __future__ import annotations

import itertools
import json
from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass

from tamiz import calidad, operaciones
from tamiz.almacen import Almacen, Edicion, Ficha
from tamiz.comparativa import Cifra, comparar
from tamiz.configuracion import Calidad
from tamiz.decision import CONSERVAR, tramos_de
from tamiz.errores import ErrorOperacion
from tamiz.medios import VIDEO
from tamiz.pistas import Pista, Tramo, ordenar_pistas

LARGO_MAXIMO = 80
COBERTURA_SIN_ANALISIS = 0.9


@dataclass
class Limpieza:
    movidos: int
    octetos: int
    quedan: int


@dataclass
class Grupo:
    numero: int
    fichas: list[Ficha]
    edicion: Edicion | None = None
    ausentes: int = 0

    @property
    def nombre(self) -> str:
        return (self.edicion and self.edicion.nombre) or f"Grupo {self.numero}"

    @property
    def tipo(self) -> str | None:
        return self.fichas[0].archivo.tipo if self.fichas else None

    @property
    def desactualizado(self) -> bool:
        return bool(self.fichas and self.edicion and self.edicion.desactualizado)

    @property
    def a_la_vista(self) -> bool:
        if self.edicion or len(self.fichas) > 1:
            return True
        # Un archivo que siempre estuvo solo y no representa a nadie es una compilación con
        # todas sus fuentes a salvo: interesa poder descartarla.
        return bool(self.fichas) and not self.ausentes and not self.fichas[0].representante


def todos(almacen: Almacen) -> dict[int, Grupo]:
    grupos = {n: Grupo(n, [], e) for n, e in almacen.ediciones().items()}
    for ficha in almacen.fichas():
        grupo = grupos.setdefault(ficha.grupo, Grupo(ficha.grupo, []))
        if ficha.presente:
            grupo.fichas.append(ficha)
        else:
            grupo.ausentes += 1
    return dict(sorted(grupos.items()))


def obtener(almacen: Almacen, numero: int) -> Grupo:
    grupo = todos(almacen).get(numero)
    if grupo is None:
        raise ErrorOperacion(f"El grupo {numero} no existe.")
    return grupo


def crear(almacen: Almacen) -> int:
    """Sigue la serie de los grupos a la vista, no la de todos los archivos sin copias."""
    grupos = todos(almacen)
    numero = max((n for n, g in grupos.items() if g.a_la_vista), default=0) + 1
    if numero in grupos:
        almacen.renumerar_grupo(numero, max(grupos) + 1)
    almacen.guardar_edicion(Edicion(numero))
    return numero


def renombrar(almacen: Almacen, numero: int, nombre: str) -> None:
    """Sin nombre vuelve al de serie."""
    grupo = obtener(almacen, numero)
    edicion = _registrar(almacen, grupo)
    nombre = " ".join(nombre.split())[:LARGO_MAXIMO]
    edicion.nombre = nombre if nombre != f"Grupo {numero}" else ""
    almacen.guardar_edicion(edicion)


def eliminar(almacen: Almacen, numero: int) -> None:
    if obtener(almacen, numero).fichas:
        raise ErrorOperacion("Solo se puede quitar un grupo vacío.")
    almacen.borrar_edicion(numero)


def mover(almacen: Almacen, archivo: int, destino: int | None) -> int:
    """Traslada el archivo, a un grupo nuevo si no hay destino, y marca ambos como desactualizados."""
    grupos = todos(almacen)
    origen, ficha = next(
        ((g, f) for g in grupos.values() for f in g.fichas if f.archivo.id == archivo), (None, None)
    )
    if origen is None or ficha is None:
        raise ErrorOperacion("El archivo no está en ningún grupo.")
    if destino is not None:
        receptor = obtener(almacen, destino)
        if receptor.tipo not in (None, ficha.archivo.tipo):
            raise ErrorOperacion("Solo se puede mover entre grupos del mismo tipo.")
        if destino == origen.numero:
            return destino
    _congelar(almacen, origen)
    receptor = obtener(almacen, crear(almacen) if destino is None else destino)
    _congelar(almacen, receptor)
    # El motivo hablaba de sus antiguos compañeros.
    motivo = ficha.motivo if " (en " in ficha.motivo else f"{ficha.motivo} (en {origen.nombre})"
    almacen.trasladar(archivo, receptor.numero, motivo)
    return receptor.numero


def limpiar(almacen: Almacen, numero: int, vistos: Collection[int], vaciar: bool = False) -> Limpieza:
    """Manda a la papelera los descartados del grupo.

    `vistos` son los que tenía delante quien lo pide: si ya no coinciden, no se toca nada.
    """
    grupo = obtener(almacen, numero)
    descartados = [f for f in grupo.fichas if f.descartado]
    if {f.archivo.id for f in descartados} != set(vistos):
        raise ErrorOperacion("La selección cambió mientras tanto. Recarga la página y revísala.")
    if not descartados:
        raise ErrorOperacion("No hay nada seleccionado en este grupo.")
    quedan = len(grupo.fichas) - len(descartados)
    if not quedan and not vaciar:
        raise ErrorOperacion("El grupo se quedaría sin ningún archivo.")
    operaciones.comprobar_vigencia(almacen, descartados)
    # Con uno solo ya no hay nada que comparar: no merece quedarse como desactualizado.
    if grupo.edicion or quedan > 1:
        _congelar(almacen, grupo)
    movidos = operaciones.a_la_papelera(almacen, descartados)
    return Limpieza(len(movidos), sum(f.archivo.tamano for f in movidos), quedan)


def actualizar(almacen: Almacen, numero: int, ajustes: Calidad) -> None:
    """Rehace lo que depende del grupo con lo ya medido, sin volver a abrir ningún archivo."""
    grupo = obtener(almacen, numero)
    huerfanos = sin_respaldo(almacen, grupo)
    edicion = _registrar(almacen, grupo)
    calidad.puntuar([f.medicion for f in grupo.fichas if f.medicion.pixeles], ajustes)
    titulares = (
        [f for f in grupo.fichas if f.representante]
        or [f for f in grupo.fichas if f.sugerencia == CONSERVAR]
        or grupo.fichas
    )
    titular = max(titulares, key=lambda f: f.medicion.puntaje, default=None)
    for ficha in grupo.fichas:
        ficha.representante = ficha is titular
    for ficha in huerfanos:
        ficha.sugerencia, ficha.motivo = CONSERVAR, "la copia por la que sobraba ya no está"
    if titular and not any(f.sugerencia == CONSERVAR for f in grupo.fichas):
        titular.sugerencia, titular.motivo = CONSERVAR, "la mejor nota de las que quedan en el grupo"
    almacen.guardar_medidas(grupo.fichas)
    edicion.desactualizado, edicion.congelado = False, None
    almacen.guardar_edicion(edicion)


def sin_respaldo(almacen: Almacen, grupo: Grupo) -> list[Ficha]:
    """Lo que habría que volver a conservar porque ya no está la copia por la que sobraba.

    De mejor a peor, y cada uno respalda a los siguientes: si falta el original y quedan tres
    copias iguales, basta con una.
    """
    if not grupo.desactualizado and not grupo.ausentes:
        return []  # Tal como lo dejó el análisis, que lo comprueba con más detalle.
    propios = {f.archivo.id for f in grupo.fichas}
    respaldos = {
        f.archivo.id: f.archivo.contenido for f in almacen.fichas()
        if f.presente and f.sugerencia == CONSERVAR and (f.archivo.id in propios or not f.descartado)
    }
    huerfanos = []
    for ficha in sorted(
        (f for f in grupo.fichas if f.sugerencia != CONSERVAR),
        key=lambda f: -f.medicion.puntaje * max(f.archivo.metadatos.duracion, 0.1) ** 0.5,
    ):
        if not _esta_cubierto(almacen, ficha, respaldos):
            huerfanos.append(ficha)
            respaldos[ficha.archivo.id] = ficha.archivo.contenido
    return huerfanos


def _esta_cubierto(almacen: Almacen, ficha: Ficha, respaldos: Mapping[int, str]) -> bool:
    propio = ficha.archivo
    if propio.contenido in respaldos.values():
        return True
    tramos: list[tuple[float, float]] = []
    for r in almacen.relaciones(propio.id):
        if (r.b if r.a == propio.id else r.a) not in respaldos:
            continue
        if not r.segmentos or not propio.metadatos.duracion:
            return True
        tramos += tramos_de(r, propio.id)
    cubierto, hasta = 0.0, 0.0
    for inicio, fin in sorted(tramos):
        cubierto += max(0.0, fin - max(inicio, hasta))
        hasta = max(hasta, fin)
    return cubierto >= COBERTURA_SIN_ANALISIS * propio.metadatos.duracion


def trazar(almacen: Almacen, grupo: Grupo) -> list[dict]:
    """Lo que depende del grupo: las cifras de cada archivo y, si son videos, sus pistas.

    Si está desactualizado, es lo congelado.
    """
    fichas = {f.archivo.id: f for f in grupo.fichas}
    if grupo.desactualizado and grupo.edicion and grupo.edicion.congelado is not None:
        previas = [p for p in json.loads(grupo.edicion.congelado) if p["id"] in fichas]
        llegados = fichas.keys() - {p["id"] for p in previas}
        return [_completar(p, fichas[p["id"]]) for p in previas] + [
            _sin_comparar(f) for n, f in fichas.items() if n in llegados
        ]
    if grupo.tipo != VIDEO:
        return [_a_dict(n, cifras) for n, cifras in comparar(grupo.fichas).items()]
    relaciones = [r for r in almacen.relaciones() if r.a in fichas and r.b in fichas]
    pistas = ordenar_pistas({n: f.archivo.metadatos.duracion for n, f in fichas.items()}, relaciones)
    cifras = comparar(grupo.fichas, pistas)
    return [_a_dict(p.archivo, cifras[p.archivo], p) for p in pistas]


def respetar(almacen: Almacen, filas: Sequence[tuple]) -> list[tuple]:
    """Aplica los grupos editados al resultado de un análisis, cuyas filas son (id, grupo, …).

    Lo nuevo que se parezca a un grupo editado entra en él; el resto se numera alrededor.
    """
    ediciones, fijos = almacen.ediciones(), almacen.miembros()
    if not ediciones:
        return list(filas)
    libres = (n for n in itertools.count(1) if n not in ediciones)
    reunidas: dict[int, list[tuple]] = defaultdict(list)
    for fila in filas:
        reunidas[fila[1]].append(fila)
    resultado = []
    for grupo in reunidas.values():
        editados = Counter(fijos[f[0]] for f in grupo if f[0] in fijos)
        comun = editados.most_common(1)[0][0] if editados else next(libres)
        resultado += [(f[0], fijos.get(f[0], comun), *f[2:]) for f in grupo]
    return resultado


def actualizar_editados(almacen: Almacen, ajustes: Calidad) -> None:
    for numero in almacen.ediciones():
        actualizar(almacen, numero, ajustes)


def _registrar(almacen: Almacen, grupo: Grupo) -> Edicion:
    edicion = grupo.edicion or Edicion(grupo.numero)
    almacen.guardar_edicion(edicion)
    almacen.fijar_miembros(grupo.numero, [f.archivo.id for f in grupo.fichas])
    return edicion


def _congelar(almacen: Almacen, grupo: Grupo) -> None:
    edicion = _registrar(almacen, grupo)
    if not grupo.desactualizado:
        edicion.congelado = json.dumps(trazar(almacen, grupo))
    edicion.desactualizado = True
    almacen.guardar_edicion(edicion)


def _a_dict(archivo: int, cifras: Sequence[Cifra], pista: Pista | None = None) -> dict:
    propio = {"id": archivo, "cifras": [asdict(c) for c in cifras]}
    if pista is None:
        return propio
    return propio | {
        "espejo": pista.espejo, "alineada": pista.alineada,
        "tramos": [asdict(x) for x in pista.tramos], "coincide": pista.coincide,
    }


def _sin_comparar(ficha: Ficha) -> dict:
    n = ficha.archivo.id
    if ficha.archivo.tipo != VIDEO:
        return _a_dict(n, comparar([ficha])[n])
    duracion = max(ficha.archivo.metadatos.duracion, 0.1)
    pista = Pista(n, [Tramo(0.0, duracion, 0.0, duracion)], alineada=False)
    return _a_dict(n, comparar([ficha], [pista])[n], pista)


def _completar(previa: dict, ficha: Ficha) -> dict:
    """Las versiones anteriores solo congelaban las cuatro primeras cifras, y sin clave."""
    if all("clave" in c for c in previa["cifras"]):
        return previa
    cifras = _sin_comparar(ficha)["cifras"]
    for cifra, congelada in zip(cifras, previa["cifras"], strict=False):
        cifra |= congelada
    return previa | {"cifras": cifras}
