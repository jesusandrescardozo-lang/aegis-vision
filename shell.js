/**
 * =============================================================================
 * AEGIS VISION — SHELL DE INTERFAZ
 * Inyecta el sidebar compartido en todas las páginas, marca la página activa,
 * actualiza el reloj y gestiona el menú móvil. Reduce el HTML de cada página
 * a su contenido exclusivo.
 * =============================================================================
 */

(() => {
  const PAGINA = location.pathname.split("/").pop() || "index.html";

  const NAV = [
    { href: "index.html", icon: "M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z|M9 22V12H15V22", label: "Dashboard" },
    { href: "analiticas.html", icon: "M3 3v18h18|M7 14l4-4 4 4 5-5", label: "Analíticas" },
    { href: "eventos.html", icon: "M3 4h18v18H3z|M16 2v4M8 2v4M3 10h18", label: "Eventos" },
    { href: "configuracion.html", icon: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z|M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z", label: "Configuración" },
  ];

  const ESTADO = [
    { id: "sideZoneName", icon: "M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z|M12 10a3 3 0 1 0 0-6 3 3 0 0 0 0 6z", label: "Zona", badge: null },
    { id: "sideCamStatus", icon: "M23 7l-7 5 7 5V7z|M1 5h15v14H1z", label: "Cámara" },
    { id: "sideProjStatus", icon: "M2 3h20v14H2z|M8 21h8M12 17v4", label: "Proyector" },
    { id: "sideIaStatus", icon: "M4 4h16v16H4z|M9 9h6v6H9z", label: "Clasificador IA" },
    { id: "sideEventCount", icon: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z|M12 6v6l4 2", label: "Eventos hoy" },
    { id: "sideSampleCount", icon: "M12 5a7 3 0 1 0 0 6 7 3 0 0 0 0-6z|M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5", label: "Muestras IA" },
    { id: "sideServerStatus", icon: "M22 12h-4l-3 9L9 3l-3 9H2", label: "Servidor local" },
  ];

  const svg = (paths, size = 16) =>
    `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">` +
    paths.split("|").map((d) => `<path d="${d}"/>`).join("") + `</svg>`;

  const navHTML = NAV.map((n) => `
    <a href="${n.href}" class="nav-item ${n.href === PAGINA ? "active" : ""}">
      ${svg(n.icon)}<span>${n.label}</span>
    </a>`).join("");

  const estadoHTML = ESTADO.map((e) => `
    <div class="nav-item" title="${e.label}">
      ${svg(e.icon)}<span class="nav-label">${e.label}</span>
      ${e.id === "sideZoneName"
        ? `<span class="nav-badge nav-label" id="${e.id}">Pasillo de acceso</span>`
        : `<span class="nav-badge" id="${e.id}">—</span>`}
    </div>`).join("");

  const shell = document.getElementById("shell");
  if (shell) {
    shell.innerHTML = `
      <div class="sidebar-backdrop" id="sidebarBackdrop"></div>
      <aside class="sidebar" id="sidebar">
        <div class="sidebar-brand">
          <div class="brand-icon">${svg("M12 2L2 7l10 5 10-5-10-5z|M2 17l10 5 10-5|M2 12l10 5 10-5", 18)}</div>
          <div>
            <div class="brand-name">Aegis<span>Vision</span></div>
            <div class="brand-sub">Sistema de vigilancia</div>
          </div>
        </div>

        <nav class="sidebar-section">
          <span class="sidebar-heading">Navegación</span>
          ${navHTML}
        </nav>

        <div class="sidebar-section">
          <span class="sidebar-heading">Sistema</span>
          ${estadoHTML}
        </div>

        <div class="sidebar-search">
          ${svg("M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16z|M21 21l-4.35-4.35", 14)}
          <input type="text" id="sideSearch" placeholder="Buscar eventos">
        </div>

        <div class="sidebar-footer">
          <span>AEGIS VISION</span><span>2026</span>
        </div>
      </aside>
      <div class="main">
        <header class="topbar">
          <div style="display:flex;align-items:center;gap:12px">
            <button class="btn-icon menu-toggle" id="menuToggle" aria-label="Menú">
              ${svg("M3 6h18M3 12h18M3 18h18", 18)}
            </button>
            <div>
              <div class="topbar-title" id="pageTitle">${document.title.split("—").pop().trim()}</div>
              <div class="topbar-sub" id="pageSub">${document.querySelector('meta[name="description"]')?.content || ""}</div>
            </div>
          </div>
          <div class="topbar-right">
            <span class="topbar-clock" id="headerTime"></span>
            <span class="status-pill">
              <span class="status-dot"></span>
              <span id="hudStatus">SENSOR DESCONECTADO</span>
            </span>
          </div>
        </header>
        <section class="content" id="pageContent"></section>
      </div>`;

    // Mover el contenido existente de la página al shell
    const contenido = document.querySelector(".page-content");
    const destino = document.getElementById("pageContent");
    if (contenido && destino) {
      while (contenido.firstChild) destino.appendChild(contenido.firstChild);
      contenido.remove();
    }

    // Menú móvil
    const sidebar = document.getElementById("sidebar");
    const backdrop = document.getElementById("sidebarBackdrop");
    const cerrar = () => { sidebar.classList.remove("open"); backdrop.classList.remove("show"); };
    document.getElementById("menuToggle")?.addEventListener("click", () => {
      sidebar.classList.toggle("open");
      backdrop.classList.toggle("show");
    });
    backdrop?.addEventListener("click", cerrar);
    sidebar?.querySelectorAll("a").forEach((a) => a.addEventListener("click", cerrar));
  }

  // Reloj (tarea del planificador compartido, sin errores posibles)
  const reloj = document.getElementById("headerTime");
  const tick = () => {
    if (reloj) reloj.textContent = new Date().toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
  };
  tick();
  API.programar("shell-reloj", 15000, tick);
})();
