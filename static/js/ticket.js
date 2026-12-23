(function () {
  "use strict";
  var NP = window.NP, code = document.body.dataset.code, b = null, tick = null;
  var kv = NP.$("#kv"), live = NP.$("#live"), actions = NP.$("#actions"), pill = NP.$("#statusPill");
  var TYPE = { car: "Car", suv: "SUV", bike: "Bike", ev: "Electric car" };
  var KIND = { standard: "Standard", ev: "EV charging", accessible: "Accessible", compact: "Compact" };

  function row(k, v, big) { return "<div><dt>" + k + "</dt><dd" + (big ? ' class="big"' : "") + ">" + v + "</dd></div>"; }
  function sameDay(a, c) { return a.slice(0, 10) === c.slice(0, 10); }

  function render() {
    pill.className = "stamp s-" + b.status; pill.textContent = b.status === "completed" ? "Paid" : (NP.statusText[b.status] || b.status);
    var win = NP.fmtDT(b.start) + " to " + (sameDay(b.start, b.end) ? NP.fmtTime(b.end) : NP.fmtDT(b.end));
    var money = b.final_fee != null ? row("Final charge", NP.money(b.final_fee), true) : row("Estimate", NP.money(b.est_fee), true);
    kv.innerHTML = row("Vehicle", NP.esc(b.vehicle_no) + ", " + TYPE[b.vehicle_type]) + row("Parking window", win) +
      row("Bay type", KIND[b.slot_kind]) + row("Hourly rate", NP.money(b.hourly) + " (" + NP.money(b.base_rate) + " x " + b.multiplier + ")") +
      money + (b.checkin_at ? row("Checked in", NP.fmtDT(b.checkin_at)) : "") + (b.checkout_at ? row("Checked out", NP.fmtDT(b.checkout_at)) : "") +
      (b.payment_method ? row("Paid by", b.payment_method.toUpperCase()) : "");

    var h = "";
    if (b.status === "reserved") {
      h = b.can_checkin ? '<div class="alert alert-ok">Gate check-in is open. Show the QR at the barrier, or use the demo button below.</div>'
        : '<div class="alert alert-ok">Your bay is held. Gate check-in opens at <strong>' + NP.fmtTime(b.checkin_opens) + "</strong>.</div>";
    } else if (b.status === "active") {
      h = '<div class="bill"><div class="muted small">Parked for</div><div class="timer" id="clock">00:00:00</div>' +
        '<div class="price-line" style="margin-top:8px"><span>Bill so far (' + (b.running.billed_min / 60).toFixed(2).replace(/\.?0+$/, "") + " h billed)</span><b>" + NP.money(b.running.total) + "</b></div>" +
        (b.overdue ? '<div class="alert" style="margin-top:10px">You are past your end time. Extra time is billed at 1.5x. Extend or check out now.</div>' : "") + "</div>";
    } else if (b.status === "completed") {
      h = '<div class="alert alert-ok">Thanks for parking. Receipt: ' + NP.money(b.final_fee) + " paid by " + (b.payment_method || "").toUpperCase() + ".</div>";
    } else if (b.status === "cancelled") {
      h = '<div class="alert">This booking was cancelled.' + (b.final_fee ? " The booking fee of " + NP.money(b.final_fee) + " was kept." : " Nothing was charged.") + "</div>";
    } else if (b.status === "no_show") {
      h = '<div class="alert">The bay was released because the vehicle did not arrive within 30 minutes. The booking fee of ' + NP.money(b.final_fee) + " was charged.</div>";
    }
    live.innerHTML = h;

    var a = "";
    if (b.can_checkin) a += '<button class="btn btn-primary" data-act="checkin" data-tip="In real life the barrier does this when it reads your QR. Here you can press it.">Scan at gate (demo)</button>';
    if (b.can_checkout) a += '<button class="btn btn-paint" data-act="checkout" data-tip="See your bill and pay as you leave">Check out and pay</button>';
    if (b.can_extend) a += '<button class="btn btn-ghost" data-act="extend" data-tip="Add more time at your locked rate, if nobody has the bay after you">Extend time</button>';
    if (b.can_cancel) a += '<button class="btn btn-danger" data-act="cancel" data-tip="Free until 30 minutes before you arrive">Cancel booking</button>';
    a += '<button class="btn btn-ghost" data-act="print" data-tip="Print this ticket or save it as a PDF">Print</button><a class="btn btn-ghost" href="/lot/' + b.lot_id + '" data-tip="Back to the bay map for this car park">View lot</a>';
    actions.innerHTML = a;
    NP.$$("[data-act]", actions).forEach(function (x) { x.addEventListener("click", function () { act(x.dataset.act); }); });

    clearInterval(tick);
    if (b.status === "active") {
      var t0 = new Date(b.checkin_at).getTime(), c = NP.$("#clock");
      var upd = function () { if (c) c.textContent = NP.fmtClock(NP.now().getTime() - t0); };
      upd(); tick = setInterval(upd, 1000);
    }
  }

  function post(path, body) { return NP.api("/api/bookings/" + code + "/" + path, { method: "POST", body: body || {} }); }
  function fail(e) { NP.toast(e.message, "err"); load(); }

  function act(name) {
    if (name === "print") return window.print();
    if (name === "checkin") return post("checkin").then(function (r) { b = r; NP.toast("Checked in. Gate is open.", "ok"); render(); }).catch(fail);
    if (name === "cancel") {
      return NP.modal({ title: "Cancel this booking?", body: "<p>" + (b.free_cancel ? "It's free to cancel right now." : "The start time is close, so the " + NP.money(b.booking_fee) + " booking fee will be kept.") + "</p>",
        actions: [{ label: "Keep booking" }, { label: "Cancel booking", cls: "btn-danger", onClick: function (close) { close(); post("cancel").then(function (r) { b = r.booking; NP.toast("Booking cancelled.", "ok"); render(); }).catch(fail); } }] });
    }
    if (name === "extend") {
      var sel = 1;
      var m = NP.modal({ title: "Extend your stay", body: '<p class="muted">Add time to the end of your booking at your locked rate.</p><div class="pay-opts" style="grid-template-columns:repeat(4,1fr)">' +
        [0.5, 1, 2, 3].map(function (h) { return '<button type="button" class="chip" data-h="' + h + '" aria-pressed="' + (h === 1) + '">+' + h + " h</button>"; }).join("") + "</div>",
        actions: [{ label: "Close" }, { label: "Extend", cls: "btn-primary", onClick: function (close) { close(); post("extend", { hours: sel }).then(function (r) { b = r; NP.toast("Extended by " + sel + " h.", "ok"); render(); }).catch(fail); } }] });
      NP.$$("[data-h]", m.el).forEach(function (c) { c.addEventListener("click", function () { sel = +c.dataset.h; NP.$$("[data-h]", m.el).forEach(function (x) { x.setAttribute("aria-pressed", x === c); }); }); });
    }
    if (name === "checkout") {
      var method = "upi", r = b.running;
      var mm = NP.modal({ title: "Check out and pay", body:
        '<div class="price-line"><span>Time billed</span><span>' + (r.billed_min / 60).toFixed(2).replace(/\.?0+$/, "") + ' h</span></div><div class="price-line"><span>Parking</span><span>' + NP.money(r.base) + "</span></div>" +
        (r.penalty ? '<div class="price-line"><span>Overstay (' + r.overstay_min + ' min at 1.5x)</span><span>' + NP.money(r.penalty) + "</span></div>" : "") +
        '<div class="price-line"><span>Booking fee</span><span>' + NP.money(r.booking_fee) + '</span></div><div class="price-line total"><span>Total</span><span>' + NP.money(r.total) + "</span></div>" +
        '<div class="pay-opts"><button type="button" class="chip" data-m="upi" aria-pressed="true">UPI</button><button type="button" class="chip" data-m="card" aria-pressed="false">Card</button><button type="button" class="chip" data-m="cash" aria-pressed="false">Cash</button></div>' +
        '<p class="help">Demo build: no real payment is taken.</p>',
        actions: [{ label: "Not yet" }, { label: "Pay and exit", cls: "btn-paint", onClick: function (close) { close(); post("checkout", { method: method }).then(function (res) { b = res.booking; NP.toast("Paid " + NP.money(res.bill.total) + ". Safe drive!", "ok"); render(); }).catch(fail); } }] });
      NP.$$("[data-m]", mm.el).forEach(function (c) { c.addEventListener("click", function () { method = c.dataset.m; NP.$$("[data-m]", mm.el).forEach(function (x) { x.setAttribute("aria-pressed", x === c); }); }); });
    }
  }

  function load() { return NP.api("/api/bookings/" + code).then(function (r) { b = r; NP.setServerTime(r.now); render(); }).catch(function (e) { live.innerHTML = '<div class="alert">' + NP.esc(e.message) + "</div>"; }); }
  load();
  NP.every(15000, load);
})();
