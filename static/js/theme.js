// Loaded in <head> before the page paints: picks the theme (saved choice, else the
// operating system's preference) so there's no flash of the wrong colours.
(function () {
  var root = document.documentElement;
  root.classList.remove("no-js");
  var saved = null;
  try { saved = localStorage.getItem("theme"); } catch (e) { /* storage blocked */ }
  var prefersLight = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches;
  root.setAttribute("data-theme", saved === "light" || saved === "dark" ? saved : (prefersLight ? "light" : "dark"));
})();
