/**
 * =============================================================================
 * AEGIS VISION — PÁGINA DE EVENTOS
 * Historial y gestión de eventos de detección
 * -----------------------------------------------------------------------------
 * Los datos salen de la API REST del motor (/api/eventos). Si no hay servidor
 * (página abierta directamente desde el disco) se usan datos de ejemplo para
 * que la interfaz siga siendo navegable.
 * =============================================================================
 */

document.addEventListener("DOMContentLoaded", () => {
  // Elementos del DOM
  const eventsTableBody = document.getElementById("eventsTableBody");
  const eventCount = document.getElementById("eventCount");
  const btnExport = document.getElementById("btnExport");
  const btnFilter = document.getElementById("btnFilter");

  // Filtros
  const filterType = document.getElementById("filterType");
  const filterDate = document.getElementById("filterDate");
  const filterStartTime = document.getElementById("filterStartTime");
  const filterEndTime = document.getElementById("filterEndTime");
  const filterText = document.getElementById("filterText");

  // Estado
  const MAX_FILAS = 200;
  let allEvents = [];
  let filteredEvents = [];
  let conServidor = null;

  const TIPOS = {
    person: "Persona",
    motion: "Movimiento",
    false: "Falso Positivo",
  };
  const ESTADOS = {
    confirmed: "Confirmado",
    pending: "Pendiente",
    dismissed: "Descartado",
  };

  // =========================================================================
  // CONVERSIÓN DE LA API AL MODELO DE LA TABLA
  // =========================================================================
  function desdeApi(ev) {
    const tipo = ev.tipo === "persona" ? "person" : "motion";
    const descartado = ev.estado === "descartado";
    // Un movimiento sin confirmación humana se muestra como falso positivo
    const tipoUi = tipo === "motion" && descartado ? "false" : tipo;
    const estadoUi = ev.estado === "descartado" ? "dismissed"
      : ev.estado === "pendiente" ? "pending" : "confirmed";
    const fecha = (ev.fecha || "").slice(0, 10);
    const hora = (ev.fecha || "").slice(11, 19);

    return {
      id: ev.id,
      codigo: `EV-${String(ev.id).padStart(4, "0")}`,
      date: fecha,
      time: hora,
      type: tipoUi,
      typeLabel: TIPOS[tipoUi],
      confidence: Number(ev.confianza || 0),
      status: estadoUi,
      statusLabel: ESTADOS[estadoUi],
      description: ev.descripcion || "Sin descripción",
      zona: ev.zona || "",
      personas: ev.personas || 0,
      captura: ev.captura || "",
    };
  }

  // =========================================================================
  // DATOS DE EJEMPLO (respaldo sin servidor)
  // =========================================================================
  function generateSampleEvents() {
    const events = [];
    const types = ["person", "motion", "false"];

    for (let i = 1; i <= 60; i++) {
      const date = new Date();
      date.setDate(date.getDate() - Math.floor(Math.random() * 30));
      date.setHours(Math.floor(Math.random() * 24), Math.floor(Math.random() * 60));

      const type = types[Math.floor(Math.random() * types.length)];
      const status = type === "person" ? "confirmed" : Math.random() > 0.5 ? "dismissed" : "pending";

      events.push({
        id: `EVT-${String(i).padStart(4, "0")}`,
        codigo: `EVT-${String(i).padStart(4, "0")}`,
        date: date.toISOString().split("T")[0],
        time: date.toTimeString().slice(0, 8),
        type: type,
        typeLabel: TIPOS[type],
        confidence: Math.random() * 0.4 + 0.6,
        status: status,
        statusLabel: ESTADOS[status],
        description: type === "person"
          ? "Persona detectada en la zona vigilada"
          : "Movimiento sin confirmación humana",
        zona: "Pasillo de acceso",
        personas: type === "person" ? 1 : 0,
        captura: "",
      });
    }

    return events.sort((a, b) =>
      new Date(b.date + " " + b.time) - new Date(a.date + " " + a.time));
  }

  // =========================================================================
  // CARGA DE DATOS
  // =========================================================================
  async function cargarEventos() {
    const params = new URLSearchParams(window.location.search);
    if (params.get("q") && filterText) filterText.value = params.get("q");

    let exito = true;
    try {
      const datos = await API.get("/api/eventos?limite=500");
      if (!datos.ok) throw new Error("respuesta inválida");

      conServidor = true;
      allEvents = (datos.eventos || []).map(desdeApi);
      if (eventCount) eventCount.textContent = `${datos.total} eventos en la BD`;
    } catch (err) {
      exito = false;
      conServidor = false;
      allEvents = generateSampleEvents();
      if (eventCount) eventCount.textContent = "Sin servidor · datos de ejemplo";
    }

    applyFilters();
    return exito;   // false = fallo para el planificador (backoff)
  }

  // =========================================================================
  // RENDERIZAR TABLA
  // =========================================================================
  function renderEvents() {
    if (!eventsTableBody) return;

    const pageEvents = filteredEvents.slice(0, MAX_FILAS);

    eventsTableBody.innerHTML = pageEvents.map((event) => `
      <tr>
        <td class="event-id">${event.codigo}</td>
        <td>${formatDate(event.date)}</td>
        <td>${event.time || "--:--:--"}</td>
        <td><span class="event-type ${event.type}">${event.typeLabel}</span></td>
        <td>${(event.confidence * 100).toFixed(0)}%</td>
        <td><span class="event-status ${event.status}">${event.statusLabel}</span></td>
        <td class="event-actions">
          <button class="event-action-btn" title="Ver" data-accion="ver" data-id="${event.id}">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/>
              <circle cx="12" cy="12" r="3"/>
            </svg>
          </button>
          <button class="event-action-btn" title="Descargar" data-accion="descargar" data-id="${event.id}">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
              <polyline points="7 10 12 15 17 10"/>
              <line x1="12" y1="15" x2="12" y2="3"/>
            </svg>
          </button>
        </td>
      </tr>
    `).join("");

    if (eventCount) {
      const extra = filteredEvents.length > MAX_FILAS
        ? ` (mostrando ${MAX_FILAS})`
        : "";
      eventCount.textContent = conServidor === false
        ? "Sin servidor · datos de ejemplo"
        : `${filteredEvents.length} eventos${extra}`;
    }

    eventsTableBody.querySelectorAll("button[data-accion]").forEach((boton) => {
      boton.addEventListener("click", () => {
        const id = boton.dataset.id;
        if (boton.dataset.accion === "ver") viewEvent(id);
        else downloadEvent(id);
      });
    });
  }

  // =========================================================================
  // FUNCIONES DE APOYO
  // =========================================================================
  function formatDate(dateStr) {
    if (!dateStr) return "—";
    const date = new Date(dateStr + "T00:00:00");
    if (Number.isNaN(date.getTime())) return dateStr;
    return date.toLocaleDateString("es-ES", { day: "2-digit", month: "short", year: "numeric" });
  }

  function applyFilters() {
    const typeValue = filterType ? filterType.value : "all";
    const dateValue = filterDate ? filterDate.value : "";
    const startTimeValue = filterStartTime ? filterStartTime.value : "";
    const endTimeValue = filterEndTime ? filterEndTime.value : "";
    const texto = filterText ? filterText.value.trim().toLowerCase() : "";

    filteredEvents = allEvents.filter((event) => {
      if (typeValue !== "all" && event.type !== typeValue) return false;
      if (dateValue && event.date !== dateValue) return false;
      if (startTimeValue && event.time && event.time < startTimeValue) return false;
      if (endTimeValue && event.time && event.time > endTimeValue) return false;
      if (texto) {
        const busqueda = `${event.description} ${event.zona} ${event.typeLabel} ${event.codigo}`
          .toLowerCase();
        if (!busqueda.includes(texto)) return false;
      }
      return true;
    });

    renderEvents();
  }

  // =========================================================================
  // ACCIONES DE FILA
  // =========================================================================
  function buscar(id) {
    return allEvents.find((e) => String(e.id) === String(id));
  }

  window.viewEvent = function (id) {
    const evento = buscar(id);
    if (!evento) return;
    const lineas = [
      `Evento ${evento.codigo}`,
      "",
      `Fecha: ${formatDate(evento.date)}`,
      `Hora: ${evento.time || "--:--:--"}`,
      `Tipo: ${evento.typeLabel}`,
      `Confianza: ${(evento.confidence * 100).toFixed(0)}%`,
      `Estado: ${evento.statusLabel}`,
      `Zona: ${evento.zona || "—"}`,
      `Personas: ${evento.personas}`,
      `Descripción: ${evento.description}`,
    ];
    if (evento.captura && conServidor) {
      lineas.push("", "Evidencia: se abre en una pestaña nueva");
    }
    alert(lineas.join("\n"));

    if (evento.captura && conServidor) {
      window.open(`/api/eventos/${evento.id}/captura`, "_blank");
    }
  };

  window.downloadEvent = async function (id) {
    const evento = buscar(id);
    if (!evento) return;

    if (!conServidor) {
      alert("Conecta el motor (main.py) para descargar evidencias reales.");
      return;
    }
    if (!evento.captura) {
      alert(`El evento ${evento.codigo} no tiene imagen de evidencia.`);
      return;
    }
    try {
      const blob = await API.blob(`/api/eventos/${evento.id}/captura`);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${evento.codigo}.jpg`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      alert("No se pudo descargar la evidencia.");
    }
  };

  // =========================================================================
  // EXPORTAR CSV
  // =========================================================================
  function generateCSV(events) {
    const headers = ["ID", "Fecha", "Hora", "Tipo", "Confianza", "Estado", "Zona", "Descripción"];
    const rows = events.map((e) => [
      e.codigo,
      e.date,
      e.time,
      e.typeLabel,
      e.confidence.toFixed(2),
      e.statusLabel,
      `"${(e.zona || "").replace(/"/g, '""')}"`,
      `"${(e.description || "").replace(/"/g, '""')}"`,
    ]);

    return [headers.join(","), ...rows.map((r) => r.join(","))].join("\n");
  }

  function downloadFile(content, filename, mimeType) {
    const blob = new Blob([content], { type: mimeType });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  }

  // =========================================================================
  // INICIALIZACIÓN
  // =========================================================================
  function init() {
    cargarEventos();

    // Refresco periódico: recoge los eventos que registra el motor.
    // Siempre reintenta (cargarEventos marca conServidor), así la página
    // se recupera sola cuando el motor vuelve a arrancar.
    API.programar("eventos-refresco", 30000, () => cargarEventos());

    if (btnFilter) btnFilter.addEventListener("click", applyFilters);

    [filterType, filterDate, filterStartTime, filterEndTime].forEach((control) => {
      if (control) control.addEventListener("change", applyFilters);
    });
    if (filterText) {
      filterText.addEventListener("input", applyFilters);
      filterText.addEventListener("keydown", (e) => {
        if (e.key === "Enter") applyFilters();
      });
    }

    if (btnExport) {
      btnExport.addEventListener("click", () => {
        if (filteredEvents.length === 0) {
          alert("No hay eventos para exportar.");
          return;
        }
        const csv = generateCSV(filteredEvents);
        downloadFile(csv, "eventos_aegis_vision.csv", "text/csv");
        alert(`${filteredEvents.length} eventos exportados a CSV.`);
      });
    }
  }

  init();
});
