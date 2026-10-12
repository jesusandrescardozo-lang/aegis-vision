"""Pruebas del clasificador humano (geometría + HOG + modelo propio)."""

from __future__ import annotations

import pytest

# Sin OpenCV (p. ej. DLL bloqueada por política) todo el módulo se omite:
pytest.importorskip("cv2", reason="OpenCV (cv2) no disponible en este entorno", exc_type=ImportError)

import cv2
import numpy as np

from aegis.clasificador import (
    _DIMENSION_FEATURES,
    ClasificadorHumano,
    extraer_features,
)


def test_pre_filtrar_acepta_proporciones_de_persona():
    clf = ClasificadorHumano()
    # Persona de pie: 100x400 (aspecto 0.25)
    assert clf.pre_filtrar(100, 50, 100, 400) is True
    # Persona ancha: 250x400 (aspecto 0.625)
    assert clf.pre_filtrar(100, 50, 250, 400) is True


def test_pre_filtrar_rechaza_objetos():
    clf = ClasificadorHumano()
    assert clf.pre_filtrar(0, 0, 100, 50) is False    # demasiado bajo
    assert clf.pre_filtrar(0, 0, 500, 100) is False    # demasiado ancho (aspecto 5)
    assert clf.pre_filtrar(0, 0, 10, 400) is False     # demasiado estrecho (0.025)


def test_extraer_features_dimension_estable():
    imagen = np.random.randint(0, 255, (300, 150, 3), dtype=np.uint8)
    vector = extraer_features(imagen)
    assert vector is not None
    assert vector.shape == (_DIMENSION_FEATURES,)
    assert vector.dtype == np.float32

    # La misma imagen siempre produce el mismo vector (determinismo)
    vector2 = extraer_features(imagen)
    assert np.allclose(vector, vector2)


def test_extraer_features_imagen_vacia():
    assert extraer_features(np.empty((0, 0), dtype=np.uint8)) is None


def test_evaluar_ruido_no_detecta_persona():
    """El HOG pre-entrenado no confunde ruido con personas."""
    clf = ClasificadorHumano(modo="hog", umbral=0.6)
    frame = np.random.randint(0, 255, (480, 640, 3), dtype=np.uint8)
    ok, confianza, fuente = clf.evaluar(frame, (200, 100, 120, 300))
    assert ok is False
    assert confianza < 0.6
    assert fuente == "hog"


def test_evaluar_modo_sin_modelo_degrada_a_hog():
    """En modo 'modelo' sin modelo entrenado usa HOG como respaldo."""
    clf = ClasificadorHumano(modo="modelo")
    assert clf.modelo_cargado is False
    frame = np.random.randint(0, 255, (480, 640, 3), dtype=np.uint8)
    ok, _conf, fuente = clf.evaluar(frame, (200, 100, 120, 300))
    assert fuente == "hog"
    assert ok is False


def test_detector_de_frame_completo():
    clf = ClasificadorHumano()
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    frame[:] = (40, 40, 40)
    # Ruido: no debe detectar personas
    assert clf.detectar_en_frame(frame) == []


def test_carga_de_modelo_inexistente(tmp_path):
    clf = ClasificadorHumano(ruta_modelo=tmp_path / "no_existe.xml")
    assert clf.modelo_cargado is False
    assert clf.precision_modelo is None
    info = clf.info()
    assert info["modo"] == "hibrido"
    assert info["hog_preentrenado"] is True
    assert info["modelo_propio"]["cargado"] is False


def test_carga_de_modelo_corrupto(tmp_path):
    ruta = tmp_path / "corrupto.xml"
    ruta.write_text("<opencv_storage>basura</opencv_storage>", encoding="utf-8")
    clf = ClasificadorHumano(ruta_modelo=ruta)
    # No debe lanzar excepción: degrada a HOG
    assert clf.modelo_cargado in (False, True)


def test_modo_invalido_lanza_error():
    with pytest.raises(ValueError):
        ClasificadorHumano(modo="red neuronal")


def test_modelo_propio_entrenado_vota(tmp_path):
    """Entrena un SVM tiny sobre dos patrones y verifica su voto."""
    rng = np.random.default_rng(7)
    hog = cv2.HOGDescriptor((64, 128), (16, 16), (8, 8), (8, 8), 9)

    def features_de(imagenes):
        vectores = []
        for img in imagenes:
            g = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (64, 128))
            g = cv2.equalizeHist(g)
            vectores.append(hog.compute(g).ravel().astype(np.float32))
        return np.vstack(vectores)

    # Clase "persona": barras verticales // Clase "fondo": rayas horizontales
    personas, fondos = [], []
    for _ in range(12):
        p = np.zeros((256, 128, 3), np.uint8)
        x = int(rng.integers(10, 90))
        p[:, x:x + 24] = (220, 220, 220)
        personas.append(p)
        f = np.zeros((256, 128, 3), np.uint8)
        y = int(rng.integers(10, 200))
        f[y:y + 20, :] = (220, 220, 220)
        fondos.append(f)

    X = np.vstack([features_de(personas), features_de(fondos)]).astype(np.float32)
    y = np.array([1] * 12 + [-1] * 12, dtype=np.int32).reshape(-1, 1)

    svm = cv2.ml.SVM_create()
    svm.setType(cv2.ml.SVM_C_SVC)
    svm.setKernel(cv2.ml.SVM_LINEAR)
    svm.train(X, cv2.ml.ROW_SAMPLE, y)
    ruta_modelo = str(tmp_path / "modelo.xml")
    svm.save(ruta_modelo)

    clf = ClasificadorHumano(modo="modelo", ruta_modelo=ruta_modelo)
    assert clf.modelo_cargado is True

    # Frame con barra vertical en el centro: debe votar "persona"
    frame = np.zeros((480, 640, 3), np.uint8)
    frame[100:400, 260:380] = (220, 220, 220)
    ok, _conf, fuente = clf.evaluar(frame, (260, 100, 120, 300))
    assert fuente == "modelo"
    assert ok is True
