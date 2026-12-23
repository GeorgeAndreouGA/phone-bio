// Small touches on top of the :target apps: the zoom from the tapped icon,
// keyboard focus, and Escape to go home.
(() => {
  "use strict";

  const screen = document.querySelector(".screen");
  const home = document.getElementById("home");
  let lastIcon = null;

  const openApp = () => {
    const target = location.hash && document.getElementById(location.hash.slice(1));
    return target && target.classList.contains("window") ? target : null;
  };

  function sync() {
    const app = openApp();
    home.inert = Boolean(app);
    for (const other of screen.querySelectorAll(".window")) other.inert = other !== app;
    if (app) app.querySelector("h2").focus({ preventScroll: true });
    else if (lastIcon) lastIcon.focus({ preventScroll: true });
  }

  function goHome() {
    if (!openApp()) return;
    // If the app was opened from the home screen, Back keeps the history clean.
    if (lastIcon) history.back();
    else location.hash = "home";
  }

  screen.addEventListener("click", (event) => {
    const link = event.target.closest("a");
    if (!link) return;
    const href = link.getAttribute("href");
    if (href === "#home") {
      event.preventDefault();
      goHome();
    } else if (href.startsWith("#app-")) {
      lastIcon = link;
      const icon = link.querySelector(".tile").getBoundingClientRect();
      const frame = screen.getBoundingClientRect();
      document.getElementById(href.slice(1)).style.transformOrigin =
        `${icon.left + icon.width / 2 - frame.left}px ${icon.top + icon.height / 2 - frame.top}px`;
    }
  });

  document.addEventListener("keydown", (event) => { if (event.key === "Escape") goHome(); });
  window.addEventListener("hashchange", sync);
  sync();
})();
