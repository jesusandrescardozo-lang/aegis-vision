"""
=============================================================================
AEGIS VISION — Clasificador humano (IA)
=============================================================================
Decide si el movimiento detectado corresponde a una PERSONA u a un objeto.

Niveles de decisión:

1. **Pre-filtro geométrico** — proporciones típicas de una persona de pie
   (altura mínima y relación de aspecto). Barato, descarta ruido grande.

2. **HOG + SVM pre-entrenado de OpenCV** — detector de personas clásico
   (Histogram of Oriented Gradients + Support Vector Machine). No necesita
   entrenamiento: funciona desde el primer día.

3. **Modelo propio (SVM sobre HOG)** — entrenado con las muestras que el
   sistema recolecta en la base de datos (``datos/dataset/``). Se adapta a las
   condiciones reales del pasillo: iluminación, ropa, ángulo de la cámara.

Modos (``deteccion.modo_ia``):

- ``hog``     : solo el detector pre-entrenado.
- ``modelo``  : solo el modelo propio (requiere entrenamiento previo).
- ``hibrido`` : voto combinado — si cualquiera de los dos detecta persona,
                se confirma (máxima sensibilidad para no perder a nadie
                entrando por el pasillo).
=============================================================================
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from . import utilidades
# Tamaño estándar de ventana HOG para personas (64x128 píxeles)
_ANCHO_VENTANA, _ALTO_VENTANA = 64, 128
_DIMENSION_FEATURES = 3780  # 3780 características HOG estándar

MODOS_IA = ("hog", "modelo", "hibrido")

# HOG descriptor compartido (thread-safe: solo lectura tras init)
_HOG_FEATURES: cv2.HOGDescriptor | None = None


def _get_hog_features() -> cv2.HOGDescriptor:
    """Descriptor HOG singleton para extracción de features (lazy init)."""
    global _HOG_FEATURES
    if _HOG_FEATURES is None:
        _HOG_FEATURES = cv2.HOGDescriptor(
            (_ANCHO_VENTANA, _ALTO_VENTANA),   # winSize
            (16, 16),                          # blockSize
            (8, 8),                            # blockStride
            (8, 8),                            # cellSize
            9,                                 # nbins
        )
    return _HOG_FEATURES


def extraer_features(imagen: np.ndarray) -> np.ndarray | None:
    """
    Extrae el vector HOG (3780 componentes) de una imagen.

    La imagen se normaliza a 64x128 en escala de grises con ecualización de
    histograma (mismo preprocesado en entrenamiento e inferencia).
    """
    if imagen is None or imagen.size == 0:
        return None
    if imagen.ndim == 3:
        gris = cv2.cvtColor(imagen, cv2.COLOR_BGR2GRAY)
    else:
        gris = imagen
    normalizada = cv2.resize(gris, (_ANCHO_VENTANA, _ALTO_VENTANA))
    normalizada = cv2.equalizeHist(normalizada)
    hog = _get_hog_features()
    vector = hog.compute(normalizada)
    if vector is None:
        return None
    return vector.ravel().astype(np.float32)


class ClasificadorHumano:
    """Clasificador de personas por geometría + HOG pre-entrenado + SVM propio."""

    def __init__(
        self,
        umbral: float = 0.6,
        modo: str = "hibrido",
        ruta_modelo: str | Path | None = None,
        alto_minimo: int = 80,
        aspecto_min: float = 0.15,
        aspecto_max: float = 0.9,
        margen: int = 40,
    ):
        from . import rutas

        self.umbral = float(umbral)
        self.modo = (modo or "hibrido").lower()
        if self.modo not in MODOS_IA:
            raise ValueError(f"Modo de IA no válido: {modo!r}. Usa uno de {MODOS_IA}.")
        self.alto_minimo = int(alto_minimo)
        self.aspecto_min = float(aspecto_min)
        self.aspecto_max = float(aspecto_max)
        self.margen = int(margen)
        self.ruta_modelo = Path(ruta_modelo) if ruta_modelo else rutas.MODELO_SVM
        self.ruta_meta = self.ruta_modelo.with_suffix(".json")

        # Detector HOG + SVM pre-entrenado de OpenCV (personas de pie)
        self.hog = cv2.HOGDescriptor()
        self.hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())

        # Modelo propio (se carga si existe)
        self._svm: cv2.ml.SVM | None = None
        self._meta: dict[str, Any] = {}
        self.cargar_modelo()

    # -------------------------------------------------------------------------
    # Modelo propio
    # -------------------------------------------------------------------------
    @property
    def modelo_cargado(self) -> bool:
        return self._svm is not None

    @property
    def precision_modelo(self) -> float | None:
        precision = self._meta.get("precision")
        return float(precision) if precision is not None else None

    def cargar_modelo(self) -> bool:
        """Carga el modelo propio desde disco (si existe)."""
        if not self.ruta_modelo.exists():
            self._svm = None
            self._meta = {}
            return False
        self._svm = utilidades.cargar_svm(self.ruta_modelo)
        if self._svm is None:
            self._meta = {}
            return False
        try:
            if self.ruta_meta.exists():
                with open(self.ruta_meta, "r", encoding="utf-8") as fh:
                    self._meta = json.load(fh)
        except (OSError, json.JSONDecodeError):
            self._meta = {}
        return True

    def info(self) -> dict[str, Any]:
        """Estado del clasificador para la API / la interfaz."""
        return {
            "modo": self.modo,
            "umbral": self.umbral,
            "hog_preentrenado": True,
            "modelo_propio": {
                "cargado": self.modelo_cargado,
                "precision": self.precision_modelo,
                "fecha_entrenamiento": self._meta.get("fecha"),
                "muestras_entrenamiento": self._meta.get("n_total"),
                "ruta": str(self.ruta_modelo),
            },
        }

    # -------------------------------------------------------------------------
    # Pre-filtro geométrico
    # -------------------------------------------------------------------------
    def pre_filtrar(self, x: int, y: int, w: int, h: int) -> bool:
        """Heurística rápida: ¿el contorno tiene proporciones de persona?"""
        if h < self.alto_minimo:
            return False
        relacion = w / h if h > 0 else 0.0
        return self.aspecto_min <= relacion <= self.aspecto_max

    # -------------------------------------------------------------------------
    # Inferencia
    # -------------------------------------------------------------------------
    def _recortar(self, frame: np.ndarray, caja: tuple[int, int, int, int]) -> np.ndarray:
        x, y, w, h = caja
        x1 = max(0, x - self.margen)
        y1 = max(0, y - self.margen)
        x2 = min(frame.shape[1], x + w + self.margen)
        y2 = min(frame.shape[0], y + h + self.margen)
        return frame[y1:y2, x1:x2]

    def _voto_hog(self, recorte: np.ndarray) -> tuple[bool, float]:
        """Detector HOG+SVM pre-entrenado sobre el recorte ampliado."""
        if recorte is None or recorte.size == 0:
            return False, 0.0
        try:
            rectangulos, pesos = self.hog.detectMultiScale(
                recorte,
                winStride=(8, 8),
                padding=(16, 16),
                scale=1.05,
            )
        except cv2.error:
            return False, 0.0
        mejor = 0.0
        for i in range(len(rectangulos)):
            confianza = float(pesos[i]) if i < len(pesos) else 0.0
            mejor = max(mejor, confianza)
        return mejor >= self.umbral, mejor

    def _voto_modelo(self, recorte: np.ndarray) -> tuple[bool, float]:
        """Modelo propio (SVM entrenado con la base de datos de muestras)."""
        if self._svm is None:
            return False, 0.0
        features = extraer_features(recorte)
        if features is None:
            return False, 0.0
        try:
            _, resultados = self._svm.predict(features.reshape(1, -1))
        except cv2.error:
            return False, 0.0
        etiqueta = int(resultados[0, 0])
        return etiqueta == 1, abs(float(etiqueta))

    def evaluar(
        self, frame: np.ndarray, caja: tuple[int, int, int, int]
    ) -> tuple[bool, float, str]:
        """
        Evalúa si una caja corresponde a una persona.

        Returns:
            ``(es_persona, confianza, fuente)`` donde ``fuente`` indica qué
            detector lo confirmó: ``"hog"``, ``"modelo"`` o ``"hibrido"``.
        """
        recorte = self._recortar(frame, caja)
        if recorte is None or recorte.size == 0:
            return False, 0.0, "ninguno"

        if self.modo == "hog":
            ok, conf = self._voto_hog(recorte)
            return ok, conf, "hog"

        if self.modo == "modelo":
            if self._svm is None:
                # Sin modelo propio entrenado todavía: degradar a HOG
                ok, conf = self._voto_hog(recorte)
                return ok, conf, "hog"
            ok, conf = self._voto_modelo(recorte)
            return ok, (conf if ok else 0.0), "modelo"

        # híbrido
        voto_hog, conf_hog = self._voto_hog(recorte)
        if self._svm is None:
            return voto_hog, conf_hog, "hog"
        voto_modelo, _ = self._voto_modelo(recorte)
        if voto_hog:
            return True, conf_hog, "hog"
        if voto_modelo:
            return True, 0.7, "modelo"   # el modelo propio da la razón
        return False, conf_hog, "hibrido"

    def detectar_en_frame(
        self, frame: np.ndarray
    ) -> list[tuple[int, int, int, int, float]]:
        """Detección HOG de personas sobre el frame completo (uso general)."""
        try:
            rectangulos, pesos = self.hog.detectMultiScale(
                frame, winStride=(8, 8), padding=(16, 16), scale=1.05
            )
        except cv2.error:
            return []
        personas = []
        for i, (x, y, w, h) in enumerate(rectangulos):
            confianza = float(pesos[i]) if i < len(pesos) else 0.0
            if confianza >= self.umbral:
                personas.append((int(x), int(y), int(w), int(h), confianza))
        return personas
