"""
=============================================================================
AEGIS VISION — Gestor de eventos y alertas
=============================================================================
Encapsula toda la lógica de:
  - Registro de eventos en base de datos (persona / movimiento)
  - Cooldowns entre eventos
  - Evidencias fotográficas
  - Alertas sonoras
  - Activación del proyector (dispositivo 2)
  - Auto-recolección de muestras para IA

El MotorDeteccion delega en esta clase: single responsibility + testable.
=============================================================================
"""

from __future__ import annotations

import datetime
import queue
import threading
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

from .base_datos import BaseDatosProtocol
from .configuracion import Configuracion
from .log import get_logger
from . import utilidades

log = get_logger(__name__)


class GestorEventos:
    """
    Gestiona el ciclo de vida de eventos de detección.

    Decisiones de diseño:
    - Sin estado de detección (eso pertenece al Motor)
    - Solo sabe: ¿hay persona confirmada? ¿hay movimiento? ¿frame actual?
    - Inyecta dependencias (DB, config, callbacks) para testabilidad.
    - Los efectos secundarios (INSERT + evidencia + alertas) se ejecutan en
      el hilo de llamada por defecto (determinista para tests y API) y en un
      hilo propio cuando ``asincrono`` está activo (bucle del motor), para
      que una BD lenta (Neon) o el codificado JPEG no bajen los FPS.
    """

    def __init__(
        self,
        db: BaseDatosProtocol,
        config: Configuracion,
        carpeta_evidencia: Path,
        proyector_fn: Callable[[], bool],
        alerta_fn: Callable[[], None],
        clasificador_fn: Callable[[], Any] | None = None,  # para auto-muestras
    ):
        self.db = db
        self.config = config
        self.carpeta_evidencia = carpeta_evidencia
        self._proyector_fn = proyector_fn
        self._alerta_fn = alerta_fn
        self._clasificador_fn = clasificador_fn

        # Estado interno de cooldowns y contadores
        self._ultimo_evento_ts = 0.0
        self._ultimo_movimiento_ts = 0.0
        self._ultima_muestra_ts = 0.0
        self._frames_movimiento_sin_confirmar = 0
        self._persona_previa = False
        self._movimiento_previo = False
        self.eventos_registrados = 0
        self.ultimo_evento: dict[str, Any] | None = None

        # Thread safety para contadores compartidos
        self._lock = threading.RLock()

        # Cola de efectos secundarios (ver _ejecutar_efecto/drenar/detener)
        self.asincrono = False
        self._cola_efectos: queue.Queue = queue.Queue()
        self._pendientes = 0
        self._hilo_efectos: threading.Thread | None = None
        self._sentinela = object()

    # ----------------------------------------------------------------------
    # API pública
    # ----------------------------------------------------------------------
    def procesar(
        self,
        hay_movimiento: bool,
        hay_persona: bool,
        confirmada: bool,
        confianza: float,
        fuente: str,
        frame: np.ndarray,
        cajas: list[tuple[int, int, int, int]],
        personas: list[dict[str, Any]],
        mejor_caja: tuple[int, int, int, int] | None,
        frames_confirmacion: int,
        solo_personas: bool,
    ) -> dict[str, Any] | None:
        """
        Evalúa si se debe registrar un evento y ejecuta efectos colaterales.

        Returns:
            dict del evento registrado o None si no hay evento nuevo.
        """
        ahora = time.time()
        evento_registrado: dict[str, Any] | None = None

        with self._lock:
            # Resetear contador de movimiento sin confirmar cuando:
            # - la escena se calma (no hay movimiento)
            # - o la IA confirma a la persona (cruce legítimo)
            if not hay_movimiento or confirmada:
                self._frames_movimiento_sin_confirmar = 0

            # --- BORDE DE ENTRADA: objetivo recién confirmado ---
            if confirmada and not self._persona_previa:
                cooldown_evento = max(0, float(
                    self.config.obtener("deteccion.cooldown_evento", 10)
                ))
                if (ahora - self._ultimo_evento_ts) >= cooldown_evento:
                    # El cooldown se consume al decidir (no al terminar el
                    # efecto): imprescindible en modo asíncrono.
                    self._ultimo_evento_ts = ahora
                    modo_basico = not solo_personas
                    tipo = "movimiento" if modo_basico else "persona"
                    evento_registrado = self._ejecutar_efecto(
                        self._registrar_evento_confirmado,
                        (confianza, fuente, frame, personas, modo_basico),
                        pendiente={"tipo": tipo, "estado": "confirmado"},
                    )

            # --- MOVIMIENTO SIN CONFIRMACIÓN HUMANA (modo solo_personas) ---
            elif solo_personas and hay_movimiento and not confirmada:
                cooldown_mov = max(0, float(
                    self.config.obtener("deteccion.cooldown_movimiento", 30)
                ))
                self._frames_movimiento_sin_confirmar += 1
                if (
                    self._frames_movimiento_sin_confirmar > frames_confirmacion
                    and (ahora - self._ultimo_movimiento_ts) >= cooldown_mov
                ):
                    self._ultimo_movimiento_ts = ahora
                    evento_registrado = self._ejecutar_efecto(
                        self._registrar_evento_movimiento,
                        (frame, cajas),
                        pendiente={"tipo": "movimiento", "estado": "descartado"},
                    )

            # Actualizar estado previo para detección de bordes
            self._persona_previa = confirmada
            self._movimiento_previo = hay_movimiento

            # --- AUTO-RECOLECCIÓN DE MUESTRAS (persona confirmada) ---
            # (siempre síncrona: es entrenamiento, no una alerta)
            if evento_registrado and evento_registrado.get("tipo") == "persona":
                self._recolectar_muestra_auto(frame, "persona", ahora, mejor_caja)

            # --- AUTO-RECOLECCIÓN DE MUESTRAS (fondo tras movimiento descartado) ---
            if evento_registrado and evento_registrado.get("tipo") == "movimiento":
                if self.config.obtener("ia.auto_fondo", False):
                    self._recolectar_muestra_auto(frame, "fondo", ahora, None)

        return evento_registrado

    # ----------------------------------------------------------------------
    # Efectos secundarios: síncronos o en hilo propio (modo del bucle)
    # ----------------------------------------------------------------------
    def _ejecutar_efecto(
        self,
        funcion: Callable[..., dict[str, Any]],
        args: tuple,
        pendiente: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Ejecuta un efecto (INSERT + evidencia + alertas) según el modo.

        - Síncrono: devuelve el evento real creado (con id y fecha).
        - Asíncrono: lo encola al hilo de efectos y devuelve de inmediato un
          marcador ``{"pendiente": True}`` con el mismo tipo y estado.
        """
        if not self.asincrono:
            return funcion(*args)
        self._arrancar_hilo_efectos()
        with self._lock:
            self._pendientes += 1
        self._cola_efectos.put((funcion, args))
        return {**pendiente, "pendiente": True}

    def _arrancar_hilo_efectos(self) -> None:
        hilo = self._hilo_efectos
        if hilo is None or not hilo.is_alive():
            self._hilo_efectos = threading.Thread(
                target=self._bucle_efectos, daemon=True, name="aegis-eventos"
            )
            self._hilo_efectos.start()

    def _bucle_efectos(self) -> None:
        while True:
            item = self._cola_efectos.get()
            if item is self._sentinela:
                break
            funcion, args = item
            try:
                funcion(*args)
            except Exception as exc:  # el hilo nunca debe tumbar el sistema
                log.error("efecto_evento_fallido", error=str(exc))
            finally:
                with self._lock:
                    self._pendientes -= 1

    def drenar(self, timeout: float = 5.0) -> bool:
        """Espera a que no queden efectos pendientes (``True`` si se drenó)."""
        limite = time.time() + timeout
        while time.time() < limite:
            with self._lock:
                if self._pendientes <= 0:
                    return True
            time.sleep(0.01)
        return False

    def detener(self) -> None:
        """Drena los efectos pendientes y detiene el hilo (si lo hay)."""
        self.drenar(2.0)
        self.asincrono = False  # a partir de aquí, efectos en el llamante
        hilo = self._hilo_efectos
        if hilo is not None and hilo.is_alive():
            self._cola_efectos.put(self._sentinela)
            hilo.join(timeout=2.0)

    # ----------------------------------------------------------------------
    # Registro de eventos (ejecutados por _ejecutar_efecto)
    # ----------------------------------------------------------------------
    def _registrar_evento_confirmado(
        self,
        confianza: float,
        fuente: str,
        frame: np.ndarray,
        personas: list[dict[str, Any]],
        modo_basico: bool,
    ) -> dict[str, Any]:
        """
        Registra el evento de un objetivo recién confirmado.

        - IA (``modo_basico=False``): evento ``persona`` + ``confirmado``.
        - Modo básico (``solo_personas=False``): ``movimiento`` +
          ``confirmado`` (antes se etiquetaba erróneamente como "persona").
        """
        n_objetivos = len(personas) if personas else 1
        zona = str(self.config.obtener("zona.nombre", "Pasillo de acceso"))
        tipo = "movimiento" if modo_basico else "persona"
        if modo_basico:
            descripcion = (
                f"Movimiento confirmado en {zona} ({n_objetivos} objetivo/s)"
            )
        else:
            descripcion = (
                f"Persona detectada en {zona} "
                f"({n_objetivos} objetivo/s, IA: {fuente or 'movimiento'})"
            )

        captura = ""
        if self.config.obtener("alertas.evidencia", True):
            captura = self.guardar_evidencia(frame, tipo)

        try:
            evento = self.db.registrar_evento(
                tipo=tipo,
                estado="confirmado",
                confianza=round(confianza, 3),
                personas=n_objetivos,
                zona=zona,
                descripcion=descripcion,
                captura=captura,
            )
        except Exception as exc:  # una BD caída no debe parar la vigilancia
            log.error("evento_registro_fallido", tipo=tipo, error=str(exc))
            return {}

        self.ultimo_evento = evento
        self.eventos_registrados += 1

        log.info(
            "evento_registrado",
            numero=self.eventos_registrados,
            tipo=tipo,
            fecha=evento["fecha"],
            descripcion=descripcion,
        )

        # Alertas
        if self.config.obtener("alertas.sonido", True):
            threading.Thread(
                target=self._alerta_fn, daemon=True, name="aegis-alerta"
            ).start()
        if self.config.obtener("alertas.proyector", True):
            if self._proyector_fn():
                log.info("proyector_imagen_proyectada")

        return evento

    def _registrar_evento_movimiento(
        self,
        frame: np.ndarray,
        cajas: list[tuple[int, int, int, int]],
    ) -> dict[str, Any]:
        fuerza = utilidades.fuerza_movimiento(frame.shape, cajas)
        try:
            evento = self.db.registrar_evento(
                tipo="movimiento",
                estado="descartado",
                confianza=round(fuerza, 3),
                personas=0,
                zona=str(self.config.obtener("zona.nombre", "Pasillo de acceso")),
                descripcion="Movimiento sin confirmación humana (objeto/sombra)",
            )
        except Exception as exc:
            log.error("evento_registro_fallido", tipo="movimiento", error=str(exc))
            return {}

        self.ultimo_evento = evento
        self.eventos_registrados += 1
        log.info(
            "movimiento_descartado",
            fuerza=round(fuerza, 3),
            detalle="no se activó el proyector",
        )
        return evento

    # ----------------------------------------------------------------------
    # Evidencias
    # ----------------------------------------------------------------------
    def guardar_evidencia(self, frame: np.ndarray, prefijo: str = "evidencia") -> str:
        """Guarda una fotografía de evidencia y devuelve la ruta relativa."""
        marca = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        nombre = f"{prefijo}_{marca}.jpg"
        ruta = self.carpeta_evidencia / nombre
        if not utilidades.guardar_imagen(ruta, frame):
            return ""
        try:
            return str(ruta.relative_to(Path.cwd()))
        except ValueError:
            return str(ruta)

    # ----------------------------------------------------------------------
    # Auto-recolección de muestras para entrenamiento
    # ----------------------------------------------------------------------
    def _recolectar_muestra_auto(
        self,
        frame: np.ndarray,
        etiqueta: str,
        ahora: float,
        caja_persona: tuple[int, int, int, int] | None,
    ) -> None:
        """Captura muestras para el dataset cuando la IA lo permite."""
        activa = self.config.obtener(f"ia.auto_{etiqueta}", False)
        if not activa:
            return

        if etiqueta == "persona" and caja_persona is None:
            return

        maximo = int(self.config.obtener("ia.max_muestras", 500))
        if self.db.conteo_muestras().get(etiqueta, 0) >= maximo:
            return

        cooldown = float(self.config.obtener("ia.cooldown_muestra", 8))
        if (ahora - self._ultima_muestra_ts) < cooldown:
            return

        try:
            if etiqueta == "persona" and caja_persona:
                self._capturar_muestra_persona(frame, caja_persona, "auto")
            elif etiqueta == "fondo":
                self._capturar_muestra_fondo(frame, "auto")
        except (RuntimeError, OSError, ValueError) as exc:
            log.warning("muestra_auto_fallida", etiqueta=etiqueta, error=str(exc))
            return

        self._ultima_muestra_ts = ahora

    def _capturar_muestra_persona(
        self, frame: np.ndarray, caja: tuple[int, int, int, int], fuente: str
    ) -> dict[str, Any]:
        from .clasificador import ClasificadorHumano
        clasificador = self._clasificador_fn() if self._clasificador_fn else None
        margen = getattr(clasificador, "margen", 40) if clasificador else 40

        x, y, w, h = caja
        x1 = max(0, x - margen)
        y1 = max(0, y - margen)
        x2 = min(frame.shape[1], x + w + margen)
        y2 = min(frame.shape[0], y + h + margen)
        recorte = frame[y1:y2, x1:x2]

        return self._guardar_muestra(recorte, "persona", fuente)

    def _capturar_muestra_fondo(
        self, frame: np.ndarray, fuente: str
    ) -> dict[str, Any]:
        # Usar el mayor movimiento actual o el frame completo
        recorte = frame
        return self._guardar_muestra(recorte, "fondo", fuente)

    def _guardar_muestra(
        self, recorte: np.ndarray, etiqueta: str, fuente: str
    ) -> dict[str, Any]:
        if recorte is None or recorte.size == 0:
            raise RuntimeError("No se pudo extraer la región de la muestra.")

        marca = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        carpeta = self.carpeta_evidencia.parent / "dataset" / etiqueta
        carpeta.mkdir(parents=True, exist_ok=True)
        nombre = f"muestra_{marca}.jpg"
        ruta = carpeta / nombre
        if not utilidades.guardar_imagen(ruta, recorte):
            raise OSError(f"No se pudo guardar la muestra: {ruta}")

        muestra = self.db.registrar_muestra(
            etiqueta=etiqueta,
            ruta=str(ruta),
            fuente=fuente,
            ancho=int(recorte.shape[1]),
            alto=int(recorte.shape[0]),
        )
        log.info("muestra_guardada", etiqueta=etiqueta, archivo=ruta.name)
        return muestra

    # ----------------------------------------------------------------------
    # Captura manual de muestras (API / teclas)
    # ----------------------------------------------------------------------
    def capturar_muestra_manual(
        self,
        etiqueta: str,
        frame: np.ndarray,
        cajas_movimiento: list[tuple[int, int, int, int]],
        caja_persona: tuple[int, int, int, int] | None,
        fuente: str = "manual",
    ) -> dict[str, Any]:
        """Captura una muestra para entrenar la IA (llamada desde Motor)."""
        if etiqueta not in ("persona", "fondo"):
            raise ValueError("La etiqueta debe ser 'persona' o 'fondo'.")
        if frame is None:
            raise RuntimeError("No hay fotogramas disponibles todavía.")

        if etiqueta == "persona":
            if caja_persona is None:
                raise RuntimeError(
                    "No hay persona detectada: colócate en el encuadre y "
                    "captura la muestra de nuevo."
                )
            return self._capturar_muestra_persona(frame, caja_persona, fuente)
        else:
            # Fondo: usar mayor movimiento o frame completo
            if cajas_movimiento:
                x, y, w, h = max(cajas_movimiento, key=lambda c: c[2] * c[3])
                recorte = frame[y:y + h, x:x + w]
            else:
                recorte = frame
            return self._guardar_muestra(recorte, "fondo", fuente)

    # ----------------------------------------------------------------------
    # Estado para API
    # ----------------------------------------------------------------------
    def estado(self) -> dict[str, Any]:
        with self._lock:
            return {
                "eventos_registrados": self.eventos_registrados,
                "ultimo_evento": self.ultimo_evento,
                "ultimo_evento_ts": self._ultimo_evento_ts,
                "asincrono": self.asincrono,
                "efectos_pendientes": self._pendientes,
            }

    def resetear_contadores(self) -> None:
        """Útil para tests o reinicio manual."""
        with self._lock:
            self._ultimo_evento_ts = 0.0
            self._ultimo_movimiento_ts = 0.0
            self._ultima_muestra_ts = 0.0
            self._frames_movimiento_sin_confirmar = 0
            self._persona_previa = False
            self._movimiento_previo = False
            self.eventos_registrados = 0
            self.ultimo_evento = None