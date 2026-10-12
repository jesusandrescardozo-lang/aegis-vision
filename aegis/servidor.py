"""
=============================================================================
AEGIS VISION — Servidor local (API REST + Interfaz Web + Stream MJPEG)
=============================================================================
Expone el motor de detección a la interfaz web:

- Archivos estáticos de la interfaz (index.html, analiticas, eventos...).
- ``GET  /api/salud``              comprobación de vida del servicio
- ``GET  /api/estado``             estado en vivo del motor + proyector + IA
- ``GET  /api/eventos``            eventos de la base de datos (con filtros)
- ``GET  /api/eventos/<id>``       un evento concreto
- ``GET  /api/eventos/<id>/captura`` imagen de evidencia del evento
- ``DELETE /api/eventos``          limpia el historial
- ``GET  /api/estadisticas``       métricas para la página de analíticas
- ``GET/PUT /api/configuracion``   lectura/escritura de la configuración
- ``GET  /api/proyector/estado``   estado del dispositivo 2
- ``GET  /api/proyector/monitores``monitores detectados
- ``POST /api/proyector/probar``   proyección manual de prueba
- ``GET  /api/ia/estado``          muestras, modelo y precisión de la IA
- ``POST /api/ia/entrenar``        entrena el modelo propio con la base de datos
- ``POST /api/ia/muestra``         captura una muestra (persona | fondo)
- ``DELETE /api/ia/muestras``      vacía el dataset registrado
- ``GET  /video_feed``             stream MJPEG del motor (con HUD)
=============================================================================
"""

from __future__ import annotations

import hmac
import time
from typing import Any

from flask import Flask, Response, jsonify, request, send_file

from . import __version__, rutas
from .ajustes import get_settings
from .base_datos import BaseDatosProtocol
from .entrenamiento import ErrorEntrenamiento, entrenar_modelo, estado_entrenamiento
from .log import get_logger

log = get_logger(__name__)

# Extensiones que nunca se sirven como estáticos (protección básica)
_ARCHIVOS_BLOQUEADOS = (
    ".py", ".pyc", ".db", ".docx", ".md", ".txt", ".log", ".sqlite",
)


def _json_error(mensaje: str, codigo: int) -> Response:
    return jsonify({"ok": False, "error": mensaje}), codigo


def crear_app(motor, db: BaseDatosProtocol | None = None) -> Flask:
    """
    Construye la aplicación Flask.

    Args:
        motor: instancia de :class:`~aegis.motor.MotorDeteccion`.
        db: base de datos (por defecto la del propio motor).
    """
    db = db or motor.db
    config = motor.config

    app = Flask(
        __name__,
        static_folder=str(rutas.RAIZ),
        static_url_path="",
    )
    app.json.ensure_ascii = False

    # -------------------------------------------------------------------------
    # Protección de archivos sensibles + autenticación opcional de la API
    # -------------------------------------------------------------------------
    @app.before_request
    def _proteger_archivos():
        ruta = request.path
        if ruta.startswith("/datos/"):
            return _json_error("Acceso denegado", 403)
        if ruta.lower().endswith(_ARCHIVOS_BLOQUEADOS):
            return _json_error("Acceso denegado", 403)

        # Si se define AEGIS_API_KEY, la API y el stream exigen la clave
        # (cabecera X-API-Key, Authorization: Bearer o ?api_key= en el stream).
        clave = get_settings().api_key
        if clave and (ruta.startswith("/api/") or ruta == "/video_feed"):
            enviada = (
                request.headers.get("X-API-Key")
                or request.headers.get("Authorization", "").removeprefix("Bearer ")
                or request.args.get("api_key")
                or ""
            )
            if not hmac.compare_digest(str(enviada), str(clave)):
                return _json_error("API key no válida", 401)
        return None

    # -------------------------------------------------------------------------
    # Interfaz web
    # -------------------------------------------------------------------------
    @app.get("/")
    def indice():
        return app.send_static_file("index.html")

    @app.errorhandler(404)
    def _no_encontrado(_error):
        if request.path.startswith("/api/"):
            return _json_error("Recurso no encontrado", 404)
        return app.send_static_file("index.html")

    # -------------------------------------------------------------------------
    # Salud y estado
    # -------------------------------------------------------------------------
    @app.get("/api/salud")
    def salud():
        # Healthcheck extendido: incluye estado de cámara y DB
        estado_motor = motor.estado()
        camara_ok = estado_motor.get("camara", {}).get("abierta", False)
        return jsonify({
            "ok": True,
            "servicio": "aegis-vision",
            "version": __version__,
            "camara": "ok" if camara_ok else "sin_senal",
            "base_datos": "ok",  # si falla, la excepción se propaga
        })

    @app.get("/api/estado")
    def estado():
        datos = motor.estado()
        try:
            from . import proyector as modulo_proyector

            datos["proyector"] = {
                "proyectando": modulo_proyector.esta_proyectando(),
                "monitores": len(modulo_proyector.obtener_monitores()),
            }
        except Exception as e:
            log.warning("proyector_estado_error", error=str(e))
            datos["proyector"] = {"proyectando": False, "monitores": 0}
        datos["ia"] = {
            "modelo_cargado": motor.clasificador.modelo_cargado,
            "precision": motor.clasificador.precision_modelo,
            "modo": motor.clasificador.modo,
        }
        return jsonify(datos)

    # -------------------------------------------------------------------------
    # Eventos
    # -------------------------------------------------------------------------
    @app.get("/api/eventos")
    def listar_eventos():
        try:
            limite = min(1000, max(1, int(request.args.get("limite", 100))))
            desplazamiento = max(0, int(request.args.get("desplazamiento", 0)))
        except ValueError:
            return _json_error("Parámetros numéricos no válidos", 400)

        filtros = {
            "tipo": request.args.get("tipo") or None,
            "estado": request.args.get("estado") or None,
            "desde": request.args.get("desde") or None,
            "hasta": request.args.get("hasta") or None,
        }
        if filtros["tipo"] and filtros["tipo"] not in ("persona", "movimiento"):
            return _json_error("Tipo no válido", 400)

        eventos = db.listar_eventos(
            limite=limite,
            desplazamiento=desplazamiento,
            **filtros,
        )
        total = db.contar_eventos(**filtros)
        return jsonify({"ok": True, "total": total, "eventos": eventos})

    @app.get("/api/eventos/<int:id_evento>")
    def obtener_evento(id_evento: int):
        evento = db.obtener_evento(id_evento)
        if evento is None:
            return _json_error("Evento no encontrado", 404)
        return jsonify({"ok": True, "evento": evento})

    @app.get("/api/eventos/<int:id_evento>/captura")
    def captura_evento(id_evento: int):
        """Sirve la imagen de evidencia de un evento (siempre desde
        ``datos/capturas``: cualquier otra ruta se rechaza)."""
        from pathlib import Path

        evento = db.obtener_evento(id_evento)
        if evento is None:
            return _json_error("Evento no encontrado", 404)

        ruta_txt = str(evento.get("captura") or "").strip()
        if not ruta_txt:
            return _json_error("Este evento no tiene evidencia gráfica", 404)

        ruta = Path(ruta_txt)
        if not ruta.is_absolute():
            ruta = rutas.RAIZ / ruta
        try:
            ruta = ruta.resolve()
            # Solo se sirven archivos de la carpeta de evidencias del motor
            ruta.relative_to(Path(motor.carpeta_evidencia).resolve())
        except (ValueError, OSError):
            return _json_error("Acceso denegado", 403)

        if not ruta.is_file():
            return _json_error("La evidencia ya no está disponible", 404)
        return send_file(ruta, mimetype="image/jpeg", max_age=0)

    @app.delete("/api/eventos")
    def limpiar_eventos():
        borrados = db.limpiar_eventos()
        log.info("eventos_limpiados", borrados=borrados)
        return jsonify({"ok": True, "borrados": borrados})

    # -------------------------------------------------------------------------
    # Estadísticas
    # -------------------------------------------------------------------------
    @app.get("/api/estadisticas")
    def estadisticas():
        try:
            dias = min(90, max(1, int(request.args.get("dias", 7))))
        except ValueError:
            return _json_error("Parámetro 'dias' no válido", 400)
        return jsonify({"ok": True, **db.estadisticas(dias=dias)})

    # -------------------------------------------------------------------------
    # Configuración
    # -------------------------------------------------------------------------
    @app.get("/api/configuracion")
    def obtener_configuracion():
        return jsonify({"ok": True, "configuracion": config.como_dict()})

    @app.put("/api/configuracion")
    def guardar_configuracion():
        cuerpo = request.get_json(silent=True)
        if not isinstance(cuerpo, dict):
            return _json_error("Se esperaba un objeto JSON", 400)
        try:
            config.actualizar(cuerpo)
            config.guardar()
            log.info("configuracion_actualizada", claves=list(cuerpo.keys()))
        except (ValueError, OSError) as exc:
            log.error("configuracion_guardar_error", error=str(exc))
            return _json_error(str(exc), 400)
        return jsonify({"ok": True, "configuracion": config.como_dict()})

    @app.post("/api/configuracion/restablecer")
    def restablecer_configuracion():
        config.restablecer()
        log.info("configuracion_restablecida")
        return jsonify({"ok": True, "configuracion": config.como_dict()})

    # -------------------------------------------------------------------------
    # Proyector (dispositivo 2)
    # -------------------------------------------------------------------------
    @app.get("/api/proyector/estado")
    def estado_proyector():
        from . import proyector as modulo_proyector
        return jsonify({"ok": True, **modulo_proyector.estado()})

    @app.get("/api/proyector/monitores")
    def monitores():
        from . import proyector as modulo_proyector
        return jsonify({"ok": True, "monitores": modulo_proyector.obtener_monitores()})

    @app.post("/api/proyector/probar")
    def probar_proyector():
        iniciado = motor.probar_proyector()
        if not iniciado:
            return _json_error("Ya hay una proyección en curso", 409)
        log.info("proyector_probar_manual")
        return jsonify({"ok": True, "proyectando": True})

    # -------------------------------------------------------------------------
    # IA (entrenamiento con la base de datos)
    # -------------------------------------------------------------------------
    @app.get("/api/ia/estado")
    def estado_ia():
        datos = estado_entrenamiento(db, rutas.MODELO_SVM_META)
        datos["clasificador"] = motor.clasificador.info()
        datos["configuracion"] = {
            "auto_persona": config.obtener("ia.auto_persona", True),
            "auto_fondo": config.obtener("ia.auto_fondo", False),
            "max_muestras": config.obtener("ia.max_muestras", 500),
        }
        return jsonify({"ok": True, "ia": datos})

    @app.post("/api/ia/entrenar")
    def entrenar():
        try:
            resultado = entrenar_modelo(db, rutas.MODELO_SVM, rutas.MODELO_SVM_META)
        except ErrorEntrenamiento as exc:
            log.warning("entrenamiento_fallido", error=str(exc))
            return _json_error(str(exc), 400)
        recargado = motor.clasificador.cargar_modelo()
        resultado["modelo_recargado"] = recargado
        resultado["clasificador"] = motor.clasificador.info()
        log.info("entrenamiento_completado", precision=resultado.get("precision"))
        return jsonify({"ok": True, "entrenamiento": resultado})

    @app.post("/api/ia/muestra")
    def capturar_muestra():
        cuerpo = request.get_json(silent=True) or {}
        etiqueta = cuerpo.get("etiqueta")
        if etiqueta not in ("persona", "fondo"):
            return _json_error("La etiqueta debe ser 'persona' o 'fondo'", 400)
        try:
            muestra = motor.capturar_muestra(etiqueta, fuente="api")
        except (RuntimeError, OSError, ValueError) as exc:
            log.warning("captura_muestra_fallida", etiqueta=etiqueta, error=str(exc))
            return _json_error(str(exc), 400)
        log.info("muestra_capturada_api", etiqueta=etiqueta)
        return jsonify({"ok": True, "muestra": muestra,
                        "conteo": db.conteo_muestras()}), 201

    @app.delete("/api/ia/muestras")
    def eliminar_muestras():
        etiqueta = request.args.get("etiqueta") or None
        borradas = db.eliminar_muestras(etiqueta)
        log.info("muestras_eliminadas", etiqueta=etiqueta, borradas=borradas)
        return jsonify({"ok": True, "borradas": borradas,
                        "conteo": db.conteo_muestras()})

    # -------------------------------------------------------------------------
    # Stream de video (MJPEG)
    # -------------------------------------------------------------------------
    @app.get("/video_feed")
    def video_feed() -> Response:
        def generador():
            """Sirve JPEGs hasta que el cliente se desconecte o el motor
            pare (antes se reenviaba el último fotograma para siempre)."""
            if motor.ultimo_jpeg is None:
                motor.frame_sin_senal()
            frames_inactivo = 0
            while True:
                if motor.activo:
                    frames_inactivo = 0
                else:
                    frames_inactivo += 1
                    if frames_inactivo > 125:   # ~5 s sin motor activo
                        break
                frame = motor.ultimo_jpeg
                if not frame:
                    frame = motor.frame_sin_senal()
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
                )
                time.sleep(0.04)

        return Response(
            generador(),
            mimetype="multipart/x-mixed-replace; boundary=frame",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    return app