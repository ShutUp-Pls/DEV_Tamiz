"""Persistencia en un único SQLite dentro de `<dataset>/.tamiz/`."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import Any

from tamiz.alineacion import Relacion, Segmento
from tamiz.calidad import Medicion
from tamiz.configuracion import DIRECTORIO_TRABAJO
from tamiz.huellas import Firma
from tamiz.medios import Metadatos

CAJA_DE_VIDEOS, CAJA_DE_IMAGENES, COMPILADOS, CAJA_MIXTA = -1, -2, -3, -4
"""Las cajas y la sala de compilados. En negativo no se cruzan con la serie de los grupos."""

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
    motivo TEXT NOT NULL,
    representante INTEGER NOT NULL,
    medicion TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS veredictos_grupo ON veredictos(grupo);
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
CREATE TABLE IF NOT EXISTS carpetas (grupo INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS padres (grupo INTEGER PRIMARY KEY, carpeta INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS lugares (grupo INTEGER PRIMARY KEY, lugar INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS ajustes (clave TEXT PRIMARY KEY, valor TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS origenes (
    archivo INTEGER PRIMARY KEY REFERENCES archivos(id) ON DELETE CASCADE,
    ruta TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS traslados (
    archivo INTEGER PRIMARY KEY REFERENCES archivos(id) ON DELETE CASCADE,
    desde TEXT NOT NULL,
    hacia TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS creadas (ruta TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS evaluados (grupo INTEGER PRIMARY KEY, sello TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS etapas (
    clave TEXT PRIMARY KEY,
    sello TEXT NOT NULL,
    version TEXT NOT NULL,
    cuantos INTEGER,
    cubre TEXT NOT NULL,
    datos TEXT,
    hecha REAL,
    segundos REAL
);
CREATE TABLE IF NOT EXISTS operaciones (
    id INTEGER PRIMARY KEY,
    lote TEXT NOT NULL,
    origen TEXT NOT NULL,
    destino TEXT NOT NULL,
    estado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pasos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    momento REAL NOT NULL,
    texto TEXT NOT NULL,
    lote TEXT NOT NULL,
    deshecho INTEGER NOT NULL,
    grupos TEXT NOT NULL,
    claves TEXT NOT NULL,
    datos TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tirados (
    contenido TEXT NOT NULL,
    ruta TEXT NOT NULL,
    sitio TEXT NOT NULL,
    PRIMARY KEY (contenido, ruta)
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
    GUARDAR_VEREDICTO = "INSERT OR REPLACE INTO veredictos VALUES (?, ?, ?, ?, ?)"
    # Lo que está en cuarentena sigue en la tabla para poder deshacer, pero ya no cuenta.
    FICHAS = f"""
        SELECT a.*, v.grupo, v.motivo, v.representante, v.medicion
        FROM veredictos v
        JOIN archivos a ON a.id = v.archivo
        WHERE a.ruta NOT LIKE '{DIRECTORIO_TRABAJO}/%'
        ORDER BY v.grupo, v.representante DESC, a.ruta
    """
    SIN_EVALUAR = """
        SELECT id FROM archivos WHERE id NOT IN (SELECT archivo FROM veredictos)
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
    SOLTAR_MIEMBRO = """
        DELETE FROM miembros
        WHERE archivo = (SELECT contenido || '|' || ruta FROM archivos WHERE id = ?)
    """
    MIEMBROS = """
        SELECT a.id, m.grupo FROM miembros m
        JOIN archivos a ON m.archivo = a.contenido || '|' || a.ruta
    """
    FIJADOS = "SELECT grupo FROM fijados"
    FIJAR = "INSERT OR IGNORE INTO fijados VALUES (?)"
    SOLTAR = "DELETE FROM fijados WHERE grupo = ?"
    CARPETAS = "SELECT grupo FROM carpetas"
    MARCAR_CARPETA = "INSERT OR IGNORE INTO carpetas VALUES (?)"
    PADRES = "SELECT grupo, carpeta FROM padres"
    METER = "INSERT OR REPLACE INTO padres VALUES (?, ?)"
    SACAR = "DELETE FROM padres WHERE grupo = ?"
    LUGARES = "SELECT grupo, lugar FROM lugares"
    COLOCAR = "INSERT OR REPLACE INTO lugares VALUES (?, ?)"
    AJUSTE = "SELECT valor FROM ajustes WHERE clave = ?"
    AJUSTAR = "INSERT OR REPLACE INTO ajustes VALUES (?, ?)"
    ORIGENES = "SELECT archivo, ruta FROM origenes"
    # Solo el primero: de carpeta en carpeta, su sitio sigue siendo el que tenía al principio.
    RECORDAR_ORIGEN = "INSERT OR IGNORE INTO origenes VALUES (?, ?)"
    OLVIDAR_ORIGEN = "DELETE FROM origenes WHERE archivo = ?"
    TRASLADOS = "SELECT archivo, desde, hacia FROM traslados"
    ANOTAR_TRASLADO = "INSERT OR REPLACE INTO traslados VALUES (?, ?, ?)"
    OLVIDAR_TRASLADO = "DELETE FROM traslados WHERE archivo = ?"
    # A un archivo se le reconoce por su contenido y su ruta: si cambia, lo decidido va con él.
    CAMBIAR_CLAVE = """
        UPDATE OR REPLACE miembros
        SET archivo = (SELECT contenido FROM archivos WHERE id = ?) || '|' || ?
        WHERE archivo = (SELECT contenido FROM archivos WHERE id = ?) || '|' || ?
    """
    MOTIVOS_CON_RUTA = """
        SELECT archivo, motivo FROM veredictos
        WHERE motivo LIKE 'copia exacta de %' OR motivo LIKE 'recortado de %'
    """
    CAMBIAR_MOTIVO = "UPDATE veredictos SET motivo = ? WHERE archivo = ?"
    CREADAS = "SELECT ruta FROM creadas"
    RECORDAR_CREADA = "INSERT OR IGNORE INTO creadas VALUES (?)"
    OLVIDAR_CREADA = "DELETE FROM creadas WHERE ruta = ?"
    SELLOS = "SELECT grupo, sello FROM evaluados"
    SELLAR = "INSERT OR REPLACE INTO evaluados VALUES (?, ?)"
    ROMPER_SELLO = "DELETE FROM evaluados WHERE grupo = ?"
    # Los índices anteriores dejaban cada compilado en un grupo propio.
    REUNIR_COMPILADOS = f"""
        UPDATE veredictos SET grupo = {COMPILADOS} WHERE grupo IN (
            SELECT grupo FROM veredictos WHERE motivo LIKE 'compilación%'
            EXCEPT SELECT grupo FROM ediciones
        )
    """
    RELACIONES_DE_COMPILADOS = f"""
        WITH c AS (SELECT archivo FROM veredictos WHERE grupo = {COMPILADOS})
        SELECT * FROM relaciones WHERE a IN c OR b IN c
    """
    FIRMA = "SELECT datos FROM firmas WHERE contenido = ?"
    TRASLADAR = "UPDATE veredictos SET grupo = ? WHERE archivo = ?"
    RENUMERAR = "UPDATE veredictos SET grupo = ? WHERE grupo = ?"
    RENUMERAR_SELLO = "UPDATE OR REPLACE evaluados SET grupo = ? WHERE grupo = ?"
    GUARDAR_MEDIDA = """
        UPDATE veredictos SET motivo = ?, representante = ?, medicion = ? WHERE archivo = ?
    """
    PASOS = "SELECT * FROM pasos ORDER BY id"
    PASO = "SELECT * FROM pasos WHERE id = ?"
    ANOTAR_PASO = """
        INSERT INTO pasos (momento, texto, lote, deshecho, grupos, claves, datos)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """
    CAMBIAR_PASO = """
        UPDATE pasos SET momento = ?, texto = ?, lote = ?, deshecho = ?, grupos = ?, claves = ?,
                         datos = ?
        WHERE id = ?
    """
    REPONER_ARCHIVO = "INSERT INTO archivos VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
    ETAPAS = "SELECT clave, sello, version, cuantos, cubre, hecha, segundos FROM etapas"
    DATOS_DE_ETAPA = "SELECT datos FROM etapas WHERE clave = ?"
    GUARDAR_ETAPA = "INSERT OR REPLACE INTO etapas VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
    ANOTAR = "INSERT INTO operaciones (lote, origen, destino, estado) VALUES (?, ?, ?, 'pendiente')"
    MARCAR = "UPDATE operaciones SET estado = ? WHERE id = ?"
    OPERACIONES = "SELECT * FROM operaciones WHERE lote = ? AND estado = ? ORDER BY id"
    LOTES = """
        SELECT lote, COUNT(*) AS cantidad, SUM(estado = 'hecha') AS vigentes
        FROM operaciones GROUP BY lote ORDER BY MIN(id)
    """
    GUARDAR_INCRUSTACION = "INSERT OR REPLACE INTO incrustaciones VALUES (?, ?, ?)"
    INCRUSTACIONES = "SELECT contenido, datos FROM incrustaciones WHERE modelo = ?"
    CONTENIDOS_INCRUSTADOS = "SELECT contenido FROM incrustaciones WHERE modelo = ?"
    INCRUSTACION = f"{INCRUSTACIONES} AND contenido = ?"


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
    """Un archivo con lo que se sabe de él en su grupo.

    `motivo` dice de dónde sale, si se sabe: de quién es copia exacta o de qué video se recortó.
    `representante` es el que da la portada al grupo. `presente` es falso si ya no está en su sitio, por
    ejemplo por haber ido a la papelera: si se restaura, vuelve a contar. `usos` son los compilados que
    lo necesitan y `falta`, si él es uno, los segundos que no tiene ningún otro archivo: no se guardan,
    porque cambian con lo que haya en cada momento.
    """

    archivo: Archivo
    grupo: int
    motivo: str
    representante: bool
    medicion: Medicion
    presente: bool = True
    usos: list[Uso] = field(default_factory=list)
    falta: float | None = None


@dataclass
class Edicion:
    """Un grupo que alguien tocó: sin `nombre` usa el de serie."""

    grupo: int
    nombre: str = ""
    desactualizado: bool = False
    congelado: str | None = None


@dataclass
class Paso:
    """Algo que alguien hizo con los grupos y que se puede deshacer (véase `historial`).

    `lote` une lo que se pidió de una vez. `claves` dice qué toca: dos pasos sin ninguna en común se
    pueden deshacer por separado.
    """

    texto: str
    grupos: list[int]
    claves: list[str]
    datos: dict[str, Any]
    lote: str = ""
    deshecho: bool = False
    momento: float = 0.0
    id: int | None = None


@dataclass
class Etapa:
    """Lo último que dejó hecho un proceso, para seguir desde ahí y para saber si ya no vale.

    `sello` resume de qué dependía: ajustes y lo que hicieron los anteriores. `version` identifica su
    resultado, que es de lo que dependen los siguientes. `cubre` son los contenidos que tuvo en cuenta.
    """

    clave: str
    sello: str = ""
    version: str = ""
    cuantos: int | None = None
    cubre: frozenset[str] = frozenset()
    hecha: float | None = None
    segundos: float | None = None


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


def _a_paso(fila: sqlite3.Row) -> Paso:
    return Paso(
        fila["texto"], json.loads(fila["grupos"]), json.loads(fila["claves"]), json.loads(fila["datos"]),
        fila["lote"], bool(fila["deshecho"]), fila["momento"], fila["id"],
    )


def _con_rutas_nuevas(motivo: str, rutas: Mapping[str, str]) -> str:
    """«copia exacta de RUTA (en Otro)» o «recortado de RUTA, de 0:03 a 0:07», con la ruta de ahora."""
    principio, de, resto = motivo.partition(" de ")
    cortes = [m.start() for m in re.finditer(r", | \(en |; |$", resto)]
    for corte in reversed(cortes):
        if nueva := rutas.get(resto[:corte]):
            return f"{principio}{de}{nueva}{resto[corte:]}"
    return motivo


def _convertir_supragrupos(c: sqlite3.Connection) -> None:
    """Así se llamaban las carpetas, y `carpetas` eran las creadas en el disco. Conserva lo que haya."""
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name = 'supragrupos'").fetchone():
        return
    c.execute("BEGIN")
    c.execute("ALTER TABLE carpetas RENAME TO creadas")
    c.execute("ALTER TABLE supragrupos RENAME TO carpetas")
    c.execute("ALTER TABLE padres RENAME COLUMN supragrupo TO carpeta")
    c.execute("UPDATE ajustes SET clave = 'disco' WHERE clave = 'carpetas'")


def _quitar_sugerencias(c: sqlite3.Connection) -> None:
    """Los índices anteriores guardaban qué convenía conservar y por qué. Queda solo de dónde sale."""
    if "estado" not in {f["name"] for f in c.execute("PRAGMA table_info(veredictos)")}:
        return
    c.execute("BEGIN")
    c.execute(Consultas.REUNIR_COMPILADOS)
    conocidos = {f["archivo"]: f["motivo"] for f in c.execute(Consultas.MOTIVOS_CON_RUTA)}
    c.execute("UPDATE veredictos SET motivo = ''")
    c.executemany(Consultas.CAMBIAR_MOTIVO, [
        (re.sub(r" \(en [^)]*\)$", "", motivo), archivo) for archivo, motivo in conocidos.items()
    ])
    c.execute("ALTER TABLE veredictos DROP COLUMN estado")


class Almacen:
    def __init__(self, raiz: Path) -> None:
        self.raiz = raiz.resolve()
        self.directorio = self.raiz / DIRECTORIO_TRABAJO
        self.directorio.mkdir(exist_ok=True)
        self._ruta = self.directorio / "indice.db"
        with self._conexion() as c:
            c.execute("PRAGMA journal_mode = WAL")
            _convertir_supragrupos(c)
            c.executescript(ESQUEMA)
            _quitar_sugerencias(c)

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
        self, relaciones: Iterable[Relacion], fichas: Iterable[tuple[int, int, str, bool, Medicion]]
    ) -> None:
        with self._conexion() as c:
            c.execute("DELETE FROM relaciones")
            c.execute("DELETE FROM veredictos")
            c.execute("DELETE FROM evaluados")
            c.executemany(Consultas.GUARDAR_RELACION, [_de_relacion(r) for r in relaciones])
            c.executemany(Consultas.GUARDAR_VEREDICTO, [
                (archivo, grupo, motivo, int(representante), json.dumps(asdict(medicion)))
                for archivo, grupo, motivo, representante, medicion in fichas
            ])

    def relaciones(self, archivo: int | None = None) -> list[Relacion]:
        if archivo is None:
            return [_a_relacion(f) for f in self._leer(Consultas.RELACIONES)]
        return [_a_relacion(f) for f in self._leer(Consultas.RELACIONES_DE, archivo, archivo)]

    def agregar_relaciones(self, relaciones: Iterable[Relacion]) -> None:
        self._escribir(Consultas.GUARDAR_RELACION, [_de_relacion(r) for r in relaciones])

    def olvidar_relaciones(self, archivo: int) -> None:
        self._escribir("DELETE FROM relaciones WHERE a = ? OR b = ?", [(archivo, archivo)])

    def relaciones_de_compilados(self) -> list[Relacion]:
        return [_a_relacion(f) for f in self._leer(Consultas.RELACIONES_DE_COMPILADOS)]

    def fichas(self) -> list[Ficha]:
        return [
            Ficha(
                _a_archivo(f), f["grupo"], f["motivo"], bool(f["representante"]),
                Medicion.desde_dict(json.loads(f["medicion"])), (self.raiz / f["ruta"]).is_file(),
            )
            for f in self._leer(Consultas.FICHAS)
        ]

    def agregar(
        self, archivo: int, grupo: int, motivo: str, medicion: Medicion, relaciones: Iterable[Relacion]
    ) -> None:
        """Da de alta en un grupo un archivo ya guardado, sin esperar al siguiente análisis."""
        with self._conexion() as c:
            c.execute(Consultas.GUARDAR_VEREDICTO,
                      (archivo, grupo, motivo, 0, json.dumps(asdict(medicion))))
            c.execute(Consultas.FIJAR_MIEMBRO, (grupo, archivo))
            c.executemany(Consultas.GUARDAR_RELACION, [_de_relacion(r) for r in relaciones])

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
            c.execute(Consultas.SACAR, (grupo,))
            c.execute("DELETE FROM carpetas WHERE grupo = ?", (grupo,))
            c.execute("DELETE FROM lugares WHERE grupo = ?", (grupo,))

    def fijados(self) -> set[int]:
        return {f["grupo"] for f in self._leer(Consultas.FIJADOS)}

    def fijar(self, grupo: int, fijado: bool) -> None:
        self._escribir(Consultas.FIJAR if fijado else Consultas.SOLTAR, [(grupo,)])

    def carpetas(self) -> set[int]:
        return {f["grupo"] for f in self._leer(Consultas.CARPETAS)}

    def marcar_carpeta(self, grupo: int) -> None:
        self._escribir(Consultas.MARCAR_CARPETA, [(grupo,)])

    def padres(self) -> dict[int, int]:
        """De cada grupo que está dentro de una carpeta, en cuál."""
        return {f["grupo"]: f["carpeta"] for f in self._leer(Consultas.PADRES)}

    def meter(self, padres: Mapping[int, int | None]) -> None:
        with self._conexion() as c:
            c.executemany(Consultas.SACAR, [(g,) for g in padres])
            c.executemany(Consultas.METER, [(g, p) for g, p in padres.items() if p is not None])

    def lugares(self) -> dict[int, int]:
        """El sitio de cada grupo en la lista, si alguien los ha ordenado."""
        return {f["grupo"]: f["lugar"] for f in self._leer(Consultas.LUGARES)}

    def ordenar_grupos(self, orden: Iterable[int]) -> None:
        with self._conexion() as c:
            c.execute("DELETE FROM lugares")
            c.executemany(Consultas.COLOCAR, [(g, i) for i, g in enumerate(orden)])

    def ajuste(self, clave: str) -> str | None:
        filas = self._leer(Consultas.AJUSTE, clave)
        return filas[0]["valor"] if filas else None

    def ajustar(self, clave: str, valor: str) -> None:
        self._escribir(Consultas.AJUSTAR, [(clave, valor)])

    def origenes(self) -> dict[int, str]:
        """Dónde estaban los archivos que ahora están en la carpeta de su grupo."""
        return {f["archivo"]: f["ruta"] for f in self._leer(Consultas.ORIGENES)}

    def recordar_origen(self, archivo: int, ruta: str) -> None:
        self._escribir(Consultas.RECORDAR_ORIGEN, [(archivo, ruta)])

    def traslados(self) -> list[tuple[int, str, str]]:
        """Los anotados y sin terminar: archivo, desde y hacia."""
        return [tuple(f) for f in self._leer(Consultas.TRASLADOS)]

    def anotar_traslados(self, traslados: Iterable[tuple[int, str, str]]) -> None:
        self._escribir(Consultas.ANOTAR_TRASLADO, traslados)

    def olvidar_traslados(self, archivos: Iterable[int]) -> None:
        self._escribir(Consultas.OLVIDAR_TRASLADO, [(a,) for a in archivos])

    def completar_traslados(self, traslados: Collection[tuple[int, str, str]]) -> None:
        """Ya están en su sitio nuevo: todo lo que los nombra por su ruta cambia a la vez."""
        rutas = {desde: hacia for _, desde, hacia in traslados}
        with self._conexion() as c:
            c.executemany("UPDATE archivos SET ruta = ? WHERE id = ?", [(h, a) for a, _, h in traslados])
            c.executemany(Consultas.CAMBIAR_CLAVE, [(a, h, a, d) for a, d, h in traslados])
            c.executemany(Consultas.RECORDAR_ORIGEN, [(a, d) for a, d, _ in traslados])
            # Ya ha vuelto, aunque haya tenido que cambiar de nombre porque el suyo estaba ocupado.
            origenes = dict(tuple(f) for f in c.execute(Consultas.ORIGENES))
            c.executemany(Consultas.OLVIDAR_ORIGEN, [
                (a,) for a, _, h in traslados
                if PurePosixPath(origenes[a]).parent == PurePosixPath(h).parent
            ])
            c.executemany(Consultas.CAMBIAR_MOTIVO, [
                (nuevo, f["archivo"]) for f in c.execute(Consultas.MOTIVOS_CON_RUTA).fetchall()
                if (nuevo := _con_rutas_nuevas(f["motivo"], rutas)) != f["motivo"]
            ])
            c.executemany(Consultas.OLVIDAR_TRASLADO, [(a,) for a, _, _ in traslados])

    def creadas(self) -> set[str]:
        """Las carpetas del disco que ha hecho Tamiz: las demás no se quitan aunque se queden vacías."""
        return {f["ruta"] for f in self._leer(Consultas.CREADAS)}

    def recordar_creadas(self, rutas: Iterable[str]) -> None:
        self._escribir(Consultas.RECORDAR_CREADA, [(r,) for r in rutas])

    def olvidar_creadas(self, rutas: Iterable[str]) -> None:
        self._escribir(Consultas.OLVIDAR_CREADA, [(r,) for r in rutas])

    def sellos(self) -> dict[int, str]:
        """Con qué contenido se evaluó cada grupo por última vez (véase `grupos.sellar`)."""
        return {f["grupo"]: f["sello"] for f in self._leer(Consultas.SELLOS)}

    def sellar(self, sellos: Iterable[tuple[int, str]]) -> None:
        self._escribir(Consultas.SELLAR, sellos)

    def etapas(self) -> dict[str, Etapa]:
        return {
            f["clave"]: Etapa(
                f["clave"], f["sello"], f["version"], f["cuantos"], frozenset(json.loads(f["cubre"])),
                f["hecha"], f["segundos"],
            )
            for f in self._leer(Consultas.ETAPAS)
        }

    def datos_de_etapa(self, clave: str) -> Any:
        filas = self._leer(Consultas.DATOS_DE_ETAPA, clave)
        return json.loads(filas[0]["datos"]) if filas and filas[0]["datos"] else None

    def guardar_etapa(self, e: Etapa, datos: Any = None) -> None:
        """Con `datos`, su versión sale de ellos: repetirla y que dé lo mismo no caduca lo siguiente.

        Cuenta también lo que cubre: que un archivo nuevo no se parezca a nada es otro resultado.
        """
        texto, cubre = None if datos is None else json.dumps(datos), json.dumps(sorted(e.cubre))
        version = e.version if texto is None else sha256(f"{cubre}{texto}".encode()).hexdigest()
        self._escribir(Consultas.GUARDAR_ETAPA, [(
            e.clave, e.sello, version, e.cuantos, cubre, texto, e.hecha, e.segundos,
        )])

    def sin_evaluar(self) -> set[int]:
        """Los archivos indexados que aún no están en ningún grupo."""
        return {f["id"] for f in self._leer(Consultas.SIN_EVALUAR)}

    def romper_sello(self, grupo: int) -> None:
        self._escribir(Consultas.ROMPER_SELLO, [(grupo,)])

    def miembros(self) -> dict[int, int]:
        """Archivo y grupo editado al que pertenece."""
        return {f["id"]: f["grupo"] for f in self._leer(Consultas.MIEMBROS)}

    def fijar_miembros(self, grupo: int, archivos: Iterable[int]) -> None:
        self._escribir(Consultas.FIJAR_MIEMBRO, [(grupo, a) for a in archivos])

    def trasladar(self, archivo: int, grupo: int) -> None:
        with self._conexion() as c:
            c.execute(Consultas.TRASLADAR, (grupo, archivo))
            c.execute(Consultas.FIJAR_MIEMBRO, (grupo, archivo))

    def dejar_suelto(self, archivo: int, grupo: int) -> None:
        """En un número que no usa nadie, y sin que cuente como puesto ahí por alguien."""
        with self._conexion() as c:
            c.execute(Consultas.TRASLADAR, (grupo, archivo))
            c.execute(Consultas.SOLTAR_MIEMBRO, (archivo,))

    def renumerar_grupo(self, viejo: int, nuevo: int) -> None:
        self._escribir(Consultas.RENUMERAR, [(nuevo, viejo)])
        self._escribir(Consultas.RENUMERAR_SELLO, [(nuevo, viejo)])

    def guardar_medidas(self, fichas: Iterable[Ficha]) -> None:
        self._escribir(Consultas.GUARDAR_MEDIDA, [
            (f.motivo, int(f.representante), json.dumps(asdict(f.medicion)), f.archivo.id)
            for f in fichas
        ])

    def puestos(self) -> dict[int, int]:
        """El grupo guardado de cada archivo, aunque ya no esté en el disco."""
        return {f["archivo"]: f["grupo"] for f in self._leer("SELECT archivo, grupo FROM veredictos")}

    def numero_nuevo(self) -> int:
        return self._leer("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM archivos")[0]["n"]

    def reponer(
        self, a: Archivo, grupo: int, motivo: str, medicion: Medicion, relaciones: Iterable[Relacion]
    ) -> None:
        """Pone un archivo como estaba, con ese número. Olvida lo que se sabía de él o de su ruta."""
        m = a.metadatos
        with self._conexion() as c:
            c.execute("DELETE FROM archivos WHERE id = ? OR ruta = ?", (a.id, a.ruta))
            c.execute(Consultas.REPONER_ARCHIVO, (
                a.id, a.ruta, a.tipo, a.tamano, a.mtime_ns, a.contenido, m.ancho, m.alto, m.duracion,
                m.fps, m.bitrate, m.codec, a.error,
            ))
            c.execute(Consultas.GUARDAR_VEREDICTO,
                      (a.id, grupo, motivo, 0, json.dumps(asdict(medicion))))
            c.executemany(Consultas.GUARDAR_RELACION, [_de_relacion(r) for r in relaciones])

    def pasos(self) -> list[Paso]:
        return [_a_paso(f) for f in self._leer(Consultas.PASOS)]

    def paso(self, identificador: int) -> Paso | None:
        filas = self._leer(Consultas.PASO, identificador)
        return _a_paso(filas[0]) if filas else None

    def guardar_paso(self, p: Paso) -> None:
        fila = (p.momento, p.texto, p.lote, int(p.deshecho), json.dumps(p.grupos), json.dumps(p.claves),
                json.dumps(p.datos))
        if p.id is None:
            self._escribir(Consultas.ANOTAR_PASO, [fila])
        else:
            self._escribir(Consultas.CAMBIAR_PASO, [(*fila, p.id)])

    def olvidar_pasos(self, identificadores: Iterable[int]) -> None:
        self._escribir("DELETE FROM pasos WHERE id = ?", [(i,) for i in identificadores])

    def numeros_en_historial(self) -> set[int]:
        """Los de los grupos que se nombran en él: si pasaran a ser de otro, deshacer lo cambiaría."""
        return {n for f in self._leer("SELECT grupos FROM pasos") for n in json.loads(f["grupos"])}

    def recordar_tirado(self, contenido: str, ruta: str, sitio: str) -> None:
        self._escribir("INSERT OR REPLACE INTO tirados VALUES (?, ?, ?)", [(contenido, ruta, sitio)])

    def sitio_del_tirado(self, contenido: str, ruta: str) -> str | None:
        consulta = "SELECT sitio FROM tirados WHERE contenido = ? AND ruta = ?"
        filas = self._leer(consulta, contenido, ruta)
        return filas[0]["sitio"] if filas else None

    def olvidar_tirado(self, contenido: str, ruta: str) -> None:
        self._escribir("DELETE FROM tirados WHERE contenido = ? AND ruta = ?", [(contenido, ruta)])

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

    def contenidos_incrustados(self, modelo: str) -> set[str]:
        return {f["contenido"] for f in self._leer(Consultas.CONTENIDOS_INCRUSTADOS, modelo)}

    def incrustaciones(self, modelo: str, de: Collection[str] | None = None) -> dict[str, bytes]:
        """Las de un modelo: todas, o las de esos contenidos."""
        if de is not None and len(de) == 1:
            filas = self._leer(Consultas.INCRUSTACION, modelo, *de)
        else:
            filas = self._leer(Consultas.INCRUSTACIONES, modelo)
        return {f["contenido"]: f["datos"] for f in filas if de is None or f["contenido"] in de}
