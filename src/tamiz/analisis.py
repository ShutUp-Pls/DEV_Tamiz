"""Orquesta el análisis: candidatos -> relaciones -> grupos -> calidad.

Son etapas que se pueden pasar de una en una. Cada una guarda lo que ha encontrado y empieza por leer lo
que dejó la anterior, también al analizar de un tirón: así las dos formas no pueden dar otra cosa. Los
archivos se nombran por su contenido, porque de una a otra se pueden haber movido.
"""

from __future__ import annotations

import itertools
import multiprocessing
import os
import threading
import time
from collections import OrderedDict, defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import astuple, dataclass, field, replace
from hashlib import sha256
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from tqdm import tqdm

from tamiz import calidad, geometria, grupos, registro
from tamiz.agrupacion import Agrupacion, agrupar, es_debil
from tamiz.alineacion import (
    FOTO_MINIMA_S,
    IDENTICO,
    Relacion,
    Segmento,
    mascara_cubierta,
    relacionar,
)
from tamiz.almacen import COMPILADOS, Almacen, Archivo, Etapa
from tamiz.calidad import Medicion, Prueba, quitar_bandas
from tamiz.candidatos import Candidato, Combinacion, buscar
from tamiz.configuracion import Configuracion
from tamiz.errores import ErrorConfiguracion, ErrorMedio
from tamiz.huellas import COMPLETO, REGIONES, Firma, distancia
from tamiz.indexado import Avisar, firmar, olvidar_ausentes, receta, recorrer
from tamiz.medios import IMAGEN, VIDEO, detectar_tipo, fps_reales, leer_fotograma, leer_fotogramas

BUSCAR, RESCATAR, AGRUPAR, EVALUAR = "buscar", "rescatar", "agrupar", "evaluar"
NEURONAL = "neuronal"
"""El ajuste guardado que dice si la búsqueda se completa con la red."""
DISTANCIA_PLANTILLA = 6
LADO_TOMA = 960
ENCAJE_SOLIDO = 60
MAX_TOMAS = 256
MARGEN_AL_AFINAR_S = 0.4
FPS_AL_AFINAR = 30.0
ANCHO_AL_AFINAR = 256
CORRELACION_CLARA = 0.8
PASO_DE_FOTO_S = 0.25
MARGEN_DE_FOTO_S = 3.0
"""Cuánto se mira a cada lado de donde las huellas ven la foto: si se acerca, dejan de reconocerla."""
MAX_FOTOGRAMAS_DE_FOTO = 96
ANCHO_DE_FOTO = 320
HILOS_DE_FOTOS = 8
VIDEOS_POR_IMAGEN = 8
CASI_TODO = 0.95
"""Desde qué parte de un archivo se da por visto en los demás."""
DISTANCIA_INEQUIVOCA = 3.0
"""Con huellas así de cercanas no hace falta superponer los fotogramas para saber que es una copia."""
HILOS = max(2, (os.cpu_count() or 4) - 2)
_log = registro.obtener("analisis")

TODAS_LAS_COMBINACIONES: tuple[Combinacion, ...] = (
    *((r, r, False) for r in range(len(REGIONES))),
    *((COMPLETO, r, False) for r in range(1, len(REGIONES))),
    *((r, COMPLETO, False) for r in range(1, len(REGIONES))),
)


@dataclass
class Resumen:
    archivos: int = 0
    grupos: int = 0
    compilaciones: int = 0


@dataclass
class Valoracion:
    """Lo que se dice de un archivo en su grupo. `motivo`, de dónde sale, si se sabe."""

    archivo: int
    medicion: Medicion
    motivo: str = ""
    representante: bool = False


_contexto: tuple[Sequence[Firma], Configuracion] | None = None


def _preparar_proceso(firmas: Sequence[Firma], configuracion: Configuracion) -> None:
    global _contexto
    _contexto = (firmas, configuracion)


def _relacionar_lote(lote: Sequence[Candidato]) -> list[Relacion]:
    assert _contexto is not None
    firmas, configuracion = _contexto
    relaciones = (
        relacionar(c.a, c.b, firmas[c.a], firmas[c.b], c.combinaciones, configuracion.alineacion)
        for c in lote
    )
    return [r for r in relaciones if r is not None]


def relacionar_todos(
    candidatos: Sequence[Candidato], firmas: Sequence[Firma], configuracion: Configuracion,
    avisar: Avisar = lambda *_: None,
) -> list[Relacion]:
    if len(candidatos) < 200:
        _preparar_proceso(firmas, configuracion)
        return _relacionar_lote(candidatos)
    lotes = [candidatos[i : i + 100] for i in range(0, len(candidatos), 100)]
    procesos = configuracion.extraccion.procesos
    # Aquí `fork` sí conviene: comparte las firmas sin copiarlas y los hijos solo usan NumPy. Pero no
    # desde un hilo de la revisión: los demás pueden tener cerrojos tomados, y el hijo nacería con ellos.
    solo = threading.current_thread() is threading.main_thread()
    metodo = "fork" if solo and "fork" in multiprocessing.get_all_start_methods() else "spawn"
    contexto = multiprocessing.get_context(metodo)
    with ProcessPoolExecutor(
        procesos, contexto, _preparar_proceso, (firmas, configuracion)
    ) as grupo:
        avance = tqdm(grupo.map(_relacionar_lote, lotes), total=len(lotes), desc="Alineando")
        relaciones = []
        for van, parte in enumerate(avance, 1):
            relaciones += parte
            avisar("Alineando las que se parecen", van * 100, len(lotes) * 100)
        return relaciones


def firmas_de_plantillas(almacen: Almacen, configuracion: Configuracion) -> np.ndarray:
    """Hashes de cortinillas y pantallas finales que no deben contar como contenido."""
    if not configuracion.extraccion.plantillas:
        return np.empty(0, np.uint64)
    carpeta = almacen.raiz / configuracion.extraccion.plantillas
    if not carpeta.is_dir():
        raise ErrorConfiguracion(f"No existe la carpeta de plantillas: {carpeta}")
    hashes = []
    for ruta in recorrer(carpeta):
        tipo = detectar_tipo(ruta)
        if tipo:
            firma, _ = firmar(ruta, tipo, configuracion.extraccion)
            hashes.append(firma.hashes[COMPLETO][firma.utiles])
    return np.unique(np.concatenate(hashes)) if hashes else np.empty(0, np.uint64)


def _ignorar_plantillas(firma: Firma, plantillas: np.ndarray) -> None:
    if len(plantillas):
        cerca = distancia(firma.hashes[COMPLETO][:, None], plantillas[None, :]).min(axis=1)
        firma.validos = firma.validos & (cerca > DISTANCIA_PLANTILLA)


def _sellar_con(*partes: object) -> str:
    return sha256(repr(partes).encode()).hexdigest()


def sello_de_busqueda(ajustes: Configuracion) -> str:
    return _sellar_con(
        receta(ajustes.extraccion), ajustes.extraccion.plantillas, astuple(ajustes.busqueda),
        astuple(ajustes.alineacion),
    )


def sello_de_rescate(ajustes: Configuracion, etapas: Mapping[str, Etapa]) -> str:
    s = ajustes.semantica
    return _sellar_con(
        etapas[BUSCAR].version, s.modelo_copia, s.similitud_copia, s.fotogramas,
        astuple(ajustes.geometria), astuple(ajustes.alineacion),
    )


def sello_de_agrupacion(almacen: Almacen, ajustes: Configuracion, etapas: Mapping[str, Etapa]) -> str:
    usadas = (BUSCAR, RESCATAR) if con_rescate(almacen) else (BUSCAR,)
    return _sellar_con(
        [etapas[c].version for c in usadas if c in etapas], astuple(ajustes.geometria),
        astuple(ajustes.alineacion), sorted(sorted(par) for par in almacen.separaciones()),
    )


def sello_de_evaluacion(ajustes: Configuracion, etapas: Mapping[str, Etapa]) -> str:
    return _sellar_con(
        etapas[AGRUPAR].version, grupos.REGLAS, astuple(ajustes.geometria), astuple(ajustes.calidad),
        grupos.RETIRADO_DEL_SELLO,
    )


def con_rescate(almacen: Almacen) -> bool:
    return almacen.ajuste(NEURONAL) == "si"


def compilados_a_mano(almacen: Almacen) -> set[str]:
    """Los contenidos que alguien llevó a su sección, los reconozca o no el análisis."""
    fijos = almacen.miembros()
    return {a.contenido for a in almacen.archivos() if fijos.get(a.id) == COMPILADOS}


@contextmanager
def _un_hilo_por_tarea() -> Iterator[None]:
    """Ya se reparte el trabajo en hilos: que OpenCV no abra además los suyos en cada uno."""
    antes = cv2.getNumThreads()
    cv2.setNumThreads(1)
    try:
        yield
    finally:
        cv2.setNumThreads(antes)


class _Cuenta:
    """Lleva la cuenta de lo que hacen varios hilos a la vez."""

    def __init__(self, avisar: Avisar, texto: str, total: int = 0) -> None:
        self._avisar, self._texto, self._total = avisar, texto, total
        self._van, self._cerrojo = 0, threading.Lock()

    def __call__(self) -> None:
        with self._cerrojo:
            self._van += 1
            self._avisar(self._texto, self._van, self._total)


class Analizador:
    def __init__(self, almacen: Almacen, configuracion: Configuracion) -> None:
        self.almacen = almacen
        self.configuracion = configuracion
        self.archivos: list[Archivo] = []
        self.firmas: list[Firma] = []
        self.copias: dict[int, list[Archivo]] = {}
        self.relaciones: dict[tuple[int, int], Relacion | None] = {}
        self._verificadas: dict[tuple[int, int], bool] = {}
        self._tomas: OrderedDict[tuple[int, float], Toma] = OrderedDict()
        self._cerrojo = threading.Lock()
        self.al_medir: Callable[[], None] = lambda: None
        """Se llama con cada archivo medido, para contar el avance."""
        self.avisar: Avisar = lambda *_: None
        self._al_comprobar: Callable[[], None] = lambda: None
        self._centros: dict[int, float] = {}
        """Dónde medir los fps de cada archivo, si no es en su mitad."""

    def ejecutar(self, neuronal: bool = False) -> Resumen:
        self.buscar()
        self.almacen.ajustar(NEURONAL, "si" if neuronal else "no")
        if neuronal:
            self.rescatar()
        self.agrupar()
        return self.evaluar()

    def buscar(self) -> None:
        """Qué archivos comparten algo, comparando sus huellas."""
        with self._etapa(BUSCAR) as guardar:
            _log.info("Buscando coincidencias entre %d contenidos distintos...", len(self.firmas))
            self.avisar("Buscando parejas", 0, 0)
            tipos = [a.tipo for a in self.archivos]
            candidatos = buscar(self.firmas, tipos, self.configuracion.busqueda)
            encontradas = relacionar_todos(candidatos, self.firmas, self.configuracion, self.avisar)
            _log.info("%d pares candidatos, %d relaciones.", len(candidatos), len(encontradas))
            guardar(sello_de_busqueda(self.configuracion), len(encontradas), self._anotar(encontradas),
                    {a.contenido for a in self.archivos})

    def rescatar(self) -> None:
        """Añade las copias que las huellas no ven y una red sí."""
        from tamiz.semantica import comprobar_torch

        comprobar_torch()
        from tamiz.semantica.rescate import rescatar

        with self._etapa(RESCATAR) as guardar:
            rescatadas = rescatar(self, self._leer_relaciones(BUSCAR), self.avisar)
            guardar(sello_de_rescate(self.configuracion, self.almacen.etapas()), len(rescatadas),
                    self._anotar(rescatadas))

    def agrupar(self) -> None:
        """Reúne lo que es el mismo contenido. No cambia aún los grupos que se ven en la revisión."""
        with self._etapa(AGRUPAR) as guardar:
            encontradas = self._leer_relaciones(BUSCAR)
            if con_rescate(self.almacen):
                encontradas += self._leer_relaciones(RESCATAR)
            self.relaciones, self._verificadas = {(r.a, r.b): r for r in encontradas}, {}
            a_mano = compilados_a_mano(self.almacen)
            self._al_comprobar = _Cuenta(self.avisar, "Comprobando las dudosas")
            agrupacion = agrupar(
                encontradas, self.firmas, self.configuracion.alineacion, self._verificar_varias,
                self._separados(), {i for i, a in enumerate(self.archivos) if a.contenido in a_mano},
            )
            contenido = [a.contenido for a in self.archivos]
            guardar(
                sello_de_agrupacion(self.almacen, self.configuracion, self.almacen.etapas()),
                sum(len(g) > 1 for g in agrupacion.grupos),
                {
                    "grupos": [[contenido[n] for n in g] for g in agrupacion.grupos],
                    "compilaciones": sorted(contenido[n] for n in agrupacion.compilaciones),
                    "relaciones": self._anotar(self.relaciones.values()),
                    "verificadas": [
                        [contenido[a], contenido[b], bool(si)]
                        for (a, b), si in self._verificadas.items()
                    ],
                },
                a_mano,
            )

    def evaluar(self, cerrojo: AbstractContextManager | None = None) -> Resumen:
        """Mide los archivos de cada grupo y los lleva a la revisión.

        El cerrojo, que detiene las ediciones, solo se toma al guardar.
        """
        with self._etapa(EVALUAR) as guardar:
            previo = self.almacen.datos_de_etapa(AGRUPAR)
            numero = {a.contenido: i for i, a in enumerate(self.archivos)}
            grupos_ = [[numero[c] for c in g if c in numero] for g in previo["grupos"]]
            agrupacion = Agrupacion(
                [g for g in grupos_ if g],
                {numero[c] for c in previo["compilaciones"] if c in numero},
            )
            self.relaciones = {(r.a, r.b): r for r in self._numerar(previo["relaciones"])}
            self._verificadas = {
                (min(numero[a], numero[b]), max(numero[a], numero[b])): si
                for a, b, si in previo["verificadas"] if a in numero and b in numero
            }
            sello = sello_de_evaluacion(self.configuracion, self.almacen.etapas())
            resumen = self._resolver(agrupacion, cerrojo or nullcontext())
            guardar(sello, resumen.grupos)
        return resumen

    @contextmanager
    def _etapa(self, clave: str) -> Iterator[Callable[..., None]]:
        """Prepara los archivos y da con qué guardar lo hecho, que lleva cuánto ha tardado."""
        empieza = time.time()

        def guardar(sello: str, cuantos: int, datos: Any = None, cubre: Iterable[str] = ()) -> None:
            ahora = time.time()
            self.almacen.guardar_etapa(Etapa(
                clave, sello, cuantos=cuantos, cubre=frozenset(cubre), hecha=ahora,
                segundos=ahora - empieza,
            ), datos)

        with _un_hilo_por_tarea():
            if not self.archivos:
                self.avisar("Cargando las huellas", 0, 0)
                self._cargar()
            yield guardar

    def _anotar(self, relaciones: Iterable[Relacion]) -> list[list]:
        return [
            [self.archivos[r.a].contenido, self.archivos[r.b].contenido, *astuple(r)[2:]]
            for r in relaciones
        ]

    def _leer_relaciones(self, clave: str) -> list[Relacion]:
        return self._numerar(self.almacen.datos_de_etapa(clave) or [])

    def _numerar(self, filas: Iterable[list]) -> list[Relacion]:
        """Las relaciones anotadas, entre los archivos que siguen estando."""
        numero = {a.contenido: i for i, a in enumerate(self.archivos)}
        relaciones = []
        for a, b, tipo, parte_a, parte_b, lejos, espejo, segmentos, recorte, quietos in filas:
            if a not in numero or b not in numero:
                continue
            r = Relacion(numero[a], numero[b], tipo, parte_a, parte_b, lejos, espejo,
                         [Segmento(*s) for s in segmentos], recorte, [tuple(q) for q in quietos])
            relaciones.append(r if r.a < r.b else r.invertida())
        return relaciones

    def _cargar(self) -> None:
        olvidar_ausentes(self.almacen)
        firmas = self.almacen.firmas(receta(self.configuracion.extraccion))
        plantillas = firmas_de_plantillas(self.almacen, self.configuracion)
        por_contenido: dict[str, list[Archivo]] = defaultdict(list)
        for archivo in self.almacen.archivos():
            if archivo.contenido in firmas and not archivo.error:
                por_contenido[archivo.contenido].append(archivo)
        for contenido, copias in por_contenido.items():
            copias.sort(key=lambda a: (len(a.ruta), a.ruta))
            _ignorar_plantillas(firmas[contenido], plantillas)
            self.copias[len(self.archivos)] = copias[1:]
            self.archivos.append(copias[0])
            self.firmas.append(firmas[contenido])

    def _separados(self) -> set[frozenset[int]]:
        numero = {a.contenido: i for i, a in enumerate(self.archivos)}
        return {
            frozenset(numero[c] for c in par)
            for par in self.almacen.separaciones() if all(c in numero for c in par)
        }

    def ruta(self, numero: int) -> Path:
        return self.almacen.ruta_absoluta(self.archivos[numero])

    def tomas(self, numero: int, segundos: Sequence[float]) -> list[Toma]:
        """Fotogramas sin bandas, reducidos para la geometría y con su detalle ya medido."""
        archivo = self.archivos[numero]
        tope = max(0.0, archivo.metadatos.duracion - 0.1)
        instantes = [round(min(s, tope), 2) for s in segundos]
        with self._cerrojo:
            listas = {t: self._tomas[numero, t] for t in instantes if (numero, t) in self._tomas}
        faltan = sorted(set(instantes) - set(listas))
        if faltan:
            crudos = leer_fotogramas(self.ruta(numero), archivo.tipo, faltan)
            listas |= {t: self._preparar(numero, f) for t, f in zip(faltan, crudos, strict=True)}
        with self._cerrojo:
            for t, toma in listas.items():
                self._tomas[numero, t] = toma
                self._tomas.move_to_end((numero, t))
            while len(self._tomas) > MAX_TOMAS:
                self._tomas.popitem(last=False)
        return [listas[t] for t in instantes]

    def _preparar(self, numero: int, crudo: np.ndarray) -> Toma:
        util = quitar_bandas(crudo, self.firmas[numero].caja)
        bordes = calidad.trazar_bordes(util)
        return Toma(geometria.reducir(util, LADO_TOMA), calidad.medir_bordes(bordes), bordes)

    def pares_de_tomas(self, relacion: Relacion) -> list[tuple[Toma, Toma]]:
        cantidad = self.configuracion.geometria.fotogramas if relacion.segundos else 1
        tiempos_a, tiempos_b = zip(*relacion.instantes(cantidad), strict=True)
        try:
            tomas_a = self.tomas(relacion.a, tiempos_a)
            tomas_b = self.tomas(relacion.b, tiempos_b)
        except ErrorMedio as error:
            _log.debug("Fotograma ilegible: %s", error)
            return []
        return list(zip(tomas_a, tomas_b, strict=True))

    def _verificar_varias(self, relaciones: Sequence[Relacion]) -> list[bool]:
        def una(relacion: Relacion) -> bool:
            confirmada = self.verificar(relacion)
            self._al_comprobar()
            return confirmada

        with ThreadPoolExecutor(HILOS) as hilos:
            return list(hilos.map(una, relaciones))

    def verificar(self, relacion: Relacion) -> bool:
        """Confirma una relación dudosa mirando los fotogramas originales."""
        par = (min(relacion.a, relacion.b), max(relacion.a, relacion.b))
        if par not in self._verificadas:
            # La guardada y no una copia suya vista del otro lado: al comprobarla se afina.
            relacion = self.relaciones.get(par) or relacion
            if relacion.es_un_instante:
                self._afinar(relacion)
            self._verificadas[par] = self._comprobar(relacion)
        return self._verificadas[par]

    def _afinar(self, relacion: Relacion) -> None:
        """Da con el fotograma exacto del que salió una imagen: las huellas van de cuarto en cuarto.

        Con otro cercano, lo que se mueve parecería un rótulo añadido. Si el video la enseña un rato,
        cualquiera vale.
        """
        s = relacion.segmentos[0]
        if len(relacion.segmentos) > 1 or max(s.a1 - s.a0, s.b1 - s.b0) > 0:
            return
        imagen, video, t = (
            (relacion.b, relacion.a, s.a0) if self.archivos[relacion.a].tipo == VIDEO
            else (relacion.a, relacion.b, s.b0)
        )
        metadatos = self.archivos[video].metadatos
        paso = 1 / min(max(metadatos.fps, 4.0), FPS_AL_AFINAR)
        cuantos = round(MARGEN_AL_AFINAR_S / paso)
        # Se lee el primer fotograma desde cada instante: medio antes, un redondeo no lo cambia.
        numeros = (round(t / paso) + i for i in range(-cuantos, cuantos + 1))
        tiempos = [max(0.0, (n - 0.5) * paso) for n in numeros if n >= 0]
        tiempos = [x for x in tiempos if x < metadatos.duracion - 0.1] or [t]
        try:
            propia = quitar_bandas(
                leer_fotograma(self.ruta(imagen), IMAGEN), self.firmas[imagen].caja
            )
            fotogramas = leer_fotogramas(self.ruta(video), VIDEO, tiempos, ANCHO_AL_AFINAR)
        except ErrorMedio as error:
            _log.debug("No se puede afinar: %s", error)
            return
        parecidos = [
            geometria.correlacion(
                propia, quitar_bandas(f, self.firmas[video].caja), relacion.espejo
            ) for f in fotogramas
        ]
        if max(parecidos) < CORRELACION_CLARA:
            return  # Está recortada: comparar a marco completo no dice nada.
        exacto = round(tiempos[int(np.argmax(parecidos))], 3)
        if imagen == relacion.b:
            s.a0 = s.a1 = exacto
        else:
            s.b0 = s.b1 = exacto

    def _comprobar(self, relacion: Relacion) -> bool:
        ajustes = self.configuracion.geometria
        aciertos = intentos = 0
        pares = [(a.imagen, b.imagen) for a, b in self.pares_de_tomas(relacion)[::2]]
        for i, (a, b) in enumerate(pares):
            encaje = geometria.encajar(a, b, relacion.espejo, ajustes)
            if encaje:
                intentos += 1
                otros = [x for j, (x, _) in enumerate(pares) if j != i]
                valor = geometria.parecido(a, b, encaje, relacion.espejo, otros)
                aciertos += valor >= ajustes.parecido_minimo
            elif geometria.tiene_textura(a, ajustes) and geometria.tiene_textura(b, ajustes):
                intentos += 1
        if intentos:
            return aciertos * 2 > intentos
        return relacion.distancia <= self.configuracion.alineacion.distancia_imagen_segura + 2

    def relacion(self, x: int, y: int, comprobar: bool = True) -> Relacion | None:
        """Relación fiable entre dos archivos, aunque la búsqueda no la propusiera."""
        par = (min(x, y), max(x, y))
        if par not in self.relaciones:
            a, b = par
            self.relaciones[par] = relacionar(
                a, b, self.firmas[a], self.firmas[b], TODAS_LAS_COMBINACIONES,
                self.configuracion.alineacion,
            )
        relacion = self.relaciones[par]
        if relacion and comprobar and es_debil(relacion, self.configuracion.alineacion):
            return relacion if self.verificar(relacion) else None
        return relacion

    def _situar_fotos(self) -> None:
        """Da su duración a las imágenes que un video enseña fijas, que antes eran un solo instante.

        Es lo que permite a una foto cubrir su parte de un compilado. Se hace con todos los videos y no
        solo con los compilados, para que uno llevado a mano a su sección ya sepa qué fotos tiene.
        """
        pendientes = [(par, r) for par, r in self.relaciones.items() if r and r.quietos]
        with ThreadPoolExecutor(HILOS_DE_FOTOS) as hilos:
            encontrados = hilos.map(self._ratos_de_foto, [r for _, r in pendientes])
            for van, ((par, r), segmentos) in enumerate(zip(pendientes, encontrados, strict=True), 1):
                self.avisar("Buscando las fotos que enseña cada video", van, len(pendientes))
                if not segmentos:
                    continue
                video = r.a if self.archivos[r.a].tipo == VIDEO else r.b
                total = max(self.archivos[video].metadatos.duracion, 0.1)
                parte = min(1.0, sum(max(s.a1 - s.a0, s.b1 - s.b0) for s in segmentos) / total)
                coberturas = (parte, 1.0) if video == r.a else (1.0, parte)
                self.relaciones[par] = Relacion(
                    r.a, r.b, r.tipo, *coberturas, r.distancia, r.espejo, segmentos, r.recorte
                )
                self._verificadas[par] = True

    def _ratos_de_foto(self, r: Relacion) -> list[Segmento]:
        es_a = self.archivos[r.a].tipo == VIDEO
        imagen, video = (r.b, r.a) if es_a else (r.a, r.b)
        duracion = self.archivos[video].metadatos.duracion
        segmentos: list[Segmento] = []

        def segmento(inicio: float, fin: float) -> Segmento:
            suyo = Segmento(0.0, 0.0, inicio, fin, 1.0, r.distancia)
            return suyo.invertido() if es_a else suyo

        try:
            for inicio, fin in r.quietos:
                centro = min((inicio + fin) / 2, duracion - 0.1)
                if any(max(s.a0, s.b0) <= centro <= max(s.a1, s.b1) for s in segmentos):
                    continue  # Es el mismo rato: las huellas lo habían partido.
                instante = segmento(centro, centro)
                if not self._comprobar(replace(r, segmentos=[instante], quietos=[])):
                    continue
                antes = max(0.0, inicio - MARGEN_DE_FOTO_S)
                despues = min(duracion, fin + MARGEN_DE_FOTO_S)
                paso = max(PASO_DE_FOTO_S, (despues - antes) / MAX_FOTOGRAMAS_DE_FOTO)
                tiempos = [t for t in np.arange(antes + paso / 2, despues, paso).tolist()
                           if t < duracion - 0.05] or [centro]
                foto = quitar_bandas(leer_fotograma(self.ruta(imagen), IMAGEN), self.firmas[imagen].caja)
                fotogramas = leer_fotogramas(self.ruta(video), VIDEO, tiempos, ANCHO_DE_FOTO)
                medio = int(np.argmin([abs(t - centro) for t in tiempos]))
                i, j = geometria.rato_fijo(
                    foto, fotogramas, medio, r.espejo, self.configuracion.geometria
                )
                # Cada muestra habla de medio paso a cada lado.
                desde = tiempos[i] - paso / 2
                hasta = duracion if tiempos[j] + paso > duracion else tiempos[j] + paso / 2
                if hasta - desde >= FOTO_MINIMA_S:
                    segmentos.append(segmento(desde, hasta))
        except ErrorMedio as error:
            _log.debug("No se puede situar la foto: %s", error)
        return sorted(segmentos, key=lambda s: s.a0 + s.b0)

    def _resolver(self, agrupacion: Agrupacion, cerrojo: AbstractContextManager) -> Resumen:
        multiples = [g for g in agrupacion.grupos if len(g) > 1]
        self.al_medir = _Cuenta(self.avisar, "Midiendo y comparando", sum(map(len, multiples)))
        with ThreadPoolExecutor(HILOS) as hilos:
            evaluados = list(tqdm(
                hilos.map(self._evaluar, multiples), total=len(multiples),
                desc="Evaluando grupos", disable=not multiples,
            ))
        valorados = dict(zip(map(tuple, multiples), evaluados, strict=True))
        filas, resumen, numeros = [], Resumen(grupos=len(multiples)), itertools.count(1)
        for grupo in agrupacion.grupos:
            compilado = grupo[0] in agrupacion.compilaciones
            if len(grupo) == 1:
                resultado = [Valoracion(grupo[0], Medicion(), representante=True)]
            else:
                resultado = valorados[tuple(grupo)]
            filas += self._filas(COMPILADOS if compilado else next(numeros), resultado)
        self._situar_fotos()
        with cerrojo:
            self.almacen.guardar_analisis(
                self._relaciones_finales(self._relaciones_firmes(agrupacion)),
                grupos.respetar(self.almacen, filas),
            )
            grupos.actualizar_editados(self.almacen, self.configuracion.calidad)
            finales = grupos.todos(self.almacen).values()
            self._sellar(agrupacion, finales)
        resumen.archivos = sum(len(g.fichas) for g in finales)
        resumen.compilaciones = sum(len(g.fichas) for g in finales if g.de_compilados)
        return resumen

    def _sellar(self, agrupacion: Agrupacion, finales: Collection[grupos.Grupo]) -> None:
        """Da por evaluados los grupos que han quedado como se juzgaron: los editados pueden no serlo."""
        juzgados = {
            grupos.sello(
                (self.archivos[n].contenido for n in grupo for _ in (n, *self.copias[n])),
                self.configuracion,
            )
            for grupo in agrupacion.grupos
        }
        sellos = [
            (g.numero, grupos.sello_de(g, self.configuracion)) for g in finales
            if g.compite and len(g.fichas) > 1
        ]
        self.almacen.sellar([(n, sello) for n, sello in sellos if sello in juzgados])

    def _relaciones_firmes(self, agrupacion: Agrupacion) -> list[Relacion]:
        """Descarta las rechazadas y las dudosas que nadie comprobó entre grupos distintos.

        El instante de una imagen solo es exacto si se ha comprobado.
        """
        grupo_de = {n: i for i, grupo in enumerate(agrupacion.grupos) for n in grupo}
        ajustes = self.configuracion.alineacion
        return [
            r for par, r in self.relaciones.items()
            if r is not None and self._verificadas.get(
                par, not r.es_un_instante
                and (grupo_de[r.a] == grupo_de[r.b] or not es_debil(r, ajustes))
            )
        ]

    def _filas(
        self, grupo: int, resultado: list[Valoracion]
    ) -> list[tuple[int, int, str, bool, Medicion]]:
        filas = []
        for v in resultado:
            propio = self.archivos[v.archivo]
            filas.append((propio.id, grupo, v.motivo, v.representante, v.medicion))
            motivo = f"copia exacta de {propio.ruta}"
            filas += [
                (copia.id, grupo, motivo, False, v.medicion)
                for copia in self.copias[v.archivo]
            ]
        return filas

    def _relaciones_finales(self, relaciones: Sequence[Relacion]) -> list[Relacion]:
        finales = [
            Relacion(
                self.archivos[r.a].id, self.archivos[r.b].id, r.tipo, r.cobertura_a,
                r.cobertura_b, r.distancia, r.espejo, r.segmentos,
            )
            for r in relaciones
        ]
        for numero, copias in self.copias.items():
            propio = self.archivos[numero].id
            finales += [Relacion(propio, c.id, IDENTICO, 1.0, 1.0, 0.0) for c in copias]
        return finales

    def _elegir_referencia(self, grupo: Sequence[int]) -> int:
        """El archivo con el que más miembros se pueden comparar directamente."""
        relacionados = defaultdict(int)
        for (a, b), r in list(self.relaciones.items()):
            if r is not None:
                relacionados[a] += 1
                relacionados[b] += 1

        def valor(n: int) -> tuple[bool, int, float]:
            m = self.archivos[n].metadatos
            util = float(self.firmas[n].utiles.sum()) / (self.firmas[n].fps or 1.0)
            # Una imagen solo se puede comparar con un instante de cada video.
            es_video = self.archivos[n].tipo == VIDEO
            return es_video, min(relacionados[n], len(grupo) - 1), m.ancho * m.alto * util

        return max(grupo, key=valor)

    def _evaluar(self, grupo: Sequence[int]) -> list[Valoracion]:
        referencia = self._elegir_referencia(grupo)
        comparaciones = {
            n: self._comparar(referencia, n) for n in grupo if n != referencia
        }
        self._situar_imagenes(grupo)
        propias = self._medir_referencia(referencia, list(comparaciones.values()))
        mediciones = {referencia: propias}
        for numero, comparacion in comparaciones.items():
            mediciones[numero] = self._medir_miembro(numero, comparacion, propias)
        calidad.marcar_alteradas(
            [mediciones[n] for n in grupo],
            [n != referencia and comparaciones[n].espejo for n in grupo],
            [np.zeros(6) if n == referencia else comparaciones[n].cambio_de_tono() for n in grupo],
        )
        calidad.puntuar([mediciones[n] for n in grupo], self.configuracion.calidad)
        confirmados = {n for n, c in comparaciones.items() if c.encaje is not None}
        if confirmados:
            confirmados.add(referencia)
        orden = sorted(grupo, key=lambda n: -self._valor(n, mediciones[n]))
        self._buscar_lo_comun(orden, confirmados, mediciones)
        return [Valoracion(n, mediciones[n], representante=n == orden[0]) for n in orden]

    def _valor(self, n: int, medicion: Medicion) -> float:
        """Para elegir la portada del grupo: buena, entera y sin recortar."""
        firma = self.firmas[n]
        segundos = float(firma.utiles.sum()) / firma.fps if firma.fps else 1.0
        return medicion.puntaje * (segundos * medicion.encuadre) ** 0.5

    def _buscar_lo_comun(
        self, orden: Sequence[int], confirmados: Collection[int], mediciones: Mapping[int, Medicion]
    ) -> None:
        """Completa las relaciones entre los del grupo: de ellas salen las pistas y qué es solo de uno.

        Basta con comparar a cada uno con los que aportan algo que no tienen los anteriores.
        """
        apoyos = [orden[0]]
        for n in orden[1:]:
            firma, tramos, distancias = self.firmas[n], [], []
            for otro in apoyos:
                if firma.fps and not self.firmas[otro].fps:
                    continue  # Una imagen no dice nada de lo que dura un video.
                # Si ambos encajan con la referencia son la misma escena: no hay que releerlos.
                r = self.relacion(n, otro, comprobar=not {n, otro} <= set(confirmados))
                if r is not None:
                    tramos += [(s.a0, s.a1) if r.a == n else (s.b0, s.b1) for s in r.segmentos]
                    distancias.append(r.distancia)
            utiles = firma.utiles
            cubierto = float(bool(distancias))
            if firma.fps and utiles.any():
                cubierto = float((mascara_cubierta(firma, tramos) & utiles).sum() / utiles.sum())
            if cubierto < CASI_TODO:
                apoyos.append(n)
            elif n not in confirmados and max(distancias) > DISTANCIA_INEQUIVOCA:
                mediciones[n].dudosa = True

    def _situar_imagenes(self, grupo: Sequence[int]) -> None:
        """Comprueba cada imagen con los videos del grupo que la muestran: si falta uno, queda otro."""
        for imagen in (n for n in grupo if self.archivos[n].tipo == IMAGEN):
            conocidas = [self.relaciones.get((min(imagen, n), max(imagen, n))) for n in grupo]
            suyas = [r for r in conocidas if r and r.es_un_instante]
            for r in sorted(suyas, key=lambda r: r.distancia)[:VIDEOS_POR_IMAGEN]:
                self.verificar(r)

    def _medir(self, numero: int, tomas: Sequence[Toma]) -> Medicion:
        archivo = self.archivos[numero]
        es_video = archivo.tipo == VIDEO
        tasa = 0.0
        if es_video:
            centro = self._centros.get(numero)
            tasa = fps_reales(self.ruta(numero), archivo.metadatos, centro=centro)
        pruebas = [t.prueba for t in tomas] or [self._prueba_suelta(numero)]
        medicion = calidad.medir(archivo.metadatos, self.firmas[numero].caja, pruebas, tasa)
        self.al_medir()
        return medicion

    def _prueba_suelta(self, numero: int) -> Prueba:
        duracion = self.archivos[numero].metadatos.duracion
        for parte in (0.5, 0.25, 0.75):
            try:
                return self.tomas(numero, [duracion * parte])[0].prueba
            except ErrorMedio:
                continue
        return Prueba()

    def _comparar(self, referencia: int, numero: int) -> Comparacion:
        relacion = self.relacion(referencia, numero)
        if relacion is None:
            return Comparacion()
        if relacion.a != referencia:
            relacion = relacion.invertida()
        ajustes = self.configuracion.geometria
        pares = self.pares_de_tomas(relacion)
        comparacion = Comparacion(
            [a for a, _ in pares], [b for _, b in pares], relacion.espejo, relacion.es_un_instante
        )
        # El encaje entre dos copias no cambia con el tiempo: vale el primero sólido.
        for a, b in pares:
            encaje = geometria.encajar(a.imagen, b.imagen, relacion.espejo, ajustes)
            if encaje and (not comparacion.encaje or encaje.inliers > comparacion.encaje.inliers):
                comparacion.encaje = encaje
            if encaje and encaje.inliers >= ENCAJE_SOLIDO:
                break
        if comparacion.encaje:
            self._contrastar(comparacion, relacion.espejo)
        return comparacion

    def _contrastar(self, c: Comparacion, espejo: bool) -> None:
        assert c.encaje is not None
        propios = [t.imagen for t in c.propios]
        ajenos = [t.imagen for t in c.ajenos]
        c.exceso_referencia, c.exceso_miembro, igual = geometria.superposiciones(
            list(zip(propios, ajenos, strict=True)), c.encaje, espejo
        )
        if igual is not None:
            # El detalle se compara donde las dos muestran lo mismo: un logo es más nítido que la escena.
            propia, ajena = geometria.en_cada_copia(igual, c.encaje, espejo)
            c.propios = [t.solo_en(propia) for t in c.propios]
            c.ajenos = [t.solo_en(ajena) for t in c.ajenos]
        c.ruido = geometria.diferencia_de_ruido(
            list(zip(propios, ajenos, strict=True)), c.encaje, espejo
        )
        if c.encaje.encuadre_a < 0.95:
            orientados = [cv2.flip(p, 1) for p in propios] if espejo else propios
            zona = geometria.zona_comun(c.encaje.matriz, en_a=True)
            c.relleno_referencia = geometria.es_relleno(orientados, zona)
        if c.encaje.encuadre_b < 0.95:
            zona = geometria.zona_comun(c.encaje.matriz, en_a=False)
            c.relleno_miembro = geometria.es_relleno(ajenos, zona)

    def _medir_referencia(self, numero: int, comparaciones: Sequence[Comparacion]) -> Medicion:
        # Un solo fotograma no dice qué se queda quieto: una imagen no juzga al video si hay otro.
        comparaciones = [c for c in comparaciones if not c.un_instante] or comparaciones
        muestra = next((c.propios for c in comparaciones if c.propios), [])
        medicion = self._medir(numero, muestra)
        medicion.referencia = self.archivos[numero].id
        medicion.ruido = 0.0
        excesos = sorted((c.exceso_referencia for c in comparaciones if c.encaje), reverse=True)
        if excesos:
            # Una sola discrepante puede ser ella la rara; dos ya señalan a la referencia.
            medicion.superposicion += excesos[1] if len(excesos) > 2 else excesos[0]
        rellenos = [c.encaje.encuadre_a for c in comparaciones if c.encaje and c.relleno_referencia
                    and not c.un_instante]
        if rellenos:
            medicion.relleno = True
            medicion.pixeles *= max(rellenos)
        return medicion

    def _medir_miembro(self, numero: int, c: Comparacion, referencia: Medicion) -> Medicion:
        # Una escena sin bordes que medir en una de las dos no sirve para compararlas.
        medibles = [
            (a, b) for a, b in zip(c.propios, c.ajenos, strict=True)
            if a.prueba.borde is not None and b.prueba.borde is not None
        ] or list(zip(c.propios, c.ajenos, strict=True))
        medicion = self._medir(numero, [b for _, b in medibles])
        medicion.referencia = referencia.referencia
        medicion.ruido = c.ruido
        if medibles:
            misma_escena = float(np.median([a.prueba.escala for a, _ in medibles]))
            medicion.ajuste = referencia.detalle / misma_escena
            medicion.detalle = min(1.0, medicion.detalle * medicion.ajuste)
        if c.encaje is None:
            return medicion
        # Si la referencia lleva una marca que este miembro no delata como diferencia,
        # es que la comparte.
        compartido = max(0.0, referencia.superposicion - c.exceso_referencia)
        medicion.superposicion += c.exceso_miembro + compartido
        medicion.relleno = c.relleno_miembro
        if c.relleno_miembro:
            medicion.pixeles *= c.encaje.encuadre_b
            medicion.encuadre = 1.0 if c.relleno_referencia else c.encaje.encuadre_a
        elif c.relleno_referencia:
            medicion.encuadre = 1.0
        else:
            medicion.encuadre = c.encaje.encuadre_a / max(c.encaje.encuadre_b, 0.05)
            if referencia.relleno and medicion.encuadre > 0.9:
                medicion.relleno = True
        return medicion


def evaluar_aparte(
    almacen: Almacen, configuracion: Configuracion, archivos: Sequence[Archivo],
    relaciones: Mapping[tuple[str, str], Relacion], plantillas: np.ndarray, al_medir: Callable[[], None],
) -> tuple[dict[str, Valoracion], list[Relacion]]:
    """Mide unos archivos de distinto contenido como si el análisis los hubiera reunido.

    `relaciones` son las conocidas, por los contenidos de sus dos lados. Devuelve cada valoración por
    contenido y las relaciones que ha habido que buscar.
    """
    aparte = Analizador(almacen, configuracion)
    aparte.al_medir = al_medir
    for archivo in archivos:
        firma = almacen.firma(archivo.contenido)
        if firma is None:
            raise ErrorMedio(f"falta la huella de {archivo.ruta}")
        _ignorar_plantillas(firma, plantillas)
        aparte.archivos.append(archivo)
        aparte.firmas.append(firma)
    for a, b in itertools.combinations(range(len(archivos)), 2):
        directa = relaciones.get((archivos[a].contenido, archivos[b].contenido))
        inversa = relaciones.get((archivos[b].contenido, archivos[a].contenido))
        conocida = directa or (inversa and inversa.invertida())
        if conocida:
            aparte.relaciones[a, b] = replace(conocida, a=a, b=b)
    previas = set(aparte.relaciones)
    resultado = {archivos[v.archivo].contenido: v for v in aparte._evaluar(range(len(archivos)))}
    nuevas = [
        replace(r, a=archivos[a].id, b=archivos[b].id) for (a, b), r in aparte.relaciones.items()
        if r and (a, b) not in previas and aparte._verificadas.get((a, b), True)
    ]
    return resultado, nuevas


def medir_par(
    almacen: Almacen, configuracion: Configuracion, relacion: Relacion
) -> tuple[Medicion, Medicion, bool]:
    """Mide dos archivos solo en lo que tienen en común, con la nota de uno frente al otro.

    Es lo mismo que se hace en un grupo de copias. El último valor dice si se han podido superponer.
    """
    par = Analizador(almacen, configuracion)
    for i, n in enumerate((relacion.a, relacion.b)):
        archivo = almacen.archivo(n)
        firma = almacen.firma(archivo.contenido) if archivo else None
        if archivo is None or firma is None:
            raise ErrorMedio("falta su huella: vuelve a analizar el dataset")
        par.archivos.append(archivo)
        par.firmas.append(firma)
        mayor = max(relacion.segmentos, key=lambda s: s.duracion)
        par._centros[i] = (mayor.b0 + mayor.b1) / 2 if i else (mayor.a0 + mayor.a1) / 2
    par.relaciones[0, 1] = replace(relacion, a=0, b=1)
    par._verificadas[0, 1] = True
    comparacion = par._comparar(0, 1)
    if not comparacion.propios:
        raise ErrorMedio("no se pudo leer algún fotograma")
    propia = par._medir_referencia(0, [comparacion])
    ajena = par._medir_miembro(1, comparacion, propia)
    calidad.puntuar([propia, ajena], configuracion.calidad)
    return propia, ajena, comparacion.encaje is not None


def medir_solo(almacen: Almacen, configuracion: Configuracion, archivo: Archivo) -> Medicion:
    """Lo que un archivo mide por sí mismo, sin copias con las que compararlo."""
    solo = Analizador(almacen, configuracion)
    firma = almacen.firma(archivo.contenido)
    if firma is None:
        return Medicion()
    solo.archivos, solo.firmas = [archivo], [firma]
    try:
        tomas = solo.tomas(0, [archivo.metadatos.duracion * x for x in (0.25, 0.5, 0.75)])
    except ErrorMedio:
        tomas = []
    return solo._medir(0, tomas)


@dataclass
class Toma:
    imagen: np.ndarray
    prueba: Prueba
    bordes: calidad.Bordes | None = None

    def solo_en(self, zona: np.ndarray) -> Toma:
        return replace(self, prueba=calidad.medir_bordes(self.bordes, zona))


@dataclass
class Comparacion:
    """Lo que se aprende de un miembro al ponerlo junto a la referencia del grupo."""

    propios: list[Toma] = field(default_factory=list)
    ajenos: list[Toma] = field(default_factory=list)
    espejo: bool = False
    un_instante: bool = False
    encaje: geometria.Encaje | None = None
    exceso_referencia: float = 0.0
    exceso_miembro: float = 0.0
    relleno_referencia: bool = False
    relleno_miembro: bool = False
    ruido: float | None = None

    def cambio_de_tono(self) -> np.ndarray | None:
        if self.encaje is None or min(self.encaje.encuadre_a, self.encaje.encuadre_b) < 0.95:
            return None
        propio = calidad.tono([t.imagen for t in self.propios])
        return calidad.tono([t.imagen for t in self.ajenos]) - propio
