/**
 * =============================================================================
 * AEGIS VISION — PÁGINA DE CONFIGURACIÓN
 * Ajustes del sistema (cámara, detección, zona, proyector, alertas e IA)
 * -----------------------------------------------------------------------------
 * La configuración vive en el motor (datos/config.json) y se lee/escribe con
 * la API REST. Si no hay servidor, se usa localStorage como respaldo local.
 * =============================================================================
 */

document.addEventListener("DOMContentLoaded", () => {
  // Elementos del DOM
  const btnSave = document.getElementById("btnSave");

  // Cámara y sensor
  const camaraTipo = document.getElementById("camaraTipo");
  const camaraIndice = document.getElementById("camaraIndice");
  const camaraUrl = document.getElementById("camaraUrl");
  const camaraResolucion = document.getElementById("camaraResolucion");
  const metodoSustraccion = document.getElementById("metodoSustraccion");
  const areaMinima = document.getElementById("areaMinima");

  // Detección
  const sensitivitySlider = document.getElementById("sensitivitySlider");
  const sensitivityValue = document.getElementById("sensitivityValue");
  const confidenceSlider = document.getElementById("confidenceSlider");
  const confidenceValue = document.getElementById("confidenceValue");
  const framesInput = document.getElementById("framesInput");
  const minHeightInput = document.getElementById("minHeightInput");

  // Zona
  const zonaNombre = document.getElementById("zonaNombre");
  const zonaActiva = document.getElementById("zonaActiva");
  const zonaX = document.getElementById("zonaX");
  const zonaY = document.getElementById("zonaY");
  const zonaW = document.getElementById("zonaW");
  const zonaH = document.getElementById("zonaH");

  // Proyector
  const projectorImage = document.getElementById("projectorImage");
  const projectorDuration = document.getElementById("projectorDuration");
  const projectorMonitor = document.getElementById("projectorMonitor");
  const fullscreenToggle = document.getElementById("fullscreenToggle");

  // Alertas
  const soundToggle = document.getElementById("soundToggle");
  const saveEvidenceToggle = document.getElementById("saveEvidenceToggle");
  const cooldownInput = document.getElementById("cooldownInput");

  // IA
  const modoIA = document.getElementById("modoIA");
  const soloPersonasToggle = document.getElementById("soloPersonasToggle");
  const iaAutoPersonaToggle = document.getElementById("iaAutoPersonaToggle");
  const iaMaxMuestras = document.getElementById("iaMaxMuestras");
  const iaEstadoTexto = document.getElementById("iaEstadoTexto");
  const iaPrecisionTexto = document.getElementById("iaPrecisionTexto");
  const iaMuestrasTexto = document.getElementById("iaMuestrasTexto");
  const btnEntrenar = document.getElementById("btnEntrenar");
  const btnMuestraPersona = document.getElementById("btnMuestraPersona");
  const btnMuestraFondo = document.getElementById("btnMuestraFondo");
  const btnVaciarMuestras = document.getElementById("btnVaciarMuestras");

  const CLAVE_LOCAL = "aegis_vision_config";
  let conServidor = null;

  // =========================================================================
  // UTILIDADES DE API (cliente central en api.js)
  // =========================================================================
  async function api(ruta, opciones = {}) {
    return API.solicitar(ruta, opciones);
  }

  // =========================================================================
  // MODELO DE CONFIGURACIÓN (UI <-> API)
  // =========================================================================
  function leerFormulario() {
    const resolucion = (camaraResolucion && camaraResolucion.value
      ? camaraResolucion.value : "640x480").split("x");
    return {
      camara: {
        tipo: camaraTipo ? camaraTipo.value : "usb",
        indice: camaraIndice ? parseInt(camaraIndice.value, 10) || 0 : 0,
        url: camaraUrl ? camaraUrl.value.trim() : "",
        ancho: parseInt(resolucion[0], 10) || 640,
        alto: parseInt(resolucion[1], 10) || 480,
      },
      deteccion: {
        metodo_sustraccion: metodoSustraccion ? metodoSustraccion.value : "mog2",
        sensibilidad: sensitivitySlider ? parseInt(sensitivitySlider.value, 10) : 28,
        area_minima: areaMinima ? parseInt(areaMinima.value, 10) || 2200 : 2200,
        frames_confirmacion: framesInput ? parseInt(framesInput.value, 10) || 3 : 3,
        umbral_confianza: confidenceSlider
          ? Math.round(parseInt(confidenceSlider.value, 10)) / 100
          : 0.6,
        modo_ia: modoIA ? modoIA.value : "hibrido",
        solo_personas: soloPersonasToggle ? soloPersonasToggle.checked : true,
        alto_minimo_persona: minHeightInput ? parseInt(minHeightInput.value, 10) || 80 : 80,
        cooldown_evento: cooldownInput ? parseInt(cooldownInput.value, 10) || 10 : 10,
      },
      zona: {
        nombre: zonaNombre ? zonaNombre.value.trim() || "Pasillo de acceso" : "Pasillo de acceso",
        activa: zonaActiva ? zonaActiva.checked : false,
        x: pct(zonaX, 0), y: pct(zonaY, 0),
        w: pct(zonaW, 100), h: pct(zonaH, 100),
      },
      proyector: {
        imagen: projectorImage ? projectorImage.value.trim() : "imagen_proyeccion.jpg",
        duracion: projectorDuration ? parseInt(projectorDuration.value, 10) || 10 : 10,
        monitor: projectorMonitor ? parseInt(projectorMonitor.value, 10) : 1,
        pantalla_completa: fullscreenToggle ? fullscreenToggle.checked : true,
      },
      alertas: {
        sonido: soundToggle ? soundToggle.checked : true,
        evidencia: saveEvidenceToggle ? saveEvidenceToggle.checked : true,
      },
      ia: {
        auto_persona: iaAutoPersonaToggle ? iaAutoPersonaToggle.checked : true,
        max_muestras: iaMaxMuestras ? parseInt(iaMaxMuestras.value, 10) || 500 : 500,
      },
    };
  }

  function pct(elemento, defecto) {
    if (!elemento) return defecto / 100;
    const valor = parseInt(elemento.value, 10);
    if (Number.isNaN(valor)) return defecto / 100;
    return Math.min(100, Math.max(0, valor)) / 100;
  }

  function escribirFormulario(cfg) {
    if (!cfg) return;
    const get = (ruta, defecto) => {
      let nodo = cfg;
      for (const parte of ruta.split(".")) {
        if (nodo === undefined || nodo === null) return defecto;
        nodo = nodo[parte];
      }
      return nodo === undefined || nodo === null ? defecto : nodo;
    };

    if (camaraTipo) camaraTipo.value = get("camara.tipo", "usb");
    if (camaraIndice) camaraIndice.value = get("camara.indice", 0);
    if (camaraUrl) camaraUrl.value = get("camara.url", "");
    if (camaraResolucion) {
      camaraResolucion.value = `${get("camara.ancho", 640)}x${get("camara.alto", 480)}`;
      if (camaraResolucion.value === "") camaraResolucion.value = "640x480";
    }
    if (metodoSustraccion) metodoSustraccion.value = get("deteccion.metodo_sustraccion", "mog2");
    if (areaMinima) areaMinima.value = get("deteccion.area_minima", 2200);

    const sensibilidad = get("deteccion.sensibilidad", 28);
    if (sensitivitySlider) sensitivitySlider.value = sensibilidad;
    if (sensitivityValue) sensitivityValue.textContent = sensibilidad;

    const umbral = Math.round(get("deteccion.umbral_confianza", 0.6) * 100);
    if (confidenceSlider) confidenceSlider.value = umbral;
    if (confidenceValue) confidenceValue.textContent = `${umbral}%`;

    if (framesInput) framesInput.value = get("deteccion.frames_confirmacion", 3);
    if (minHeightInput) minHeightInput.value = get("deteccion.alto_minimo_persona", 80);
    if (cooldownInput) cooldownInput.value = get("deteccion.cooldown_evento", 10);
    if (modoIA) modoIA.value = get("deteccion.modo_ia", "hibrido");
    if (soloPersonasToggle) soloPersonasToggle.checked = !!get("deteccion.solo_personas", true);

    if (zonaNombre) zonaNombre.value = get("zona.nombre", "Pasillo de acceso");
    if (zonaActiva) zonaActiva.checked = !!get("zona.activa", false);
    if (zonaX) zonaX.value = Math.round(get("zona.x", 0) * 100);
    if (zonaY) zonaY.value = Math.round(get("zona.y", 0) * 100);
    if (zonaW) zonaW.value = Math.round(get("zona.w", 1) * 100);
    if (zonaH) zonaH.value = Math.round(get("zona.h", 1) * 100);

    if (projectorImage) projectorImage.value = get("proyector.imagen", "imagen_proyeccion.jpg");
    if (projectorDuration) projectorDuration.value = get("proyector.duracion", 10);
    if (projectorMonitor) projectorMonitor.value = String(get("proyector.monitor", 1));
    if (fullscreenToggle) fullscreenToggle.checked = !!get("proyector.pantalla_completa", true);

    if (soundToggle) soundToggle.checked = !!get("alertas.sonido", true);
    if (saveEvidenceToggle) saveEvidenceToggle.checked = !!get("alertas.evidencia", true);

    if (iaAutoPersonaToggle) iaAutoPersonaToggle.checked = !!get("ia.auto_persona", true);
    if (iaMaxMuestras) iaMaxMuestras.value = get("ia.max_muestras", 500);
  }

  // =========================================================================
  // CARGA / GUARDADO
  // =========================================================================
  async function cargarConfiguracion() {
    try {
      const datos = await api("/api/configuracion");
      conServidor = true;
      escribirFormulario(datos.configuracion);
    } catch (err) {
      conServidor = false;
      const guardada = localStorage.getItem(CLAVE_LOCAL);
      if (guardada) {
        try {
          escribirFormulario(JSON.parse(guardada));
        } catch (e) {
          /* configuración local corrupta: se usan los valores del HTML */
        }
      }
      showNotification(
        "Sin conexión con el motor: los cambios se guardan solo en este navegador.",
        "info"
      );
    }
  }

  async function guardarConfiguracion() {
    const cfg = leerFormulario();

    if (conServidor) {
      try {
        await api("/api/configuracion", {
          method: "PUT",
          body: JSON.stringify(cfg),
        });
        localStorage.setItem(CLAVE_LOCAL, JSON.stringify(cfg));
        showNotification(
          "Configuración guardada en el motor. Los cambios de cámara se aplican al reiniciar main.py.",
          "success"
        );
      } catch (err) {
        showNotification(`No se pudo guardar: ${err.message}`, "error");
      }
      return;
    }

    localStorage.setItem(CLAVE_LOCAL, JSON.stringify(cfg));
    showNotification("Configuración guardada en este navegador.", "success");
  }

  // =========================================================================
  // PANEL DE IA
  // =========================================================================
  async function cargarEstadoIA() {
    if (!iaMuestrasTexto) return;
    try {
      const datos = await api("/api/ia/estado");
      const ia = datos.ia || {};
      const muestras = ia.muestras || {};
      iaMuestrasTexto.textContent = `${muestras.persona ?? 0} / ${muestras.fondo ?? 0}`;

      const info = ia.clasificador || {};
      const modelo = info.modelo_propio || {};
      const precision = modelo.precision != null
        ? `${(modelo.precision * 100).toFixed(1)}%`
        : "sin modelo propio";

      if (iaEstadoTexto) {
        iaEstadoTexto.textContent = ia.listo_para_entrenar
          ? `Listo para entrenar · HOG preentrenado disponible (${precision})`
          : `Mínimo requerido: ${ia.minimo_requerido} muestras por clase (${precision})`;
      }
      if (iaPrecisionTexto) {
        iaPrecisionTexto.textContent = info.hog_preentrenado
          ? `HOG${modelo.cargado ? " + SVM propio" : ""}`
          : "sin clasificador";
      }
      return true;
    } catch (err) {
      if (iaEstadoTexto) iaEstadoTexto.textContent = "Sin conexión con el motor.";
      return false;   // fallo -> el planificador aplica backoff
    }
  }

  async function accionIA(ruta, opciones, mensajeOk) {
    try {
      const datos = await api(ruta, opciones);
      showNotification(mensajeOk(datos), "success");
      cargarEstadoIA();
      return datos;
    } catch (err) {
      showNotification(err.message || "Error en la operación de IA", "error");
      return null;
    }
  }

  function conectarAccionesIA() {
    if (btnMuestraPersona) {
      btnMuestraPersona.addEventListener("click", () =>
        accionIA("/api/ia/muestra", {
          method: "POST",
          body: JSON.stringify({ etiqueta: "persona" }),
        }, (d) => `Muestra de persona guardada (${d.conteo.persona} en total)`)
      );
    }

    if (btnMuestraFondo) {
      btnMuestraFondo.addEventListener("click", () =>
        accionIA("/api/ia/muestra", {
          method: "POST",
          body: JSON.stringify({ etiqueta: "fondo" }),
        }, (d) => `Muestra de fondo guardada (${d.conteo.fondo} en total)`)
      );
    }

    if (btnEntrenar) {
      btnEntrenar.addEventListener("click", async () => {
        btnEntrenar.disabled = true;
        const datos = await accionIA(
          "/api/ia/entrenar",
          { method: "POST" },
          (d) => {
            const r = d.entrenamiento || {};
            return `Modelo entrenado · precisión ${(r.precision * 100).toFixed(1)}% `
              + `sobre ${r.n_total} muestras`;
          }
        );
        btnEntrenar.disabled = false;
        if (datos && datos.clasificador && modoIA) {
          // El modelo propio ya está disponible: se puede usar directamente
          modoIA.value = datos.clasificador.modo || modoIA.value;
        }
      });
    }

    if (btnVaciarMuestras) {
      btnVaciarMuestras.addEventListener("click", async () => {
        const seguro = window.confirm(
          "¿Borrar todas las muestras del dataset de entrenamiento?"
        );
        if (!seguro) return;
        await accionIA("/api/ia/muestras", { method: "DELETE" },
          (d) => `Dataset vaciado (${d.borradas} muestras eliminadas)`);
      });
    }
  }

  // =========================================================================
  // NOTIFICACIONES
  // =========================================================================
  function showNotification(message, type = "info") {
    const notification = document.createElement("div");
    notification.className = `notification ${type}`;
    notification.innerHTML = `
      <span class="notification-icon">${type === "success" ? "✓" : type === "error" ? "✕" : "ℹ"}</span>
      <span class="notification-message"></span>
    `;
    notification.querySelector(".notification-message").textContent = message;

    document.body.appendChild(notification);

    setTimeout(() => notification.classList.add("show"), 10);

    setTimeout(() => {
      notification.classList.remove("show");
      setTimeout(() => notification.remove(), 300);
    }, 4000);
  }

  // =========================================================================
  // INICIALIZACIÓN
  // =========================================================================
  function init() {
    cargarConfiguracion();

    // Estado IA: tarea del planificador compartido (ejecución inmediata +
    // backoff si el motor no responde)
    API.programar("config-estado-ia", 20000, cargarEstadoIA, true);

    if (btnSave) btnSave.addEventListener("click", guardarConfiguracion);

    if (sensitivitySlider) {
      sensitivitySlider.addEventListener("input", (e) => {
        if (sensitivityValue) sensitivityValue.textContent = e.target.value;
      });
    }

    if (confidenceSlider) {
      confidenceSlider.addEventListener("input", (e) => {
        if (confidenceValue) confidenceValue.textContent = `${e.target.value}%`;
      });
    }

    conectarAccionesIA();
  }

  init();
});
