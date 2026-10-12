"""
=============================================================================
AEGIS VISION — Detector de movimiento con confirmación de persona
=============================================================================
Pipeline avanzado que combina:

1. Sustracción de fondo (MOG2/KNN/ABS configurable) para detectar movimiento
2. Filtro humano por geometría + HOG/SVM pre-entrenado + modelo propio (IA)
3. Confirmación temporal (N frames consecutivos) contra falsos positivos
4. Evidencia fotográfica + alerta sonora + proyección en el monitor 2

Elimina falsos positivos causados por mascotas, objetos, sombras o cambios
de iluminación: SOLO se registra movimiento humano.

Este script es ahora un delgado sobre el motor unificado del paquete
``aegis`` (misma base de datos, mismas evidencias, mismo proyector).

Si quieres el sistema completo con interfaz web, ejecuta::

    python main.py

Controles de la ventana:
  'q' -> Salir            'm' -> Cambiar modo de visualización
  'r' -> Recalibrar fondo  's' -> Captura manual de evidencia
  'c' -> Alertas sonoras   'p' -> Probar proyector
  'e' -> Capturar muestra IA (persona)
  'n' -> Capturar muestra IA (fondo)
=============================================================================
"""

from aegis import rutas
from aegis.base_datos import crear_base_datos
from aegis.configuracion import Configuracion
from aegis.motor import MotorDeteccion


def main() -> int:
    rutas.preparar_arbol()

    # Preset transitorio: confirmación humana activada.
    config = Configuracion()
    config.establecer("deteccion.solo_personas", True)

    print("=" * 70)
    print("   👁️ AEGIS VISION — DETECTOR DE PERSONAS CON PROYECTOR")
    print("=" * 70)

    db = crear_base_datos()
    motor = MotorDeteccion(config, db)
    print(f"[INFO] IA cargada — modelo propio: "
          f"{'sí' if motor.clasificador.modelo_cargado else 'no (entrena con main.py --entrenar)'}")
    try:
        motor.bucle(mostrar_gui=True)
    finally:
        motor.cerrar_camara()
        db.cerrar()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
