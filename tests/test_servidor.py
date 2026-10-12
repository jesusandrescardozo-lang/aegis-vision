"""Pruebas de la API REST del servidor Flask."""

from __future__ import annotations

import pytest

# Sin OpenCV (p. ej. DLL bloqueada por política) todo el módulo se omite:
pytest.importorskip("cv2", reason="OpenCV (cv2) no disponible en este entorno", exc_type=ImportError)

from aegis.servidor import crear_app

from conftest import frame_con_blob, frame_estatico


@pytest.fixture
def cliente(motor, db):
    app = crear_app(motor, db)
    app.config["TESTING"] = True
    with app.test_client() as cliente:
        yield cliente


def test_salud(cliente):
    respuesta = cliente.get("/api/salud")
    assert respuesta.status_code == 200
    datos = respuesta.get_json()
    assert datos["ok"] is True
    assert datos["servicio"] == "aegis-vision"


def test_indice_html(cliente):
    respuesta = cliente.get("/")
    assert respuesta.status_code == 200
    assert b"Aegis Vision" in respuesta.data


def test_proteccion_archivos_sensibles(cliente):
    assert cliente.get("/main.py").status_code == 403
    assert cliente.get("/datos/config.json").status_code == 403
    assert cliente.get("/aegis/motor.py").status_code == 403


def test_api_404_es_json(cliente):
    respuesta = cliente.get("/api/inexistente")
    assert respuesta.status_code == 404
    assert respuesta.get_json()["ok"] is False


def test_estado_del_motor(cliente, motor):
    motor.procesar(frame_estatico())
    datos = cliente.get("/api/estado").get_json()
    assert datos["ok"] if "ok" in datos else True
    assert "fps" in datos
    assert "metodo" in datos
    assert "proyector" in datos
    assert "ia" in datos
    assert datos["ia"]["modo"] == "hibrido"


def test_eventos_listado_y_borrado(cliente, db):
    db.registrar_evento("persona", confianza=0.9)
    db.registrar_evento("movimiento", estado="descartado", confianza=0.2)

    datos = cliente.get("/api/eventos?limite=10").get_json()
    assert datos["ok"] is True
    assert datos["total"] == 2
    assert len(datos["eventos"]) == 2

    filtrado = cliente.get("/api/eventos?tipo=persona").get_json()
    assert filtrado["total"] == 1

    assert cliente.get("/api/eventos?tipo=raro").status_code == 400
    assert cliente.get("/api/eventos?limite=abc").status_code == 400

    # Evento concreto
    id_evento = datos["eventos"][0]["id"]
    assert cliente.get(f"/api/eventos/{id_evento}").status_code == 200
    assert cliente.get("/api/eventos/999999").status_code == 404

    # Borrado total
    borrado = cliente.delete("/api/eventos").get_json()
    assert borrado["borrados"] == 2
    assert db.contar_eventos() == 0


def test_evidencia_del_evento(cliente, db, motor, tmp_path):
    # Evento sin captura → 404
    evento = db.registrar_evento("persona", confianza=0.9)
    assert cliente.get(f"/api/eventos/{evento['id']}/captura").status_code == 404

    carpeta = tmp_path / "capturas"
    carpeta.mkdir(parents=True, exist_ok=True)
    imagen = carpeta / "ev_001.jpg"
    imagen.write_bytes(b"\xff\xd8\xff\xe0prueba\xff\xd9")

    # Captura dentro de la carpeta de evidencias → 200 con la imagen
    id_ok = db.registrar_evento("persona", confianza=0.9,
                                captura=str(imagen))["id"]
    respuesta = cliente.get(f"/api/eventos/{id_ok}/captura")
    assert respuesta.status_code == 200
    assert respuesta.data.startswith(b"\xff\xd8")

    # Captura fuera de la carpeta permitida → 403 (no sirve archivos libres)
    fuera = tmp_path / "fuera.jpg"
    fuera.write_bytes(b"no")
    id_fuera = db.registrar_evento("persona", captura=str(fuera))["id"]
    assert cliente.get(f"/api/eventos/{id_fuera}/captura").status_code == 403

    # Evento inexistente → 404
    assert cliente.get("/api/eventos/999999/captura").status_code == 404


def test_estadisticas(cliente, db):
    db.registrar_evento("persona", confianza=0.9)
    datos = cliente.get("/api/estadisticas?dias=5").get_json()
    assert datos["ok"] is True
    assert datos["total"] == 1
    assert len(datos["por_hora"]) == 24
    assert len(datos["por_dia"]) == 5
    assert cliente.get("/api/estadisticas?dias=xx").status_code == 400


def test_configuracion_lectura_y_escritura(cliente, motor, tmp_path):
    actual = cliente.get("/api/configuracion").get_json()["configuracion"]
    assert actual["camara"]["tipo"] == "usb"

    respuesta = cliente.put(
        "/api/configuracion",
        json={"deteccion": {"sensibilidad": 42}, "camara": {"tipo": "ip"}},
    )
    assert respuesta.status_code == 200

    nueva = respuesta.get_json()["configuracion"]
    assert nueva["deteccion"]["sensibilidad"] == 42
    assert nueva["camara"]["tipo"] == "ip"
    # Fusión profunda: el resto de claves intactas
    assert nueva["deteccion"]["metodo_sustraccion"] == "abs"
    assert nueva["camara"]["indice"] == 0

    # Persistencia en disco
    assert (tmp_path / "config.json").exists()
    # El motor ve el cambio en caliente
    assert motor.config.obtener("deteccion.sensibilidad") == 42

    assert cliente.put("/api/configuracion", data="no-json",
                       content_type="text/plain").status_code == 400


def test_proyector_estado_y_prueba(cliente, espias):
    estado = cliente.get("/api/proyector/estado").get_json()
    assert estado["ok"] is True
    assert "monitores" in estado
    assert len(estado["monitores"]) >= 1

    prueba = cliente.post("/api/proyector/probar")
    assert prueba.status_code == 200
    assert espias["proyector"].llamadas == 1

    # Mientras hay una proyección en curso, una nueva solicitud → 409
    espias["proyector"].resultado = False
    assert cliente.post("/api/proyector/probar").status_code == 409
    assert espias["proyector"].llamadas == 2


def test_api_key_opcional_protege_la_api(cliente, monkeypatch):
    """Con AEGIS_API_KEY definida, la API exige la clave (antes: sin auth)."""
    from aegis import servidor as mod_servidor

    class _SettingsFalsos:
        api_key = "secreta-123"

    monkeypatch.setattr(mod_servidor, "get_settings", lambda: _SettingsFalsos())

    # Sin clave o con clave incorrecta → 401
    assert cliente.get("/api/estado").status_code == 401
    assert cliente.get("/api/estado",
                       headers={"X-API-Key": "mala"}).status_code == 401
    # Cabecera correcta → 200
    assert cliente.get("/api/estado",
                       headers={"X-API-Key": "secreta-123"}).status_code == 200
    # Authorization: Bearer también se acepta
    assert cliente.get("/api/salud", headers={
        "Authorization": "Bearer secreta-123"}).status_code == 200
    # Endpoints destructivos también protegidos
    assert cliente.delete("/api/eventos").status_code == 401
    # La interfaz web (raíz) no exige clave
    assert cliente.get("/").status_code == 200


def test_monitores(cliente):
    datos = cliente.get("/api/proyector/monitores").get_json()
    assert datos["ok"] is True
    assert len(datos["monitores"]) >= 1
    assert "principal" in datos["monitores"][0]


def test_ia_estado_sin_muestras(cliente):
    datos = cliente.get("/api/ia/estado").get_json()
    assert datos["ok"] is True
    ia = datos["ia"]
    assert ia["listo_para_entrenar"] is False
    assert ia["clasificador"]["hog_preentrenado"] is True


def test_ia_entrenar_sin_muestras_error(cliente):
    respuesta = cliente.post("/api/ia/entrenar")
    assert respuesta.status_code == 400
    assert "PERSONA" in respuesta.get_json()["error"]


def test_ia_muestra_validacion(cliente, motor, db):
    assert cliente.post("/api/ia/muestra", json={}).status_code == 400
    assert cliente.post("/api/ia/muestra",
                        json={"etiqueta": "perro"}).status_code == 400

    motor.procesar(frame_estatico())
    motor.procesar(frame_con_blob(x=300, y=100))

    respuesta = cliente.post("/api/ia/muestra", json={"etiqueta": "fondo"})
    assert respuesta.status_code == 201
    assert respuesta.get_json()["conteo"]["fondo"] == 1

    # Sin persona detectada → 400 con mensaje claro
    motor.clasificador.respuesta = False
    motor.procesar(frame_estatico())
    respuesta = cliente.post("/api/ia/muestra", json={"etiqueta": "persona"})
    assert respuesta.status_code == 400
    assert "persona" in respuesta.get_json()["error"].lower()

    # Vaciado del dataset
    vaciado = cliente.delete("/api/ia/muestras").get_json()
    assert vaciado["borradas"] == 1


def test_video_feed_mjpeg(cliente, motor):
    motor.procesar(frame_estatico())
    respuesta = cliente.get("/video_feed", buffered=False)
    assert respuesta.status_code == 200
    assert "multipart/x-mixed-replace" in respuesta.headers["Content-Type"]
