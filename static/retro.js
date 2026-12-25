// Shared by every page: the explorer token, registry calls and the menu bar.
window.BZ = (function () {
  const TOKEN_KEY = "bz_token";

  function generateToken() {
    if (crypto.randomUUID) return crypto.randomUUID();
    return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, c => {
      const r = (Math.random() * 16) | 0;
      return (c === "x" ? r : (r & 0x3) | 0x8).toString(16);
    });
  }

  let token = localStorage.getItem(TOKEN_KEY);
  if (!token) {
    token = generateToken();
    localStorage.setItem(TOKEN_KEY, token);
  }

  async function api(method, url, body) {
    const r = await fetch(url, {
      method,
      headers: { "Content-Type": "application/json" },
      body: body && JSON.stringify(body),
    });
    const data = await r.json().catch(() => null);
    if (r.ok) return data;
    const detail = data && data.detail; // a string from us, a list from FastAPI's validation
    throw new Error(
      typeof detail === "string" ? detail :
      Array.isArray(detail) && detail[0] ? detail[0].msg :
      "The registry did not answer (" + r.status + ").");
  }

  function status(msg) { document.getElementById("status-msg").textContent = msg; }

  function show(el, kind, msg) {
    el.className = "result-msg " + kind;
    el.textContent = msg;
  }

  async function copy(text, what) {
    try {
      await navigator.clipboard.writeText(text);
      status(what + " copied to clipboard.");
    } catch {
      status("The clipboard did not answer. Copy it by hand.");
    }
  }

  // ---- page furniture ----
  const tokenDisplay = document.getElementById("token-display");
  if (tokenDisplay) tokenDisplay.textContent = token;
  const statusToken = document.getElementById("status-token");
  if (statusToken) statusToken.textContent = "ID: " + token.slice(0, 8) + "...";
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
    document.querySelectorAll("marquee").forEach(m => { m.stop(); m.behavior = "slide"; m.scrollAmount = 9999; m.start(); });
  }

  // ---- menu bar ----
  const ACTIONS = {
    print:     () => window.print(),
    selectall: () => getSelection().selectAllChildren(document.querySelector("main")),
    reload:    () => location.reload(),
    back:      () => history.back(),
    forward:   () => history.forward(),
  };
  const items   = Array.from(document.querySelectorAll(".menu-item"));
  const labelOf = item => item.querySelector(".menu-label");
  const entries = item => Array.from(item.querySelectorAll(".entry:not(.disabled)"));

  function open(item) { // null closes everything
    items.forEach(i => {
      i.classList.toggle("open", i === item);
      labelOf(i).setAttribute("aria-expanded", i === item);
    });
  }

  items.forEach((item, n) => {
    const label = labelOf(item);
    label.tabIndex = n === 0 ? 0 : -1; // one tab stop; arrows do the rest
    label.setAttribute("role", "menuitem");
    label.setAttribute("aria-haspopup", "true");
    item.querySelector(".menu-dropdown").setAttribute("role", "menu");
    item.querySelectorAll(".entry").forEach(entry => {
      entry.setAttribute("role", "menuitem");
      if (entry.classList.contains("disabled")) {
        entry.setAttribute("aria-disabled", "true");
        entry.addEventListener("mousedown", e => e.preventDefault());
        return;
      }
      entry.tabIndex = -1;
      entry.addEventListener("click", () => {
        open(null);
        const action = ACTIONS[entry.dataset.action];
        if (action) action();
      });
    });

    label.addEventListener("mousedown", e => {
      e.preventDefault();
      open(item.classList.contains("open") ? null : item);
    });
    // While a menu is open, hovering another label switches to it. Mouse only: a
    // tap also counts as hovering, and the mousedown after it would close the menu.
    label.addEventListener("pointerenter", e => {
      if (e.pointerType === "mouse" && items.some(i => i.classList.contains("open"))) open(item);
    });

    item.addEventListener("keydown", e => {
      const list = entries(item);
      const at   = list.indexOf(document.activeElement);
      const wasOpen = item.classList.contains("open");
      const enter = i => { open(item); if (list.length) list[(i + list.length) % list.length].focus(); };
      const side = step => {
        const next = items[(n + step + items.length) % items.length];
        open(wasOpen ? next : null);
        labelOf(next).focus();
      };
      const keys = {
        ArrowDown:  () => enter(at + 1),
        ArrowUp:    () => enter(at < 0 ? -1 : at - 1),
        ArrowRight: () => side(1),
        ArrowLeft:  () => side(-1),
        Escape:     () => { open(null); label.focus(); },
        Enter:      () => at < 0 ? enter(0) : list[at].click(),
      };
      keys[" "] = keys.Enter;
      if (!keys[e.key] || e.ctrlKey || e.altKey || e.metaKey) return;
      e.preventDefault();
      keys[e.key]();
    });
    item.addEventListener("focusout", e => {
      if (!e.relatedTarget || !e.relatedTarget.closest("#menubar")) open(null);
    });
  });
  document.addEventListener("mousedown", e => {
    if (!e.target.closest(".menu-item")) open(null);
  });

  return { token, api, status, show, copy };
})();
