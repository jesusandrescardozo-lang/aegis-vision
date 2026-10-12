"""
=============================================================================
AEGIS VISION — Detector básico de movimiento (punto de acceso compatible)
=============================================================================
Modo SUSTRACCIÓN BÁSICA (``abs``): registra cualquier movimiento detectado
mediante la resta de fotogramas con imagen de referencia adaptativa, tal y
como se describe en la documentación técnica del proyecto.

Este script es ahora un delgado sobre el motor unificado del paquete
``aegis`` (misma base de datos, mismas evidencias, mismo proyector).

Si quieres el sistema completo con interfaz web y confirmación de personas
por IA, ejecuta::

    python main.py

Controles de la ventana:
  'q' -> Salir            'm' -> Cambiar modo de visualización
  'r' -> Recalibrar fondo  's' -> Captura manual de evidencia
  'c' -> Alertas sonoras   'p' -> Probar proyector
=============================================================================
"""

from aegis import rutas
from aegis.base_datos import crear_base_datos
from aegis.configuracion import Configuracion
from aegis.motor import MotorDeteccion


def main() -> int:
    rutas.preparar_arbol()

    # La configuración se carga pero NO se persiste: los presets de este
    # script son transitorios y no alteran los ajustes de main.py.
    config = Configuracion()
    config.establecer("deteccion.metodo_sustraccion", "abs")
    config.establecer("deteccion.solo_personas", False)

    print("=" * 70)
    print("   👁️ AEGIS VISION — DETECTOR BÁSICO DE MOVIMIENTO (ABS)")
    print("=" * 70)

    db = crear_base_datos()
    motor = MotorDeteccion(config, db)
    try:
        motor.bucle(mostrar_gui=True)
    finally:
        motor.cerrar_camara()
        db.cerrar()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
