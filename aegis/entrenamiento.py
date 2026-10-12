"""
=============================================================================
AEGIS VISION — Entrenamiento de la IA propia
=============================================================================
Toma las muestras registradas en la base de datos (``datos/dataset/persona``
y ``datos/dataset/fondo``), extrae sus features HOG, entrena un SVM con
OpenCV (``cv2.ml.SVM``) y guarda el modelo + métricas en ``datos/modelos/``.

Flujo recomendado de entrenamiento:

1. ``POST /api/ia/muestra {"etiqueta": "persona"}`` (o tecla ``e``) con una
   persona visible en el pasillo — repetir varias veces con distintos ángulos.
2. ``POST /api/ia/muestra {"etiqueta": "fondo"}`` (o tecla ``n``) con la
   escena vacía.
3. ``POST /api/ia/entrenar`` (o ``python main.py --entrenar``).
4. El motor recarga el modelo automáticamente en el siguiente arranque (o
   inmediatamente si se llama a ``ClasificadorHumano.cargar_modelo()``).
=============================================================================
"""

from __future__ import annotations

import json
import random
from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .base_datos import BaseDatosProtocol
from .clasificador import extraer_features
from . import utilidades

MINIMO_POR_CLASE = 10
PRECISION_MINIMA = 0.7


class ErrorEntrenamiento(ValueError):
    """Error de entrenamiento con mensaje apto para la API/consola."""


def _cargar_features(
    muestras: list[dict[str, Any]],
) -> tuple[list[np.ndarray], list[int]]:
    """Extrae el vector HOG de cada muestra válida (devuelve features y labels)."""
    features: list[np.ndarray] = []
    etiquetas: list[int] = []
    for muestra in muestras:
        ruta = Path(muestra["ruta"])
        if not ruta.is_absolute():
            ruta = Path.cwd() / ruta
        if not ruta.exists():
            continue
        imagen = utilidades.leer_imagen(ruta)
        if imagen is None:
            continue
        vector = extraer_features(imagen)
        if vector is None:
            continue
        features.append(vector)
        # persona -> 1, fondo -> -1
        etiquetas.append(1 if muestra["etiqueta"] == "persona" else -1)
    return features, etiquetas


def entrenar_modelo(
    db: BaseDatosProtocol,
    ruta_modelo: str | Path,
    ruta_meta: str | Path | None = None,
    minimo_por_clase: int = MINIMO_POR_CLASE,
    semilla: int = 42,
    proporcion_test: float = 0.2,
) -> dict[str, Any]:
    """
    Entrena el SVM propio con las muestras de la base de datos.

    Returns:
        Diccionario con las métricas del entrenamiento (precisión, muestras,
        fecha, ruta del modelo...).

    Raises:
        ErrorEntrenamiento: si no hay suficientes muestras o falla el entrenamiento.
    """
    ruta_modelo = Path(ruta_modelo)
    ruta_meta = Path(ruta_meta) if ruta_meta else ruta_modelo.with_suffix(".json")
    ruta_modelo.parent.mkdir(parents=True, exist_ok=True)

    conteo = db.conteo_muestras()
    if conteo["persona"] < minimo_por_clase:
        raise ErrorEntrenamiento(
            f"Hacen falta al menos {minimo_por_clase} muestras de PERSONA "
            f"(hay {conteo['persona']}). Captura personas con la tecla 'e' o "
            f"POST /api/ia/muestra."
        )
    if conteo["fondo"] < minimo_por_clase:
        raise ErrorEntrenamiento(
            f"Hacen falta al menos {minimo_por_clase} muestras de FONDO "
            f"(hay {conteo['fondo']}). Captura la escena vacía con la tecla 'n' "
            f"o POST /api/ia/muestra."
        )

    features, etiquetas = _cargar_features(db.listar_muestras())
    if len(features) < 2 * minimo_por_clase:
        raise ErrorEntrenamiento(
            "No se pudieron leer las imágenes de las muestras "
            f"(válidas: {len(features)}). Comprueba que los archivos existan."
        )

    # Separación estratificado train/test
    rng = random.Random(semilla)
    indices_persona = [i for i, e in enumerate(etiquetas) if e == 1]
    indices_fondo = [i for i, e in enumerate(etiquetas) if e == -1]
    rng.shuffle(indices_persona)
    rng.shuffle(indices_fondo)

    def _partir(indices: list[int]) -> tuple[list[int], list[int]]:
        n_test = max(1, int(len(indices) * proporcion_test))
        n_test = min(n_test, len(indices) - 1)  # dejar al menos 1 para entrenar
        return indices[n_test:], indices[:n_test]

    train_p, test_p = _partir(indices_persona)
    train_f, test_f = _partir(indices_fondo)

    train_idx = train_p + train_f
    test_idx = test_p + test_f
    rng.shuffle(train_idx)

    if not train_idx or not test_idx:
        raise ErrorEntrenamiento(
            "No hay suficientes muestras para dividir entrenamiento/prueba."
        )

    X_train = np.vstack([features[i] for i in train_idx]).astype(np.float32)
    y_train = np.array([etiquetas[i] for i in train_idx], dtype=np.int32).reshape(-1, 1)
    X_test = np.vstack([features[i] for i in test_idx]).astype(np.float32)
    y_test = np.array([etiquetas[i] for i in test_idx], dtype=np.int32).reshape(-1, 1)

    # SVM lineal (los features HOG son linealmente separables en la práctica)
    svm = cv2.ml.SVM_create()
    svm.setType(cv2.ml.SVM_C_SVC)
    svm.setKernel(cv2.ml.SVM_LINEAR)
    svm.setC(10.0)
    svm.setTermCriteria(
        (cv2.TERM_CRITERIA_MAX_ITER + cv2.TERM_CRITERIA_EPS, 1000, 1e-3)
    )

    try:
        svm.train(X_train, cv2.ml.ROW_SAMPLE, y_train)
    except cv2.error as exc:
        raise ErrorEntrenamiento(f"OpenCV falló al entrenar el SVM: {exc}") from exc

    # Evaluación sobre el conjunto de prueba
    _, predicciones = svm.predict(X_test)
    predicciones = predicciones.ravel().astype(np.int32)
    reales = y_test.ravel()
    aciertos = int((predicciones == reales).sum())
    precision = aciertos / len(reales)

    # Precisión sobre TODO el dataset (referencia complementaria)
    X_total = np.vstack(features).astype(np.float32)
    y_total = np.array(etiquetas, dtype=np.int32).reshape(-1, 1)
    _, pred_total = svm.predict(X_total)
    precision_total = float((pred_total.ravel().astype(np.int32) == y_total.ravel()).mean())

    # Guardado del modelo y de los metadatos
    if not utilidades.guardar_svm(svm, ruta_modelo):
        raise ErrorEntrenamiento(
            f"No se pudo guardar el modelo en: {ruta_modelo}"
        )
    meta = {
        "fecha": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "precision": round(precision, 4),
        "precision_total": round(precision_total, 4),
        "n_total": len(features),
        "n_persona": sum(1 for e in etiquetas if e == 1),
        "n_fondo": sum(1 for e in etiquetas if e == -1),
        "n_prueba": len(reales),
        "dimension": int(X_train.shape[1]),
        "kernel": "LINEAR",
        "C": 10.0,
        "semilla": semilla,
        "version_modelo": 1,
    }
    with open(ruta_meta, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)

    resultado = dict(meta)
    resultado["ruta_modelo"] = str(ruta_modelo)
    resultado["advertencia"] = (
        None
        if precision >= PRECISION_MINIMA
        else (
            f"Precisión baja ({precision:.0%}). Captura más muestras variadas "
            f"y vuelve a entrenar."
        )
    )
    return resultado


def estado_entrenamiento(db: BaseDatosProtocol, ruta_meta: str | Path) -> dict[str, Any]:
    """Resumen del estado de la IA para la API."""
    conteo = db.conteo_muestras()
    ruta_meta = Path(ruta_meta)
    meta: dict[str, Any] = {}
    if ruta_meta.exists():
        try:
            with open(ruta_meta, "r", encoding="utf-8") as fh:
                meta = json.load(fh)
        except (OSError, json.JSONDecodeError):
            meta = {}
    return {
        "muestras": conteo,
        "minimo_requerido": MINIMO_POR_CLASE,
        "listo_para_entrenar": (
            conteo["persona"] >= MINIMO_POR_CLASE and conteo["fondo"] >= MINIMO_POR_CLASE
        ),
        "ultimo_entrenamiento": meta,
        "precision_minima": PRECISION_MINIMA,
    }
