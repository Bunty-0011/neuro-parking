/* Login page: demo accounts pop-up, with one-click fill or log in. */
(function () {
  "use strict";
  var NP = window.NP, box = NP.$("#demoData");
  if (!box) return;
  var accounts = [
    { key: "driver", title: "Driver", who: "Book bays, see tickets, check in and pay. Comes with a few weeks of history.", email: box.dataset.driverEmail, pw: box.dataset.driverPassword },
  ];
  if (box.dataset.adminEmail) accounts.push({ key: "admin", title: "Operator", who: "Run the car parks: add lots and bays, manage bookings, users, prices and the AI models.", email: box.dataset.adminEmail, pw: box.dataset.adminPassword });
  var form = NP.$("form[action='/login']"), email = NP.$("#loginEmail"), pw = NP.$("#loginPassword");

  function fill(a, submit) {
    email.value = a.email; pw.value = a.pw;
    if (submit) form.submit(); else { pw.focus(); NP.toast(a.title + " login filled in. Press Log in when you're ready.", "ok"); }
  }
  function open() {
    var m = NP.modal({
      title: "Try a demo account", icon: "i-ticket", wide: true,
      body: '<p class="muted" style="margin-top:0">These accounts are ready-made so you can look around straight away. Pick one:</p><div class="demo-list">' +
        accounts.map(function (a, i) {
          return '<div class="demo-card" data-tip="' + NP.esc(a.who) + '"><div><h4>' + a.title + '</h4><div class="who">' + NP.esc(a.who) + '</div></div>' +
            '<div class="btns"><button type="button" class="btn btn-primary btn-sm" data-login="' + i + '" data-tip="Fill the form and log in straight away">Log in now</button>' +
            '<button type="button" class="btn btn-ghost btn-sm" data-fill="' + i + '" data-tip="Only fill in the email and password so you can read them first">Fill the form</button></div>' +
            '<div class="creds"><div>Email <code>' + NP.esc(a.email) + '</code></div><div>Password <code>' + NP.esc(a.pw) + '</code></div></div></div>';
        }).join("") + "</div>",
      actions: [{ label: "Close", cls: "btn-ghost" }],
      onOpen: function (el) {
        el.addEventListener("click", function (e) {
          var b = e.target.closest("[data-login],[data-fill]"); if (!b) return;
          var login = b.hasAttribute("data-login"), a = accounts[+(b.dataset.login || b.dataset.fill)];
          m.close(); fill(a, login);
        });
      }
    });
  }
  NP.$("#demoOpen").addEventListener("click", open);
  try { if (!sessionStorage.getItem("np-demo-shown") && !NP.$(".alert")) { sessionStorage.setItem("np-demo-shown", "1"); setTimeout(open, 450); } } catch (e) {}
})();
