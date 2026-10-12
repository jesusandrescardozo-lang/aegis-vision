/**
 * =============================================================================
 * AEGIS VISION — DASHBOARD DE SEGURIDAD
 * -----------------------------------------------------------------------------
 * Dos modos de operación:
 *
 *  1. MODO SERVIDOR (preferente): la página se sirve desde el motor Python
 *     (Flask). El vídeo sale por MJPEG (/video_feed) y toda la telemetría
 *     llega de la API REST (/api/estado, /api/eventos, /api/ia/...).
 *
 *  2. MODO LOCAL (respaldo): si no hay servidor, la página usa la webcam del
 *     navegador y un pipeline de visión propio en canvas para seguir siendo
 *     utilizable de forma autónoma.
 * =============================================================================
 */

document.addEventListener("DOMContentLoaded", () => {
  // Elementos DOM del Monitor y Cámara
  const webcamVideo = document.getElementById("webcamVideo");
  const displayCanvas = document.getElementById("displayCanvas");
  const ctx = displayCanvas ? displayCanvas.getContext("2d", { willReadFrequently: true }) : null;
  const videoOverlay = document.getElementById("videoOverlay");
  const videoAlert = document.getElementById("videoAlert");
  const liveBadge = document.getElementById("liveBadge");
  const liveFeed = document.getElementById("liveFeed");
  const modeBadge = document.getElementById("modeBadge");

  // Botón Principal y Controles
  const btnStartCamera = document.getElementById("btnStartCamera");
  const btnTestProjector = document.getElementById("btnTestProjector");
  const btnClearHistory = document.getElementById("btnClearHistory");

  // Métricas y Telemetría
  const metricFps = document.getElementById("metricFps");
  const metricLatency = document.getElementById("metricLatency");
  const pixelDiffPercent = document.getElementById("pixelDiffPercent");
  const pixelDiffBar = document.getElementById("pixelDiffBar");
  const systemStateTag = document.getElementById("systemStateTag");

  // Anillo de Estado
  const statusRing = document.getElementById("statusRing");
  const statusPercent = document.getElementById("statusPercent");
  const statusLabel = document.getElementById("statusLabel");
  const statusSublabel = document.getElementById("statusSublabel");
  const systemStatusBadge = document.getElementById("systemStatusBadge");
  const hudStatus = document.getElementById("hudStatus");

  // IA
  const iaModeBadge = document.getElementById("iaModeBadge");
  const iaPrecision = document.getElementById("iaPrecision");
  const iaSamples = document.getElementById("iaSamples");

  // Sensibilidad
  const sensitivitySlider = document.getElementById("sensitivitySlider");
  const sensitivityValue = document.getElementById("sensitivityValue");

  // Proyector
  const projectorStatus = document.getElementById("projectorStatus");
  const projectorState = document.getElementById("projectorState");

  // Historial de Actividad
  const activityList = document.getElementById("activityList");

  // =========================================================================
  // ESTADO COMPARTIDO
  // =========================================================================
  let modoServidor = null;          // true: API disponible | false: demo local
  let monitorServidor = false;      // stream MJPEG visible
  let avisoSinStream = false;
  const idsEventosVistos = new Set();
  let ultimoProyectando = null;

  // Estado del Motor local (modo navegador)
  let isRunning = false;
  let mediaStream = null;
  let animId = null;

  // Modelos de Fondo y Temporal (Doble Escala de Tiempo)
  let refFrameData = null;       // Fondo base adaptativo
  let prevFrameData = null;      // Fotograma anterior (t - 1)
  let staticCounter = null;      // Rastreo de píxeles estáticos

  // Contadores y Lógica de Confirmación
  let totalEvents = 0;
  let isPersonConfirmed = false;
  let framesWithPerson = 0;
  let framesWithoutPerson = 0;
  let alertCooldown = 0;

  // Sensibilidad
  let thresholdValue = sensitivitySlider ? parseInt(sensitivitySlider.value, 10) : 28;

  // Canvas Vectorial Reducido (160x120) para 60 FPS sin latencia
  const PROC_W = 160;
  const PROC_H = 120;
  const procCanvas = document.createElement("canvas");
  const procCtx = procCanvas.getContext("2d", { willReadFrequently: true });
  procCanvas.width = PROC_W;
  procCanvas.height = PROC_H;

  // Medición de FPS
  let frameCount = 0;
  let fpsTimer = performance.now();

  // Detector Facial Nativo de Navegador (si está disponible)
  let nativeFaceDetector = null;
  if ("FaceDetector" in window) {
    try {
      nativeFaceDetector = new window.FaceDetector({ fastMode: true, maxDetectedFaces: 2 });
    } catch (e) {
      nativeFaceDetector = null;
    }
  }

  // Sintetizador Web Audio API no bloqueante
  let audioCtx = null;
  function playAlertChime() {
    try {
      if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      if (audioCtx.state === "suspended") audioCtx.resume();

      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();

      osc.type = "sine";
      osc.frequency.setValueAtTime(660, audioCtx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(880, audioCtx.currentTime + 0.12);

      gain.gain.setValueAtTime(0.08, audioCtx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + 0.25);

      osc.connect(gain);
      gain.connect(audioCtx.destination);

      osc.start();
      osc.stop(audioCtx.currentTime + 0.25);
    } catch (e) {
      // Audio bloqueado
    }
  }

  // =========================================================================
  // UTILIDADES DE API (cliente central en api.js)
  // =========================================================================
  async function api(ruta, opciones = {}) {
    return API.solicitar(ruta, opciones);
  }

  async function probarServidor() {
    try {
      const ctrl = new AbortController();
      const limite = setTimeout(() => ctrl.abort(), 2500);
      const datos = await API.solicitar("/api/salud", { signal: ctrl.signal });
      clearTimeout(limite);
      return datos && datos.ok === true;
    } catch (e) {
      return false;
    }
  }

  // =========================================================================
  // MODO DE OPERACIÓN
  // =========================================================================
  function pintarModo(texto, clase) {
    if (!modeBadge) return;
    modeBadge.textContent = texto;
    modeBadge.classList.remove("servidor", "local");
    if (clase) modeBadge.classList.add(clase);
  }

  function activarModoServidor() {
    modoServidor = true;
    pintarModo("SERVIDOR LOCAL", "servidor");
    iniciarMonitorServidor();

    // Encuestas de telemetría (planificador compartido: backoff automático
    // si el motor se cae; con nombre fijo, registrar dos veces no duplica)
    API.programar("app-estado", 1000, consultarEstado, true);
    API.programar("app-eventos", 6000, consultarEventos, true);
    API.programar("app-ia", 15000, consultarIA, true);

    addLogEntry("Conectado al motor Aegis Vision (API + stream MJPEG).", "info");
  }

  function activarModoLocal() {
    modoServidor = false;
    pintarModo("DEMO LOCAL", "local");
    // Dejar de consultar el motor (antes los setInterval seguían activos
    // y envejecían sin control mientras el servidor seguía caído)
    API.detener("app-estado");
    API.detener("app-eventos");
    API.detener("app-ia");
    if (iaModeBadge) iaModeBadge.textContent = "Sin servidor";
    if (iaPrecision) iaPrecision.textContent = "—";
    addLogEntry(
      "Sin servidor: usa el botón para monitorear con la webcam de este equipo.",
      "info"
    );
  }

  async function iniciarServicio() {
    const disponible = await probarServidor();
    if (disponible) activarModoServidor();
    else activarModoLocal();
  }

  // =========================================================================
  // MODO SERVIDOR — STREAM MJPEG + TELEMETRÍA
  // =========================================================================
  function iniciarMonitorServidor() {
    if (!liveFeed) return;
    monitorServidor = true;
    liveFeed.style.display = "block";
    avisoSinStream = false;
    liveFeed.onerror = () => {
      if (avisoSinStream) return;
      avisoSinStream = true;
      addLogEntry("No se pudo abrir el stream de vídeo del motor.", "alert");
    };
    liveFeed.src = `/video_feed?t=${Date.now()}`;
    if (videoOverlay) videoOverlay.style.display = "none";
    if (liveBadge) liveBadge.style.display = "inline-block";
    if (systemStatusBadge) {
      systemStatusBadge.textContent = "Live";
      systemStatusBadge.className = "stat-badge live";
    }
    botonDetener();
    updateSystemState("connecting", "Conectando...", "Sincronizando con el motor");
  }

  function detenerMonitorServidor() {
    monitorServidor = false;
    if (liveFeed) {
      liveFeed.removeAttribute("src");
      liveFeed.style.display = "none";
    }
    if (videoOverlay) videoOverlay.style.display = "flex";
    if (liveBadge) liveBadge.style.display = "none";
    if (videoAlert) videoAlert.classList.remove("active");
    if (systemStatusBadge) {
      systemStatusBadge.textContent = "Standby";
      systemStatusBadge.className = "stat-badge";
    }
    botonIniciar();
    updateSystemState("inactive", "Monitor detenido", "El motor sigue vigilando");
    if (hudStatus) hudStatus.textContent = "MONITOR DETENIDO";
    addLogEntry("Monitor local detenido (la vigilancia continúa en el servidor).", "info");
  }

  function botonDetener() {
    if (!btnStartCamera) return;
    btnStartCamera.innerHTML = `
      <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
        <rect x="6" y="4" width="4" height="16"/>
        <rect x="14" y="4" width="4" height="16"/>
      </svg>
      <span>Detener Monitor</span>
    `;
    btnStartCamera.classList.add("active");
  }

  function botonIniciar() {
    if (!btnStartCamera) return;
    btnStartCamera.innerHTML = `
      <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
        <polygon points="5 3 19 12 5 21 5 3"/>
      </svg>
      <span>Iniciar Monitor</span>
    `;
    btnStartCamera.classList.remove("active");
  }

  async function consultarEstado() {
    let datos;
    try {
      datos = await api("/api/estado");
    } catch (e) {
      return false;   // fallo -> el planificador aplica backoff
    }

    // La tarjeta de IA y el proyector se actualizan siempre; la telemetría
    // de vídeo solo se pinta con el monitor en marcha.
    pintarTarjetaIA(datos);
    if (datos.proyector) {
      const proyectando = !!datos.proyector.proyectando;
      if (proyectando !== ultimoProyectando) {
        ultimoProyectando = proyectando;
        pintarProyector(proyectando);
      }
    }
    if (!monitorServidor) return;

    // Rendimiento
    if (metricFps) metricFps.textContent = `${(datos.fps ?? 0).toFixed(1)} FPS`;
    if (metricLatency) metricLatency.textContent = `${(datos.latencia_ms ?? 0).toFixed(1)} ms`;

    // Movimiento (% de píxeles en movimiento dentro de la zona)
    const pct = Number(datos.movimiento_pct ?? 0);
    if (pixelDiffPercent) pixelDiffPercent.textContent = `${pct.toFixed(1)}%`;
    if (pixelDiffBar) pixelDiffBar.style.width = `${Math.min(pct, 100)}%`;

    // Estado general
    const conSenal = datos.camara && datos.camara.abierta;
    if (hudStatus) {
      hudStatus.textContent = conSenal
        ? `SENSOR ACTIVO (${(datos.fps ?? 0).toFixed(0)} FPS)`
        : "SENSOR SIN SEÑAL";
    }

    if (datos.hay_persona) {
      updateSystemState("alert", "¡Persona Detectada!", "Movimiento humano confirmado");
      if (videoAlert) videoAlert.classList.add("active");
      pintarEstadoMovimiento("persona");
    } else if (datos.hay_movimiento) {
      updateSystemState("active", "Movimiento detectado", "Sin confirmación humana");
      if (videoAlert) videoAlert.classList.remove("active");
      pintarEstadoMovimiento("movimiento");
    } else {
      updateSystemState("active", "Vigilancia Activa", "Zona despejada");
      if (videoAlert) videoAlert.classList.remove("active");
      pintarEstadoMovimiento("despejado");
    }
  }

  function pintarTarjetaIA(datos) {
    if (!datos.ia) return;
    if (iaModeBadge) {
      if (datos.ia.modelo_cargado) {
        iaModeBadge.textContent = (datos.ia.modo || "hibrido").toUpperCase();
        iaModeBadge.className = "stat-badge live";
      } else {
        iaModeBadge.textContent = "SIN MODELO";
        iaModeBadge.className = "stat-badge";
      }
    }
    if (iaPrecision) {
      iaPrecision.textContent = datos.ia.precision != null
        ? `${(datos.ia.precision * 100).toFixed(1)}%`
        : "—";
    }
  }

  function pintarProyector(proyectando) {
    if (!projectorStatus || !projectorState) return;
    if (proyectando) {
      projectorStatus.textContent = "ON";
      projectorStatus.classList.add("live");
      projectorState.textContent = "Proyectando imagen...";
    } else {
      projectorStatus.textContent = "OFF";
      projectorStatus.classList.remove("live");
      projectorState.textContent = "En espera";
    }
  }

  async function consultarEventos() {
    let datos;
    try {
      datos = await api("/api/eventos?limite=20");
    } catch (e) {
      return false;   // fallo -> el planificador aplica backoff
    }
    const eventos = (datos && datos.eventos) || [];
    const nuevos = eventos.filter((ev) => !idsEventosVistos.has(ev.id));

    // Primer refresco: se marca todo el historial y se muestran los 6 últimos
    if (idsEventosVistos.size === 0) {
      eventos.forEach((ev) => idsEventosVistos.add(ev.id));
      eventos.slice(0, 6).reverse().forEach((ev) => registrarEventoEnLog(ev, false));
      return;
    }

    nuevos.slice().reverse().forEach((ev) => registrarEventoEnLog(ev));
    recortarLog();
  }

  function recortarLog() {
    if (!activityList) return;
    while (activityList.children.length > 25) {
      activityList.removeChild(activityList.lastChild);
    }
  }

  function registrarEventoEnLog(ev, marcar = true) {
    if (marcar) {
      idsEventosVistos.add(ev.id);
      if (idsEventosVistos.size > 500) {
        Array.from(idsEventosVistos).slice(0, 200)
          .forEach((id) => idsEventosVistos.delete(id));
      }
    }
    const hora = (ev.fecha || "").slice(11, 19) || new Date().toLocaleTimeString("es-ES");
    const confianza = Math.round((ev.confianza || 0) * 100);
    let texto;
    let tipoLog = "info";

    if (ev.tipo === "persona") {
      texto = `[${hora}] Persona detectada · ${confianza}% · ${ev.estado || "confirmado"}`;
      tipoLog = "alert";
    } else if (ev.estado === "descartado") {
      texto = `[${hora}] Movimiento descartado · ${confianza}% (objeto/sombra)`;
    } else {
      texto = `[${hora}] Movimiento detectado · ${confianza}%`;
    }

    addLogEntry(texto, tipoLog, true);
  }

  async function consultarIA() {
    let datos;
    try {
      datos = await api("/api/ia/estado");
    } catch (e) {
      return false;   // fallo -> el planificador aplica backoff
    }
    const muestras = (datos.ia && datos.ia.muestras) || {};
    if (iaSamples) {
      iaSamples.textContent = `${muestras.persona ?? 0} / ${muestras.fondo ?? 0}`;
    }
    const info = (datos.ia && datos.ia.clasificador) || {};
    if (info.precision_modelo != null && iaPrecision) {
      iaPrecision.textContent = `${(info.precision_modelo * 100).toFixed(1)}%`;
    }
    if (iaModeBadge && info.modelo_cargado) {
      iaModeBadge.textContent = (info.modo || "hibrido").toUpperCase();
      iaModeBadge.className = "stat-badge live";
    }
  }

  // =========================================================================
  // Control de Cámara e Inicialización
  // =========================================================================
  if (btnStartCamera) {
    btnStartCamera.addEventListener("click", () => {
      if (modoServidor) {
        if (!monitorServidor) iniciarMonitorServidor();
        else detenerMonitorServidor();
        return;
      }
      if (!isRunning) startCamera();
      else stopCamera();
    });
  }

  async function startCamera() {
    try {
      updateSystemState("connecting", "Conectando...", "Inicializando sensor de video");

      mediaStream = await navigator.mediaDevices.getUserMedia({
        video: {
          width: { ideal: 640 },
          height: { ideal: 480 },
          facingMode: "user"
        },
        audio: false
      });

      webcamVideo.srcObject = mediaStream;
      await webcamVideo.play();

      if (displayCanvas) {
        displayCanvas.width = webcamVideo.videoWidth || 640;
        displayCanvas.height = webcamVideo.videoHeight || 480;
      }

      isRunning = true;
      refFrameData = null;
      prevFrameData = null;
      staticCounter = new Uint8Array(PROC_W * PROC_H);
      framesWithPerson = 0;
      framesWithoutPerson = 0;
      isPersonConfirmed = false;

      if (videoOverlay) videoOverlay.style.display = "none";
      if (liveBadge) liveBadge.style.display = "inline-block";

      botonDetener();

      updateSystemState("active", "Vigilancia Activa", "Sistema monitoreando en tiempo real");
      if (systemStatusBadge) {
        systemStatusBadge.textContent = "Live";
        systemStatusBadge.className = "stat-badge live";
      }
      if (hudStatus) hudStatus.textContent = "SENSOR ACTIVO (LOCAL)";

      addLogEntry("Sensor conectado. Auto-calibración de fondo activa.", "info");

      requestAnimationFrame(visionPipeline);
    } catch (err) {
      console.error("Error al iniciar cámara:", err);
      addLogEntry("No se pudo acceder a la cámara web del navegador.", "alert");
      stopCamera();
    }
  }

  function stopCamera() {
    if (animId) cancelAnimationFrame(animId);
    if (mediaStream) {
      mediaStream.getTracks().forEach(t => t.stop());
      mediaStream = null;
    }

    isRunning = false;
    refFrameData = null;
    prevFrameData = null;
    staticCounter = null;
    if (webcamVideo) webcamVideo.srcObject = null;

    if (displayCanvas && ctx) {
      ctx.clearRect(0, 0, displayCanvas.width, displayCanvas.height);
    }
    if (videoOverlay) videoOverlay.style.display = "flex";
    if (liveBadge) liveBadge.style.display = "none";
    if (videoAlert) videoAlert.classList.remove("active");

    botonIniciar();

    updateSystemState("inactive", "Sistema Inactivo", "Inicia el monitor para comenzar");
    if (systemStatusBadge) {
      systemStatusBadge.textContent = "Standby";
      systemStatusBadge.className = "stat-badge";
    }
    if (hudStatus) hudStatus.textContent = "SENSOR DESCONECTADO";

    if (metricFps) metricFps.textContent = "0 FPS";
    if (metricLatency) metricLatency.textContent = "0 ms";
    if (pixelDiffPercent) pixelDiffPercent.textContent = "0.0%";
    if (pixelDiffBar) pixelDiffBar.style.width = "0%";
    pintarEstadoMovimiento("despejado");

    addLogEntry("Sensor detenido.", "info");
  }

  // =========================================================================
  // Control de Sensibilidad
  // =========================================================================
  let pendienteSensibilidad = null;

  if (sensitivitySlider) {
    sensitivitySlider.addEventListener("input", (e) => {
      thresholdValue = parseInt(e.target.value, 10);
      if (sensitivityValue) sensitivityValue.textContent = thresholdValue;

      // Con servidor: se guarda en la configuración del motor (con rebote)
      if (modoServidor) {
        clearTimeout(pendienteSensibilidad);
        pendienteSensibilidad = setTimeout(async () => {
          try {
            await api("/api/configuracion", {
              method: "PUT",
              body: JSON.stringify({ deteccion: { sensibilidad: thresholdValue } }),
            });
            addLogEntry(`Sensibilidad del motor ajustada a ${thresholdValue}.`, "info");
          } catch (err) {
            addLogEntry("No se pudo guardar la sensibilidad en el motor.", "alert");
          }
        }, 700);
      }
    });
  }

  // =========================================================================
  // PIPELINE DE VISIÓN ADAPTATIVO (respaldo sin servidor)
  // =========================================================================
  async function visionPipeline(timestamp) {
    if (!isRunning) return;
    const t0 = performance.now();

    // Medición de FPS
    frameCount++;
    if (timestamp - fpsTimer >= 1000) {
      if (metricFps) metricFps.textContent = `${frameCount.toFixed(0)} FPS`;
      frameCount = 0;
      fpsTimer = timestamp;
    }

    // 1. Extraer fotograma a escala reducida (160x120)
    procCtx.drawImage(webcamVideo, 0, 0, PROC_W, PROC_H);
    const procImgData = procCtx.getImageData(0, 0, PROC_W, PROC_H);
    const rawRgba = procImgData.data;
    const grayBuffer = toGrayscale(rawRgba);

    const totalPixels = PROC_W * PROC_H;

    // 2. Calibración inicial automática (Fondo base)
    if (!refFrameData) {
      refFrameData = new Uint8Array(grayBuffer);
      prevFrameData = new Uint8Array(grayBuffer);
      animId = requestAnimationFrame(visionPipeline);
      return;
    }

    // 3. Diferenciación en Doble Escala Temporal:
    //    - dRef: diferencia con el fondo base
    //    - dTemp: movimiento activo entre fotogramas consecutivos (t vs t-1)
    let diffRefCount = 0;
    let dynamicMotionCount = 0;
    let minX = PROC_W, minY = PROC_H, maxX = 0, maxY = 0;

    for (let i = 0; i < totalPixels; i++) {
      const g = grayBuffer[i];
      const dRef = Math.abs(g - refFrameData[i]);
      const dTemp = prevFrameData ? Math.abs(g - prevFrameData[i]) : 0;

      if (dRef > thresholdValue) {
        diffRefCount++;
        const px = i % PROC_W;
        const py = Math.floor(i / PROC_W);

        if (px < minX) minX = px;
        if (px > maxX) maxX = px;
        if (py < minY) minY = py;
        if (py > maxY) maxY = py;

        if (dTemp > 5) {
          dynamicMotionCount++;
          staticCounter[i] = 0;
        } else {
          // Píxel estático diferente al fondo (por ejemplo la silla al salirte)
          staticCounter[i]++;
          // AUTO-ABSORCIÓN: Si permanece quieto por ~15 frames (0.25s),
          // absorbe el fondo de inmediato para no detectarlo como persona
          if (staticCounter[i] > 15) {
            refFrameData[i] = g;
            staticCounter[i] = 0;
          }
        }
      } else {
        staticCounter[i] = 0;
        // Adaptación gradual continua a cambios de iluminación ambiente
        refFrameData[i] = (refFrameData[i] * 98 + g * 2) / 100;
      }
    }

    const refChangePct = (diffRefCount / totalPixels) * 100;
    const dynamicMotionPct = (dynamicMotionCount / totalPixels) * 100;

    // 4. Verificación de Persona vs Objeto
    let personFoundThisFrame = false;
    let personBox = null;

    // 4A. Detector Facial Nativo (100% certeza de humano si está disponible)
    if (nativeFaceDetector && frameCount % 3 === 0) {
      try {
        const detectedFaces = await nativeFaceDetector.detect(webcamVideo);
        if (detectedFaces && detectedFaces.length > 0) {
          personFoundThisFrame = true;
          const f = detectedFaces[0].boundingBox;
          const scaleX = displayCanvas.width / webcamVideo.videoWidth;
          const scaleY = displayCanvas.height / webcamVideo.videoHeight;
          const fx = f.x * scaleX;
          const fy = f.y * scaleY;
          const fw = f.width * scaleX;
          const fh = f.height * scaleY;

          personBox = {
            x: Math.max(0, fx - fw * 0.4),
            y: Math.max(0, fy - fh * 0.1),
            w: Math.min(displayCanvas.width, fw * 1.8),
            h: Math.min(displayCanvas.height, fh * 3.2),
            method: "Face+Torso AI"
          };
        }
      } catch (e) {
        // Fallback a biométrica
      }
    }

    // 4B. Heurística Biométrica Corporal
    if (!personFoundThisFrame && diffRefCount > 0 && maxX > minX && maxY > minY) {
      const boxW = maxX - minX;
      const boxH = maxY - minY;
      const aspectRatio = boxW / boxH;

      // Proporciones humanas de torso/cabeza en cámara de laptop:
      const hasHumanProportions = (boxH >= PROC_H * 0.22) && (aspectRatio >= 0.28 && aspectRatio <= 1.35);
      const hasLivingMotion = (dynamicMotionPct >= 0.35) || (dynamicMotionCount > 40);

      // Verificación de tonalidad piel en la parte superior (rostro/cuello)
      let skinMatchCount = 0;
      let sampledPixels = 0;
      const topLimit = minY + Math.floor(boxH * 0.45);
      for (let y = minY; y <= topLimit; y += 2) {
        for (let x = minX; x <= maxX; x += 2) {
          const idx = (y * PROC_W + x) * 4;
          const r = rawRgba[idx];
          const g = rawRgba[idx + 1];
          const b = rawRgba[idx + 2];
          sampledPixels++;
          if (r > 60 && g > 40 && b > 20 && r > g && r > b && (r - g) > 12) {
            skinMatchCount++;
          }
        }
      }
      const skinRatio = sampledPixels > 0 ? (skinMatchCount / sampledPixels) : 0;

      if (hasHumanProportions && (hasLivingMotion || skinRatio > 0.15)) {
        personFoundThisFrame = true;
        const scaleX = displayCanvas.width / PROC_W;
        const scaleY = displayCanvas.height / PROC_H;
        personBox = {
          x: minX * scaleX,
          y: minY * scaleY,
          w: (maxX - minX) * scaleX,
          h: (maxY - minY) * scaleY,
          method: "Biométrica"
        };
      }
    }

    // 5. CALIBRACIÓN AUTOMÁTICA AL SALIR DE LA CÁMARA
    if (personFoundThisFrame) {
      framesWithPerson++;
      framesWithoutPerson = 0;
    } else {
      framesWithoutPerson++;
      framesWithPerson = Math.max(0, framesWithPerson - 1);

      if (framesWithoutPerson >= 6 && refChangePct > 1.2 && dynamicMotionPct < 0.25) {
        refFrameData.set(grayBuffer);
        diffRefCount = 0;
        minX = PROC_W; minY = PROC_H; maxX = 0; maxY = 0;
      }
    }

    isPersonConfirmed = framesWithPerson >= 3;

    // 6. Renderizar Video en Vivo en el Canvas Principal
    if (displayCanvas && ctx) {
      ctx.drawImage(webcamVideo, 0, 0, displayCanvas.width, displayCanvas.height);

      // 7. Dibujar Bounding Box Inteligente si hay Persona Confirmada
      if (isPersonConfirmed && personBox) {
        if (videoAlert) videoAlert.classList.add("active");
        updateSystemState("alert", "¡Persona Detectada!", "Objetivo confirmado en cámara");
        pintarEstadoMovimiento("persona");

        const bx = personBox.x;
        const by = personBox.y;
        const bw = personBox.w;
        const bh = personBox.h;

        // Caja principal estilizada (Rosa Neón)
        ctx.strokeStyle = "#ff4d6a";
        ctx.lineWidth = 2.5;
        ctx.strokeRect(bx, by, bw, bh);

        // Esquinas blancas de alta precisión
        const cornerSize = Math.min(18, bw * 0.2, bh * 0.2);
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 3;

        ctx.beginPath();
        ctx.moveTo(bx, by + cornerSize); ctx.lineTo(bx, by); ctx.lineTo(bx + cornerSize, by);
        ctx.stroke();

        ctx.beginPath();
        ctx.moveTo(bx + bw - cornerSize, by); ctx.lineTo(bx + bw, by); ctx.lineTo(bx + bw, by + cornerSize);
        ctx.stroke();

        ctx.beginPath();
        ctx.moveTo(bx, by + bh - cornerSize); ctx.lineTo(bx, by + bh); ctx.lineTo(bx + cornerSize, by + bh);
        ctx.stroke();

        ctx.beginPath();
        ctx.moveTo(bx + bw - cornerSize, by + bh); ctx.lineTo(bx + bw, by + bh); ctx.lineTo(bx + bw, by + bh - cornerSize);
        ctx.stroke();

        // Etiqueta HUD de Persona sobre el objetivo
        ctx.fillStyle = "#ff4d6a";
        const tagW = 160;
        const tagH = 22;
        ctx.fillRect(bx, Math.max(0, by - tagH), tagW, tagH);
        ctx.fillStyle = "#ffffff";
        ctx.font = "bold 11px 'Plus Jakarta Sans', monospace";
        ctx.fillText(`PERSONA [${dynamicMotionPct.toFixed(1)}% VIVO]`, bx + 6, Math.max(15, by - 7));

        // Registrar evento y reproducir sonido suave
        if (alertCooldown <= 0) {
          totalEvents++;
          addLogEntry(`Persona detectada en cámara (${dynamicMotionPct.toFixed(1)}% dinamismo)`, "alert");
          playAlertChime();
          activateProjectorAuto();
          alertCooldown = 50; // Intervalo de enfriamiento para no saturar
        }
      } else {
        if (videoAlert) videoAlert.classList.remove("active");
        updateSystemState("active", "Vigilancia Activa", "Escena despejada • Auto-calibrando");
        pintarEstadoMovimiento("despejado");
      }
    }

    if (alertCooldown > 0) alertCooldown--;

    // 8. Medición de Latencia y Telemetría
    const latency = performance.now() - t0;
    if (metricLatency) metricLatency.textContent = `${latency.toFixed(1)} ms`;
    if (pixelDiffPercent) pixelDiffPercent.textContent = `${dynamicMotionPct.toFixed(1)}%`;
    if (pixelDiffBar) pixelDiffBar.style.width = `${Math.min(dynamicMotionPct * 12, 100)}%`;

    // 9. Guardar fotograma actual para la siguiente comparación temporal
    if (!prevFrameData) prevFrameData = new Uint8Array(totalPixels);
    prevFrameData.set(grayBuffer);

    animId = requestAnimationFrame(visionPipeline);
  }

  // =========================================================================
  // Funciones Auxiliares
  // =========================================================================

  function toGrayscale(rgba) {
    const gray = new Uint8Array(rgba.length / 4);
    for (let i = 0, j = 0; i < rgba.length; i += 4, j++) {
      gray[j] = (rgba[i] * 38 + rgba[i + 1] * 75 + rgba[i + 2] * 15) >> 7;
    }
    return gray;
  }

  function pintarEstadoMovimiento(estado) {
    if (!systemStateTag) return;
    const estados = {
      persona: ["Persona Presente", "alert"],
      movimiento: ["Movimiento", "warn"],
      despejado: ["Despejado", ""],
    };
    const [texto, clase] = estados[estado] || estados.despejado;
    systemStateTag.textContent = texto;
    systemStateTag.className = `stat-tag ${clase}`.trim();
  }

  function updateSystemState(type, label, sublabel) {
    if (statusLabel) statusLabel.textContent = label;
    if (statusSublabel) statusSublabel.textContent = sublabel;

    const colors = {
      inactive: "#6b7b96",
      connecting: "#ffb400",
      active: "#00d47e",
      alert: "#ff4d6a"
    };

    const color = colors[type] || colors.inactive;
    if (statusRing) {
      statusRing.style.background = `conic-gradient(${color} 100%, var(--color-bg-active) 0%)`;
    }
    if (statusPercent) {
      statusPercent.textContent = type === "active" ? "100%" : (type === "alert" ? "ALERTA" : (type === "connecting" ? "···" : "0%"));
      statusPercent.style.color = color;
    }
  }

  function addLogEntry(text, type = "info", sinHora = false) {
    if (!activityList) return;
    const time = new Date().toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    const emptyState = activityList.querySelector(".log-empty");
    if (emptyState) emptyState.remove();

    const row = document.createElement("div");
    row.className = `log-row ${type === "alert" ? "alert-row" : ""} ${sinHora ? "sin-hora" : ""}`;
    if (sinHora) {
      row.innerHTML = '<span class="log-msg"></span>';
    } else {
      row.innerHTML = `
        <span class="log-time">[${time}]</span>
        <span class="log-msg"></span>
      `;
    }
    row.querySelector(".log-msg").textContent = text;

    activityList.insertBefore(row, activityList.firstChild);

    while (activityList.children.length > 25) {
      activityList.removeChild(activityList.lastChild);
    }
  }

  // Compartido con sidebar.js
  window.aegisLog = addLogEntry;

  // Limpiar Historial
  if (btnClearHistory) {
    btnClearHistory.addEventListener("click", async () => {
      if (modoServidor) {
        const borrar = window.confirm(
          "¿Borrar todos los eventos registrados en la base de datos?"
        );
        if (!borrar) return;
        try {
          const datos = await api("/api/eventos", { method: "DELETE" });
          addLogEntry(`Historial borrado (${datos.borrados} eventos).`, "info");
        } catch (err) {
          addLogEntry("No se pudo borrar el historial.", "alert");
          return;
        }
        idsEventosVistos.clear();
      }
      if (activityList) {
        activityList.innerHTML = '<div class="log-empty">Sin actividad reciente</div>';
      }
      totalEvents = 0;
    });
  }

  // Función del Proyector
  function activateProjectorAuto() {
    if (!projectorStatus || !projectorState) return;
    projectorStatus.textContent = "ON";
    projectorStatus.classList.add("live");
    projectorState.textContent = "Proyectando imagen...";

    setTimeout(() => {
      if (modoServidor) return; // el servidor manda el estado real
      pintarProyector(false);
    }, 10000);
  }

  if (btnTestProjector) {
    btnTestProjector.addEventListener("click", async () => {
      if (modoServidor) {
        try {
          await api("/api/proyector/probar", { method: "POST" });
          addLogEntry("Proyección de prueba activada.", "info");
          pintarProyector(true);
          consultarEstado();
        } catch (err) {
          const mensaje = err.message || "error desconocido";
          addLogEntry(`Proyector: ${mensaje}`, "alert");
        }
        return;
      }
      activateProjectorAuto();
      addLogEntry("Proyector activado manualmente (modo demostración).", "info");
    });
  }

  // =========================================================================
  // Arranque
  // =========================================================================
  iniciarServicio();
});
