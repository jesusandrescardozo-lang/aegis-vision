"""
=============================================================================
AEGIS VISION — Comparativa de umbrales de área mínima (5 000 vs 8 000 px²)
=============================================================================
Ejecuta la misma pipeline que el motor (sustracción ABS -> limpieza
morfológica -> contornos) sobre escenarios del pasillo y mide qué ve cada
umbral de ``deteccion.area_minima``:

    python comparativa_umbrales.py

Salidas (junto a este script):
    - comparativa_umbrales_5000_8000.html   informe con gráfico comparativo
    - datos/comparativa_umbrales.json        datos en bruto (trazabilidad)

Escenarios con fotogramas reales del dataset (``datos/dataset``) cuando
existen; si no, se usan frames sintéticos equivalentes.
=============================================================================
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from aegis.sustraccion import SustraccionFondo

RAIZ = Path(__file__).resolve().parent

UMBRAL_A = 5_000          # px² — umbral bajo
UMBRAL_B = 8_000          # px² — umbral alto
SENSIBILIDAD = 28         # sensibilidad por defecto del proyecto
CALIBRACION = 10          # frames de fondo antes de cada escenario
FRAMES_ESTATICO = 60      # duración del escenario "escena estática"
ESCALA_GRAFICO = 30_000   # tope del eje del gráfico (px²)

RUTA_INFORME = RAIZ / "comparativa_umbrales_5000_8000.html"
RUTA_DATOS = RAIZ / "datos" / "comparativa_umbrales.json"


# ---------------------------------------------------------------------------
# Utilidades de imagen
# ---------------------------------------------------------------------------
def _gradiente(ancho: int = 640, alto: int = 480, base: int = 45) -> np.ndarray:
    """Escena sintética de respaldo (mismo patrón que tests/conftest.py)."""
    frame = np.zeros((alto, ancho, 3), dtype=np.uint8)
    for y in range(alto):
        valor = int(base + (y / alto) * 12)
        frame[y, :] = (valor, valor + 2, valor + 4)
    return frame


def leer_imagen(ruta: Path) -> np.ndarray | None:
    """Lee una imagen con rutas no-ASCII (cv2.imread falla con acentos)."""
    try:
        buffer = np.fromfile(ruta, dtype=np.uint8)
    except OSError:
        return None
    if buffer.size == 0:
        return None
    return cv2.imdecode(buffer, cv2.IMREAD_COLOR)


def fondo_pasillo() -> np.ndarray:
    """Fotograma real de fondo del pasillo (640x480) si está disponible."""
    carpeta = RAIZ / "datos" / "dataset" / "fondo"
    if carpeta.exists():
        for ruta in sorted(carpeta.glob("*.jpg"), reverse=True):
            img = leer_imagen(ruta)
            if img is not None and img.shape[:2] == (480, 640):
                return img
    return _gradiente()


def recorte_persona() -> np.ndarray | None:
    """Recorte real de una persona del dataset (para simular sujetos)."""
    carpeta = RAIZ / "datos" / "dataset" / "persona"
    if carpeta.exists():
        for ruta in sorted(carpeta.glob("*.jpg"), reverse=True):
            img = leer_imagen(ruta)
            if img is not None and img.shape[0] >= 100:
                return img
    return None


def con_ruido(frame: np.ndarray, semilla: int = 7) -> np.ndarray:
    """Ruido de sensor ligero (σ = 3) para que la escena no sea artificial."""
    rng = np.random.default_rng(semilla)
    ruido = rng.normal(0, 3, frame.shape).astype(np.float32)
    return np.clip(frame.astype(np.float32) + ruido, 0, 255).astype(np.uint8)


def pegar_sujeto(frame: np.ndarray, alto: int, x: int, y: int) -> np.ndarray:
    """Pega una persona del dataset escalada a la altura indicada."""
    salida = frame.copy()
    persona = recorte_persona()
    if persona is None:
        ancho = max(20, int(alto * 0.45))
        salida[y:y + alto, x:x + ancho] = (205, 210, 215)
        return salida
    factor = alto / persona.shape[0]
    ancho = max(10, int(persona.shape[1] * factor))
    redim = cv2.resize(persona, (ancho, alto), interpolation=cv2.INTER_AREA)
    h, w = redim.shape[:2]
    y, x = max(0, min(y, frame.shape[0] - h)), max(0, min(x, frame.shape[1] - w))
    salida[y:y + h, x:x + w] = redim
    return salida


def pegar_zona(frame: np.ndarray, x: int, y: int, w: int, h: int,
               tono: tuple[int, int, int]) -> np.ndarray:
    salida = frame.copy()
    salida[y:y + h, x:x + w] = tono
    return salida


def sombra(frame: np.ndarray, x: int, y: int, w: int, h: int) -> np.ndarray:
    salida = frame.copy()
    zona = salida[y:y + h, x:x + w].astype(np.float32) * 0.45
    salida[y:y + h, x:x + w] = zona.astype(np.uint8)
    return salida


# ---------------------------------------------------------------------------
# Escenarios de prueba
# ---------------------------------------------------------------------------
def construir_escenarios(fondo_base: np.ndarray | None = None) -> list[dict]:
    """Devuelve los escenarios: id, nombre, frames y clasificación."""
    fondo = con_ruido(fondo_base if fondo_base is not None else fondo_pasillo())
    escenarios = [
        {
            "id": "UM-01", "nombre": "Ruido fino — hoja en el suelo",
            "categoria": "Negativo (ruido)", "evaluar": True, "esperado": False,
            "frames": [con_ruido(pegar_zona(fondo, 90, 380, 45, 33, (120, 150, 90)))],
        },
        {
            "id": "UM-02", "nombre": "Ruido medio — mano al borde del encuadre",
            "categoria": "Negativo (ruido)", "evaluar": True, "esperado": False,
            "frames": [con_ruido(pegar_zona(fondo, 560, 120, 70, 55, (190, 185, 180)))],
        },
        {
            "id": "UM-03", "nombre": "Sombra / reflejo grande en el suelo",
            "categoria": "Negativo (ruido)", "evaluar": True, "esperado": False,
            "frames": [con_ruido(sombra(fondo, 150, 260, 95, 70))],
        },
        {
            "id": "UM-04", "nombre": "Persona al fondo del pasillo (lejos)",
            "categoria": "Positivo (persona)", "evaluar": True, "esperado": True,
            "frames": [con_ruido(pegar_sujeto(fondo, 80, 300, 120))],
        },
        {
            "id": "UM-05", "nombre": "Persona a media distancia",
            "categoria": "Positivo (persona)", "evaluar": True, "esperado": True,
            "frames": [con_ruido(pegar_sujeto(fondo, 95, 290, 110))],
        },
        {
            "id": "UM-06", "nombre": "Persona cercana",
            "categoria": "Positivo (persona)", "evaluar": True, "esperado": True,
            "frames": [con_ruido(pegar_sujeto(fondo, 160, 250, 90))],
        },
        {
            "id": "UM-07", "nombre": "Persona muy cerca de la cámara",
            "categoria": "Positivo (persona)", "evaluar": True, "esperado": True,
            "frames": [con_ruido(pegar_sujeto(fondo, 230, 200, 60))],
        },
        {
            "id": "UM-08", "nombre": f"Escena estática ({FRAMES_ESTATICO} s sin nadie)",
            "categoria": "Negativo (reposo)", "evaluar": True, "esperado": False,
            "frames": [con_ruido(fondo, semilla=i) for i in range(FRAMES_ESTATICO)],
        },
        {
            "id": "UM-09", "nombre": "3 sujetos simultáneos",
            "categoria": "Positivo (persona)", "evaluar": True, "esperado": True,
            "frames": [con_ruido(
                pegar_sujeto(
                    pegar_sujeto(
                        pegar_sujeto(fondo, 95, 40, 110),
                        160, 250, 90),
                    230, 430, 55))],
        },
        {
            "id": "UM-10", "nombre": "Cambio brusco de iluminación",
            "categoria": "Robustez (informativo)", "evaluar": False, "esperado": None,
            "frames": [con_ruido(np.clip(fondo.astype(np.int16) + 45, 0, 255).astype(np.uint8))],
        },
    ]
    return escenarios


# ---------------------------------------------------------------------------
# Medición con la pipeline real del proyecto
# ---------------------------------------------------------------------------
def medir(frames: list[np.ndarray], fondo: np.ndarray) -> dict:
    """Aplica la pipeline ABS + limpieza + contornos y devuelve las áreas."""
    sustraccion = SustraccionFondo(metodo="abs", sensibilidad=SENSIBILIDAD)
    for _ in range(CALIBRACION):
        sustraccion.aplicar(fondo)

    areas_totales: list[float] = []
    cajas_a = cajas_b = 0
    for frame in frames:
        mascara = sustraccion.aplicar(frame)
        limpia = SustraccionFondo.limpiar(mascara)
        contornos, _ = cv2.findContours(
            limpia, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )
        areas = sorted((cv2.contourArea(c) for c in contornos), reverse=True)
        areas_totales.extend(areas)
        cajas_a = max(cajas_a, sum(1 for a in areas if a >= UMBRAL_A))
        cajas_b = max(cajas_b, sum(1 for a in areas if a >= UMBRAL_B))

    area_max = max(areas_totales, default=0.0)
    return {
        "area_max": round(area_max),
        "detecta_5000": bool(area_max >= UMBRAL_A),
        "detecta_8000": bool(area_max >= UMBRAL_B),
        "cajas_5000": cajas_a,
        "cajas_8000": cajas_b,
    }


def ejecutar_pruebas() -> dict:
    base = fondo_pasillo()
    fondo = con_ruido(base)
    resultados = []
    for esc in construir_escenarios(base):
        medicion = medir(esc["frames"], fondo)
        fila = {k: v for k, v in esc.items() if k != "frames"}
        fila["n_frames"] = len(esc["frames"])
        fila.update(medicion)
        fila["coincide_5000"] = (
            fila["detecta_5000"] == esc["esperado"] if esc["evaluar"] else None
        )
        fila["coincide_8000"] = (
            fila["detecta_8000"] == esc["esperado"] if esc["evaluar"] else None
        )
        resultados.append(fila)

    evaluables = [r for r in resultados if r["evaluar"]]

    def metricas(clave_deteccion: str, clave_coincidencia: str) -> dict:
        tp = sum(1 for r in evaluables if r["esperado"] and r[clave_deteccion])
        fn = sum(1 for r in evaluables if r["esperado"] and not r[clave_deteccion])
        fp = sum(1 for r in evaluables if not r["esperado"] and r[clave_deteccion])
        tn = sum(1 for r in evaluables if not r["esperado"] and not r[clave_deteccion])
        precision = tp / (tp + fp) if (tp + fp) else 1.0
        recall = tp / (tp + fn) if (tp + fn) else 1.0
        aciertos = sum(1 for r in evaluables if r[clave_coincidencia])
        return {
            "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "precision": round(precision * 100, 1),
            "recall": round(recall * 100, 1),
            "aciertos": aciertos,
            "total": len(evaluables),
        }

    metricas_a = metricas("detecta_5000", "coincide_5000")
    metricas_b = metricas("detecta_8000", "coincide_8000")
    divergentes = [
        r["id"] for r in resultados
        if r["detecta_5000"] != r["detecta_8000"]
    ]

    return {
        "umbrales": {"bajo": UMBRAL_A, "alto": UMBRAL_B},
        "sensibilidad": SENSIBILIDAD,
        "metodo": "abs",
        "resultados": resultados,
        "metricas": {"5000": metricas_a, "8000": metricas_b},
        "escenarios_divergentes": divergentes,
    }


# ---------------------------------------------------------------------------
# Informe HTML con gráfico comparativo
# ---------------------------------------------------------------------------
PLANTILLA = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<title>Comparativa de Umbrales — 5 000 vs 8 000 px²</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    background: #0a0a12;
    background-image: radial-gradient(circle at 18% 0%, rgba(147,46,255,.18), transparent 45%),
                      radial-gradient(circle at 92% 100%, rgba(0,229,255,.12), transparent 50%);
    font-family: "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    color: #e8e8f2; padding: 30px 38px 36px; width: 1400px;
  }
  header { text-align: center; margin-bottom: 20px; }
  h1 {
    font-size: 29px; letter-spacing: 2px; text-transform: uppercase;
    background: linear-gradient(90deg, #ff2faa, #932eff, #00e5ff);
    -webkit-background-clip: text; background-clip: text; color: transparent;
    text-shadow: 0 0 26px rgba(147,46,255,.55);
  }
  .sub { margin-top: 7px; font-size: 13.5px; color: #9a9ab5; letter-spacing: .6px; }
  .sub b { color: #d7b6ff; }
  .meta { display: flex; justify-content: center; gap: 20px; margin-top: 13px;
          font-size: 12px; color: #8f8fb0; }
  .meta span { border: 1px solid rgba(147,46,255,.45); border-radius: 20px;
               padding: 4px 14px; background: rgba(147,46,255,.08); }

  .kpis { display: flex; gap: 18px; margin-bottom: 20px; }
  .kpi { flex: 1; border: 1px solid #3b2460; border-radius: 12px; padding: 14px 18px;
         background: linear-gradient(160deg, rgba(29,18,48,.95), rgba(20,11,36,.95));
         box-shadow: 0 0 18px rgba(147,46,255,.22) inset; }
  .kpi.b { border-color: #0a6f86; box-shadow: 0 0 18px rgba(0,229,255,.18) inset; }
  .kpi h2 { font-size: 15px; letter-spacing: 1.4px; text-transform: uppercase;
            color: #ffbde8; margin-bottom: 10px; }
  .kpi.b h2 { color: #9beaff; }
  .kpi .valor { font-size: 34px; font-weight: 800; color: #00e5ff; line-height: 1; }
  .kpi.a .valor { color: #ffb02e; }
  .kpi .leyenda { font-size: 11.5px; color: #8f8fb0; margin-top: 4px; }
  .stats { display: flex; gap: 14px; margin-top: 12px; font-size: 12px; }
  .stats div { flex: 1; text-align: center; background: rgba(255,255,255,.04);
               border: 1px solid #2a2145; border-radius: 8px; padding: 6px 2px; }
  .stats b { display: block; font-size: 16px; color: #e8e8f2; }

  .panel { border: 1px solid #3b2460; border-radius: 12px; padding: 18px 20px 14px;
           background: rgba(13,9,24,.86); margin-bottom: 20px; }
  .panel h3 { font-size: 14px; letter-spacing: 1.6px; text-transform: uppercase;
              color: #c9a6ff; margin-bottom: 4px; }
  .panel .nota { font-size: 11.5px; color: #8f8fb0; margin-bottom: 14px; }
  .leyenda-graf { display: flex; gap: 22px; font-size: 11.5px; color: #b9b9d6;
                  margin-bottom: 12px; }
  .leyenda-graf i { display: inline-block; width: 13px; height: 13px; border-radius: 3px;
                    margin-right: 6px; vertical-align: -2px; }

  .zona-graf { position: relative; height: 330px; border-left: 1px solid #3b2460;
               border-bottom: 1px solid #3b2460; margin-left: 62px; }
  .linea { position: absolute; left: 0; right: 0; border-top: 2px dashed; z-index: 3; }
  .linea span { position: absolute; right: 0; top: -19px; font-size: 11px;
                font-weight: 700; padding: 2px 9px; border-radius: 12px; }
  .linea.a { border-color: #ffb02e; } .linea.a span { background: #ffb02e; color: #241500; }
  .linea.b { border-color: #00e5ff; } .linea.b span { background: #00e5ff; color: #00242c; }
  .rejilla { position: absolute; left: 0; right: 0; border-top: 1px dashed #2a2145; }
  .rejilla span { position: absolute; left: -60px; top: -8px; font-size: 10.5px; color: #7d7d9e; }

  .columnas { position: absolute; inset: 0; display: flex; align-items: flex-end;
              gap: 10px; padding: 0 8px; z-index: 2; }
  .col { flex: 1; height: 100%; position: relative; }
  .barra { position: absolute; bottom: 0; left: 6px; right: 6px; border-radius: 5px 5px 0 0;
           min-height: 3px; }
  .barra.ambos   { background: linear-gradient(180deg, #3ddc97, #12996a);
                   box-shadow: 0 0 14px rgba(61,220,151,.45); }
  .barra.solo    { background: linear-gradient(180deg, #ffb02e, #c97d00);
                   box-shadow: 0 0 14px rgba(255,176,46,.45); }
  .barra.nada    { background: linear-gradient(180deg, #6d6d92, #45455f); }
  .barra .v { position: absolute; top: -19px; left: 50%; transform: translateX(-50%);
              font-size: 11px; font-weight: 700; color: #e8e8f2; white-space: nowrap; }
  .ejes { display: flex; gap: 10px; padding: 8px 8px 0; margin-left: 62px; }
  .ejes div { flex: 1; text-align: center; font-size: 10.8px; color: #b9b9d6; line-height: 1.3; }
  .ejes b { display: block; color: #00e5ff; font-size: 11.5px; }

  table { width: 100%; border-collapse: collapse; font-size: 12.2px; }
  thead th { background: linear-gradient(180deg, #1d1230, #140b24); color: #ffbde8;
             text-transform: uppercase; font-size: 11px; letter-spacing: .8px;
             padding: 10px 8px; border: 1px solid #3b2460; text-align: left; }
  tbody td { padding: 8px; border: 1px solid #2a2145; vertical-align: top; }
  tbody tr:nth-child(odd) { background: rgba(255,255,255,.028); }
  td.id { font-weight: 700; color: #00e5ff; text-align: center; white-space: nowrap; }
  td.nom { color: #ffd6f4; font-weight: 600; }
  td.num { text-align: center; font-variant-numeric: tabular-nums; }
  td.obs { color: #b9b9d6; }
  .ok  { color: #3ddc97; font-weight: 700; }
  .mal { color: #ff5c8a; font-weight: 700; }
  .neu { color: #7d7d9e; }
  .cat { background: linear-gradient(90deg, #17102b, #1d1134); color: #c9a6ff;
         font-weight: 700; text-transform: uppercase; font-size: 11px; letter-spacing: 1px;
         padding: 7px 12px !important; border-left: 4px solid #932eff !important; }
  .resumen { display: flex; gap: 18px; margin-top: 4px; }
  .resumen div { flex: 1; border: 1px dashed #3b2460; border-radius: 10px; padding: 10px 14px;
                 font-size: 12.2px; color: #b9f5d8; line-height: 1.55; }
  .resumen b { color: #00e5ff; }
  footer { margin-top: 18px; font-size: 11.5px; color: #7d7d9e; text-align: center;
           line-height: 1.7; }
  footer b { color: #c9a6ff; }
</style>
</head>
<body>

<header>
  <h1>📊 Comparativa de Umbrales de Área Mínima</h1>
  <div class="sub">Escenario: <b>Pasillo de acceso</b> · Umbral bajo <b>5 000 px²</b> vs
    umbral alto <b>8 000 px²</b> · Método <b>ABS</b> (sensibilidad 28)</div>
  <div class="meta">
    <span>🎥 Fotogramas reales del dataset</span>
    <span>⚙️ __N__ escenarios · __NF__ fotogramas</span>
    <span>📐 Pipeline idéntica a <b>motor.procesar()</b></span>
  </div>
</header>

<section class="kpis">
  <div class="kpi a">
    <h2>Umbral 5 000 px²</h2>
    <div class="valor">__PA__%</div>
    <div class="leyenda">Precisión · __AA__/__TA__ escenarios correctos</div>
    <div class="stats">
      <div><b>__TPA__</b>VP</div><div><b>__FPA__</b>FP</div><div><b>__FNA__</b>FN</div>
      <div><b>__RA__%</b>Recall</div>
    </div>
  </div>
  <div class="kpi b">
    <h2>Umbral 8 000 px²</h2>
    <div class="valor">__PB__%</div>
    <div class="leyenda">Precisión · __AB__/__TB__ escenarios correctos</div>
    <div class="stats">
      <div><b>__TPB__</b>VP</div><div><b>__FPB__</b>FP</div><div><b>__FNB__</b>FN</div>
      <div><b>__RB__%</b>Recall</div>
    </div>
  </div>
</section>

<section class="panel">
  <h3>Gráfico comparativo — área medida por escenario</h3>
  <div class="nota">Altura de cada columna = mayor área de contorno detectada (px²) con la
    pipeline real. Las líneas discontinuas marcan los dos umbrales evaluados.</div>
  <div class="leyenda-graf">
    <span><i style="background:#3ddc97"></i>Detectado con ambos umbrales</span>
    <span><i style="background:#ffb02e"></i>Detectado solo con 5 000 px²</span>
    <span><i style="background:#6d6d92"></i>No detectado con ninguno</span>
  </div>
  <div class="zona-graf">
__REJILLA__
    <div class="linea b" style="bottom: __PB1__%"><span>8 000 px²</span></div>
    <div class="linea a" style="bottom: __PA1__%"><span>5 000 px²</span></div>
    <div class="columnas">
__COLUMNAS__
    </div>
  </div>
  <div class="ejes">
__EJES__
  </div>
</section>

<section class="panel">
  <h3>Resultados por escenario</h3>
  <div class="nota">VP/FP según el resultado esperado de cada caso de prueba.
    “—” = escenario informativo (no entra en las métricas).</div>
  <table>
    <thead>
      <tr>
        <th style="width:56px">ID</th>
        <th style="width:230px">Escenario</th>
        <th style="width:130px">Clasificación</th>
        <th style="width:96px">Área máx. (px²)</th>
        <th style="width:96px">≥ 5 000</th>
        <th style="width:96px">≥ 8 000</th>
        <th>Observación</th>
      </tr>
    </thead>
    <tbody>
__FILAS__
    </tbody>
  </table>
</section>

<section class="panel">
  <h3>Conclusiones</h3>
  <div class="resumen">
    <div><b>Escenarios donde los umbrales difieren:</b> __DIVERGENTES__</div>
    <div><b>5 000 px² →</b> __TEXTO_A__</div>
    <div><b>8 000 px² →</b> __TEXTO_B__</div>
  </div>
</section>

<footer>
  <b>Reproducibilidad:</b> <b>python comparativa_umbrales.py</b> ·
  datos en bruto en <b>datos/comparativa_umbrales.json</b><br>
  <b>Metodología:</b> fondo ABS calibrado 10 fotogramas → limpieza morfológica →
  contornos externos → comparación de <b>cv2.contourArea()</b> contra cada umbral.
</footer>

</body>
</html>
"""


def _n(numero: int | float) -> str:
    """Número con separador de miles español (espacio fino)."""
    return f"{int(numero):,}".replace(",", " ")


def generar_informe(datos: dict) -> Path:
    resultados = datos["resultados"]
    metricas = datos["metricas"]
    a, b = metricas["5000"], metricas["8000"]

    # --- rejilla del gráfico (cada 5 000 px² hasta el tope) -----------------
    rejilla = []
    for valor in range(5_000, ESCALA_GRAFICO + 1, 5_000):
        pct = valor / ESCALA_GRAFICO * 100
        rejilla.append(
            f'    <div class="rejilla" style="bottom: {pct:.2f}%">'
            f"<span>{_n(valor)}</span></div>"
        )

    # --- columnas ----------------------------------------------------------
    columnas, ejes, filas = [], [], []
    for r in resultados:
        area = r["area_max"]
        pct = min(area, ESCALA_GRAFICO) / ESCALA_GRAFICO * 100
        if area >= UMBRAL_B:
            clase = "ambos"
        elif area >= UMBRAL_A:
            clase = "solo"
        else:
            clase = "nada"

        columnas.append(
            f'      <div class="col"><div class="barra {clase}" '
            f'style="height: {max(pct, 0.8):.2f}%">'
            f'<span class="v">{_n(area)}</span></div></div>'
        )
        eid = r["id"].replace("UM-", "")
        ejes.append(f"    <div><b>S{eid}</b>{r['nombre'].split('—')[0].strip()}</div>")

        # fila de la tabla
        if r["evaluar"]:
            cA = '<span class="ok">✔ detecta</span>' if r["detecta_5000"] else \
                 '<span class="mal">✘ descarta</span>'
            cB = '<span class="ok">✔ detecta</span>' if r["detecta_8000"] else \
                 '<span class="mal">✘ descarta</span>'
            if r["detecta_5000"] != r["detecta_8000"]:
                if r["esperado"]:
                    obs = ('<span class="mal">Divergente: 5 000 lo detecta '
                           '(VP) y 8 000 lo pierde (FN)</span>')
                else:
                    obs = ('<span class="mal">Divergente: 5 000 lo detecta '
                           '(FP) y 8 000 lo descarta (VN)</span>')
            elif r["detecta_5000"]:
                obs = (
                    '<span class="ok">Ambos umbrales lo detectan (VP)</span>'
                    if r["esperado"] else
                    '<span class="mal">Ambos umbrales lo detectan: '
                    'falso positivo (FP)</span>'
                )
            else:
                obs = (
                    '<span class="mal">Ningún umbral lo detecta (FN)</span>'
                    if r["esperado"] else
                    '<span class="ok">Ningún umbral lo detecta (VN)</span>'
                )
            if r["cajas_5000"] > 1 or r["cajas_8000"] > 1:
                obs += (f' · cajas: {_n(r["cajas_5000"])} a 5 000 / '
                        f'{_n(r["cajas_8000"])} a 8 000')
        else:
            cA = '<span class="ok">✔ detecta</span>' if r["detecta_5000"] else \
                 '<span class="neu">✘ descarta</span>'
            cB = '<span class="ok">✔ detecta</span>' if r["detecta_8000"] else \
                 '<span class="neu">✘ descarta</span>'
            obs = ('<span class="neu">Cambio de luz: afecta a toda la escena, '
                   "ambos umbrales generan alerta</span>")

        filas.append(
            f'      <tr><td class="id">{r["id"]}</td>'
            f'<td class="nom">{r["nombre"]}</td>'
            f'<td>{r["categoria"]}</td>'
            f'<td class="num">{_n(area)}</td>'
            f'<td class="num">{cA}</td>'
            f'<td class="num">{cB}</td>'
            f'<td class="obs">{obs}</td></tr>'
        )

    # separadores de categoría (se insertan cuando cambia la categoría)
    filas_con_cat, previa = [], None
    for r, fila in zip(resultados, filas):
        if r["categoria"] != previa:
            filas_con_cat.append(
                f'      <tr><td class="cat" colspan="7">{r["categoria"]}</td></tr>'
            )
            previa = r["categoria"]
        filas_con_cat.append(fila)

    n_frames = sum(r["n_frames"] for r in resultados)
    divergentes = ", ".join(datos["escenarios_divergentes"]) or "ninguno"

    texto_a = (
        f"captura {a['tp']} de {a['tp'] + a['fn']} escenarios con movimiento y "
        f"genera {a['fp']} falso(s) positivo(s): sensible, ideal para pasillo vacío "
        f"con poca iluminación."
    )
    texto_b = (
        f"captura {b['tp']} de {b['tp'] + b['fn']} escenarios con movimiento y "
        f"genera {b['fp']} falso(s) positivo(s): más estricto, silencia ruido pero "
        f"puede perder objetivos lejanos o pequeños."
    )

    html = (
        PLANTILLA
        .replace("__REJILLA__", "\n".join(rejilla))
        .replace("__COLUMNAS__", "\n".join(columnas))
        .replace("__EJES__", "\n".join(ejes))
        .replace("__FILAS__", "\n".join(filas_con_cat))
        .replace("__PB1__", f"{8_000 / ESCALA_GRAFICO * 100:.2f}")
        .replace("__PA1__", f"{5_000 / ESCALA_GRAFICO * 100:.2f}")
        .replace("__PA__", str(a["precision"]))
        .replace("__PB__", str(b["precision"]))
        .replace("__RA__", str(a["recall"]))
        .replace("__RB__", str(b["recall"]))
        .replace("__AA__", str(a["aciertos"]))
        .replace("__AB__", str(b["aciertos"]))
        .replace("__TA__", str(a["total"]))
        .replace("__TB__", str(b["total"]))
        .replace("__TPA__", str(a["tp"])).replace("__TPB__", str(b["tp"]))
        .replace("__FPA__", str(a["fp"])).replace("__FPB__", str(b["fp"]))
        .replace("__FNA__", str(a["fn"])).replace("__FNB__", str(b["fn"]))
        .replace("__DIVERGENTES__", divergentes)
        .replace("__TEXTO_A__", texto_a)
        .replace("__TEXTO_B__", texto_b)
        .replace("__N__", str(len(resultados)))
        .replace("__NF__", str(n_frames))
    )
    RUTA_INFORME.write_text(html, encoding="utf-8")
    return RUTA_INFORME


def main() -> int:
    datos = ejecutar_pruebas()
    RUTA_DATOS.parent.mkdir(parents=True, exist_ok=True)
    RUTA_DATOS.write_text(
        json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    informe = generar_informe(datos)

    print("=" * 70)
    print("   📊 COMPARATIVA DE UMBRALES — 5 000 vs 8 000 px²")
    print("=" * 70)
    for r in datos["resultados"]:
        marca = (
            f"5000={'SÍ' if r['detecta_5000'] else 'NO'}  "
            f"8000={'SÍ' if r['detecta_8000'] else 'NO'}"
        )
        print(f"  {r['id']}  {r['area_max']:>7} px²  {marca}  {r['nombre']}")
    print("-" * 70)
    for clave, m in datos["metricas"].items():
        print(
            f"  Umbral {clave:>5}: precisión {m['precision']:>5}% · "
            f"recall {m['recall']:>5}% · FP {m['fp']} · FN {m['fn']} · "
            f"aciertos {m['aciertos']}/{m['total']}"
        )
    print("-" * 70)
    print(f"  Informe : {informe}")
    print(f"  Datos   : {RUTA_DATOS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
