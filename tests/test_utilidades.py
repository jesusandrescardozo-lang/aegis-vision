"""Pruebas de la E/S tolerante a rutas Unicode (cv2.imwrite/imread fallan)."""

from __future__ import annotations

from pathlib import Path

import pytest

# Sin OpenCV (p. ej. DLL bloqueada por política) todo el módulo se omite:
pytest.importorskip("cv2", reason="OpenCV (cv2) no disponible en este entorno", exc_type=ImportError)

import cv2
import numpy as np

from aegis import utilidades


@pytest.fixture()
def carpeta_unicode(tmp_path: Path) -> Path:
    """Carpeta con acento, como la raíz real del proyecto («Detección»)."""
    carpeta = tmp_path / "Detección de movimiento"
    carpeta.mkdir()
    return carpeta


def test_guardar_y_leer_imagen_en_ruta_unicode(carpeta_unicode: Path) -> None:
    ruta = carpeta_unicode / "captura.jpg"
    imagen = np.full((40, 60, 3), 128, dtype=np.uint8)

    assert utilidades.guardar_imagen(ruta, imagen) is True
    assert ruta.is_file()

    leida = utilidades.leer_imagen(ruta)
    assert leida is not None
    assert leida.shape == imagen.shape
    assert int(leida.mean()) == pytest.approx(128, abs=3)


def test_leer_imagen_inexistente_devuelve_none(carpeta_unicode: Path) -> None:
    assert utilidades.leer_imagen(carpeta_unicode / "no_existe.jpg") is None


def test_imwrite_nativo_falla_en_ruta_unicode(carpeta_unicode: Path) -> None:
    """Control: demuestra que cv2.imwrite nativo NO sirve en estas rutas."""
    ruta = carpeta_unicode / "control.jpg"
    imagen = np.zeros((10, 10, 3), dtype=np.uint8)
    assert cv2.imwrite(str(ruta), imagen) is False
    assert not ruta.exists()


def test_guardar_y_cargar_svm_en_ruta_unicode(carpeta_unicode: Path) -> None:
    rng = np.random.default_rng(0)
    x = rng.normal(size=(60, 8)).astype(np.float32)
    y = np.where(x[:, 0] > 0, 1, -1).astype(np.int32).reshape(-1, 1)

    svm = cv2.ml.SVM_create()
    svm.setType(cv2.ml.SVM_C_SVC)
    svm.setKernel(cv2.ml.SVM_LINEAR)
    svm.setC(10.0)
    svm.train(x, cv2.ml.ROW_SAMPLE, y)

    ruta = carpeta_unicode / "modelos" / "svm.xml"
    assert utilidades.guardar_svm(svm, ruta) is True
    assert ruta.is_file()

    cargado = utilidades.cargar_svm(ruta)
    assert cargado is not None

    muestra = np.array([[1.5] + [0.0] * 7], dtype=np.float32)
    _, original = svm.predict(muestra)
    _, recuperado = cargado.predict(muestra)
    assert float(original[0, 0]) == float(recuperado[0, 0])


def test_cargar_svm_inexistente_devuelve_none(carpeta_unicode: Path) -> None:
    assert utilidades.cargar_svm(carpeta_unicode / "no_existe.xml") is None
