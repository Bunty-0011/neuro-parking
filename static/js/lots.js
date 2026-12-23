(function () {
  "use strict";
  var NP = window.NP, list = NP.$("#lotList"), lots = [], filters = { ev: false, covered: false, open: false };

  function row(l) {
    var hrs = (l.open_hour === 0 && l.close_hour === 24) ? "Open 24 hours" : "Open " + String(l.open_hour).padStart(2, "0") + ":00 to " + String(l.close_hour % 24).padStart(2, "0") + ":00";
    var badge = "";
    if (l.is_open) {
      if (l.multiplier >= 1.25) badge = '<span class="badge badge-surge">Busy pricing x' + l.multiplier + "</span>";
      else if (l.multiplier <= 0.95) badge = '<span class="badge badge-quiet">Quiet pricing x' + l.multiplier + "</span>";
      else badge = '<span class="badge">Standard pricing</span>';
    }
    var count = l.is_open
      ? '<div class="lot-count"><span><b>' + l.free + "</b> free of " + l.capacity + "</span><span>" + l.free_by_kind.ev + " EV</span><span>" + l.free_by_kind.accessible + " accessible</span></div>"
      : '<div class="lot-count"><span><b>Closed</b> right now, opens ' + String(l.open_hour).padStart(2, "0") + ":00. You can still book ahead.</span></div>";
    var lvl = !l.is_open ? " closed lvl-off" : l.occupancy >= 0.8 ? " lvl-hot" : l.occupancy >= 0.5 ? " lvl-mid" : "";
    return '<div class="lot-row' + lvl + '" data-lot="' + l.id + '">' +
      '<span class="p-sign" aria-hidden="true">P</span>' +
      '<div class="lot-main"><h3>' + NP.esc(l.name) + '</h3><div class="lot-meta"><span>' + NP.esc(l.address) + "</span><span>" + (l.covered ? "Covered" : "Open air") + "</span><span>" + hrs + "</span></div>" + NP.segbar(l) + count + "</div>" +
      '<div class="lot-forecast">' + NP.spark(l.forecast) + '<div class="trend">' + NP.trendText(l.trend) + ", " + NP.pct(l.forecast[2]) + " full in 2 h</div></div>" +
      '<div class="lot-price"><b>' + NP.money(l.price_now) + "</b><small>per hour now</small><div>" + badge + "</div></div>" +
      '<div class="lot-action"><a class="btn btn-primary" href="/lot/' + l.id + '" data-tip="Open the bay map for ' + NP.esc(l.name) + ' and book">View bays</a></div></div>';
  }

  function draw() {
    var v = lots.filter(function (l) {
      return (!filters.ev || l.free_by_kind.ev > 0) && (!filters.covered || l.covered) && (!filters.open || l.is_open);
    });
    var by = NP.$("#sort").value;
    v.sort(function (a, b) {
      if (by === "price") return a.price_now - b.price_now;
      if (by === "quiet") return a.forecast[2] - b.forecast[2];
      return b.free - a.free;
    });
    list.innerHTML = v.length ? v.map(row).join("") : NP.empty("No car parks match", "Try turning off a filter.");
  }

  function load() {
    NP.api("/api/lots").then(function (r) { NP.setServerTime(r.time); lots = r.lots; draw(); })
      .catch(function (e) { if (!lots.length) list.innerHTML = NP.empty("Couldn't load the car parks", e.message); });
  }
  NP.$$("[data-filter]").forEach(function (b) {
    b.addEventListener("click", function () {
      var k = b.dataset.filter; filters[k] = !filters[k];
      b.setAttribute("aria-pressed", filters[k]); draw();
    });
  });
  NP.$("#sort").addEventListener("change", draw);

  function lotOf(t) { var r = t.closest(".lot-row"); return r && lots.find(function (l) { return l.id === +r.dataset.lot; }); }
  NP.tip.bind(list, ".lot-main .segbar", function (t) {
    var l = lotOf(t); if (!l) return "";
    return '<div class="pop-title"><b>' + NP.esc(l.name) + "</b></div><table><tr><td>Free</td><td>" + l.free + "</td></tr><tr><td>Taken</td><td>" + l.occupied + "</td></tr><tr><td>Held for bookings</td><td>" + l.reserved + "</td></tr><tr><td>Closed for maintenance</td><td>" + l.blocked + "</td></tr></table>" +
      '<div class="pop-hint">Free: ' + l.free_by_kind.standard + " standard, " + l.free_by_kind.ev + " EV, " + l.free_by_kind.accessible + " accessible, " + l.free_by_kind.compact + " compact</div>";
  });
  NP.tip.bind(list, ".lot-forecast", function (t) {
    var l = lotOf(t); if (!l) return "";
    var rows = [0, 1, 2, 3, 4, 5, 6].map(function (i) { return "<tr><td>" + (i ? "In " + i + " h" : "Now") + "</td><td>" + NP.pct(l.forecast[i]) + "</td></tr>"; }).join("");
    return '<div class="pop-title"><b>Forecast, % full</b></div><table>' + rows + "</table>";
  });
  NP.tip.bind(list, ".lot-price", function (t) {
    var l = lotOf(t); if (!l || !l.is_open) return "";
    return '<div class="pop-title"><b>Why ' + NP.money(l.price_now) + "/h?</b></div>" +
      '<div class="pop-row">Base rate ' + NP.money(l.base_rate) + " x " + l.multiplier + ". The lot is " + NP.pct(l.occupancy) + " full now and the model expects " + NP.pct(l.forecast[1]) + " in an hour.</div>" +
      '<div class="pop-hint">Price moves between busy and quiet hours</div>';
  });
  load();
  NP.every(15000, load);
})();
