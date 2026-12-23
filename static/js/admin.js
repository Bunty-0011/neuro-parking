/* Operations console: overview, lots and bays, bookings, users, alerts, pricing and AI. */
(function () {
  "use strict";
  var NP = window.NP, $ = NP.$, $$ = NP.$$, esc = NP.esc;
  var S = { lots: [], bayLot: null, histLot: null, bays: null, bk: { q: "", status: "", offset: 0, limit: 25, total: 0, rows: {} }, ov: null, alerts: [], users: [], tab: "overview" };
  var charts = {};
  var KIND_NAME = { mall: "Shopping mall", office: "Office park", station: "Railway or metro station", airport: "Airport", campus: "Campus" };
  var BAY_KIND = { standard: "Standard", ev: "EV charging", accessible: "Accessible", compact: "Compact" };
  var STATE_NAME = { free: "Free", occupied: "Taken", reserved: "Held for a booking", blocked: "Closed for maintenance" };
  var DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  var pad = function (n) { return String(n).padStart(2, "0"); };

  /* ------------------------------------------------------------ helpers */
  function col() { return { ink: NP.cssVar("--ink-2"), grid: NP.cssVar("--line"), blue: NP.cssVar("--sign-text"), paint: NP.cssVar("--paint"), free: NP.cssVar("--free"), taken: NP.cssVar("--taken") }; }
  function short(v) { return NP.cur + (v >= 100000 ? +(v / 100000).toFixed(1) + "L" : v >= 1000 ? +(v / 1000).toFixed(0) + "k" : v); }
  function chart(id, cfg) { if (charts[id]) charts[id].destroy(); charts[id] = new Chart($("#" + id), cfg); }
  function axes(c, extra) { return Object.assign({ x: { ticks: { color: c.ink, maxRotation: 0, autoSkip: true, maxTicksLimit: 8 }, grid: { color: c.grid } }, y: { beginAtZero: true, ticks: { color: c.ink }, grid: { color: c.grid } } }, extra || {}); }
  function base(c, legend) { return { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: !!legend, labels: { color: c.ink, usePointStyle: true } } } }; }
  function hours(l) { return (l.open_hour === 0 && l.close_hour === 24) ? "24 hours" : pad(l.open_hour) + ":00 to " + pad(l.close_hour % 24) + ":00"; }
  function hourOpts(from, to, sel) { var h = ""; for (var i = from; i <= to; i++) h += '<option value="' + i + '"' + (i === sel ? " selected" : "") + ">" + pad(i % 24) + ":00</option>"; return h; }
  function kindOpts(map, sel) { return Object.keys(map).map(function (k) { return '<option value="' + k + '"' + (k === sel ? " selected" : "") + ">" + map[k] + "</option>"; }).join(""); }
  function empty(t, sub) { return NP.empty(t, sub); }
  function debounce(fn, ms) { var t; return function () { var a = arguments, th = this; clearTimeout(t); t = setTimeout(function () { fn.apply(th, a); }, ms); }; }
  function info(title, msg) { NP.modal({ title: title, icon: "i-alert", iconCls: "danger", body: '<p class="muted" style="margin:0">' + esc(msg) + "</p>", actions: [{ label: "OK", cls: "btn-primary", primary: true }] }); }
  function fail(e) { if (e.status === 409) info("That can't be done yet", e.message); else NP.toast(e.message, "err"); }
  function iconBtn(act, id, icon, tip, cls) { return '<button type="button" class="btn-icon ' + (cls || "") + '" data-act="' + act + '" data-id="' + id + '" data-tip="' + esc(tip) + '" aria-label="' + esc(tip) + '"><svg><use href="#' + icon + '"/></svg></button>'; }
  function api(url, method, body) { return NP.api(url, { method: method || "GET", body: body }); }
  function kv(rows) { return '<dl class="kv-list">' + rows.map(function (r) { return "<dt>" + r[0] + "</dt><dd>" + r[1] + "</dd>"; }).join("") + "</dl>"; }

  /* ---------------------------------------------------------------- tabs */
  var TABS = ["overview", "lots", "bookings", "users", "alerts", "settings"];
  var loaders = {};
  function showTab(name, focus) {
    if (TABS.indexOf(name) < 0) name = "overview";
    S.tab = name;
    TABS.forEach(function (t) {
      var on = t === name, b = $("#tab-" + t);
      b.setAttribute("aria-selected", on); b.tabIndex = on ? 0 : -1; $("#pane-" + t).hidden = !on;
    });
    if (focus) $("#tab-" + name).focus();
    NP.tip.close();
    try { history.replaceState(null, "", "#" + name); } catch (e) {}
    loaders[name]();
  }
  $$(".admin-nav [role=tab]").forEach(function (b) { b.addEventListener("click", function () { showTab(b.dataset.tab); }); });
  $(".admin-nav").addEventListener("keydown", function (e) {
    var i = TABS.indexOf(S.tab), n = null;
    if (e.key === "ArrowDown" || e.key === "ArrowRight") n = TABS[(i + 1) % TABS.length];
    else if (e.key === "ArrowUp" || e.key === "ArrowLeft") n = TABS[(i + TABS.length - 1) % TABS.length];
    else if (e.key === "Home") n = TABS[0]; else if (e.key === "End") n = TABS[TABS.length - 1];
    if (n) { e.preventDefault(); showTab(n, true); }
  });
  window.addEventListener("hashchange", function () { var h = location.hash.slice(1); if (h && h !== S.tab) showTab(h); });
  function reload() { loaders[S.tab](); }

  /* ------------------------------------------------------------ overview */
  loaders.overview = function () { return api("/api/admin/overview").then(drawOverview).catch(fail); };
  function drawOverview(o) {
    S.ov = o; var c = col(), k = o.kpi;
    $("#condNote").textContent = [o.rain ? "Rain mode is on." : "", o.event ? "Event mode is on." : ""].join(" ").trim();
    $("#kpis").innerHTML = [[NP.money(Math.round(k.revenue_today)), "revenue today", "Money collected from bookings closed since midnight"], [k.bookings_today, "bookings today", "Reservations that start today, cancelled ones not counted"], [k.active_now, "vehicles parked now", "Cars that have checked in and not yet left"], [NP.pct(k.avg_occupancy), "average occupancy", "Average of how full each live car park is"], [k.no_shows_7d, "no-shows this week", "Reserved bays that were released because nobody arrived"]]
      .map(function (x) { return '<div class="kpi" data-tip="' + x[2] + '"><b>' + x[0] + "</b><span>" + x[1] + "</span></div>"; }).join("");
    var labels = o.days.map(function (d) { return new Date(d + "T00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short" }); });
    chart("revChart", { type: "bar", data: { labels: labels, datasets: [{ label: "Revenue", data: o.revenue, backgroundColor: c.blue, borderRadius: 3 }] },
      options: Object.assign(base(c), { scales: axes(c, { y: { beginAtZero: true, ticks: { color: c.ink, callback: short }, grid: { color: c.grid } } }) }) });
    chart("lotChart", { type: "bar", data: { labels: o.by_lot.map(function (l) { return l.name; }), datasets: [{ data: o.by_lot.map(function (l) { return l.revenue; }), backgroundColor: c.paint, borderRadius: 3 }] },
      options: Object.assign(base(c), { indexAxis: "y", scales: { x: { ticks: { color: c.ink, callback: short }, grid: { color: c.grid } }, y: { ticks: { color: c.ink }, grid: { display: false } } } }) });

    $("#lotsNow").innerHTML = o.lots.length ? '<table class="tbl"><tbody>' + o.lots.map(function (l) {
      return "<tr><td><strong>" + esc(l.name) + '</strong><div class="segbar" style="margin-top:6px"><i class="seg-o" style="flex:' + l.occupied + '"></i><i class="seg-r" style="flex:' + l.reserved + '"></i><i class="seg-b" style="flex:' + l.blocked + '"></i><i class="seg-f" style="flex:' + l.free + '"></i></div></td>' +
        '<td class="num">' + l.free + ' free<br><span class="muted small">' + NP.pct(l.occupancy) + ' full</span></td><td class="num">x' + l.multiplier + '<br><span class="muted small">' + NP.trendText(l.trend).toLowerCase() + "</span></td></tr>";
    }).join("") + "</tbody></table>" : empty("No active lots", "Add a parking location to get started.");

    var max = Math.max.apply(null, [].concat.apply([], o.heatmap)) || 1, h = "<span></span>";
    for (var i = 0; i < 24; i++) h += '<span class="hh">' + (i % 3 === 0 ? i : "") + "</span>";
    o.heatmap.forEach(function (row, d) {
      h += '<span class="hl">' + DAYS[d] + "</span>";
      row.forEach(function (v, hr) { h += '<span class="hc" data-d="' + d + '" data-h="' + hr + '" data-v="' + v + '" style="--v:' + (v / max).toFixed(2) + '"></span>'; });
    });
    $("#heat").innerHTML = h;

    var sel = $("#histLot");
    if (!S.histLot || !o.lots.some(function (l) { return l.id === S.histLot; })) S.histLot = o.lots.length ? o.lots[0].id : null;
    sel.innerHTML = o.lots.map(function (l) { return '<option value="' + l.id + '"' + (l.id === S.histLot ? " selected" : "") + ">" + esc(l.name) + "</option>"; }).join("");
    loadHistory();
  }
  NP.tip.bind($("#heat"), ".hc", function (t) {
    return '<div class="pop-title"><b>' + DAYS[+t.dataset.d] + " " + pad(+t.dataset.h) + ':00</b></div><div class="pop-row">' + t.dataset.v + " bookings started in this hour</div>";
  });
  function loadHistory() {
    if (!S.histLot) return;
    api("/api/admin/lots/" + S.histLot + "/history").then(function (r) {
      var c = col(), t = function (iso) { return new Date(iso).toLocaleString("en-IN", { weekday: "short", hour: "numeric", hour12: true }); };
      var lab = r.past.map(function (p) { return t(p.ts); }).concat(r.future.map(function (p) { return t(p.ts); }));
      var nulls = function (n) { return new Array(n).fill(null); };
      var actual = r.past.map(function (p) { return Math.round(p.actual * 100); }).concat(nulls(r.future.length));
      var pred = r.past.map(function (p) { return Math.round(p.predicted * 100); }).concat(r.future.map(function (p) { return Math.round(p.predicted * 100); }));
      chart("histChart", { type: "line", data: { labels: lab, datasets: [
        { label: "Sensors (actual)", data: actual, borderColor: c.blue, backgroundColor: c.blue + "22", fill: true, tension: .3, pointRadius: 0, borderWidth: 2.5 },
        { label: "Model forecast", data: pred, borderColor: c.paint, borderDash: [6, 4], tension: .3, pointRadius: 0, borderWidth: 3 }] },
        options: Object.assign(base(c, true), { interaction: { mode: "index", intersect: false }, scales: axes(c, { y: { min: 0, max: 100, ticks: { color: c.ink, callback: function (v) { return v + "%"; } }, grid: { color: c.grid } } }) }) });
    }).catch(fail);
  }
  $("#histLot").addEventListener("change", function (e) { S.histLot = +e.target.value; loadHistory(); });

  /* ------------------------------------------------------- lots and bays */
  function ensureLots() { return S.lots.length ? Promise.resolve(S.lots) : api("/api/admin/lots").then(function (r) { S.lots = r.lots; return S.lots; }); }

  loaders.lots = function () {
    return api("/api/admin/lots").then(function (r) {
      S.lots = r.lots;
      if (!S.bayLot || !S.lots.some(function (l) { return l.id === S.bayLot; })) S.bayLot = S.lots.length ? S.lots[0].id : null;
      drawLots(); drawBayLotSelect(); loadBays();
    }).catch(fail);
  };
  function drawLots() {
    var box = $("#lotsTable");
    if (!S.lots.length) { box.innerHTML = empty("No parking locations yet", "Use Add parking location to create the first one."); return; }
    box.innerHTML = '<table class="tbl"><thead><tr><th>Lot</th><th>Bays</th><th>Rate</th><th>Hours</th><th>Now</th><th>Status</th><th class="num">Actions</th></tr></thead><tbody>' +
      S.lots.map(function (l) {
        var k = l.kinds || {};
        return '<tr data-id="' + l.id + '"><td><div class="cell-lot"><span class="p-sign sm" aria-hidden="true">P</span><div><strong>' + esc(l.name) + '</strong><span class="sub">' + KIND_NAME[l.kind] + (l.address ? ", " + esc(l.address) : "") + "</span></div></div></td>" +
          "<td><strong>" + l.capacity + '</strong><span class="sub">' + (k.ev || 0) + " EV, " + (k.accessible || 0) + " accessible, " + (k.compact || 0) + " compact</span></td>" +
          "<td><strong>" + NP.money(l.base_rate) + '/h</strong><span class="sub">now ' + NP.money(l.price_now) + " (x" + l.multiplier + ")</span></td>" +
          "<td>" + hours(l) + '<span class="sub">' + (l.covered ? "Covered" : "Open air") + "</span></td>" +
          '<td class="occ-cell" data-id="' + l.id + '"><span class="occ-bar' + (l.occupancy >= .85 ? " hot" : "") + '"><i style="width:' + Math.round(l.occupancy * 100) + '%"></i></span>' + NP.pct(l.occupancy) + "</td>" +
          '<td><span class="status ' + (l.active ? "s-live" : "s-archived") + '">' + (l.active ? "Live" : "Archived") + '</span><span class="sub">' + l.live_bookings + " upcoming</span></td>" +
          '<td><div class="row-actions">' + iconBtn("bays", l.id, "i-map", "Edit bays") + iconBtn("edit", l.id, "i-edit", "Edit lot details") +
          iconBtn("archive", l.id, "i-archive", l.active ? "Archive (hide from drivers)" : "Restore to drivers") + iconBtn("delete", l.id, "i-trash", "Delete permanently", "danger") + "</div></td></tr>";
      }).join("") + "</tbody></table>";
  }
  NP.tip.bind($("#lotsTable"), ".occ-cell", function (t) {
    var l = S.lots.find(function (x) { return x.id === +t.dataset.id; }); if (!l) return "";
    return '<div class="pop-title"><b>' + esc(l.name) + '</b></div><div class="pop-row">' + NP.pct(l.occupancy) + " full right now, " + l.live_bookings + ' upcoming bookings</div><div class="pop-row">Revenue, last 30 days: ' + NP.money(l.revenue_30d) + "</div>";
  });
  $("#lotsTable").addEventListener("click", function (e) {
    var b = e.target.closest("[data-act]"); if (!b) return;
    var l = S.lots.find(function (x) { return x.id === +b.dataset.id; }); if (!l) return;
    NP.tip.close();
    if (b.dataset.act === "bays") { S.bayLot = l.id; $("#bayLot").value = l.id; loadBays(); $("#adminMap").scrollIntoView({ behavior: "smooth", block: "center" }); }
    else if (b.dataset.act === "edit") openLotForm(l);
    else if (b.dataset.act === "archive") toggleArchive(l);
    else if (b.dataset.act === "delete") deleteLot(l);
  });

  function toggleArchive(l) {
    if (!l.active) { api("/api/admin/lots/" + l.id, "PATCH", { active: true }).then(function () { NP.toast(l.name + " is live again.", "ok"); reload(); }).catch(fail); return; }
    NP.confirm({ title: "Archive " + l.name + "?", confirmLabel: "Archive lot", html: "Drivers won't see this lot or be able to book it. Past bookings and revenue are kept, and you can restore it any time." })
      .then(function (ok) { if (ok) api("/api/admin/lots/" + l.id, "PATCH", { active: false }).then(function () { NP.toast(l.name + " archived.", "ok"); reload(); }).catch(fail); });
  }
  function deleteLot(l) {
    NP.confirm({ title: "Delete " + l.name + "?", danger: true, confirmLabel: "Delete forever", html: "This removes the lot and all of its bays. It only works for lots that never had a booking. Otherwise use Archive." })
      .then(function (ok) { if (ok) api("/api/admin/lots/" + l.id, "DELETE").then(function () { NP.toast(l.name + " deleted.", "ok"); reload(); }).catch(fail); });
  }

  /* ---- add / edit lot */
  function lotFormHtml(l) {
    var d = l || { name: "", kind: "mall", address: "", base_rate: 40, covered: 1, open_hour: 0, close_hour: 24 };
    var is24 = d.open_hour === 0 && d.close_hour === 24;
    var h = '<div class="form-grid">' +
      NP.field("Name", '<input class="input" id="lfName" maxlength="60" value="' + esc(d.name) + '" placeholder="Example: Harbor Mall P1">', "", "full") +
      NP.field("Type", '<select class="select" id="lfKind">' + kindOpts(KIND_NAME, d.kind) + "</select>", "Decides the demand pattern the AI uses") +
      NP.field("Base rate per hour", '<input class="input" id="lfRate" type="number" min="1" max="1000" step="1" value="' + d.base_rate + '">', "Before demand pricing") +
      NP.field("Address or landmark", '<input class="input" id="lfAddr" maxlength="80" value="' + esc(d.address || "") + '" placeholder="Level P1, east entrance">', "", "full") +
      '<div class="full"><label class="check"><input type="checkbox" id="lf24"' + (is24 ? " checked" : "") + "><span>Open 24 hours</span></label></div>" +
      NP.field("Opens", '<select class="select" id="lfOpen"' + (is24 ? " disabled" : "") + ">" + hourOpts(0, 23, is24 ? 8 : d.open_hour) + "</select>") +
      NP.field("Closes", '<select class="select" id="lfClose"' + (is24 ? " disabled" : "") + ">" + hourOpts(1, 24, is24 ? 22 : d.close_hour) + "</select>") +
      '<div class="full"><label class="check"><input type="checkbox" id="lfCovered"' + (d.covered ? " checked" : "") + "><span>Covered parking</span></label></div>";
    if (!l) {
      h += '<div class="form-sub full">Bay layout <span class="cap-prev" id="capPrev"></span></div>' +
        NP.field("Rows", '<input class="input" id="lfRows" type="number" min="1" max="20" value="5">') + NP.field("Bays per row", '<input class="input" id="lfCols" type="number" min="1" max="20" value="10">') +
        NP.field("EV charging bays", '<input class="input" id="lfEv" type="number" min="0" value="4">') + NP.field("Accessible bays", '<input class="input" id="lfAcc" type="number" min="0" value="2">') +
        NP.field("Compact bays", '<input class="input" id="lfCmp" type="number" min="0" value="4">', "You can add, remove or retype any bay later in the Bay editor.");
    } else {
      h += '<div class="full help">Layout is ' + l.rows + " rows by " + l.cols + " columns (" + l.capacity + " bays). Change it in the Bay editor.</div>";
    }
    return h + "</div>";
  }
  function openLotForm(l) {
    NP.modal({
      title: l ? "Edit " + l.name : "Add parking location", icon: "i-lot", wide: true, body: lotFormHtml(l),
      onOpen: function (m) {
        var t24 = $("#lf24", m), o = $("#lfOpen", m), c = $("#lfClose", m);
        t24.addEventListener("change", function () { o.disabled = c.disabled = t24.checked; });
        var prev = $("#capPrev", m);
        function upd() {
          var r = +$("#lfRows", m).value || 0, cc = +$("#lfCols", m).value || 0, sp = (+$("#lfEv", m).value || 0) + (+$("#lfAcc", m).value || 0) + (+$("#lfCmp", m).value || 0);
          prev.textContent = r * cc + " bays" + (sp > r * cc ? ", too many special bays" : ", " + Math.max(0, r * cc - sp) + " standard");
        }
        if (prev) { ["lfRows", "lfCols", "lfEv", "lfAcc", "lfCmp"].forEach(function (id) { $("#" + id, m).addEventListener("input", upd); }); upd(); }
      },
      actions: [{ label: "Cancel" }, { label: l ? "Save changes" : "Add location", cls: "btn-primary", primary: true, onClick: function (close, b, m) {
        var is24 = $("#lf24", m).checked;
        var body = { name: $("#lfName", m).value, kind: $("#lfKind", m).value, address: $("#lfAddr", m).value, base_rate: $("#lfRate", m).value,
          covered: $("#lfCovered", m).checked, open_hour: is24 ? 0 : +$("#lfOpen", m).value, close_hour: is24 ? 24 : +$("#lfClose", m).value };
        if (!l) Object.assign(body, { rows: $("#lfRows", m).value, cols: $("#lfCols", m).value, ev: $("#lfEv", m).value, acc: $("#lfAcc", m).value, compact: $("#lfCmp", m).value });
        return api(l ? "/api/admin/lots/" + l.id : "/api/admin/lots", l ? "PATCH" : "POST", body).then(function (r) {
          close();
          NP.toast(l ? "Lot updated." : "Parking location added. Fine-tune its bays below.", "ok");
          if (!l) { S.bayLot = r.id; S.lots = []; if (S.tab !== "lots") showTab("lots"); else reload(); } else reload();
        });
      } }]
    });
  }

  /* ---- bay editor */
  function drawBayLotSelect() {
    $("#bayLot").innerHTML = S.lots.map(function (l) { return '<option value="' + l.id + '"' + (l.id === S.bayLot ? " selected" : "") + ">" + esc(l.name) + (l.active ? "" : " (archived)") + "</option>"; }).join("");
  }
  $("#bayLot").addEventListener("change", function (e) { S.bayLot = +e.target.value; loadBays(); });
  function loadBays() {
    var box = $("#adminMap");
    if (!S.bayLot) { box.innerHTML = empty("Add a parking location first"); $("#bayMeta").textContent = ""; return Promise.resolve(); }
    return api("/api/admin/lots/" + S.bayLot + "/bays").then(function (d) {
      NP.setServerTime(d.now); S.bays = d;
      NP.renderMap(box, d, { admin: true, editable: true, onSelect: openBay, onAdd: function (r, c) { openAddBay(r, c); } });
      var n = { free: 0, occupied: 0, reserved: 0, blocked: 0 }; d.slots.forEach(function (s) { n[s.state]++; });
      $("#bayMeta").textContent = d.slots.length + " bays: " + n.free + " free, " + n.occupied + " taken, " + n.reserved + " held, " + n.blocked + " closed";
    }).catch(fail);
  }
  function openBay(id, state, slot) {
    slot = slot || S.bays.slots.find(function (s) { return s.id === id; });
    var live = !!slot.booking;
    NP.modal({
      title: "Bay " + slot.label, icon: "i-lot",
      body: kv([["Position", "Row " + String.fromCharCode(65 + slot.r) + ", column " + (slot.c + 1)], ["Status now", STATE_NAME[slot.state]]]
        .concat(slot.booking ? [["Booking", '<a href="/ticket/' + slot.booking.code + '">' + slot.booking.code + "</a>, " + esc(slot.booking.vehicle_no) + ", until " + NP.fmtTime(slot.booking.end)]] : [])) +
        NP.field("Bay type", '<select class="select" id="bType"' + (live ? " disabled" : "") + ">" + kindOpts(BAY_KIND, slot.kind) + "</select>") +
        '<label class="check"><input type="checkbox" id="bBlock"' + (slot.state === "blocked" ? " checked" : "") + (live ? " disabled" : "") + "><span>Closed for maintenance (drivers can't book it)</span></label>" +
        (live ? '<p class="help">This bay has a live booking, so it can only be edited once that booking ends.</p>' : ""),
      actions: [
        { label: "Delete bay", cls: "btn-danger", onClick: function (close) {
          close();
          NP.confirm({ title: "Delete bay " + slot.label + "?", danger: true, confirmLabel: "Delete bay", html: "This removes the bay from the layout. Bays that have booking history can't be deleted; close them for maintenance instead." })
            .then(function (ok) { if (ok) api("/api/admin/slots/" + slot.id, "DELETE").then(function () { NP.toast("Bay deleted.", "ok"); loadBays(); }).catch(fail); });
        } },
        { label: "Cancel" },
        { label: "Save", cls: "btn-primary", primary: true, onClick: function (close, b, m) {
          if (live) { close(); return; }
          return api("/api/admin/slots/" + slot.id, "PATCH", { kind: $("#bType", m).value, blocked: $("#bBlock", m).checked }).then(function () { close(); NP.toast("Bay " + slot.label + " updated.", "ok"); loadBays(); });
        } }]
    });
  }
  function openAddBay(r, c) {
    NP.modal({
      title: "Add a bay", icon: "i-plus",
      body: '<p class="muted" style="margin-top:0">New bay at row ' + String.fromCharCode(65 + r) + ", column " + (c + 1) + ".</p>" + NP.field("Bay type", '<select class="select" id="nbType">' + kindOpts(BAY_KIND, "standard") + "</select>"),
      actions: [{ label: "Cancel" }, { label: "Add bay", cls: "btn-primary", primary: true, onClick: function (close, b, m) {
        return api("/api/admin/lots/" + S.bayLot + "/slots", "POST", { r: r, c: c, kind: $("#nbType", m).value }).then(function () { close(); NP.toast("Bay added.", "ok"); loadBays(); });
      } }]
    });
  }
  function openAddBays() {
    ensureLots().then(function (lots) {
      var live = lots.filter(function (l) { return l.active; }); if (!live.length) return info("No lots yet", "Add a parking location first.");
      var cur = S.bayLot && live.some(function (l) { return l.id === S.bayLot; }) ? S.bayLot : live[0].id;
      NP.modal({
        title: "Add bays", icon: "i-plus",
        body: NP.field("Lot", '<select class="select" id="abLot">' + live.map(function (l) { return '<option value="' + l.id + '"' + (l.id === cur ? " selected" : "") + ">" + esc(l.name) + "</option>"; }).join("") + "</select>") +
          '<div class="form-grid">' + NP.field("How many", '<input class="input" id="abCount" type="number" min="1" max="60" value="4">') + NP.field("Bay type", '<select class="select" id="abType">' + kindOpts(BAY_KIND, "standard") + "</select>") + "</div>" +
          '<p class="help">Empty spots in the layout are filled first. If there are none, new rows are added at the end.</p>',
        actions: [{ label: "Cancel" }, { label: "Add bays", cls: "btn-primary", primary: true, onClick: function (close, b, m) {
          var id = +$("#abLot", m).value;
          return api("/api/admin/lots/" + id + "/slots", "POST", { count: +$("#abCount", m).value, kind: $("#abType", m).value }).then(function (r) {
            close(); NP.toast(r.added + (r.added === 1 ? " bay" : " bays") + " added.", "ok"); S.bayLot = id; S.lots = [];
            if (S.tab !== "lots") showTab("lots"); else reload();
          });
        } }]
      });
    }).catch(fail);
  }
  $("#addBaysBtn").addEventListener("click", openAddBays);
  $("#addRowBtn").addEventListener("click", function () {
    if (!S.bayLot) return;
    var cols = S.bays ? S.bays.layout.cols : "?";
    NP.modal({ title: "Add a row of bays", icon: "i-plus", body: '<p class="muted" style="margin-top:0">Adds one new row of ' + cols + " bays at the bottom of the layout.</p>" + NP.field("Bay type", '<select class="select" id="arType">' + kindOpts(BAY_KIND, "standard") + "</select>"),
      actions: [{ label: "Cancel" }, { label: "Add row", cls: "btn-primary", primary: true, onClick: function (close, b, m) {
        return api("/api/admin/lots/" + S.bayLot + "/rows", "POST", { kind: $("#arType", m).value }).then(function () { close(); NP.toast("Row added.", "ok"); loadBays(); });
      } }] });
  });
  $("#burstBtn").addEventListener("click", function () { if (S.bayLot) api("/api/admin/lots/" + S.bayLot + "/burst", "POST", { count: 8 }).then(function (r) { NP.toast(r.filled + " vehicles just arrived.", "ok"); loadBays(); }).catch(fail); });
  $("#clearBtn").addEventListener("click", function () { if (S.bayLot) api("/api/admin/lots/" + S.bayLot + "/burst", "POST", { clear: true }).then(function () { NP.toast("Walk-in vehicles cleared.", "ok"); loadBays(); }).catch(fail); });
  $$("[data-act=add-lot]").forEach(function (b) { b.addEventListener("click", function () { openLotForm(null); }); });
  $$("[data-act=add-bays]").forEach(function (b) { b.addEventListener("click", openAddBays); });

  /* ------------------------------------------------------------ bookings */
  loaders.bookings = function () {
    var b = S.bk, qs = new URLSearchParams({ q: b.q, status: b.status, limit: b.limit, offset: b.offset });
    return api("/api/admin/bookings?" + qs).then(function (r) {
      b.total = r.total; b.rows = {};
      var box = $("#bkTable");
      if (!r.bookings.length) { box.innerHTML = empty("No bookings found", b.q || b.status ? "Try a different search or filter." : "Bookings will show up here."); return; }
      box.innerHTML = '<table class="tbl"><thead><tr><th>Ticket</th><th>Lot and bay</th><th>Vehicle</th><th>Driver</th><th>Arrives</th><th>Status</th><th class="num">Amount</th></tr></thead><tbody>' +
        r.bookings.map(function (x) {
          b.rows[x.code] = x;
          return '<tr class="click" data-tip="Click to see the full booking and act on it" data-code="' + x.code + '" tabindex="0"><td><strong>' + x.code + "</strong></td><td>" + esc(x.lot) + ", " + esc(x.slot) + "</td><td>" + esc(x.vehicle_no) + "</td><td>" + esc(x.driver) + '<span class="sub">' + esc(x.email) + "</span></td><td>" + NP.fmtDT(x.start_at) +
            '</td><td><span class="status s-' + x.status + '">' + NP.statusText[x.status] + '</span></td><td class="num">' + NP.money(x.final_fee != null ? x.final_fee : x.est_fee) + "</td></tr>";
        }).join("") + '</tbody></table><div class="pager"><span>Showing ' + (b.offset + 1) + " to " + (b.offset + r.bookings.length) + " of " + b.total + '</span><span><button class="btn btn-ghost btn-sm" data-pg="-1"' + (b.offset ? "" : " disabled") + '>Previous</button> <button class="btn btn-ghost btn-sm" data-pg="1"' + (b.offset + b.limit < b.total ? "" : " disabled") + ">Next</button></span></div>";
    }).catch(fail);
  };
  $("#bkSearch").addEventListener("input", debounce(function (e) { S.bk.q = e.target.value; S.bk.offset = 0; loaders.bookings(); }, 300));
  $("#bkStatus").addEventListener("click", function (e) {
    var b = e.target.closest("[data-status]"); if (!b) return;
    $$("#bkStatus .chip").forEach(function (c) { c.setAttribute("aria-pressed", c === b); });
    S.bk.status = b.dataset.status; S.bk.offset = 0; loaders.bookings();
  });
  $("#bkTable").addEventListener("click", function (e) {
    var pg = e.target.closest("[data-pg]");
    if (pg) { S.bk.offset = Math.max(0, S.bk.offset + (+pg.dataset.pg) * S.bk.limit); return loaders.bookings(); }
    var tr = e.target.closest("tr[data-code]"); if (tr) openBooking(tr.dataset.code);
  });
  $("#bkTable").addEventListener("keydown", function (e) { var tr = e.target.closest("tr[data-code]"); if (tr && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); openBooking(tr.dataset.code); } });

  function openBooking(code) {
    var row = S.bk.rows[code] || {};
    api("/api/bookings/" + code).then(function (b) {
      NP.setServerTime(b.now);
      var acts = [];
      var done = function (msg) { NP.toast(msg, "ok"); reload(); };
      acts.push({ label: "Open ticket", onClick: function () { window.open(b.url, "_blank"); } });
      if (b.can_checkin) acts.push({ label: "Gate check-in", onClick: function (close) { return api("/api/bookings/" + code + "/checkin", "POST").then(function () { close(); done("Checked in."); }); } });
      if (b.can_checkout) acts.push({ label: "Check out and collect", cls: "btn-paint", onClick: function (close, bt, m) { return api("/api/bookings/" + code + "/checkout", "POST", { method: $("#bkMethod", m).value }).then(function () { close(); done("Checked out. Bill collected."); }); } });
      if (b.can_cancel) acts.push({ label: "Cancel (no fee)", cls: "btn-danger", onClick: function (close) { return api("/api/bookings/" + code + "/cancel", "POST").then(function () { close(); done("Booking cancelled, no fee charged."); }); } });
      acts.push({ label: "Close", cls: "btn-primary", primary: true });
      NP.modal({
        title: "Ticket " + code, icon: "i-ticket", wide: true,
        body: kv([["Status", '<span class="status s-' + b.status + '">' + NP.statusText[b.status] + "</span>"], ["Driver", esc(row.driver || "-") + (row.email ? ", " + esc(row.email) : "")], ["Lot and bay", esc(b.lot_name) + ", bay " + esc(b.slot)],
          ["Vehicle", esc(b.vehicle_no) + " (" + b.vehicle_type + ")"], ["Window", NP.fmtDT(b.start) + " to " + NP.fmtTime(b.end)], ["Rate", NP.money(b.hourly) + "/h (x" + b.multiplier + ")"],
          [b.final_fee != null ? "Final charge" : "Estimate", NP.money(b.final_fee != null ? b.final_fee : b.est_fee)]]
          .concat(b.checkin_at ? [["Checked in", NP.fmtDT(b.checkin_at)]] : []).concat(b.running ? [["Bill so far", NP.money(b.running.total)]] : []).concat(b.payment_method ? [["Paid by", b.payment_method.toUpperCase()]] : [])) +
          (b.can_checkout ? NP.field("Payment method", '<select class="select" id="bkMethod"><option value="upi">UPI</option><option value="card">Card</option><option value="cash">Cash</option></select>') : ""),
        actions: acts
      });
    }).catch(fail);
  }

  /* --------------------------------------------------------------- users */
  loaders.users = function () {
    return api("/api/admin/users?q=" + encodeURIComponent($("#usSearch").value || "")).then(function (r) {
      var box = $("#usTable"); S.users = r.users;
      if (!r.users.length) { box.innerHTML = empty("No users match"); return; }
      box.innerHTML = '<table class="tbl"><thead><tr><th>User</th><th>Role</th><th>Account</th><th class="num">Bookings</th><th class="num">Spent</th><th>Joined</th><th class="num">Actions</th></tr></thead><tbody>' +
        r.users.map(function (u) {
          var me = u.id === r.me;
          return "<tr><td><strong>" + esc(u.name) + (me ? " (you)" : "") + '</strong><span class="sub">' + esc(u.email) + '</span></td><td><span class="status s-' + u.role + '">' + (u.role === "admin" ? "Operator" : "Driver") + "</span></td>" +
            '<td><span class="status ' + (u.active ? "s-live" : "s-disabled") + '">' + (u.active ? "Active" : "Disabled") + '</span></td><td class="num">' + u.bookings + '</td><td class="num">' + NP.money(u.spent) + "</td><td>" + NP.fmtDay(u.created_at) + "</td>" +
            '<td><div class="row-actions">' + (me ? '<span class="muted small">This is you</span>' :
              '<button class="btn btn-ghost btn-sm" data-uact="role" data-id="' + u.id + '" data-tip="' + (u.role === "admin" ? "They go back to a normal driver account" : "Give them access to this Operations console") + '">' + (u.role === "admin" ? "Remove operator" : "Make operator") + '</button><button class="btn ' + (u.active ? "btn-danger" : "btn-ghost") + ' btn-sm" data-uact="active" data-id="' + u.id + '" data-tip="' + (u.active ? "They are signed out and cannot log in or book" : "Let them log in and book again") + '">' + (u.active ? "Disable" : "Enable") + "</button>") + "</div></td></tr>";
        }).join("") + "</tbody></table>";
    }).catch(fail);
  };
  $("#usSearch").addEventListener("input", debounce(function () { loaders.users(); }, 300));
  $("#usTable").addEventListener("click", function (e) {
    var b = e.target.closest("[data-uact]"); if (!b) return;
    var u = S.users.find(function (x) { return x.id === +b.dataset.id; }); if (!u) return;
    var patch, title, html, label, danger = false;
    if (b.dataset.uact === "role") {
      var up = u.role !== "admin"; patch = { role: up ? "admin" : "user" };
      title = up ? "Make " + u.name + " an operator?" : "Remove " + u.name + " as operator?"; label = up ? "Make operator" : "Remove operator";
      html = up ? "They will get full access to this Operations console, including lots, prices and other users." : "They will lose access to the Operations console and go back to a normal driver account.";
    } else {
      var off = u.active; patch = { active: !off }; danger = off;
      title = (off ? "Disable " : "Enable ") + u.name + "?"; label = off ? "Disable account" : "Enable account";
      html = off ? "They will be signed out and won't be able to log in or book until you enable the account again." : "They will be able to log in and book again.";
    }
    NP.confirm({ title: title, html: html, confirmLabel: label, danger: danger }).then(function (ok) {
      if (ok) api("/api/admin/users/" + u.id, "PATCH", patch).then(function () { NP.toast("User updated.", "ok"); loaders.users(); }).catch(fail);
    });
  });

  /* -------------------------------------------------------------- alerts */
  function setBadge(n) { var badge = $("#alertBadge"); badge.hidden = !n; badge.textContent = n > 99 ? "99+" : n; }
  loaders.alerts = function () {
    return api("/api/admin/anomalies").then(function (r) {
      S.alerts = r.rules.concat(r.model).slice(0, 25); setBadge(r.flagged_total);
      $("#alMeta").textContent = r.scanned + " sessions scanned, " + r.flagged_total + " flagged.";
      $("#alTable").innerHTML = S.alerts.length ? '<table class="tbl"><thead><tr><th>Ticket</th><th>Lot</th><th>Vehicle</th><th>Why it was flagged</th><th class="num">Stayed</th><th class="num">Charged</th></tr></thead><tbody>' +
        S.alerts.map(function (a, i) {
          return '<tr class="click" data-tip="Click for the details of this flag" data-i="' + i + '" tabindex="0"><td><strong>' + esc(a.code) + '</strong><span class="sub">' + (a.type === "rule" ? "plate rule" : "model score " + a.score) + "</span></td><td>" + esc(a.lot) + "</td><td>" + esc(a.vehicle_no) + '</td><td class="reason">' + esc(a.reason) + '</td><td class="num">' + (a.duration_h != null ? a.duration_h + " h" : "-") + '</td><td class="num">' + (a.fee != null ? NP.money(a.fee) : "-") + "</td></tr>";
        }).join("") + "</tbody></table>" : empty("Nothing unusual", "No suspicious sessions in the last 30 days.");
    }).catch(fail);
  };
  function openAlert(a) {
    NP.modal({
      title: "Flagged session", icon: "i-alert", iconCls: "danger",
      body: '<p style="margin-top:0"><strong>' + esc(a.reason) + "</strong></p>" + kv([["Ticket", esc(a.code)], ["Lot", esc(a.lot)], ["Vehicle", esc(a.vehicle_no)], ["Driver", esc(a.user || "-")]]
        .concat(a.duration_h != null ? [["Stayed", a.duration_h + " h (model expected about " + (a.expected_min / 60).toFixed(1) + " h)"], ["Charged", NP.money(a.fee)]] : [])
        .concat([["Detected by", a.type === "rule" ? "Cloned-plate rule" : "Isolation forest, score " + a.score]])),
      actions: [{ label: "Close" }, { label: "Open ticket", cls: "btn-primary", primary: true, onClick: function () { window.open("/ticket/" + a.code, "_blank"); } }]
    });
  }
  $("#alTable").addEventListener("click", function (e) { var tr = e.target.closest("tr[data-i]"); if (tr) openAlert(S.alerts[+tr.dataset.i]); });
  $("#alTable").addEventListener("keydown", function (e) { var tr = e.target.closest("tr[data-i]"); if (tr && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); openAlert(S.alerts[+tr.dataset.i]); } });

  /* ---------------------------------------------------- pricing and AI */
  function mult(occ, lo, hi) { return Math.round(Math.min(hi, Math.max(lo, lo + 1.25 * Math.pow(occ, 2.2))) * 20) / 20; }
  function preview() {
    var lo = +$("#fMin").value || 0.85, hi = +$("#fMax").value || 2, rate = (S.lots[0] && S.lots[0].base_rate) || 40;
    $("#pricePreview").innerHTML = "<thead><tr><th>Lot is</th><th>Multiplier</th><th>Hourly price (base " + NP.money(rate) + ")</th></tr></thead><tbody>" +
      [0.2, 0.5, 0.8, 0.95].map(function (o) { var m = mult(o, lo, hi); return "<tr><td>" + NP.pct(o) + " full</td><td>x" + m + "</td><td>" + NP.money(rate * m) + "</td></tr>"; }).join("") + "</tbody>";
  }
  loaders.settings = function () {
    return Promise.all([api("/api/admin/settings"), ensureLots(), api("/api/ml/info")]).then(function (res) {
      var s = res[0], m = res[2];
      $("#fFee").value = s.booking_fee; $("#fMin").value = s.min_mult; $("#fMax").value = s.max_mult;
      $("#swRain").checked = !!s.rain; $("#swEvent").checked = !!s.event; preview();
      var rows = [["Occupancy forecast", m.occupancy.algorithm, "MAE " + m.occupancy.mae_pct_points + " pts, R² " + m.occupancy.r2], ["Stay duration", m.duration.algorithm, "MAE " + m.duration.mae_minutes + " min, R² " + m.duration.r2],
        ["Anomaly detection", m.anomaly.algorithm, "precision " + m.anomaly.precision + ", recall " + m.anomaly.recall], ["Assistant intents", m.intent.algorithm, "CV accuracy " + m.intent.cv_accuracy]];
      $("#modelTbl").innerHTML = "<tbody>" + rows.map(function (r) { return "<tr><td>" + r[0] + '<div class="muted small" style="font-weight:400">' + r[1] + "</div></td><td>" + r[2] + "</td></tr>"; }).join("") + "</tbody>";
      $("#modelMeta").textContent = "Trained " + new Date(m.trained_at).toLocaleString("en-IN") + " in " + m.seconds + " s on " + m.data + ".";
    }).catch(fail);
  };
  ["fMin", "fMax"].forEach(function (id) { $("#" + id).addEventListener("input", preview); });
  $("#savePricing").addEventListener("click", function () {
    api("/api/admin/settings", "POST", { booking_fee: $("#fFee").value, min_mult: $("#fMin").value, max_mult: $("#fMax").value })
      .then(function () { NP.toast("Pricing saved. New quotes use it straight away.", "ok"); }).catch(fail);
  });
  function cond(k, label) { return function (e) { var b = {}; b[k] = e.target.checked; api("/api/admin/settings", "POST", b).then(function () { NP.toast(label + (e.target.checked ? " is on. Forecasts and prices have updated." : " is off."), "ok"); }).catch(fail); }; }
  $("#swRain").addEventListener("change", cond("rain", "Rain mode")); $("#swEvent").addEventListener("change", cond("event", "Event mode"));
  $("#retrainBtn").addEventListener("click", function (e) {
    var b = e.target; b.disabled = true; b.textContent = "Training...";
    api("/api/admin/retrain", "POST", {}).then(function () { NP.toast("Models retrained and reloaded.", "ok"); loaders.settings(); loaders.alerts(); })
      .catch(fail).then(function () { b.disabled = false; b.textContent = "Retrain now"; });
  });

  /* --------------------------------------------------------------- boot */
  document.addEventListener("np-theme", function () { if (S.ov) drawOverview(S.ov); });
  var start = location.hash.slice(1);
  showTab(TABS.indexOf(start) >= 0 ? start : "overview");
  api("/api/admin/anomalies").then(function (r) { setBadge(r.flagged_total); }).catch(function () {});
  NP.every(20000, function () { if (["overview", "lots", "bookings"].indexOf(S.tab) >= 0 && !document.querySelector(".modal-back")) reload(); });
})();
