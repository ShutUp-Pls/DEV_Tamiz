"""Revisión visual en el navegador.

Solo tocan el dataset limpiar, que manda archivos a la papelera; recortar y extraer, que los crean o
sustituyen uno dejando el original en la papelera, y llevar las carpetas al disco, que los mueve a ellas
mientras esté activado.
"""

from __future__ import annotations

import json
import mimetypes
import queue
import threading
from collections.abc import Callable, Iterator
from dataclasses import asdict
from pathlib import Path

import cv2
from flask import Flask, Response, abort, jsonify, request, send_file

from tamiz import (
    apertura,
    carpetas,
    clips,
    compilados,
    cotejo,
    disco,
    explicacion,
    grupos,
    parecidos,
    registro,
    relevo,
    reproduccion,
)
from tamiz.almacen import Almacen, Archivo, Ficha
from tamiz.circuito import Circuito
from tamiz.compilados import Cobertura
from tamiz.configuracion import Configuracion
from tamiz.decision import CONSERVAR, DESCARTAR, desglosar_motivo
from tamiz.errores import ErrorMedio, ErrorOperacion, ErrorTamiz
from tamiz.geometria import reducir
from tamiz.grupos import Grupo
from tamiz.medios import VIDEO, leer_fotograma

LADO_MINIATURA = 480
MAX_TROZO = 1 << 20
_ESTATICOS = Path(__file__).parent / "estaticos"
_log = registro.obtener("web")


def _miniatura(archivo: Archivo, segundo: float | None = None) -> str:
    """Dirección propia de cada contenido: el navegador la guarda, y los números se reutilizan.

    Al rehacer el índice o abrir otro dataset, un mismo número pasa a ser otro archivo.
    """
    momento = "" if segundo is None else f"/{round(10 * segundo)}"
    return f"/miniatura/{archivo.id}/{archivo.contenido}{momento}"


def _resumir(grupo: Grupo) -> dict:
    portada = next((f for f in grupo.fichas if f.representante), next(iter(grupo.fichas), None))
    return {
        "grupo": grupo.numero, "nombre": grupo.nombre, "tipo": grupo.tipo,
        "portada": portada and _miniatura(portada.archivo), "archivos": len(grupo.fichas),
        "desactualizado": grupo.desactualizado, "fijado": grupo.fijado,
        "porDefecto": grupo.por_defecto, "enEspera": grupo.en_espera, "sobran": len(grupo.sobrantes),
        "recuperable": sum(f.archivo.tamano for f in grupo.sobrantes),
        "carpeta": grupo.carpeta, "padre": grupo.padre, "lugar": grupo.lugar,
        # Para el buscador: se puede recordar un archivo y no el nombre de su grupo.
        "rutas": [f.archivo.ruta for f in grupo.fichas], "ids": [f.archivo.id for f in grupo.fichas],
    }


def _senalar(grupo: Grupo, ficha: Ficha) -> dict:
    """Qué se dice de un archivo con símbolos: por qué se conserva y qué compilados lo necesitan.

    Donde no se compite no hay sugerencias, pero que un compilado lo necesite sigue siendo cierto.
    """
    razones = [] if grupo.en_espera or ficha.sugerencia != CONSERVAR else desglosar_motivo(ficha.motivo)
    return {
        "sugerido": ficha.conviene and not grupo.en_espera,
        "senas": [{"clase": clase, "texto": texto} for clase, texto in razones],
        "usos": [asdict(u) | {"texto": u.texto} for u in ficha.usos],
    }


def _detallar(grupo: Grupo, ficha: Ficha, cifras: list[dict]) -> dict:
    a, m = ficha.archivo, ficha.medicion
    return {
        "id": a.id, "ruta": a.ruta, "miniatura": _miniatura(a), "tipo": a.tipo, "tamano": a.tamano,
        "ancho": a.metadatos.ancho, "alto": a.metadatos.alto,
        "duracion": a.metadatos.duracion, "fps": a.metadatos.fps, "codec": a.metadatos.codec,
        "enEspera": grupo.en_espera, **_senalar(grupo, ficha),
        "motivo": "" if grupo.en_espera else ficha.razon,
        "descartado": ficha.descartado, "representante": ficha.representante, "cifras": cifras,
        "medicion": {
            "puntaje": m.puntaje, "detalle": m.detalle, "superposicion": m.superposicion,
            "encuadre": m.encuadre, "relleno": m.relleno, "alterada": m.alterada,
        },
    }


def _trazar_compilado(c: Cobertura, todos: dict[int, Grupo]) -> dict:
    """El compilado como línea de tiempo: sus secciones y, aparte, cada video que cubre alguna."""
    propio = c.ficha.archivo
    fuentes = []
    for f in c.fuentes:
        a, grupo = f.ficha.archivo, todos[f.ficha.grupo]
        suyas, ajenas = compilados.enfrentar(c.ficha, f.ficha)
        fuentes.append({
            "id": a.id, "ruta": a.ruta, "miniatura": _miniatura(a), "ancho": a.metadatos.ancho,
            "alto": a.metadatos.alto, "grupo": grupo.numero, "nombre": grupo.nombre,
            "tipo": a.tipo, "duracion": a.metadatos.duracion, "fps": a.metadatos.fps,
            "codec": a.metadatos.codec, **_senalar(grupo, f.ficha),
            "espejo": f.espejo, "segundos": f.segundos, "tramos": [asdict(x) for x in f.tramos],
            "cifras": ajenas, "cifrasDelCompilado": suyas,
        })
    return {
        "id": propio.id, "completo": c.completo, "cubierto": c.cubierto, "falta": c.falta,
        "huecos": c.huecos, "fuentes": fuentes,
        "secciones": [
            asdict(s) | {"miniatura": _miniatura(propio, (s.inicio + s.fin) / 2)} for s in c.secciones
        ],
    }


def _acotar_rango() -> None:
    """Convierte «desde aquí hasta el final» en un trozo corto; el navegador pide luego el siguiente.

    Los navegadores abren seis conexiones por servidor y un video retiene la suya mientras
    dure la respuesta: sin esto, el séptimo de un grupo se quedaría esperando.
    """
    rango = request.range
    if rango and rango.units == "bytes" and len(rango.ranges) == 1:
        inicio, fin = rango.ranges[0]
        if inicio >= 0 and fin is None:
            request.environ["HTTP_RANGE"] = f"bytes={inicio}-{inicio + MAX_TROZO - 1}"


def _contar_avance(tarea: Callable[[Callable[..., None]], dict]) -> Response:
    """Responde mientras trabaja: una línea JSON por cada paso y, al final, el resultado o el error.

    La tarea va en su propio hilo. Si se cierra la página acaba igual, sin dejar nada a medias.
    """
    lineas: queue.SimpleQueue[dict | None] = queue.SimpleQueue()

    def trabajar() -> None:
        try:
            lineas.put({"hecho": tarea(lambda **paso: lineas.put(paso))})
        except ErrorTamiz as error:
            lineas.put({"error": str(error)})
        except Exception:
            _log.exception("Ha fallado una tarea larga")
            lineas.put({"error": "Algo ha fallado. El detalle está en el registro de Tamiz."})
        lineas.put(None)

    def escribir() -> Iterator[str]:
        while (linea := lineas.get()) is not None:
            yield json.dumps(linea) + "\n"

    threading.Thread(target=trabajar, daemon=True).start()
    return Response(escribir(), mimetype="application/x-ndjson")


def crear_app(
    almacen: Almacen, puerto: int, ajustes: Configuracion | None = None,
    releer: Callable[[], Configuracion] | None = None,
) -> Flask:
    """`releer` vuelve a leer los ajustes, por si alguien los cambia con la revisión abierta."""
    ajustes = ajustes or Configuracion()
    app = Flask(__name__, static_folder=str(_ESTATICOS), static_url_path="/estaticos")
    anfitriones = {f"127.0.0.1:{puerto}", f"localhost:{puerto}"}
    # Los videos se piden por el otro nombre de este mismo servidor (véase `pistas.js`).
    medios = " ".join(sorted(f"http://{a}" for a in anfitriones))
    politica = (
        f"default-src 'self'; media-src blob: {medios}; connect-src 'self' {medios}; "
        "frame-ancestors 'none'"
    )
    turno = threading.Semaphore(4)
    edicion = threading.Lock()
    buscador = parecidos.Buscador(almacen, ajustes)
    fuera_de_sitio: list[str] = []

    def llevar_al_disco(avisar: disco.Avisar = lambda *_: None) -> disco.Resultado:
        """Tras cada cambio en la jerarquía, con el cerrojo tomado. Lo que falle no deshace el cambio."""
        hecho = disco.sincronizar(almacen, avisar)
        fuera_de_sitio[:] = hecho.fallidos
        return hecho

    circuito = Circuito(
        almacen, ajustes, buscador, edicion, llevar_al_disco, fuera_de_sitio, releer,
    )
    app.extensions["circuito"] = circuito

    def llevar_lo_creado(rutas: list[str]) -> list[str]:
        """Los archivos nuevos también van a su carpeta. Devuelve dónde han quedado."""
        with edicion:
            creados = [almacen.archivo_por_ruta(r) for r in rutas]
            llevar_al_disco()
            return [almacen.archivo(a.id).ruta for a in creados if a]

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
        respuesta.headers["Content-Security-Policy"] = politica
        respuesta.headers["X-Content-Type-Options"] = "nosniff"
        origen = request.headers.get("Origin")
        if request.endpoint == "trozo" and origen in {f"http://{a}" for a in anfitriones}:
            respuesta.headers["Access-Control-Allow-Origin"] = origen
        return respuesta

    def buscar_archivo(identificador: int) -> tuple[Archivo, Path]:
        archivo = almacen.archivo(identificador)
        ruta = almacen.ruta_absoluta(archivo) if archivo else None
        if archivo is None or ruta is None or not ruta.is_file():
            abort(404)
        return archivo, ruta

    @app.errorhandler(ErrorOperacion)
    @app.errorhandler(ErrorMedio)
    def explicar(error: ErrorOperacion | ErrorMedio) -> tuple[Response, int]:
        return jsonify(error=str(error)), 409

    @app.get("/")
    def inicio() -> Response:
        return send_file(_ESTATICOS / "revision.html")

    @app.get("/api/grupos")
    def listar() -> Response:
        return jsonify([_resumir(g) for g in grupos.todos(almacen).values() if g.a_la_vista])

    @app.get("/api/grupos/<int(signed=True):numero>")
    def detallar(numero: int) -> Response:
        todos = grupos.todos(almacen)
        grupo = todos.get(numero)
        if grupo is None:
            abort(404)
        marcados = {f.archivo.id for f in grupo.fichas if f.descartado}
        relevo.sin_contar(almacen, grupo, marcados, ajustes.decision)
        coberturas = {}
        if grupo.de_compilados:
            coberturas = compilados.cubrir(
                almacen, grupo.fichas, [f for g in todos.values() for f in g.fichas]
            )
        trazado = grupos.trazar(almacen, grupo)
        cifras = {x["id"]: x["cifras"] for x in trazado}
        return jsonify({
            "grupo": numero, "nombre": grupo.nombre, "tipo": grupo.tipo, "enEspera": grupo.en_espera,
            "carpeta": grupo.carpeta, "dentro": sum(g.padre == numero for g in todos.values()),
            "archivos": [_detallar(grupo, f, cifras[f.archivo.id]) for f in grupo.fichas],
            "compilados": [_trazar_compilado(c, todos) for c in coberturas.values()],
            "pistas": trazado if grupo.tipo in (VIDEO, grupos.MIXTO) else [],
            "fiable": not grupos.sin_respaldo(almacen, grupo),
        })

    @app.post("/api/grupos")
    def crear() -> Response:
        with edicion:
            return jsonify(grupo=grupos.crear(almacen))

    @app.post("/api/carpetas")
    def agrupar() -> Response:
        with edicion:
            numero = carpetas.crear(almacen, [int(n) for n in request.get_json()["grupos"]])
            llevar_al_disco()
        return jsonify(grupo=numero)

    @app.post("/api/colocar")
    def colocar() -> Response:
        """Mete grupos en una carpeta, los saca de ella o los cambia de sitio en la lista."""
        datos = request.get_json()
        movidos = [int(n) for n in datos["grupos"]]
        with edicion:
            if datos.get("carpeta") is not None:
                carpetas.meter(almacen, movidos, int(datos["carpeta"]))
            elif datos.get("sacar") is True:
                carpetas.sacar(almacen, movidos)
            if datos.get("orden") is not None:
                carpetas.ordenar(almacen, movidos, [int(n) for n in datos["orden"]])
            llevar_al_disco()
        return jsonify(ok=True)

    @app.get("/api/disco")
    def ver_disco() -> Response:
        return jsonify(aplicadas=disco.aplicadas(almacen), fallidos=fuera_de_sitio)

    @app.post("/api/disco")
    def aplicar_en_disco() -> Response:
        activar = request.get_json()["aplicar"] is True

        def aplicar(avisar: Callable[..., None]) -> dict:
            with edicion:
                disco.activar(almacen, activar)
                hecho = llevar_al_disco(
                    lambda van, total: avisar(parte=van / max(total, 1), van=van, total=total)
                )
            return asdict(hecho)

        return _contar_avance(aplicar)

    @app.post("/api/grupos/<int(signed=True):numero>/<accion>")
    def editar(numero: int, accion: str) -> Response:
        with edicion:
            if accion == "renombrar":
                grupos.renombrar(almacen, numero, str(request.get_json()["nombre"]))
            elif accion == "fijar":
                grupos.fijar(almacen, numero, request.get_json().get("fijado") is True)
            elif accion == "eliminar":
                grupos.eliminar(almacen, numero)
            else:
                abort(404)
            if accion in ("renombrar", "eliminar"):
                llevar_al_disco()
        return jsonify(ok=True)

    @app.post("/api/grupos/<int(signed=True):numero>/limpiar")
    def limpiar(numero: int) -> Response:
        datos = request.get_json()
        with edicion:
            hecho = grupos.limpiar(
                almacen, numero, [int(i) for i in datos["archivos"]], datos.get("vaciar") is True,
                datos.get("directos") is True, ajustes.decision,
            )
        return jsonify(asdict(hecho))

    @app.get("/api/archivos/<int:identificador>/calculo")
    def calculo(identificador: int) -> Response:
        return jsonify(explicacion.explicar(almacen, identificador, ajustes))

    @app.post("/api/archivos/<int:identificador>/abrir")
    def abrir(identificador: int) -> Response:
        archivo, ruta = buscar_archivo(identificador)
        apertura.abrir(ruta, archivo.tipo)
        return jsonify(ok=True)

    @app.get("/api/archivos/<int:identificador>/criterios")
    def criterios(identificador: int) -> Response:
        """Según qué se pueden ordenar los grupos por su parecido con este archivo."""
        archivo, _ = buscar_archivo(identificador)
        return jsonify(criterios=buscador.criterios(archivo), ia=parecidos.hay_ia())

    @app.post("/api/archivos/<int:identificador>/parecidos")
    def ordenar_por_parecido(identificador: int) -> Response:
        archivo, _ = buscar_archivo(identificador)
        criterio = str(request.get_json()["criterio"])

        def ordenar(avisar: Callable[..., None]) -> dict:
            return {"grupos": buscador.ordenar(archivo, criterio, lambda van, total, texto: avisar(
                parte=van / total if total else None, van=van, total=total, texto=texto,
            ))}

        return _contar_avance(ordenar)

    @app.post("/api/mover")
    def mover() -> Response:
        datos = request.get_json()
        destino = datos.get("grupo")
        with edicion:
            numero = grupos.mover_varios(
                almacen, [int(i) for i in datos["archivos"]], None if destino is None else int(destino)
            )
            llevar_al_disco()
        return jsonify(grupo=numero)

    @app.post("/api/clips")
    def recortar() -> Response:
        """Un clip por intervalo o, con `montar`, un solo video: sin ellos o solo con ellos.

        Con `sustituir`, ese video ocupa el sitio del original, que va a la papelera.
        """
        datos = request.get_json()
        archivo, _ = buscar_archivo(int(datos["archivo"]))
        destino = datos.get("grupo")
        numero = None if destino is None else int(destino)
        intervalos = [(float(inicio), float(fin)) for inicio, fin in datos["intervalos"]]

        def crear_clips(avisar: Callable[..., None]) -> dict:
            grupo, rutas = clips.crear(
                almacen, ajustes, archivo, intervalos, numero, edicion,
                lambda parte, va, total: avisar(parte=parte, van=va, total=total),
            )
            return {"grupo": grupo, "rutas": llevar_lo_creado(rutas)}

        def montar(avisar: Callable[..., None]) -> dict:
            quitar = datos["montar"] == "quitar"

            def avanzar(parte: float) -> None:
                avisar(parte=parte, van=1, total=1)

            if datos.get("sustituir") is True:
                grupo, ruta = clips.sustituir(
                    almacen, ajustes, archivo, intervalos, quitar, edicion, avanzar
                )
            else:
                grupo, ruta = clips.montar(
                    almacen, ajustes, archivo, intervalos, quitar, numero, edicion, avanzar
                )
            return {"grupo": grupo, "rutas": llevar_lo_creado([ruta])}

        modo = datos.get("montar")
        if modo not in (None, "quitar", "dejar"):
            abort(400)
        return _contar_avance(montar if modo else crear_clips)

    @app.get("/fotograma/<int:identificador>/<contenido>/<int:milesimas>")
    def fotograma(identificador: int, contenido: str, milesimas: int) -> Response:
        """Lo que un video muestra en ese momento, a su tamaño, para elegir qué parte se guarda."""
        archivo, _ = buscar_archivo(identificador)
        if archivo.contenido != contenido:
            abort(404)
        with turno:
            imagen = clips.ver_fotograma(almacen, archivo, milesimas / 1000)
        _, datos = cv2.imencode(".jpg", imagen, [cv2.IMWRITE_JPEG_QUALITY, 95])
        respuesta = Response(datos.tobytes(), mimetype="image/jpeg")
        respuesta.cache_control.max_age = 3600
        return respuesta

    @app.post("/api/fotogramas")
    def extraer() -> Response:
        datos = request.get_json()
        archivo, _ = buscar_archivo(int(datos["archivo"]))
        zona = datos.get("zona")
        ruta = clips.extraer_fotograma(
            almacen, ajustes, archivo, int(datos["milesimas"]) / 1000,
            zona and tuple(int(x) for x in zona), edicion,
        )
        return jsonify(ruta=llevar_lo_creado([ruta])[0])

    @app.get("/api/circuito")
    def ver_circuito() -> Response:
        return jsonify(circuito.mirar())

    @app.post("/api/circuito")
    def pasar_por_el_circuito() -> Response:
        hasta = request.get_json().get("hasta")
        return _contar_avance(lambda avisar: circuito.pasar(hasta, avisar))

    @app.post("/api/circuito/detener")
    def detener_el_circuito() -> Response:
        circuito.detener()
        return jsonify(ok=True)

    @app.post("/api/circuito/palanca")
    def mover_palanca() -> Response:
        datos = request.get_json()
        circuito.mover_palanca(str(datos["pieza"]), datos["puesta"] is True)
        return jsonify(ok=True)

    @app.get("/api/compilados/<int:compilado>/cotejo/<int:fuente>")
    def comparar_parte(compilado: int, fuente: int) -> Response:
        with turno:
            return jsonify(asdict(cotejo.cotejar(almacen, ajustes, compilado, fuente)))

    @app.get("/medio/<int:identificador>")
    def medio(identificador: int) -> Response:
        archivo, ruta = buscar_archivo(identificador)
        genero = "video/" if archivo.tipo == "video" else "image/"
        tipo = mimetypes.guess_type(ruta.name)[0] or ""
        # La extensión puede mentir: nunca se sirve nada como HTML o SVG.
        if not tipo.startswith(genero) or "svg" in tipo:
            tipo = f"{genero}{'mp4' if genero == 'video/' else 'jpeg'}"
        _acotar_rango()
        return send_file(ruta, mimetype=tipo, conditional=True)

    @app.get("/api/archivos/<int:identificador>/conversion")
    def conversion(identificador: int) -> Response:
        archivo, _ = buscar_archivo(identificador)
        return jsonify(
            duracion=archivo.metadatos.duracion, paso=reproduccion.PASO_S, tipo=reproduccion.TIPO,
            codec=archivo.metadatos.codec,
        )

    @app.get("/trozo/<int:identificador>/<int:numero>")
    def trozo(identificador: int, numero: int) -> Response:
        """Un trozo convertido, para lo que el navegador no sabe leer. Vacío si el video acaba antes."""
        archivo, _ = buscar_archivo(identificador)
        ruta = None
        if numero * reproduccion.PASO_S < archivo.metadatos.duracion:
            ruta = reproduccion.trozo(almacen, archivo, numero)
        return send_file(ruta, mimetype="video/mp4") if ruta else Response(status=204)

    @app.get("/miniatura/<int:identificador>/<contenido>")
    @app.get("/miniatura/<int:identificador>/<contenido>/<int:decimas>")
    def miniatura(identificador: int, contenido: str, decimas: int | None = None) -> Response:
        """La portada del archivo o, con `decimas` de segundo, lo que un video muestra en ese momento."""
        archivo, ruta = buscar_archivo(identificador)
        if archivo.contenido != contenido:
            abort(404)
        duracion = archivo.metadatos.duracion
        if decimas is not None and decimas > 10 * duracion:
            abort(404)
        momento, instante = ("", duracion / 3) if decimas is None else (f"-{decimas}", decimas / 10)
        guardada = almacen.directorio / "miniaturas" / f"{archivo.contenido}{momento}.jpg"
        if not guardada.is_file():
            guardada.parent.mkdir(exist_ok=True)
            try:
                with turno:
                    fotograma = leer_fotograma(ruta, archivo.tipo, instante)
            except ErrorMedio:
                abort(404)
            _, datos = cv2.imencode(".jpg", reducir(fotograma, LADO_MINIATURA))
            guardada.write_bytes(datos.tobytes())
        return send_file(guardada, mimetype="image/jpeg", max_age=86400)

    @app.post("/api/decidir")
    def decidir() -> Response:
        """Nada se descarta por defecto: solo lo que alguien marca, y se puede desmarcar.

        Con cada cambio se vuelve a comparar el grupo, sin lo marcado. Si estaba desactualizado, sus
        cifras estaban congeladas y hay que ponerlo antes al día: `rehechos` dice cuáles.
        """
        datos = request.get_json()
        descartar, conservar = ([int(i) for i in datos.get(k, [])] for k in (DESCARTAR, CONSERVAR))
        for identificador in (*descartar, *conservar):
            buscar_archivo(identificador)
        with edicion:
            almacen.decidir(descartar, conservar)
            rehechos = grupos.actualizar_los_de(almacen, [*descartar, *conservar], ajustes.calidad)
        return jsonify(rehechos=rehechos)

    return app


def servir(
    almacen: Almacen, puerto: int, ajustes: Configuracion, releer: Callable[[], Configuracion],
) -> None:
    _log.info("Revisión en http://127.0.0.1:%d (Ctrl+C para salir)", puerto)
    reproduccion.recortar_guardado(almacen)
    # Un análisis puede haber traído copias nuevas a un grupo que vive en una carpeta.
    colocados = disco.sincronizar(almacen)
    if colocados.movidos:
        _log.info("%d archivos llevados a su carpeta.", colocados.movidos)
    for fallo in colocados.fallidos:
        _log.warning("No se ha podido mover %s", fallo)
    app = crear_app(almacen, puerto, ajustes, releer)
    try:
        app.run("127.0.0.1", puerto, debug=False, threaded=True)
    finally:
        # Si hay un proceso en marcha, Python esperaría a que lo acabara entero antes de salir.
        app.extensions["circuito"].detener()
