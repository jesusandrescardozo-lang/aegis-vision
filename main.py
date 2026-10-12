#!/usr/bin/env python3
"""
=============================================================================
AEGIS VISION — Punto de entrada del sistema
=============================================================================
Arranca el motor de detección del pasillo junto con el servidor local de la
interfaz web (API REST + stream de video).

Uso::

    python main.py                     # sistema completo (motor + interfaz web)
    python main.py --gui               # sistema completo + ventana de OpenCV
    python main.py --sin-servidor      # solo la ventana de OpenCV
    python main.py --entrenar          # entrena la IA con la base de datos y sale
    python main.py --camara 1          # cambia el índice de la cámara USB
    python main.py --rtsp rtsp://...   # usa una cámara IP (RTSP)
    python main.py --metodo knn        # método de sustracción: abs | mog2 | knn
    python main.py --puerto 8080       # cambia el puerto del servidor web
    python main.py --db-url postgresql://...  # usa Neon/PostgreSQL

Una vez arrancado, abre en el navegador:  http://127.0.0.1:5000
=============================================================================
"""

from __future__ import annotations

import argparse
import sys
import threading
import time

from aegis import __version__, rutas
from aegis.ajustes import Settings, init_settings, get_settings
from aegis.base_datos import crear_base_datos, BaseDatosProtocol
from aegis.configuracion import Configuracion
from aegis.entrenamiento import ErrorEntrenamiento, entrenar_modelo
from aegis.log import configurar_logging, get_logger
from aegis.motor import MotorDeteccion

log = get_logger(__name__)


def _argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="main.py",
        description="AEGIS VISION — Sistema de detección de movimiento humano "
                    "del pasillo (ascensor → puerta de la oficina).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--gui", action="store_true",
                        help="abre la ventana de OpenCV con controles y trackbars")
    parser.add_argument("--sin-servidor", action="store_true",
                        help="no arranca el servidor web local")
    parser.add_argument("--entrenar", action="store_true",
                        help="entrena la IA con las muestras de la base de datos y sale")
    parser.add_argument("--camara", type=int, default=None, metavar="N",
                        help="índice de la cámara USB")
    parser.add_argument("--rtsp", type=str, default=None, metavar="URL",
                        help="URL RTSP/HTTP de una cámara IP")
    parser.add_argument("--archivo", type=str, default=None, metavar="RUTA",
                        help="ruta de un vídeo para pruebas sin cámara")
    parser.add_argument("--metodo", choices=("abs", "mog2", "knn"), default=None,
                        help="método de sustracción de fondo")
    parser.add_argument("--puerto", type=int, default=None,
                        help="puerto del servidor web local")
    parser.add_argument("--sin-proyector", action="store_true",
                        help="deshabilita la activación del proyector")
    parser.add_argument("--db-url", type=str, default=None, metavar="URL",
                        help="connection string PostgreSQL/Neon (sobrescribe AEGIS_DATABASE_URL)")
    parser.add_argument("--forzar-sqlite", action="store_true",
                        help="fuerza uso de SQLite local ignorando DATABASE_URL")
    parser.add_argument("--log-json", action="store_true",
                        help="salida de logs en JSON (para producción/ELK)")
    parser.add_argument("--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"),
                        default=None, help="nivel de logging")
    parser.add_argument("--version", action="version",
                        version=f"Aegis Vision {__version__}")
    return parser.parse_args(argv)


def _aplicar_argumentos(config: Configuracion, args: argparse.Namespace) -> None:
    """Traslada los argumentos de línea de comandos a la configuración."""
    if args.camara is not None:
        config.establecer("camara.tipo", "usb")
        config.establecer("camara.indice", args.camara)
    if args.rtsp:
        config.establecer("camara.tipo", "ip")
        config.establecer("camara.url", args.rtsp)
    if args.archivo:
        config.establecer("camara.tipo", "archivo")
        config.establecer("camara.url", args.archivo)
    if args.metodo:
        config.establecer("deteccion.metodo_sustraccion", args.metodo)
    if args.puerto:
        config.establecer("servidor.puerto", args.puerto)
    if args.sin_proyector:
        config.establecer("alertas.proyector", False)


def _imprimir_banner(config: Configuracion, db: BaseDatosProtocol) -> None:
    print("=" * 70)
    print(f"  👁️  AEGIS VISION {__version__} — MOTOR DE DETECCIÓN (OpenCV)")
    print("=" * 70)
    print(f"  🎥 Sustracción  : {config.obtener('deteccion.metodo_sustraccion')}")
    print(
        f"  🧠 Modo IA      : {config.obtener('deteccion.modo_ia')}"
        f" (solo personas: {'sí' if config.obtener('deteccion.solo_personas') else 'no'})"
    )
    print(f"  📋 Zona         : {config.obtener('zona.nombre')}")
    # Mostrar tipo de BD (propiedad del propio driver, no atributos privados)
    tipo_db = str(getattr(db, "tipo", "sqlite"))
    db_type = "PostgreSQL/Neon" if tipo_db == "postgresql" else "SQLite"
    print(f"  📀 Base de datos: {db_type}")
    print("-" * 70)


def _arrancar_servidor(config: Configuracion, motor: MotorDeteccion) -> None:
    """Lanza el servidor Flask (interfaz web + API) en un hilo demonio."""
    from aegis.servidor import crear_app

    app = crear_app(motor)
    host = str(config.obtener("servidor.host", "127.0.0.1"))
    puerto = int(config.obtener("servidor.puerto", 5000))

    def _correr():
        app.run(host=host, port=puerto, threaded=True, use_reloader=False)

    threading.Thread(
        target=_correr, daemon=True, name="aegis-servidor"
    ).start()
    time.sleep(0.7)
    print("=" * 70)
    print(f"  🌐 INTERFAZ WEB : http://{host}:{puerto}")
    print(f"  📡 API REST     : http://{host}:{puerto}/api/salud")
    print("=" * 70)
    log.info("servidor_web_iniciado", host=host, puerto=puerto)


def _entrenar_ia(db: BaseDatosProtocol) -> int:
    """Entrena el modelo propio y muestra el resultado en consola."""
    print("=" * 70)
    print("  🧠 ENTRENAMIENTO DE LA IA — AEGIS VISION")
    print("=" * 70)
    conteo = db.conteo_muestras()
    print(f"  Muestras persona: {conteo['persona']} | fondo: {conteo['fondo']}")
    print("-" * 70)
    try:
        resultado = entrenar_modelo(db, rutas.MODELO_SVM, rutas.MODELO_SVM_META)
    except ErrorEntrenamiento as exc:
        print(f"  ✗ ERROR: {exc}")
        log.error("entrenamiento_error", error=str(exc))
        return 1
    finally:
        db.cerrar()

    print(f"  ✓ Modelo guardado : {resultado['ruta_modelo']}")
    print(f"  ✓ Precisión (test): {resultado['precision']:.1%}")
    print(f"  ✓ Precisión total : {resultado['precision_total']:.1%}")
    print(
        f"  ✓ Muestras        : {resultado['n_total']} "
        f"({resultado['n_persona']} persona / {resultado['n_fondo']} fondo)"
    )
    if resultado.get("advertencia"):
        print(f"  ⚠ {resultado['advertencia']}")
        log.warning("entrenamiento_advertencia", advertencia=resultado["advertencia"])
    print("=" * 70)
    log.info("entrenamiento_completado", **{k: v for k, v in resultado.items() if k != "advertencia"})
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _argumentos(argv)
    rutas.preparar_arbol()

    # --- Inicializar settings (Pydantic) ---
    # Prioridad: CLI args > env vars (.env) > defaults
    settings_kwargs = {}
    if args.db_url:
        settings_kwargs["database_url"] = args.db_url
    if args.forzar_sqlite:
        settings_kwargs["database_url"] = None
    if args.log_json:
        settings_kwargs["log_json"] = True
    if args.log_level:
        settings_kwargs["log_level"] = args.log_level

    init_settings(**settings_kwargs)
    settings = get_settings()

    # --- Configurar logging estructurado ---
    configurar_logging(json_mode=settings.log_json, level=settings.log_level)

    log.info("aegis_iniciando", version=__version__, args=vars(args))

    # --- Configuración del sistema ---
    config = Configuracion()
    _aplicar_argumentos(config, args)
    try:
        config.guardar()
    except ValueError as exc:
        # p. ej. --puerto fuera de rango o config.json con valores inválidos
        print(f"[ERROR] {exc}")
        log.error("configuracion_invalida", error=str(exc))
        return 2

    # --- Base de datos (dual SQLite/PostgreSQL) ---
    db = crear_base_datos(
        database_url=settings.database_url,
        pool_size=settings.database_pool_size,
        forzar_sqlite=args.forzar_sqlite,
    )

    if args.entrenar:
        return _entrenar_ia(db)

    # --- Motor de detección ---
    motor = MotorDeteccion(config, db)
    _imprimir_banner(config, db)

    con_servidor = not args.sin_servidor
    hilo_motor: threading.Thread | None = None
    try:
        if con_servidor:
            _arrancar_servidor(config, motor)

        if args.gui:
            # La ventana de OpenCV requiere el hilo principal
            try:
                motor.bucle(mostrar_gui=True)
            except RuntimeError as e:
                if "GUI no disponible" in str(e):
                    log.error("gui_no_disponible", error=str(e))
                    print(f"\n[ERROR] {e}")
                    print("[INFO] Cambiando a modo servidor (sin GUI)...")
                    motor.bucle(mostrar_gui=False)
                else:
                    raise
        else:
            motor.abrir_camara()
            hilo_motor = threading.Thread(
                target=motor.bucle,
                kwargs={"mostrar_gui": False},
                daemon=True,
                name="aegis-motor",
            )
            hilo_motor.start()
            log.info("motor_segundo_plano", mensaje="Pulsa Ctrl+C para detener.")
            while hilo_motor.is_alive():
                time.sleep(0.5)
    except KeyboardInterrupt:
        log.info("interrupcion_recibida_deteniendo")
    finally:
        motor.detener()
        if hilo_motor is not None:
            # Esperar a que el bucle termine ANTES de cerrar la BD y la
            # cámara: si no, se cerraban en medio de un fotograma.
            hilo_motor.join(timeout=5.0)
        motor.cerrar_camara()
        db.cerrar()
        log.info("sistema_detenido")
    return 0


if __name__ == "__main__":
    sys.exit(main())