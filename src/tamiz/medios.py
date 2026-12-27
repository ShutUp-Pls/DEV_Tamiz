"""Única puerta de entrada a los archivos: tipo, metadatos y fotogramas."""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from tamiz.errores import ErrorDependencia, ErrorMedio

IMAGEN = "imagen"
VIDEO = "video"
LADO_HUELLA = 128
TIEMPO_LIMITE_S = 1800
SALTO_RENTABLE_S = 6.0
MARGEN_SIN_INDICE_S = 15.0

try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ImportError:
    pass

Image.MAX_IMAGE_PIXELS = 400_000_000

_FIRMAS_IMAGEN = (
    b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"BM", b"II*\x00", b"MM\x00*",
    b"\x00\x00\x00\x0cjP", b"\x00\x00\x01\x00", b"8BPS",
)
_FIRMAS_VIDEO = (
    b"\x1aE\xdf\xa3", b"\x00\x00\x01\xba", b"\x00\x00\x01\xb3", b"FLV\x01",
    b"\x30\x26\xb2\x75\x8e\x66\xcf\x11", b"OggS", b".RMF",
)
_MARCAS_IMAGEN = (b"heic", b"heix", b"hevc", b"mif1", b"msf1", b"avif", b"avis")


@dataclass
class Metadatos:
    ancho: int = 0
    alto: int = 0
    duracion: float = 0.0
    fps: float = 0.0
    bitrate: float = 0.0
    codec: str = ""


def comprobar_ffmpeg() -> None:
    for programa in ("ffmpeg", "ffprobe"):
        if shutil.which(programa) is None:
            raise ErrorDependencia(f"No se encuentra '{programa}'. Instala ffmpeg.")


def detectar_tipo(ruta: Path) -> str | None:
    """Decide por contenido y no por extensión: el scraping miente en los nombres."""
    try:
        with ruta.open("rb") as archivo:
            cabecera = archivo.read(400)
    except OSError:
        return None
    if cabecera.startswith((b"GIF87a", b"GIF89a")):
        return _tipo_de_gif(ruta)
    if cabecera[:4] == b"RIFF":
        return {b"WEBP": IMAGEN, b"AVI ": VIDEO}.get(cabecera[8:12])
    if cabecera[4:8] == b"ftyp":
        return IMAGEN if cabecera[8:12] in _MARCAS_IMAGEN else VIDEO
    if cabecera[4:8] in (b"moov", b"mdat", b"wide", b"free"):
        return VIDEO
    if cabecera.startswith(_FIRMAS_IMAGEN):
        return IMAGEN
    if cabecera.startswith(_FIRMAS_VIDEO):
        return VIDEO
    es_ts = cabecera[:1] == b"\x47" and cabecera[188:189] == b"\x47"
    es_m2ts = cabecera[4:5] == b"\x47" and cabecera[196:197] == b"\x47"
    return VIDEO if es_ts or es_m2ts else None


def _tipo_de_gif(ruta: Path) -> str | None:
    try:
        with Image.open(ruta) as imagen:
            return VIDEO if getattr(imagen, "n_frames", 1) > 1 else IMAGEN
    except (OSError, ValueError, EOFError):
        return None


def abrir_imagen(ruta: Path) -> Image.Image:
    """RGB, con la orientación EXIF aplicada y la transparencia sobre blanco."""
    try:
        with Image.open(ruta) as original:
            imagen = ImageOps.exif_transpose(original)
            if imagen.mode in ("RGBA", "LA", "PA") or "transparency" in imagen.info:
                imagen = imagen.convert("RGBA")
                fondo = Image.new("RGBA", imagen.size, "white")
                imagen = Image.alpha_composite(fondo, imagen)
            return imagen.convert("RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
        raise ErrorMedio(f"imagen ilegible ({type(error).__name__})") from error


def _numero(*valores: object) -> float:
    for valor in valores:
        try:
            return float(valor)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
    return 0.0


def _fraccion(texto: str | None) -> float:
    numerador, _, denominador = (texto or "0/1").partition("/")
    divisor = _numero(denominador or 1)
    return _numero(numerador) / divisor if divisor else 0.0


def sondear_video(ruta: Path) -> Metadatos:
    orden = [
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-print_format", "json",
        "-show_streams", "-show_format", f"file:{ruta}",
    ]
    try:
        salida = subprocess.run(orden, capture_output=True, timeout=60, check=False).stdout
        datos = json.loads(salida or b"{}")
        flujo = datos["streams"][0]
    except (subprocess.TimeoutExpired, json.JSONDecodeError, KeyError, IndexError) as error:
        raise ErrorMedio("sin pista de video legible") from error
    formato = datos.get("format", {})
    ancho, alto = int(flujo.get("width") or 0), int(flujo.get("height") or 0)
    if _rotacion(flujo) % 180 == 90:
        ancho, alto = alto, ancho
    return Metadatos(
        ancho=ancho,
        alto=alto,
        duracion=_numero(flujo.get("duration"), formato.get("duration")),
        fps=_fraccion(flujo.get("avg_frame_rate")) or _fraccion(flujo.get("r_frame_rate")),
        bitrate=_numero(flujo.get("bit_rate"), formato.get("bit_rate")),
        codec=str(flujo.get("codec_name", "")),
    )


def tiene_sonido(ruta: Path) -> bool:
    orden = [
        "ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_type",
        "-of", "csv=p=0", f"file:{ruta}",
    ]
    try:
        return bool(subprocess.run(orden, capture_output=True, timeout=60, check=False).stdout.strip())
    except subprocess.TimeoutExpired as error:
        raise ErrorMedio("tiempo de lectura agotado") from error


def _rotacion(flujo: dict) -> int:
    for dato in flujo.get("side_data_list", []):
        if "rotation" in dato:
            return abs(int(_numero(dato["rotation"])))
    return 0


def miniaturas_imagen(ruta: Path) -> tuple[np.ndarray, Metadatos]:
    imagen = abrir_imagen(ruta)
    ancho, alto = imagen.size
    gris = np.asarray(imagen.convert("L"))
    miniatura = cv2.resize(gris, (LADO_HUELLA, LADO_HUELLA), interpolation=cv2.INTER_AREA)
    return miniatura[None], Metadatos(ancho=ancho, alto=alto, codec=ruta.suffix.lower().lstrip("."))


def miniaturas_video(
    ruta: Path, fps: float, max_muestras: int, hwaccel: str = ""
) -> tuple[np.ndarray, float, Metadatos]:
    """Fotogramas grises cuadrados muestreados por tiempo, no por índice.

    Muestrear por tiempo hace comparables copias con distinta tasa de fotogramas.
    """
    metadatos = sondear_video(ruta)
    if metadatos.duracion * fps > max_muestras:
        fps = max_muestras / metadatos.duracion
    crudo = _volcar_grises(ruta, fps, max_muestras, hwaccel)
    if hwaccel and len(crudo) < LADO_HUELLA**2:
        crudo = _volcar_grises(ruta, fps, max_muestras, "")
    cantidad = len(crudo) // LADO_HUELLA**2
    if cantidad == 0:
        raise ErrorMedio("sin fotogramas decodificables")
    forma = (cantidad, LADO_HUELLA, LADO_HUELLA)
    fotogramas = np.frombuffer(crudo, np.uint8, cantidad * LADO_HUELLA**2).reshape(forma)
    metadatos.duracion = metadatos.duracion or cantidad / fps
    return fotogramas, fps, metadatos


def _volcar_grises(ruta: Path, fps: float, maximo: int, hwaccel: str) -> bytes:
    aceleracion = ["-hwaccel", hwaccel] if hwaccel else []
    filtro = f"fps={fps:.6f}:round=near,scale={LADO_HUELLA}:{LADO_HUELLA}:flags=area,format=gray"
    orden = [
        "ffmpeg", "-v", "error", "-nostdin", "-threads", "2", *aceleracion,
        "-i", f"file:{ruta}", "-map", "0:v:0", "-vf", filtro,
        "-frames:v", str(maximo), "-f", "rawvideo", "-",
    ]
    try:
        return subprocess.run(
            orden, capture_output=True, timeout=TIEMPO_LIMITE_S, check=False
        ).stdout
    except subprocess.TimeoutExpired as error:
        raise ErrorMedio("tiempo de decodificación agotado") from error


def saltar(ruta: Path, inicio: float) -> tuple[list[str], float]:
    """La entrada de ffmpeg para leer desde `inicio`, y los segundos que sobran por delante.

    TS y MPEG no llevan índice: al saltar se cae en cualquier punto y no hay imagen hasta el siguiente
    fotograma clave. Se entra con margen y quien llama descarta lo que sobra.
    """
    with ruta.open("rb") as archivo:
        cabecera = archivo.read(5)
    es_ts = b"\x47" in (cabecera[:1], cabecera[4:5])
    sin_indice = es_ts or cabecera.startswith(b"\x00\x00\x01\xba")
    entrada = max(0.0, inicio - MARGEN_SIN_INDICE_S) if sin_indice else inicio
    return ["-ss", f"{entrada:.3f}", "-i", f"file:{ruta}"], inicio - entrada


def leer_fotogramas(
    ruta: Path, tipo: str, segundos: Sequence[float], ancho: int = 0
) -> list[np.ndarray]:
    """Fotogramas BGR, uno por cada instante (en orden creciente).

    Van a resolución nativa salvo que se pida otro `ancho`, para leer muchos sin llenar la memoria.

    Los instantes cercanos se leen en una sola pasada: buscar cada uno por separado
    obliga a decodificar varias veces desde el mismo fotograma clave.
    """
    if tipo == IMAGEN:
        imagen = cv2.cvtColor(np.asarray(abrir_imagen(ruta)), cv2.COLOR_RGB2BGR)
        return [imagen] * len(segundos)
    fotogramas: list[np.ndarray] = []
    tanda: list[float] = []
    for segundo in [*segundos, float("inf")]:
        if tanda and segundo - tanda[-1] > SALTO_RENTABLE_S:
            leidos = _leer_tanda(ruta, tanda, ancho)
            if len(leidos) != len(tanda):
                leidos = [f for t in tanda for f in _leer_tanda(ruta, [t], ancho)]
            if len(leidos) != len(tanda):
                raise ErrorMedio(f"no se pudo leer algún fotograma en {tanda}")
            fotogramas += leidos
            tanda = []
        tanda.append(segundo)
    return fotogramas


def _leer_tanda(ruta: Path, segundos: Sequence[float], ancho: int) -> list[np.ndarray]:
    inicio = max(0.0, segundos[0])
    entrada, sobra = saltar(ruta, inicio)
    inicio -= sobra
    # El primer fotograma a partir de cada instante.
    condicion = "+".join(
        f"gte(t,{t - inicio:.3f})*(isnan(prev_selected_t)+lt(prev_selected_t,{t - inicio:.3f}))"
        for t in segundos
    )
    orden = [
        "ffmpeg", "-v", "error", "-nostdin", "-threads", "1", *entrada,
        "-map", "0:v:0", "-vf", f"select='{condicion}'" + (f",scale={ancho}:-2" if ancho else ""),
        "-fps_mode", "passthrough", "-frames:v", str(len(segundos)),
        "-f", "image2pipe", "-c:v", "bmp", "-pix_fmt", "bgr24", "-",
    ]
    try:
        crudo = subprocess.run(orden, capture_output=True, timeout=120, check=False).stdout
    except subprocess.TimeoutExpired as error:
        raise ErrorMedio("tiempo de lectura agotado") from error
    fotogramas = []
    while crudo[:2] == b"BM":
        tamano = int.from_bytes(crudo[2:6], "little")
        fotograma = cv2.imdecode(np.frombuffer(crudo[:tamano], np.uint8), cv2.IMREAD_COLOR)
        if fotograma is None:
            break
        fotogramas.append(fotograma)
        crudo = crudo[tamano:]
    return fotogramas


def leer_fotograma(ruta: Path, tipo: str, segundo: float = 0.0) -> np.ndarray:
    return leer_fotogramas(ruta, tipo, [segundo])[0]


def fps_reales(
    ruta: Path, metadatos: Metadatos, ventana_s: float = 2.5, centro: float | None = None
) -> float:
    """Fotogramas únicos por segundo: delata los 60 fps inflados duplicando cuadros.

    Se miran los de alrededor de `centro` o, si no se dice, los de la mitad del video.
    """
    ventana = min(ventana_s, metadatos.duracion or ventana_s)
    centro = metadatos.duracion / 2 if centro is None else centro
    inicio = max(0.0, min(centro - ventana / 2, metadatos.duracion - ventana))
    entrada, sobra = saltar(ruta, inicio)
    orden = [
        "ffmpeg", "-v", "error", "-nostdin", "-threads", "1", *entrada, "-map", "0:v:0",
        "-vf", f"trim=start={sobra:.3f}:duration={ventana:.3f},scale=320:-2,mpdecimate",
        "-fps_mode", "passthrough", "-f", "null", "-progress", "pipe:1", "-",
    ]
    try:
        salida = subprocess.run(orden, capture_output=True, timeout=120, text=True, check=False)
    except subprocess.TimeoutExpired:
        return metadatos.fps
    cuentas = [int(x[6:]) for x in salida.stdout.splitlines() if x.startswith("frame=")]
    if not cuentas or cuentas[-1] == 0 or ventana <= 0:
        return metadatos.fps
    return min(metadatos.fps or cuentas[-1] / ventana, cuentas[-1] / ventana)
