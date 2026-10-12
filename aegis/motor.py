"""
=============================================================================
AEGIS VISION — Motor de detección de movimiento
=============================================================================
Bucle principal del sistema. Pipeline por fotograma:

   Cámara (USB / IP / archivo)
        │
        ▼
   1. Sustracción de fondo (ABS / MOG2 / KNN)  ← documentación técnica
        │
        ▼
   2. ROI de zona (pasillo: ascensor → puerta oficina) + limpieza morfológica
        │
        ▼
   3. Contornos con área mínima
        │
        ▼
   4. Filtro humano (geometría → HOG+SVM → modelo propio)   ← IA
        │
        ▼
   5. Confirmación temporal (N frames consecutivos)
        │
        ▼
   6. Evento en base de datos + evidencia + sonido + PROYECTOR
        │
        ▼ (delegado a GestorEventos)
   7. Renderizado con HUD (delegado a Renderizador)

El motor es independiente de la interfaz: la API REST (``aegis.servidor``)
lee su estado, consume su stream MJPEG y le envía cambios de configuración.
=============================================================================
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

from .ajustes import ConfiguracionSistema
from .base_datos import BaseDatosProtocol
from .clasificador import ClasificadorHumano
from .configuracion import Configuracion
from .eventos import GestorEventos
from .log import get_logger
from .sustraccion import SustraccionFondo
from .vista import Renderizador
from . import utilidades

log = get_logger(__name__)

# Disponibilidad de la GUI (opencv-python vs opencv-python-headless).
# Se comprueba de forma perezosa: crear una ventana en el import contaminaba
# la salida de `main.py --version/--help` y fallaba en entornos sin escritorio.
_GUI_DISPONIBLE: bool | None = None


def _gui_disponible() -> bool:
    """``True`` si OpenCV puede crear ventanas (se comprueba una sola vez)."""
    global _GUI_DISPONIBLE
    if _GUI_DISPONIBLE is None:
        try:
            cv2.namedWindow("__test_gui__", cv2.WINDOW_AUTOSIZE)
            cv2.destroyWindow("__test_gui__")
            _GUI_DISPONIBLE = True
        except Exception:
            _GUI_DISPONIBLE = False
            log.warning(
                "gui_no_disponible",
                mensaje="opencv-python-headless detectado; modo --gui no disponible. "
                        "Usa 'pip install opencv-python' (requiere política Windows "
                        "permisiva) o ejecuta sin --gui.",
            )
    return _GUI_DISPONIBLE


def _alerta_sonora_por_defecto() -> None:
    """Doble tono de advertencia (Windows). Se ejecuta siempre en hilo aparte."""
    try:
        import winsound
    except ImportError:
        return
    try:
        winsound.Beep(950, 140)
        winsound.Beep(720, 220)
    except Exception:
        pass


class MotorDeteccion:
    """Motor de detección en tiempo real (hilo seguro)."""

    def __init__(
        self,
        config: Configuracion,
        db: BaseDatosProtocol,
        clasificador: ClasificadorHumano | None = None,
        carpeta_evidencia: str | Path | None = None,
        proyector_fn: Callable[[], bool] | None = None,
        alerta_fn: Callable[[], None] | None = None,
    ):
        from . import rutas

        self.config = config
        self.db = db
        self.carpeta_evidencia = Path(carpeta_evidencia) if carpeta_evidencia else rutas.CAPTURAS
        self.carpeta_evidencia.mkdir(parents=True, exist_ok=True)

        det = config.obtener("deteccion")
        self.sustraccion = SustraccionFondo(
            metodo=det.get("metodo_sustraccion", "mog2"),
            sensibilidad=det.get("sensibilidad", 28),
            var_threshold=det.get("var_threshold", 50),
            dist_threshold=det.get("dist_threshold", 400),
        )
        self.clasificador = clasificador or ClasificadorHumano(
            umbral=det.get("umbral_confianza", 0.6),
            modo=det.get("modo_ia", "hibrido"),
            alto_minimo=det.get("alto_minimo_persona", 80),
            aspecto_min=det.get("aspecto_min", 0.15),
            aspecto_max=det.get("aspecto_max", 0.9),
        )

        # --- Componentes desacoplados ---
        self._proyector_fn = proyector_fn or self._proyectar_configurado
        self._eventos = GestorEventos(
            db=db,
            config=config,
            carpeta_evidencia=self.carpeta_evidencia,
            proyector_fn=self._proyector_fn,
            alerta_fn=alerta_fn or _alerta_sonora_por_defecto,
            clasificador_fn=lambda: self.clasificador,
        )
        self._renderizador = Renderizador(config)

        # Cámara
        self._cap: cv2.VideoCapture | None = None
        self.camara_abierta = False
        self.resolucion: tuple[int, int] = (0, 0)

        # Estado de detección (expuesto a la API)
        self.hay_movimiento = False
        self.hay_persona = False
        self.personas_detectadas: list[dict[str, Any]] = []
        self.cajas_movimiento: list[tuple[int, int, int, int]] = []
        self.confianza_actual = 0.0
        self.porcentaje_movimiento = 0.0
        self.fuente_actual = ""
        self.persona_confirmada = False
        self._ultimo_frame: np.ndarray | None = None
        self._ultima_caja: tuple[int, int, int, int] | None = None
        self.ultimo_jpeg: bytes | None = None

        # Confirmación temporal (estado del motor, no del gestor)
        self.frames_con_persona = 0

        # Rendimiento
        self.fps = 0.0
        self.latencia_ms = 0.0
        self.frames_procesados = 0
        self._tiempo_previo = time.time()
        # Caché de "eventos de hoy": la interfaz consulta /api/estado cada
        # segundo, y sin caché era una consulta SQL por petición (costoso en
        # PostgreSQL/Neon). (marca_de_tiempo, valor)
        self._cache_eventos_hoy: tuple[float, int] = (0.0, 0)
        # Método que representa actualmente el trackbar "Sensibilidad"
        self._metodo_trackbar = ""

        # Control del bucle
        self._detener = threading.Event()
        self._activo = False
        self._falloscamara = 0
        self._reintentos_camara = 0

        # Sincronización de parámetros de sustracción
        self._params_sincronizados: dict[str, Any] = {}

        log.info("motor_inicializado",
                 metodo_sustraccion=det.get("metodo_sustraccion"),
                 modo_ia=det.get("modo_ia"),
                 solo_personas=det.get("solo_personas"))

    # =========================================================================
    # Propiedades de conveniencia (delegación a GestorEventos)
    # =========================================================================
    @property
    def eventos_registrados(self) -> int:
        return self._eventos.eventos_registrados

    @property
    def ultimo_evento(self) -> dict[str, Any] | None:
        return self._eventos.ultimo_evento

    # =========================================================================
    # Cámara
    # =========================================================================
    def abrir_camara(self) -> bool:
        """Abre la cámara según la configuración (usb | ip | archivo)."""
        self.cerrar_camara()
        tipo = str(self.config.obtener("camara.tipo", "usb")).lower()

        if tipo == "ip":
            url = str(self.config.obtener("camara.url", "")).strip()
            if not url:
                log.error("camara_ip_sin_url")
                return False
            cap = cv2.VideoCapture(url)
        elif tipo == "archivo":
            url = str(self.config.obtener("camara.url", "")).strip()
            if not url:
                log.error("camara_archivo_sin_url")
                return False
            cap = cv2.VideoCapture(url)
        else:
            indice = int(self.config.obtener("camara.indice", 0))
            cap = cv2.VideoCapture(indice)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, int(self.config.obtener("camara.ancho", 640)))
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, int(self.config.obtener("camara.alto", 480)))

        if not cap.isOpened():
            cap.release()
            self.camara_abierta = False
            log.error("camara_no_abierta", tipo=tipo)
            return False

        self._cap = cap
        self.camara_abierta = True
        self._falloscamara = 0
        self._reintentos_camara = 0
        ancho = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        alto = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        self.resolucion = (ancho, alto)
        log.info("camara_abierta", tipo=tipo, resolucion=f"{ancho}x{alto}")
        return True

    def cerrar_camara(self) -> None:
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
        self._cap = None
        self.camara_abierta = False
        self.resolucion = (0, 0)

    def _leer_frame(self) -> np.ndarray | None:
        if self._cap is None or not self.camara_abierta:
            return None
        ok, frame = self._cap.read()
        if not ok:
            self._falloscamara += 1
            # Reintento de reconexión tras 60 fallos consecutivos
            if self._falloscamara > 60 and self._reintentos_camara < 5:
                log.warning("camara_senal_perdida_reintentando", reintentos=self._reintentos_camara + 1)
                self.abrir_camara()
                self._reintentos_camara += 1
                self._falloscamara = 0
            return None
        self._falloscamara = 0
        return frame

    # =========================================================================
    # Zona de vigilancia (ROI del pasillo)
    # =========================================================================
    def _rectangulo_zona(self, forma: tuple[int, ...]) -> tuple[int, int, int, int]:
        alto, ancho = forma[:2]
        if not self.config.obtener("zona.activa", False):
            return (0, 0, ancho, alto)
        x = int(float(self.config.obtener("zona.x", 0.0)) * ancho)
        y = int(float(self.config.obtener("zona.y", 0.0)) * alto)
        w = int(float(self.config.obtener("zona.w", 1.0)) * ancho)
        h = int(float(self.config.obtener("zona.h", 1.0)) * alto)
        x = max(0, min(x, ancho - 1))
        y = max(0, min(y, alto - 1))
        w = max(1, min(w, ancho - x))
        h = max(1, min(h, alto - y))
        return (x, y, w, h)

    def _sincronizar_sustraccion(self) -> None:
        """Aplica a la sustracción y a la IA los parámetros que cambien en config."""
        det = self.config.obtener("deteccion")
        actual = {
            "metodo": det.get("metodo_sustraccion", "mog2"),
            "sensibilidad": det.get("sensibilidad", 28),
            "var_threshold": det.get("var_threshold", 50),
            "dist_threshold": det.get("dist_threshold", 400),
        }
        if actual != self._params_sincronizados:
            self.sustraccion.actualizar_parametros(**actual)
            self._params_sincronizados = dict(actual)

        # Parámetros del clasificador humano (IA)
        umbral = float(det.get("umbral_confianza", 0.6))
        modo = str(det.get("modo_ia", "hibrido"))
        if self.clasificador.umbral != umbral:
            self.clasificador.umbral = umbral
        if self.clasificador.modo != modo and modo in ("hog", "modelo", "hibrido"):
            self.clasificador.modo = modo
        self.clasificador.alto_minimo = int(det.get("alto_minimo_persona", 80))
        self.clasificador.aspecto_min = float(det.get("aspecto_min", 0.15))
        self.clasificador.aspecto_max = float(det.get("aspecto_max", 0.9))

    # =========================================================================
    # Proceso de un fotograma (pipeline principal)
    # =========================================================================
    def procesar(self, frame: np.ndarray) -> tuple[np.ndarray, dict[str, Any]]:
        """
        Ejecuta el pipeline completo sobre un fotograma.

        Returns:
            ``(frame_salida_con_HUD, resumen)`` — el resumen también alimenta
            a la API REST.
        """
        t_inicio = time.time()
        self.frames_procesados += 1
        det = self.config.obtener("deteccion")
        solo_personas = bool(det.get("solo_personas", True))
        frames_confirmacion = max(1, int(det.get("frames_confirmacion", 3)))
        area_minima = max(50, int(det.get("area_minima", 2200)))

        self._sincronizar_sustraccion()

        # --- Fases 1-2: sustracción de fondo -------------------------------
        mascara = self.sustraccion.aplicar(frame)

        # --- ROI de la zona del pasillo -----------------------------------
        x_z, y_z, w_z, h_z = self._rectangulo_zona(frame.shape)
        zona_restringida = (x_z, y_z, w_z, h_z) != (0, 0, frame.shape[1], frame.shape[0])
        if zona_restringida:
            mascara_roi = np.zeros_like(mascara)
            mascara_roi[y_z:y_z + h_z, x_z:x_z + w_z] = mascara[y_z:y_z + h_z, x_z:x_z + w_z]
            mascara = mascara_roi

        # Limpieza morfológica
        mascara = SustraccionFondo.limpiar(mascara)

        # Porcentaje de píxeles en movimiento dentro de la zona vigilada
        pixeles_zona = max(1, w_z * h_z)
        self.porcentaje_movimiento = (
            float(cv2.countNonZero(mascara)) / pixeles_zona * 100.0
        )

        # --- Fase 3: contornos con área mínima ----------------------------
        contornos, _ = cv2.findContours(
            mascara, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )
        cajas = [
            cv2.boundingRect(c)
            for c in contornos
            if cv2.contourArea(c) >= area_minima
        ]
        hay_movimiento = len(cajas) > 0

        # --- Fase 4: filtro humano (IA) -----------------------------------
        hay_persona = False
        confianza = 0.0
        fuente = ""
        personas: list[dict[str, Any]] = []
        mejor_caja: tuple[int, int, int, int] | None = None

        if hay_movimiento and solo_personas:
            for caja in cajas:
                x, y, w, h = caja
                if not self.clasificador.pre_filtrar(x, y, w, h):
                    continue
                ok, conf, origen = self.clasificador.evaluar(frame, caja)
                if ok:
                    hay_persona = True
                    if conf >= confianza:
                        confianza, fuente, mejor_caja = conf, origen, caja
                    personas.append(
                        {"x": x, "y": y, "w": w, "h": h,
                         "confianza": round(conf, 3), "fuente": origen}
                    )
        elif hay_movimiento:
            # Modo básico: cualquier movimiento cuenta como objetivo
            confianza = utilidades.fuerza_movimiento(frame.shape, cajas)
            personas = [
                {"x": x, "y": y, "w": w, "h": h,
                 "confianza": round(confianza, 3), "fuente": "movimiento"}
                for (x, y, w, h) in cajas
            ]

        # --- Fase 5: confirmación temporal --------------------------------
        if hay_persona or (hay_movimiento and not solo_personas):
            self.frames_con_persona += 1
        else:
            self.frames_con_persona = max(0, self.frames_con_persona - 1)

        confirmada = self.frames_con_persona >= frames_confirmacion

        # --- Fase 6: eventos (delegado a GestorEventos) -------------------
        evento_registrado = self._eventos.procesar(
            hay_movimiento=hay_movimiento,
            hay_persona=hay_persona,
            confirmada=confirmada,
            confianza=confianza,
            fuente=fuente,
            frame=frame,
            cajas=cajas,
            personas=personas,
            mejor_caja=mejor_caja,
            frames_confirmacion=frames_confirmacion,
            solo_personas=solo_personas,
        )

        # Estado expuesto a la API
        self.hay_movimiento = hay_movimiento
        self.hay_persona = bool(confirmada and hay_persona)
        self.personas_detectadas = personas
        self.cajas_movimiento = cajas
        self.confianza_actual = confianza
        self.fuente_actual = fuente
        self.persona_confirmada = confirmada
        self._ultimo_frame = frame
        self._ultima_caja = mejor_caja

        # --- Renderizado (delegado a Renderizador) ------------------------
        salida = self._renderizador.renderizar(
            frame=frame,
            mascara=mascara,
            cajas_movimiento=cajas,
            personas=personas,
            confirmada=confirmada,
            hay_movimiento=hay_movimiento,
            fps=self.fps,
            latencia_ms=self.latencia_ms,
            eventos_registrados=self.eventos_registrados,
        )

        # --- Métricas ------------------------------------------------------
        t_fin = time.time()
        self.latencia_ms = (t_fin - t_inicio) * 1000.0
        dt = t_fin - self._tiempo_previo
        self._tiempo_previo = t_fin
        if dt > 0:
            self.fps = self.fps * 0.9 + (1.0 / dt) * 0.1

        # JPEG para el stream de la interfaz
        try:
            ok, buffer = cv2.imencode(
                ".jpg", salida, [cv2.IMWRITE_JPEG_QUALITY, 80]
            )
            if ok:
                self.ultimo_jpeg = buffer.tobytes()
        except cv2.error:
            pass

        resumen = {
            "hay_movimiento": hay_movimiento,
            "hay_persona": self.hay_persona,
            "confirmada": confirmada,
            "personas": len(personas),
            "cajas": len(cajas),
            "confianza": round(confianza, 3),
            "evento": evento_registrado,
            "fps": round(self.fps, 1),
            "latencia_ms": round(self.latencia_ms, 2),
        }
        return salida, resumen

    # =========================================================================
    # Evidencias y muestras (delegado a GestorEventos)
    # =========================================================================
    def guardar_evidencia(self, frame: np.ndarray, prefijo: str = "evidencia") -> str:
        """Guarda una fotografía de evidencia y devuelve la ruta relativa."""
        return self._eventos.guardar_evidencia(frame, prefijo)

    def capturar_muestra(self, etiqueta: str, fuente: str = "manual") -> dict[str, Any]:
        """
        Captura una muestra para entrenar la IA.

        - ``persona``: recorta la caja de la persona detectada.
        - ``fondo``: recorta el mayor movimiento en curso o la escena completa.
        """
        if self._ultimo_frame is None:
            raise RuntimeError("No hay fotogramas disponibles todavía.")
        return self._eventos.capturar_muestra_manual(
            etiqueta=etiqueta,
            frame=self._ultimo_frame,
            cajas_movimiento=self.cajas_movimiento,
            caja_persona=self._ultima_caja,
            fuente=fuente,
        )

    # =========================================================================
    # Proyector (dispositivo 2)
    # =========================================================================
    def _proyectar_configurado(self) -> bool:
        from . import proyector

        return proyector.proyectar_imagen(
            ruta_imagen=str(self.config.obtener("proyector.imagen")),
            duracion=int(self.config.obtener("proyector.duracion", 10)),
            monitor=int(self.config.obtener("proyector.monitor", 1)),
            pantalla_completa=bool(
                self.config.obtener("proyector.pantalla_completa", True)
            ),
        )

    def probar_proyector(self) -> bool:
        """Activa el proyector manualmente (botón de la interfaz / tecla 'p')."""
        return self._proyector_fn()

    # =========================================================================
    # Estado para la API
    # =========================================================================
    def estado(self) -> dict[str, Any]:
        """Instantánea del estado del motor (la consume la API REST)."""
        from datetime import datetime
        ahora = time.time()
        # Conteo cacheado (3 s): la interfaz llama aquí cada segundo.
        if ahora - self._cache_eventos_hoy[0] > 3.0:
            try:
                conteo = int(self.db.contar_eventos(desde=datetime.now().strftime("%Y-%m-%d")))
            except Exception:
                conteo = 0
            self._cache_eventos_hoy = (ahora, conteo)
        eventos_hoy = self._cache_eventos_hoy[1]
        return {
            "activo": self._activo,
            "camara": {
                "abierta": self.camara_abierta,
                "tipo": self.config.obtener("camara.tipo", "usb"),
                "resolucion": f"{self.resolucion[0]}x{self.resolucion[1]}",
            },
            "fps": round(self.fps, 1),
            "latencia_ms": round(self.latencia_ms, 2),
            "metodo": self.sustraccion.metodo,
            "modo_vista": self._renderizador.modo_actual(),
            "hay_movimiento": self.hay_movimiento,
            "hay_persona": self.hay_persona,
            "movimiento_pct": round(self.porcentaje_movimiento, 2),
            "personas": len(self.personas_detectadas),
            "confianza": round(self.confianza_actual, 3),
            "fuente_ia": self.fuente_actual,
            "frames_procesados": self.frames_procesados,
            "eventos_hoy": eventos_hoy,
            "eventos_totales": self.eventos_registrados,
            "zona": self.config.obtener("zona.nombre", "Pasillo de acceso"),
            "ultimo_evento": self.ultimo_evento,
            "hora": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    def frame_sin_senal(self) -> np.ndarray:
        """Genera el frame de "SIN SEÑAL" que sirve la interfaz web."""
        frame = Renderizador.frame_sin_senal()
        try:
            ok, buffer = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
            if ok:
                self.ultimo_jpeg = buffer.tobytes()
        except cv2.error:
            pass
        return frame

    # =========================================================================
    # Bucles de ejecución
    # =========================================================================
    def detener(self) -> None:
        """Solicita la parada ordenada del bucle."""
        self._detener.set()

    @property
    def activo(self) -> bool:
        return self._activo

    def recalibrar(self) -> None:
        """Re-calibra el fondo de referencia (tecla 'r')."""
        self.sustraccion.reiniciar()
        log.info("fondo_recalibrado")

    # =========================================================================
    # Trackbar "Sensibilidad": su significado depende del método activo
    # (antes solo afectaba a `abs`, así que con mog2/knn —los métodos por
    # defecto— el control no hacía nada).
    # =========================================================================
    def _posicion_trackbar_sensibilidad(self, metodo: str) -> int:
        """Valor inicial/actual del trackbar para el método indicado."""
        if metodo == "mog2":
            return max(1, min(100, int(self.config.obtener("deteccion.var_threshold", 50))))
        if metodo == "knn":
            return max(1, min(100, int(self.config.obtener("deteccion.dist_threshold", 400)) // 10))
        return max(5, min(80, int(self.config.obtener("deteccion.sensibilidad", 28))))

    def _aplicar_trackbar_sensibilidad(self, pos: int, metodo: str) -> None:
        """Traduce la posición del trackbar al parámetro real del método."""
        if metodo == "mog2":
            self.config.establecer("deteccion.var_threshold", max(1, pos))
        elif metodo == "knn":
            self.config.establecer("deteccion.dist_threshold", max(10, pos * 10))
        else:
            self.config.establecer("deteccion.sensibilidad", max(5, min(80, pos)))

    def bucle(self, mostrar_gui: bool = False) -> None:
        """
        Bucle principal de captura.

        Args:
            mostrar_gui: ``True`` abre la ventana de OpenCV con trackbars y
                controles de teclado; ``False`` funciona en segundo plano
                (modo servidor).

        Raises:
            RuntimeError: si se pide GUI pero no está disponible (opencv-python-headless).
        """
        if mostrar_gui and not _gui_disponible():
            raise RuntimeError(
                "Modo GUI no disponible: se detectó opencv-python-headless. "
                "Instala 'opencv-python' (requiere política Windows permisiva) "
                "o ejecuta sin --gui para modo servidor."
            )

        self._detener.clear()
        self._activo = True
        # En el bucle real los efectos (BD + evidencia + alertas) corren en
        # su propio hilo para no encuadernar el pipeline de detección.
        self._eventos.asincrono = True
        ventana = "Aegis Vision — Motor de Deteccion"

        if not self.camara_abierta:
            self.abrir_camara()

        if mostrar_gui:
            cv2.namedWindow(ventana, cv2.WINDOW_AUTOSIZE)
            metodo_inicial = str(self.config.obtener("deteccion.metodo_sustraccion", "mog2"))
            self._metodo_trackbar = metodo_inicial
            cv2.createTrackbar(
                "Sensibilidad", ventana,
                self._posicion_trackbar_sensibilidad(metodo_inicial), 100,
                lambda _v: None,
            )
            cv2.createTrackbar(
                "Area Min (x100)", ventana,
                max(1, int(self.config.obtener("deteccion.area_minima", 2200)) // 100),
                100, lambda _v: None,
            )
            cv2.createTrackbar(
                "Confianza IA", ventana,
                int(float(self.config.obtener("deteccion.umbral_confianza", 0.6)) * 100),
                100, lambda _v: None,
            )
            log.info("gui_iniciada", controles="[m] Modo | [r] Calibrar | [s] Foto | [c] Sonido | [e] IA persona | [n] IA fondo | [p] Proyector | [q] Salir")

        try:
            while not self._detener.is_set():
                frame = self._leer_frame()
                if frame is None:
                    if not self.camara_abierta:
                        self.frame_sin_senal()
                        if mostrar_gui:
                            cv2.imshow(ventana, self._ultimo_frame or self.frame_sin_senal())
                            if cv2.waitKey(300) & 0xFF in (ord("q"), 27):
                                break
                        else:
                            time.sleep(0.5)
                        continue
                    time.sleep(0.02)
                    continue

                # Trackbars (solo en modo GUI)
                if mostrar_gui:
                    try:
                        metodo = str(
                            self.config.obtener("deteccion.metodo_sustraccion", "mog2")
                        )
                        # Si el método cambia (p. ej. desde la web), el
                        # trackbar pasa a representar su parámetro real.
                        if metodo != self._metodo_trackbar:
                            cv2.setTrackbarPos(
                                "Sensibilidad", ventana,
                                self._posicion_trackbar_sensibilidad(metodo),
                            )
                            self._metodo_trackbar = metodo
                        self._aplicar_trackbar_sensibilidad(
                            cv2.getTrackbarPos("Sensibilidad", ventana), metodo
                        )
                        self.config.establecer(
                            "deteccion.area_minima",
                            max(50, cv2.getTrackbarPos("Area Min (x100)", ventana) * 100),
                        )
                        self.config.establecer(
                            "deteccion.umbral_confianza",
                            cv2.getTrackbarPos("Confianza IA", ventana) / 100.0,
                        )
                    except cv2.error:
                        pass

                salida, _ = self.procesar(frame)

                if mostrar_gui:
                    try:
                        cv2.imshow(ventana, salida)
                        tecla = cv2.waitKey(1) & 0xFF
                    except cv2.error:
                        break
                    if tecla in (ord("q"), 27):
                        log.info("motor_detenido_usuario")
                        break
                    if tecla == ord("r"):
                        self.recalibrar()
                    elif tecla == ord("m"):
                        self._renderizador.set_modo_vista(self._renderizador.modo_actual() + 1)
                        log.info("modo_vista_cambiado", modo=self._renderizador.modo_actual())
                    elif tecla == ord("c"):
                        actual = bool(self.config.obtener("alertas.sonido", True))
                        self.config.establecer("alertas.sonido", not actual)
                        log.info("sonido_cambiado", estado="ON" if not actual else "OFF")
                    elif tecla == ord("s"):
                        ruta = self.guardar_evidencia(frame, "manual")
                        log.info("captura_manual_guardada", ruta=ruta)
                    elif tecla == ord("e"):
                        try:
                            self.capturar_muestra("persona")
                        except (RuntimeError, ValueError) as exc:
                            log.warning("captura_muestra_persona_fallida", error=str(exc))
                    elif tecla == ord("n"):
                        try:
                            self.capturar_muestra("fondo")
                        except (RuntimeError, ValueError) as exc:
                            log.warning("captura_muestra_fondo_fallida", error=str(exc))
                    elif tecla == ord("p"):
                        if self.config.obtener("alertas.proyector", True):
                            self.probar_proyector()
                else:
                    # Modo servidor: sin ventana, cede el procesador
                    time.sleep(0.001)
        except KeyboardInterrupt:
            log.info("interrupcion_recibida")
        finally:
            self._activo = False
            self._eventos.detener()   # drena efectos pendientes y para su hilo
            if mostrar_gui:
                try:
                    cv2.destroyAllWindows()
                except cv2.error:
                    pass
            self.cerrar_camara()
            log.info("motor_detenido_recursos_liberados")