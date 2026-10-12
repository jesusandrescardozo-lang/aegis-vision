"""
=============================================================================
AEGIS VISION — Módulo de proyector de imagen (dispositivo 2)
=============================================================================
Proyecta una imagen en pantalla completa en el monitor secundario cuando el
motor confirma movimiento humano en el pasillo.

Características:
- Enumeración real de monitores vía la API Win32 (ctypes).
- Hilo de proyección con candado (sin condiciones de carrera).
- Imagen de alerta generada automáticamente si no existe el archivo.
- Compatible con la API de configuración del sistema (``proyector.*``).

Configuración (archivo ``datos/config.json`` o página Configuración):
- ``proyector.imagen``          : ruta de la imagen a proyectar
- ``proyector.duracion``        : segundos visibles
- ``proyector.monitor``         : 0 = principal, 1 = segundo monitor
- ``proyector.pantalla_completa``: ventana sin bordes a pantalla completa
=============================================================================
"""

from __future__ import annotations

import datetime
import os
import threading
import time
from typing import Any

import cv2
import numpy as np

from . import utilidades
from .log import get_logger

log = get_logger(__name__)
# ---------------------------------------------------------------------------
# Configuración (valores por defecto; el motor puede sobreescribirlos en vivo)
# ---------------------------------------------------------------------------
PROYECTOR_IMAGEN = "imagen_proyeccion.jpg"
PROYECTOR_DURACION = 10
PROYECTOR_MONITOR = 1
PROYECTOR_PANTALLA_COMPLETA = True

# ---------------------------------------------------------------------------
# Estado interno (hilo seguro)
# ---------------------------------------------------------------------------
_candado = threading.Lock()
_proyectando = False
_hilo_proyector: threading.Thread | None = None
NOMBRE_VENTANA = "Aegis Vision — Proyección"


# ---------------------------------------------------------------------------
# Monitores
# ---------------------------------------------------------------------------
def obtener_monitores() -> list[dict[str, Any]]:
    """
    Enumera los monitores conectados.

    Devuelve una lista de diccionarios ``{indice, x, y, ancho, alto, principal}``.
    En sistemas sin la API Win32 devuelve el monitor principal como único.
    """
    monitores: list[dict[str, Any]] = []
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        CALLBACK = ctypes.WINFUNCTYPE(
            ctypes.c_int,
            wintypes.HANDLE,
            wintypes.HDC,
            ctypes.POINTER(wintypes.RECT),
            wintypes.LPARAM,
        )

        def _callback(monitor, _hdc, rect, _data):
            r = rect.contents
            monitores.append(
                {
                    "indice": len(monitores),
                    "x": int(r.left),
                    "y": int(r.top),
                    "ancho": int(r.right - r.left),
                    "alto": int(r.bottom - r.top),
                    "principal": bool(r.left == 0 and r.top == 0),
                }
            )
            return 1

        user32.EnumDisplayMonitors(0, 0, CALLBACK(_callback), 0)
    except Exception:
        monitores = []

    if not monitores:
        ancho, alto = 1920, 1080
        try:
            import ctypes

            user32 = ctypes.windll.user32
            ancho = user32.GetSystemMetrics(0)
            alto = user32.GetSystemMetrics(1)
        except Exception:
            pass
        monitores = [
            {
                "indice": 0,
                "x": 0,
                "y": 0,
                "ancho": ancho,
                "alto": alto,
                "principal": True,
            }
        ]

    # El monitor principal siempre es el índice 0 para la configuración
    monitores.sort(key=lambda m: (not m["principal"], m["indice"]))
    for i, m in enumerate(monitores):
        m["indice"] = i
    return monitores


def _monitor_objetivo(indice: int) -> dict[str, Any]:
    """Devuelve el monitor solicitado (o el principal como respaldo)."""
    monitores = obtener_monitores()
    if 0 <= indice < len(monitores):
        return monitores[indice]
    return monitores[0]


# ---------------------------------------------------------------------------
# Imagen por defecto
# ---------------------------------------------------------------------------
def crear_imagen_alerta(ruta: str) -> str:
    """Genera una imagen de alerta 1920x1080 si no existe la configurada."""
    if os.path.exists(ruta):
        return ruta

    log.info("proyector_imagen_por_defecto_creando", ruta=ruta)
    img = np.zeros((1080, 1920, 3), dtype=np.uint8)

    # Fondo con gradiente vertical
    for y in range(1080):
        intensidad = int(18 + (y / 1080) * 34)
        img[y, :] = (intensidad, intensidad // 2, intensidad + 8)

    # Marcos de alerta
    cv2.rectangle(img, (20, 20), (1900, 1060), (0, 0, 255), 8)
    cv2.rectangle(img, (40, 40), (1880, 1040), (0, 110, 255), 4)

    # Contenido
    cv2.putText(img, "ALERTA", (640, 400), cv2.FONT_HERSHEY_SIMPLEX,
                4.0, (0, 0, 255), 9, cv2.LINE_AA)
    cv2.putText(img, "MOVIMIENTO HUMANO DETECTADO", (430, 560),
                cv2.FONT_HERSHEY_SIMPLEX, 2.0, (255, 255, 255), 5, cv2.LINE_AA)
    cv2.putText(img, "AEGIS VISION — SISTEMA DE VIGILANCIA", (500, 700),
                cv2.FONT_HERSHEY_SIMPLEX, 1.2, (200, 200, 200), 2, cv2.LINE_AA)

    hora = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cv2.putText(img, hora, (760, 850), cv2.FONT_HERSHEY_SIMPLEX,
                1.0, (150, 150, 150), 2, cv2.LINE_AA)

    os.makedirs(os.path.dirname(ruta) or ".", exist_ok=True)
    if not utilidades.guardar_imagen(ruta, img):
        raise OSError(f"No se pudo crear la imagen de alerta: {ruta}")
    log.info("proyector_imagen_por_defecto_creada", ruta=ruta)
    return ruta


def _resolver_ruta_imagen(ruta: str) -> str:
    """Resuelve la ruta de la imagen (relativa a la raíz del proyecto)."""
    if os.path.isabs(ruta):
        return ruta
    from pathlib import Path

    from . import rutas

    candidata = Path(ruta)
    if candidata.exists():
        return str(candidata.resolve())
    return str(rutas.RAIZ / ruta)


# ---------------------------------------------------------------------------
# Hilo de proyección
# ---------------------------------------------------------------------------
def _hilo_proyeccion(ruta_imagen: str, duracion: int, monitor: int,
                     pantalla_completa: bool) -> None:
    global _proyectando
    try:
        imagen = utilidades.leer_imagen(ruta_imagen)
        if imagen is None:
            log.error("proyector_imagen_no_cargada", ruta=ruta_imagen)
            return

        info_monitor = _monitor_objetivo(monitor)
        if pantalla_completa:
            imagen = cv2.resize(
                imagen,
                (info_monitor["ancho"], info_monitor["alto"]),
                interpolation=cv2.INTER_LANCZOS4,
            )

        cv2.namedWindow(NOMBRE_VENTANA, cv2.WINDOW_NORMAL)
        # Posicionar en el monitor elegido antes de ponerte a pantalla completa
        cv2.moveWindow(NOMBRE_VENTANA, info_monitor["x"], info_monitor["y"])
        if pantalla_completa:
            cv2.setWindowProperty(
                NOMBRE_VENTANA, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN
            )

        log.info(
            "proyector_iniciado",
            monitor=monitor,
            resolucion=f"{info_monitor['ancho']}x{info_monitor['alto']}",
            duracion=duracion,
        )
        inicio = time.time()
        while (time.time() - inicio) < duracion and esta_proyectando():
            cv2.imshow(NOMBRE_VENTANA, imagen)
            # waitKey(1) mínimo para que OpenCV procese eventos de ventana
            # pero NO bloqueamos 50ms; usamos sleep corto para ceder CPU
            if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                log.info("proyector_cancelado_por_usuario")
                break
            time.sleep(0.02)

        try:
            cv2.destroyWindow(NOMBRE_VENTANA)
        except cv2.error:
            pass
        log.info("proyector_finalizado")
    except Exception as exc:  # el hilo nunca debe tumbar el sistema
        log.error("proyector_error", error=str(exc))
    finally:
        with _candado:
            _proyectando = False


# ---------------------------------------------------------------------------
# API pública
# ---------------------------------------------------------------------------
def proyectar_imagen(
    ruta_imagen: str | None = None,
    duracion: int | None = None,
    monitor: int | None = None,
    pantalla_completa: bool | None = None,
) -> bool:
    """
    Activa la proyección de la imagen.

    Returns:
        ``True`` si se inició la proyección, ``False`` si ya había una en curso.
    """
    global _proyectando, _hilo_proyector

    with _candado:
        if _proyectando:
            return False
        _proyectando = True

    ruta = _resolver_ruta_imagen(ruta_imagen or PROYECTOR_IMAGEN)
    if not os.path.exists(ruta):
        log.warning("proyector_imagen_no_encontrada", ruta=ruta)
        try:
            ruta = crear_imagen_alerta(ruta)
        except OSError as exc:
            log.error("proyector_imagen_error", error=str(exc))
            with _candado:
                _proyectando = False
            return False

    _hilo_proyector = threading.Thread(
        target=_hilo_proyeccion,
        args=(
            ruta,
            int(duracion if duracion is not None else PROYECTOR_DURACION),
            int(monitor if monitor is not None else PROYECTOR_MONITOR),
            (
                pantalla_completa
                if pantalla_completa is not None
                else PROYECTOR_PANTALLA_COMPLETA
            ),
        ),
        daemon=True,
        name="aegis-proyector",
    )
    _hilo_proyector.start()
    return True


def esta_proyectando() -> bool:
    """``True`` si hay una proyección activa."""
    with _candado:
        return _proyectando


def cancelar_proyeccion() -> bool:
    """Cancela la proyección actual (cierra la ventana del proyector)."""
    global _proyectando
    with _candado:
        activa = _proyectando
        _proyectando = False
    try:
        cv2.destroyWindow(NOMBRE_VENTANA)
    except cv2.error:
        pass
    return activa


def estado() -> dict[str, Any]:
    """Estado del dispositivo para la API."""
    return {
        "proyectando": esta_proyectando(),
        "monitores": obtener_monitores(),
        "imagen": PROYECTOR_IMAGEN,
        "duracion": PROYECTOR_DURACION,
        "monitor": PROYECTOR_MONITOR,
    }


if __name__ == "__main__":
    # Prueba manual del módulo: python -m aegis.proyector
    print("=" * 60)
    print("TEST DEL MÓDULO DE PROYECTOR")
    print("=" * 60)
    print(f"Imagen configurada : {PROYECTOR_IMAGEN}")
    print(f"Duración           : {PROYECTOR_DURACION}s")
    print(f"Monitor            : {PROYECTOR_MONITOR}")
    print(f"Monitores detectados: {len(obtener_monitores())}")
    for m in obtener_monitores():
        print(f"  #{m['indice']} {m['ancho']}x{m['alto']} @({m['x']},{m['y']})"
              f"{' principal' if m['principal'] else ''}")
    print("-" * 60)
    print("Iniciando proyección de 5 segundos (q/ESC para cancelar)...")
    proyectar_imagen(duracion=5)
    while esta_proyectando():
        time.sleep(0.25)
    print("Test finalizado.")
