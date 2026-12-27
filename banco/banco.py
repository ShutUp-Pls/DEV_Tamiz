#!/usr/bin/env python3
"""Banco de pruebas con verdad conocida.

Corta un video largo en escenas disjuntas, fabrica las variantes típicas de las redes
sociales y mide si el análisis las reagrupa. Las escenas comparten actores y
decorados, así que los negativos son difíciles.

    python banco/banco.py generar pelicula.mp4 /tmp/banco
    python banco/banco.py medir /tmp/banco
"""

from __future__ import annotations

import argparse
import random
import subprocess
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path

from tamiz import configuracion
from tamiz.almacen import COMPILADOS

MARCA = (
    "drawbox=x=iw*0.04:y=ih*0.05:w=iw*0.26:h=ih*0.11:color=white@0.85:t=fill,"
    "drawbox=x=iw*0.06:y=ih*0.075:w=iw*0.05:h=ih*0.06:color=black@0.9:t=fill,"
    "drawbox=x=iw*0.13:y=ih*0.075:w=iw*0.03:h=ih*0.06:color=red@0.9:t=fill,"
    "drawbox=x=iw*0.18:y=ih*0.075:w=iw*0.09:h=ih*0.02:color=black@0.9:t=fill,"
    "drawbox=x=iw*0.18:y=ih*0.11:w=iw*0.07:h=ih*0.02:color=black@0.9:t=fill"
)
BORROSO = (
    "split[a][b];[a]scale=720:1280,boxblur=30:3[f];"
    "[b]scale=720:-2[v];[f][v]overlay=(W-w)/2:(H-h)/2"
)
# La misma plantilla en todas las escenas: compartirla no debe convertirlas en copias.
PLANTILLA = (
    "scale=640:-2,pad=720:1280:40:560:color=0x24507a,"
    "drawbox=x=60:y=120:w=420:h=60:color=white:t=fill,drawbox=x=60:y=210:w=560:h=60:color=white:t=fill,"
    "drawbox=x=60:y=300:w=300:h=60:color=yellow:t=fill,drawbox=x=60:y=1000:w=600:h=180:color=red:t=fill,"
    "drawbox=x=100:y=1040:w=200:h=100:color=black:t=fill,drawbox=x=420:y=1040:w=160:h=60:color=white:t=fill"
)
VIDEO = {
    "original": ("null", 20),
    "baja": ("scale=480:-2", 33),
    "marca": (MARCA, 23),
    "recorte": ("crop=iw*0.8:ih*0.8:iw*0.14:ih*0.06", 24),
    "vertical": ("crop=trunc(ih*9/16/2)*2:ih,scale=406:720", 25),
    "borroso": (BORROSO, 25),
    "bandas": ("scale=720:-2,pad=720:1280:0:(oh-ih)/2:black", 25),
    "espejo": ("hflip", 24),
    "rapido": ("setpts=PTS/1.1", 24),
    "color": ("eq=contrast=1.25:brightness=0.06:saturation=1.5,hue=h=12", 24),
    "fps60": ("fps=60", 26),
    "plantilla": (PLANTILLA, 25),
    "zoom": ("crop=iw*0.5:ih*0.5:iw*0.25:ih*0.2,scale=960:-2", 24),
    "reescalado": ("scale=480:-2,scale=1280:-2:flags=bicubic", 20),
}
X264 = ("-c:v", "libx264", "-preset", "veryfast", "-threads", "2")
FRAGMENTOS = {"fragmento": (0.25, 0.75), "inicio": (0.0, 0.6), "final": (0.4, 1.0)}
IMAGEN = {
    "original": ("null", 2),
    "baja": ("scale=400:-2", 12),
    "marca": (MARCA, 4),
    "recorte": ("crop=iw*0.8:ih*0.8:iw*0.14:ih*0.06", 4),
    "espejo": ("hflip", 4),
    "cuadrada": ("crop=ih:ih", 4),
    "bandas": ("pad=iw:iw:0:(oh-ih)/2:white", 4),
}


def ffmpeg(*argumentos: str) -> None:
    orden = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-threads", "2", *argumentos]
    subprocess.run(orden, check=True)


def codificar(fuente: Path, inicio: float, dura: float, filtro: str, crf: int, salida: Path) -> None:
    ffmpeg(
        "-ss", f"{inicio:.3f}", "-t", f"{dura:.3f}", "-i", str(fuente), "-an", "-vf", filtro,
        *X264, "-crf", str(crf), "-pix_fmt", "yuv420p", str(salida),
    )


def generar(fuente: Path, destino: Path, escenas: int, desde: float, dura: float, semilla: int) -> None:
    """El nombre `NNN_variante` es la verdad: mismo NNN, mismo contenido. Las imágenes, 500 más."""
    azar = random.Random(semilla)
    destino.mkdir(parents=True)
    tareas: list[tuple] = []
    for n in range(escenas):
        inicio = desde + n * (dura + 0.5)
        original = destino / f"{n:03d}_original.mp4"
        tareas.append((codificar, fuente, inicio, dura, *VIDEO["original"], original))
        for nombre in azar.sample(sorted((VIDEO.keys() - {"original"}) | FRAGMENTOS.keys()), 5):
            salida = destino / f"{n:03d}_{nombre}.mp4"
            if nombre in FRAGMENTOS:
                a, b = FRAGMENTOS[nombre]
                tareas.append((codificar, fuente, inicio + a * dura, (b - a) * dura, "null", 24, salida))
            else:
                tareas.append((codificar, fuente, inicio, dura, *VIDEO[nombre], salida))
        instante = inicio + azar.uniform(0.2, 0.8) * dura
        for nombre in ["original", *azar.sample(sorted(IMAGEN.keys() - {"original"}), 3)]:
            filtro, calidad = IMAGEN[nombre]
            salida = destino / f"{n + 500:03d}_{nombre}.jpg"
            tareas.append((
                ffmpeg, "-ss", f"{instante:.3f}", "-i", str(fuente), "-frames:v", "1",
                "-vf", filtro, "-q:v", str(calidad), str(salida),
            ))
    for c in range(max(1, escenas // 9)):
        elegidas = azar.sample(range(escenas), 3)
        partes, etiquetas = [], ""
        for i, n in enumerate(elegidas):
            partes += ["-ss", f"{desde + n * (dura + 0.5) + 4:.3f}", "-t", "5", "-i", str(fuente)]
            etiquetas += f"[{i}:v:0]"
        tareas.append((
            ffmpeg, *partes, "-filter_complex", f"{etiquetas}concat=n=3:v=1[s]", "-map", "[s]",
            *X264, "-crf", "24", str(destino / f"9{c:02d}_compilacion.mp4"),
        ))
    with ThreadPoolExecutor(6) as hilos:
        for futuro in [hilos.submit(t[0], *t[1:]) for t in tareas]:
            futuro.result()
    sys.stdout.write(f"{len(tareas)} archivos en {destino}\n")


def escena(nombre: str) -> int:
    return int(nombre[:3]) % 500


def pares_acertados(prediccion: dict[str, object]) -> dict[str, object]:
    """Precisión y exhaustividad sobre pares; las compilaciones se cuentan aparte."""
    normales = sorted(n for n in prediccion if "compilacion" not in n)
    aciertos = falsos = perdidos = 0
    fallos: dict[str, int] = defaultdict(int)
    for x, y in combinations(normales, 2):
        real = escena(x) == escena(y)
        dicho = prediccion[x] == prediccion[y]
        aciertos += real and dicho
        falsos += dicho and not real
        if real and not dicho:
            perdidos += 1
            for nombre in (x, y):
                if "original" not in nombre:
                    fallos[Path(nombre).stem[4:] + Path(nombre).suffix] += 1
    precision = aciertos / max(1, aciertos + falsos)
    exhaustividad = aciertos / max(1, aciertos + perdidos)
    return {
        "precision": precision, "exhaustividad": exhaustividad,
        "f1": 2 * precision * exhaustividad / max(1e-9, precision + exhaustividad),
        "falsos": falsos, "perdidos": perdidos,
        "fallos": dict(sorted(fallos.items(), key=lambda x: -x[1])),
    }


def medir(destino: Path, neuronal: bool) -> None:
    from tamiz import registro
    from tamiz.almacen import Almacen
    from tamiz.analisis import Analizador
    from tamiz.indexado import indexar

    registro.configurar()
    almacen, ajustes = Almacen(destino), configuracion.cargar(destino)
    t0 = time.perf_counter()
    indexar(almacen, ajustes.extraccion)
    t1 = time.perf_counter()
    resumen = Analizador(almacen, ajustes).ejecutar(neuronal)
    t2 = time.perf_counter()
    fichas = almacen.fichas()
    r = pares_acertados({f.archivo.ruta: f.grupo for f in fichas})
    sys.stdout.write(
        f"indexar {t1 - t0:.1f} s, analizar {t2 - t1:.1f} s, {resumen.estados}\n"
        f"precision {r['precision']:.3f}  exhaustividad {r['exhaustividad']:.3f}  F1 {r['f1']:.3f}  "
        f"(pares falsos {r['falsos']}, perdidos {r['perdidos']})\n"
        f"perdidos por variante: {r['fallos']}\n"
    )
    grupos = defaultdict(list)
    for f in fichas:
        grupos[f.grupo].append(f)
    multiples = [g for g in grupos.values() if len(g) > 1]
    elegidas = defaultdict(int)
    for g in multiples:
        elegidas[next(f for f in g if f.representante).archivo.ruta[4:]] += 1
    descartados = [
        f.archivo.ruta for f in fichas
        if f.archivo.ruta.endswith("original.mp4") and f.sugerencia == "descartar"
    ]
    hallazgo = sum(f.grupo == COMPILADOS for f in fichas if "compilacion" in f.archivo.ruta)
    total = sum("compilacion" in f.archivo.ruta for f in fichas)
    sys.stdout.write(
        f"representantes: {dict(sorted(elegidas.items(), key=lambda x: -x[1]))}\n"
        f"originales descartados: {descartados}\ncompilados reconocidos: {hallazgo}/{total}\n"
    )


def principal() -> None:
    analizador = argparse.ArgumentParser(description=__doc__)
    ordenes = analizador.add_subparsers(dest="orden", required=True)
    g = ordenes.add_parser("generar")
    g.add_argument("fuente", type=Path)
    g.add_argument("destino", type=Path)
    g.add_argument("--escenas", type=int, default=36)
    g.add_argument("--desde", type=float, default=25.0)
    g.add_argument("--dura", type=float, default=14.0)
    g.add_argument("--semilla", type=int, default=1)
    m = ordenes.add_parser("medir")
    m.add_argument("destino", type=Path)
    m.add_argument("--neuronal", action="store_true")
    a = analizador.parse_args()
    if a.orden == "generar":
        generar(a.fuente, a.destino, a.escenas, a.desde, a.dura, a.semilla)
    else:
        medir(a.destino, a.neuronal)


if __name__ == "__main__":
    principal()
