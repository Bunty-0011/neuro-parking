/* Neuro Parking - shared helpers, navigation, theme, toasts, modals and the assistant widget. */
(function () {
  "use strict";
  var NP = (window.NP = { skew: 0 });
  var $ = (NP.$ = function (s, r) { return (r || document).querySelector(s); });
  NP.$$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  NP.cur = document.body.dataset.currency || "₹";

  NP.esc = function (v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  };
  NP.money = function (v) {
    v = Number(v) || 0;
    var whole = Math.abs(v - Math.round(v)) < 0.005;
    return NP.cur + (whole ? Math.round(v).toLocaleString("en-IN") : v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
  };
  NP.pct = function (v) { return Math.round(v * 100) + "%"; };

  /* The server's clock (APP_TZ) is the source of truth for every time shown. */
  NP.setServerTime = function (iso) { if (iso) NP.skew = new Date(iso).getTime() - Date.now(); };
  NP.now = function () { return new Date(Date.now() + NP.skew); };
  var pad = function (n) { return String(n).padStart(2, "0"); };
  NP.toInput = function (d) { return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) + "T" + pad(d.getHours()) + ":" + pad(d.getMinutes()); };
  NP.fmtDay = function (iso) { return new Date(iso).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" }); };
  NP.fmtTime = function (iso) { return new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", hour12: true }).replace(/\s/g, " "); };
  NP.fmtDT = function (iso) { return iso ? NP.fmtDay(iso) + ", " + NP.fmtTime(iso) : "-"; };
  NP.fmtDur = function (ms) {
    var m = Math.max(0, Math.floor(ms / 60000)), h = Math.floor(m / 60);
    return (h ? h + "h " : "") + pad(m % 60) + "m";
  };
  NP.fmtClock = function (ms) {
    var s = Math.max(0, Math.floor(ms / 1000));
    return pad(Math.floor(s / 3600)) + ":" + pad(Math.floor(s / 60) % 60) + ":" + pad(s % 60);
  };

  NP.api = function (url, opts) {
    opts = opts || {};
    var init = { method: opts.method || "GET", credentials: "same-origin", headers: { Accept: "application/json" } };
    if (init.method !== "GET") {
      init.headers["X-CSRF-Token"] = $("meta[name=csrf]").content;
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(opts.body || {});
    }
    return fetch(url, init).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (r.status === 401) { window.location = "/login?next=" + encodeURIComponent(location.pathname); throw new Error("Please log in"); }
        if (!r.ok) { var e = new Error(data.error || "Something went wrong. Try again."); e.status = r.status; throw e; }
        return data;
      });
    }, function () { throw new Error("Can't reach the server. Check your connection."); });
  };

  NP.toast = function (msg, kind) {
    var el = document.createElement("div");
    el.className = "toast " + (kind || "");
    el.textContent = msg;
    $("#toasts").appendChild(el);
    setTimeout(function () { el.remove(); }, 4600);
  };

  /* ---------- modal: forms, inline errors, busy buttons, Enter to submit ---------- */
  NP.modal = function (o) {
    var back = document.createElement("div");
    back.className = "modal-back";
    back.innerHTML = '<div class="modal' + (o.wide ? " wide" : "") + '" role="dialog" aria-modal="true" aria-labelledby="mTitle">' +
      (o.icon ? '<div class="m-icon ' + (o.iconCls || "") + '" aria-hidden="true"><svg><use href="#' + o.icon + '"/></svg></div>' : "") +
      '<h3 id="mTitle">' + NP.esc(o.title) + '</h3><div class="alert m-err" role="alert" hidden></div><div class="m-body">' + (o.body || "") + '</div><div class="actions m-actions"></div></div>';
    var prevFocus = document.activeElement, closed = false, primary = null;
    var api = {
      el: back,
      close: function () { close(); },
      error: function (msg) { var e = $(".m-err", back); e.textContent = msg || ""; e.hidden = !msg; if (msg) e.scrollIntoView({ block: "nearest" }); }
    };
    function close() {
      if (closed) return; closed = true;
      document.removeEventListener("keydown", onKey);
      back.remove();
      if (prevFocus && prevFocus.focus) try { prevFocus.focus(); } catch (e) {}
      if (o.onClose) o.onClose();
    }
    function onKey(e) {
      if (e.key === "Escape" && o.dismissable !== false) close();
      else if (e.key === "Enter" && primary && e.target.matches("input:not([type=checkbox]):not([type=range]),select") && !primary.disabled) { e.preventDefault(); primary.click(); }
    }
    document.addEventListener("keydown", onKey);
    if (o.dismissable !== false) back.addEventListener("mousedown", function (e) { if (e.target === back) close(); });
    var bar = $(".m-actions", back);
    (o.actions || []).forEach(function (a) {
      var b = document.createElement("button");
      b.type = "button"; b.className = "btn " + (a.cls || "btn-ghost"); b.textContent = a.label;
      if (a.primary) primary = b;
      b.addEventListener("click", function () {
        api.error("");
        var r = a.onClick ? a.onClick(close, b, back, api) : close();
        if (r && typeof r.then === "function") {
          var old = b.textContent; b.disabled = true; b.textContent = "Working...";
          r.then(function () { if (!closed) { b.disabled = false; b.textContent = old; } },
            function (err) { b.disabled = false; b.textContent = old; api.error((err && err.message) || "Something went wrong."); });
        }
      });
      bar.appendChild(b);
    });
    document.body.appendChild(back);
    var first = $("input:not([type=hidden]):not([disabled]),select,textarea", back) || $(".m-actions .btn:last-child", back);
    if (first) first.focus();
    if (o.onOpen) o.onOpen(back, api);
    return api;
  };

  NP.confirm = function (o) {
    return new Promise(function (resolve) {
      var done = false;
      NP.modal({
        title: o.title, icon: o.icon || (o.danger ? "i-alert" : "i-check"), iconCls: o.danger ? "danger" : "",
        body: '<p class="muted" style="margin:0">' + (o.html || NP.esc(o.message || "")) + "</p>",
        onClose: function () { if (!done) resolve(false); },
        actions: [{ label: o.cancelLabel || "Cancel" },
          { label: o.confirmLabel || "Confirm", cls: o.danger ? "btn-danger-solid" : "btn-primary", primary: true, onClick: function (close) { done = true; resolve(true); close(); } }]
      });
    });
  };

  /* ---------- popovers: hover, keyboard focus and click-to-pin ---------- */
  NP.tip = (function () {
    var el = document.createElement("div");
    el.className = "popover"; el.setAttribute("role", "tooltip"); el.hidden = true;
    document.body.appendChild(el);
    var pinned = false, action = null;
    function place(a) {
      var r = a.getBoundingClientRect();
      el.hidden = false; el.style.transform = "translate(0,0)";
      var w = el.offsetWidth, h = el.offsetHeight;
      var x = Math.max(8, Math.min(r.left + r.width / 2 - w / 2, window.innerWidth - w - 8));
      var below = r.top - h - 12 < 8, y = below ? r.bottom + 12 : r.top - h - 12;
      el.classList.toggle("below", below);
      el.style.setProperty("--ax", Math.max(14, Math.min(w - 14, r.left + r.width / 2 - x)) + "px");
      el.style.transform = "translate(" + Math.round(x) + "px," + Math.round(y) + "px)";
    }
    function close() { pinned = false; action = null; el.classList.remove("pinned"); el.hidden = true; }
    var api = {
      show: function (a, html) { if (pinned) return; el.innerHTML = html; place(a); },
      hide: function () { if (!pinned) el.hidden = true; },
      pin: function (a, html, onAction) { pinned = false; el.innerHTML = html; el.classList.add("pinned"); place(a); pinned = true; action = onAction || null; },
      close: close,
      bind: function (root, selector, build) {
        function over(e) {
          var t = e.target.closest && e.target.closest(selector);
          if (!t || !root.contains(t) || pinned) return;
          if (e.type === "focusin" && /^(INPUT|SELECT|TEXTAREA)$/.test(t.tagName)) return;   // fields only tip on hover
          var h = build(t); if (h) api.show(t, h);
        }
        function out(e) { var t = e.target.closest && e.target.closest(selector); if (t && !t.contains(e.relatedTarget)) api.hide(); }
        root.addEventListener("mouseover", over); root.addEventListener("mouseout", out);
        root.addEventListener("focusin", over); root.addEventListener("focusout", out);
      }
    };
    el.addEventListener("click", function (e) { var b = e.target.closest("[data-pop-action]"); if (b && action) { var fn = action; close(); fn(); } });
    document.addEventListener("mousedown", function (e) { if (pinned && !el.contains(e.target)) close(); }, true);
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") close(); });
    window.addEventListener("scroll", function () { if (!pinned) el.hidden = true; }, true);
    window.addEventListener("resize", close);
    return api;
  })();
  /* any element with data-tip="text" gets a hover/focus tooltip */
  NP.tip.bind(document, "[data-tip]", function (t) { return '<div class="pop-row" style="margin:0;color:inherit">' + NP.esc(t.dataset.tip) + "</div>"; });

  NP.field = function (label, control, help, cls) {
    return '<label class="field ' + (cls || "") + '"><span>' + label + "</span>" + control + (help ? '<div class="help">' + help + "</div>" : "") + "</label>";
  };

  /* ---------- theme + nav ---------- */
  var themeBtn = $("#themeBtn");
  if (themeBtn) themeBtn.addEventListener("click", function () {
    var root = document.documentElement;
    var cur = root.getAttribute("data-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    var next = cur === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    try { localStorage.setItem("np-theme", next); } catch (e) {}
    document.dispatchEvent(new Event("np-theme"));
  });
  var menuBtn = $("#menuBtn"), nav = $("#navLinks");
  if (menuBtn) menuBtn.addEventListener("click", function () {
    var open = nav.classList.toggle("open");
    menuBtn.setAttribute("aria-expanded", open);
  });

  /* ---------- assistant ---------- */
  var chat = $("#chat"), fab = $("#chatFab"), body = $("#chatBody"), chips = $("#chatChips"), form = $("#chatForm"), input = $("#chatInput");
  var KEY = "np-chat", history = [];
  try { history = JSON.parse(sessionStorage.getItem(KEY) || "[]"); } catch (e) {}
  var startChips = ["Find parking", "Best time to arrive", "How does the AI work?", "Parking kahan milegi?"];

  function fmt(t) { return NP.esc(t).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>"); }
  function addMsg(who, text, link, save) {
    var el = document.createElement("div");
    el.className = "msg msg-" + who;
    el.innerHTML = fmt(text) + (link ? '<br><a class="msg-link" href="' + NP.esc(link.url) + '">' + NP.esc(link.label) + "</a>" : "");
    body.appendChild(el);
    body.scrollTop = body.scrollHeight;
    if (save !== false) {
      history.push({ who: who, text: text, link: link || null });
      history = history.slice(-30);
      try { sessionStorage.setItem(KEY, JSON.stringify(history)); } catch (e) {}
    }
    return el;
  }
  function setChips(list) {
    chips.innerHTML = "";
    (list || []).forEach(function (s) {
      var b = document.createElement("button");
      b.type = "button"; b.className = "chip"; b.textContent = s;
      b.addEventListener("click", function () { send(s); });
      chips.appendChild(b);
    });
  }
  function send(text) {
    text = (text || "").trim();
    if (!text) return;
    addMsg("user", text);
    setChips([]);
    input.value = "";
    var typing = addMsg("bot", "", null, false);
    typing.innerHTML = '<span class="dots"><span></span><span></span><span></span></span>';
    NP.api("/api/chat", { method: "POST", body: { message: text } }).then(function (r) {
      typing.remove();
      addMsg("bot", r.reply, r.link);
      setChips(r.suggestions);
    }).catch(function (e) {
      typing.remove();
      addMsg("bot", e.message, null, false);
      setChips(startChips);
    });
  }
  function openChat() {
    chat.classList.add("open"); fab.style.display = "none"; input.focus();
    try { sessionStorage.setItem("np-chat-open", "1"); } catch (e) {}
  }
  function closeChat() {
    chat.classList.remove("open"); fab.style.display = ""; fab.focus();
    try { sessionStorage.removeItem("np-chat-open"); } catch (e) {}
  }
  NP.openChat = openChat;
  if (chat) {
    if (history.length) history.forEach(function (m) { addMsg(m.who, m.text, m.link, false); });
    else addMsg("bot", "Hi, I'm Neuro. Ask me to find a bay, compare prices or forecast the busy hours. Hinglish works too.", null, false);
    setChips(startChips);
    fab.addEventListener("click", openChat);
    $("#chatClose").addEventListener("click", closeChat);
    form.addEventListener("submit", function (e) { e.preventDefault(); send(input.value); });
    chat.addEventListener("keydown", function (e) { if (e.key === "Escape") closeChat(); });
    NP.$$("[data-open-chat]").forEach(function (b) { b.addEventListener("click", openChat); });
    try { if (sessionStorage.getItem("np-chat-open")) { chat.classList.add("open"); fab.style.display = "none"; } } catch (e) {}
  }

  /* ---------- small shared renderers ---------- */
  NP.segbar = function (l) {
    var h = "", i;
    for (i = 0; i < l.occupied; i++) h += '<i class="seg-o"></i>';
    for (i = 0; i < l.reserved; i++) h += '<i class="seg-r"></i>';
    for (i = 0; i < l.blocked; i++) h += '<i class="seg-b"></i>';
    for (i = 0; i < l.free; i++) h += '<i class="seg-f"></i>';
    return '<div class="segbar" role="img" aria-label="' + l.free + " of " + l.capacity + ' bays free">' + h + "</div>";
  };
  NP.spark = function (vals) {
    var W = 120, H = 42, n = vals.length;
    var pts = vals.map(function (v, i) { return [(i / (n - 1)) * (W - 6) + 3, H - 4 - Math.min(1, Math.max(0, v)) * (H - 8)]; });
    var d = pts.map(function (p, i) { return (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1); }).join(" ");
    return '<svg class="spark" viewBox="0 0 ' + W + " " + H + '" preserveAspectRatio="none" aria-hidden="true"><path class="area" d="' + d + " L" + pts[n - 1][0] + " " + H + " L" + pts[0][0] + " " + H + 'Z"/><path class="line" d="' + d + '"/><circle cx="' + pts[0][0] + '" cy="' + pts[0][1] + '" r="3"/></svg>';
  };
  NP.trendText = function (t) { return { rising: "Filling up", falling: "Emptying", steady: "Steady" }[t] || ""; };
  NP.cssVar = function (n) { return getComputedStyle(document.documentElement).getPropertyValue(n).trim(); };
  NP.statusText = { reserved: "Reserved", active: "Parked", completed: "Completed", cancelled: "Cancelled", no_show: "No-show" };
  NP.empty = function (title, sub) {
    return '<div class="empty"><svg class="cone" aria-hidden="true"><use href="#cone"/></svg><h3>' + NP.esc(title) + "</h3>" + (sub ? "<p>" + NP.esc(sub) + "</p>" : "") + "</div>";
  };
  NP.every = function (ms, fn) { setInterval(function () { if (!document.hidden) fn(); }, ms); };

  /* one-off messages from the server (logged in, logged out, account created) */
  var flash = document.body.dataset.flash;
  if (flash) setTimeout(function () { NP.toast(flash, "ok"); }, 250);
})();
