"""Persistencia en un único SQLite dentro de `<dataset>/.tamiz/`."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path

from tamiz.alineacion import Relacion, Segmento
from tamiz.calidad import Medicion
from tamiz.configuracion import DIRECTORIO_TRABAJO
from tamiz.decision import CONSERVAR
from tamiz.huellas import Firma
from tamiz.medios import Metadatos

VIDEOS_EN_ESPERA, IMAGENES_EN_ESPERA, COMPILADOS = -1, -2, -3
"""Los grupos que existen siempre. En negativo no se cruzan con la serie de los demás."""

ESQUEMA = f"""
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
CREATE TABLE IF NOT EXISTS ediciones (
    grupo INTEGER PRIMARY KEY,
    nombre TEXT NOT NULL,
    desactualizado INTEGER NOT NULL,
    congelado TEXT
);
CREATE TABLE IF NOT EXISTS miembros (
    archivo TEXT PRIMARY KEY,
    grupo INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS fijados (grupo INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS evaluados (grupo INTEGER PRIMARY KEY, sello TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS grupos_de_compilados (grupo INTEGER PRIMARY KEY);
INSERT OR IGNORE INTO grupos_de_compilados VALUES ({COMPILADOS});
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
    # Los índices antiguos pueden traer «revisar», que tampoco proponía mover nada, y
    # decisiones de conservar, que ahora es lo que ocurre si nadie dice lo contrario.
    FICHAS = f"""
        SELECT a.*, v.grupo, v.motivo, v.representante, v.medicion,
               REPLACE(v.estado, 'revisar', 'conservar') AS sugerencia,
               COALESCE(m.estado, '') = 'descartar' AS descartado
        FROM veredictos v
        JOIN archivos a ON a.id = v.archivo
        LEFT JOIN decisiones_manuales m ON m.archivo = a.contenido || '|' || a.ruta
        WHERE a.ruta NOT LIKE '{DIRECTORIO_TRABAJO}/%'
        ORDER BY v.grupo, v.representante DESC, a.ruta
    """
    DESCARTAR = """
        INSERT OR REPLACE INTO decisiones_manuales (archivo, estado)
        SELECT contenido || '|' || ruta, 'descartar' FROM archivos WHERE id = ?
    """
    CONSERVAR = """
        DELETE FROM decisiones_manuales
        WHERE archivo = (SELECT contenido || '|' || ruta FROM archivos WHERE id = ?)
    """
    SEPARAR = "INSERT OR IGNORE INTO separaciones (a, b) VALUES (?, ?)"
    SEPARACIONES = "SELECT a, b FROM separaciones"
    EDICIONES = "SELECT * FROM ediciones ORDER BY grupo"
    GUARDAR_EDICION = "INSERT OR REPLACE INTO ediciones VALUES (?, ?, ?, ?)"
    BORRAR_EDICION = "DELETE FROM ediciones WHERE grupo = ?"
    OLVIDAR_MIEMBROS = "DELETE FROM miembros WHERE grupo = ?"
    FIJAR_MIEMBRO = """
        INSERT OR REPLACE INTO miembros (archivo, grupo)
        SELECT contenido || '|' || ruta, ? FROM archivos WHERE id = ?
    """
    MIEMBROS = """
        SELECT a.id, m.grupo FROM miembros m
        JOIN archivos a ON m.archivo = a.contenido || '|' || a.ruta
    """
    FIJADOS = "SELECT grupo FROM fijados"
    FIJAR = "INSERT OR IGNORE INTO fijados VALUES (?)"
    SOLTAR = "DELETE FROM fijados WHERE grupo = ?"
    SELLOS = "SELECT grupo, sello FROM evaluados"
    SELLAR = "INSERT OR REPLACE INTO evaluados VALUES (?, ?)"
    ROMPER_SELLO = "DELETE FROM evaluados WHERE grupo = ?"
    GRUPOS_DE_COMPILADOS = "SELECT grupo FROM grupos_de_compilados"
    MARCAR_COMPILADOS = "INSERT OR IGNORE INTO grupos_de_compilados VALUES (?)"
    DESMARCAR_COMPILADOS = "DELETE FROM grupos_de_compilados WHERE grupo = ?"
    # Los índices anteriores dejaban cada compilado en un grupo propio.
    REUNIR_COMPILADOS = f"""
        UPDATE veredictos SET grupo = {COMPILADOS} WHERE grupo IN (
            SELECT grupo FROM veredictos WHERE motivo LIKE 'compilación%'
            EXCEPT SELECT grupo FROM ediciones
        )
    """
    RELACIONES_DE_COMPILADOS = """
        WITH c AS (SELECT archivo FROM veredictos JOIN grupos_de_compilados USING (grupo))
        SELECT * FROM relaciones WHERE a IN c OR b IN c
    """
    FIRMA = "SELECT datos FROM firmas WHERE contenido = ?"
    TRASLADAR = "UPDATE veredictos SET grupo = ?, motivo = ? WHERE archivo = ?"
    RENUMERAR = "UPDATE veredictos SET grupo = ? WHERE grupo = ?"
    RENUMERAR_SELLO = "UPDATE OR REPLACE evaluados SET grupo = ? WHERE grupo = ?"
    GUARDAR_MEDIDA = """
        UPDATE veredictos SET estado = ?, motivo = ?, representante = ?, medicion = ? WHERE archivo = ?
    """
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
class Uso:
    """Un compilado que necesita a un archivo, y el segundo en el que empieza la parte que le cubre."""

    compilado: int
    grupo: int
    nombre: str
    inicio: float
    papel: str

    @property
    def texto(self) -> str:
        return f"{self.papel} del compilado {self.nombre}"


@dataclass
class Ficha:
    """Un archivo con lo que se sugiere sobre él y lo que alguien decidió.

    `sugerencia` y `motivo` son del análisis y no mueven nada. Solo `descartado`, que marca una
    persona, lo hace. `presente` es falso si ya no está en su sitio, por ejemplo por haber ido
    a la papelera: si se restaura, vuelve a contar. `usos` son los compilados que lo necesitan, y no se
    guardan: cambian con lo que haya en cada momento.
    """

    archivo: Archivo
    grupo: int
    sugerencia: str
    motivo: str
    representante: bool
    descartado: bool
    medicion: Medicion
    presente: bool = True
    usos: list[Uso] = field(default_factory=list)

    @property
    def esencial(self) -> str:
        """Por qué lo necesita un compilado. En los grupos fijos no se compite: ahí no es una razón."""
        if not self.usos or self.grupo < 0:
            return ""
        return self.usos[0].texto + (f" y de otros {len(self.usos) - 1}" if len(self.usos) > 1 else "")

    @property
    def conviene(self) -> bool:
        """Lo que se sugiere conservar."""
        return self.sugerencia == CONSERVAR or bool(self.esencial)

    @property
    def razon(self) -> str:
        if not self.esencial:
            return self.motivo
        return f"{self.motivo}; {self.esencial}" if self.sugerencia == CONSERVAR else self.esencial


@dataclass
class Edicion:
    """Un grupo que alguien tocó: sin `nombre` usa el de serie."""

    grupo: int
    nombre: str = ""
    desactualizado: bool = False
    congelado: str | None = None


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


def _de_relacion(r: Relacion) -> tuple:
    return (
        r.a, r.b, r.tipo, r.cobertura_a, r.cobertura_b, r.distancia, int(r.espejo),
        json.dumps([list(asdict(s).values()) for s in r.segmentos]),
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
            c.execute(Consultas.REUNIR_COMPILADOS)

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

    def firma(self, contenido: str) -> Firma | None:
        filas = self._leer(Consultas.FIRMA, contenido)
        return Firma.desde_bytes(filas[0]["datos"]) if filas else None

    def guardar_analisis(
        self, relaciones: Iterable[Relacion], fichas: Iterable[tuple[int, int, str, str, bool, Medicion]]
    ) -> None:
        with self._conexion() as c:
            c.execute("DELETE FROM relaciones")
            c.execute("DELETE FROM veredictos")
            c.execute("DELETE FROM evaluados")
            c.executemany(Consultas.GUARDAR_RELACION, [_de_relacion(r) for r in relaciones])
            c.executemany(Consultas.GUARDAR_VEREDICTO, [
                (archivo, grupo, estado, motivo, int(representante), json.dumps(asdict(medicion)))
                for archivo, grupo, estado, motivo, representante, medicion in fichas
            ])

    def relaciones(self, archivo: int | None = None) -> list[Relacion]:
        if archivo is None:
            return [_a_relacion(f) for f in self._leer(Consultas.RELACIONES)]
        return [_a_relacion(f) for f in self._leer(Consultas.RELACIONES_DE, archivo, archivo)]

    def agregar_relaciones(self, relaciones: Iterable[Relacion]) -> None:
        self._escribir(Consultas.GUARDAR_RELACION, [_de_relacion(r) for r in relaciones])

    def relaciones_de_compilados(self) -> list[Relacion]:
        return [_a_relacion(f) for f in self._leer(Consultas.RELACIONES_DE_COMPILADOS)]

    def fichas(self) -> list[Ficha]:
        return [
            Ficha(
                _a_archivo(f), f["grupo"], f["sugerencia"], f["motivo"], bool(f["representante"]),
                bool(f["descartado"]), Medicion.desde_dict(json.loads(f["medicion"])),
                (self.raiz / f["ruta"]).is_file(),
            )
            for f in self._leer(Consultas.FICHAS)
        ]

    def agregar(
        self, archivo: int, grupo: int, motivo: str, medicion: Medicion, relaciones: Iterable[Relacion]
    ) -> None:
        """Da de alta en un grupo un archivo ya guardado, sin esperar al siguiente análisis."""
        with self._conexion() as c:
            c.execute(Consultas.GUARDAR_VEREDICTO,
                      (archivo, grupo, CONSERVAR, motivo, 0, json.dumps(asdict(medicion))))
            c.execute(Consultas.FIJAR_MIEMBRO, (grupo, archivo))
            c.executemany(Consultas.GUARDAR_RELACION, [_de_relacion(r) for r in relaciones])

    def decidir(self, descartar: Iterable[int] = (), conservar: Iterable[int] = ()) -> None:
        with self._conexion() as c:
            c.executemany(Consultas.DESCARTAR, [(i,) for i in descartar])
            c.executemany(Consultas.CONSERVAR, [(i,) for i in conservar])

    def separar(self, contenido: str, otros: Iterable[str]) -> None:
        pares = [tuple(sorted((contenido, o))) for o in otros if o != contenido]
        self._escribir(Consultas.SEPARAR, pares)

    def separaciones(self) -> set[frozenset[str]]:
        return {frozenset((f["a"], f["b"])) for f in self._leer(Consultas.SEPARACIONES)}

    def ediciones(self) -> dict[int, Edicion]:
        return {
            f["grupo"]: Edicion(f["grupo"], f["nombre"], bool(f["desactualizado"]), f["congelado"])
            for f in self._leer(Consultas.EDICIONES)
        }

    def guardar_edicion(self, e: Edicion) -> None:
        fila = (e.grupo, e.nombre, int(e.desactualizado), e.congelado)
        self._escribir(Consultas.GUARDAR_EDICION, [fila])

    def borrar_edicion(self, grupo: int) -> None:
        with self._conexion() as c:
            c.execute(Consultas.BORRAR_EDICION, (grupo,))
            c.execute(Consultas.OLVIDAR_MIEMBROS, (grupo,))
            c.execute(Consultas.SOLTAR, (grupo,))
            c.execute(Consultas.DESMARCAR_COMPILADOS, (grupo,))

    def fijados(self) -> set[int]:
        return {f["grupo"] for f in self._leer(Consultas.FIJADOS)}

    def fijar(self, grupo: int, fijado: bool) -> None:
        self._escribir(Consultas.FIJAR if fijado else Consultas.SOLTAR, [(grupo,)])

    def sellos(self) -> dict[int, str]:
        """Con qué contenido se evaluó cada grupo por última vez (véase `grupos.sellar`)."""
        return {f["grupo"]: f["sello"] for f in self._leer(Consultas.SELLOS)}

    def sellar(self, sellos: Iterable[tuple[int, str]]) -> None:
        self._escribir(Consultas.SELLAR, sellos)

    def romper_sello(self, grupo: int) -> None:
        self._escribir(Consultas.ROMPER_SELLO, [(grupo,)])

    def grupos_de_compilados(self) -> set[int]:
        return {f["grupo"] for f in self._leer(Consultas.GRUPOS_DE_COMPILADOS)}

    def dedicar_a_compilados(self, grupo: int, si: bool) -> None:
        consulta = Consultas.MARCAR_COMPILADOS if si else Consultas.DESMARCAR_COMPILADOS
        self._escribir(consulta, [(grupo,)])

    def miembros(self) -> dict[int, int]:
        """Archivo y grupo editado al que pertenece."""
        return {f["id"]: f["grupo"] for f in self._leer(Consultas.MIEMBROS)}

    def fijar_miembros(self, grupo: int, archivos: Iterable[int]) -> None:
        self._escribir(Consultas.FIJAR_MIEMBRO, [(grupo, a) for a in archivos])

    def trasladar(self, archivo: int, grupo: int, motivo: str) -> None:
        with self._conexion() as c:
            c.execute(Consultas.TRASLADAR, (grupo, motivo, archivo))
            c.execute(Consultas.FIJAR_MIEMBRO, (grupo, archivo))

    def renumerar_grupo(self, viejo: int, nuevo: int) -> None:
        self._escribir(Consultas.RENUMERAR, [(nuevo, viejo)])
        self._escribir(Consultas.RENUMERAR_SELLO, [(nuevo, viejo)])

    def guardar_medidas(self, fichas: Iterable[Ficha]) -> None:
        self._escribir(Consultas.GUARDAR_MEDIDA, [
            (f.sugerencia, f.motivo, int(f.representante), json.dumps(asdict(f.medicion)), f.archivo.id)
            for f in fichas
        ])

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
