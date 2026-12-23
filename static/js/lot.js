(function () {
  "use strict";
  var NP = window.NP, B = document.body;
  var LOT = +B.dataset.lotId, loggedIn = B.dataset.auth === "1";
  var el = { start: NP.$("#start"), hours: NP.$("#hours"), hoursOut: NP.$("#hoursOut"), vtype: NP.$("#vtype"), plate: NP.$("#plate"), acc: NP.$("#acc"),
    map: NP.$("#map"), recs: NP.$("#recs"), pick: NP.$("#bayPick"), price: NP.$("#priceBox"), hint: NP.$("#stayHint"), live: NP.$("#liveBox"),
    callouts: NP.$("#callouts"), form: NP.$("#bookForm"), btn: NP.$("#bookBtn") };
  var S = { selected: null, data: null, highlight: null, hoursTouched: false, whatif: { rain: 0, event: 0 }, fc: null, chart: null, busy: false };

  /* ---------- live header ---------- */
  function renderLive(l) {
    NP.setServerTime(l.now);
    el.live.innerHTML = l.is_open
      ? '<b>' + l.free + '</b><div class="muted small">of ' + l.capacity + ' bays free, ' + NP.money(l.price_now) + '/h now</div>'
      : '<b>Closed</b><div class="muted small">Opens ' + String(l.open_hour).padStart(2, "0") + ":00. Booking ahead is open.</div>";
  }

  /* ---------- availability + quote ---------- */
  var timer;
  function schedule() { clearTimeout(timer); timer = setTimeout(refresh, 220); }
  function params() {
    return new URLSearchParams({ start: el.start.value, hours: el.hours.value, vehicle_type: el.vtype.value, accessible: el.acc.checked ? "1" : "0" });
  }
  function refresh() {
    if (!el.start.value) return;
    return NP.api("/api/lots/" + LOT + "/slots?" + params()).then(function (d) {
      S.data = d;
      if (S.selected) {
        var cur = d.slots.find(function (s) { return s.id === S.selected; });
        var why = cur ? NP.slotAllowed(cur.kind, el.vtype.value, el.acc.checked) : "gone";
        if (!cur || cur.state !== "free" || why) { if (cur && why && why !== "gone") NP.toast(why); S.selected = null; }
      }
      drawMap(); drawRecs(); drawPick(); drawPrice(); drawHint();
    }).catch(function (e) { NP.toast(e.message, "err"); });
  }
  function drawMap() {
    NP.renderMap(el.map, S.data, { selected: S.selected, vehicle: el.vtype.value, accessible: el.acc.checked, highlight: S.highlight, onSelect: select });
  }
  function slotById(id) { return S.data && S.data.slots.find(function (s) { return s.id === id; }); }
  function select(id) { S.selected = id; drawMap(); drawRecs(); drawPick(); }

  function drawRecs() {
    var r = S.data.recs;
    if (!r.length) { el.recs.innerHTML = '<div class="help">No free bays fit this vehicle in that window. Try another time or vehicle type.</div>'; return; }
    el.recs.innerHTML = '<div class="small" style="font-weight:700">AI picks for you</div>' + r.map(function (x, i) {
      return '<button type="button" class="rec" data-id="' + x.slot_id + '" aria-pressed="' + (S.selected === x.slot_id) + '" data-tip="' + (i === 0 ? "Our best match for your vehicle. " : "") + "Click to choose bay " + NP.esc(x.label) + '"><b>' + NP.esc(x.label) + '</b><span><small>' + NP.esc(x.reasons.join(", ")) + '</small></span><span class="match">' + (i === 0 ? "Best, " : "") + x.score + "%</span></button>";
    }).join("");
    NP.$$(".rec", el.recs).forEach(function (b) { b.addEventListener("click", function () { select(+b.dataset.id); }); });
    if (S.selected == null && !S.autoPicked) { S.autoPicked = true; select(r[0].slot_id); }
  }
  function drawPick() {
    var s = slotById(S.selected);
    if (!s) { el.pick.className = "bay-pick"; el.pick.innerHTML = '<div class="muted small">Tap a free bay on the map, or take the AI pick.</div>'; return; }
    var kind = { standard: "Standard bay", ev: "EV charging bay", accessible: "Accessible bay", compact: "Compact bay" }[s.kind];
    el.pick.className = "bay-pick has";
    el.pick.innerHTML = "<b>" + NP.esc(s.label) + "</b><div><strong>" + kind + "</strong><small>About " + (6 * s.dist + 10) + " sec walk from the gate</small></div>";
  }
  function drawPrice() {
    var q = S.data.quote, h = +el.hours.value, tag = "";
    if (q.multiplier >= 1.25) tag = '<span class="badge badge-surge">Busy x' + q.multiplier + "</span>";
    else if (q.multiplier <= 0.95) tag = '<span class="badge badge-quiet">Quiet x' + q.multiplier + "</span>";
    var html = '<div class="price-line"><span>Hourly rate ' + tag + "</span><b>" + NP.money(q.hourly) + "</b></div>" +
      '<div class="price-line muted"><span>' + (h % 1 ? h.toFixed(1) : h) + " h at " + NP.money(q.hourly) + "</span><span>" + NP.money(q.hourly * h) + "</span></div>" +
      '<div class="price-line muted"><span>Booking fee</span><span>' + NP.money(q.booking_fee) + "</span></div>" +
      '<div class="price-line total"><span>Estimate</span><span>' + NP.money(q.estimate) + "</span></div>" +
      '<p class="why">The model expects about ' + NP.pct(q.expected_occupancy) + " of this lot to be full during your stay, so the rate is " + NP.money(q.base_rate) + " x " + q.multiplier + ". You pay for the time you actually use.</p>";
    if (!S.data.open) html += '<div class="alert" style="margin-top:10px">This lot is closed for that time. Pick a time inside its opening hours.</div>';
    if (S.fc && S.fc.best && S.fc.best.price < q.hourly * 0.94) html += '<p class="why"><strong>Cheaper option:</strong> arriving around ' + NP.esc(S.fc.best.label) + " would be about " + NP.money(S.fc.best.price) + "/h.</p>";
    el.price.innerHTML = html;
    if (el.btn) el.btn.disabled = !S.data.open || S.busy;
  }
  function drawHint() {
    var sh = S.data.suggested_hours;
    if (!S.hoursTouched && +el.hours.value !== sh) { el.hours.value = sh; updHours(); schedule(); return; }
    el.hint.innerHTML = "Typical stay here at this hour: <strong>" + sh + " h</strong> (model estimate)" + (+el.hours.value !== sh ? ' <button type="button" class="chip" style="min-height:28px;padding:2px 10px" id="useStay" data-tip="Set the stay to what people usually book here">Use ' + sh + " h</button>" : "");
    var b = NP.$("#useStay"); if (b) b.addEventListener("click", function () { el.hours.value = sh; S.hoursTouched = true; updHours(); refresh(); });
  }
  function updHours() { var h = +el.hours.value; el.hoursOut.textContent = (h % 1 ? h.toFixed(1) : h) + " h"; }

  /* ---------- forecast chart ---------- */
  function loadForecast() {
    return NP.api("/api/lots/" + LOT + "/forecast?hours=18&rain=" + S.whatif.rain + "&event=" + S.whatif.event).then(function (f) {
      S.fc = f; drawCallouts(); drawChart(); if (S.data) drawPrice();
    }).catch(function (e) { NP.toast(e.message, "err"); });
  }
  function drawCallouts() {
    var f = S.fc, b = f.best, p = f.peak;
    el.callouts.innerHTML =
      '<div class="callout"><b>' + NP.pct(f.live) + '</b><span>full right now</span></div>' +
      '<div class="callout"><b style="color:var(--free)">' + NP.esc(b.label) + '</b><span>quietest, ' + NP.pct(b.occ) + " full, " + NP.money(b.price) + "/h" + (f.saving_pct > 4 ? ", " + f.saving_pct + "% cheaper than now" : "") + "</span></div>" +
      '<div class="callout"><b style="color:var(--taken)">' + NP.esc(p.label) + '</b><span>busiest, ' + NP.pct(p.occ) + " full, " + NP.money(p.price) + "/h</span></div>";
  }
  function drawChart() {
    var f = S.fc, pts = f.points, ink = NP.cssVar("--ink-2"), grid = NP.cssVar("--line"), blue = NP.cssVar("--sign-text"), paint = NP.cssVar("--paint");
    var bestI = pts.findIndex(function (p) { return p.ts === f.best.ts; }), peakI = pts.findIndex(function (p) { return p.ts === f.peak.ts; });
    var data = {
      labels: pts.map(function (p) { return p.label; }),
      datasets: [
        { label: "Predicted occupancy", data: pts.map(function (p) { return Math.round(p.occ * 100); }), borderColor: blue, backgroundColor: blue + "33", fill: true, tension: .35, yAxisID: "y",
          pointRadius: pts.map(function (_, i) { return i === bestI || i === peakI ? 7 : 2; }),
          pointBackgroundColor: pts.map(function (_, i) { return i === bestI ? NP.cssVar("--free") : i === peakI ? NP.cssVar("--taken") : blue; }) },
        { label: "Hourly price", data: pts.map(function (p) { return p.price; }), borderColor: paint, borderDash: [6, 4], stepped: true, pointRadius: 0, yAxisID: "y1", borderWidth: 3 }
      ]
    };
    var opts = { responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
      plugins: { legend: { labels: { color: ink, usePointStyle: true } }, tooltip: { callbacks: { label: function (c) { return c.dataset.label + ": " + (c.datasetIndex ? NP.money(c.parsed.y) : c.parsed.y + "%"); } } } },
      scales: { x: { ticks: { color: ink, maxRotation: 0, autoSkip: true, maxTicksLimit: 9 }, grid: { color: grid } },
        y: { min: 0, max: 100, ticks: { color: ink, callback: function (v) { return v + "%"; } }, grid: { color: grid } },
        y1: { position: "right", min: 0, ticks: { color: ink, callback: function (v) { return NP.cur + v; } }, grid: { drawOnChartArea: false } } } };
    if (S.chart) { S.chart.data = data; S.chart.options = opts; S.chart.update(); }
    else S.chart = new Chart(NP.$("#fcChart"), { type: "line", data: data, options: opts });
  }
  document.addEventListener("np-theme", function () { if (S.fc) drawChart(); });

  /* ---------- events ---------- */
  ["input", "change"].forEach(function (ev) {
    el.start.addEventListener(ev, schedule);
    el.vtype.addEventListener(ev, schedule);
    el.acc.addEventListener(ev, schedule);
  });
  el.hours.addEventListener("input", function () { S.hoursTouched = true; updHours(); schedule(); });
  el.plate.addEventListener("input", function () { el.plate.value = el.plate.value.toUpperCase().replace(/[^A-Z0-9 -]/g, ""); });
  NP.$$("[data-hl]").forEach(function (b) {
    b.addEventListener("click", function () {
      var k = b.dataset.hl, on = S.highlight !== k; S.highlight = on ? k : null;
      NP.$$("[data-hl]").forEach(function (x) { x.setAttribute("aria-pressed", x.dataset.hl === S.highlight); });
      if (S.data) drawMap();
    });
  });
  NP.$$("[data-what]").forEach(function (b) {
    b.addEventListener("click", function () {
      var k = b.dataset.what; S.whatif[k] = S.whatif[k] ? 0 : 1; b.setAttribute("aria-pressed", !!S.whatif[k]); loadForecast();
    });
  });

  var TYPE = { car: "Car", suv: "SUV", bike: "Bike", ev: "Electric car" };
  if (el.form) el.form.addEventListener("submit", function (e) {
    e.preventDefault();
    if (!loggedIn) return;
    var slot = slotById(S.selected);
    if (!slot) return NP.toast("Choose a bay first. Tap a free bay or use the AI pick.", "err");
    if (!el.plate.value.trim()) { el.plate.focus(); return NP.toast("Enter your vehicle number.", "err"); }
    var q = S.data.quote, h = +el.hours.value, start = new Date(el.start.value);
    function row(k, v, cls) { return '<div class="price-line' + (cls || "") + '"><span>' + k + "</span><b>" + v + "</b></div>"; }
    NP.modal({
      title: "Confirm your booking", icon: "i-ticket",
      body: '<div class="sum-list">' + row("Lot", NP.esc(document.querySelector(".lot-head h1").textContent)) + row("Bay", NP.esc(slot.label) + ", " + { standard: "standard", ev: "EV charging", accessible: "accessible", compact: "compact" }[slot.kind]) +
        row("Vehicle", NP.esc(el.plate.value.trim().toUpperCase()) + ", " + TYPE[el.vtype.value]) + row("Arrive", NP.fmtDT(el.start.value)) + row("Stay", (h % 1 ? h.toFixed(1) : h) + " h") +
        row("Hourly rate", NP.money(q.hourly) + " (x" + q.multiplier + ")") + row("Booking fee", NP.money(q.booking_fee)) + "</div>" +
        '<div class="price-line total"><span>Estimate</span><span>' + NP.money(q.estimate) + '</span></div><p class="help">The hourly rate is locked once you confirm. You pay on exit for the time you actually use. Free cancellation until 30 minutes before arrival.</p>',
      actions: [{ label: "Go back" }, { label: "Confirm and book", cls: "btn-paint", primary: true, onClick: function (close) {
        S.busy = true;
        return NP.api("/api/bookings", { method: "POST", body: { lot_id: LOT, slot_id: S.selected, start: el.start.value, hours: +el.hours.value,
          vehicle_no: el.plate.value, vehicle_type: el.vtype.value, accessible: el.acc.checked } })
          .then(function (b) {
            S.busy = false; close();
            NP.modal({
              title: "You're booked", icon: "i-check", iconCls: "ok", dismissable: false,
              body: '<p class="muted" style="margin-top:0">Bay <b>' + NP.esc(b.slot) + "</b> at <b>" + NP.esc(b.lot_name) + "</b> is yours from " + NP.esc(NP.fmtDT(b.start)) + ".</p>" +
                '<div class="sum-list">' + row("Ticket code", '<span style="font:800 1.3rem var(--f-display);letter-spacing:.1em">' + b.code + "</span>") + row("Estimate", NP.money(b.est_fee)) + "</div>" +
                '<p class="help">Show the QR on your ticket at the gate.</p>',
              actions: [{ label: "Book another bay", onClick: function (c2) { c2(); S.selected = null; S.autoPicked = false; refresh(); } },
                { label: "View my ticket", cls: "btn-primary", primary: true, onClick: function () { location.href = b.url; } }]
            });
          })
          .catch(function (err) {
            S.busy = false;
            if (err.status === 409) { S.selected = null; refresh(); }
            throw err;
          });
      } }]
    });
  });

  /* ---------- boot ---------- */
  NP.api("/api/lots/" + LOT).then(function (l) {
    renderLive(l);
    S.whatif = { rain: l.rain, event: l.event };
    NP.$$("[data-what]").forEach(function (b) { b.setAttribute("aria-pressed", !!S.whatif[b.dataset.what]); });
    var s = new Date(l.suggested_start);
    el.start.value = NP.toInput(s);
    var minD = NP.now(); el.start.min = NP.toInput(minD);
    el.start.max = NP.toInput(new Date(minD.getTime() + 7 * 864e5));
    updHours();
    refresh(); loadForecast();
  }).catch(function (e) { NP.toast(e.message, "err"); });
  NP.every(15000, function () {
    NP.api("/api/lots/" + LOT).then(renderLive).catch(function () {});
    refresh();
  });
})();
