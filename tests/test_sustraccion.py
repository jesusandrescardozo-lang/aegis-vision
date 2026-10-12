"""Pruebas de la sustracción de fondo (ABS, MOG2 y KNN de la documentación)."""

from __future__ import annotations

import pytest

# Sin OpenCV (p. ej. DLL bloqueada por política) todo el módulo se omite:
pytest.importorskip("cv2", reason="OpenCV (cv2) no disponible en este entorno", exc_type=ImportError)

import cv2
import numpy as np

from aegis.sustraccion import METODOS, SustraccionFondo

from conftest import frame_con_blob, frame_estatico


@pytest.mark.parametrize("metodo", METODOS)
def test_creacion_de_todos_los_metodos(metodo):
    """Los tres métodos de la documentación se construyen sin error."""
    sustraccion = SustraccionFondo(metodo=metodo)
    assert sustraccion.metodo == metodo


def test_metodo_desconocido_lanza_error():
    with pytest.raises(ValueError):
        SustraccionFondo(metodo="inventado")


@pytest.mark.parametrize("metodo", METODOS)
def test_escena_estatica_no_genera_movimiento(metodo):
    sustraccion = SustraccionFondo(metodo=metodo, sensibilidad=25)
    fondo = frame_estatico()

    no_cero = 0
    for _ in range(12):
        mascara = sustraccion.aplicar(fondo)
        no_cero = cv2.countNonZero(mascara)

    # Tras calibrar, la escena estática no debe generar detecciones
    assert no_cero < 500, f"{metodo} genera ruido en escena estática: {no_cero}"


@pytest.mark.parametrize("metodo", METODOS)
def test_blob_en_movimiento_se_detecta(metodo):
    sustraccion = SustraccionFondo(metodo=metodo, sensibilidad=25)
    fondo = frame_estatico()

    # Calibración inicial
    for _ in range(10):
        sustraccion.aplicar(fondo)

    frame_movimiento = frame_con_blob(x=300, y=100)
    mascara = sustraccion.aplicar(frame_movimiento)
    detectados = cv2.countNonZero(mascara)
    assert detectados > 5000, f"{metodo} no detectó el blob ({detectados} px)"


@pytest.mark.parametrize("metodo", METODOS)
def test_limpieza_morfologica(metodo):
    sustraccion = SustraccionFondo(metodo=metodo)
    for _ in range(10):
        sustraccion.aplicar(frame_estatico())
    mascara = sustraccion.aplicar(frame_con_blob(x=300, y=100))

    limpia = SustraccionFondo.limpiar(mascara)
    assert limpia.dtype == np.uint8
    assert set(np.unique(limpia)).issubset({0, 255})
    # La limpieza no elimina el blob principal
    assert cv2.countNonZero(limpia) > 4000


def test_reiniciar_recalibra():
    sustraccion = SustraccionFondo(metodo="abs", sensibilidad=25)
    for _ in range(5):
        sustraccion.aplicar(frame_estatico())
    sustraccion.reiniciar()

    # Tras reiniciar, el primer frame vuelve a servir de fondo
    mascara = sustraccion.aplicar(frame_estatico())
    assert cv2.countNonZero(mascara) == 0


def test_actualizar_parametros_en_caliente():
    sustraccion = SustraccionFondo(metodo="mog2", var_threshold=50)
    sustraccion.actualizar_parametros(sensibilidad=40, var_threshold=25)
    assert sustraccion.sensibilidad == 40
    assert sustraccion.var_threshold == 25
    # El sustractor se reconstruyó con el nuevo umbral
    mascara = sustraccion.aplicar(frame_estatico())
    assert mascara is not None

    with pytest.raises(ValueError):
        sustraccion.actualizar_parametros(metodo="raro")


def test_abs_adapta_iluminacion():
    """El fondo ABS se adapta a un cambio gradual de iluminación."""
    sustraccion = SustraccionFondo(metodo="abs", sensibilidad=25)
    for _ in range(5):
        sustraccion.aplicar(frame_estatico(base=45))

    # Cambio de luz súbito en toda la escena
    iluminado = frame_estatico(base=90)
    sustraccion.aplicar(iluminado)

    # Tras varios frames la escena nueva ya es "fondo"
    for _ in range(200):
        mascara = sustraccion.aplicar(iluminado)
    assert cv2.countNonZero(mascara) < 2000
