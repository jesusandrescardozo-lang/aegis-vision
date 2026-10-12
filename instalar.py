#!/usr/bin/env python3
"""
=============================================================================
AEGIS VISION — Instalador del sistema
=============================================================================
Script único de instalación y verificación del entorno. Realiza, en orden:

  1. Comprueba la versión de Python (>= 3.10).
  2. Crea el árbol de carpetas del sistema (datos/, capturas/, dataset/...).
  3. Genera el archivo de parámetros globales ``parametros_globales.json``
     si no existe (parámetros del sistema + configuración semilla).
  4. Sembrado de ``datos/config.json`` a partir de los parámetros globales
     (solo si no existe; nunca pisa la configuración del usuario).
  5. Instala las dependencias de ``requirements.txt`` con pip.
  6. Verifica que el entorno importa correctamente (NumPy, OpenCV < 5,
     cv2.HOGDescriptor/cv2.ml, Flask, Pydantic, psycopg, structlog).
  7. Opcionalmente prueba la cámara y ejecuta la suite de pruebas.

Uso::

    py instalar.py                    instalación completa
    py instalar.py --sin-dependencias  no ejecuta pip (solo estructura y verificación)
    py instalar.py --comprobar         solo verifica el entorno (no escribe nada)
    py instalar.py --restablecer       regenera parametros_globales.json y
                                       datos/config.json con valores por defecto
    py instalar.py --camara            comprueba la cámara USB tras instalar
    py instalar.py --pruebas           ejecuta ``pytest`` al finalizar

Códigos de salida: 0 = correcto · 1 = error · 2 = verificación con avisos.
=============================================================================
"""

from __future__ import annotations

import argparse
import copy
import importlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

# La raíz del proyecto debe estar en el path para importar 'aegis'
# incluso si el script se lanza desde otro directorio.
RAIZ = Path(__file__).resolve().parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from aegis import __version__                     # noqa: E402  (ejecuta _segurar_consola)
from aegis import rutas                           # noqa: E402
from aegis.ajustes import ConfiguracionSistema    # noqa: E402
from aegis.configuracion import (                 # noqa: E402
    POR_DEFECTO,
    Configuracion,
    _fusionar_profundo,
)

RUTA_GLOBALES = RAIZ / "parametros_globales.json"
RUTA_REQUISITOS = RAIZ / "requirements.txt"
PYTHON_MINIMO = (3, 10)

# ---------------------------------------------------------------------------
# Salida por consola (compatible con consolas Windows cp1252)
# ---------------------------------------------------------------------------
_TINTAS = {"ok": "[OK]    ", "aviso": "[AVISO] ", "error": "[ERROR] "}


def _imprimir(tipo: str, mensaje: str) -> None:
    print(f"{_TINTAS[tipo]}{mensaje}")


# ---------------------------------------------------------------------------
# Parámetros globales del sistema (usa Pydantic para validación)
# ---------------------------------------------------------------------------
def generar_parametros_globales() -> dict[str, Any]:
    """Devuelve el contenido por defecto del archivo de parámetros globales."""
    return {
        "sistema": {
            "nombre": "Aegis Vision",
            "version": __version__,
            "idioma": "es",
            "nivel_registro": "INFO",
        },
        "configuracion": copy.deepcopy(POR_DEFECTO),
    }


def _tipos_compatibles(esperado: Any, actual: Any) -> bool:
    """True si el valor del usuario es usable donde se espera 'esperado'."""
    if isinstance(esperado, bool):
        return isinstance(actual, bool)
    if isinstance(esperado, (int, float)):
        return isinstance(actual, (int, float)) and not isinstance(actual, bool)
    return type(actual) is type(esperado)


def _comparar_claves(actual: dict, esperado: dict, prefijo: str = "") -> list[str]:
    """Lista de diferencias (faltantes, tipos y claves desconocidas)."""
    avisos: list[str] = []
    for clave, valor in esperado.items():
        ruta = f"{prefijo}{clave}"
        if clave not in actual:
            avisos.append(f"falta la clave '{ruta}' (se usará el valor por defecto)")
        elif isinstance(valor, dict):
            if not isinstance(actual[clave], dict):
                avisos.append(f"'{ruta}' debería ser un objeto JSON")
            else:
                avisos.extend(_comparar_claves(actual[clave], valor, f"{ruta}."))
        elif not _tipos_compatibles(valor, actual[clave]):
            avisos.append(
                f"'{ruta}' debería ser de tipo {type(valor).__name__} "
                f"(recibido: {type(actual[clave]).__name__})"
            )
    for clave in actual:
        if clave not in esperado:
            avisos.append(f"clave desconocida '{prefijo}{clave}'")
    return avisos


def validar_globales(datos: Any) -> list[str]:
    """Valida la estructura del archivo de parámetros globales."""
    if not isinstance(datos, dict):
        return ["el contenido debe ser un objeto JSON"]

    avisos: list[str] = []

    sistema = datos.get("sistema")
    if not isinstance(sistema, dict):
        avisos.append("falta el bloque 'sistema'")
    else:
        for clave in ("nombre", "version", "idioma"):
            if clave not in sistema:
                avisos.append(f"falta la clave 'sistema.{clave}'")

    configuracion = datos.get("configuracion")
    if not isinstance(configuracion, dict):
        avisos.append("falta el bloque 'configuracion'")
    else:
        # Validar con Pydantic para tipos y rangos
        try:
            ConfiguracionSistema.model_validate(configuracion)
        except Exception as e:
            avisos.append(f"configuración inválida: {e}")
        avisos.extend(_comparar_claves(configuracion, POR_DEFECTO, "configuracion."))

    return avisos


def preparar_parametros_globales(sobrescribir: bool = False) -> str:
    """
    Carga (o genera) ``parametros_globales.json``.

    Retorna ``"creado"`` | ``"regenerado"`` | ``"conservado"``.
    Lanza ``ValueError`` si el archivo existente no es JSON válido.
    """
    if RUTA_GLOBALES.exists() and not sobrescribir:
        try:
            with open(RUTA_GLOBALES, "r", encoding="utf-8") as fh:
                contenido = json.load(fh)
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON inválido en {RUTA_GLOBALES.name}: {exc}") from exc
        if not isinstance(contenido, dict):
            raise ValueError(f"{RUTA_GLOBALES.name} debe contener un objeto JSON")
        return "conservado"

    estado = "regenerado" if RUTA_GLOBALES.exists() else "creado"
    with open(RUTA_GLOBALES, "w", encoding="utf-8") as fh:
        json.dump(generar_parametros_globales(), fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return estado


def sembrar_config(
    globales: dict[str, Any],
    ruta: Path | None = None,
    sobrescribir: bool = False,
) -> str:
    """
    Crea ``datos/config.json`` con la configuración semilla de los parámetros
    globales. Si el archivo del usuario ya existe se conserva, salvo que se
    pida ``sobrescribir``. Retorna ``"creada"`` | ``"restablecida"`` | ``"conservada"``.
    """
    destino = rutas.CONFIG if ruta is None else Path(ruta)
    if destino.exists() and not sobrescribir:
        return "conservada"

    base = copy.deepcopy(POR_DEFECTO)
    semilla = globales.get("configuracion")
    if isinstance(semilla, dict):
        # Fusión profunda: claves nuevas de una versión futura se conservan.
        base = _fusionar_profundo(base, semilla)

    estado = "restablecida" if destino.exists() else "creada"
    destino.parent.mkdir(parents=True, exist_ok=True)
    with open(destino, "w", encoding="utf-8") as fh:
        json.dump(base, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return estado


# ---------------------------------------------------------------------------
# Verificación del entorno
# ---------------------------------------------------------------------------
def _version_modulo(nombre: str, modulo: Any) -> str:
    """Versión del módulo sin depender de atributos deprecados (Flask 3.2+)."""
    import warnings

    try:
        from importlib.metadata import version as _version_paquete
        return _version_paquete(nombre)
    except Exception:
        pass
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        version = getattr(modulo, "__version__", None)
    return version if isinstance(version, str) else "desconocida"


def _verificar_modulos(nombres: tuple[str, ...]) -> list[tuple[str, bool, str]]:
    """Importa cada módulo y describe su versión o el error detectado."""
    resultados: list[tuple[str, bool, str]] = []

    for nombre in nombres:
        try:
            modulo = importlib.import_module(nombre)
            version = _version_modulo(nombre, modulo)
            if nombre == "cv2":
                if int(version.split(".")[0]) >= 5:
                    resultados.append((
                        "opencv", False,
                        f"OpenCV {version} >= 5 (eliminó cv2.HOGDescriptor y cv2.ml); "
                        "instala 'opencv-python>=4.12,<5'",
                    ))
                elif not hasattr(modulo, "HOGDescriptor") or not hasattr(modulo, "ml"):
                    resultados.append((
                        "opencv", False,
                        f"OpenCV {version} sin HOGDescriptor/ml; reinstala opencv-python<5",
                    ))
                else:
                    resultados.append(("opencv", True, f"OpenCV {version} (HOG/SVM disponibles)"))
            else:
                resultados.append((nombre, True, f"{nombre} {version}"))
        except ImportError as exc:
            resultados.append((nombre, False, f"no instalado ({exc})"))

    return resultados


# Módulos sin los que el sistema no arranca (motor, servidor e IA)
MODULOS_OBLIGATORIOS = (
    "numpy", "cv2", "flask", "pydantic", "pydantic_settings",
    "structlog",
)

# Solo necesarios para el modo PostgreSQL/Neon: SQLite (motor por defecto)
# funciona sin ellos, por lo que su ausencia es un aviso y no un error.
MODULOS_OPCIONALES = ("psycopg", "psycopg_pool")


def verificar_entorno() -> list[tuple[str, bool, str]]:
    """Comprueba los módulos críticos. Retorna [(nombre, ok, detalle), ...]"""
    return _verificar_modulos(MODULOS_OBLIGATORIOS)


def verificar_entorno_opcional() -> list[tuple[str, bool, str]]:
    """Comprueba los módulos opcionales (PostgreSQL/Neon) con el mismo formato."""
    return _verificar_modulos(MODULOS_OPCIONALES)


def probar_camara(indice: int = 0) -> tuple[bool, str]:
    """Lee un fotograma de la cámara USB. Retorna (ok, detalle)."""
    try:
        import cv2
    except ImportError:
        return False, "OpenCV no está instalado"

    cap = cv2.VideoCapture(indice)
    try:
        if not cap.isOpened():
            return False, f"no se pudo abrir la cámara {indice}"
        ret, frame = cap.read()
        if not ret or frame is None:
            return False, "la cámara abrió pero no devolvió fotogramas"
        alto, ancho = frame.shape[:2]
        return True, f"fotograma recibido ({ancho}x{alto})"
    finally:
        cap.release()


def ejecutar_pruebas() -> int:
    """Ejecuta la suite pytest y retorna su código de salida."""
    print()
    _imprimir("ok", "Ejecutando suite de pruebas (sin cámara)...")
    return subprocess.call(
        [sys.executable, "-m", "pytest", "-q"],
        cwd=str(RAIZ),
    )


# ---------------------------------------------------------------------------
# Instalación de dependencias
# ---------------------------------------------------------------------------
def instalar_dependencias() -> bool:
    """Instala requirements.txt con pip del intérprete actual."""
    if not RUTA_REQUISITOS.exists():
        _imprimir("aviso", f"No existe {RUTA_REQUISITOS.name}; se omiten las dependencias.")
        return True

    print()
    _imprimir("ok", "Instalando dependencias (pip install -r requirements.txt)...")
    codigo = subprocess.call(
        [sys.executable, "-m", "pip", "install", "-r", str(RUTA_REQUISITOS)],
        cwd=str(RAIZ),
    )
    if codigo != 0:
        _imprimir("error", "pip terminó con errores.")
        _imprimir("aviso", "Sugerencia: usa un entorno virtual "
                           "(py -m venv .venv) y vuelve a ejecutar el instalador.")
        return False
    return True


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="instalar.py",
        description="AEGIS VISION — Instalador y verificación del sistema.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--sin-dependencias", action="store_true",
                        help="no ejecuta pip; solo estructura, parámetros y verificación")
    parser.add_argument("--comprobar", action="store_true",
                        help="solo verifica el entorno; no escribe ni instala nada")
    parser.add_argument("--restablecer", action="store_true",
                        help="regenera parametros_globales.json y datos/config.json con los valores por defecto")
    parser.add_argument("--camara", action="store_true",
                        help="comprueba la cámara USB tras instalar")
    parser.add_argument("--pruebas", action="store_true",
                        help="ejecuta la suite pytest al finalizar")
    parser.add_argument("--version", action="version",
                        version=f"Aegis Vision {__version__}")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _argumentos(argv)

    print("=" * 70)
    print(f"  👁️  AEGIS VISION {__version__} — INSTALADOR DEL SISTEMA")
    print("=" * 70)

    avisos = 0

    # --- 1. Versión de Python ------------------------------------------------
    print("\n[1/6] Versión de Python")
    if sys.version_info < PYTHON_MINIMO:
        _imprimir("error", f"Se necesita Python >= {PYTHON_MINIMO[0]}.{PYTHON_MINIMO[1]}; "
                           f"estás usando {sys.version.split()[0]}.")
        return 1
    _imprimir("ok", f"Python {sys.version.split()[0]} ({sys.executable})")

    # --- 2. Árbol de carpetas ------------------------------------------------
    print("\n[2/6] Estructura de carpetas")
    if not args.comprobar:
        rutas.preparar_arbol()
        _imprimir("ok", f"Árbol de datos preparado en {rutas.DATOS}")
    else:
        faltantes = [
            str(carpeta) for carpeta in
            (rutas.DATOS, rutas.CAPTURAS, rutas.DATASET, rutas.MODELOS)
            if not carpeta.exists()
        ]
        if faltantes:
            _imprimir("aviso", "Carpetas aún no creadas: " + ", ".join(faltantes))
        else:
            _imprimir("ok", "Todas las carpetas del sistema existen")

    # --- 3. Parámetros globales del sistema ----------------------------------
    print("\n[3/6] Archivo de parámetros globales (parametros_globales.json)")
    globales: dict[str, Any] = {}
    try:
        if args.comprobar:
            if RUTA_GLOBALES.exists():
                with open(RUTA_GLOBALES, "r", encoding="utf-8") as fh:
                    globales = json.load(fh)
                _imprimir("ok", "parametros_globales.json presente y analizado")
            else:
                _imprimir("aviso", "parametros_globales.json no existe (se creará al instalar)")
        else:
            estado = preparar_parametros_globales(sobrescribir=args.restablecer)
            with open(RUTA_GLOBALES, "r", encoding="utf-8") as fh:
                globales = json.load(fh)
            _imprimir("ok", f"parametros_globales.json {estado}")
    except (ValueError, json.JSONDecodeError, OSError) as exc:
        _imprimir("error", str(exc))
        _imprimir("aviso", "Corrige el archivo o ejecuta: py instalar.py --restablecer")
        return 1

    if globales:
        for aviso in validar_globales(globales):
            _imprimir("aviso", aviso)
            avisos += 1

    # --- 4. Configuración semilla (datos/config.json) -------------------------
    print("\n[4/6] Configuración del sistema (datos/config.json)")
    if args.comprobar:
        if rutas.CONFIG.exists():
            cfg = Configuracion()
            _imprimir("ok", f"config.json cargado — sustracción: "
                            f"{cfg.obtener('deteccion.metodo_sustraccion')}, "
                            f"puerto: {cfg.obtener('servidor.puerto')}")
        else:
            _imprimir("aviso", "datos/config.json no existe (se creará al instalar)")
    elif globales:
        try:
            estado = sembrar_config(globales, sobrescribir=args.restablecer)
        except OSError as exc:
            _imprimir("error", f"No se pudo escribir datos/config.json: {exc}")
            return 1
        if estado == "conservada":
            _imprimir("ok", "config.json existente conservada (ajustes del usuario intactos)")
        else:
            _imprimir("ok", f"config.json {estado} desde los parámetros globales")

    # --- 5. Dependencias ------------------------------------------------------
    print("\n[5/6] Dependencias")
    if args.comprobar:
        _imprimir("ok", "comprobación omitida en modo --comprobar")
    elif args.sin_dependencias:
        _imprimir("aviso", "Instalación de dependencias omitida (--sin-dependencias)")
    elif not instalar_dependencias():
        return 1

    # --- 6. Verificación ------------------------------------------------------
    print("\n[6/6] Verificación del entorno")
    resultados = verificar_entorno()
    for nombre, ok, detalle in resultados:
        _imprimir("ok" if ok else "error", f"{nombre:<18} {detalle}")
        if not ok:
            avisos += 1

    # Opcionales (PostgreSQL/Neon): su ausencia solo avisa, no falla
    for nombre, ok, detalle in verificar_entorno_opcional():
        _imprimir("ok" if ok else "aviso", f"{nombre:<18} {detalle}")
        if not ok:
            avisos += 1

    if args.camara:
        ok_camara, detalle_camara = probar_camara()
        _imprimir("ok" if ok_camara else "aviso", f"cámara             {detalle_camara}")
        if not ok_camara:
            avisos += 1

    if args.pruebas:
        if ejecutar_pruebas() != 0:
            avisos += 1

    # --- Resumen --------------------------------------------------------------
    print()
    print("=" * 70)
    if avisos:
        _imprimir("aviso", f"Instalación finalizada con {avisos} aviso/s.")
    else:
        _imprimir("ok", "Instalación y verificación completadas sin incidencias.")
    if not args.comprobar:
        print("-" * 70)
        print("  Siguientes pasos:")
        print("    py main.py            -> motor + interfaz web (http://127.0.0.1:5000)")
        print("    py main.py --gui      -> añade la ventana de OpenCV")
        print("    py main.py --entrenar -> entrena la IA con las muestras guardadas")
        print("    py main.py --db-url postgresql://... -> usar Neon/PostgreSQL")
        print("-" * 70)
    print("=" * 70)

    if any(not ok for _, ok, _ in resultados):
        return 1
    return 2 if avisos else 0


if __name__ == "__main__":
    sys.exit(main())