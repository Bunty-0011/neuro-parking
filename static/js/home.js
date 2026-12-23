(function () {
  "use strict";
  var NP = window.NP, board = NP.$("#board");
  function render(lots) {
    board.innerHTML = lots.map(function (l) {
      var num, cls = "board-num";
      if (!l.is_open) { num = "Closed"; cls += " closed"; }
      else if (l.free === 0) { num = "Full"; cls += " full"; }
      else num = l.free;
      var note = l.is_open ? NP.trendText(l.trend).toLowerCase() + ", " + NP.money(l.price_now) + "/h" : "opens " + String(l.open_hour).padStart(2, "0") + ":00";
      return '<a class="board-row" href="/lot/' + l.id + '" data-tip="' + NP.esc(l.is_open ? "Open " + l.name + ": " + l.free + " free of " + l.capacity + " bays, " + NP.money(l.price_now) + " per hour" : l.name + " is closed right now, but you can still book ahead") + '"><div><div class="board-name">' + NP.esc(l.name) + '</div><div class="board-note">' + NP.esc(note) + '</div></div><div class="' + cls + '">' + num + "</div></a>";
    }).join("");
  }
  function load() {
    NP.api("/api/lots").then(function (r) { NP.setServerTime(r.time); render(r.lots); })
      .catch(function () { board.innerHTML = '<div class="board-row"><div class="board-note">Live data is unavailable. Retrying.</div></div>'; });
  }
  load();
  NP.every(12000, load);
})();
