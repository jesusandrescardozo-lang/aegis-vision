"""
Rutas canónicas del proyecto.

Toda la información generada por el sistema (base de datos, configuración,
evidencias, dataset de entrenamiento y modelos) se guarda dentro de la
carpeta ``datos/`` para no mezclar archivos de ejecución con archivos de
usuario.
"""

from __future__ import annotations

from pathlib import Path

# Raíz del proyecto (carpeta que contiene main.py)
RAIZ = Path(__file__).resolve().parent.parent

# Carpeta de datos del sistema
DATOS = RAIZ / "datos"

# Archivos de datos
CONFIG = DATOS / "config.json"
BASE_DATOS = DATOS / "aegis.db"

# Subcarpetas
CAPTURAS = DATOS / "capturas"
DATASET = DATOS / "dataset"
DATASET_PERSONA = DATASET / "persona"
DATASET_FONDO = DATASET / "fondo"
MODELOS = DATOS / "modelos"

# Modelo propio entrenado con la base de datos
MODELO_SVM = MODELOS / "modelo_svm.xml"
MODELO_SVM_META = MODELOS / "modelo_svm.json"


def preparar_arbol() -> None:
    """Crea (si no existen) todas las carpetas necesarias del sistema."""
    for carpeta in (DATOS, CAPTURAS, DATASET_PERSONA, DATASET_FONDO, MODELOS):
        carpeta.mkdir(parents=True, exist_ok=True)
