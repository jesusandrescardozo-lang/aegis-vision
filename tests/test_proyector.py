"""Pruebas del módulo del proyector (dispositivo 2)."""

from __future__ import annotations

import pytest

# Sin OpenCV (p. ej. DLL bloqueada por política) todo el módulo se omite:
pytest.importorskip("cv2", reason="OpenCV (cv2) no disponible en este entorno", exc_type=ImportError)

import cv2

from aegis import proyector


def test_obtener_monitores():
    monitores = proyector.obtener_monitores()
    assert len(monitores) >= 1
    # Siempre hay exactamente un monitor principal y es el índice 0
    principales = [m for m in monitores if m["principal"]]
    assert len(principales) == 1
    assert monitores[0]["principal"] is True
    for m in monitores:
        assert m["ancho"] > 0 and m["alto"] > 0


def test_imagen_de_alerta_se_crea(tmp_path):
    ruta = str(tmp_path / "alerta.jpg")
    creada = proyector.crear_imagen_alerta(ruta)
    assert creada == ruta

    imagen = cv2.imread(ruta)
    assert imagen is not None
    assert imagen.shape == (1080, 1920, 3)

    # Una segunda llamada no regenera el archivo si ya existe
    with open(ruta, "rb") as fh:
        contenido_antes = fh.read()
    proyector.crear_imagen_alerta(ruta)
    with open(ruta, "rb") as fh:
        assert fh.read() == contenido_antes


def test_estado_inicial():
    estado = proyector.estado()
    assert estado["proyectando"] is False
    assert len(estado["monitores"]) >= 1
    assert "imagen" in estado
    assert "duracion" in estado


def test_cancelar_sin_proyeccion_activa():
    assert proyector.esta_proyectando() is False
    assert proyector.cancelar_proyeccion() is False


def test_resolver_ruta_relativa_y_absoluta(tmp_path):
    # Ruta absoluta se conserva igual
    abs_path = str(tmp_path / "x.jpg")
    assert proyector._resolver_ruta_imagen(abs_path) == abs_path

    # Ruta relativa se resuelve contra la raíz del proyecto
    relativa = proyector._resolver_ruta_imagen("imagen_proyeccion.jpg")
    assert relativa.endswith("imagen_proyeccion.jpg")


def test_configuracion_global_disponible():
    assert isinstance(proyector.PROYECTOR_DURACION, int)
    assert isinstance(proyector.PROYECTOR_MONITOR, int)
    assert isinstance(proyector.PROYECTOR_IMAGEN, str)
