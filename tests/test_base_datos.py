"""Pruebas de la base de datos SQLite (eventos + muestras)."""

from __future__ import annotations

import pytest

from aegis.base_datos import BaseDatos


def test_registrar_y_obtener_evento(db: BaseDatos):
    evento = db.registrar_evento(
        "persona",
        estado="confirmado",
        confianza=0.87,
        personas=2,
        zona="Pasillo de acceso",
        descripcion="Persona detectada",
    )
    assert evento["id"] >= 1
    assert evento["tipo"] == "persona"
    assert evento["estado"] == "confirmado"
    assert evento["confianza"] == pytest.approx(0.87)
    assert evento["personas"] == 2

    recuperado = db.obtener_evento(evento["id"])
    assert recuperado is not None
    assert recuperado["descripcion"] == "Persona detectada"
    assert db.obtener_evento(9999) is None


def test_tipo_y_estado_invalidos(db: BaseDatos):
    with pytest.raises(ValueError):
        db.registrar_evento("alienigena")
    with pytest.raises(ValueError):
        db.registrar_evento("persona", estado="inventado")


def test_listar_con_filtros(db: BaseDatos):
    db.registrar_evento("persona", fecha="2026-01-10 09:00:00")
    db.registrar_evento("movimiento", estado="descartado", fecha="2026-01-11 10:00:00")
    db.registrar_evento("persona", fecha="2026-01-12 11:00:00")

    todos = db.listar_eventos()
    assert len(todos) == 3
    # Orden descendente: el más reciente primero
    assert todos[0]["fecha"] >= todos[-1]["fecha"]

    solo_personas = db.listar_eventos(tipo="persona")
    assert len(solo_personas) == 2

    descartados = db.listar_eventos(estado="descartado")
    assert len(descartados) == 1

    por_fecha = db.listar_eventos(desde="2026-01-11", hasta="2026-01-11")
    assert len(por_fecha) == 1

    paginado = db.listar_eventos(limite=1, desplazamiento=1)
    assert len(paginado) == 1


def test_contar_y_limpiar(db: BaseDatos):
    db.registrar_evento("persona")
    db.registrar_evento("persona")
    db.registrar_evento("movimiento", estado="descartado")

    assert db.contar_eventos() == 3
    assert db.contar_eventos(tipo="persona") == 2
    assert db.limpiar_eventos() == 3
    assert db.contar_eventos() == 0


def test_estadisticas(db: BaseDatos):
    from datetime import datetime

    hoy = datetime.now().strftime("%Y-%m-%d")
    db.registrar_evento("persona", confianza=0.9, fecha=f"{hoy} 09:00:00")
    db.registrar_evento("movimiento", estado="descartado", confianza=0.6,
                        fecha="2026-01-10 14:00:00")
    db.registrar_evento("movimiento", estado="descartado", confianza=0.1,
                        fecha="2026-01-11 15:00:00")

    stats = db.estadisticas(dias=3)
    assert stats["total"] == 3
    assert stats["personas"] == 1
    assert stats["movimientos"] == 2
    assert stats["objetos"] == 1           # movimiento con confianza >= 0.4
    assert stats["falsos_positivos"] == 1  # movimiento con confianza < 0.4
    assert len(stats["por_hora"]) == 24
    assert stats["por_hora"][9] == 1       # evento de las 09:00 de hoy

    # La ventana de días termina hoy y solo contiene el evento de hoy
    assert len(stats["por_dia"]) == 3
    assert stats["por_dia"][-1]["fecha"] == hoy
    assert stats["por_dia"][-1]["total"] == 1
    assert stats["ultima_actividad"] == f"{hoy} 09:00:00"


def test_muestras_crud(db: BaseDatos, tmp_path):
    ruta = str(tmp_path / "muestra.jpg")
    m = db.registrar_muestra("persona", ruta, ancho=120, alto=300)
    assert m["etiqueta"] == "persona"
    db.registrar_muestra("fondo", ruta)
    db.registrar_muestra("fondo", ruta)

    assert db.conteo_muestras() == {"persona": 1, "fondo": 2}
    assert len(db.listar_muestras(etiqueta="persona")) == 1
    assert len(db.listar_muestras()) == 3

    assert db.eliminar_muestras("fondo") == 2
    assert db.conteo_muestras()["fondo"] == 0
    assert db.eliminar_muestras() == 1

    with pytest.raises(ValueError):
        db.registrar_muestra("perro", ruta)


def test_concurrencia_basica(tmp_path):
    """La conexión es compartida por varios hilos sin romperse."""
    import threading

    bd = BaseDatos(str(tmp_path / "concurrencia.db"))
    errores: list[Exception] = []

    def _escribir(n):
        try:
            for i in range(25):
                bd.registrar_evento("persona", fecha=f"2026-02-0{(n % 9) + 1} 08:{i:02d}:00")
        except Exception as exc:  # pragma: no cover
            errores.append(exc)

    hilos = [threading.Thread(target=_escribir, args=(n,)) for n in range(4)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    assert not errores
    assert bd.contar_eventos() == 100
    bd.cerrar()


# ---------------------------------------------------------------------------
# Regresiones de la revisión de código
# ---------------------------------------------------------------------------
def test_propiedad_tipo_sin_atributos_privados(db: BaseDatos):
    """`tipo` expone el motor de BD real (antes se adivinaba por `_pool`)."""
    from aegis.base_datos import PSYCOPG_DISPONIBLE

    assert db.tipo == "sqlite"

    if not PSYCOPG_DISPONIBLE:
        pytest.skip("psycopg no disponible en este entorno; SQLite ya está cubierto")

    from aegis.base_datos import BaseDatosPostgres

    pg = BaseDatosPostgres("postgresql://usuario:clave@localhost/prueba")
    try:
        assert pg.tipo == "postgresql"
    finally:
        pg.cerrar()


def test_fechas_aceptan_str_y_datetime(db: BaseDatos):
    """Ambos tipos se respetan en SQLite (antes un datetime se descartaba)."""
    from datetime import datetime

    momento = datetime(2026, 3, 5, 12, 30, 0)
    evento = db.registrar_evento("persona", fecha=momento)
    assert evento["fecha"] == "2026-03-05 12:30:00"

    muestra = db.registrar_muestra("persona", "x.jpg", fecha=momento)
    assert muestra["fecha"] == "2026-03-05 12:30:00"

    # Y el formato str sigue funcionando (compatibilidad)
    evento2 = db.registrar_evento("persona", fecha="2026-03-06 08:00:00")
    assert evento2["fecha"] == "2026-03-06 08:00:00"
