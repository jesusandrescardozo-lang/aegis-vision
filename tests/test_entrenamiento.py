"""Pruebas del entrenamiento de la IA propia con muestras de la base de datos."""

from __future__ import annotations

import pytest

# Sin OpenCV (p. ej. DLL bloqueada por política) todo el módulo se omite:
pytest.importorskip("cv2", reason="OpenCV (cv2) no disponible en este entorno", exc_type=ImportError)

import json

import cv2
import numpy as np

from aegis.base_datos import BaseDatos
from aegis.clasificador import ClasificadorHumano
from aegis.entrenamiento import (
    MINIMO_POR_CLASE,
    ErrorEntrenamiento,
    entrenar_modelo,
    estado_entrenamiento,
)
from aegis import utilidades


def _crear_dataset(
    db: BaseDatos,
    tmp_path,
    por_clase: int = 15,
    guardar=None,
) -> None:
    """Genera un dataset sintético y registrable: barras verticales vs horizontales.

    ``guardar`` permite usar un escritor distinto de ``cv2.imwrite`` (por ejemplo
    el tolerante a rutas Unicode ``utilidades.guardar_imagen``).
    """
    if guardar is None:
        def guardar(ruta, img):  # noqa: F811
            return cv2.imwrite(str(ruta), img)

    rng = np.random.default_rng(11)
    carpeta_p = tmp_path / "dataset" / "persona"
    carpeta_f = tmp_path / "dataset" / "fondo"
    carpeta_p.mkdir(parents=True, exist_ok=True)
    carpeta_f.mkdir(parents=True, exist_ok=True)

    for i in range(por_clase):
        # persona: barra vertical clara con ligero desplazamiento
        img = np.full((256, 128, 3), 30, np.uint8)
        ruido = rng.integers(0, 25, img.shape, dtype=np.uint8)
        img = cv2.add(img, ruido)
        x = int(rng.integers(20, 95))
        img[:, x:x + 26] = (225, 225, 225)
        ruta_p = carpeta_p / f"persona_{i:03d}.jpg"
        guardar(ruta_p, img)
        db.registrar_muestra("persona", str(ruta_p), ancho=128, alto=256)

        # fondo: textura de rayas horizontales
        img_f = np.full((256, 128, 3), 30, np.uint8)
        img_f = cv2.add(img_f, rng.integers(0, 25, img_f.shape, dtype=np.uint8))
        y = int(rng.integers(15, 210))
        img_f[y:y + 22, :] = (225, 225, 225)
        ruta_f = carpeta_f / f"fondo_{i:03d}.jpg"
        guardar(ruta_f, img_f)
        db.registrar_muestra("fondo", str(ruta_f), ancho=128, alto=256)


def test_error_si_no_hay_muestras(db: BaseDatos, tmp_path):
    with pytest.raises(ErrorEntrenamiento, match="PERSONA"):
        entrenar_modelo(db, tmp_path / "modelo.xml")


def test_error_si_faltan_fondos(db: BaseDatos, tmp_path):
    ruta = str(tmp_path / "p.jpg")
    img = np.zeros((256, 128, 3), np.uint8)
    img[:, 40:70] = 255
    cv2.imwrite(ruta, img)
    for _ in range(MINIMO_POR_CLASE + 5):
        db.registrar_muestra("persona", ruta)
    with pytest.raises(ErrorEntrenamiento, match="FONDO"):
        entrenar_modelo(db, tmp_path / "modelo.xml")


def test_entrenamiento_completo(db: BaseDatos, tmp_path):
    _crear_dataset(db, tmp_path, por_clase=15)

    ruta_modelo = tmp_path / "modelos" / "modelo_svm.xml"
    resultado = entrenar_modelo(db, ruta_modelo)

    # Artefactos guardados
    assert ruta_modelo.exists()
    meta_path = ruta_modelo.with_suffix(".json")
    assert meta_path.exists()
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["n_persona"] == 15
    assert meta["n_fondo"] == 15

    # Métricas
    assert 0.0 <= resultado["precision"] <= 1.0
    assert resultado["precision"] >= 0.7, "El dataset sintético es linealmente separable"
    assert resultado["advertencia"] is None
    assert resultado["dimension"] == 3780

    # El clasificador carga el modelo recién entrenado
    clf = ClasificadorHumano(modo="modelo", ruta_modelo=ruta_modelo)
    assert clf.modelo_cargado is True
    assert clf.precision_modelo == pytest.approx(resultado["precision"])


def test_estado_entrenamiento(db: BaseDatos, tmp_path):
    estado = estado_entrenamiento(db, tmp_path / "no_existe.json")
    assert estado["listo_para_entrenar"] is False
    assert estado["muestras"] == {"persona": 0, "fondo": 0}
    assert estado["ultimo_entrenamiento"] == {}

    _crear_dataset(db, tmp_path, por_clase=MINIMO_POR_CLASE + 2)
    estado = estado_entrenamiento(db, tmp_path / "no_existe.json")
    assert estado["listo_para_entrenar"] is True


def test_entrenamiento_reproducible(db: BaseDatos, tmp_path):
    """La misma semilla produce las mismas métricas (partición estable)."""
    _crear_dataset(db, tmp_path, por_clase=15)
    r1 = entrenar_modelo(db, tmp_path / "m1.xml", semilla=42)
    r2 = entrenar_modelo(db, tmp_path / "m2.xml", semilla=42)
    assert r1["precision"] == r2["precision"]
    assert r1["n_prueba"] == r2["n_prueba"]


def test_entrenamiento_y_carga_en_ruta_unicode(db: BaseDatos, tmp_path):
    """Regresión: guardar/cargar el modelo bajo una carpeta con acento."""
    carpeta = tmp_path / "Detección de movimiento"
    carpeta.mkdir()
    _crear_dataset(db, carpeta, por_clase=15, guardar=utilidades.guardar_imagen)

    ruta_modelo = carpeta / "modelos" / "modelo_svm.xml"
    resultado = entrenar_modelo(db, ruta_modelo)
    assert ruta_modelo.is_file()
    assert resultado["precision"] >= 0.7

    clf = ClasificadorHumano(modo="modelo", ruta_modelo=ruta_modelo)
    assert clf.modelo_cargado is True
    assert clf.precision_modelo == pytest.approx(resultado["precision"])
