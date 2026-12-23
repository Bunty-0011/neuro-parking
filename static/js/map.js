/* Painted-bay parking map.  NP.renderMap(el, data, opts)
   opts: selected, vehicle, accessible, highlight, onSelect(id, state)
         admin: true  -> every bay is clickable (manage)
         editable: true -> empty cells show a "+" and call onAdd(row, col) */
(function () {
  "use strict";
  var NP = window.NP;

  NP.slotAllowed = function (kind, vehicle, accessible) {
    if (kind === "ev" && vehicle !== "ev") return "EV bays are reserved for electric vehicles";
    if (kind === "accessible" && !accessible) return "Tick the accessibility permit box to use this bay";
    if (kind === "compact" && (vehicle === "suv" || vehicle === "ev")) return "Compact bays only fit small cars and bikes";
    return "";
  };

  var KIND_TEXT = { standard: "standard", ev: "EV charger", accessible: "accessible", compact: "compact" };
  var KIND_LONG = { standard: "Standard bay", ev: "EV charging bay", accessible: "Accessible bay", compact: "Compact bay" };
  var STATE_TEXT = { free: "free", occupied: "taken", reserved: "held for a booking", blocked: "closed for maintenance" };
  var STATE_CAP = { free: "Free", occupied: "Taken", reserved: "Held", blocked: "Closed" };

  function popFor(el, b) {
    var m = el._m, o = m.o;
    if (b.classList.contains("bay-ghost")) {
      return '<div class="pop-title"><b>Empty spot</b></div><div class="pop-row">Row ' + String.fromCharCode(65 + +b.dataset.r) + ", column " + (+b.dataset.c + 1) + '</div><div class="pop-hint">Click to add a bay here</div>';
    }
    var s = m.byId[b.dataset.id];
    if (!s) return "";
    var walk = 6 * s.dist + 10;
    var h = '<div class="pop-title"><b>Bay ' + NP.esc(s.label) + '</b><span class="pop-state st-' + s.state + '">' + STATE_CAP[s.state] + "</span></div>" +
      '<div class="pop-row">' + KIND_LONG[s.kind] + ", about " + walk + " sec from the gate</div>";
    if (o.admin) {
      if (s.booking) h += '<div class="pop-row">Ticket <b>' + NP.esc(s.booking.code) + "</b>, " + NP.esc(s.booking.vehicle_no) + ", " + (s.booking.status === "active" ? "parked until " : "booked until ") + NP.fmtTime(s.booking.end) + "</div>";
      h += '<div class="pop-hint">Click to manage this bay</div>';
      return h;
    }
    var rec = m.recs[s.id];
    var why = s.state === "free" ? NP.slotAllowed(s.kind, o.vehicle || "car", !!o.accessible) : "";
    if (rec && !why) h += '<div class="pop-row pop-good">AI pick, ' + rec.score + "% match: " + NP.esc(rec.reasons.join(", ")) + "</div>";
    if (why) h += '<div class="pop-row pop-warn">' + NP.esc(why) + "</div>";
    else if (s.state !== "free") h += '<div class="pop-row pop-warn">Not available for this time window</div>';
    else h += '<div class="pop-hint">Click to select this bay</div>';
    return h;
  }

  function bind(el) {
    el._bound = true;
    NP.tip.bind(el, ".bay", function (b) { return popFor(el, b); });

    el.addEventListener("click", function (e) {
      var b = e.target.closest(".bay");
      if (!b) return;
      var m = el._m, o = m.o;
      if (b.classList.contains("bay-ghost")) { o.onAdd && o.onAdd(+b.dataset.r, +b.dataset.c); return; }
      var s = m.byId[b.dataset.id];
      if (o.admin) { o.onSelect && o.onSelect(s.id, s.state, s); return; }
      var why = s.state === "free" ? NP.slotAllowed(s.kind, o.vehicle || "car", !!o.accessible) : "";
      if (s.state === "free" && !why) { NP.tip.close(); o.onSelect && o.onSelect(s.id); return; }
      var best = m.data.recs && m.data.recs[0];
      var html = '<div class="pop-title"><b>Bay ' + NP.esc(s.label) + '</b><span class="pop-state st-' + s.state + '">' + STATE_CAP[s.state] + "</span></div>" +
        '<div class="pop-row pop-warn">' + NP.esc(why || "This bay is " + STATE_TEXT[s.state] + " for your time window.") + "</div>" +
        (best ? '<button type="button" class="btn btn-paint btn-sm" data-pop-action>Use best pick ' + NP.esc(best.label) + "</button>" : "");
      NP.tip.pin(b, html, best ? function () { o.onSelect && o.onSelect(best.slot_id); } : null);
    });

    /* arrow keys move between bays like a seating chart */
    el.addEventListener("keydown", function (e) {
      var dr = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] }[e.key];
      var b = e.target.closest && e.target.closest(".bay");
      if (!dr || !b) return;
      var r = +b.dataset.r + dr[0], c = +b.dataset.c + dr[1], tries = 0, next = null;
      while (tries++ < 25 && r >= 0 && c >= 0 && !(next = el.querySelector('.bay[data-r="' + r + '"][data-c="' + c + '"]'))) { r += dr[0]; c += dr[1]; }
      if (next) { e.preventDefault(); next.focus(); }
    });
  }

  NP.renderMap = function (el, data, o) {
    o = o || {};
    var L = data.layout, recs = {}, first = data.recs && data.recs[0] ? data.recs[0].slot_id : null, byId = {}, byPos = {};
    (data.recs || []).forEach(function (r) { recs[r.slot_id] = r; });
    data.slots.forEach(function (s) { byPos[s.r + "," + s.c] = s; byId[s.id] = s; });
    el._m = { data: data, o: o, recs: recs, byId: byId };

    var h = '<div class="lotmap" style="--cols:' + L.cols + '"><div class="lotmap-inner">';
    h += '<div class="gate-row"><span class="gate">Entrance</span></div>';
    for (var r = 0; r < L.rows; r += L.lane_every) {
      h += '<div class="map-block">';
      for (var k = 0; k < L.lane_every && r + k < L.rows; k++) {
        var rowIdx = r + k;
        var pos = (L.lane_every === 2 && k === 0 && rowIdx + 1 < L.rows) ? "top" : "bottom";
        h += '<div class="bay-row ' + pos + '">';
        for (var c = 0; c < L.cols; c++) {
          var s = byPos[rowIdx + "," + c];
          if (!s) {
            h += o.editable
              ? '<button type="button" class="bay bay-ghost" data-r="' + rowIdx + '" data-c="' + c + '" aria-label="Add a bay at row ' + String.fromCharCode(65 + rowIdx) + ", column " + (c + 1) + '"><span class="plus">+</span></button>'
              : "<span></span>";
            continue;
          }
          var cls = "bay bay-" + s.state, why = "", dim = false;
          if (s.state === "free" && !o.admin) { why = NP.slotAllowed(s.kind, o.vehicle || "car", !!o.accessible); if (why) dim = true; }
          if (o.highlight && s.kind !== o.highlight) dim = true;
          if (dim) cls += " dim";
          if (o.selected === s.id) cls += " selected";
          if (recs[s.id] && s.state === "free" && !why) cls += " is-rec" + (s.id === first ? " first" : "");
          var label = "Bay " + s.label + ", " + STATE_TEXT[s.state] + ", " + KIND_TEXT[s.kind];
          h += '<button type="button" class="' + cls + '" data-id="' + s.id + '" data-r="' + rowIdx + '" data-c="' + c + '"' +
            (o.selected === s.id ? ' aria-pressed="true"' : "") + ' aria-label="' + label + '"><i class="led"></i>';
          if (s.state === "occupied") h += '<svg class="car c' + (s.id % 6) + '" aria-hidden="true"><use href="#car"/></svg>';
          else h += '<span class="bay-label">' + NP.esc(s.label) + "</span>";
          if (s.kind === "ev") h += '<span class="mark ev" aria-hidden="true"><svg><use href="#bolt"/></svg></span>';
          else if (s.kind === "accessible") h += '<span class="mark acc" aria-hidden="true"><svg><use href="#wheel"/></svg></span>';
          else if (s.kind === "compact") h += '<span class="mark cmp" aria-hidden="true">S</span>';
          h += "</button>";
        }
        h += "</div>";
      }
      h += "</div>";
      if (r + L.lane_every < L.rows) h += '<div class="lane" aria-hidden="true"><span>one way</span><span>one way</span><span>one way</span></div>';
    }
    h += '<div class="gate-row bottom"><span></span><span class="gate out">Exit</span></div></div></div>';
    var old = el.querySelector(".lotmap"), sx = old ? old.scrollLeft : 0;
    var focusKey = document.activeElement && el.contains(document.activeElement) ? document.activeElement.dataset.id : null;
    NP.tip.hide();
    el.innerHTML = h;
    var nm = el.querySelector(".lotmap"); if (nm) nm.scrollLeft = sx;
    if (focusKey) { var f = el.querySelector('.bay[data-id="' + focusKey + '"]'); if (f) f.focus({ preventScroll: true }); }
    if (!el._bound) bind(el);
  };
})();
