/* Applies the visitor's saved accessibility-menu choices before first paint.
   Loaded in <head> without defer so text size and spacing never flash. It
   only READS one localStorage key; a11y-menu.js writes it. Nothing is sent
   anywhere. See site/accessibility/index.html and the storage row on
   site/privacy/index.html. Same-origin file, because the site's
   Content-Security-Policy (site/_headers) allows no inline script. */
(function () {
  "use strict";
  var KEY = "bede-site-a11y";
  var SCALES = [100, 112.5, 125, 150, 175, 200];
  var FLAGS = { links: "a11y-links", spacing: "a11y-spacing", lines: "a11y-lines", contrast: "a11y-contrast", calm: "a11y-calm" };
  var saved = null;
  try {
    saved = JSON.parse(window.localStorage.getItem(KEY) || "null");
  } catch (e) {
    saved = null;
  }
  if (!saved || typeof saved !== "object") return;
  var root = document.documentElement;
  if (SCALES.indexOf(saved.scale) > 0) {
    root.style.fontSize = saved.scale + "%";
    if (saved.scale >= 150) root.classList.add("a11y-big");
  }
  for (var name in FLAGS) {
    if (saved[name] === true) root.classList.add(FLAGS[name]);
  }
})();
