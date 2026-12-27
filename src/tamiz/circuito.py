"""El circuito de Tamiz: qué procesos hay, de qué depende cada uno y cuáles toca volver a pasar.

Cada pieza es un proceso, unos datos, un requisito o la revisión. Ninguna guarda si está al día: se
deduce cada vez, comparando lo que hay con lo que tuvo delante el proceso al terminar (véase `Etapa`).
Así da igual quién lo cambió: la revisión, la línea de órdenes o alguien que copió un archivo.

El análisis va en cadena: un proceso solo se puede pasar si los anteriores están al día, porque si no
trabajaría con datos que ya no valen. Los demás parten de la revisión y no esperan a nadie.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Collection, Iterable
from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass, field, fields

from tamiz import disco, grupos, registro
from tamiz.almacen import Almacen, Archivo, Etapa
from tamiz.analisis import (
    AGRUPAR,
    BUSCAR,
    EVALUAR,
    NEURONAL,
    RESCATAR,
    Analizador,
    compilados_a_mano,
    con_rescate,
    sello_de_agrupacion,
    sello_de_busqueda,
    sello_de_evaluacion,
    sello_de_rescate,
)
from tamiz.configuracion import ARCHIVO_CONFIGURACION, Configuracion
from tamiz.errores import ErrorConfiguracion, ErrorOperacion, ErrorTamiz
from tamiz.indexado import INDEXAR, indexar, receta, repasar
from tamiz.medios import detectar_tipo
from tamiz.parecidos import Buscador, hay_ia
from tamiz.reevaluacion import cambiados, reevaluar

DATO, PROCESO, REQUISITO, DESTINO = "dato", "proceso", "requisito", "destino"
AL_DIA, PENDIENTE, ESPERA = "al-dia", "pendiente", "espera"
OPCIONAL, APAGADO, FALLO = "opcional", "apagado", "fallo"
ARCHIVOS, AJUSTES, IA, CAMBIOS, REVISION = "archivos", "ajustes", "ia", "cambios", "revision"
REEVALUAR, CIFRAS, DISCO = "reevaluar", "cifras", "disco"
PARECIDOS, SIGNIFICADO = "parecidos", "significado"
CADENA = (INDEXAR, BUSCAR, RESCATAR, AGRUPAR, EVALUAR)
ORDEN = (*CADENA, REEVALUAR, CIFRAS, DISCO, PARECIDOS, SIGNIFICADO)
APARTE = (PARECIDOS, SIGNIFICADO)
"""Se hacen solos la primera vez que se usan: adelantarlos es opcional."""
ANTERIOR = "anterior"
"""La versión de lo que analizó un Tamiz que no guardaba las etapas: está hecho, pero no hay datos."""
MAX_NOTAS = 6
_log = registro.obtener("circuito")

CATALOGO = {
    ARCHIVOS: (
        "Archivos", DATO, (),
        "Los videos e imágenes que hay en la carpeta del dataset.",
    ),
    AJUSTES: (
        "Ajustes", DATO, (),
        f"Lo que diga {ARCHIVO_CONFIGURACION} en el dataset o, si no está, los valores de serie. "
        "Al cambiarlo, aquí se ve qué procesos dependen de lo que has tocado.",
    ),
    IA: (
        "Extra de IA", REQUISITO, (),
        "PyTorch y Transformers. Solo hacen falta para rescatar recortes y para ordenar por lo "
        "que aparece. Se instala con: uv pip install -e \".[ia]\"",
    ),
    INDEXAR: (
        "Indexar", PROCESO, (ARCHIVOS, AJUSTES),
        "Lee los archivos nuevos o cambiados y guarda la huella de cada uno. Lo ya indexado no se "
        "repite, aunque se detenga a medias.",
    ),
    BUSCAR: (
        "Buscar copias", PROCESO, (INDEXAR, AJUSTES),
        "Compara las huellas para saber qué archivos comparten algo y en qué parte. No abre los "
        "archivos.",
    ),
    RESCATAR: (
        "Rescatar recortes", PROCESO, (BUSCAR, IA),
        "Una red neuronal propone las copias que las huellas no ven, como los recortes extremos, "
        "y la geometría las confirma. Con la palanca quitada, el análisis sigue sin este paso.",
    ),
    AGRUPAR: (
        "Agrupar", PROCESO, (BUSCAR, RESCATAR, AJUSTES),
        "Reúne lo que es el mismo contenido y reconoce los compilados. Las coincidencias dudosas "
        "se comprueban en los propios archivos. La revisión no cambia hasta evaluar.",
    ),
    EVALUAR: (
        "Evaluar", PROCESO, (AGRUPAR, AJUSTES),
        "Mide la calidad de cada copia, sugiere con cuáles quedarse y lleva los grupos a la "
        "revisión. Lo que has marcado, nombrado o movido se respeta.",
    ),
    REVISION: (
        "Revisión", DESTINO, (EVALUAR, REEVALUAR, CIFRAS),
        "Los grupos, para decidir qué sobra. Aquí termina el análisis y de aquí parten los "
        "cambios que piden volver a pasar algo.",
    ),
    CAMBIOS: (
        "Cambios a mano", DATO, (REVISION,),
        "Los grupos donde has movido, creado o limpiado algo. Lo que se decía de sus archivos "
        "hablaba de otros compañeros.",
    ),
    REEVALUAR: (
        "Volver a evaluar", PROCESO, (CAMBIOS,),
        "Rehace los símbolos, las razones y las notas de los grupos que han cambiado, con los "
        "archivos que tienen ahora. Hay que abrirlos: tarda. No mueve nada ni toca lo marcado.",
    ),
    CIFRAS: (
        "Cifras y pistas", PROCESO, (CAMBIOS,),
        "Pone al día los colores, las pistas y la nota de los grupos desactualizados con lo ya "
        "medido. Es inmediato, pero no rehace las razones: eso es volver a evaluar, que incluye "
        "también esto.",
    ),
    DISCO: (
        "Carpetas en el disco", PROCESO, (REVISION,),
        "Con la palanca puesta, tus carpetas existen también en el dataset, con los archivos de "
        "sus grupos dentro. Al quitarla, cada archivo vuelve a donde estaba.",
    ),
    PARECIDOS: (
        "Parecidos", PROCESO, (INDEXAR,),
        "Describe cada archivo para poder ordenar los grupos por lo que se le parecen. Se hace "
        "solo la primera vez que lo pides: aquí puedes adelantarlo.",
    ),
    SIGNIFICADO: (
        "Lo que aparece", PROCESO, (INDEXAR, IA),
        "Reconoce qué se ve en cada archivo, para ordenar los grupos por ese criterio. Se hace "
        "solo la primera vez que lo pides: aquí puedes adelantarlo.",
    ),
}
ANTES = {
    BUSCAR: (INDEXAR,), RESCATAR: (BUSCAR,), AGRUPAR: (BUSCAR, RESCATAR), EVALUAR: (AGRUPAR,),
    PARECIDOS: (INDEXAR,), SIGNIFICADO: (INDEXAR,),
}
"""Lo que tiene que estar al día antes de cada uno."""

Avisar = Callable[..., None]


class Detenido(ErrorTamiz):
    """Alguien ha pedido parar. Lo que ya estaba guardado sigue valiendo."""


@dataclass
class Pieza:
    clave: str
    nombre: str
    clase: str
    entradas: tuple[str, ...]
    descripcion: str
    estado: str = AL_DIA
    texto: str = ""
    notas: list[str] = field(default_factory=list)
    palanca: dict | None = None
    pasos: int = 0
    """Cuántos procesos hay que pasar para ponerla al día, contando con ella."""
    hecha: float | None = None
    segundos: float | None = None

    def poner(self, estado: str, texto: str, notas: Iterable[str] = ()) -> None:
        notas = list(notas)
        resto = [f"… y {len(notas) - MAX_NOTAS} más"] if len(notas) > MAX_NOTAS else []
        self.estado, self.texto, self.notas = estado, texto, notas[:MAX_NOTAS] + resto


def contar(n: int, uno: str, varios: str) -> str:
    return f"{n} {uno if n == 1 else varios}"


def _adoptar(almacen: Almacen, ajustes: Configuracion) -> None:
    """Un índice analizado antes de que hubiera etapas: se da por bueno lo que tiene."""
    if almacen.etapas() or not (fichas := almacen.fichas()):
        return
    cubre = frozenset(f.archivo.contenido for f in fichas)
    almacen.guardar_etapa(Etapa(INDEXAR, receta(ajustes.extraccion), cuantos=len(fichas)))
    almacen.guardar_etapa(Etapa(BUSCAR, sello_de_busqueda(ajustes), ANTERIOR, cubre=cubre))
    sello = sello_de_agrupacion(almacen, ajustes, almacen.etapas())
    a_mano = frozenset(compilados_a_mano(almacen))
    almacen.guardar_etapa(Etapa(AGRUPAR, sello, ANTERIOR, cubre=a_mano))
    almacen.guardar_etapa(Etapa(EVALUAR, sello_de_evaluacion(ajustes, almacen.etapas())))


class Circuito:
    """El cerrojo `edicion` detiene los cambios de la revisión: solo se toma al guardar.

    `llevar` pone el disco como digan las carpetas, y `fuera_de_sitio` son los archivos con los que no
    pudo. `releer` vuelve a leer los ajustes, que se cambian en el mismo objeto que usan los demás.
    """

    def __init__(
        self, almacen: Almacen, ajustes: Configuracion, buscador: Buscador,
        edicion: AbstractContextManager, llevar: Callable[..., disco.Resultado],
        fuera_de_sitio: Collection[str], releer: Callable[[], Configuracion] | None = None,
    ) -> None:
        self._almacen, self._ajustes, self._buscador = almacen, ajustes, buscador
        self._edicion, self._llevar, self._fuera_de_sitio = edicion, llevar, fuera_de_sitio
        self._releer = releer
        self._turno, self._parar = threading.Lock(), threading.Event()
        self._marcha: dict | None = None
        self._tipos: dict[tuple[str, int], str | None] = {}
        self._fallo_de_ajustes = ""
        _adoptar(almacen, ajustes)

    def mirar(self) -> dict:
        if not self._turno.locked():
            self._leer_ajustes()
        piezas = self._piezas()
        return {
            "piezas": [asdict(p) for p in piezas.values()],
            "pendientes": sum(piezas[c].pasos > 0 for c in ORDEN if c not in APARTE),
            "vacio": piezas[REVISION].estado == ESPERA, "enMarcha": self._marcha,
        }

    def detener(self) -> None:
        self._parar.set()

    def mover_palanca(self, clave: str, puesta: bool) -> None:
        if clave != RESCATAR:
            raise ErrorOperacion("Esa pieza no tiene palanca.")
        if puesta and not hay_ia():
            raise ErrorOperacion("Falta el extra de IA.")
        if self._turno.locked():
            raise ErrorOperacion("Hay un proceso en marcha: espera a que termine.")
        self._almacen.ajustar(NEURONAL, "si" if puesta else "no")

    def pasar(self, hasta: str | None, avisar: Avisar) -> dict:
        """Pasa lo que haga falta para que `hasta` esté al día o, si no se dice, todo lo pendiente."""
        if hasta is not None and hasta not in ORDEN:
            raise ErrorOperacion("Ese proceso no existe.")
        if not self._turno.acquire(blocking=False):
            raise ErrorOperacion("Ya hay un proceso en marcha.")
        hechos: list[str] = []
        avisos: list[str] = []
        detenido = False
        try:
            self._parar.clear()
            self._leer_ajustes()
            for clave in self._recorrido(hasta):
                estado = self._piezas()[clave].estado
                # Cada uno puede haber cambiado lo que les falta a los siguientes.
                if estado == PENDIENTE or (estado == OPCIONAL and clave == hasta):
                    avisos += self._pasar_uno(clave, avisar)
                    hechos.append(clave)
        except Detenido:
            detenido = True
        finally:
            self._marcha = None
            self._turno.release()
        return {"hechos": hechos, "avisos": avisos, "detenido": detenido}

    def _recorrido(self, hasta: str | None) -> list[str]:
        if hasta is None:
            return [c for c in ORDEN if c not in APARTE]
        if self._piezas()[hasta].estado != ESPERA:
            return [hasta]
        return [c for c in ORDEN if c in _con_anteriores(hasta)]

    def _pasar_uno(self, clave: str, avisar: Avisar) -> list[str]:
        def contar_paso(texto: str, van: int = 0, total: int = 0) -> None:
            if self._parar.is_set():
                raise Detenido("Detenido.")
            self._marcha = {"clave": clave, "texto": texto, "van": van, "total": total,
                            "parte": van / total if total else None}
            avisar(**self._marcha)

        contar_paso("Preparando")
        empieza = time.time()
        avisos = getattr(self, f"_{clave}")(contar_paso) or []
        if clave not in CADENA:  # Las del análisis ya lo apuntan, también desde la línea de órdenes.
            ahora = time.time()
            self._almacen.guardar_etapa(Etapa(clave, hecha=ahora, segundos=ahora - empieza))
        return avisos

    # Un método por proceso, con el nombre de su clave. Devuelven lo que haya que contar.

    def _indexar(self, avisar: Avisar) -> list[str]:
        resumen = indexar(self._almacen, self._ajustes.extraccion, avisar)
        return [f"No se ha podido leer {ruta}: {motivo}" for ruta, motivo in resumen.errores]

    def _analizador(self, avisar: Avisar) -> Analizador:
        analizador = Analizador(self._almacen, self._ajustes)
        analizador.avisar = avisar
        return analizador

    def _buscar(self, avisar: Avisar) -> None:
        self._analizador(avisar).buscar()

    def _rescatar(self, avisar: Avisar) -> None:
        self._analizador(avisar).rescatar()

    def _agrupar(self, avisar: Avisar) -> None:
        self._analizador(avisar).agrupar()

    def _evaluar(self, avisar: Avisar) -> None:
        self._analizador(avisar).evaluar(self._edicion)
        with self._edicion:
            self._llevar()  # A un grupo que está en una carpeta pueden haberle llegado copias.

    def _reevaluar(self, avisar: Avisar) -> list[str]:
        hecho = reevaluar(
            self._almacen, self._ajustes, self._edicion,
            lambda van, total: avisar("Midiendo y comparando", van, total),
        )
        return [f"{nombre} se queda como estaba: no se ha podido leer algún archivo"
                for nombre in hecho.fallidos]

    def _cifras(self, _: Avisar) -> None:
        with self._edicion:
            grupos.actualizar_todos(self._almacen, self._ajustes.calidad)

    def _disco(self, avisar: Avisar) -> list[str]:
        with self._edicion:
            hecho = self._llevar(lambda van, total: avisar("Moviendo los archivos", van, total))
        return [f"No se ha podido mover {fallo}" for fallo in hecho.fallidos]

    def _parecidos(self, avisar: Avisar) -> None:
        self._buscador.preparar(self._legibles(), lambda van, total, texto: avisar(texto, van, total))

    def _significado(self, avisar: Avisar) -> None:
        self._buscador.reconocer(self._legibles(), lambda van, total, texto: avisar(texto, van, total))

    def _legibles(self) -> list[Archivo]:
        return [
            a for a in self._almacen.archivos()
            if not a.error and self._almacen.ruta_absoluta(a).is_file()
        ]

    def _leer_ajustes(self) -> None:
        """Quien edita tamiz.toml con la revisión abierta no tiene que reiniciarla."""
        if self._releer is None:
            return
        try:
            nuevos = self._releer()
        except ErrorConfiguracion as error:
            self._fallo_de_ajustes = str(error)
            return
        self._fallo_de_ajustes = ""
        for campo in fields(nuevos):
            setattr(self._ajustes, campo.name, getattr(nuevos, campo.name))

    def _piezas(self) -> dict[str, Pieza]:
        etapas = self._almacen.etapas()
        piezas = {}
        for clave, (nombre, clase, entradas, descripcion) in CATALOGO.items():
            e = etapas.get(clave, Etapa(clave))
            piezas[clave] = Pieza(clave, nombre, clase, entradas, descripcion, hecha=e.hecha,
                                  segundos=e.segundos)
        listos = self._mirar_archivos(piezas)
        contenidos = {a.contenido for a in listos}
        self._mirar_requisitos(piezas)
        self._mirar_cadena(piezas, etapas, contenidos, {a.id for a in listos})
        self._mirar_revision(piezas)
        self._mirar_aparte(piezas, contenidos)
        for clave in ORDEN:
            if piezas[clave].estado == PENDIENTE:
                piezas[clave].pasos = 1
            elif piezas[clave].estado == ESPERA:
                estados = [piezas[c].estado for c in (*_con_anteriores(clave), ARCHIVOS)]
                piezas[clave].pasos = (
                    0 if FALLO in estados else sum(e in (PENDIENTE, ESPERA) for e in estados)
                )
        return piezas

    def _mirar_archivos(self, piezas: dict[str, Pieza]) -> list[Archivo]:
        """Compara el disco con el índice. Devuelve los archivos que se pueden analizar."""
        archivos = self._almacen.archivos()
        firmados = self._almacen.contenidos_firmados(receta(self._ajustes.extraccion))
        repaso = repasar(self._almacen, archivos, firmados)
        conocidas = {a.ruta for a in archivos}
        pendientes = [
            relativa for ruta, relativa in repaso.pendientes
            if relativa in conocidas or self._tipo(ruta, relativa)
        ]
        ilegibles = [f"{a.ruta}: {a.error}" for a in archivos if a.error and a.ruta in repaso.presentes]
        listos = [a for a in archivos if not a.error and a.ruta in repaso.presentes]
        cuantos = len(repaso.presentes) + len(pendientes)
        origen, indexado = piezas[ARCHIVOS], piezas[INDEXAR]
        if not cuantos:
            origen.poner(FALLO, "No hay videos ni imágenes")
            indexado.poner(ESPERA, "No hay nada que indexar")
            return listos
        nuevos = f"{contar(len(pendientes), 'nuevo o cambiado', 'nuevos o cambiados')}"
        en_total = contar(cuantos, "archivo", "archivos")
        origen.poner(AL_DIA, f"{en_total}, {nuevos}" if pendientes and listos else en_total)
        if repaso.ausentes:
            origen.notas.append(
                contar(len(repaso.ausentes), "ya no está. ", "ya no están. ") +
                "Si vuelven, por ejemplo desde la papelera, recuperan su sitio. Se olvidan al analizar."
            )
        if pendientes:
            indexado.poner(PENDIENTE, f"Faltan {len(pendientes)}" if len(pendientes) > 1 else "Falta 1",
                           pendientes)
        else:
            indexado.poner(AL_DIA, contar(cuantos - len(ilegibles), "archivo", "archivos"),
                           (f"No se puede leer {x}" for x in ilegibles))
        return listos

    def _tipo(self, ruta, relativa: str) -> str | None:
        """Lo que hay sin indexar puede no ser un video ni una imagen. No se vuelve a abrir cada vez."""
        try:
            clave = relativa, ruta.stat().st_mtime_ns
            if clave not in self._tipos:
                self._tipos[clave] = detectar_tipo(ruta)
        except OSError:
            return None
        return self._tipos[clave]

    def _mirar_requisitos(self, piezas: dict[str, Pieza]) -> None:
        ia = hay_ia()
        piezas[IA].poner(AL_DIA if ia else APAGADO, "Instalado" if ia else "Sin instalar")
        propios = (self._almacen.raiz / ARCHIVO_CONFIGURACION).is_file()
        piezas[AJUSTES].poner(AL_DIA, ARCHIVO_CONFIGURACION if propios else "Los de serie")
        if self._fallo_de_ajustes:
            piezas[AJUSTES].poner(FALLO, "Siguen los anteriores", [self._fallo_de_ajustes])
        piezas[RESCATAR].palanca = {
            "puesta": con_rescate(self._almacen), "disponible": ia or con_rescate(self._almacen),
        }

    def _mirar_cadena(
        self, piezas: dict[str, Pieza], etapas: dict[str, Etapa], contenidos: set[str], listos: set[int],
    ) -> None:
        sin_evaluar = len(listos & self._almacen.sin_evaluar())
        motivos = self._motivos(etapas, contenidos, sin_evaluar)
        hechos = {
            BUSCAR: ("coincidencia", "coincidencias"), RESCATAR: ("rescatada", "rescatadas"),
            AGRUPAR: ("grupo con copias", "grupos con copias"), EVALUAR: ("grupo", "grupos"),
        }
        for clave in CADENA[1:]:
            pieza = piezas[clave]
            if clave == RESCATAR and not con_rescate(self._almacen):
                pieza.poner(APAGADO, "Sin usar")
                continue
            if clave == RESCATAR and not hay_ia():
                pieza.poner(FALLO, "Falta el extra de IA", ["Quita la palanca para seguir sin él."])
                continue
            previa = next((p for c in ANTES[clave] if (p := piezas[c]).estado not in (AL_DIA, APAGADO)),
                          None)
            if previa:
                pieza.poner(ESPERA, f"Espera a «{previa.nombre}»")
            elif motivos[clave]:
                pieza.poner(PENDIENTE, motivos[clave])
            else:
                cuantos = etapas[clave].cuantos
                pieza.poner(AL_DIA, "Hecho" if cuantos is None else contar(cuantos, *hechos[clave]))

    def _motivos(
        self, etapas: dict[str, Etapa], contenidos: set[str], sin_evaluar: int
    ) -> dict[str, str]:
        """Por qué hay que volver a pasar cada etapa del análisis, si hay que hacerlo."""
        motivos = dict.fromkeys(CADENA, "")
        ajustes, rescate = self._ajustes, con_rescate(self._almacen)
        busqueda, agrupacion = etapas.get(BUSCAR), etapas.get(AGRUPAR)
        if busqueda is None:
            return dict.fromkeys(CADENA, "Sin hacer")
        nuevos = len(contenidos - busqueda.cubre)
        if busqueda.sello != sello_de_busqueda(ajustes):
            motivos[BUSCAR] = "Han cambiado los ajustes"
        elif nuevos:
            motivos[BUSCAR] = contar(nuevos, "archivo sin comparar", "archivos sin comparar")
        if rescate and RESCATAR not in etapas:
            motivos[RESCATAR] = "Sin hacer"
        elif rescate and etapas[RESCATAR].sello != sello_de_rescate(ajustes, etapas):
            motivos[RESCATAR] = "Han cambiado las coincidencias"
        if agrupacion is None:
            motivos[AGRUPAR] = motivos[EVALUAR] = "Sin hacer"
        else:
            movidos = (compilados_a_mano(self._almacen) ^ agrupacion.cubre) & contenidos
            if agrupacion.sello != sello_de_agrupacion(self._almacen, ajustes, etapas):
                motivos[AGRUPAR] = "Han cambiado las coincidencias"
            elif movidos:
                motivos[AGRUPAR] = "Has movido compilados"
            if EVALUAR not in etapas:
                motivos[EVALUAR] = "Sin hacer"
            elif etapas[EVALUAR].sello != sello_de_evaluacion(ajustes, etapas):
                motivos[EVALUAR] = "Hay grupos o ajustes nuevos"
            elif sin_evaluar:  # Idéntico a otro ya comparado: no hay nada más que repetir.
                motivos[EVALUAR] = contar(sin_evaluar, "archivo sin evaluar", "archivos sin evaluar")
        # De una versión anterior se sabe que está hecho, pero no hay de dónde seguir.
        if motivos[EVALUAR] and agrupacion and agrupacion.version == ANTERIOR:
            motivos[AGRUPAR] = motivos[AGRUPAR] or "Lo hizo una versión anterior"
        if (motivos[RESCATAR] or motivos[AGRUPAR]) and busqueda.version == ANTERIOR:
            motivos[BUSCAR] = motivos[BUSCAR] or "Lo hizo una versión anterior"
        return motivos

    def _mirar_revision(self, piezas: dict[str, Pieza]) -> None:
        todos = grupos.todos(self._almacen)
        archivos = sum(len(g.fichas) for g in todos.values())
        propios = [g for g in todos.values() if not g.por_defecto and g.fichas]
        carpetas = sum(g.carpeta for g in todos.values())
        en_disco = disco.aplicadas(self._almacen)
        piezas[DISCO].palanca = {"puesta": en_disco, "disponible": True}
        if not en_disco:
            piezas[DISCO].poner(APAGADO, "Solo en Tamiz" if carpetas else "Sin usar")
        elif self._fuera_de_sitio:
            piezas[DISCO].poner(PENDIENTE, contar(len(self._fuera_de_sitio), "archivo sin mover",
                                                  "archivos sin mover"), self._fuera_de_sitio)
        else:
            piezas[DISCO].poner(AL_DIA, contar(carpetas, "carpeta", "carpetas"))
        if not archivos:
            piezas[REVISION].poner(ESPERA, "Aún no hay grupos")
            for clave in (CAMBIOS, REEVALUAR, CIFRAS):
                piezas[clave].poner(APAGADO, "Nada todavía")
            return
        piezas[REVISION].poner(AL_DIA, contar(len(propios), "grupo", "grupos"),
                               [contar(archivos, "archivo", "archivos")])
        por_juzgar = cambiados(todos.values(), self._almacen.sellos(), self._ajustes)
        viejos = [g for g in todos.values() if g.desactualizado]
        nombres = {g.numero: g.nombre for g in (*por_juzgar, *viejos)}
        for clave, suyos in ((REEVALUAR, por_juzgar), (CIFRAS, viejos)):
            if suyos:
                cuantos = contar(len(suyos), "grupo ha cambiado", "grupos han cambiado")
                piezas[clave].poner(PENDIENTE, cuantos, (g.nombre for g in suyos))
            else:
                piezas[clave].poner(AL_DIA, "Al día")
        piezas[CAMBIOS].poner(
            AL_DIA, contar(len(nombres), "grupo", "grupos") if nombres else "Ninguno", nombres.values(),
        )

    def _mirar_aparte(self, piezas: dict[str, Pieza], contenidos: set[str]) -> None:
        faltan = {PARECIDOS: self._buscador.sin_describir, SIGNIFICADO: self._buscador.sin_reconocer}
        for clave, cuales in faltan.items():
            if clave == SIGNIFICADO and piezas[IA].estado != AL_DIA:
                piezas[clave].poner(APAGADO, "Necesita el extra de IA")
            elif not contenidos:
                piezas[clave].poner(ESPERA, "Espera a «Indexar»")
            elif cuantos := len(cuales(contenidos)):
                piezas[clave].poner(OPCIONAL, f"{'Falta' if cuantos == 1 else 'Faltan'} {cuantos}")
            else:
                piezas[clave].poner(AL_DIA, contar(len(contenidos), "descrito", "descritos"))


def _con_anteriores(clave: str) -> set[str]:
    return {clave}.union(*(_con_anteriores(c) for c in ANTES.get(clave, ())))
