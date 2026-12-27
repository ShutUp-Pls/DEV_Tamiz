"""En qué grupo entraría un archivo según a qué se mire: la misma imagen, sus detalles, su color…

El análisis agrupa copias y exige pruebas. Aquí no se decide nada: se ordenan todos los grupos por el
miembro que más se parece al archivo, para que quien revisa vea si alguno era el suyo.

De cada archivo se guardan unos pocos descriptores, por contenido y la primera vez que hacen falta.
"""

from __future__ import annotations

import io
import math
import os
import threading
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, fields

import cv2
import numpy as np

from tamiz import grupos, registro
from tamiz.almacen import Almacen, Archivo
from tamiz.configuracion import Configuracion
from tamiz.errores import ErrorMedio, ErrorOperacion
from tamiz.geometria import reducir
from tamiz.huellas import COMPLETO, Firma, distancia
from tamiz.medios import IMAGEN, leer_fotogramas

MODELO = "vista:v1"
LADO = 400
SEGUNDOS_POR_FOTOGRAMA = 4
MIN_FOTOGRAMAS, MAX_FOTOGRAMAS = 2, 6
MAX_HUELLAS = 60
PUNTOS = 128
CELDAS, ORIENTACIONES = 8, 8
TRAMOS_DE_LUZ, TRAMOS_DE_COLOR = 4, 10
CROMA_MINIMA = 5.0
"""Por debajo es blanco y negro: su color no lo distingue de nada."""
COLOR_AJENO = 0.6
"""Casi todas las imágenes comparten sombras y grises: hasta aquí no es parecido."""
PUNTOS_MINIMOS = 20
BITS_AJENOS = 24
"""Dos huellas a esta distancia ya no se parecen más que dos cualesquiera."""
PAREJAS_AJENAS, PAREJAS_SEGURAS = 5, 35
"""Puntos que encajan por azar entre dos fotogramas cualesquiera, y con los que no queda duda."""
MARGEN_DE_ENCAJE = 6.0
ESCALAS = (0.15, 7.0)
BLOQUE = 256
_log = registro.obtener("parecidos")

GENERAL, SIGNIFICADO, HUELLA = "general", "significado", "huella"
DETALLES, COMPOSICION, COLOR = "detalles", "composicion", "color"
TEXTOS = {
    GENERAL: ("Parecido general", "Combina los demás: para empezar"),
    SIGNIFICADO: ("Lo que aparece", "Personas, objetos y lugares, aunque sea otra toma"),
    HUELLA: ("La misma imagen", "Con la huella del análisis, la que forma los grupos"),
    DETALLES: ("Los mismos detalles", "Objetos, texturas o rótulos, aunque esté recortado o ampliado"),
    COMPOSICION: ("La misma composición", "Formas y luces en los mismos sitios"),
    COLOR: ("Los mismos colores", "La paleta, sin mirar qué se ve"),
}
Avisar = Callable[[int, int, str], None]


@dataclass(frozen=True)
class Vista:
    """Lo que se compara de un archivo, con una fila por fotograma.

    `completas` son las huellas del fotograma entero y `huellas`, las de todas sus regiones.
    """

    completas: np.ndarray
    huellas: np.ndarray
    reflejadas: np.ndarray
    detalles: np.ndarray
    sitios: np.ndarray
    composicion: np.ndarray
    color: np.ndarray
    croma: np.ndarray

    def a_bytes(self) -> bytes:
        destino = io.BytesIO()
        np.savez(destino, **{c.name: getattr(self, c.name) for c in fields(self)})
        return destino.getvalue()

    @staticmethod
    def desde_bytes(datos: bytes) -> Vista:
        with np.load(io.BytesIO(datos), allow_pickle=False) as z:
            return Vista(**{c.name: z[c.name] for c in fields(Vista)})


# Un punto visto en un espejo: sus celdas se intercambian y sus giros van al revés.
_ESPEJO_DE_PUNTO = np.array([
    ((3 - fila) * 4 + columna) * 8 + (8 - giro) % 8
    for fila in range(4) for columna in range(4) for giro in range(8)
])


def describir(archivo: Archivo, firma: Firma, fotogramas: Iterable[np.ndarray]) -> Vista:
    x0, y0, x1, y1 = firma.caja
    listos = []
    for f in fotogramas:
        alto, ancho = f.shape[:2]
        # Sin las bandas negras, que cambiarían el color y la composición.
        listos.append(reducir(
            f[round(y0 * alto):max(round(y1 * alto), round(y0 * alto) + 8),
              round(x0 * ancho):max(round(x1 * ancho), round(x0 * ancho) + 8)], LADO,
        ))
    grises = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in listos]
    puntos = [_puntos(g) for g in grises]
    colores, cromas = zip(*(_color(f) for f in listos), strict=True)
    muestras = np.flatnonzero(firma.utiles)
    muestras = muestras[_repartir(len(muestras), MAX_HUELLAS)]
    todas = firma.validos[:, muestras]
    return Vista(
        completas=firma.hashes[COMPLETO, muestras],
        huellas=np.unique(firma.hashes[:, muestras][todas]),
        reflejadas=np.unique(firma.espejos[:, muestras][todas]),
        detalles=np.stack([p for p, _ in puntos]), sitios=np.stack([s for _, s in puntos]),
        composicion=np.stack([_composicion(g) for g in grises]).astype(np.float16),
        color=np.stack(colores).astype(np.float16), croma=np.array(cromas, np.float32),
    )


def _repartir(total: int, cuantos: int) -> np.ndarray:
    return np.unique(np.linspace(0, max(total - 1, 0), min(total, cuantos)).round().astype(int))


def _puntos(gris: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Los más marcados, en filas de norma 255, y dónde están contando desde el centro.

    Lo que falte hasta PUNTOS queda a cero.
    """
    claves, encontrados = cv2.SIFT_create(nfeatures=PUNTOS).detectAndCompute(gris, None)
    filas, sitios = np.zeros((PUNTOS, 128), np.uint8), np.zeros((PUNTOS, 2), np.float32)
    if claves:
        encontrados = encontrados[:PUNTOS]
        raices = np.sqrt(encontrados / (encontrados.sum(axis=1, keepdims=True) + 1e-7))
        filas[:len(raices)] = np.round(255 * raices)
        centro = np.array(gris.shape[::-1]) / 2
        sitios[:len(raices)] = [np.array(c.pt) - centro for c in claves[:PUNTOS]]
    return filas, sitios


def _composicion(gris: np.ndarray) -> np.ndarray:
    """Hacia dónde van los bordes en cada celda y, debajo, cuánta luz hay."""
    lado = CELDAS * 16
    pequena = cv2.GaussianBlur(cv2.resize(gris, (lado, lado), interpolation=cv2.INTER_AREA), (0, 0), 1)
    x = cv2.Sobel(pequena, cv2.CV_32F, 1, 0)
    y = cv2.Sobel(pequena, cv2.CV_32F, 0, 1)
    fuerza = np.hypot(x, y)
    giros = (np.arctan2(y, x) % np.pi) * ORIENTACIONES / np.pi
    bajo = np.floor(giros).astype(int)
    parte = giros - bajo
    celda = np.arange(lado) // 16
    donde = celda[:, None] * CELDAS + celda[None, :]
    bordes = np.zeros((CELDAS * CELDAS, ORIENTACIONES), np.float32)
    np.add.at(bordes, (donde, bajo % ORIENTACIONES), fuerza * (1 - parte))
    np.add.at(bordes, (donde, (bajo + 1) % ORIENTACIONES), fuerza * parte)
    bordes = np.sqrt(bordes)
    luz = cv2.resize(gris, (CELDAS, CELDAS), interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
    return np.concatenate([_centrar(bordes.ravel()), _centrar(luz)]) / math.sqrt(2)


def _centrar(v: np.ndarray) -> np.ndarray:
    v = v - v.mean()
    return v / (np.linalg.norm(v) + 1e-6)


def _reflejar_composicion(filas: np.ndarray) -> np.ndarray:
    corte = CELDAS * CELDAS * ORIENTACIONES
    bordes = filas[:, :corte].reshape(-1, CELDAS, CELDAS, ORIENTACIONES)[:, :, ::-1]
    # Un borde a 30° pasa a estar a 150°.
    giros = -np.arange(ORIENTACIONES) % ORIENTACIONES
    luz = filas[:, corte:].reshape(-1, CELDAS, CELDAS)[:, :, ::-1]
    return np.concatenate([bordes[..., giros].reshape(len(filas), -1), luz.reshape(len(filas), -1)], 1)


def _color(imagen: np.ndarray) -> tuple[np.ndarray, float]:
    """Raíz del histograma de color, para compararlo con un producto, y cuánto color hay."""
    lab = cv2.cvtColor(reducir(imagen, 96).astype(np.float32) / 255, cv2.COLOR_BGR2Lab).reshape(-1, 3)
    histograma, _ = np.histogramdd(
        lab, bins=(TRAMOS_DE_LUZ, TRAMOS_DE_COLOR, TRAMOS_DE_COLOR),
        range=((0, 100.01), (-60, 60), (-60, 60)),
    )
    # Suavizado: un tono en el borde de dos tramos no puede parecer otro color.
    suave = histograma.astype(np.float32)
    for eje in range(3):
        previo, siguiente = np.roll(suave, 1, eje), np.roll(suave, -1, eje)
        np.moveaxis(previo, eje, 0)[0] = 0
        np.moveaxis(siguiente, eje, 0)[-1] = 0
        suave = 0.5 * suave + 0.25 * (previo + siguiente)
    raiz = np.sqrt(suave.ravel())
    croma = float(np.hypot(lab[:, 1], lab[:, 2]).mean())
    return raiz / (np.linalg.norm(raiz) + 1e-6), croma


# Cada comparación recibe la vista del archivo y las de los demás, y da una nota de 0 a 1 a cada uno.

def _mejor_por_archivo(por_fila: np.ndarray, vistas: Sequence[np.ndarray]) -> np.ndarray:
    inicios = np.cumsum([0, *(len(v) for v in vistas[:-1])])
    return np.maximum.reduceat(por_fila, inicios)


def _por_composicion(propia: Vista, otras: Sequence[Vista]) -> np.ndarray:
    filas = [v.composicion for v in otras]
    mias = np.concatenate([propia.composicion, _reflejar_composicion(propia.composicion)])
    notas = np.concatenate(filas).astype(np.float32) @ mias.astype(np.float32).T
    return np.clip(_mejor_por_archivo(notas.max(axis=1), filas), 0, 1)


def _por_color(propia: Vista, otras: Sequence[Vista]) -> np.ndarray:
    filas = [v.color for v in otras]
    notas = np.concatenate(filas).astype(np.float32) @ propia.color.astype(np.float32).T
    mejores = _mejor_por_archivo(notas.max(axis=1), filas)
    return np.clip((mejores - COLOR_AJENO) / (1 - COLOR_AJENO), 0, 1)


def _por_detalles(propia: Vista, otras: Sequence[Vista]) -> np.ndarray:
    """Cuántos puntos del archivo tienen en otro fotograma uno igual, ningún otro que se le parezca, y
    guardan entre ellos las mismas distancias."""
    mios = np.concatenate([propia.detalles, propia.detalles[:, :, _ESPEJO_DE_PUNTO]])
    mis_sitios = np.concatenate([propia.sitios, propia.sitios * np.array([-1, 1], np.float32)])
    cuantos = mios.any(axis=2).sum(axis=1)
    planos = mios.reshape(-1, 128).astype(np.float32).T / 255**2
    filas = [v.detalles for v in otras]
    fotogramas = np.concatenate(filas)
    sitios = np.concatenate([v.sitios for v in otras])
    # Quien tiene pocos puntos no puede llegar a tantas parejas.
    pleno = np.clip(0.6 * cuantos, PAREJAS_AJENAS + 5, PAREJAS_SEGURAS)
    notas = np.zeros(len(fotogramas), np.float32)
    for desde in range(0, len(fotogramas), BLOQUE):
        bloque = fotogramas[desde : desde + BLOQUE]
        iguales = bloque.reshape(-1, 128).astype(np.float32) @ planos
        iguales = iguales.reshape(len(bloque), PUNTOS, -1)
        cual = iguales.argmax(axis=1)
        primero = np.take_along_axis(iguales, cual[:, None], axis=1)[:, 0]
        np.put_along_axis(iguales, cual[:, None], -1, axis=1)
        # De coseno a distancia: el segundo debe quedar bastante más lejos.
        lejos, segundo = 1 - primero, 1 - iguales.max(axis=1)
        unicos = ((lejos < 0.64 * segundo) & (primero > 0.7)).reshape(len(bloque), len(mios), PUNTOS)
        cual = cual.reshape(unicos.shape)
        for i, j in np.argwhere(unicos.sum(axis=2) > PAREJAS_AJENAS):
            estos = unicos[i, j]
            encajan = _cuantos_encajan(mis_sitios[j, estos], sitios[desde + i, cual[i, j, estos]])
            nota = (encajan - PAREJAS_AJENAS) / (pleno[j] - PAREJAS_AJENAS)
            notas[desde + i] = max(notas[desde + i], nota)
    return np.clip(_mejor_por_archivo(notas, filas), 0, 1)


def _cuantos_encajan(unos: np.ndarray, otros: np.ndarray) -> int:
    """Los que van de un sitio a otro con el mismo desplazamiento, giro y tamaño."""
    matriz, dentro = cv2.estimateAffinePartial2D(
        unos, otros, method=cv2.RANSAC, ransacReprojThreshold=MARGEN_DE_ENCAJE, maxIters=500,
    )
    if matriz is None or not ESCALAS[0] < np.hypot(*matriz[:, 0]) < ESCALAS[1]:
        return 0
    # Varios que van a parar al mismo punto son uno.
    return len(np.unique(otros[dentro.ravel() > 0].round(), axis=0))


def _por_huella(propia: Vista, otras: Sequence[Vista]) -> np.ndarray:
    notas = np.zeros(len(otras), np.float32)
    regiones = np.concatenate([propia.huellas, propia.reflejadas])
    for i, otra in enumerate(otras):
        if len(propia.completas) and len(otra.completas):
            notas[i] = max(
                _cercania(propia.completas, np.concatenate([otra.huellas, otra.reflejadas])),
                _cercania(otra.completas, regiones),
            )
    return notas


def _cercania(unas: np.ndarray, otras: np.ndarray) -> float:
    """La cuarta parte que más se parece: por una sola, dos videos largos coincidirían por azar."""
    lejos = np.sort(distancia(unas[:, None], otras[None, :]).min(axis=1))
    media = float(lejos[: max(1, len(lejos) // 4)].mean())
    return max(0.0, 1 - media / BITS_AJENOS)


COMPARAR = {
    HUELLA: _por_huella, DETALLES: _por_detalles, COMPOSICION: _por_composicion, COLOR: _por_color,
}


class Buscador:
    """Guarda en memoria lo ya leído, para que cambiar de criterio o de archivo sea inmediato."""

    def __init__(self, almacen: Almacen, ajustes: Configuracion) -> None:
        self._almacen, self._ajustes = almacen, ajustes
        self._vistas: dict[str, Vista] = {}
        self._ilegibles: set[str] = set()
        self._irreconocibles: set[str] = set()
        self._red: object | None = None
        self._cerrojo = threading.Lock()

    def criterios(self, archivo: Archivo) -> list[dict]:
        """Los que dicen algo de este archivo: ni el color de una foto en blanco y negro ni los
        detalles de una pared lisa."""
        propia = self.preparar([archivo]).get(archivo.contenido)
        utiles = [HUELLA, COMPOSICION] if propia else []
        if propia and not len(propia.completas):
            utiles = [COMPOSICION]
        if propia and propia.detalles.any(axis=2).sum(axis=1).max() >= PUNTOS_MINIMOS:
            utiles.insert(-1, DETALLES)
        if propia and propia.croma.max() >= CROMA_MINIMA:
            utiles.append(COLOR)
        if len(utiles) > 1:
            utiles.insert(0, GENERAL)
        if propia and hay_ia():
            utiles.insert(1, SIGNIFICADO)
        return [{"clave": c, "nombre": TEXTOS[c][0], "detalle": TEXTOS[c][1]} for c in utiles]

    def ordenar(
        self, archivo: Archivo, criterio: str, avisar: Avisar = lambda *_: None
    ) -> list[dict]:
        """Todos los grupos con algo dentro, primero los que más se parecen, y por qué archivo.

        El propio archivo no cuenta: su grupo sale por los demás que tiene.
        """
        aplicables = [c["clave"] for c in self.criterios(archivo)]
        if criterio not in aplicables:
            raise ErrorOperacion("Ese criterio no sirve para este archivo.")
        miembros = [
            (numero, f.archivo) for numero, g in grupos.todos(self._almacen).items()
            for f in g.fichas if f.archivo.id != archivo.id
        ]
        contenidos = {a.contenido: a for a in [archivo, *(a for _, a in miembros)]}
        if criterio == SIGNIFICADO:
            notas = self._por_significado(archivo, contenidos, avisar)
        else:
            notas = self._por_vista(archivo, criterio, aplicables, contenidos, avisar)
        mejores: dict[int, tuple[float, str]] = {}
        for numero, a in miembros:
            nota = notas.get(a.contenido)
            if nota is not None and nota > mejores.get(numero, (-1.0, ""))[0]:
                mejores[numero] = (nota, a.ruta)
        orden = sorted(mejores.items(), key=lambda x: (-x[1][0], x[0]))
        return [{"grupo": n, "parecido": round(nota, 4), "archivo": ruta} for n, (nota, ruta) in orden]

    def _por_vista(
        self, archivo: Archivo, criterio: str, aplicables: Sequence[str],
        contenidos: Mapping[str, Archivo], avisar: Avisar,
    ) -> dict[str, float]:
        vistas = self.preparar(contenidos.values(), avisar)
        propia = vistas[archivo.contenido]
        cuales = [c for c in aplicables if c in COMPARAR] if criterio == GENERAL else [criterio]
        notas = np.stack([COMPARAR[c](propia, list(vistas.values())) for c in cuales])
        juntas = notas.mean(axis=0)
        pruebas = [i for i, c in enumerate(cuales) if c in (HUELLA, DETALLES)]
        if criterio == GENERAL and pruebas:
            # Un recorte no tiene ni la composición ni los colores del original: si hay una prueba
            # clara de que es la misma imagen, vale tanto como todo lo demás junto.
            juntas = (juntas + notas[pruebas].max(axis=0)) / 2
        return dict(zip(vistas, juntas.tolist(), strict=True))

    def _por_significado(
        self, archivo: Archivo, contenidos: Mapping[str, Archivo], avisar: Avisar
    ) -> dict[str, float]:
        vectores = self.reconocer(contenidos.values(), avisar)
        propios = vectores.get(archivo.contenido)
        if propios is None:
            raise ErrorOperacion("No se ha podido leer este archivo.")
        # Dos imágenes cualesquiera ya se parecen a medias: solo dice algo lo que pasa de ahí.
        return {
            contenido: float(np.clip(2 * (propios @ v.T).max() - 1, 0, 1))
            for contenido, v in vectores.items()
        }

    def reconocer(
        self, archivos: Iterable[Archivo], avisar: Avisar = lambda *_: None
    ) -> dict[str, np.ndarray]:
        """Lo que aparece en cada uno, según CLIP. Lo que falta se calcula y se guarda."""
        from tamiz.semantica.incrustador import RedDeTexto, incrustar_archivos

        archivos, ajustes = list(archivos), self._ajustes.semantica
        with self._cerrojo:
            if self._red is None:
                avisar(0, 0, "Cargando el modelo")
                self._red = RedDeTexto(ajustes)
            vectores = incrustar_archivos(
                self._almacen, archivos, self._red.imagenes, ajustes.modelo_texto, ajustes,
                lambda van, total: avisar(van, total, "Reconociendo lo que aparece"),
            )
            self._irreconocibles |= {a.contenido for a in archivos} - vectores.keys()
        return vectores

    def sin_describir(self, contenidos: Collection[str]) -> set[str]:
        """Los que se mirarían la primera vez que haga falta. Los que no se pueden leer no cuentan."""
        return set(contenidos) - self._almacen.contenidos_incrustados(MODELO) - self._ilegibles

    def sin_reconocer(self, contenidos: Collection[str]) -> set[str]:
        ajustes = self._ajustes.semantica
        clave = f"{ajustes.modelo_texto}|{ajustes.fotogramas}"
        return set(contenidos) - self._almacen.contenidos_incrustados(clave) - self._irreconocibles

    def preparar(
        self, archivos: Iterable[Archivo], avisar: Avisar = lambda *_: None
    ) -> dict[str, Vista]:
        """Las vistas de los que se pueden leer. Las que faltan se calculan y se guardan."""
        por_contenido = {a.contenido: a for a in archivos if not a.error}
        with self._cerrojo:
            nuevos = por_contenido.keys() - self._vistas.keys() - self._ilegibles
            if nuevos:
                guardadas = self._almacen.incrustaciones(MODELO, nuevos)
                self._vistas |= {c: Vista.desde_bytes(datos) for c, datos in guardadas.items()}
                self._calcular([por_contenido[c] for c in nuevos - guardadas.keys()], avisar)
            return {c: self._vistas[c] for c in por_contenido if c in self._vistas}

    def _calcular(self, archivos: Sequence[Archivo], avisar: Avisar) -> None:
        if not archivos:
            return
        with ThreadPoolExecutor(max(2, (os.cpu_count() or 4) // 2)) as hilos:
            tareas = {hilos.submit(self._describir, a): a for a in archivos}
            try:
                for i, tarea in enumerate(as_completed(tareas), 1):
                    contenido, vista = tareas[tarea].contenido, tarea.result()
                    if vista is None:
                        self._ilegibles.add(contenido)
                    else:
                        self._vistas[contenido] = vista
                        self._almacen.guardar_incrustacion(contenido, MODELO, vista.a_bytes())
                    avisar(i, len(archivos), "Mirando los archivos por primera vez")
            except BaseException:
                hilos.shutdown(cancel_futures=True)
                raise

    def _describir(self, archivo: Archivo) -> Vista | None:
        firma = self._almacen.firma(archivo.contenido)
        if firma is None:
            return None
        ancho = archivo.metadatos.ancho if archivo.metadatos.ancho < LADO else LADO
        try:
            return describir(archivo, firma, leer_fotogramas(
                self._almacen.ruta_absoluta(archivo), archivo.tipo, _instantes(archivo), ancho
            ))
        except (ErrorMedio, cv2.error) as error:
            _log.warning("%s: %s", archivo.ruta, error)
            return None


def _instantes(archivo: Archivo) -> list[float]:
    duracion = archivo.metadatos.duracion
    if archivo.tipo == IMAGEN or duracion <= 0:
        return [0.0]
    cuantos = min(max(math.ceil(duracion / SEGUNDOS_POR_FOTOGRAMA), MIN_FOTOGRAMAS), MAX_FOTOGRAMAS)
    return [(i + 0.5) / cuantos * duracion for i in range(cuantos)]


def hay_ia() -> bool:
    from tamiz.semantica import faltan_para_ia

    return not faltan_para_ia()
