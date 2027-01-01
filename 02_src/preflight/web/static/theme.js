// Applied before the page draws, so a founder who chose light or dark never sees the other flash first. With no choice
// stored, the system's own setting decides, in app.css.
(function () {
  try {
    var chosen = window.localStorage.getItem("preflight-theme");
    if (chosen === "light" || chosen === "dark") document.documentElement.setAttribute("data-theme", chosen);
  } catch (e) { /* storage refused: the system's setting decides */ }
})();
