"""
=============================================================================
AEGIS VISION — Proyector (compatibilidad)
=============================================================================
Este archivo se mantiene por compatibilidad con versiones anteriores del
proyecto. La implementación real vive en ``aegis/proyector.py`` y se
configura desde ``datos/config.json`` (página Configuración de la interfaz).

Uso directo::

    import proyector
    proyector.proyectar_imagen()          # proyecta en el monitor configurado
    proyector.esta_proyectando()          # ¿hay proyección en curso?
    proyector.obtener_monitores()         # lista de monitores detectados
=============================================================================
"""

from aegis.proyector import (  # noqa: F401
    NOMBRE_VENTANA,
    PROYECTOR_DURACION,
    PROYECTOR_IMAGEN,
    PROYECTOR_MONITOR,
    PROYECTOR_PANTALLA_COMPLETA,
    cancelar_proyeccion,
    crear_imagen_alerta,
    estado,
    esta_proyectando,
    obtener_monitores,
    proyectar_imagen,
)

if __name__ == "__main__":
    import time

    print("=" * 60)
    print("TEST DEL MÓDULO DE PROYECTOR (compatibilidad)")
    print("=" * 60)
    monitores = obtener_monitores()
    print(f"Monitores detectados: {len(monitores)}")
    for m in monitores:
        etiqueta = " principal" if m["principal"] else ""
        print(f"  #{m['indice']} {m['ancho']}x{m['alto']} @({m['x']},{m['y']}){etiqueta}")
    print("Iniciando proyección de 5 segundos (q/ESC para cancelar)...")
    proyectar_imagen(duracion=5)
    while esta_proyectando():
        time.sleep(0.25)
    print("Test finalizado.")
