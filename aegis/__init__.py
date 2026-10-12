"""
=============================================================================
AEGIS VISION — Paquete central del sistema de detección de movimiento
=============================================================================
Módulos:

- configuracion : Carga/guardado de la configuración (JSON) con valores por defecto.
- base_datos    : Base de datos SQLite/PostgreSQL (eventos + muestras de IA).
- sustraccion   : Sustracción de fondo (ABS, MOG2, KNN).
- clasificador  : Clasificador humano (HOG+SVM pre-entrenado + modelo propio).
- entrenamiento : Entrenamiento del modelo propio a partir de la base de datos.
- eventos       : Gestor de eventos, alertas, evidencias y auto-muestras.
- vista         : Renderizador y HUD (modos de vista, zona, cajas, HUD).
- proyector     : Proyección de imagen en monitor secundario (dispositivo 2).
- motor         : Bucle principal de captura, detección, confirmación.
- servidor      : Servidor Flask (API REST + stream MJPEG + interfaz web).
=============================================================================
"""

__version__ = "2.1.0"
__nombre__ = "Aegis Vision"


def _segurar_consola() -> None:
    """
    Evita que la consola Windows (cp1252) explote al imprimir flechas o
    emojis cuando la salida está redirigida a un archivo/pipe.
    """
    import sys

    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="replace")
            except Exception:
                pass


_segurar_consola()
