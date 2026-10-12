/**
 * =============================================================================
 * AEGIS VISION — PÁGINA DE ANALÍTICAS
 * Métricas y estadísticas del sistema de detección
 * -----------------------------------------------------------------------------
 * Los datos llegan de /api/estadisticas (SQLite). Sin servidor se mantienen
 * valores de ejemplo para que la página no aparezca vacía.
 * =============================================================================
 */

document.addEventListener("DOMContentLoaded", () => {
  // Elementos del DOM
  const totalEvents = document.getElementById("totalEvents");
  const totalPersons = document.getElementById("totalPersons");
  const activeTime = document.getElementById("activeTime");
  const avgPerHour = document.getElementById("avgPerHour");

  // =========================================================================
  // DATOS (ejemplo mientras no hay conexión con el motor)
  // =========================================================================
  const systemData = {
    totalEvents: 156,
    totalPersons: 89,
    activasHoy: 0,
    horaActual: new Date().getHours(),
    conServidor: null,
    segundosActivos: 0,
    porHora: [2, 1, 0, 0, 1, 3, 8, 15, 22, 18, 12, 10, 14, 16, 12, 8, 6, 9, 14, 18, 12, 8, 5, 3],
    distribucion: [
      { label: "Personas", value: 89, color: "#3b82f6" },
      { label: "Objetos", value: 45, color: "#8b5cf6" },
      { label: "Falsos Positivos", value: 22, color: "#ec4899" },
    ],
  };

  // =========================================================================
  // CARGA DE ESTADÍSTICAS
  // =========================================================================
  async function cargarEstadisticas() {
    try {
      const datos = await API.get("/api/estadisticas?dias=7");
      if (!datos.ok) throw new Error("respuesta inválida");

      systemData.conServidor = true;
      systemData.totalEvents = datos.total;
      systemData.totalPersons = datos.personas;
      systemData.porHora = datos.por_hora;
      systemData.activasHoy = (datos.por_dia && datos.por_dia.length)
        ? datos.por_dia[datos.por_dia.length - 1].total
        : 0;
      systemData.distribucion = [
        { label: "Personas", value: datos.personas, color: "#3b82f6" },
        { label: "Objetos", value: datos.objetos, color: "#8b5cf6" },
        { label: "Falsos Positivos", value: datos.falsos_positivos, color: "#ec4899" },
      ];
      systemData.horaActual = new Date().getHours();

      updateMetrics();
      drawActivityChart();
      drawDistributionChart();
      return true;
    } catch (err) {
      // Sin servidor: se conservan los valores de ejemplo (y hay backoff)
      systemData.conServidor = false;
      return false;
    }
  }

  async function cargarTiempoActivo() {
    try {
      const datos = await API.get("/api/estado");
      if (datos.fps > 0 && datos.frames_procesados > 0) {
        systemData.segundosActivos = datos.frames_procesados / datos.fps;
      }
      return true;
    } catch (err) {
      // Sin servidor: se usa el contador local (y hay backoff)
      return false;
    }
  }

  // =========================================================================
  // ACTUALIZAR MÉTRICAS
  // =========================================================================
  function updateMetrics() {
    if (totalEvents) totalEvents.textContent = systemData.totalEvents;
    if (totalPersons) totalPersons.textContent = systemData.totalPersons;

    // Media por hora de la jornada de hoy (evita divisiones por cero)
    const horasTranscurridas = Math.max(1, systemData.horaActual + 1);
    const avg = (systemData.activasHoy / horasTranscurridas).toFixed(1);
    if (avgPerHour) avgPerHour.textContent = avg;

    const total = Math.floor(systemData.segundosActivos);
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const seconds = total % 60;
    if (activeTime) {
      activeTime.textContent = `${String(hours).padStart(2, "0")}:`
        + `${String(minutes).padStart(2, "0")}:`
        + `${String(seconds).padStart(2, "0")}`;
    }
  }

  // =========================================================================
  // GRÁFICO DE ACTIVIDAD POR HORA
  // =========================================================================
  function drawActivityChart() {
    const canvas = document.getElementById("activityChart");
    if (!canvas) return;

    const ctx = canvas.getContext("2d");
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();

    canvas.width = rect.width * dpr;
    canvas.height = rect.height * dpr;
    ctx.scale(dpr, dpr);

    const width = rect.width;
    const height = rect.height;
    const padding = 40;

    const data = systemData.porHora;
    const maxValue = Math.max(1, ...data);
    const barWidth = (width - padding * 2) / data.length;

    ctx.clearRect(0, 0, width, height);

    // Eje horizontal de referencia
    ctx.strokeStyle = "#e6e9f0";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padding, height - padding);
    ctx.lineTo(width - padding, height - padding);
    ctx.stroke();

    data.forEach((value, index) => {
      const barHeight = (value / maxValue) * (height - padding * 2);
      const x = padding + index * barWidth;
      const y = height - padding - barHeight;

      const gradient = ctx.createLinearGradient(x, y, x, height - padding);
      gradient.addColorStop(0, "#3b82f6");
      gradient.addColorStop(1, "#8b5cf6");

      ctx.fillStyle = gradient;
      ctx.beginPath();
      ctx.roundRect(x + 2, y, Math.max(1, barWidth - 4), Math.max(barHeight, value > 0 ? 2 : 0), 4);
      ctx.fill();

      if (index % 4 === 0) {
        ctx.fillStyle = "#8b96a8";
        ctx.font = "10px Inter";
        ctx.textAlign = "center";
        ctx.fillText(`${index}:00`, x + barWidth / 2, height - padding + 15);
      }
    });

    // Línea de tendencia
    ctx.strokeStyle = "#ec4899";
    ctx.lineWidth = 2;
    ctx.beginPath();

    data.forEach((value, index) => {
      const x = padding + index * barWidth + barWidth / 2;
      const y = height - padding - (value / maxValue) * (height - padding * 2);
      if (index === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });

    ctx.stroke();
  }

  // =========================================================================
  // GRÁFICO DE DISTRIBUCIÓN (DONUT)
  // =========================================================================
  function drawDistributionChart() {
    const canvas = document.getElementById("distributionChart");
    if (!canvas) return;

    const ctx = canvas.getContext("2d");
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();

    canvas.width = rect.width * dpr;
    canvas.height = rect.height * dpr;
    ctx.scale(dpr, dpr);

    const centerX = rect.width / 2;
    const centerY = rect.height / 2;
    const radius = Math.min(centerX, centerY) - 30;
    const innerRadius = radius * 0.6;

    const data = systemData.distribucion;
    const total = data.reduce((sum, item) => sum + item.value, 0);
    let currentAngle = -Math.PI / 2;

    ctx.clearRect(0, 0, rect.width, rect.height);

    if (total === 0) {
      ctx.fillStyle = "#e6e9f0";
      ctx.beginPath();
      ctx.arc(centerX, centerY, radius, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = "#8b96a8";
      ctx.font = "13px Inter";
      ctx.textAlign = "center";
      ctx.fillText("Sin eventos registrados", centerX, centerY);
      return;
    }

    data.forEach((item) => {
      if (item.value <= 0) return;
      const sliceAngle = (item.value / total) * Math.PI * 2;

      ctx.beginPath();
      ctx.moveTo(centerX, centerY);
      ctx.arc(centerX, centerY, radius, currentAngle, currentAngle + sliceAngle);
      ctx.closePath();
      ctx.fillStyle = item.color;
      ctx.fill();

      const labelAngle = currentAngle + sliceAngle / 2;
      const labelX = centerX + Math.cos(labelAngle) * (radius + 20);
      const labelY = centerY + Math.sin(labelAngle) * (radius + 20);

      ctx.fillStyle = "#576275";
      ctx.font = "11px Inter";
      ctx.textAlign = "center";
      ctx.fillText(`${item.label} ${item.value}`, labelX, labelY);

      currentAngle += sliceAngle;
    });

    ctx.beginPath();
    ctx.arc(centerX, centerY, innerRadius, 0, Math.PI * 2);
    ctx.fillStyle = "#ffffff";
    ctx.fill();

    ctx.fillStyle = "#1e2532";
    ctx.font = "bold 28px Inter";
    ctx.textAlign = "center";
    ctx.fillText(total.toString(), centerX, centerY - 5);

    ctx.fillStyle = "#8b96a8";
    ctx.font = "12px Inter";
    ctx.fillText("Total Eventos", centerX, centerY + 15);
  }

  // =========================================================================
  // INICIALIZACIÓN
  // =========================================================================
  function init() {
    updateMetrics();
    drawActivityChart();
    drawDistributionChart();

    cargarEstadisticas();
    cargarTiempoActivo();

    // Reloj local de actividad (no depende de la red)
    API.programar("analiticas-reloj", 1000, () => {
      systemData.segundosActivos += 1;
      updateMetrics();
    });

    // Re-sincroniza con el motor (tiempo activo y nuevos eventos).
    // Siempre reintenta: cuando el motor vuelve, la página se recupera sola.
    API.programar("analiticas-refresco", 30000, async () => {
      await cargarTiempoActivo();
      return cargarEstadisticas();
    });

    window.addEventListener("resize", () => {
      drawActivityChart();
      drawDistributionChart();
    });
  }

  init();
});
