/**
 * =============================================================================
 * AEGIS VISION — SIDEBAR COMPARTIDO
 * Estado en vivo del sistema (servidor, cámara, proyector, IA y registros)
 * Se carga en todas las páginas junto al sidebar del sistema.
 * =============================================================================
 */

document.addEventListener("DOMContentLoaded", () => {
  const sideZoneName = document.getElementById("sideZoneName");
  const sideCamStatus = document.getElementById("sideCamStatus");
  const sideProjStatus = document.getElementById("sideProjStatus");
  const sideIaStatus = document.getElementById("sideIaStatus");
  const sideEventCount = document.getElementById("sideEventCount");
  const sideSampleCount = document.getElementById("sideSampleCount");
  const sideServerStatus = document.getElementById("sideServerStatus");
  const sideSearch = document.getElementById("sideSearch");

  let servidorDisponible = null; // null = desconocido

  function pintar(badge, texto, estado) {
    if (!badge) return;
    badge.textContent = texto;
    badge.classList.remove("ok", "off", "warn");
    if (estado) badge.classList.add(estado);
  }

  // -------------------------------------------------------------------------
  // Búsqueda: salta a la página de eventos con el texto escrito
  // -------------------------------------------------------------------------
  if (sideSearch) {
    sideSearch.addEventListener("keydown", (e) => {
      if (e.key !== "Enter") return;
      const q = sideSearch.value.trim();
      window.location.href = "eventos.html" + (q ? `?q=${encodeURIComponent(q)}` : "");
    });
  }

  // -------------------------------------------------------------------------
  // Estado del motor + proyector + clasificador
  // -------------------------------------------------------------------------
  async function refrescarEstado() {
    try {
      const datos = await API.get("/api/estado");

      if (servidorDisponible === false) {
        addLogServidor("Servidor local reconectado.", "ok");
      }
      servidorDisponible = true;
      pintar(sideServerStatus, "ONLINE", "ok");

      const camaraOk = datos.camara && datos.camara.abierta;
      pintar(sideCamStatus, camaraOk ? "ACTIVA" : "OFF", camaraOk ? "ok" : "off");

      const proyectando = datos.proyector && datos.proyector.proyectando;
      pintar(sideProjStatus, proyectando ? "ON" : "OFF", proyectando ? "ok" : "off");

      if (datos.ia) {
        if (datos.ia.modelo_cargado) {
          const precision = datos.ia.precision
            ? ` ${(datos.ia.precision * 100).toFixed(0)}%`
            : "";
          pintar(sideIaStatus, `${(datos.ia.modo || "ia").toUpperCase()}${precision}`, "ok");
        } else {
          pintar(sideIaStatus, "SIN MODELO", "warn");
        }
      }

      if (sideEventCount) sideEventCount.textContent = String(datos.eventos_hoy ?? 0);
      if (sideZoneName && datos.zona) {
        sideZoneName.textContent = datos.zona;
        sideZoneName.title = datos.zona;
      }
    } catch (err) {
      if (servidorDisponible !== false) {
        addLogServidor("Servidor local no disponible (modo demostración).", "off");
      }
      servidorDisponible = false;
      pintar(sideServerStatus, "OFFLINE", "off");
      pintar(sideCamStatus, "—", "off");
      pintar(sideProjStatus, "—", "off");
      pintar(sideIaStatus, "—", "off");
      // `false` = fallo para el planificador: aplica backoff exponencial
      return false;
    }
    return true;
  }

  // -------------------------------------------------------------------------
  // Dataset de entrenamiento (menos frecuente)
  // -------------------------------------------------------------------------
  async function refrescarMuestras() {
    if (!sideSampleCount) return;
    try {
      const datos = await API.get("/api/ia/estado");
      const m = (datos.ia && datos.ia.muestras) || {};
      sideSampleCount.textContent = `${m.persona ?? 0} / ${m.fondo ?? 0}`;
      sideSampleCount.title = `persona ${m.persona ?? 0} · fondo ${m.fondo ?? 0}`;
      return true;
    } catch (err) {
      // Sin servidor: se conserva el último valor y se aplica backoff
      return false;
    }
  }

  function addLogServidor(texto, clase) {
    if (window.AEGIS_LOG_SIDEBAR === texto) return;
    window.AEGIS_LOG_SIDEBAR = texto;
    if (typeof window.aegisLog === "function") {
      window.aegisLog(texto, clase === "off" ? "info" : "info");
    }
  }

  // -------------------------------------------------------------------------
  // Arranque (tareas del planificador compartido: ejecución inmediata y
  // backoff automático cuando el servidor no responde)
  // -------------------------------------------------------------------------
  API.programar("sidebar-estado", 4000, refrescarEstado, true);
  API.programar("sidebar-muestras", 15000, refrescarMuestras, true);
});
