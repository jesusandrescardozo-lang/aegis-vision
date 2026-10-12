"""
=============================================================================
AEGIS VISION — Renderizador y HUD (Vista)
=============================================================================
Responsabilidad única: dibujar sobre el frame.
- Modos de vista (RGB+Tracker, Máscara binaria, AI Night Scan)
- Zona de vigilancia (ROI)
- Cajas de movimiento / persona con esquinas de precisión
- HUD superior (estado, FPS, latencia, hora)
- HUD inferior (controles, modo, sonido, eventos)
=============================================================================
"""

from __future__ import annotations

import datetime
from typing import Any

import cv2
import numpy as np


# Modos de visualización
MODOS_VISTA = ("RGB + TRACKER", "MÁSCARA BINARIA", "AI NIGHT SCAN")

# Colores BGR (estilo AEGIS)
_COLOR_PRINCIPAL = (147, 46, 255)   # magenta AEGIS
_COLOR_ALERTA = (60, 60, 255)       # rojo alerta
_COLOR_OK = (0, 220, 100)           # verde vigilancia
_COLOR_AVISO = (0, 200, 255)        # ámbar aviso


class Renderizador:
    """
    Renderiza el frame de salida con HUD y anotaciones.

    Sin estado de detección: recibe todo lo necesario como parámetros.
    Fácil de testear con frames sintéticos.
    """

    def __init__(self, config: Any):
        self.config = config
        self.modo_vista = int(config.obtener("vista.modo", 0))

    # ----------------------------------------------------------------------
    # API pública
    # ----------------------------------------------------------------------
    def renderizar(
        self,
        frame: np.ndarray,
        mascara: np.ndarray,
        cajas_movimiento: list[tuple[int, int, int, int]],
        personas: list[dict[str, Any]],
        confirmada: bool,
        hay_movimiento: bool,
        fps: float,
        latencia_ms: float,
        eventos_registrados: int,
    ) -> np.ndarray:
        """
        Dibuja el frame completo con anotaciones y HUD.

        Args:
            frame: Frame original BGR
            mascara: Máscara binaria de movimiento
            cajas_movimiento: Lista de (x, y, w, h) de contornos detectados
            personas: Lista de dicts con x, y, w, h, confianza, fuente
            confirmada: Si hay persona confirmada temporalmente
            hay_movimiento: Si hay cualquier movimiento en la zona
            fps: Frames por segundo actuales
            latencia_ms: Latencia de procesamiento en ms
            eventos_registrados: Contador total de eventos

        Returns:
            Frame BGR anotado listo para mostrar/streaming
        """
        modo = self.modo_vista % 3

        # --- Base según modo de vista ---
        if modo == 1:      # MÁSCARA BINARIA con tinte magenta
            salida = np.zeros_like(frame)
            salida[mascara == 255] = _COLOR_PRINCIPAL
        elif modo == 2:    # AI NIGHT SCAN (mapa térmico)
            gris = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            salida = cv2.applyColorMap(cv2.equalizeHist(gris), cv2.COLORMAP_OCEAN)
        else:              # RGB + TRACKER
            salida = frame.copy()

        # --- Zona de vigilancia del pasillo ---
        self._dibujar_zona(salida, frame.shape)

        # --- Cajas de movimiento no confirmado (ámbar) ---
        if modo == 0:
            cajas_persona = {(p["x"], p["y"], p["w"], p["h"]) for p in personas}
            for (x, y, w, h) in cajas_movimiento:
                if (x, y, w, h) in cajas_persona:
                    continue
                cv2.rectangle(salida, (x, y), (x + w, y + h), _COLOR_AVISO, 1)

        # --- Cajas de persona confirmada (magenta) con esquinas ---
        for i, persona in enumerate(personas, start=1):
            self._dibujar_persona(salida, persona, i, modo)

        # --- HUD ---
        self._dibujar_hud(
            salida,
            confirmada=confirmada,
            hay_movimiento=hay_movimiento,
            n_objetivos=len(personas),
            fps=fps,
            latencia_ms=latencia_ms,
            eventos_registrados=eventos_registrados,
        )

        return salida

    def set_modo_vista(self, modo: int) -> None:
        """Cambia el modo de visualización (0, 1, 2)."""
        self.modo_vista = modo % 3
        self.config.establecer("vista.modo", self.modo_vista)

    def modo_actual(self) -> int:
        return self.modo_vista % 3

    # ----------------------------------------------------------------------
    # Zona de vigilancia (ROI)
    # ----------------------------------------------------------------------
    def _dibujar_zona(self, salida: np.ndarray, frame_shape: tuple[int, ...]) -> None:
        if not self.config.obtener("zona.activa", False):
            return

        alto, ancho = frame_shape[:2]
        x = int(float(self.config.obtener("zona.x", 0.0)) * ancho)
        y = int(float(self.config.obtener("zona.y", 0.0)) * alto)
        w = int(float(self.config.obtener("zona.w", 1.0)) * ancho)
        h = int(float(self.config.obtener("zona.h", 1.0)) * alto)

        x = max(0, min(x, ancho - 1))
        y = max(0, min(y, alto - 1))
        w = max(1, min(w, ancho - x))
        h = max(1, min(h, alto - y))

        cv2.rectangle(
            salida, (x, y), (x + w, y + h), (0, 255, 255), 1, cv2.LINE_AA
        )
        cv2.putText(
            salida,
            "ZONA: " + str(self.config.obtener("zona.nombre", "")),
            (x + 6, max(14, y + 16)),
            cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 255, 255), 1, cv2.LINE_AA,
        )

    # ----------------------------------------------------------------------
    # Dibujo de persona con esquinas de alta precisión
    # ----------------------------------------------------------------------
    def _dibujar_persona(
        self,
        salida: np.ndarray,
        persona: dict[str, Any],
        indice: int,
        modo: int,
    ) -> None:
        x, y, w, h = persona["x"], persona["y"], persona["w"], persona["h"]
        color = _COLOR_PRINCIPAL if modo != 1 else (255, 255, 255)

        # Rectángulo principal
        cv2.rectangle(salida, (x, y), (x + w, y + h), color, 2)

        # Esquinas de alta precisión (estilo "brackets")
        largo = min(14, w // 4, h // 4)
        cv2.line(salida, (x, y), (x + largo, y), (255, 255, 255), 3)
        cv2.line(salida, (x, y), (x, y + largo), (255, 255, 255), 3)
        cv2.line(salida, (x + w, y), (x + w - largo, y), (255, 255, 255), 3)
        cv2.line(salida, (x + w, y), (x + w, y + largo), (255, 255, 255), 3)

        # Etiqueta con confianza
        etiqueta = (
            f"PERSONA #{indice:02d} {persona['confianza'] * 100:.0f}%"
            if modo != 2
            else f"HEAT_TARGET #{indice:02d}"
        )
        ancho_etiqueta = int(cv2.getTextSize(
            etiqueta, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1
        )[0][0]) + 12
        y_etiqueta = max(20, y)
        cv2.rectangle(
            salida,
            (x, y_etiqueta - 20),
            (x + ancho_etiqueta, y_etiqueta),
            color if modo != 1 else (255, 255, 255),
            -1,
        )
        cv2.putText(
            salida, etiqueta, (x + 6, y_etiqueta - 6),
            cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA,
        )

    # ----------------------------------------------------------------------
    # HUD (Head-Up Display)
    # ----------------------------------------------------------------------
    def _dibujar_hud(
        self,
        salida: np.ndarray,
        confirmada: bool,
        hay_movimiento: bool,
        n_objetivos: int,
        fps: float,
        latencia_ms: float,
        eventos_registrados: int,
    ) -> None:
        alto, ancho = salida.shape[:2]
        barra_sup = max(36, min(46, alto // 10))
        barra_inf = max(24, min(32, alto // 15))

        # --- Barra superior ---
        cv2.rectangle(salida, (0, 0), (ancho, barra_sup), (8, 8, 14), -1)
        cv2.line(salida, (0, barra_sup), (ancho, barra_sup), (40, 40, 55), 1)

        if confirmada:
            color, texto = _COLOR_ALERTA, f"ESTADO: ALERTA ({n_objetivos} OBJETIVO/S)"
        elif hay_movimiento:
            color, texto = _COLOR_AVISO, "ESTADO: MOVIMIENTO (verificando...)"
        else:
            color, texto = _COLOR_OK, "ESTADO: VIGILANCIA ACTIVA"

        cv2.putText(salida, texto, (14, int(barra_sup * 0.65)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 2, cv2.LINE_AA)

        # Derecha: FPS, latencia, hora
        hora = datetime.datetime.now().strftime("%H:%M:%S")
        derecha = f"{fps:.1f} FPS | {latencia_ms:.1f}ms | {hora}"
        escala_der = 0.45
        ancho_txt = int(cv2.getTextSize(
            derecha, cv2.FONT_HERSHEY_SIMPLEX, escala_der, 1
        )[0][0])
        cv2.putText(salida, derecha, (max(14, ancho - ancho_txt - 14), int(barra_sup * 0.65)),
                    cv2.FONT_HERSHEY_SIMPLEX, escala_der, (180, 180, 200), 1, cv2.LINE_AA)

        # --- Barra inferior ---
        y0 = alto - barra_inf
        cv2.rectangle(salida, (0, y0), (ancho, alto), (8, 8, 14), -1)

        sonido = "ON" if self.config.obtener("alertas.sonido", True) else "OFF"
        inferior = (
            f"MODO: {MODOS_VISTA[self.modo_vista % 3]} | Sonido: {sonido} | "
            f"Eventos: {eventos_registrados:02d} | "
            f"[m] Modo [s] Foto [e] IA-persona [n] IA-fondo [r] Reset [q] Salir"
        )
        cv2.putText(salida, inferior, (12, y0 + int(barra_inf * 0.68)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.40, (140, 140, 160), 1, cv2.LINE_AA)

    # ----------------------------------------------------------------------
    # Utilidad: frame "SIN SEÑAL" para streaming
    # ----------------------------------------------------------------------
    @staticmethod
    def frame_sin_senal(ancho: int = 640, alto: int = 480) -> np.ndarray:
        """Genera el frame de 'SIN SEÑAL' para la interfaz web."""
        frame = np.zeros((alto, ancho, 3), dtype=np.uint8)
        frame[:] = (18, 18, 26)
        texto = "SIN SENAL DE CAMARA"
        tam = cv2.getTextSize(texto, cv2.FONT_HERSHEY_SIMPLEX, 1.0, 2)[0]
        cv2.putText(
            frame, texto, ((ancho - tam[0]) // 2, alto // 2 - 20),
            cv2.FONT_HERSHEY_SIMPLEX, 1.0, (60, 60, 90), 2, cv2.LINE_AA,
        )
        hora = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cv2.putText(
            frame, hora, ((ancho - 180) // 2, alto // 2 + 30),
            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (90, 90, 120), 1, cv2.LINE_AA,
        )
        return frame