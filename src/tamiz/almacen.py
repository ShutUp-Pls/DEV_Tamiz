"""Persistencia en un único SQLite dentro de `<dataset>/.tamiz/`."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from tamiz.alineacion import Relacion, Segmento
from tamiz.calidad import Medicion
from tamiz.configuracion import DIRECTORIO_TRABAJO
from tamiz.huellas import Firma
from tamiz.medios import Metadatos

ESQUEMA = """
CREATE TABLE IF NOT EXISTS archivos (
    id INTEGER PRIMARY KEY,
    ruta TEXT NOT NULL UNIQUE,
    tipo TEXT NOT NULL,
    tamano INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    contenido TEXT NOT NULL,
    ancho INTEGER, alto INTEGER, duracion REAL, fps REAL, bitrate REAL, codec TEXT,
    error TEXT
);
CREATE INDEX IF NOT EXISTS archivos_contenido ON archivos(contenido);
CREATE TABLE IF NOT EXISTS firmas (
    contenido TEXT PRIMARY KEY,
    receta TEXT NOT NULL,
    datos BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS relaciones (
    a INTEGER NOT NULL REFERENCES archivos(id) ON DELETE CASCADE,
    b INTEGER NOT NULL REFERENCES archivos(id) ON DELETE CASCADE,
    tipo TEXT NOT NULL,
    cobertura_a REAL, cobertura_b REAL, distancia REAL, espejo INTEGER, segmentos TEXT,
    PRIMARY KEY (a, b)
);
CREATE TABLE IF NOT EXISTS veredictos (
    archivo INTEGER PRIMARY KEY REFERENCES archivos(id) ON DELETE CASCADE,
    grupo INTEGER NOT NULL,
    estado TEXT NOT NULL,
    motivo TEXT NOT NULL,
    representante INTEGER NOT NULL,
    medicion TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS veredictos_grupo ON veredictos(grupo);
CREATE TABLE IF NOT EXISTS decisiones_manuales (
    archivo TEXT PRIMARY KEY,
    estado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS separaciones (
    a TEXT NOT NULL,
    b TEXT NOT NULL,
    PRIMARY KEY (a, b)
);
CREATE TABLE IF NOT EXISTS operaciones (
    id INTEGER PRIMARY KEY,
    lote TEXT NOT NULL,
    origen TEXT NOT NULL,
    destino TEXT NOT NULL,
    estado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS incrustaciones (
    contenido TEXT NOT NULL,
    modelo TEXT NOT NULL,
    datos BLOB NOT NULL,
    PRIMARY KEY (contenido, modelo)
);
"""


class Consultas:
    GUARDAR_ARCHIVO = """
        INSERT INTO archivos (ruta, tipo, tamano, mtime_ns, contenido, ancho, alto, duracion,
                              fps, bitrate, codec, error)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(ruta) DO UPDATE SET
            tipo = excluded.tipo, tamano = excluded.tamano, mtime_ns = excluded.mtime_ns,
            contenido = excluded.contenido, ancho = excluded.ancho, alto = excluded.alto,
            duracion = excluded.duracion, fps = excluded.fps, bitrate = excluded.bitrate,
            codec = excluded.codec, error = excluded.error
    """
    ARCHIVOS = "SELECT * FROM archivos ORDER BY ruta"
    ARCHIVO = "SELECT * FROM archivos WHERE id = ?"
    ARCHIVO_POR_RUTA = "SELECT * FROM archivos WHERE ruta = ?"
    OLVIDAR = "DELETE FROM archivos WHERE id = ?"
    MOVER = "UPDATE archivos SET ruta = ? WHERE ruta = ?"
    GUARDAR_FIRMA = "INSERT OR REPLACE INTO firmas (contenido, receta, datos) VALUES (?, ?, ?)"
    FIRMAS = "SELECT contenido, datos FROM firmas WHERE receta = ?"
    CONTENIDOS_FIRMADOS = "SELECT contenido FROM firmas WHERE receta = ?"
    GUARDAR_RELACION = "INSERT OR REPLACE INTO relaciones VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
    RELACIONES = "SELECT * FROM relaciones"
    RELACIONES_DE = "SELECT * FROM relaciones WHERE a = ? OR b = ?"
    GUARDAR_VEREDICTO = "INSERT OR REPLACE INTO veredictos VALUES (?, ?, ?, ?, ?, ?)"
    # Lo que está en cuarentena sigue en la tabla para poder deshacer, pero ya no cuenta.
    FICHAS = f"""
        SELECT a.*, v.grupo, v.motivo, v.representante, v.medicion,
               COALESCE(m.estado, v.estado) AS estado, m.estado IS NOT NULL AS manual
        FROM veredictos v
        JOIN archivos a ON a.id = v.archivo
        LEFT JOIN decisiones_manuales m ON m.archivo = a.contenido || '|' || a.ruta
        WHERE a.ruta NOT LIKE '{DIRECTORIO_TRABAJO}/%'
        ORDER BY v.grupo, v.representante DESC, a.ruta
    """
    DECIDIR = """
        INSERT INTO decisiones_manuales (archivo, estado)
        SELECT contenido || '|' || ruta, ? FROM archivos WHERE id = ?
        ON CONFLICT(archivo) DO UPDATE SET estado = excluded.estado
    """
    ANULAR_DECISION = """
        DELETE FROM decisiones_manuales
        WHERE archivo = (SELECT contenido || '|' || ruta FROM archivos WHERE id = ?)
    """
    SEPARAR = "INSERT OR IGNORE INTO separaciones (a, b) VALUES (?, ?)"
    SEPARACIONES = "SELECT a, b FROM separaciones"
    ANOTAR = "INSERT INTO operaciones (lote, origen, destino, estado) VALUES (?, ?, ?, 'pendiente')"
    MARCAR = "UPDATE operaciones SET estado = ? WHERE id = ?"
    OPERACIONES = "SELECT * FROM operaciones WHERE lote = ? AND estado = ? ORDER BY id"
    LOTES = """
        SELECT lote, COUNT(*) AS cantidad, SUM(estado = 'hecha') AS vigentes
        FROM operaciones GROUP BY lote ORDER BY MIN(id)
    """
    GUARDAR_INCRUSTACION = "INSERT OR REPLACE INTO incrustaciones VALUES (?, ?, ?)"
    INCRUSTACIONES = "SELECT contenido, datos FROM incrustaciones WHERE modelo = ?"


@dataclass
class Archivo:
    id: int
    ruta: str
    tipo: str
    tamano: int
    mtime_ns: int
    contenido: str
    metadatos: Metadatos
    error: str | None = None


@dataclass
class Ficha:
    """Un archivo con todo lo que se decidió sobre él."""

    archivo: Archivo
    grupo: int
    estado: str
    motivo: str
    representante: bool
    manual: bool
    medicion: Medicion


def _a_archivo(fila: sqlite3.Row) -> Archivo:
    metadatos = Metadatos(
        fila["ancho"] or 0, fila["alto"] or 0, fila["duracion"] or 0.0, fila["fps"] or 0.0,
        fila["bitrate"] or 0.0, fila["codec"] or "",
    )
    return Archivo(
        fila["id"], fila["ruta"], fila["tipo"], fila["tamano"], fila["mtime_ns"],
        fila["contenido"], metadatos, fila["error"],
    )


def _a_relacion(fila: sqlite3.Row) -> Relacion:
    return Relacion(
        fila["a"], fila["b"], fila["tipo"], fila["cobertura_a"], fila["cobertura_b"],
        fila["distancia"], bool(fila["espejo"]),
        [Segmento(*s) for s in json.loads(fila["segmentos"])],
    )


class Almacen:
    def __init__(self, raiz: Path) -> None:
        self.raiz = raiz.resolve()
        self.directorio = self.raiz / DIRECTORIO_TRABAJO
        self.directorio.mkdir(exist_ok=True)
        self._ruta = self.directorio / "indice.db"
        with self._conexion() as c:
            c.execute("PRAGMA journal_mode = WAL")
            c.executescript(ESQUEMA)

    @contextmanager
    def _conexion(self) -> Iterator[sqlite3.Connection]:
        conexion = sqlite3.connect(self._ruta, timeout=30)
        conexion.row_factory = sqlite3.Row
        conexion.execute("PRAGMA foreign_keys = ON")
        try:
            with conexion:
                yield conexion
        finally:
            conexion.close()

    def _leer(self, consulta: str, *parametros: object) -> list[sqlite3.Row]:
        with self._conexion() as c:
            return c.execute(consulta, parametros).fetchall()

    def _escribir(self, consulta: str, filas: Iterable[tuple]) -> None:
        with self._conexion() as c:
            c.executemany(consulta, filas)

    def ruta_absoluta(self, archivo: Archivo) -> Path:
        return self.raiz / archivo.ruta

    def archivos(self) -> list[Archivo]:
        return [_a_archivo(f) for f in self._leer(Consultas.ARCHIVOS)]

    def archivo(self, identificador: int) -> Archivo | None:
        filas = self._leer(Consultas.ARCHIVO, identificador)
        return _a_archivo(filas[0]) if filas else None

    def archivo_por_ruta(self, ruta: str) -> Archivo | None:
        filas = self._leer(Consultas.ARCHIVO_POR_RUTA, ruta)
        return _a_archivo(filas[0]) if filas else None

    def guardar_archivos(self, archivos: Iterable[Archivo]) -> None:
        self._escribir(Consultas.GUARDAR_ARCHIVO, [
            (a.ruta, a.tipo, a.tamano, a.mtime_ns, a.contenido, a.metadatos.ancho,
             a.metadatos.alto, a.metadatos.duracion, a.metadatos.fps, a.metadatos.bitrate,
             a.metadatos.codec, a.error)
            for a in archivos
        ])

    def olvidar(self, identificadores: Iterable[int]) -> None:
        self._escribir(Consultas.OLVIDAR, [(i,) for i in identificadores])

    def guardar_firma(self, contenido: str, receta: str, firma: Firma) -> None:
        self._escribir(Consultas.GUARDAR_FIRMA, [(contenido, receta, firma.a_bytes())])

    def firmas(self, receta: str) -> dict[str, Firma]:
        filas = self._leer(Consultas.FIRMAS, receta)
        return {f["contenido"]: Firma.desde_bytes(f["datos"]) for f in filas}

    def contenidos_firmados(self, receta: str) -> set[str]:
        return {f["contenido"] for f in self._leer(Consultas.CONTENIDOS_FIRMADOS, receta)}

    def guardar_analisis(
        self, relaciones: Iterable[Relacion], fichas: Iterable[tuple[int, int, str, str, bool, Medicion]]
    ) -> None:
        with self._conexion() as c:
            c.execute("DELETE FROM relaciones")
            c.execute("DELETE FROM veredictos")
            c.executemany(Consultas.GUARDAR_RELACION, [
                (r.a, r.b, r.tipo, r.cobertura_a, r.cobertura_b, r.distancia, int(r.espejo),
                 json.dumps([list(asdict(s).values()) for s in r.segmentos]))
                for r in relaciones
            ])
            c.executemany(Consultas.GUARDAR_VEREDICTO, [
                (archivo, grupo, estado, motivo, int(representante), json.dumps(asdict(medicion)))
                for archivo, grupo, estado, motivo, representante, medicion in fichas
            ])

    def relaciones(self, archivo: int | None = None) -> list[Relacion]:
        if archivo is None:
            return [_a_relacion(f) for f in self._leer(Consultas.RELACIONES)]
        return [_a_relacion(f) for f in self._leer(Consultas.RELACIONES_DE, archivo, archivo)]

    def fichas(self) -> list[Ficha]:
        return [
            Ficha(
                _a_archivo(f), f["grupo"], f["estado"], f["motivo"], bool(f["representante"]),
                bool(f["manual"]), Medicion(**json.loads(f["medicion"])),
            )
            for f in self._leer(Consultas.FICHAS)
        ]

    def decidir(self, archivo: int, estado: str | None) -> None:
        if estado is None:
            self._escribir(Consultas.ANULAR_DECISION, [(archivo,)])
        else:
            self._escribir(Consultas.DECIDIR, [(estado, archivo)])

    def separar(self, contenido: str, otros: Iterable[str]) -> None:
        pares = [tuple(sorted((contenido, o))) for o in otros if o != contenido]
        self._escribir(Consultas.SEPARAR, pares)

    def separaciones(self) -> set[frozenset[str]]:
        return {frozenset((f["a"], f["b"])) for f in self._leer(Consultas.SEPARACIONES)}

    def anotar_operaciones(self, lote: str, pares: list[tuple[str, str]]) -> None:
        self._escribir(Consultas.ANOTAR, [(lote, o, d) for o, d in pares])

    def operaciones(self, lote: str, estado: str) -> list[tuple[int, str, str]]:
        filas = self._leer(Consultas.OPERACIONES, lote, estado)
        return [(f["id"], f["origen"], f["destino"]) for f in filas]

    def completar_operacion(self, identificador: int, estado: str, origen: str, destino: str) -> None:
        with self._conexion() as c:
            c.execute(Consultas.MARCAR, (estado, identificador))
            c.execute(Consultas.MOVER, (destino, origen))

    def lotes(self) -> list[tuple[str, int, int]]:
        filas = self._leer(Consultas.LOTES)
        return [(f["lote"], f["cantidad"], f["vigentes"]) for f in filas]

    def guardar_incrustacion(self, contenido: str, modelo: str, datos: bytes) -> None:
        self._escribir(Consultas.GUARDAR_INCRUSTACION, [(contenido, modelo, datos)])

    def incrustaciones(self, modelo: str) -> dict[str, bytes]:
        return {f["contenido"]: f["datos"] for f in self._leer(Consultas.INCRUSTACIONES, modelo)}
