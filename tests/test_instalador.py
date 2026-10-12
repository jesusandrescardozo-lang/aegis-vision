"""Pruebas del instalador (parámetros globales, sembrado y verificación)."""

from __future__ import annotations

import json
import sys

import pytest

import instalar
from aegis import __version__, rutas
from aegis.configuracion import POR_DEFECTO


# ---------------------------------------------------------------------------
# Parámetros globales del sistema
# ---------------------------------------------------------------------------
def test_generar_parametros_globales_es_completo():
    datos = instalar.generar_parametros_globales()
    assert datos["sistema"]["nombre"] == "Aegis Vision"
    assert datos["sistema"]["version"] == __version__
    assert datos["sistema"]["idioma"] == "es"
    # La semilla de configuración cubre todo el esquema del sistema
    assert datos["configuracion"]["camara"]["tipo"] == "usb"
    assert datos["configuracion"]["deteccion"]["metodo_sustraccion"] == "mog2"
    assert datos["configuracion"] == POR_DEFECTO


def test_validar_globales_correctos_no_da_avisos():
    datos = instalar.generar_parametros_globales()
    assert instalar.validar_globales(datos) == []


def test_validar_globales_detecta_faltantes_y_desconocidas():
    datos = {
        "sistema": {"nombre": "Aegis Vision", "version": __version__},  # sin idioma
        "configuracion": {"camara": {"tipo": "ip", "no_existe": 1}},
    }
    avisos = instalar.validar_globales(datos)
    texto = "\n".join(avisos)
    assert "sistema.idioma" in texto
    assert "configuracion.deteccion" in texto          # bloque faltante
    assert "configuracion.camara.indice" in texto      # claves faltantes
    assert "configuracion.camara.no_existe" in texto   # clave desconocida


def test_validar_globales_detecta_tipos_incorrectos():
    datos = {
        "sistema": {"nombre": "Aegis", "version": "1", "idioma": "es"},
        "configuracion": {"servidor": {"puerto": "5000"}},  # debe ser numérico
    }
    avisos = instalar.validar_globales(datos)
    assert any("configuracion.servidor.puerto" in a for a in avisos)


def test_validar_globales_contenido_no_objeto():
    assert instalar.validar_globales(["no", "es", "objeto"]) == [
        "el contenido debe ser un objeto JSON"
    ]


def test_preparar_parametros_globales_lo_crea_si_no_existe(tmp_path, monkeypatch):
    ruta = tmp_path / "parametros_globales.json"
    monkeypatch.setattr(instalar, "RUTA_GLOBALES", ruta)

    assert not ruta.exists()
    estado = instalar.preparar_parametros_globales()
    assert estado == "creado"
    assert json.loads(ruta.read_text(encoding="utf-8")) == instalar.generar_parametros_globales()

    # Una segunda ejecución no lo toca
    assert instalar.preparar_parametros_globales() == "conservado"

    # Con sobrescribir=True se regenera
    assert instalar.preparar_parametros_globales(sobrescribir=True) == "regenerado"


def test_preparar_parametros_globales_json_corrupto_lanza(tmp_path, monkeypatch):
    ruta = tmp_path / "parametros_globales.json"
    ruta.write_text("{esto no es json", encoding="utf-8")
    monkeypatch.setattr(instalar, "RUTA_GLOBALES", ruta)

    try:
        instalar.preparar_parametros_globales()
    except ValueError as exc:
        assert "JSON inválido" in str(exc)
    else:
        raise AssertionError("Debía lanzar ValueError con JSON corrupto")


# ---------------------------------------------------------------------------
# Sembrado de datos/config.json
# ---------------------------------------------------------------------------
def test_sembrar_config_la_crea_desde_globales(tmp_path):
    destino = tmp_path / "config.json"
    globales = instalar.generar_parametros_globales()

    assert instalar.sembrar_config(globales, ruta=destino) == "creada"
    guardada = json.loads(destino.read_text(encoding="utf-8"))
    assert guardada["camara"]["tipo"] == "usb"
    assert guardada["deteccion"]["metodo_sustraccion"] == "mog2"


def test_sembrar_config_conserva_ajustes_del_usuario(tmp_path):
    destino = tmp_path / "config.json"
    destino.write_text(
        json.dumps({"camara": {"tipo": "ip", "url": "rtsp://192.168.1.10"}}),
        encoding="utf-8",
    )
    globales = instalar.generar_parametros_globales()

    assert instalar.sembrar_config(globales, ruta=destino) == "conservada"
    guardada = json.loads(destino.read_text(encoding="utf-8"))
    assert guardada["camara"]["tipo"] == "ip"  # no se pisa


def test_sembrar_config_restablecer_sobrescribe(tmp_path):
    destino = tmp_path / "config.json"
    destino.write_text(json.dumps({"camara": {"tipo": "ip"}}), encoding="utf-8")
    globales = instalar.generar_parametros_globales()

    assert instalar.sembrar_config(globales, ruta=destino, sobrescribir=True) == "restablecida"
    guardada = json.loads(destino.read_text(encoding="utf-8"))
    assert guardada["camara"]["tipo"] == "usb"


def test_sembrar_config_fusiona_profundo_la_semilla(tmp_path):
    """Una semilla parcial no elimina el resto de claves por defecto."""
    destino = tmp_path / "config.json"
    globales = {"configuracion": {"servidor": {"puerto": 8080}}}

    assert instalar.sembrar_config(globales, ruta=destino) == "creada"
    guardada = json.loads(destino.read_text(encoding="utf-8"))
    assert guardada["servidor"]["puerto"] == 8080
    assert guardada["camara"]["tipo"] == "usb"        # conservado
    assert "zona" in guardada                         # conservado


# ---------------------------------------------------------------------------
# Verificación y CLI
# ---------------------------------------------------------------------------
def test_verificar_entorno_sin_dependencias_falla_controlado(monkeypatch):
    """Si falta un módulo, se reporta en lugar de reventar."""
    # Requiere un cv2 funcional: el test asume que OpenCV está sano.
    pytest.importorskip("cv2", reason="OpenCV (cv2) no disponible",
                        exc_type=ImportError)
    real_import = instalar.importlib.import_module

    def _import_falso(nombre, *args, **kwargs):
        if nombre == "flask":
            raise ImportError("No module named 'flask'")
        return real_import(nombre, *args, **kwargs)

    monkeypatch.setattr(instalar.importlib, "import_module", _import_falso)
    resultados = {nombre: ok for nombre, ok, _ in instalar.verificar_entorno()}
    assert resultados["flask"] is False
    assert resultados["numpy"] is True
    assert resultados["opencv"] is True


def test_ayuda_del_instalador():
    """La ayuda debe imprimirse aunque la consola use cp1252 (regresión)."""
    import subprocess

    resultado = subprocess.run(
        [sys.executable, "instalar.py", "--help"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(rutas.RAIZ),
        timeout=60,
    )
    assert resultado.returncode == 0
    assert "--sin-dependencias" in resultado.stdout
    assert "--comprobar" in resultado.stdout
    assert "--restablecer" in resultado.stdout


def test_comprobar_no_escribe_nada(tmp_path, monkeypatch):
    """El modo --comprobar no debe crear ni modificar archivos."""
    # --comprobar devuelve 0/2 solo si el entorno está sano (cv2 incluido).
    pytest.importorskip("cv2", reason="OpenCV (cv2) no disponible",
                        exc_type=ImportError)
    globales_falsos = tmp_path / "parametros_globales.json"
    config_falsa = tmp_path / "config.json"
    datos_falsa = tmp_path / "datos"
    monkeypatch.setattr(instalar, "RUTA_GLOBALES", globales_falsos)
    monkeypatch.setattr(instalar.rutas, "CONFIG", config_falsa)
    monkeypatch.setattr(instalar.rutas, "DATOS", datos_falsa)

    codigo = instalar.main(["--comprobar"])

    assert codigo in (0, 2)
    assert not globales_falsos.exists()
    assert not config_falsa.exists()
    assert not datos_falsa.exists()
