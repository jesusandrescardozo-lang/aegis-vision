"""Utilidades de E/S de imágenes y modelos tolerantes a rutas Unicode.

En Windows, la entrada/salida nativa de OpenCV (``cv2.imwrite``,
``cv2.imread``, ``svm.save`` y ``cv2.ml.SVM_load``) falla silenciosamente o
lanza excepción cuando la ruta contiene caracteres no ASCII (por ejemplo la
carpeta «Detección»). Estas funciones resuelven el problema decodificando el
archivo con las bibliotecas de Python y entregando los bytes a OpenCV:

* Escribir:  ``cv2.imencode`` + ``Path.write_bytes``.
* Leer:      ``Path.read_bytes`` + ``cv2.imdecode``.
* Modelos:   guardar/cargar el SVM a través de un temporal ASCII, ya que el
             FileStorage en memoria de OpenCV no puede relerse en Python.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import cv2
import numpy as np

__all__ = [
    "guardar_imagen",
    "leer_imagen",
    "guardar_svm",
    "cargar_svm",
    "fuerza_movimiento",
]


def fuerza_movimiento(forma, cajas) -> float:
    """
    Fuerza normalizada (0..1) del movimiento detectado.

    Es la razón entre el mayor contorno y el 15 % del encuadre; se usa como
    "confianza" del modo básico y como "fuerza" de un evento de movimiento
    descartado (antes la fórmula estaba duplicada en motor y eventos).
    """
    if not cajas:
        return 0.0
    alto, ancho = forma[:2]
    mayor = max(w * h for (_, _, w, h) in cajas)
    return min(1.0, max(0.0, mayor / max(1.0, alto * ancho * 0.15)))


def guardar_imagen(ruta, imagen: np.ndarray) -> bool:
    """Guarda una imagen (BGR o escala de gris) en cualquier ruta.

    Devuelve ``True`` si el archivo se escribió correctamente, igual que
    ``cv2.imwrite``, pero sin fallar con rutas Unicode.
    """
    ruta = Path(ruta)
    ext = ruta.suffix.lower() or ".jpg"
    ok, buf = cv2.imencode(ext, imagen)
    if not ok:
        return False
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(buf.tobytes())
    except OSError:
        return False
    return True


def leer_imagen(ruta) -> np.ndarray | None:
    """Lee una imagen desde cualquier ruta; ``None`` si no existe o falla."""
    try:
        datos = Path(ruta).read_bytes()
    except OSError:
        return None
    imagen = cv2.imdecode(np.frombuffer(datos, np.uint8), cv2.IMREAD_COLOR)
    return imagen


def guardar_svm(svm, ruta) -> bool:
    """Persiste un ``cv2.ml.SVM`` en ``ruta`` (tolerante a Unicode)."""
    ruta = Path(ruta)
    fd, temporal = tempfile.mkstemp(suffix=".xml")
    os.close(fd)
    try:
        svm.save(temporal)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        Path(ruta).write_bytes(Path(temporal).read_bytes())
    except (cv2.error, OSError):
        return False
    finally:
        try:
            os.unlink(temporal)
        except OSError:
            pass
    return True


def cargar_svm(ruta) -> "cv2.ml.SVM" | None:
    """Carga un ``cv2.ml.SVM`` desde ``ruta``; ``None`` si no se puede."""
    ruta = Path(ruta)
    if not ruta.is_file():
        return None
    fd, temporal = tempfile.mkstemp(suffix=".xml")
    os.close(fd)
    try:
        Path(temporal).write_bytes(ruta.read_bytes())
        svm = cv2.ml.SVM_load(temporal)
    except (cv2.error, OSError):
        return None
    finally:
        try:
            os.unlink(temporal)
        except OSError:
            pass
    return svm if isinstance(svm, cv2.ml.SVM) else None
