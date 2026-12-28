"""Lo que alguien va haciendo con los grupos, para poder volver atrás y otra vez adelante.

De cada paso se guarda cómo estaba antes y cómo queda lo que toca: qué grupos hay y cómo se llaman, dónde
está cada archivo y el orden de la lista. Deshacerlo es dejarlo como decía el «antes», y rehacerlo, como
el «después». Lo que fue a la papelera vuelve de ella, y lo que se creó va a ella: nunca se borra nada.

Dos pasos que no tocan nada en común se deshacen por separado. Por eso se puede volver atrás en un grupo
sin perder lo hecho en los demás; si un archivo pasó de uno a otro, lo que vino después va detrás.

Analizar, evaluar y poner cifras al día no son pasos: no deciden nada. Si alguno ha pasado entre medias,
lo deshecho vuelve igual y el grupo queda desactualizado.
"""

from __future__ import annotations

import time
from collections.abc import Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import PurePosixPath
from typing import Any

from tamiz import grupos, papelera
from tamiz.alineacion import Relacion, Segmento
from tamiz.almacen import Almacen, Archivo, Edicion, Paso
from tamiz.calidad import Medicion
from tamiz.errores import ErrorOperacion
from tamiz.medios import Metadatos

ANTES, DESPUES = 0, 1
MAXIMO = 300
"""Cuántos pasos se recuerdan."""
ORDEN = "orden"

Lados = list[Any]
"""Cómo estaba algo antes del paso y cómo quedó."""


@dataclass
class Foto:
    """Todo lo que un paso puede cambiar.

    El `grupo` de un archivo es None si está suelto en espera: no es de ninguno, aunque se vea en ese.
    """

    grupos: dict[int, dict]
    archivos: dict[int, dict]
    orden: dict[int, int]


@dataclass
class Vuelta:
    """Lo que se ha deshecho o rehecho."""

    pasos: list[str] = field(default_factory=list)
    grupo: int | None = None
    """El que se puede abrir para verlo."""
    fallos: list[str] = field(default_factory=list)


def retratar(almacen: Almacen) -> Foto:
    ediciones, sellos, puestos = almacen.ediciones(), almacen.sellos(), almacen.puestos()
    foto = Foto({}, {}, almacen.lugares())
    for n, g in grupos.todos(almacen).items():
        if g.a_la_vista:
            e = ediciones.get(n) or Edicion(n)
            foto.grupos[n] = {
                "nombre": e.nombre, "fijado": g.fijado, "carpeta": g.carpeta, "padre": g.padre,
                "vista": [e.desactualizado, e.congelado, sellos.get(n)],
            }
        for f in g.fichas:
            puesto = puestos[f.archivo.id]
            foto.archivos[f.archivo.id] = {
                "grupo": None if g.en_espera and puesto != n else n, "puesto": puesto, "en": n,
                "contenido": f.archivo.contenido, "ruta": f.archivo.ruta,
            }
    return foto


@contextmanager
def anotar(almacen: Almacen, texto: str, lote: str = "", cambia: int | None = None) -> Iterator[None]:
    """Guarda como un paso lo que se haga dentro, con el cerrojo de las ediciones tomado.

    Los que comparten `lote` son uno solo. `cambia` es un archivo que va a pasar a tener otro contenido.
    Si algo falla a medias, lo que ya se haya hecho también se puede deshacer.
    """
    antes = retratar(almacen)
    previo = _Cuerpos(almacen).get(cambia) if cambia is not None else None
    try:
        yield
    finally:
        paso = _comparar(almacen, texto, antes, retratar(almacen), previo)
        if paso:
            _guardar(almacen, paso, lote)


def _comparar(
    almacen: Almacen, texto: str, antes: Foto, despues: Foto, previo: dict | None
) -> Paso | None:
    archivos, cuerpos = {}, {}
    ahora: Mapping[int, dict] | None = None
    for n in antes.archivos.keys() | despues.archivos.keys():
        lados = [antes.archivos.get(n), despues.archivos.get(n)]
        if lados[0] and lados[1] and lados[0]["contenido"] == lados[1]["contenido"]:
            if lados[0]["grupo"] == lados[1]["grupo"]:
                continue
        else:
            ahora = _Cuerpos(almacen) if ahora is None else ahora
            sigue = lados[0] and lados[1]
            cuerpos[str(n)] = [
                previo if sigue else lados[0] and ahora.get(n), lados[1] and ahora.get(n)
            ]
        archivos[str(n)] = lados
    movidos = {x["grupo"] for lados in archivos.values() for x in lados if x} - {None}
    grupos_ = {}
    for n in antes.grupos.keys() | despues.grupos.keys():
        lados = [antes.grupos.get(n), despues.grupos.get(n)]
        if n in movidos or _sin_vista(lados[0]) != _sin_vista(lados[1]):
            grupos_[str(n)] = lados
    orden = [antes.orden, despues.orden] if antes.orden != despues.orden else None
    if not archivos and not grupos_ and not orden:
        return None
    tocados = {int(n) for n in grupos_}
    vecinos = {x["padre"] for lados in grupos_.values() for x in lados if x} - {None}
    claves = [f"a{n}" for n in archivos] + [f"g{n}" for n in tocados | vecinos if n > 0]
    datos = {"grupos": grupos_, "archivos": archivos, "cuerpos": cuerpos,
             "orden": orden and [{str(n): x for n, x in lado.items()} for lado in orden]}
    donde = tocados | {x["en"] for lados in archivos.values() for x in lados if x}
    return Paso(texto, sorted(donde), sorted(claves + [ORDEN] * bool(orden)), datos)


def _sin_vista(grupo: dict | None) -> dict | None:
    """Lo que alguien decide de un grupo. Fijarlo no es un paso: se quita igual que se pone."""
    return grupo and {k: grupo[k] for k in ("nombre", "carpeta", "padre")}


def _guardar(almacen: Almacen, paso: Paso, lote: str) -> None:
    pasos = almacen.pasos()
    # Lo deshecho que ya no se puede rehacer tal cual, porque se ha seguido por otro camino.
    claves = set(paso.claves)
    sobran = []
    for p in (p for p in pasos if p.deshecho):
        if claves & set(p.claves):
            sobran.append(p.id)
            claves |= set(p.claves)
    vivos = [p for p in pasos if p.id not in sobran]
    sobran += [p.id for p in vivos[: max(0, len(vivos) + 1 - MAXIMO)]]
    almacen.olvidar_pasos(sobran)
    paso.momento, paso.lote = time.time(), lote
    ultimo = vivos[-1] if vivos else None
    if lote and ultimo and ultimo.lote == lote and not ultimo.deshecho:
        paso = _juntar(ultimo, paso)
    almacen.guardar_paso(paso)


def _juntar(uno: Paso, otro: Paso) -> Paso:
    """Como si se hubieran hecho a la vez: el antes del primero y el después del segundo."""
    datos: dict[str, Any] = {}
    for clase in ("grupos", "archivos", "cuerpos"):
        a, b = uno.datos[clase], otro.datos[clase]
        datos[clase] = a | {n: [a[n][ANTES] if n in a else x[ANTES], x[DESPUES]] for n, x in b.items()}
    a, b = uno.datos["orden"], otro.datos["orden"]
    datos["orden"] = [a[ANTES], b[DESPUES]] if a and b else a or b
    return Paso(
        otro.texto, sorted({*uno.grupos, *otro.grupos}), sorted({*uno.claves, *otro.claves}), datos,
        uno.lote, momento=otro.momento, id=uno.id,
    )


def de_grupo(almacen: Almacen, numero: int) -> list[Paso]:
    """Los que han tocado un grupo, del último al primero."""
    return [p for p in reversed(almacen.pasos()) if numero in p.grupos]


def deshacer(almacen: Almacen) -> Vuelta:
    """El último, sea de donde sea."""
    ultimo = next((p for p in reversed(almacen.pasos()) if not p.deshecho), None)
    if ultimo is None:
        raise ErrorOperacion("No queda nada que deshacer.")
    return _volver(almacen, [ultimo], ANTES)


def planear(almacen: Almacen, numero: int, hasta: int) -> tuple[list[Paso], list[Paso]]:
    """Qué hay que deshacer, y qué rehacer, para dejar un grupo como quedó tras el paso `hasta`.

    Con `hasta` a cero, como estaba al principio. Cada lista va en el orden en que hay que hacerlo, y
    trae también lo de otros grupos que depende de lo suyo.
    """
    pasos = almacen.pasos()
    propios = [p for p in pasos if numero in p.grupos]
    if hasta and not any(p.id == hasta for p in propios):
        raise ErrorOperacion("Ese paso ya no está en el historial. Recarga la página.")
    hechos, deshechos = ([p for p in pasos if p.deshecho is x] for x in (False, True))
    return (
        _arrastrar(hechos[::-1], [p for p in propios if p.id > hasta]),
        _arrastrar(deshechos, [p for p in propios if p.id <= hasta]),
    )


def _arrastrar(candidatos: list[Paso], pedidos: list[Paso]) -> list[Paso]:
    """Los pedidos y los que hay que hacer antes que ellos porque tocan lo mismo."""
    elegidos = {p.id for p in pedidos} & {p.id for p in candidatos}
    claves: set[str] = set()
    # Desde el más hondo hacia el que se hará primero: cada uno arrastra a los que tiene encima.
    for p in reversed(candidatos):
        if p.id in elegidos or claves & set(p.claves):
            elegidos.add(p.id)
            claves |= set(p.claves)
    return [p for p in candidatos if p.id in elegidos]


def volver(almacen: Almacen, numero: int, hasta: int) -> Vuelta:
    atras, adelante = planear(almacen, numero, hasta)
    vuelta = _volver(almacen, atras, ANTES)
    otra = _volver(almacen, adelante, DESPUES)
    return Vuelta(vuelta.pasos + otra.pasos, numero, vuelta.fallos + otra.fallos)


def _volver(almacen: Almacen, pasos: Iterable[Paso], lado: int) -> Vuelta:
    vuelta = Vuelta()
    for paso in pasos:
        # Con cada uno pueden cambiar los números de los archivos en los demás.
        actual = almacen.paso(paso.id) or paso
        vuelta.fallos += _Aplicador(almacen, actual, lado).aplicar()
        vuelta.pasos.append(actual.texto)
        vuelta.grupo = _donde_mirar(actual, lado)
    return vuelta


def _donde_mirar(paso: Paso, lado: int) -> int | None:
    """El grupo donde más se nota: el que recibe archivos o, si no hay, uno que exista."""
    llegan = [x[lado]["en"] for x in paso.datos["archivos"].values() if x[lado]]
    quedan = [int(n) for n, lados in paso.datos["grupos"].items() if lados[lado]]
    candidatos = llegan or quedan
    return max(candidatos, key=lambda n: (candidatos.count(n), n), default=None)


class _Aplicador:
    """Deja lo que toca un paso como estaba en uno de sus lados."""

    def __init__(self, almacen: Almacen, paso: Paso, lado: int) -> None:
        self.almacen, self.paso, self.lado, self.otro = almacen, paso, lado, 1 - lado
        self.fallos: list[str] = []

    def aplicar(self) -> list[str]:
        self._reconocer()
        intactos = self._preparar_grupos()
        for clave, lados in list(self.paso.datos["archivos"].items()):
            try:
                self._llevar(int(clave), lados)
            except (ErrorOperacion, OSError) as error:
                self.fallos.append(str(error))
        self._cerrar_grupos(intactos)
        if self.paso.datos["orden"]:
            orden = self.paso.datos["orden"][self.lado]
            existen = grupos.todos(self.almacen).keys()
            en_orden = map(int, sorted(orden, key=orden.get))
            self.almacen.ordenar_grupos(n for n in en_orden if n in existen)
        self.paso.deshecho = self.lado == ANTES
        self.almacen.guardar_paso(self.paso)
        return self.fallos

    def _reconocer(self) -> None:
        """Si el índice se rehízo, un archivo puede tener otro número: se le busca por su contenido."""
        for clave, lados in list(self.paso.datos["archivos"].items()):
            ahora = lados[self.otro]
            guardado = self.almacen.archivo(int(clave))
            if ahora is None or (guardado and guardado.contenido == ahora["contenido"]):
                continue
            iguales = [a for a in self.almacen.archivos() if a.contenido == ahora["contenido"]]
            nombre = PurePosixPath(ahora["ruta"]).name
            iguales.sort(key=lambda a: (a.ruta != ahora["ruta"], PurePosixPath(a.ruta).name != nombre))
            if iguales:
                self._renumerar(int(clave), iguales[0].id, ahora["contenido"])

    def _renumerar(self, viejo: int, nuevo: int, contenido: str) -> None:
        for paso in self.almacen.pasos():
            lados = paso.datos["archivos"].get(str(viejo), [])
            # Otro archivo ha podido usar ese número después: lo suyo no se toca.
            if paso.id != self.paso.id and any(x and x["contenido"] == contenido for x in lados):
                _cambiar_numero(paso, viejo, nuevo)
                self.almacen.guardar_paso(paso)
        _cambiar_numero(self.paso, viejo, nuevo)

    def _preparar_grupos(self) -> set[int]:
        """Crea los que falten. Devuelve los que siguen como los dejó el paso.

        A los demás se les ha recalculado algo: van a cambiar, así que se congelan como al mover.
        """
        intactos = set()
        ediciones, sellos = self.almacen.ediciones(), self.almacen.sellos()
        todos = grupos.todos(self.almacen)
        for n, lados in self._grupos():
            e = ediciones.get(n)
            e_actual = e or Edicion(n)
            actual = [e_actual.desactualizado, e_actual.congelado, sellos.get(n)]
            if lados[self.otro] is None or actual == lados[self.otro]["vista"]:
                intactos.add(n)
            elif n in todos and todos[n].compite and todos[n].fichas:
                grupos.congelar(self.almacen, todos[n])
            if lados[self.lado] and e is None and not (n in todos and todos[n].por_defecto):
                self.almacen.guardar_edicion(Edicion(n))
        return intactos

    def _llevar(self, numero: int, lados: Lados) -> None:
        quiere, tiene = lados[self.lado], lados[self.otro]
        cuerpos = self.paso.datos["cuerpos"].get(str(numero))
        if cuerpos:
            if tiene:
                self._retirar(numero, tiene, cuerpos)
            if quiere:
                numero = self._traer(numero, cuerpos[self.lado], ocupado=tiene is None)
        if not quiere:
            return
        guardado = self.almacen.archivo(numero)
        if guardado is None or guardado.contenido != quiere["contenido"]:
            raise ErrorOperacion(f"{quiere['ruta']} ya no está en el dataset.")
        if quiere["grupo"] is None:
            self.almacen.dejar_suelto(numero, self._puesto_suelto(numero, quiere["puesto"]))
        else:
            self.almacen.trasladar(numero, quiere["grupo"])

    def _puesto_suelto(self, numero: int, antiguo: int) -> int:
        """El que tenía, si sigue libre: puede quedarle alguna copia en la papelera."""
        otros = {f.grupo for f in self.almacen.fichas() if f.presente and f.archivo.id != numero}
        if antiguo in otros | self.almacen.ediciones().keys() | self.almacen.numeros_en_historial():
            return grupos.numero_libre(self.almacen)
        return antiguo

    def _retirar(self, numero: int, tiene: dict, cuerpos: Lados) -> None:
        """Lo que no estaba va a la papelera. Si ya no está, no hay nada que retirar."""
        archivo = self.almacen.archivo(numero)
        if archivo is None or archivo.contenido != tiene["contenido"]:
            return
        if papelera.es_el(self.almacen.ruta_absoluta(archivo), archivo):
            cuerpos[self.otro] = _Cuerpos(self.almacen).get(numero) or cuerpos[self.otro]
            papelera.tirar(self.almacen, archivo)
        elif self.almacen.ruta_absoluta(archivo).is_file():
            raise ErrorOperacion(f"{archivo.ruta} ha cambiado desde entonces: se queda como está.")

    def _traer(self, numero: int, cuerpo: dict, ocupado: bool) -> int:
        """Lo saca de la papelera. Devuelve su número: si el suyo ya es de otro archivo, uno nuevo."""
        archivo = _a_archivo(cuerpo)
        guardado = self.almacen.archivo(numero)
        ruta = papelera.recuperar(self.almacen, archivo)
        sigue = guardado is not None and guardado.contenido == archivo.contenido
        if sigue and guardado.ruta == ruta:
            return numero
        nuevo = self.almacen.numero_nuevo() if ocupado and guardado and not sigue else numero
        if nuevo != numero:
            self._renumerar(numero, nuevo, archivo.contenido)
        archivo.id, archivo.ruta = nuevo, ruta
        self.almacen.reponer(
            archivo, grupos.numero_libre(self.almacen), cuerpo["motivo"],
            Medicion.desde_dict(cuerpo["medicion"]), self._relaciones(cuerpo),
        )
        if cuerpo["origen"]:
            self.almacen.recordar_origen(nuevo, cuerpo["origen"])
        return nuevo

    def _relaciones(self, cuerpo: dict) -> list[Relacion]:
        """Solo con los que siguen siendo los mismos."""
        vigentes = []
        for r, otro, contenido in cuerpo["relaciones"]:
            archivo = self.almacen.archivo(otro)
            if archivo and archivo.contenido == contenido:
                vigentes.append(Relacion(**r | {"segmentos": [Segmento(**s) for s in r["segmentos"]]}))
        return vigentes

    def _cerrar_grupos(self, intactos: Collection[int]) -> None:
        for n, lados in self._grupos():
            quiere = lados[self.lado]
            actual = grupos.todos(self.almacen).get(n)
            if quiere is None:
                # Si alguien le ha metido algo más, sigue haciendo falta.
                if actual and not actual.fichas and not actual.por_defecto:
                    self.almacen.borrar_edicion(n)
                continue
            if actual is None:
                continue
            edicion = self.almacen.ediciones().get(n) or Edicion(n)
            edicion.nombre = quiere["nombre"]
            if n in intactos:
                edicion.desactualizado, edicion.congelado, sello = quiere["vista"]
                self.almacen.romper_sello(n)
                self.almacen.sellar([(n, sello)] if sello else [])
            self.almacen.guardar_edicion(edicion)
            if actual.por_defecto:
                continue
            if quiere["carpeta"]:
                self.almacen.marcar_carpeta(n)
            if lados[self.otro] is None:
                self.almacen.fijar(n, quiere["fijado"])
            self.almacen.meter({n: quiere["padre"]})

    def _grupos(self) -> list[tuple[int, Lados]]:
        return [(int(n), lados) for n, lados in self.paso.datos["grupos"].items()]


def _cambiar_numero(paso: Paso, viejo: int, nuevo: int) -> None:
    for clase in ("archivos", "cuerpos"):
        if str(viejo) in paso.datos[clase]:
            paso.datos[clase][str(nuevo)] = paso.datos[clase].pop(str(viejo))
    for cuerpo in (c for lados in paso.datos["cuerpos"].values() for c in lados if c):
        for relacion in cuerpo["relaciones"]:
            relacion[1] = nuevo if relacion[1] == viejo else relacion[1]
            for lado in ("a", "b"):
                if relacion[0][lado] == viejo:
                    relacion[0][lado] = nuevo
    paso.claves = sorted({f"a{nuevo}" if c == f"a{viejo}" else c for c in paso.claves})


class _Cuerpos(Mapping):
    """Todo lo que se sabe de cada archivo, por si el índice lo olvida mientras está en la papelera."""

    def __init__(self, almacen: Almacen) -> None:
        self._almacen = almacen
        self._fichas = {f.archivo.id: f for f in almacen.fichas()}
        self._origenes = almacen.origenes()

    def __len__(self) -> int:
        return len(self._fichas)

    def __iter__(self) -> Iterator[int]:
        return iter(self._fichas)

    def __getitem__(self, numero: int) -> dict:
        ficha, relaciones = self._fichas[numero], []
        for r in self._almacen.relaciones(numero):
            otro = self._almacen.archivo(r.b if r.a == numero else r.a)
            if otro is not None:
                relaciones.append([asdict(r), otro.id, otro.contenido])
        return {
            "archivo": asdict(ficha.archivo), "motivo": ficha.motivo, "relaciones": relaciones,
            "medicion": asdict(ficha.medicion), "origen": self._origenes.get(numero),
        }


def _a_archivo(cuerpo: dict) -> Archivo:
    datos = cuerpo["archivo"]
    return Archivo(**datos | {"metadatos": Metadatos(**datos["metadatos"])})
