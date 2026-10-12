"""Pruebas del motor de detección (pipeline, eventos, ROI, proyector, IA)."""

from __future__ import annotations

from pathlib import Path

import pytest

# Sin OpenCV (p. ej. DLL bloqueada por política) todo el módulo se omite:
pytest.importorskip("cv2", reason="OpenCV (cv2) no disponible en este entorno", exc_type=ImportError)

import numpy as np

from aegis.motor import MotorDeteccion

from conftest import ClasificadorFalso, frame_con_blob, frame_estatico


def test_frame_estatico_no_genera_eventos(motor, db):
    for _ in range(10):
        _salida, resumen = motor.procesar(frame_estatico())
    assert resumen["hay_movimiento"] is False
    assert resumen["confirmada"] is False
    assert db.contar_eventos() == 0


def test_persona_confirmada_registra_evento_y_activa_proyector(motor, db, espias):
    motor.procesar(frame_estatico())   # calibra el fondo

    resumenes = []
    for x in (300, 305, 310, 315):
        _salida, resumen = motor.procesar(frame_con_blob(x=x, y=100))
        resumenes.append(resumen)

    # Confirmación a partir del 3.er frame con movimiento
    assert resumenes[0]["hay_movimiento"] is True
    assert resumenes[1]["confirmada"] is False
    assert resumenes[2]["confirmada"] is True

    assert db.contar_eventos(tipo="persona") == 1
    assert db.contar_eventos(estado="confirmado") == 1
    # El proyector (dispositivo 2) se activó exactamente una vez
    assert espias["proyector"].llamadas == 1
    # Y la alerta sonora también
    assert espias["alerta"].llamadas == 1


def test_persona_sostenida_no_dispara_eventos_repetidos(motor, db, espias):
    motor.procesar(frame_estatico())
    for x in range(300, 360, 5):
        motor.procesar(frame_con_blob(x=x, y=100))

    assert db.contar_eventos() == 1
    assert espias["proyector"].llamadas == 1


def test_cooldown_de_eventos(motor, db, espias):
    motor.procesar(frame_estatico())
    for x in (300, 305, 310):
        motor.procesar(frame_con_blob(x=x, y=100))
    assert db.contar_eventos() == 1

    # La persona sale de escena: la confirmación debe decaer
    for _ in range(5):
        motor.procesar(frame_estatico())
    assert db.contar_eventos() == 1

    # Reentra dentro del cooldown (10 s): NO debe registrar otro evento
    for x in (300, 305, 310, 315):
        motor.procesar(frame_con_blob(x=x, y=100))
    assert db.contar_eventos() == 1

    # Si el cooldown fuera 0, sí registraría
    motor.config.establecer("deteccion.cooldown_evento", 0)
    for _ in range(5):
        motor.procesar(frame_estatico())
    for x in (300, 305, 310, 315):
        motor.procesar(frame_con_blob(x=x, y=100))
    assert db.contar_eventos() == 2


def test_movimiento_no_humano_se_descarta_sin_proyector(motor, db, espias):
    """Un objeto que la IA rechaza genera evento 'movimiento' descartado."""
    motor.clasificador.respuesta = False   # la IA dice: no es persona
    motor.procesar(frame_estatico())

    for x in (300, 305, 310, 315):
        _s, resumen = motor.procesar(frame_con_blob(x=x, y=100))

    assert resumen["confirmada"] is False
    assert db.contar_eventos(tipo="movimiento", estado="descartado") == 1
    assert db.contar_eventos(tipo="persona") == 0
    # El proyector NO se activa ante movimiento no humano
    assert espias["proyector"].llamadas == 0
    # Tampoco la alerta sonora
    assert espias["alerta"].llamadas == 0


def test_zona_del_pasillo_restringe_deteccion(motor, db, config):
    """Con zona activa, el movimiento fuera del pasillo se ignora."""
    config.establecer("zona.activa", True)
    config.establecer("zona.x", 0.0)
    config.establecer("zona.y", 0.0)
    config.establecer("zona.w", 0.5)   # solo la mitad izquierda
    config.establecer("zona.h", 1.0)

    motor.procesar(frame_estatico())
    # Blob en el lado derecho (fuera de la zona)
    for x in (450, 455, 460, 465):
        _s, resumen = motor.procesar(frame_con_blob(x=x, y=100))
    assert resumen["hay_movimiento"] is False
    assert db.contar_eventos() == 0

    # Blob dentro de la zona → sí detecta
    for x in (40, 45, 50, 55):
        _s, resumen = motor.procesar(frame_con_blob(x=x, y=100))
    assert resumen["hay_movimiento"] is True
    assert db.contar_eventos(tipo="persona") == 1


def test_sonido_desactivado_no_llama_a_la_alerta(motor, db, espias, config):
    config.establecer("alertas.sonido", False)
    motor.procesar(frame_estatico())
    for x in (300, 305, 310, 315):
        motor.procesar(frame_con_blob(x=x, y=100))

    assert db.contar_eventos() == 1
    assert espias["alerta"].llamadas == 0
    assert espias["proyector"].llamadas == 1   # el proyector sigue activo


def test_proyector_desactivado_no_se_invoca(motor, db, espias, config):
    config.establecer("alertas.proyector", False)
    motor.procesar(frame_estatico())
    for x in (300, 305, 310, 315):
        motor.procesar(frame_con_blob(x=x, y=100))

    assert db.contar_eventos() == 1
    assert espias["proyector"].llamadas == 0


def test_evidencia_se_guarda_en_disco(motor, db, config, tmp_path):
    config.establecer("alertas.evidencia", True)
    motor.procesar(frame_estatico())
    for x in (300, 305, 310, 315):
        motor.procesar(frame_con_blob(x=x, y=100))

    evento = db.listar_eventos(tipo="persona")[0]
    assert evento["captura"]
    capturas = list((tmp_path / "capturas").glob("persona_*.jpg"))
    assert len(capturas) == 1


def test_modos_de_vista_renderizan_correctamente(motor):
    motor.procesar(frame_estatico())
    for modo in range(3):
        motor.modo_vista = modo
        salida, _res = motor.procesar(frame_con_blob(x=300, y=100))
        assert salida.shape == (480, 640, 3)
        assert salida.dtype == np.uint8


def test_estado_del_motor(motor):
    motor.procesar(frame_estatico())
    estado = motor.estado()

    for clave in (
        "activo", "camara", "fps", "latencia_ms", "metodo", "modo_vista",
        "hay_movimiento", "hay_persona", "personas", "confianza",
        "movimiento_pct", "frames_procesados", "eventos_hoy", "zona", "hora",
    ):
        assert clave in estado
    assert estado["metodo"] == "abs"
    assert estado["frames_procesados"] == 1
    assert estado["movimiento_pct"] == 0.0

    # Con movimiento en escena el porcentaje de la zona sube
    motor.procesar(frame_con_blob(x=300, y=100))
    assert motor.estado()["movimiento_pct"] > 0


def test_frame_sin_senal_genera_jpeg(motor):
    frame = motor.frame_sin_senal()
    assert frame.shape == (480, 640, 3)
    assert motor.ultimo_jpeg is not None
    assert motor.ultimo_jpeg[:2] == b"\xff\xd8"   # cabecera JPEG


def test_captura_de_muestra_fondo(motor, db, tmp_path):
    motor.procesar(frame_estatico())
    motor.procesar(frame_con_blob(x=300, y=100))

    muestra = motor.capturar_muestra("fondo")
    assert muestra["etiqueta"] == "fondo"
    assert db.conteo_muestras()["fondo"] == 1
    assert (tmp_path / "dataset" / "fondo").exists()


def test_captura_de_muestra_persona_requiere_deteccion(motor, db, espias):
    motor.clasificador.respuesta = False
    motor.procesar(frame_estatico())
    motor.procesar(frame_con_blob(x=300, y=100))
    with pytest.raises(RuntimeError, match="persona"):
        motor.capturar_muestra("persona")

    # Con la IA activa sí captura el recorte de la persona
    motor.clasificador.respuesta = True
    motor.procesar(frame_con_blob(x=305, y=100))
    motor.procesar(frame_con_blob(x=310, y=100))
    muestra = motor.capturar_muestra("persona")
    assert muestra["etiqueta"] == "persona"
    assert db.conteo_muestras()["persona"] == 1


def test_etiqueta_invalida_en_muestra(motor, db):
    motor.procesar(frame_estatico())
    with pytest.raises(ValueError):
        motor.capturar_muestra("perro")


def test_muestras_y_evidencias_en_ruta_unicode(config, db, espias, tmp_path):
    """Regresión: carpeta con acento («Detección»); cv2.imwrite nativo falla."""
    carpeta = tmp_path / "Detección de movimiento" / "capturas"
    motor = MotorDeteccion(
        config=config,
        db=db,
        clasificador=ClasificadorFalso(),
        carpeta_evidencia=carpeta,
        proyector_fn=espias["proyector"],
        alerta_fn=espias["alerta"],
    )
    try:
        motor.procesar(frame_estatico())
        motor.procesar(frame_con_blob(x=300, y=100))

        # Evidencia del evento: el archivo debe existir y ser legible
        ruta_evidencia = motor.guardar_evidencia(frame_estatico())
        assert ruta_evidencia
        assert Path(ruta_evidencia).is_file()

        # Muestra del dataset: guardada y registrada en la base de datos
        muestra = motor.capturar_muestra("fondo")
        assert Path(muestra["ruta"]).is_file()
        assert db.conteo_muestras()["fondo"] == 1
    finally:
        motor.cerrar_camara()


def test_recoleccion_automatica_de_muestras(motor, db, config, tmp_path):
    """La IA recolecta muestras de persona automáticamente al confirmar."""
    config.establecer("ia.auto_persona", True)
    config.establecer("ia.cooldown_muestra", 0)
    motor.procesar(frame_estatico())
    for x in (300, 305, 310, 315):
        motor.procesar(frame_con_blob(x=x, y=100))

    assert db.conteo_muestras()["persona"] >= 1
    assert list((tmp_path / "dataset" / "persona").glob("*.jpg"))


def test_sincronizacion_de_configuracion_en_caliente(motor, config):
    """Cambiar sensibilidad/método desde la API afecta al motor en vivo."""
    motor.procesar(frame_estatico())
    config.establecer("deteccion.sensibilidad", 60)
    motor.procesar(frame_estatico())
    assert motor.sustraccion.sensibilidad == 60

    config.establecer("deteccion.umbral_confianza", 0.85)
    motor.procesar(frame_estatico())
    assert motor.clasificador.umbral == pytest.approx(0.85)


def test_modo_basico_sin_confirmacion_humana(config, db, espias, tmp_path):
    """detector_movimiento.py: cualquier movimiento registra evento."""
    config.establecer("deteccion.solo_personas", False)
    motor = MotorDeteccion(
        config=config,
        db=db,
        carpeta_evidencia=tmp_path / "capturas",
        proyector_fn=espias["proyector"],
        alerta_fn=espias["alerta"],
    )
    try:
        motor.procesar(frame_estatico())
        for x in (300, 305, 310, 315):
            _s, resumen = motor.procesar(frame_con_blob(x=x, y=100))

        assert resumen["confirmada"] is True
        assert db.contar_eventos(tipo="movimiento", estado="confirmado") == 1
        assert espias["proyector"].llamadas == 1
    finally:
        motor.cerrar_camara()


def test_trackbar_sensibilidad_se_adapta_al_metodo(motor, config):
    """El trackbar controla el parámetro real de cada método.

    Antes escribía siempre `deteccion.sensibilidad`, que solo usa `abs`:
    con mog2/knn (los métodos por defecto) el control no hacía nada.
    """
    motor._aplicar_trackbar_sensibilidad(60, "abs")
    assert config.obtener("deteccion.sensibilidad") == 60

    motor._aplicar_trackbar_sensibilidad(55, "mog2")
    assert config.obtener("deteccion.var_threshold") == 55

    motor._aplicar_trackbar_sensibilidad(40, "knn")
    assert config.obtener("deteccion.dist_threshold") == 400

    # La posición del trackbar se deriva del parámetro activo (inversa)
    assert motor._posicion_trackbar_sensibilidad("abs") == 60
    assert motor._posicion_trackbar_sensibilidad("mog2") == 55
    assert motor._posicion_trackbar_sensibilidad("knn") == 40


def test_efectos_asincronos_se_drenan(motor, db, config):
    """Con el bucle activo los efectos se encolan y se drenan sin pérdidas."""
    motor._eventos.asincrono = True
    motor.procesar(frame_estatico())
    for x in (300, 305, 310, 315):
        motor.procesar(frame_con_blob(x=x, y=100))

    assert motor._eventos.drenar(timeout=5.0) is True
    assert db.contar_eventos(tipo="persona", estado="confirmado") == 1
    assert motor._eventos.ultimo_evento is not None
    assert motor._eventos.eventos_registrados == 1
    motor._eventos.detener()
