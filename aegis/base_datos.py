"""
=============================================================================
AEGIS VISION — Base de Datos Dual (SQLite + PostgreSQL/Neon)
=============================================================================
Abstracción unificada para eventos y muestras de entrenamiento.

Dos implementaciones:
- SQLite: desarrollo local, tests, single-file
- PostgreSQL (Neon): producción, serverless, pooling automático

Ambas comparten la misma interfaz (BaseDatosProtocol) para inyección de dependencias.
=============================================================================
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from .ajustes import get_settings
from .log import get_logger

log = get_logger(__name__)

# ---------------------------------------------------------------------------
# psycopg es OPCIONAL: el motor por defecto es SQLite y no lo necesita.
# El import se protege para que una librería ausente —o una DLL bloqueada
# por directivas de Control de aplicaciones/AppLocker— no impida arrancar
# el sistema ni ejecutar la suite de pruebas. Si se pide PostgreSQL y
# psycopg no puede cargarse, BaseDatosPostgres lanza un error claro.
# ---------------------------------------------------------------------------
try:
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool
except ImportError as _error_psycopg:
    dict_row = None  # type: ignore[assignment]
    ConnectionPool = None  # type: ignore[assignment]
    ERROR_PSICOPG: ImportError | None = _error_psycopg
else:
    ERROR_PSICOPG = None

PSYCOPG_DISPONIBLE = ERROR_PSICOPG is None

# ---------------------------------------------------------------------------
# Esquema SQL unificado (compatible SQLite y PostgreSQL)
# ---------------------------------------------------------------------------

ESQUEMA_SQLITE = """
CREATE TABLE IF NOT EXISTS eventos (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha       TEXT NOT NULL,
    tipo        TEXT NOT NULL,
    estado      TEXT NOT NULL,
    confianza   REAL NOT NULL DEFAULT 0,
    personas    INTEGER NOT NULL DEFAULT 1,
    zona        TEXT NOT NULL DEFAULT 'Pasillo de acceso',
    descripcion TEXT NOT NULL DEFAULT '',
    captura     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_eventos_fecha ON eventos(fecha);
CREATE INDEX IF NOT EXISTS idx_eventos_tipo  ON eventos(tipo);

CREATE TABLE IF NOT EXISTS muestras (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    etiqueta TEXT NOT NULL,
    ruta     TEXT NOT NULL,
    fecha    TEXT NOT NULL,
    fuente   TEXT NOT NULL DEFAULT 'camara',
    ancho    INTEGER NOT NULL DEFAULT 0,
    alto     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_muestras_etiqueta ON muestras(etiqueta);
"""

ESQUEMA_POSTGRES = """
CREATE TABLE IF NOT EXISTS eventos (
    id          BIGSERIAL PRIMARY KEY,
    fecha       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    tipo        TEXT NOT NULL,
    estado      TEXT NOT NULL,
    confianza   REAL NOT NULL DEFAULT 0,
    personas    INTEGER NOT NULL DEFAULT 1,
    zona        TEXT NOT NULL DEFAULT 'Pasillo de acceso',
    descripcion TEXT NOT NULL DEFAULT '',
    captura     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_eventos_fecha ON eventos(fecha);
CREATE INDEX IF NOT EXISTS idx_eventos_tipo  ON eventos(tipo);

CREATE TABLE IF NOT EXISTS muestras (
    id      BIGSERIAL PRIMARY KEY,
    etiqueta TEXT NOT NULL,
    ruta     TEXT NOT NULL,
    fecha    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    fuente   TEXT NOT NULL DEFAULT 'camara',
    ancho    INTEGER NOT NULL DEFAULT 0,
    alto     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_muestras_etiqueta ON muestras(etiqueta);
"""

_TIPOS_VALIDOS = ("persona", "movimiento")
_ESTADOS_VALIDOS = ("confirmado", "descartado")
_ETIQUETAS_VALIDAS = ("persona", "fondo")


def _ahora_sqlite() -> str:
    """Fecha/hora ISO para SQLite (lexicográficamente ordenable)."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _ahora_postgres() -> datetime:
    """datetime aware para PostgreSQL."""
    return datetime.now()


def _fecha_sqlite(fecha: str | datetime | None) -> str:
    """Normaliza ``fecha`` a texto ISO para SQLite (acepta str y datetime).

    Antes un ``datetime`` se descartaba en silencio (y al revés en
    PostgreSQL); ahora ambas implementaciones aceptan los dos tipos.
    """
    if fecha is None:
        return _ahora_sqlite()
    if isinstance(fecha, datetime):
        return fecha.strftime("%Y-%m-%d %H:%M:%S")
    return str(fecha)


def _fecha_postgres(fecha: str | datetime | None):
    """Normaliza ``fecha`` para PostgreSQL (acepta str y datetime).

    psycopg adapta ambos tipos a ``timestamptz`` según el contexto del
    INSERT; si no se indica nada se usa la hora del servidor.
    """
    return _ahora_postgres() if fecha is None else fecha


def _filtros_eventos(
    marcador: str,
    tipo: str | None,
    estado: str | None,
    desde: str | None,
    hasta: str | None,
) -> tuple[str, list[Any]]:
    """
    Construye la cláusula WHERE de eventos, compartida por SQLite y PG.

    Args:
        marcador: ``"?"`` para SQLite, ``"%s"`` para PostgreSQL.

    Returns:
        ``(clausula_where, parametros)`` — la cláusula incluye el prefijo
        ``" WHERE "`` o es cadena vacía si no hay filtros.
    """
    condiciones: list[str] = []
    parametros: list[Any] = []

    if tipo:
        condiciones.append(f"tipo = {marcador}")
        parametros.append(tipo)
    if estado:
        condiciones.append(f"estado = {marcador}")
        parametros.append(estado)
    if desde:
        condiciones.append(f"fecha >= {marcador}")
        parametros.append(desde if len(desde) > 10 else desde + " 00:00:00")
    if hasta:
        condiciones.append(f"fecha <= {marcador}")
        parametros.append(hasta if len(hasta) > 10 else hasta + " 23:59:59")

    if not condiciones:
        return "", []
    return " WHERE " + " AND ".join(condiciones), parametros


# ---------------------------------------------------------------------------
# Protocolo (Interface) — Duck typing para inyección de dependencias
# ---------------------------------------------------------------------------

@runtime_checkable
class BaseDatosProtocol(Protocol):
    """Interfaz común para SQLite y PostgreSQL."""

    @property
    def tipo(self) -> str:
        """``"sqlite"`` o ``"postgresql"`` (evita adivinar por atributos privados)."""
        ...

    def registrar_evento(
        self,
        tipo: str,
        estado: str = "confirmado",
        confianza: float = 0.0,
        personas: int = 1,
        zona: str = "Pasillo de acceso",
        descripcion: str = "",
        captura: str = "",
        fecha: str | datetime | None = None,
    ) -> dict[str, Any]: ...

    def obtener_evento(self, id_evento: int) -> dict[str, Any] | None: ...

    def listar_eventos(
        self,
        limite: int = 100,
        desplazamiento: int = 0,
        tipo: str | None = None,
        estado: str | None = None,
        desde: str | None = None,
        hasta: str | None = None,
    ) -> list[dict[str, Any]]: ...

    def contar_eventos(
        self,
        tipo: str | None = None,
        estado: str | None = None,
        desde: str | None = None,
        hasta: str | None = None,
    ) -> int: ...

    def limpiar_eventos(self) -> int: ...

    def estadisticas(self, dias: int = 7) -> dict[str, Any]: ...

    def registrar_muestra(
        self,
        etiqueta: str,
        ruta: str,
        fuente: str = "camara",
        ancho: int = 0,
        alto: int = 0,
        fecha: str | datetime | None = None,
    ) -> dict[str, Any]: ...

    def listar_muestras(self, etiqueta: str | None = None) -> list[dict[str, Any]]: ...

    def conteo_muestras(self) -> dict[str, int]: ...

    def eliminar_muestras(self, etiqueta: str | None = None) -> int: ...

    def cerrar(self) -> None: ...


# ---------------------------------------------------------------------------
# Implementación SQLite (desarrollo, tests)
# ---------------------------------------------------------------------------

class BaseDatosSQLite:
    """Implementación SQLite thread-safe con WAL mode."""

    @property
    def tipo(self) -> str:
        return "sqlite"

    def __init__(self, ruta: str | Path | None = None):
        if ruta is None:
            from . import rutas
            rutas.preparar_arbol()
            ruta = str(rutas.BASE_DATOS)

        self.ruta = str(ruta)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.ruta, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row

        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(ESQUEMA_SQLITE)
            self._conn.commit()

        log.info("sqlite_inicializado", ruta=self.ruta)

    # -----------------------------------------------------------------------
    # Context manager para transacciones
    # -----------------------------------------------------------------------
    @contextmanager
    def _transaccion(self):
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    # -----------------------------------------------------------------------
    # Eventos
    # -----------------------------------------------------------------------
    def registrar_evento(
        self,
        tipo: str,
        estado: str = "confirmado",
        confianza: float = 0.0,
        personas: int = 1,
        zona: str = "Pasillo de acceso",
        descripcion: str = "",
        captura: str = "",
        fecha: str | datetime | None = None,
    ) -> dict[str, Any]:
        if tipo not in _TIPOS_VALIDOS:
            raise ValueError(f"Tipo de evento no válido: {tipo!r}")
        if estado not in _ESTADOS_VALIDOS:
            raise ValueError(f"Estado de evento no válido: {estado!r}")

        ts = _fecha_sqlite(fecha)

        with self._transaccion() as conn:
            cur = conn.execute(
                "INSERT INTO eventos (fecha, tipo, estado, confianza, personas, zona, descripcion, captura)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (ts, tipo, estado, float(confianza), int(personas), zona, descripcion, captura),
            )
            id_evento = cur.lastrowid

        return self.obtener_evento(id_evento)

    def obtener_evento(self, id_evento: int) -> dict[str, Any] | None:
        with self._lock:
            fila = self._conn.execute(
                "SELECT * FROM eventos WHERE id = ?", (id_evento,)
            ).fetchone()
        return dict(fila) if fila else None

    def listar_eventos(
        self,
        limite: int = 100,
        desplazamiento: int = 0,
        tipo: str | None = None,
        estado: str | None = None,
        desde: str | None = None,
        hasta: str | None = None,
    ) -> list[dict[str, Any]]:
        clausula, parametros = _filtros_eventos("?", tipo, estado, desde, hasta)
        sql = "SELECT * FROM eventos" + clausula
        sql += " ORDER BY fecha DESC, id DESC LIMIT ? OFFSET ?"
        parametros.extend([max(0, int(limite)), max(0, int(desplazamiento))])

        with self._lock:
            filas = self._conn.execute(sql, parametros).fetchall()
        return [dict(f) for f in filas]

    def contar_eventos(
        self,
        tipo: str | None = None,
        estado: str | None = None,
        desde: str | None = None,
        hasta: str | None = None,
    ) -> int:
        clausula, parametros = _filtros_eventos("?", tipo, estado, desde, hasta)
        sql = "SELECT COUNT(*) FROM eventos" + clausula

        with self._lock:
            fila = self._conn.execute(sql, parametros).fetchone()
        return int(fila[0])

    def limpiar_eventos(self) -> int:
        with self._transaccion() as conn:
            cur = conn.execute("DELETE FROM eventos")
            return cur.rowcount

    def estadisticas(self, dias: int = 7) -> dict[str, Any]:
        dias = max(1, int(dias))
        hoy = datetime.now().strftime("%Y-%m-%d")

        with self._lock:
            total = self._conn.execute("SELECT COUNT(*) FROM eventos").fetchone()[0]
            por_tipo = {
                fila["tipo"]: fila["n"]
                for fila in self._conn.execute(
                    "SELECT tipo, COUNT(*) AS n FROM eventos GROUP BY tipo"
                )
            }
            por_estado = {
                fila["estado"]: fila["n"]
                for fila in self._conn.execute(
                    "SELECT estado, COUNT(*) AS n FROM eventos GROUP BY estado"
                )
            }
            falsos = self._conn.execute(
                "SELECT COUNT(*) FROM eventos WHERE tipo = 'movimiento' AND confianza < 0.4"
            ).fetchone()[0]
            objetos = self._conn.execute(
                "SELECT COUNT(*) FROM eventos WHERE tipo = 'movimiento' AND confianza >= 0.4"
            ).fetchone()[0]

            # Serie por hora de hoy (24 barras)
            filas_hora = self._conn.execute(
                "SELECT substr(fecha, 12, 2) AS hora, COUNT(*) AS n "
                "FROM eventos WHERE fecha LIKE ? GROUP BY hora",
                (hoy + "%",),
            ).fetchall()
            por_hora = [0] * 24
            for fila in filas_hora:
                por_hora[int(fila["hora"])] = fila["n"]

            # Serie por día (últimos N días): una única consulta agregada
            filas_dia = self._conn.execute(
                "SELECT substr(fecha, 1, 10) AS dia, COUNT(*) AS n,"
                " SUM(CASE WHEN tipo = 'persona' THEN 1 ELSE 0 END) AS n_persona"
                " FROM eventos GROUP BY dia"
            ).fetchall()
            mapa_dia = {f["dia"]: (f["n"], f["n_persona"]) for f in filas_dia}
            por_dia: list[dict[str, Any]] = []
            for i in range(dias - 1, -1, -1):
                dia = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
                n, n_personas = mapa_dia.get(dia, (0, 0))
                por_dia.append({"fecha": dia, "total": int(n), "personas": int(n_personas)})

            ultima = self._conn.execute(
                "SELECT MAX(fecha) FROM eventos"
            ).fetchone()[0]

        return {
            "total": int(total),
            "personas": int(por_tipo.get("persona", 0)),
            "movimientos": int(por_tipo.get("movimiento", 0)),
            "confirmados": int(por_estado.get("confirmado", 0)),
            "descartados": int(por_estado.get("descartado", 0)),
            "objetos": int(objetos),
            "falsos_positivos": int(falsos),
            "por_hora": por_hora,
            "por_dia": por_dia,
            "ultima_actividad": ultima,
            "generado": _ahora_sqlite(),
        }

    # -----------------------------------------------------------------------
    # Muestras de entrenamiento
    # -----------------------------------------------------------------------
    def registrar_muestra(
        self,
        etiqueta: str,
        ruta: str,
        fuente: str = "camara",
        ancho: int = 0,
        alto: int = 0,
        fecha: str | datetime | None = None,
    ) -> dict[str, Any]:
        if etiqueta not in _ETIQUETAS_VALIDAS:
            raise ValueError(f"Etiqueta no válida: {etiqueta!r}")

        ts = _fecha_sqlite(fecha)

        with self._transaccion() as conn:
            cur = conn.execute(
                "INSERT INTO muestras (etiqueta, ruta, fecha, fuente, ancho, alto)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (etiqueta, ruta, ts, fuente, int(ancho), int(alto)),
            )
            id_muestra = cur.lastrowid
            fila = conn.execute(
                "SELECT * FROM muestras WHERE id = ?", (id_muestra,)
            ).fetchone()
        return dict(fila)

    def listar_muestras(self, etiqueta: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if etiqueta:
                filas = self._conn.execute(
                    "SELECT * FROM muestras WHERE etiqueta = ? ORDER BY id",
                    (etiqueta,),
                ).fetchall()
            else:
                filas = self._conn.execute(
                    "SELECT * FROM muestras ORDER BY id"
                ).fetchall()
        return [dict(f) for f in filas]

    def conteo_muestras(self) -> dict[str, int]:
        with self._lock:
            filas = self._conn.execute(
                "SELECT etiqueta, COUNT(*) AS n FROM muestras GROUP BY etiqueta"
            ).fetchall()
        conteo = {"persona": 0, "fondo": 0}
        for fila in filas:
            conteo[fila["etiqueta"]] = fila["n"]
        return conteo

    def eliminar_muestras(self, etiqueta: str | None = None) -> int:
        with self._transaccion() as conn:
            if etiqueta:
                cur = conn.execute(
                    "DELETE FROM muestras WHERE etiqueta = ?", (etiqueta,)
                )
            else:
                cur = conn.execute("DELETE FROM muestras")
            return cur.rowcount

    # -----------------------------------------------------------------------
    # Cierre
    # -----------------------------------------------------------------------
    def cerrar(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass
        log.info("sqlite_cerrado", ruta=self.ruta)


# ---------------------------------------------------------------------------
# Implementación PostgreSQL/Neon (producción)
# ---------------------------------------------------------------------------

class BaseDatosPostgres:
    """Implementación PostgreSQL con pool de conexiones (Neon-ready)."""

    @property
    def tipo(self) -> str:
        return "postgresql"

    def __init__(self, database_url: str | None = None, pool_size: int = 5):
        self.database_url = database_url or get_settings().database_url
        if not self.database_url:
            raise ValueError("database_url requerido para PostgreSQL (configura AEGIS_DATABASE_URL o settings.database_url)")
        if not PSYCOPG_DISPONIBLE:
            raise RuntimeError(
                "psycopg no está disponible; instala las dependencias "
                "(pip install -r requirements.txt) o usa SQLite, el motor "
                f"por defecto. Detalle: {ERROR_PSICOPG}"
            ) from ERROR_PSICOPG

        # Connection pool optimizado para Neon (serverless)
        self._pool = ConnectionPool(
            self.database_url,
            min_size=1,
            max_size=pool_size,
            kwargs={"row_factory": dict_row, "autocommit": True},
            open=False,  # Se abre bajo demanda
        )
        self._inicializado = False
        self._candado_init = threading.Lock()
        log.info("postgres_pool_creado", pool_size=pool_size)

    def _asegurar_inicializado(self) -> None:
        """Abre el pool y crea el esquema de forma perezosa y thread-safe.

        La flag se marca DESPUÉS de crear el esquema con éxito (antes, un
        fallo dejaba la BD "inicializada" sin tablas) y bajo candado para
        que dos hilos de Flask no ejecuten el esquema a la vez.
        """
        if self._inicializado:
            return
        with self._candado_init:
            if self._inicializado:
                return
            self._pool.open()
            with self._pool.connection() as conn:
                conn.execute(ESQUEMA_POSTGRES)
            self._inicializado = True
            log.info("postgres_esquema_inicializado")

    @contextmanager
    def _conexion(self):
        self._asegurar_inicializado()
        with self._pool.connection() as conn:
            yield conn

    # -----------------------------------------------------------------------
    # Helpers para compatibilidad de tipos
    # -----------------------------------------------------------------------
    @staticmethod
    def _normalizar_evento(fila: dict[str, Any]) -> dict[str, Any]:
        """Convierte tipos PG a formato común (fecha -> str ISO)."""
        if fila and "fecha" in fila and isinstance(fila["fecha"], datetime):
            fila["fecha"] = fila["fecha"].strftime("%Y-%m-%d %H:%M:%S")
        return fila

    @staticmethod
    def _normalizar_muestra(fila: dict[str, Any]) -> dict[str, Any]:
        if fila and "fecha" in fila and isinstance(fila["fecha"], datetime):
            fila["fecha"] = fila["fecha"].strftime("%Y-%m-%d %H:%M:%S")
        return fila

    # -----------------------------------------------------------------------
    # Eventos
    # -----------------------------------------------------------------------
    def registrar_evento(
        self,
        tipo: str,
        estado: str = "confirmado",
        confianza: float = 0.0,
        personas: int = 1,
        zona: str = "Pasillo de acceso",
        descripcion: str = "",
        captura: str = "",
        fecha: str | datetime | None = None,
    ) -> dict[str, Any]:
        if tipo not in _TIPOS_VALIDOS:
            raise ValueError(f"Tipo de evento no válido: {tipo!r}")
        if estado not in _ESTADOS_VALIDOS:
            raise ValueError(f"Estado de evento no válido: {estado!r}")

        ts = _fecha_postgres(fecha)

        with self._conexion() as conn:
            cur = conn.execute(
                "INSERT INTO eventos (fecha, tipo, estado, confianza, personas, zona, descripcion, captura)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING *",
                (ts, tipo, estado, float(confianza), int(personas), zona, descripcion, captura),
            )
            fila = cur.fetchone()
        return self._normalizar_evento(fila)

    def obtener_evento(self, id_evento: int) -> dict[str, Any] | None:
        with self._conexion() as conn:
            fila = conn.execute(
                "SELECT * FROM eventos WHERE id = %s", (id_evento,)
            ).fetchone()
        return self._normalizar_evento(fila) if fila else None

    def listar_eventos(
        self,
        limite: int = 100,
        desplazamiento: int = 0,
        tipo: str | None = None,
        estado: str | None = None,
        desde: str | None = None,
        hasta: str | None = None,
    ) -> list[dict[str, Any]]:
        clausula, parametros = _filtros_eventos("%s", tipo, estado, desde, hasta)
        sql = "SELECT * FROM eventos" + clausula
        sql += " ORDER BY fecha DESC, id DESC LIMIT %s OFFSET %s"
        parametros.extend([max(0, int(limite)), max(0, int(desplazamiento))])

        with self._conexion() as conn:
            filas = conn.execute(sql, parametros).fetchall()
        return [self._normalizar_evento(f) for f in filas]

    def contar_eventos(
        self,
        tipo: str | None = None,
        estado: str | None = None,
        desde: str | None = None,
        hasta: str | None = None,
    ) -> int:
        clausula, parametros = _filtros_eventos("%s", tipo, estado, desde, hasta)
        sql = "SELECT COUNT(*) FROM eventos" + clausula

        with self._conexion() as conn:
            fila = conn.execute(sql, parametros).fetchone()
        return int(fila["count"]) if fila else 0

    def limpiar_eventos(self) -> int:
        with self._conexion() as conn:
            cur = conn.execute("DELETE FROM eventos")
            return cur.rowcount

    def estadisticas(self, dias: int = 7) -> dict[str, Any]:
        dias = max(1, int(dias))
        hoy = datetime.now().strftime("%Y-%m-%d")

        with self._conexion() as conn:
            total = conn.execute("SELECT COUNT(*) FROM eventos").fetchone()["count"]
            por_tipo_rows = conn.execute(
                "SELECT tipo, COUNT(*) AS n FROM eventos GROUP BY tipo"
            ).fetchall()
            por_estado_rows = conn.execute(
                "SELECT estado, COUNT(*) AS n FROM eventos GROUP BY estado"
            ).fetchall()
            falsos = conn.execute(
                "SELECT COUNT(*) FROM eventos WHERE tipo = 'movimiento' AND confianza < 0.4"
            ).fetchone()["count"]
            objetos = conn.execute(
                "SELECT COUNT(*) FROM eventos WHERE tipo = 'movimiento' AND confianza >= 0.4"
            ).fetchone()["count"]

            # Serie por hora de hoy
            filas_hora = conn.execute(
                "SELECT EXTRACT(HOUR FROM fecha)::int AS hora, COUNT(*) AS n "
                "FROM eventos WHERE fecha >= %s GROUP BY hora",
                (hoy,),
            ).fetchall()
            por_hora = [0] * 24
            for fila in filas_hora:
                por_hora[fila["hora"]] = fila["n"]

            # Serie por día: una única consulta agregada
            filas_dia = conn.execute(
                "SELECT to_char(date_trunc('day', fecha), 'YYYY-MM-DD') AS dia,"
                " COUNT(*) AS n,"
                " SUM(CASE WHEN tipo = 'persona' THEN 1 ELSE 0 END) AS n_persona"
                " FROM eventos GROUP BY dia"
            ).fetchall()
            mapa_dia = {f["dia"]: (f["n"], f["n_persona"]) for f in filas_dia}
            por_dia: list[dict[str, Any]] = []
            for i in range(dias - 1, -1, -1):
                dia = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
                n, n_personas = mapa_dia.get(dia, (0, 0))
                por_dia.append({"fecha": dia, "total": int(n), "personas": int(n_personas)})

            ultima = conn.execute("SELECT MAX(fecha) FROM eventos").fetchone()["max"]

        return {
            "total": int(total),
            "personas": int(next((r["n"] for r in por_tipo_rows if r["tipo"] == "persona"), 0)),
            "movimientos": int(next((r["n"] for r in por_tipo_rows if r["tipo"] == "movimiento"), 0)),
            "confirmados": int(next((r["n"] for r in por_estado_rows if r["estado"] == "confirmado"), 0)),
            "descartados": int(next((r["n"] for r in por_estado_rows if r["estado"] == "descartado"), 0)),
            "objetos": int(objetos),
            "falsos_positivos": int(falsos),
            "por_hora": por_hora,
            "por_dia": por_dia,
            "ultima_actividad": ultima.strftime("%Y-%m-%d %H:%M:%S") if ultima else None,
            "generado": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    # -----------------------------------------------------------------------
    # Muestras
    # -----------------------------------------------------------------------
    def registrar_muestra(
        self,
        etiqueta: str,
        ruta: str,
        fuente: str = "camara",
        ancho: int = 0,
        alto: int = 0,
        fecha: str | datetime | None = None,
    ) -> dict[str, Any]:
        if etiqueta not in _ETIQUETAS_VALIDAS:
            raise ValueError(f"Etiqueta no válida: {etiqueta!r}")

        ts = _fecha_postgres(fecha)

        with self._conexion() as conn:
            cur = conn.execute(
                "INSERT INTO muestras (etiqueta, ruta, fecha, fuente, ancho, alto)"
                " VALUES (%s, %s, %s, %s, %s, %s) RETURNING *",
                (etiqueta, ruta, ts, fuente, int(ancho), int(alto)),
            )
            fila = cur.fetchone()
        return self._normalizar_muestra(fila)

    def listar_muestras(self, etiqueta: str | None = None) -> list[dict[str, Any]]:
        with self._conexion() as conn:
            if etiqueta:
                filas = conn.execute(
                    "SELECT * FROM muestras WHERE etiqueta = %s ORDER BY id",
                    (etiqueta,),
                ).fetchall()
            else:
                filas = conn.execute(
                    "SELECT * FROM muestras ORDER BY id"
                ).fetchall()
        return [self._normalizar_muestra(f) for f in filas]

    def conteo_muestras(self) -> dict[str, int]:
        with self._conexion() as conn:
            filas = conn.execute(
                "SELECT etiqueta, COUNT(*) AS n FROM muestras GROUP BY etiqueta"
            ).fetchall()
        conteo = {"persona": 0, "fondo": 0}
        for fila in filas:
            conteo[fila["etiqueta"]] = fila["n"]
        return conteo

    def eliminar_muestras(self, etiqueta: str | None = None) -> int:
        with self._conexion() as conn:
            if etiqueta:
                cur = conn.execute("DELETE FROM muestras WHERE etiqueta = %s", (etiqueta,))
            else:
                cur = conn.execute("DELETE FROM muestras")
            return cur.rowcount

    # -----------------------------------------------------------------------
    # Cierre
    # -----------------------------------------------------------------------
    def cerrar(self) -> None:
        if self._inicializado:
            self._pool.close()
            self._inicializado = False
            log.info("postgres_pool_cerrado")


# ---------------------------------------------------------------------------
# Factory — Selecciona implementación según configuración
# ---------------------------------------------------------------------------

def crear_base_datos(
    database_url: str | None = None,
    pool_size: int = 5,
    forzar_sqlite: bool = False,
) -> BaseDatosProtocol:
    """
    Factory para crear la base de datos apropiada.

    Args:
        database_url: Connection string PostgreSQL. Si None, usa settings.
        pool_size: Tamaño del pool de conexiones (solo PostgreSQL).
        forzar_sqlite: Ignora database_url y usa SQLite local.

    Returns:
        Instancia implementando BaseDatosProtocol.
    """
    if forzar_sqlite or not (database_url or get_settings().database_url):
        log.info("usando_sqlite_local")
        return BaseDatosSQLite()
    else:
        log.info("usando_postgresql_neon")
        return BaseDatosPostgres(database_url=database_url, pool_size=pool_size)


# ---------------------------------------------------------------------------
# Compatibilidad: Alias BaseDatos -> factory (para código legacy)
# ---------------------------------------------------------------------------

class BaseDatos:
    """
    Wrapper de compatibilidad que delega a la implementación real.

    Uso legacy: db = BaseDatos()  # Usa settings.database_url o SQLite
    """

    def __init__(self, ruta: str | None = None):
        # Si se pasa ruta, es SQLite explícito
        if ruta:
            self._impl = BaseDatosSQLite(ruta)
        else:
            self._impl = crear_base_datos()

    # Delegación dinámica
    def __getattr__(self, name: str) -> Any:
        return getattr(self._impl, name)


# Exportar protocol para type hints
__all__ = [
    "BaseDatosProtocol",
    "BaseDatosSQLite",
    "BaseDatosPostgres",
    "BaseDatos",
    "crear_base_datos",
    "PSYCOPG_DISPONIBLE",
    "ERROR_PSICOPG",
]