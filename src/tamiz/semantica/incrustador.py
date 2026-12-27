"""Convierte fotogramas en vectores, con caché por contenido en el índice."""

from __future__ import annotations

import io
import os
import urllib.request
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import torch
from tqdm import tqdm

from tamiz import registro
from tamiz.almacen import Almacen, Archivo
from tamiz.configuracion import Semantica
from tamiz.errores import ErrorDependencia, ErrorMedio
from tamiz.geometria import reducir
from tamiz.medios import leer_fotogramas

LADO_COPIA = 288
MEDIA = (0.485, 0.456, 0.406)
DESVIACION = (0.229, 0.224, 0.225)
_log = registro.obtener("semantica")

Red = Callable[[Sequence[np.ndarray]], np.ndarray]


def dispositivo() -> str:
    return "cuda" if torch.cuda.is_available() else "cpu"


def _normalizar(vectores: torch.Tensor) -> np.ndarray:
    return torch.nn.functional.normalize(vectores.float(), dim=1).cpu().numpy()


def _descargar(direccion: str) -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "tamiz"
    destino = base / direccion.rsplit("/", 1)[-1]
    if not destino.is_file():
        base.mkdir(parents=True, exist_ok=True)
        _log.info("Descargando %s...", destino.name)
        parcial = destino.with_suffix(".parcial")
        try:
            urllib.request.urlretrieve(direccion, parcial)
        except OSError as error:
            raise ErrorDependencia(f"No se pudo descargar {direccion}: {error}") from error
        parcial.replace(destino)
    return destino


def cargar_red_de_copia(ajustes: Semantica) -> Red:
    """SSCD: entrenada para detectar copias manipuladas, no para reconocer objetos."""
    fuente = ajustes.modelo_copia
    ruta = _descargar(fuente) if "://" in fuente else Path(fuente)
    red = torch.jit.load(str(ruta), map_location=dispositivo()).eval()
    media = torch.tensor(MEDIA).view(3, 1, 1)
    desviacion = torch.tensor(DESVIACION).view(3, 1, 1)

    @torch.inference_mode()
    def incrustar(fotogramas: Sequence[np.ndarray]) -> np.ndarray:
        cuadrados = np.stack([
            cv2.resize(f, (LADO_COPIA, LADO_COPIA), interpolation=cv2.INTER_AREA)[:, :, ::-1]
            for f in fotogramas
        ])
        lote = torch.from_numpy(cuadrados.copy()).permute(0, 3, 1, 2).float() / 255
        return _normalizar(red(((lote - media) / desviacion).to(dispositivo())))

    return incrustar


class RedDeTexto:
    """CLIP: sitúa imágenes y frases en el mismo espacio."""

    def __init__(self, ajustes: Semantica) -> None:
        from transformers import CLIPModel, CLIPProcessor

        self._red = CLIPModel.from_pretrained(ajustes.modelo_texto).to(dispositivo()).eval()
        self._procesador = CLIPProcessor.from_pretrained(ajustes.modelo_texto)

    @torch.inference_mode()
    def imagenes(self, fotogramas: Sequence[np.ndarray]) -> np.ndarray:
        rgb = [f[:, :, ::-1].copy() for f in fotogramas]
        entrada = self._procesador(images=rgb, return_tensors="pt").to(dispositivo())
        return self._vectores(self._red.get_image_features(**entrada))

    @torch.inference_mode()
    def textos(self, frases: Sequence[str]) -> np.ndarray:
        entrada = self._procesador(
            text=list(frases), return_tensors="pt", padding=True, truncation=True
        ).to(dispositivo())
        return self._vectores(self._red.get_text_features(**entrada))

    @staticmethod
    def _vectores(salida: object) -> np.ndarray:
        # Según la versión, transformers devuelve el tensor o un objeto que lo envuelve.
        return _normalizar(getattr(salida, "pooler_output", salida))


def instantes_de(archivo: Archivo, cantidad: int) -> list[float]:
    duracion = archivo.metadatos.duracion
    if duracion <= 0:
        return [0.0]
    cantidad = min(cantidad, max(1, int(duracion * 2)))
    return [round((i + 0.5) / cantidad * duracion, 2) for i in range(cantidad)]


def leer_muestras(ruta: Path, archivo: Archivo, cantidad: int) -> list[np.ndarray]:
    crudos = leer_fotogramas(ruta, archivo.tipo, instantes_de(archivo, cantidad))
    return [reducir(f, 640) for f in crudos]


def incrustar_archivos(
    almacen: Almacen, archivos: Iterable[Archivo], red: Red, modelo: str, ajustes: Semantica,
    avisar: Callable[[int, int], None] = lambda *_: None,
) -> dict[str, np.ndarray]:
    """Matriz (fotogramas, dimensión) de cada contenido legible.

    `avisar` recibe cuántos van y de cuántos, si hay que calcular alguna.
    """
    clave = f"{modelo}|{ajustes.fotogramas}"
    por_contenido = {a.contenido: a for a in archivos if not a.error}
    listas = {
        contenido: np.load(io.BytesIO(datos)).astype(np.float32)
        for contenido, datos in almacen.incrustaciones(clave).items() if contenido in por_contenido
    }
    faltan = [a for contenido, a in por_contenido.items() if contenido not in listas]

    def muestrear(archivo: Archivo) -> list[np.ndarray]:
        try:
            return leer_muestras(almacen.ruta_absoluta(archivo), archivo, ajustes.fotogramas)
        except ErrorMedio as error:
            _log.warning("%s: %s", archivo.ruta, error)
            return []

    with ThreadPoolExecutor(max(2, (os.cpu_count() or 4) // 2)) as hilos:
        # De 64 en 64: `map` leería todos los archivos por delante de la GPU.
        for i in tqdm(range(0, len(faltan), 64), desc="Incrustando", disable=not faltan):
            avisar(i, len(faltan))
            tanda = faltan[i : i + 64]
            muestras = list(hilos.map(muestrear, tanda))
            fotogramas = [f for m in muestras for f in m]
            if not fotogramas:
                continue
            vectores = np.concatenate([
                red(fotogramas[j : j + ajustes.lote])
                for j in range(0, len(fotogramas), ajustes.lote)
            ])
            fin = 0
            for archivo, propias in zip(tanda, muestras, strict=True):
                inicio, fin = fin, fin + len(propias)
                if propias:
                    listas[archivo.contenido] = vectores[inicio:fin]
                    memoria = io.BytesIO()
                    np.save(memoria, vectores[inicio:fin].astype(np.float16))
                    almacen.guardar_incrustacion(archivo.contenido, clave, memoria.getvalue())
    return listas
