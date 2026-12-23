/* Runs in <head> so the saved theme is applied before first paint. */
(function () {
  try {
    var t = localStorage.getItem("np-theme");
    if (t === "dark" || t === "light") document.documentElement.setAttribute("data-theme", t);
  } catch (e) {}
})();
