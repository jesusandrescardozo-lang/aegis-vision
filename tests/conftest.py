"""
Fixtures compartidas de la suite de pruebas de AEGIS VISION.

Las pruebas son 100% sin cámara y sin ventanas gráficas: usan frames
sintéticos, bases de datos temporales y dobles (fakes) del clasificador y
del proyector para validar la lógica de negocio de forma determinista.
"""

from __future__ import annotations

import numpy as np
import pytest

from aegis.base_datos import BaseDatos
from aegis.configuracion import Configuracion


# ---------------------------------------------------------------------------
# Doblajes (fakes)
# ---------------------------------------------------------------------------
class ClasificadorFalso:
    """Clasificador controlable para pruebas del motor."""

    def __init__(self, respuesta: bool = True, confianza: float = 0.9):
        self.respuesta = respuesta
        self.confianza = confianza
        self.umbral = 0.6
        self.modo = "hibrido"
        self.alto_minimo = 80
        self.aspecto_min = 0.15
        self.aspecto_max = 0.9
        self.margen = 0
        self.modelo_cargado = False
        self.precision_modelo = None

    def pre_filtrar(self, x, y, w, h) -> bool:
        return True

    def evaluar(self, frame, caja):
        return self.respuesta, self.confianza, "test"

    def cargar_modelo(self) -> bool:
        return False

    def info(self):
        return {
            "modo": self.modo,
            "umbral": self.umbral,
            "hog_preentrenado": True,
            "modelo_propio": {
                "cargado": self.modelo_cargado,
                "precision": self.precision_modelo,
                "fecha_entrenamiento": None,
                "muestras_entrenamiento": 0,
                "ruta": "",
            },
        }


class Espia:
    """Contador de invocaciones inyectable (proyector / alertas)."""

    def __init__(self, resultado=True):
        self.llamadas = 0
        self.resultado = resultado

    def __call__(self, *args, **kwargs):
        self.llamadas += 1
        return self.resultado


# ---------------------------------------------------------------------------
# Frames sintéticos
# ---------------------------------------------------------------------------
ANCHO, ALTO = 640, 480


def frame_estatico(base: int = 45) -> np.ndarray:
    """Escena sin movimiento (fondo liso con ligero gradiente)."""
    frame = np.zeros((ALTO, ANCHO, 3), dtype=np.uint8)
    for y in range(ALTO):
        valor = int(base + (y / ALTO) * 12)
        frame[y, :] = (valor, valor + 2, valor + 4)
    return frame


def frame_con_blob(x: int, y: int, w: int = 120, h: int = 300,
                   base: int = 45) -> np.ndarray:
    """Escena con un rectángulo claro (simula a una persona cruzando)."""
    frame = frame_estatico(base)
    # Se dibuja encima del gradiente con un tono muy distinto
    frame[y:y + h, x:x + w] = (205, 210, 215)
    return frame


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def ruta_tmp(tmp_path):
    return tmp_path


@pytest.fixture
def config(tmp_path):
    """Configuración de pruebas determinista (método ABS)."""
    cfg = Configuracion(ruta=tmp_path / "config.json")
    cfg.establecer("deteccion.metodo_sustraccion", "abs")
    cfg.establecer("deteccion.frames_confirmacion", 3)
    cfg.establecer("deteccion.cooldown_evento", 10)
    cfg.establecer("deteccion.cooldown_movimiento", 30)
    cfg.establecer("alertas.evidencia", False)
    cfg.establecer("alertas.sonido", True)
    # La auto-recolección solo se prueba explícitamente
    cfg.establecer("ia.auto_persona", False)
    cfg.establecer("ia.auto_fondo", False)
    return cfg


@pytest.fixture
def db(tmp_path):
    bd = BaseDatos(str(tmp_path / "test.db"))
    yield bd
    bd.cerrar()


@pytest.fixture
def clasificador_falso():
    return ClasificadorFalso()


@pytest.fixture
def espias():
    """Espías del proyector y de las alertas sonoras."""
    return {"proyector": Espia(), "alerta": Espia()}


@pytest.fixture
def motor(config, db, clasificador_falso, espias, tmp_path):
    # Importación perezosa: sin cv2 los tests de BD/configuración/instalador
    # siguen ejecutándose (los que necesitan OpenCV se omiten limpiamente).
    from aegis.motor import MotorDeteccion

    m = MotorDeteccion(
        config=config,
        db=db,
        clasificador=clasificador_falso,
        carpeta_evidencia=tmp_path / "capturas",
        proyector_fn=espias["proyector"],
        alerta_fn=espias["alerta"],
    )
    yield m
    m.cerrar_camara()
