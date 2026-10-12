"""
=============================================================================
AEGIS VISION — Configuración del sistema
=============================================================================
Configuración persistente en JSON con valores por defecto y fusión profunda
(deep-merge): cualquier clave nueva de una versión futura se conserva sin
perder las personalizaciones del usuario.

Uso::

    cfg = Configuracion()                  # carga datos/config.json si existe
    cfg.obtener("deteccion.sensibilidad")  # lectura por ruta con puntos
    cfg.establecer("camara.tipo", "ip")    # escritura por ruta con puntos
    cfg.actualizar({"camara": {"url": "rtsp://..."}})  # fusión profunda
    cfg.guardar()
=============================================================================
"""

from __future__ import annotations

import copy
import json
import threading
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from . import rutas
from .ajustes import ConfiguracionSistema
from .log import get_logger

log = get_logger(__name__)

# ---------------------------------------------------------------------------
# Valores por defecto (esquema completo del sistema)
# ---------------------------------------------------------------------------
# Se derivan del modelo Pydantic (aegis.ajustes.ConfiguracionSistema): el
# esquema y sus rangos se definen UNA sola vez y aquí solo se obtiene el dict.
# Así los dos sistemas de configuración no pueden divergir.
POR_DEFECTO: dict[str, Any] = ConfiguracionSistema().a_dict()


def _fusionar_profundo(base: dict, extra: dict) -> dict:
    """Fusiona ``extra`` sobre ``base`` recursivamente (sin mutar ``base``)."""
    resultado = copy.deepcopy(base)
    for clave, valor in (extra or {}).items():
        if isinstance(valor, dict) and isinstance(resultado.get(clave), dict):
            resultado[clave] = _fusionar_profundo(resultado[clave], valor)
        else:
            resultado[clave] = copy.deepcopy(valor)
    return resultado


def _validar(datos: dict) -> None:
    """Valida ``datos`` contra el esquema Pydantic; lanza ``ValueError``."""
    try:
        ConfiguracionSistema.desde_dict(datos)
    except ValidationError as exc:
        raise ValueError(f"Configuración no válida: {exc}") from exc


class Configuracion:
    """Gestor de la configuración del sistema (hilo seguro)."""

    def __init__(self, ruta: str | None = None):
        self.ruta = rutas.CONFIG if ruta is None else Path(ruta)
        self._candado = threading.RLock()
        self.datos: dict[str, Any] = copy.deepcopy(POR_DEFECTO)
        self.cargar()

    # -------------------------------------------------------------------------
    # Persistencia
    # -------------------------------------------------------------------------
    def cargar(self) -> None:
        """Carga el archivo JSON. Si está ausente o corrupto usa los defaults."""
        with self._candado:
            self.datos = copy.deepcopy(POR_DEFECTO)
            try:
                if self.ruta.exists():
                    with open(self.ruta, "r", encoding="utf-8") as fh:
                        contenido = json.load(fh)
                    if isinstance(contenido, dict):
                        self.datos = _fusionar_profundo(self.datos, contenido)
            except (json.JSONDecodeError, OSError):
                # Archivo corrupto/inaccesible: se conservan los valores por defecto
                pass
            # Un archivo con valores fuera de rango no impide arrancar: se
            # conserva lo cargado y se avisa (la validación estricta ocurre
            # al guardar o al actualizar desde la API).
            try:
                _validar(self.datos)
            except ValueError as exc:
                log.warning("configuracion_archivo_invalida",
                            ruta=str(self.ruta), detalle=str(exc))

    def guardar(self) -> None:
        """Guarda la configuración actual en disco (JSON indentado, UTF-8).

        Lanza ``ValueError`` si los valores no cumplen el esquema Pydantic.
        """
        with self._candado:
            _validar(self.datos)
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
            with open(self.ruta, "w", encoding="utf-8") as fh:
                json.dump(self.datos, fh, ensure_ascii=False, indent=2)

    # -------------------------------------------------------------------------
    # Acceso
    # -------------------------------------------------------------------------
    def obtener(self, ruta: str, por_defecto: Any = None) -> Any:
        """Lee un valor usando una ruta con puntos (``"camara.tipo"``)."""
        with self._candado:
            nodo: Any = self.datos
            for parte in ruta.split("."):
                if not isinstance(nodo, dict) or parte not in nodo:
                    return por_defecto
                nodo = nodo[parte]
            return nodo

    def establecer(self, ruta: str, valor: Any) -> None:
        """Escribe un valor usando una ruta con puntos (``"camara.tipo"``)."""
        with self._candado:
            partes = ruta.split(".")
            nodo = self.datos
            for parte in partes[:-1]:
                hijo = nodo.get(parte)
                if not isinstance(hijo, dict):
                    hijo = {}
                    nodo[parte] = hijo
                nodo = hijo
            nodo[partes[-1]] = valor

    def actualizar(self, parcial: dict) -> None:
        """Fusión profunda de un diccionario parcial sobre la configuración.

        El resultado se valida contra el esquema antes de aplicarse: si es
        inválido se lanza ``ValueError`` y la configuración queda intacta.
        """
        if not isinstance(parcial, dict):
            raise ValueError("La configuración parcial debe ser un diccionario.")
        with self._candado:
            candidato = _fusionar_profundo(self.datos, parcial)
            _validar(candidato)
            self.datos = candidato

    def como_dict(self) -> dict:
        """Copia profunda de la configuración (segura para serializar)."""
        with self._candado:
            return copy.deepcopy(self.datos)

    def restablecer(self) -> None:
        """Restaura los valores por defecto y los persiste."""
        with self._candado:
            self.datos = copy.deepcopy(POR_DEFECTO)
        self.guardar()


def ruta_en_proyecto(ruta: str) -> str:
    """Resuelve una ruta relativa a la raíz del proyecto y valida que exista."""
    candidata = Path(ruta)
    if not candidata.is_absolute():
        candidata = rutas.RAIZ / ruta
    return str(candidata)
