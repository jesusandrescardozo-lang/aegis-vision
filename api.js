/**
 * =============================================================================
 * AEGIS VISION — CLIENTE DE API COMPARTIDO (api.js)
 * =============================================================================
 * Debe cargarse el PRIMERO de todos los <script> de cada página.
 *
 * - `API.get/post/put/borrar/solicitar`: fetch JSON con manejo de errores
 *   uniforme (lanza si la respuesta no es ok) y cabecera X-API-Key opcional
 *   (localStorage "aegis_api_key", necesaria si el servidor define
 *   AEGIS_API_KEY).
 * - `API.blob(ruta)`: descarga de binarios (imágenes de evidencia).
 * - `API.programar(nombre, ms, fn, inmediato)`: planificador de tareas
 *   periódicas. Todas las tareas de la página comparten UN solo setInterval
 *   maestro y aplican backoff exponencial cuando el servidor falla (la tarea
 *   devuelve `false` o lanza), en lugar de que cada setInterval siga
 *   martilleteando contra un servidor caído.
 * =============================================================================
 */

(() => {
  "use strict";

  const CLAVE_API_KEY = "aegis_api_key";

  // -------------------------------------------------------------------------
  // Cabeceras (con API key opcional)
  // -------------------------------------------------------------------------
  function cabeceras(extra) {
    const finales = { "Content-Type": "application/json", ...(extra || {}) };
    let clave = null;
    try {
      clave = window.localStorage.getItem(CLAVE_API_KEY);
    } catch (e) {
      /* localStorage no disponible */
    }
    if (clave && !finales["X-API-Key"]) finales["X-API-Key"] = clave;
    return finales;
  }

  // -------------------------------------------------------------------------
  // Peticiones JSON
  // -------------------------------------------------------------------------
  async function solicitar(ruta, opciones = {}) {
    const { headers: extra, ...resto } = opciones;
    const respuesta = await fetch(ruta, {
      cache: "no-store",
      ...resto,
      headers: cabeceras(extra),
    });
    let datos = null;
    try {
      datos = await respuesta.json();
    } catch (e) {
      datos = null;
    }
    if (!respuesta.ok) {
      const error = new Error((datos && datos.error) || `HTTP ${respuesta.status}`);
      error.respuesta = respuesta;
      error.datos = datos;
      throw error;
    }
    return datos;
  }

  async function blob(ruta, opciones = {}) {
    const { headers: extra, ...resto } = opciones;
    const respuesta = await fetch(ruta, {
      cache: "no-store",
      ...resto,
      headers: cabeceras(extra),
    });
    if (!respuesta.ok) throw new Error(`HTTP ${respuesta.status}`);
    return respuesta.blob();
  }

  // -------------------------------------------------------------------------
  // Planificador de tareas periódicas (un solo temporizador por página)
  // -------------------------------------------------------------------------
  // Convención de retorno de `fn`:
  //   - devuelve false  -> la tarea "falló": se aplica backoff (x2, x4, ... x64,
  //                        tope 30 s) hasta que vuelva a tener éxito.
  //   - otro valor o throw -> throw también cuenta como fallo.
  const tareas = new Map();
  let maestro = null;

  const TETO_BACKOFF_MS = 30000;

  function marcarExito(tarea) {
    tarea.fallos = 0;
    tarea.periodoActual = tarea.periodo;
  }

  function marcarFallo(tarea) {
    tarea.fallos += 1;
    const factor = Math.min(2 ** tarea.fallos, 64);
    tarea.periodoActual = Math.min(tarea.periodo * factor, TETO_BACKOFF_MS);
  }

  function ejecutar(tarea, ahora) {
    tarea.proximaEjecucion = ahora + tarea.periodoActual;
    tarea.enEjecucion = true;
    Promise.resolve()
      .then(() => tarea.fn())
      .then((resultado) => {
        if (resultado === false) marcarFallo(tarea);
        else marcarExito(tarea);
      })
      .catch(() => marcarFallo(tarea))
      .finally(() => {
        tarea.enEjecucion = false;
      });
  }

  function girar() {
    const ahora = Date.now();
    for (const tarea of tareas.values()) {
      if (ahora < tarea.proximaEjecucion || tarea.enEjecucion) continue;
      ejecutar(tarea, ahora);
    }
  }

  function arrancarMaestro() {
    if (maestro === null) maestro = setInterval(girar, 1000);
  }

  const API = {
    solicitar,
    blob,
    cabeceras,
    get: (ruta) => solicitar(ruta),
    post: (ruta, cuerpo) =>
      solicitar(
        ruta,
        cuerpo === undefined
          ? { method: "POST" }
          : { method: "POST", body: JSON.stringify(cuerpo) }
      ),
    put: (ruta, cuerpo) =>
      solicitar(
        ruta,
        cuerpo === undefined
          ? { method: "PUT" }
          : { method: "PUT", body: JSON.stringify(cuerpo) }
      ),
    borrar: (ruta) => solicitar(ruta, { method: "DELETE" }),

    /**
     * Registra una tarea periódica (sustituye a setInterval).
     * @param {string} nombre   identificador único (sobrescribe si repetía)
     * @param {number} periodo  intervalo en ms
     * @param {Function} fn     tarea; devuelve `false` para forzar backoff
     * @param {boolean} inmediato  ejecutar ya en la primera marca (opcional)
     */
    programar(nombre, periodo, fn, inmediato = false) {
      const tarea = {
        fn,
        periodo,
        periodoActual: periodo,
        proximaEjecucion: inmediato ? Date.now() : Date.now() + periodo,
        fallos: 0,
        enEjecucion: false,
      };
      tareas.set(nombre, tarea);
      arrancarMaestro();
      if (inmediato) ejecutar(tarea, Date.now());
      return nombre;
    },

    /** Detiene una tarea por nombre; si no queda ninguna, para el maestro. */
    detener(nombre) {
      tareas.delete(nombre);
      if (tareas.size === 0 && maestro !== null) {
        clearInterval(maestro);
        maestro = null;
      }
    },

    /**
     * Define (o borra con null/"" ) la API key para los endpoints protegidos
     * por AEGIS_API_KEY. Se guarda en localStorage y se envía en cada petición.
     */
    establecerClave(clave) {
      try {
        if (clave) window.localStorage.setItem(CLAVE_API_KEY, String(clave));
        else window.localStorage.removeItem(CLAVE_API_KEY);
      } catch (e) {
        /* localStorage no disponible */
      }
    },
  };

  window.API = API;
})();
