# 👁️ Aegis Vision 2.0 — Detección de movimiento humano con OpenCV y Python

Sistema de vigilancia del **pasillo (ascensor → puerta de la oficina)** que **solo registra
movimiento humano**: sustracción de fondo con OpenCV, clasificación HOG/SVM, base de datos
SQLite para entrenar la propia IA, **dispositivo 1 = cámara con sensor** y
**dispositivo 2 = proyector de alerta**, con una interfaz web local (API REST + vídeo en vivo).

---

## Características

- **Detección de movimiento** con tres métodos: `abs` (umbral clásico), `mog2` y `knn`.
- **Solo personas**: filtro geométrico + HOG preentrenado + **modelo SVM propio** entrenado
  con las muestras capturadas por el propio sistema (`modo_ia`: `hog` | `modelo` | `hibrido`).
- **Zona de vigilancia configurable** (ROI rectangular sobre la imagen del pasillo).
- **Base de datos SQLite** (`datos/aegis.db`) con tabla de **eventos** y **muestras** de entrenamiento.
- **Interfaz web local** (Flask): dashboard en vivo, analíticas, historial de eventos y configuración.
- **Stream de vídeo MJPEG** con HUD (contorno, caja de persona, FPS y estado).
- **Proyector (dispositivo 2)**: muestra una imagen de aviso durante N segundos cuando se
  confirma una persona, con selección de monitor y pantalla completa.
- **Evidencias**: cada evento confirmado guarda una captura consultable y descargable desde la web.
- **Modo sin servidor**: `index.html` sigue funcionando con la webcam del navegador.

---

## Arquitectura

```
 ┌──────────────┐   USB / RTSP    ┌─────────────────────────────────────┐
 │ Dispositivo 1│ ──────────────► │  Motor (aegis.motor)               │
 │ Cámara +     │                 │  sustracción → contornos → HOG/SVM │
 │ sensor       │                 │  confirmación → eventos            │
 └──────────────┘                 └───────┬──────────────────┬──────────┘
                                          │                  │
                                SQLite    │                  │ alerta
                              datos/aegis.db                 ▼
                                          │         ┌──────────────┐
                                          │         │ Dispositivo 2│
                                          ▼         │  Proyector   │
                              ┌──────────────────┐   └──────────────┘
                              │ Servidor Flask   │
                              │ API REST + MJPEG │
                              └────────┬─────────┘
                                       │ http://127.0.0.1:5000
                                       ▼
                        Dashboard · Analíticas · Eventos · Configuración
```

---

## Requisitos

- **Python 3.10 o superior** (probado con Python 3.14 en Windows).
- Webcam USB o cámara IP (RTSP). También funciona sin cámara con `--archivo`.
- `pip install -r requirements.txt`

> ⚠️ Se usa **OpenCV `< 5`**: OpenCV 5.0 eliminó `cv2.HOGDescriptor` y `cv2.ml`, que necesita
> el clasificador HOG/SVM.

> 🗄️ **PostgreSQL/Neon es opcional**: `psycopg` solo se necesita si defines
> `AEGIS_DATABASE_URL` (o `py main.py --db-url postgresql://…`). Sin él, el
> sistema funciona igual con **SQLite**, que es el motor por defecto.

---

## Instalación

La instalación se realiza con el instalador oficial, que crea la estructura de
carpetas, genera los parámetros globales, instala las dependencias y verifica el entorno:

```bash
# Windows (doble clic o desde terminal)
instalar.bat

# O directamente con Python
py instalar.py
```

### Opciones del instalador

| Opción | Descripción |
| --- | --- |
| `py instalar.py` | Instalación completa (estructura + parámetros + pip + verificación) |
| `py instalar.py --sin-dependencias` | No ejecuta pip; solo estructura, parámetros y verificación |
| `py instalar.py --comprobar` | Diagnóstico de solo lectura (no escribe ni instala nada) |
| `py instalar.py --restablecer` | Regenera `parametros_globales.json` y `datos/config.json` con los valores por defecto |
| `py instalar.py --camara` | Comprueba la cámara USB tras instalar |
| `py instalar.py --pruebas` | Ejecuta la suite `pytest` al finalizar |

Códigos de salida: `0` = correcto · `1` = error · `2` = completado con avisos.

### Parámetros globales del sistema

`parametros_globales.json` (raíz del proyecto) es el **archivo maestro de parámetros**:

- **`sistema`**: nombre, versión, idioma y nivel de registro del sistema.
- **`configuracion`**: semilla de `datos/config.json` con todo el esquema del sistema
  (cámara, detección, zona, alertas, proyector, IA y servidor).

El instalador lo valida (claves faltantes, desconocidas y tipos incorrectos) y lo usa
para **sembrar `datos/config.json` solo si esta no existe** — nunca pisa los ajustes del
usuario. Para restaurar los valores de fábrica: `py instalar.py --restablecer`.

---

## Arranque rápido

```bash
# 1. Instalar (estructura, parámetros globales y dependencias)
py instalar.py

# 2. Arrancar motor + servidor web
py main.py

# 3. Abrir la interfaz
#    http://127.0.0.1:5000
```

### Opciones de línea de comandos

| Opción | Descripción |
| --- | --- |
| `py main.py` | Motor en segundo plano + servidor web local |
| `py main.py --gui` | Añade la ventana de OpenCV con controles |
| `py main.py --sin-servidor` | Solo motor (sin interfaz web) |
| `py main.py --entrenar` | Entrena la IA con las muestras guardadas y sale |
| `py main.py --camara 1` | Índice de la cámara USB |
| `py main.py --rtsp rtsp://…` | Cámara IP (RTSP/HTTP) |
| `py main.py --archivo video.mp4` | Prueba con un vídeo (sin cámara) |
| `py main.py --metodo abs\|mog2\|knn` | Método de sustracción de fondo |
| `py main.py --puerto 8080` | Puerto del servidor web |
| `py main.py --sin-proyector` | Desactiva el dispositivo 2 |

### Teclas de la ventana de OpenCV (`--gui`)

| Tecla | Acción |
| --- | --- |
| `m` | Cambia el modo de vista (RGB+máscara / máscara / IR) |
| `r` | Recalibra el fondo de referencia |
| `s` | Guarda una captura manual de evidencia |
| `c` | Activa/desactiva el sonido de alerta |
| `e` | Captura una muestra de **persona** para la IA |
| `n` | Captura una muestra de **fondo** para la IA |
| `p` | Prueba el proyector |
| `q` / `ESC` | Sale |

---

## Interfaz web

| Página | Contenido |
| --- | --- |
| **Dashboard** (`index.html`) | Vídeo en vivo (MJPEG), FPS, latencia, % de movimiento, estado de la IA, registro de eventos y control del proyector |
| **Analíticas** (`analiticas.html`) | Totales, actividad por hora y distribución persona/objeto/falso positivo |
| **Eventos** (`eventos.html`) | Historial filtrable (tipo, fecha, hora y texto), exportación a CSV y descarga de evidencias |
| **Configuración** (`configuracion.html`) | Cámara, método de sustracción, detección, **zona del pasillo**, proyector, alertas y **entrenamiento de la IA** |

El sidebar muestra el estado en vivo: servidor, cámara, proyector, clasificador,
eventos del día y muestras del dataset.

Si la página se abre **sin servidor** (doble clic en `index.html`), el dashboard
funciona en *modo demostración* con la webcam local.

---

## API REST

| Método | Ruta | Descripción |
| --- | --- | --- |
| GET | `/api/salud` | Comprobación de vida del servicio |
| GET | `/api/estado` | Estado del motor, proyector e IA |
| GET | `/api/eventos` | Eventos con filtros (`limite`, `tipo`, `estado`, `desde`, `hasta`) |
| GET | `/api/eventos/<id>` | Un evento concreto |
| GET | `/api/eventos/<id>/captura` | Imagen de evidencia del evento |
| DELETE | `/api/eventos` | Limpia el historial |
| GET | `/api/estadisticas?dias=7` | Métricas para analíticas |
| GET/PUT | `/api/configuracion` | Lectura/escritura de la configuración |
| POST | `/api/configuracion/restablecer` | Restaura los valores por defecto |
| GET | `/api/proyector/estado` | Estado del dispositivo 2 |
| GET | `/api/proyector/monitores` | Monitores detectados |
| POST | `/api/proyector/probar` | Proyección manual de prueba |
| GET | `/api/ia/estado` | Muestras, modelo y precisión |
| POST | `/api/ia/entrenar` | Entrena el modelo propio (SVM) |
| POST | `/api/ia/muestra` | Captura una muestra (`persona` \| `fondo`) |
| DELETE | `/api/ia/muestras` | Vacía el dataset |
| GET | `/video_feed` | Stream MJPEG con HUD |

### Autenticación opcional de la API

Si defines `AEGIS_API_KEY` (o `settings.api_key`) antes de arrancar, todos los
endpoints `/api/*` y `/video_feed` exigen la clave:

- Cabecera `X-API-Key: <clave>` (también se acepta `Authorization: Bearer <clave>`).
- En el stream MJPEG también vale la consulta `?api_key=<clave>`.
- En la interfaz web: `API.establecerClave("...")` desde la consola del navegador
  (se guarda en `localStorage` y `api.js` la envía en cada petición).

Sin clave definida, la API sigue funcionando abierta en localhost (comportamiento
por defecto). Nota: `/datos/*` y los ficheros `.db`, `.env`, etc. están siempre
bloqueados.

---

## Entrenar la IA propia

La IA se entrena con las **propias muestras del sistema**, sin descargar datasets:

1. Deja el sistema vigilando: con `ia.auto_persona` activo guarda muestras de persona
   automáticamente (o pulsa **Capturar persona** en *Configuración*, o la tecla `e`).
2. Activa `ia.auto_fondo` o pulsa **Capturar fondo** para registrar escena vacía.
3. En **Configuración → Entrenamiento de la IA** pulsa **Entrenar modelo**.
4. Elige el modo `hibrido` (recomendado), `modelo` (solo SVM propio) u `hog` (preentrenado).

También desde terminal: `py main.py --entrenar`.

---

## Estructura del proyecto

```
├── main.py                  # Punto de entrada (CLI)
├── instalar.py              # Instalador: estructura + parámetros + pip + verificación
├── instalar.bat             # Lanzador de instalación para Windows (doble clic)
├── parametros_globales.json # Parámetros globales del sistema (semilla de config)
├── aegis/
│   ├── configuracion.py     # Configuración JSON con fusión profunda
│   ├── base_datos.py        # SQLite: eventos + muestras (hilo seguro)
│   ├── sustraccion.py       # abs / mog2 / knn + limpieza morfológica
│   ├── clasificador.py      # Filtro geométrico + HOG + SVM propio
│   ├── entrenamiento.py     # Entrenamiento y métricas del modelo
│   ├── motor.py             # Pipeline completo, ROI, eventos, HUD, evidencias
│   ├── proyector.py         # Dispositivo 2 (monitores Win32 + imagen de aviso)
│   ├── servidor.py          # Flask: API REST + MJPEG + archivos estáticos
│   └── rutas.py             # Rutas canónicas (datos/)
├── index.html / app.js      # Dashboard (modo servidor + respaldo local)
├── analiticas.html / .js    # Métricas y gráficos
├── eventos.html / .js       # Historial y exportación
├── configuracion.html / .js # Ajustes y entrenamiento de la IA
├── sidebar.js               # Estado en vivo del sidebar (todas las páginas)
├── style.css                # Estilo "SaaS Dark"
├── detector_movimiento.py   # Compatibilidad (modo básico, sin IA)
├── detector_personas.py     # Compatibilidad (modo personas)
├── tests/                   # Suite pytest (sin cámara, con frames sintéticos)
└── datos/                   # aegis.db · config.json · capturas/ · dataset/ · modelos/
```

> 📁 `datos/` guarda los datos en tiempo real (base de datos, capturas y muestras
> de entrenamiento). El `.gitignore` excluye todo ese contenido **salvo
> `datos/config.json`**: ni el historial ni las fotos se suben al repositorio.

---

## Pruebas de correcciones de código

```bash
py -m pytest
```

La suite es **100 % sin cámara y sin ventanas gráficos**: usa frames sintéticos,
bases de datos temporales y dobles (fakes) del clasificador y del proyector para
validar la lógica de negocio de forma determinista.

Si OpenCV no puede cargarse en el entorno (p. ej. una DLL bloqueada por política
de Windows), los módulos que dependen de `cv2` **se omiten automáticamente**
(`pytest.importorskip`) y el resto —BD, configuración e instalador— sigue
ejecutándose en verde.

---

## Solución de problemas

| Síntoma | Solución |
| --- | --- |
| `cv2.HOGDescriptor` o `cv2.ml` no existen | Instala `opencv-python<5` |
| `ImportError: DLL load failed ... cv2` (control de aplicaciones lo bloquea) | `pip install "opencv-python-headless>=4.12,<5"`: funciona sin modo `--gui` (servidor y tests OK) |
| `ImportError: DLL load failed ... psycopg` (control de aplicaciones lo bloquea) | Sin importancia si usas SQLite (por defecto): el sistema arranca igual y el instalador solo emite un aviso. Para PostgreSQL reinstala con `pip install --force-reinstall "psycopg[binary,pool]"` |
| La cámara no abre | Cierra Zoom/Teams o prueba `py main.py --camara 1` |
| Puerto 5000 ocupado | `py main.py --puerto 8080` |
| Errores de codificación en consola Windows | El `main.py` ya fuerza `errors="replace"`; actualiza el repositorio |
| La IA no confirma personas | Captura más muestras (`persona` y `fondo`) y reentrena |
| El proyector no aparece | Conecta el segundo monitor y revisa **Configuración → Proyector** |

---

## Referencias

- Blog Programar Fácil — *[Detección de movimiento con OpenCV y Python](https://programarfacil.com/blog/deteccion-de-movimiento-con-opencv-python/)*
- Vídeos: `aKH8P4ia5cA`, `V0BcfmUzAN4`, `2MId6_LI3ec` (absdiff/contornos, MOG/MOG2) e `Ysus8SYt0Ow` (KNN)
- Documentación de OpenCV: `cv2.absdiff`, `cv2.findContours`, `cv2.createBackgroundSubtractorMOG2/KNN`, `cv2.HOGDescriptor`, `cv2.ml.SVM`
