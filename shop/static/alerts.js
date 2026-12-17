// Admin pages: popup when a high-urgency ticket is waiting for a reply.
(function () {
  var STORE = "seenUrgent", seen = [], open = false;
  try { seen = JSON.parse(localStorage.getItem(STORE)) || []; } catch (e) {}

  function el(tag, text, css) {
    var n = document.createElement(tag);
    if (text) n.textContent = text;
    if (css) n.style.cssText = css;
    return n;
  }

  function popup(list) {
    open = true;
    var back = el("div", "", "position:fixed;inset:0;background:rgba(0,0,0,.55);z-index:1000;display:flex;align-items:center;justify-content:center;padding:16px");
    var box = el("div", "", "background:#fff;color:#111;border-top:6px solid #d92d20;border-radius:12px;padding:20px;width:100%;max-width:460px;max-height:80vh;overflow:auto");
    box.setAttribute("role", "alertdialog");
    box.appendChild(el("h2", "🚨 Urgent customer query (" + list.length + ")", "margin:0 0 12px;color:#d92d20"));
    list.slice(0, 5).forEach(function (t) {
      var a = el("a", "", "display:block;border:1px solid #ddd;border-radius:8px;padding:10px;margin-bottom:8px;color:#111;text-decoration:none");
      a.href = "/admin/tickets/" + t.code;
      a.appendChild(el("b", t.code + " · " + t.customer + " · " + t.team));
      a.appendChild(el("div", t.text, "margin-top:4px"));
      a.addEventListener("click", remember);
      box.appendChild(a);
    });
    if (list.length > 5) box.appendChild(el("p", "+ " + (list.length - 5) + " more in Support tickets"));
    var close = el("button", "Dismiss");
    close.className = "btn";
    close.addEventListener("click", function () { remember(); back.remove(); open = false; });
    box.appendChild(close);
    back.appendChild(box);
    document.body.appendChild(back);

    function remember() {
      list.forEach(function (t) { seen.push(t.key); });
      seen = seen.slice(-200);
      try { localStorage.setItem(STORE, JSON.stringify(seen)); } catch (e) {}
    }
  }

  function check() {
    if (open || document.hidden) return;
    fetch("/admin/urgent-alerts", { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        var fresh = d.tickets.filter(function (t) { return seen.indexOf(t.key) < 0; });
        if (fresh.length && !open) popup(fresh);
      })
      .catch(function () {});
  }

  check();
  setInterval(check, 15000);
})();