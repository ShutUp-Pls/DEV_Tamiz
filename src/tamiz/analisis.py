"""Orquesta el análisis: candidatos -> relaciones -> grupos -> calidad -> veredictos."""

from __future__ import annotations

import itertools
import multiprocessing
import os
import threading
from collections import Counter, OrderedDict, defaultdict
from collections.abc import Callable, Collection, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path

import cv2
import numpy as np
from tqdm import tqdm

from tamiz import calidad, geometria, grupos, registro
from tamiz.agrupacion import Agrupacion, agrupar, es_debil
from tamiz.alineacion import IDENTICO, Relacion, relacionar
from tamiz.almacen import COMPILADOS, Almacen, Archivo
from tamiz.calidad import Medicion, Prueba
from tamiz.candidatos import Candidato, Combinacion, buscar
from tamiz.configuracion import Configuracion
from tamiz.decision import CONSERVAR, DESCARTAR, SIN_COPIAS, Miembro, Veredicto, decidir
from tamiz.errores import ErrorConfiguracion, ErrorMedio
from tamiz.huellas import COMPLETO, REGIONES, Firma, distancia
from tamiz.indexado import firmar, receta, recorrer
from tamiz.medios import VIDEO, detectar_tipo, fps_reales, leer_fotogramas

DISTANCIA_PLANTILLA = 6
LADO_TOMA = 960
ENCAJE_SOLIDO = 60
MAX_TOMAS = 256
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
    estados: Counter[str] = field(default_factory=Counter)
    compilaciones: int = 0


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
    candidatos: Sequence[Candidato], firmas: Sequence[Firma], configuracion: Configuracion
) -> list[Relacion]:
    if len(candidatos) < 200:
        _preparar_proceso(firmas, configuracion)
        return _relacionar_lote(candidatos)
    lotes = [candidatos[i : i + 100] for i in range(0, len(candidatos), 100)]
    procesos = configuracion.extraccion.procesos
    # Aquí `fork` sí conviene: comparte las firmas sin copiarlas y los hijos solo usan NumPy.
    metodo = "fork" if "fork" in multiprocessing.get_all_start_methods() else None
    contexto = multiprocessing.get_context(metodo)
    with ProcessPoolExecutor(
        procesos, contexto, _preparar_proceso, (firmas, configuracion)
    ) as grupo:
        avance = tqdm(grupo.map(_relacionar_lote, lotes), total=len(lotes), desc="Alineando")
        return [r for parte in avance for r in parte]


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
        self._centros: dict[int, float] = {}
        """Dónde medir los fps de cada archivo, si no es en su mitad."""

    def ejecutar(self, neuronal: bool = False) -> Resumen:
        cv2.setNumThreads(1)
        self._cargar()
        _log.info("Buscando coincidencias entre %d contenidos distintos...", len(self.firmas))
        tipos = [a.tipo for a in self.archivos]
        candidatos = buscar(self.firmas, tipos, self.configuracion.busqueda)
        encontradas = relacionar_todos(candidatos, self.firmas, self.configuracion)
        if neuronal:
            from tamiz.semantica.rescate import rescatar

            encontradas += rescatar(self, encontradas)
        self.relaciones = {(r.a, r.b): r for r in encontradas}
        _log.info("%d pares candidatos, %d relaciones.", len(candidatos), len(encontradas))
        agrupacion = agrupar(
            encontradas, self.firmas, self.configuracion.alineacion, self._verificar_varias,
            self._separados(), self._compilados_a_mano(),
        )
        return self._resolver(agrupacion)

    def _cargar(self) -> None:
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

    def _compilados_a_mano(self) -> set[int]:
        dedicados, fijos = self.almacen.grupos_de_compilados(), self.almacen.miembros()
        return {
            i for i, a in enumerate(self.archivos)
            if any(fijos.get(x.id) in dedicados for x in (a, *self.copias[i]))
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
        util = calidad.quitar_bandas(crudo, self.firmas[numero].caja)
        return Toma(geometria.reducir(util, LADO_TOMA), calidad.probar_detalle(util))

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
        with ThreadPoolExecutor(HILOS) as hilos:
            return list(hilos.map(self.verificar, relaciones))

    def verificar(self, relacion: Relacion) -> bool:
        """Confirma una relación dudosa mirando los fotogramas originales."""
        par = (relacion.a, relacion.b)
        if par not in self._verificadas:
            self._verificadas[par] = self._comprobar(relacion)
        return self._verificadas[par]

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

    def _resolver(self, agrupacion: Agrupacion) -> Resumen:
        multiples = [g for g in agrupacion.grupos if len(g) > 1]
        with ThreadPoolExecutor(HILOS) as hilos:
            evaluados = list(tqdm(
                hilos.map(self._evaluar, multiples), total=len(multiples),
                desc="Evaluando grupos", disable=not multiples,
            ))
        veredictos = dict(zip(map(tuple, multiples), evaluados, strict=True))
        filas, resumen, numeros = [], Resumen(grupos=len(multiples)), itertools.count(1)
        for grupo in agrupacion.grupos:
            compilado = grupo[0] in agrupacion.compilaciones
            if len(grupo) == 1:
                # Tampoco se juzga aquí un compilado: cuánto está cubierto cambia con cada archivo
                # que entra o sale, y se calcula al consultarlo.
                propia = Veredicto(grupo[0], CONSERVAR, SIN_COPIAS, True)
                resultado = [(propia, Medicion())]
            else:
                resultado = veredictos[tuple(grupo)]
            filas += self._filas(COMPILADOS if compilado else next(numeros), resultado)
        filas = grupos.respetar(self.almacen, filas)
        self.almacen.guardar_analisis(
            self._relaciones_finales(self._relaciones_firmes(agrupacion)), filas
        )
        grupos.actualizar_editados(self.almacen, self.configuracion.calidad)
        finales = grupos.todos(self.almacen).values()
        self._sellar(agrupacion, finales)
        resumen.archivos = sum(len(g.fichas) for g in finales)
        resumen.compilaciones = sum(len(g.fichas) for g in finales if g.de_compilados)
        resumen.estados = Counter(
            CONSERVAR if f.conviene else DESCARTAR for g in finales for f in g.fichas
        )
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
        """Descarta las rechazadas y las dudosas que nadie comprobó entre grupos distintos."""
        grupo_de = {n: i for i, grupo in enumerate(agrupacion.grupos) for n in grupo}
        ajustes = self.configuracion.alineacion
        return [
            r for par, r in self.relaciones.items()
            if r is not None and self._verificadas.get(
                par, grupo_de[r.a] == grupo_de[r.b] or not es_debil(r, ajustes)
            )
        ]

    def _filas(
        self, grupo: int, resultado: list[tuple[Veredicto, Medicion]]
    ) -> list[tuple[int, int, str, str, bool, Medicion]]:
        filas = []
        for v, medicion in resultado:
            propio = self.archivos[v.archivo]
            filas.append((propio.id, grupo, v.estado, v.motivo, v.representante, medicion))
            motivo = f"copia exacta de {propio.ruta}"
            filas += [
                (copia.id, grupo, DESCARTAR, motivo, False, medicion)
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

        def valor(n: int) -> tuple[int, float]:
            m = self.archivos[n].metadatos
            util = float(self.firmas[n].utiles.sum()) / (self.firmas[n].fps or 1.0)
            return min(relacionados[n], len(grupo) - 1), m.ancho * m.alto * util

        return max(grupo, key=valor)

    def _evaluar(self, grupo: Sequence[int]) -> list[tuple[Veredicto, Medicion]]:
        referencia = self._elegir_referencia(grupo)
        comparaciones = {
            n: self._comparar(referencia, n) for n in grupo if n != referencia
        }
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
        miembros = [
            Miembro(n, self.firmas[n], mediciones[n], n in confirmados)
            for n in grupo
        ]

        def relacionar_miembros(x: int, y: int) -> Relacion | None:
            # Si ambos encajan con la referencia son la misma escena: no hay que releerlos.
            return self.relacion(x, y, comprobar=not {x, y} <= confirmados)

        veredictos = decidir(miembros, relacionar_miembros, self.configuracion.decision)
        return [(v, mediciones[v.archivo]) for v in veredictos]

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
        comparacion = Comparacion([a for a, _ in pares], [b for _, b in pares], relacion.espejo)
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
        c.exceso_referencia, c.exceso_miembro = geometria.superposiciones(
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
        muestra = next((c.propios for c in comparaciones if c.propios), [])
        medicion = self._medir(numero, muestra)
        medicion.referencia = self.archivos[numero].id
        excesos = sorted((c.exceso_referencia for c in comparaciones if c.encaje), reverse=True)
        if excesos:
            # Una sola discrepante puede ser ella la rara; dos ya señalan a la referencia.
            medicion.superposicion += excesos[1] if len(excesos) > 2 else excesos[0]
        rellenos = [c.encaje.encuadre_a for c in comparaciones if c.encaje and c.relleno_referencia]
        if rellenos:
            medicion.relleno = True
            medicion.pixeles *= max(rellenos)
        return medicion

    def _medir_miembro(self, numero: int, c: Comparacion, referencia: Medicion) -> Medicion:
        medicion = self._medir(numero, c.ajenos)
        medicion.referencia = referencia.referencia
        if c.propios:
            misma_escena = float(np.median([t.prueba.escala for t in c.propios]))
            medicion.ajuste = referencia.detalle / misma_escena
            medicion.detalle *= medicion.ajuste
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
) -> tuple[dict[str, tuple[Veredicto, Medicion]], list[Relacion]]:
    """Juzga unos archivos de distinto contenido como si el análisis los hubiera reunido.

    `relaciones` son las conocidas, por los contenidos de sus dos lados. Devuelve cada veredicto por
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
    resultado = {
        archivos[v.archivo].contenido: (v, medicion)
        for v, medicion in aparte._evaluar(range(len(archivos)))
    }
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


@dataclass
class Comparacion:
    """Lo que se aprende de un miembro al ponerlo junto a la referencia del grupo."""

    propios: list[Toma] = field(default_factory=list)
    ajenos: list[Toma] = field(default_factory=list)
    espejo: bool = False
    encaje: geometria.Encaje | None = None
    exceso_referencia: float = 0.0
    exceso_miembro: float = 0.0
    relleno_referencia: bool = False
    relleno_miembro: bool = False

    def cambio_de_tono(self) -> np.ndarray | None:
        if self.encaje is None or min(self.encaje.encuadre_a, self.encaje.encuadre_b) < 0.95:
            return None
        propio = calidad.tono([t.imagen for t in self.propios])
        return calidad.tono([t.imagen for t in self.ajenos]) - propio
