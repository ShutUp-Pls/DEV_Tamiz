"""Revisión visual en el navegador. Solo anota decisiones: nunca mueve ni borra archivos."""

from __future__ import annotations

import mimetypes
import threading
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

import cv2
from flask import Flask, Response, abort, jsonify, request, send_file

from tamiz import registro
from tamiz.alineacion import Relacion
from tamiz.almacen import Almacen, Archivo, Ficha
from tamiz.decision import CONSERVAR, DESCARTAR, REVISAR
from tamiz.errores import ErrorMedio
from tamiz.geometria import reducir
from tamiz.medios import leer_fotograma

LADO_MINIATURA = 480
ESTADOS = (CONSERVAR, DESCARTAR, REVISAR)
_ESTATICOS = Path(__file__).parent / "estaticos"
_log = registro.obtener("web")


def _resumir(numero: int, fichas: list[Ficha]) -> dict:
    portada = next((f for f in fichas if f.representante), fichas[0])
    return {
        "grupo": numero, "portada": portada.archivo.id, "archivos": len(fichas),
        "por_revisar": sum(f.estado == REVISAR for f in fichas),
        "tocado": any(f.manual for f in fichas),
        "recuperable": sum(f.archivo.tamano for f in fichas if f.estado == DESCARTAR),
    }


def _detallar(ficha: Ficha) -> dict:
    a = ficha.archivo
    return {
        "id": a.id, "ruta": a.ruta, "tipo": a.tipo, "tamano": a.tamano, "ancho": a.metadatos.ancho,
        "alto": a.metadatos.alto, "duracion": a.metadatos.duracion, "codec": a.metadatos.codec,
        "estado": ficha.estado, "motivo": ficha.motivo, "manual": ficha.manual,
        "representante": ficha.representante, "medicion": asdict(ficha.medicion),
    }


def _vincular(relacion: Relacion) -> dict:
    return {
        "a": relacion.a, "b": relacion.b, "tipo": relacion.tipo, "espejo": relacion.espejo,
        "segmentos": [asdict(s) for s in relacion.segmentos],
    }


def crear_app(almacen: Almacen, puerto: int) -> Flask:
    app = Flask(__name__, static_folder=str(_ESTATICOS), static_url_path="/estaticos")
    anfitriones = {f"127.0.0.1:{puerto}", f"localhost:{puerto}"}
    turno = threading.Semaphore(4)

    @app.before_request
    def proteger() -> None:
        # Sin esto, cualquier web abierta en el navegador podría leer o alterar el dataset.
        if request.host not in anfitriones:
            abort(403)
        origen = request.headers.get("Origin")
        if request.method == "POST" and origen not in {f"http://{a}" for a in anfitriones}:
            abort(403)

    @app.after_request
    def endurecer(respuesta: Response) -> Response:
        respuesta.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        respuesta.headers["X-Content-Type-Options"] = "nosniff"
        return respuesta

    def buscar_archivo(identificador: int) -> tuple[Archivo, Path]:
        archivo = almacen.archivo(identificador)
        ruta = almacen.ruta_absoluta(archivo) if archivo else None
        if archivo is None or ruta is None or not ruta.is_file():
            abort(404)
        return archivo, ruta

    def fichas_del_grupo(numero: int) -> list[Ficha]:
        return [f for f in almacen.fichas() if f.grupo == numero]

    @app.get("/")
    def inicio() -> Response:
        return send_file(_ESTATICOS / "revision.html")

    @app.get("/api/grupos")
    def grupos() -> Response:
        reunidos: dict[int, list[Ficha]] = defaultdict(list)
        for ficha in almacen.fichas():
            reunidos[ficha.grupo].append(ficha)
        return jsonify([
            _resumir(n, fichas) for n, fichas in reunidos.items()
            if len(fichas) > 1 or fichas[0].estado == REVISAR
        ])

    @app.get("/api/grupos/<int:numero>")
    def grupo(numero: int) -> Response:
        fichas = fichas_del_grupo(numero)
        if not fichas:
            abort(404)
        propios = {f.archivo.id for f in fichas}
        relaciones = [r for r in almacen.relaciones() if r.a in propios and r.b in propios]
        return jsonify({
            "grupo": numero, "archivos": [_detallar(f) for f in fichas],
            "relaciones": [_vincular(r) for r in relaciones],
        })

    @app.get("/medio/<int:identificador>")
    def medio(identificador: int) -> Response:
        archivo, ruta = buscar_archivo(identificador)
        genero = "video/" if archivo.tipo == "video" else "image/"
        tipo = mimetypes.guess_type(ruta.name)[0] or ""
        # La extensión puede mentir: nunca se sirve nada como HTML o SVG.
        if not tipo.startswith(genero) or "svg" in tipo:
            tipo = f"{genero}{'mp4' if genero == 'video/' else 'jpeg'}"
        return send_file(ruta, mimetype=tipo, conditional=True)

    @app.get("/miniatura/<int:identificador>")
    def miniatura(identificador: int) -> Response:
        archivo, ruta = buscar_archivo(identificador)
        guardada = almacen.directorio / "miniaturas" / f"{archivo.contenido}.jpg"
        if not guardada.is_file():
            guardada.parent.mkdir(exist_ok=True)
            try:
                with turno:
                    fotograma = leer_fotograma(ruta, archivo.tipo, archivo.metadatos.duracion / 3)
            except ErrorMedio:
                abort(404)
            _, datos = cv2.imencode(".jpg", reducir(fotograma, LADO_MINIATURA))
            guardada.write_bytes(datos.tobytes())
        return send_file(guardada, mimetype="image/jpeg", max_age=86400)

    @app.post("/api/decidir")
    def decidir() -> Response:
        datos = request.get_json()
        archivo, _ = buscar_archivo(int(datos["id"]))
        if datos["estado"] not in (*ESTADOS, None):
            abort(400)
        almacen.decidir(archivo.id, datos["estado"])
        return jsonify(ok=True)

    @app.post("/api/separar")
    def separar() -> Response:
        """«No es copia»: el próximo análisis no volverá a unirlo con este grupo."""
        archivo, _ = buscar_archivo(int(request.get_json()["id"]))
        ficha = next((f for f in almacen.fichas() if f.archivo.id == archivo.id), None)
        if ficha is None:
            abort(404)
        otros = {f.archivo.contenido for f in fichas_del_grupo(ficha.grupo)}
        almacen.separar(archivo.contenido, otros)
        almacen.decidir(archivo.id, CONSERVAR)
        return jsonify(ok=True)

    return app


def servir(almacen: Almacen, puerto: int) -> None:
    _log.info("Revisión en http://127.0.0.1:%d (Ctrl+C para salir)", puerto)
    crear_app(almacen, puerto).run("127.0.0.1", puerto, debug=False, threaded=True)
