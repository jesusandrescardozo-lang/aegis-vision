"""Pruebas de la configuración (defaults, fusión profunda, persistencia)."""

from __future__ import annotations

import json

import pytest

from aegis.configuracion import POR_DEFECTO, Configuracion, _fusionar_profundo


def test_valores_por_defecto(tmp_path):
    """Configuración recién creada (sin tocar el fixture con overrides)."""
    cfg = Configuracion(ruta=str(tmp_path / "default.json"))
    assert cfg.obtener("camara.tipo") == "usb"
    assert cfg.obtener("deteccion.metodo_sustraccion") == "mog2"
    assert cfg.obtener("zona.nombre") == "Pasillo de acceso"
    assert cfg.obtener("servidor.puerto") == 5000
    assert cfg.obtener("ruta.inexistente", "respaldo") == "respaldo"


def test_establecer_y_obtener_por_ruta(config: Configuracion):
    config.establecer("camara.tipo", "ip")
    config.establecer("camara.url", "rtsp://192.168.1.10/stream")
    assert config.obtener("camara.tipo") == "ip"
    assert config.obtener("camara.url") == "rtsp://192.168.1.10/stream"
    # Las claves hermanas no se pierden
    assert config.obtener("camara.indice") == 0


def test_fusion_profunda_conserva_claves(config: Configuracion):
    config.actualizar({"deteccion": {"sensibilidad": 40}})
    assert config.obtener("deteccion.sensibilidad") == 40
    # El resto de claves de "deteccion" siguen intactas
    assert config.obtener("deteccion.area_minima") == POR_DEFECTO["deteccion"]["area_minima"]
    assert config.obtener("camara.tipo") == "usb"


def test_guardar_y_recargar(tmp_path):
    ruta = tmp_path / "config.json"
    cfg = Configuracion(ruta=str(ruta))
    cfg.establecer("deteccion.metodo_sustraccion", "knn")
    cfg.establecer("zona.activa", True)
    cfg.guardar()

    assert ruta.exists()
    recargada = Configuracion(ruta=str(ruta))
    assert recargada.obtener("deteccion.metodo_sustraccion") == "knn"
    assert recargada.obtener("zona.activa") is True


def test_archivo_corrupto_usa_defaults(tmp_path):
    ruta = tmp_path / "config.json"
    ruta.write_text("{esto no es json valido", encoding="utf-8")
    cfg = Configuracion(ruta=str(ruta))
    assert cfg.obtener("camara.tipo") == "usb"
    assert cfg.obtener("deteccion.metodo_sustraccion") == "mog2"


def test_archivo_con_claves_desconocidas_se_conserva(tmp_path):
    """Una versión futura con claves nuevas no las descarta."""
    ruta = tmp_path / "config.json"
    ruta.write_text(
        json.dumps({"camara": {"tipo": "ip"}, "clave_futura": {"algo": 1}}),
        encoding="utf-8",
    )
    cfg = Configuracion(ruta=str(ruta))
    assert cfg.obtener("camara.tipo") == "ip"
    assert cfg.datos["clave_futura"]["algo"] == 1


def test_restablecer(tmp_path):
    cfg = Configuracion(ruta=str(tmp_path / "config.json"))
    cfg.establecer("camara.tipo", "ip")
    cfg.restablecer()
    assert cfg.obtener("camara.tipo") == "usb"


def test_fusionar_profundo_no_muta_origen():
    base = {"a": {"b": 1, "c": 2}}
    extra = {"a": {"b": 9}}
    resultado = _fusionar_profundo(base, extra)
    assert resultado == {"a": {"b": 9, "c": 2}}
    assert base == {"a": {"b": 1, "c": 2}}


# ---------------------------------------------------------------------------
# Validación contra el esquema Pydantic (fuente única de defaults)
# ---------------------------------------------------------------------------
def test_por_defecto_deriva_del_modelo_pydantic():
    """Los defaults salen del modelo: no pueden divergir entre sistemas."""
    from aegis.ajustes import ConfiguracionSistema

    assert POR_DEFECTO == ConfiguracionSistema().a_dict()
    assert POR_DEFECTO["camara"]["tipo"] == "usb"
    assert POR_DEFECTO["servidor"]["puerto"] == 5000


def test_actualizar_rechaza_valores_invalidos(config: Configuracion):
    with pytest.raises(ValueError):
        config.actualizar({"deteccion": {"sensibilidad": 500}})   # rango 5-80
    # La configuración queda intacta (la fusión inválida no se aplica)
    assert config.obtener("deteccion.sensibilidad") == POR_DEFECTO["deteccion"]["sensibilidad"]

    with pytest.raises(ValueError):
        config.actualizar({"camara": {"tipo": "holografica"}})
    assert config.obtener("camara.tipo") == "usb"


def test_guardar_rechaza_valores_invalidos(tmp_path):
    ruta = tmp_path / "config.json"
    cfg = Configuracion(ruta=str(ruta))
    cfg.establecer("deteccion.sensibilidad", 9999)
    with pytest.raises(ValueError):
        cfg.guardar()
    assert not ruta.exists()   # no se persiste nada inválido
