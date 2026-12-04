/* The site's own accessibility menu. First-party, no outside requests.

   Every page carries a plain link, <a class="a11y-trigger" href="/accessibility/">,
   inside <div class="a11y-bar"> right after the skip link. Without this
   script that link still leads to the accessibility statement. With it, the
   link becomes a button that opens a dialog of display choices.

   Choices are kept in ONE localStorage key in the visitor's own browser
   (disclosed on site/privacy/index.html) and are never sent anywhere.
   a11y-early.js applies them in <head> before first paint; this file only
   draws the menu and writes the key. Storage failures (private browsing,
   blocked site data) are swallowed: the menu still works for the visit.

   Deliberately absent: a "dyslexia font", translation, and condition-named
   "profiles". See site/accessibility/index.html for why. */
(function () {
  "use strict";
  var KEY = "bede-site-a11y";
  var SCALES = [100, 112.5, 125, 150, 175, 200];
  var TOGGLES = [
    { name: "links", cls: "a11y-links", label: "Highlight links" },
    { name: "spacing", cls: "a11y-spacing", label: "Space between letters and words" },
    { name: "lines", cls: "a11y-lines", label: "Space between lines" },
    { name: "contrast", cls: "a11y-contrast", label: "Higher contrast" },
    { name: "calm", cls: "a11y-calm", label: "Reduce motion" },
  ];
  var root = document.documentElement;
  var link = document.querySelector("a.a11y-trigger");
  if (!link) return;

  function read() {
    try {
      var saved = JSON.parse(window.localStorage.getItem(KEY) || "null");
      return saved && typeof saved === "object" ? saved : {};
    } catch (e) {
      return {};
    }
  }
  var state = read();
  if (SCALES.indexOf(state.scale) < 0) state.scale = 100;

  function save() {
    var out = {};
    var any = false;
    if (state.scale !== 100) { out.scale = state.scale; any = true; }
    TOGGLES.forEach(function (t) { if (state[t.name] === true) { out[t.name] = true; any = true; } });
    try {
      if (any) window.localStorage.setItem(KEY, JSON.stringify(out));
      else window.localStorage.removeItem(KEY);
    } catch (e) {
      /* Not saved; the choice still applies until the page is left. */
    }
  }

  var deviceCalm = false;
  try { deviceCalm = window.matchMedia("(prefers-reduced-motion: reduce)").matches; } catch (e) { deviceCalm = false; }

  function apply() {
    root.style.fontSize = state.scale === 100 ? "" : state.scale + "%";
    // Large text on a narrow screen: let long words break and short label
    // rows stack, so nothing needs sideways scrolling (a11y-menu.css).
    root.classList.toggle("a11y-big", state.scale >= 150);
    TOGGLES.forEach(function (t) { root.classList.toggle(t.cls, state[t.name] === true); });
    try { document.dispatchEvent(new CustomEvent("bede-a11y-change")); } catch (e) { /* old browser */ }
  }

  function el(tag, attrs, text) {
    var node = document.createElement(tag);
    for (var k in attrs) node.setAttribute(k, attrs[k]);
    if (text) node.textContent = text;
    return node;
  }

  // The trigger: the static link becomes a real button.
  var trigger = el("button", { type: "button", "class": "a11y-trigger", "aria-haspopup": "dialog", "aria-controls": "a11y-panel", "aria-expanded": "false" }, "Accessibility");
  link.replaceWith(trigger);

  // The dialog.
  var overlay = el("div", { "class": "a11y-overlay" });
  overlay.hidden = true;
  var panel = el("div", { id: "a11y-panel", "class": "a11y-panel", role: "dialog", "aria-modal": "true", "aria-labelledby": "a11y-title", "aria-describedby": "a11y-note", tabindex: "-1" });
  var head = el("div", { "class": "a11y-head" });
  head.appendChild(el("h2", { id: "a11y-title" }, "Accessibility"));
  var closeBtn = el("button", { type: "button", "class": "a11y-close", "aria-label": "Close accessibility menu" }, "Close");
  head.appendChild(closeBtn);
  panel.appendChild(head);
  panel.appendChild(el("p", { id: "a11y-note", "class": "a11y-note" }, "These choices change how this site looks in this browser. They are saved on this device only and sent nowhere."));

  var sizeGroup = el("div", { "class": "a11y-size", role: "group", "aria-labelledby": "a11y-size-label" });
  sizeGroup.appendChild(el("span", { id: "a11y-size-label", "class": "a11y-size-label" }, "Text size"));
  var smaller = el("button", { type: "button", "class": "a11y-step", "aria-label": "Smaller text" }, "−");
  var sizeOut = el("output", { "class": "a11y-size-value", "aria-live": "polite" });
  var larger = el("button", { type: "button", "class": "a11y-step", "aria-label": "Larger text" }, "+");
  sizeGroup.appendChild(smaller);
  sizeGroup.appendChild(sizeOut);
  sizeGroup.appendChild(larger);
  panel.appendChild(sizeGroup);

  var list = el("div", { "class": "a11y-toggles" });
  var toggleButtons = {};
  TOGGLES.forEach(function (t) {
    var b = el("button", { type: "button", "class": "a11y-toggle", "aria-pressed": "false", "data-a11y": t.name });
    b.appendChild(el("span", { "class": "a11y-label" }, t.label));
    // Visible On/Off for sighted users; hidden from screen readers, which
    // already announce aria-pressed.
    b.appendChild(el("span", { "class": "a11y-state", "aria-hidden": "true" }, "Off"));
    toggleButtons[t.name] = b;
    list.appendChild(b);
  });
  panel.appendChild(list);
  var calmNote = el("p", { id: "a11y-calm-note", "class": "a11y-hint" }, "Your device already asks for less motion, so this site moves as little as it can.");
  calmNote.hidden = true;
  panel.appendChild(calmNote);

  var foot = el("div", { "class": "a11y-foot" });
  var reset = el("button", { type: "button", "class": "a11y-reset" }, "Reset to defaults");
  foot.appendChild(reset);
  foot.appendChild(el("a", { href: "/accessibility/", "class": "a11y-statement" }, "Accessibility statement"));
  panel.appendChild(foot);
  overlay.appendChild(panel);
  document.body.appendChild(overlay);

  function render() {
    var i = SCALES.indexOf(state.scale);
    sizeOut.textContent = state.scale + "%";
    smaller.setAttribute("aria-disabled", String(i <= 0));
    larger.setAttribute("aria-disabled", String(i >= SCALES.length - 1));
    TOGGLES.forEach(function (t) {
      toggleButtons[t.name].setAttribute("aria-pressed", String(state[t.name] === true));
      toggleButtons[t.name].lastChild.textContent = state[t.name] === true ? "On" : "Off";
    });
    if (deviceCalm) {
      toggleButtons.calm.setAttribute("aria-pressed", "true");
      toggleButtons.calm.lastChild.textContent = "On";
      toggleButtons.calm.setAttribute("aria-disabled", "true");
      toggleButtons.calm.setAttribute("aria-describedby", "a11y-calm-note");
      calmNote.hidden = false;
    }
  }

  function change() { apply(); save(); render(); }

  smaller.addEventListener("click", function () {
    var i = SCALES.indexOf(state.scale);
    if (i > 0) { state.scale = SCALES[i - 1]; change(); }
  });
  larger.addEventListener("click", function () {
    var i = SCALES.indexOf(state.scale);
    if (i < SCALES.length - 1) { state.scale = SCALES[i + 1]; change(); }
  });
  TOGGLES.forEach(function (t) {
    toggleButtons[t.name].addEventListener("click", function () {
      if (t.name === "calm" && deviceCalm) return;
      state[t.name] = state[t.name] !== true;
      change();
    });
  });
  reset.addEventListener("click", function () {
    state = { scale: 100 };
    change();
  });

  // Opening makes everything outside the dialog inert, so neither the
  // keyboard nor a screen reader can reach the page behind it.
  var made_inert = [];
  function open() {
    render();
    overlay.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    Array.prototype.forEach.call(document.body.children, function (child) {
      if (child !== overlay && !child.inert && !child.hasAttribute("inert")) { child.inert = true; child.setAttribute("inert", ""); made_inert.push(child); }
    });
    panel.focus();
  }
  function close() {
    if (overlay.hidden) return;
    overlay.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
    made_inert.forEach(function (child) { child.inert = false; child.removeAttribute("inert"); });
    made_inert = [];
    trigger.focus();
  }
  trigger.addEventListener("click", open);
  closeBtn.addEventListener("click", close);
  overlay.addEventListener("click", function (event) { if (event.target === overlay) close(); });
  document.addEventListener("keydown", function (event) {
    if (!overlay.hidden && (event.key === "Escape" || event.key === "Esc")) {
      event.preventDefault();
      close();
    }
  });

  apply();
  render();
})();
