"""
=============================================================================
AEGIS VISION — Sustracción de fondo
=============================================================================
Implementa las técnicas descritas en la documentación del proyecto
(ProgramarFácil + vídeos MOG/KNN):

Fases del proceso (todas los métodos comparten la limpieza final):
  1. Conversión a escala de grises + eliminación de ruido (GaussianBlur)
  2. Sustracción entre segundo plano (fondo) y primer plano (frame)
  3. Umbral (binarización)
  4. Detección de contornos/blobs (realizada por el motor sobre la máscara)

Métodos disponibles:

- ``abs``  : Sustracción con imagen de referencia adaptativa (absdiff).
             El fondo se actualiza lentamente con addWeighted para absorber
             cambios de iluminación.
- ``mog2`` : BackgroundSubtractorMOG2 (Zivkovic). Modelo de mezcla de
             Gaussianas adaptativo, robusto a sombras y luz variable.
- ``knn``  : BackgroundSubtractorKNN. Vecinos más cercanos, muy estable en
             escenas fijas como el pasillo de la empresa.
=============================================================================
"""

from __future__ import annotations

import cv2
import numpy as np

METODOS = ("abs", "mog2", "knn")


class SustraccionFondo:
    """Envuelve los métodos de sustracción de fondo de OpenCV."""

    def __init__(
        self,
        metodo: str = "mog2",
        sensibilidad: int = 28,
        var_threshold: int = 50,
        dist_threshold: int = 400,
        historial: int = 500,
        detectar_sombras: bool = False,
    ):
        self.metodo = (metodo or "mog2").lower()
        if self.metodo not in METODOS:
            raise ValueError(
                f"Método de sustracción no válido: {metodo!r}. Usa uno de {METODOS}."
            )
        self.sensibilidad = int(sensibilidad)
        self.var_threshold = int(var_threshold)
        self.dist_threshold = int(dist_threshold)
        self.historial = int(historial)
        self.detectar_sombras = bool(detectar_sombras)

        self._fondo: np.ndarray | None = None   # solo para el método ABS
        self._sustractor = None
        self._configurar()

    # -------------------------------------------------------------------------
    # Configuración interna
    # -------------------------------------------------------------------------
    def _configurar(self) -> None:
        if self.metodo == "mog2":
            self._sustractor = cv2.createBackgroundSubtractorMOG2(
                history=self.historial,
                varThreshold=self.var_threshold,
                detectShadows=self.detectar_sombras,
            )
        elif self.metodo == "knn":
            self._sustractor = cv2.createBackgroundSubtractorKNN(
                history=self.historial,
                dist2Threshold=self.dist_threshold,
                detectShadows=self.detectar_sombras,
            )
        else:
            self._sustractor = None
        self._fondo = None

    def reiniciar(self) -> None:
        """Re-calibra el fondo desde cero (tecla 'r' / recalibración manual)."""
        self._configurar()

    def actualizar_parametros(self, **kwargs) -> None:
        """Actualiza parámetros en caliente; reconstruye el sustractor si hace falta."""
        reconstruir = False
        for clave, valor in kwargs.items():
            if not hasattr(self, clave):
                continue
            setattr(self, clave, valor)
            if clave in ("metodo", "var_threshold", "dist_threshold",
                         "historial", "detectar_sombras"):
                reconstruir = True
        if reconstruir:
            if self.metodo not in METODOS:
                raise ValueError(f"Método no válido: {self.metodo!r}")
            self._configurar()

    # -------------------------------------------------------------------------
    # Proceso (ver fases de la documentación)
    # -------------------------------------------------------------------------
    def _preparar_gris(self, frame_bgr: np.ndarray) -> np.ndarray:
        gris = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        return cv2.GaussianBlur(gris, (21, 21), 0)

    def aplicar(self, frame_bgr: np.ndarray) -> np.ndarray:
        """
        Devuelve la máscara binaria (0/255) del primer plano.

        Para el método ``abs`` el primer frame establece el fondo y devuelve
        una máscara vacía (sin movimiento todavía). El fondo se mantiene en
        float32 para que la adaptación de iluminación converja de verdad
        (con uint8 el redondeo se atasca en diferencias pequeñas).
        """
        if self.metodo == "abs":
            gris = self._preparar_gris(frame_bgr)
            if self._fondo is None:
                self._fondo = gris.astype(np.float32)
                return np.zeros(gris.shape, dtype=np.uint8)

            gris_f32 = gris.astype(np.float32)
            # Fase 2: resta absoluta (evita valores negativos)
            resta = cv2.absdiff(self._fondo, gris_f32)
            # Fase 3: umbral → binarización (uint8)
            mascara = ((resta > max(1, self.sensibilidad)) * 255).astype(np.uint8)
            # Fase 4 previa: dilatar para rellenar huecos
            mascara = cv2.dilate(mascara, None, iterations=2)

            # Adaptación lenta del fondo (cambios de luz del pasillo)
            self._fondo = cv2.addWeighted(self._fondo, 0.985, gris_f32, 0.015, 0)
            return mascara

        # Métodos MOG2 / KNN: trabajan directamente sobre el color
        mascara = self._sustractor.apply(frame_bgr)
        # Normaliza sombras (127) y ruido a binario
        _, mascara = cv2.threshold(mascara, 200, 255, cv2.THRESH_BINARY)
        return mascara

    @staticmethod
    def limpiar(mascara: np.ndarray) -> np.ndarray:
        """Limpieza morfológica: elimina ruido (open) y rellena huecos (close)."""
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        limpia = cv2.morphologyEx(mascara, cv2.MORPH_OPEN, kernel)
        limpia = cv2.morphologyEx(limpia, cv2.MORPH_CLOSE, kernel)
        return cv2.dilate(limpia, None, iterations=2)
