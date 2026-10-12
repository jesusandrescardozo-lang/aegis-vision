"""Pruebas de la CLI de main.py (arranque, ayuda, entrenamiento)."""

from __future__ import annotations

import pytest

# Sin OpenCV (p. ej. DLL bloqueada por política) todo el módulo se omite:
pytest.importorskip("cv2", reason="OpenCV (cv2) no disponible en este entorno", exc_type=ImportError)

import subprocess
import sys

from aegis import rutas


def _ejecutar(*argumentos: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "main.py", *argumentos],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(rutas.RAIZ),
        timeout=60,
    )


def test_ayuda_no_falla_por_codificacion():
    """La ayuda debe imprimirse aunque la consola use cp1252 (regresión)."""
    resultado = _ejecutar("--help")
    assert resultado.returncode == 0
    assert "--entrenar" in resultado.stdout
    assert "--metodo" in resultado.stdout


def test_version():
    resultado = _ejecutar("--version")
    assert resultado.returncode == 0
    # La versión se toma del paquete: el test no se rompe al publicar
    from aegis import __version__

    assert __version__ in resultado.stdout
    # El arranque no debe contaminar la salida con avisos de importación
    # (antes el sondeo de GUI se ejecutaba al importar motor.py).
    assert "gui_no_disponible" not in resultado.stdout


def test_entrenar_sin_muestras_devuelve_error_controlado():
    """Sin muestras, --entrenar informa el error y sale con código 1."""
    # Se usa una BD temporal para no tocar la del usuario
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        script = (
            "import aegis.rutas as r, main, sys; "
            f"r.BASE_DATOS = r.Path({tmp!r}) / 'aegis.db'; "
            "sys.exit(main.main(['--entrenar']))"
        )
        resultado = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(rutas.RAIZ),
            timeout=60,
        )
    assert resultado.returncode == 1
    assert "PERSONA" in resultado.stdout


def test_importacion_de_scripts_compatibility():
    """Los puntos de entrada antiguos siguen siendo importables."""
    codigo = "import detector_movimiento, detector_personas, proyector; print('ok')"
    resultado = subprocess.run(
        [sys.executable, "-c", codigo],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(rutas.RAIZ),
        timeout=60,
    )
    assert resultado.returncode == 0, resultado.stderr
    assert "ok" in resultado.stdout
