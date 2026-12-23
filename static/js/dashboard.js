(function () {
  "use strict";
  var NP = window.NP, TYPE = { car: "Car", suv: "SUV", bike: "Bike", ev: "EV" }, clock = null;

  function render(r) {
    var list = r.bookings, active = list.filter(function (b) { return b.status === "active"; })[0];
    var next = list.filter(function (b) { return b.status === "reserved"; }).sort(function (a, c) { return a.start < c.start ? -1 : 1; })[0];
    var hero = active || next, el = NP.$("#nowParking");
    clearInterval(clock);
    if (hero) {
      var isActive = hero.status === "active";
      el.innerHTML = '<div class="now-parking"><div><div class="muted small">' + (isActive ? "Parked now" : "Next reservation") + "</div><h2>" + NP.esc(hero.lot_name) + ", bay " + NP.esc(hero.slot) + "</h2>" +
        '<div class="muted">' + NP.esc(hero.vehicle_no) + (isActive ? ", in since " + NP.fmtTime(hero.checkin_at) + (hero.overdue ? ". Past your end time" : ", until " + NP.fmtTime(hero.end)) : ", " + NP.fmtDT(hero.start)) + "</div></div>" +
        '<div style="text-align:right">' + (isActive ? '<div class="timer" id="dClock">00:00:00</div><div class="muted small">bill so far ' + NP.money(hero.running.total) + "</div>" : '<div class="muted small">estimate</div><div class="timer">' + NP.money(hero.est_fee) + "</div>") +
        '<a class="btn btn-paint" style="margin-top:10px" href="' + hero.url + '" data-tip="' + (isActive ? "Your running bill, extend and check out" : "Your QR code and booking details") + '">' + (isActive ? "Open ticket" : "View ticket and QR") + "</a></div></div>";
      if (isActive) {
        NP.setServerTime(hero.now);
        var t0 = new Date(hero.checkin_at).getTime(), c = NP.$("#dClock");
        var upd = function () { c.textContent = NP.fmtClock(NP.now().getTime() - t0); }; upd(); clock = setInterval(upd, 1000);
      }
    } else el.innerHTML = "";

    var s = r.stats;
    NP.$("#stats").innerHTML = [[s.completed, "completed sessions", "Bookings you have finished and paid for"], [s.hours + " h", "time parked", "Total hours your car has spent in our car parks"], [NP.money(s.spent), "total spent", "Everything you have paid so far, including booking fees"], [s.avg_hours + " h", "average stay", "How long you usually park"]]
      .map(function (x) { return '<div class="stat" data-tip="' + x[2] + '"><b>' + x[0] + "</b><span>" + x[1] + "</span></div>"; }).join("");

    var h = NP.$("#history");
    if (!list.length) { h.innerHTML = NP.empty("No bookings yet", "Find a car park and reserve your first bay.") + '<div style="text-align:center;padding-bottom:30px"><a class="btn btn-primary" href="/lots">Find parking</a></div>'; return; }
    h.innerHTML = '<table class="tbl"><thead><tr><th>Ticket</th><th>Lot and bay</th><th>Vehicle</th><th>When</th><th>Status</th><th class="num">Amount</th></tr></thead><tbody>' +
      list.map(function (b) {
        var amt = b.final_fee != null ? NP.money(b.final_fee) : NP.money(b.est_fee) + " est.";
        return '<tr><td><a href="' + b.url + '" data-tip="Open this ticket"><strong>' + b.code + "</strong></a></td><td>" + NP.esc(b.lot_name) + ", " + NP.esc(b.slot) + "</td><td>" + NP.esc(b.vehicle_no) + " <span class=\"muted small\">" + TYPE[b.vehicle_type] + "</span></td><td>" + NP.fmtDT(b.start) + '</td><td><span class="status s-' + b.status + '">' + NP.statusText[b.status] + '</span></td><td class="num">' + amt + "</td></tr>";
      }).join("") + "</tbody></table>";
  }
  function load() { NP.api("/api/bookings").then(render).catch(function (e) { NP.$("#history").innerHTML = '<div class="empty"><h3>Couldn\'t load bookings</h3><p>' + NP.esc(e.message) + "</p></div>"; }); }
  load();
  NP.every(20000, load);
})();
