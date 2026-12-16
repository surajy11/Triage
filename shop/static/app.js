// Small progressive enhancements: toasts, confirm dialogs, example chips, double-submit guard.
document.addEventListener("DOMContentLoaded", function () {
  document.querySelectorAll(".toast").forEach(function (t) {
    var x = t.querySelector(".toast-x");
    if (x) x.addEventListener("click", function () { t.remove(); });
    setTimeout(function () { t.style.transition = "opacity .5s"; t.style.opacity = "0"; setTimeout(function () { t.remove(); }, 600); }, 6000);
  });
  document.querySelectorAll("form[data-confirm],button[data-confirm]").forEach(function (el) {
    var form = el.tagName === "FORM" ? el : el.form;
    if (!form) return;
    form.addEventListener("submit", function (e) { if (!window.confirm(el.getAttribute("data-confirm"))) e.preventDefault(); });
  });
  var q = document.getElementById("query");
  document.querySelectorAll("[data-fill]").forEach(function (b) {
    b.addEventListener("click", function () { if (q) { q.value = b.getAttribute("data-fill"); q.focus(); } });
  });
  document.querySelectorAll("button[data-once]").forEach(function (b) {
    if (!b.form) return;
    b.form.addEventListener("submit", function () { setTimeout(function () { b.disabled = true; b.textContent = "Please wait..."; }, 0); });
  });
  document.querySelectorAll("[data-toggle-pw]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var input = document.getElementById(btn.getAttribute("data-toggle-pw"));
      if (!input) return;
      var show = input.type === "password";
      input.type = show ? "text" : "password";
      btn.setAttribute("aria-label", show ? "Hide password" : "Show password");
    });
  });
  document.querySelectorAll("[data-demo-login]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var em = document.getElementById("login-email");
      var pw = document.getElementById("login-password");
      if (em) em.value = "demo@shop.local";
      if (pw) pw.value = "Demo@12345";
      if (em) em.focus();
    });
  });
  var payRadios = document.querySelectorAll('input[name="payment_method"]');
  if (payRadios.length) {
    var syncPay = function () {
      var checked = document.querySelector('input[name="payment_method"]:checked');
      var val = checked ? checked.value : "";
      document.querySelectorAll("[data-pay-panel]").forEach(function (p) {
        p.hidden = p.getAttribute("data-pay-panel") !== val;
      });
    };
    payRadios.forEach(function (r) { r.addEventListener("change", syncPay); });
    syncPay();
  }
  var chatForm = document.getElementById("chat-form");
  var chatLog = document.getElementById("chat-log");
  var chatInput = document.getElementById("chat-input");
  if (chatForm && chatLog && chatInput) {
    var appendMsg = function (kind, meta, text, extraLink) {
      var box = document.createElement("div");
      box.className = "chat-msg " + kind;
      var m = document.createElement("div");
      m.className = "chat-meta";
      m.textContent = meta;
      var p = document.createElement("p");
      p.textContent = text;
      box.appendChild(m);
      box.appendChild(p);
      if (extraLink && extraLink.href) {
        var a = document.createElement("a");
        a.className = "btn btn-sm btn-primary chat-cta";
        a.href = extraLink.href;
        a.textContent = extraLink.label;
        box.appendChild(a);
      }
      chatLog.appendChild(box);
      chatLog.scrollTop = chatLog.scrollHeight;
      return box;
    };
    document.querySelectorAll("[data-chat-fill]").forEach(function (b) {
      b.addEventListener("click", function () {
        chatInput.value = b.getAttribute("data-chat-fill");
        chatInput.focus();
      });
    });
    var live = sessionStorage.getItem("liveTicket"), seen = {};
    var endLive = function () { live = null; sessionStorage.removeItem("liveTicket"); };
    var showReplies = function (d) {
      if (!d || !d.ok) { endLive(); return; }
      d.replies.forEach(function (r) {
        if (!seen[r.id]) { seen[r.id] = 1; appendMsg("human", "Customer support agent", r.message); }
      });
      if (d.resolved && live) { appendMsg("bot", "Assistant", "The agent closed ticket " + live + ". You are chatting with the AI bot again."); endLive(); }
    };
    var poll = function () {
      if (live) fetch("/api/support/chat/" + live).then(function (r) { return r.json(); }).then(showReplies).catch(function () {});
    };
    if (live) appendMsg("human", "Support", "You are connected to a human agent on ticket " + live + ".");
    poll();
    setInterval(poll, 4000);
    chatForm.addEventListener("submit", function (e) {
      e.preventDefault();
      var text = chatInput.value.trim();
      if (!text) return;
      appendMsg("user", "You", text);
      chatInput.value = "";
      var btn = chatForm.querySelector("button[type='submit']");
      if (btn) btn.disabled = true;
      var body = new URLSearchParams(new FormData(chatForm));
      body.set("query", text);
      if (live) {
        fetch("/api/support/chat/" + live, { method: "POST", body: body })
          .then(function (r) { return r.json(); })
          .then(function (d) {
            if (d && d.ok) showReplies(d);
            else { endLive(); appendMsg("bot", "Assistant", "That ticket is closed. Please send your message again."); }
          })
          .catch(function () { appendMsg("bot", "Assistant", "Message not sent. Please try again."); })
          .finally(function () { if (btn) btn.disabled = false; });
        return;
      }
      fetch("/api/support/chat", { method: "POST", body: body })
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (!d || !d.ok) {
            appendMsg("bot", "Assistant · Notice", (d && d.error) || "Please enter a longer question.");
            return;
          }
          if (d.handled_by === "human") {
            var meta = "🔴 High Urgency · Human Support Specialist" + (d.team ? " (" + d.team + ")" : "");
            var link = d.ticket_url ? { href: d.ticket_url, label: "Open Ticket " + d.ticket_code + " →" }
              : (d.needs_login ? { href: "/login?next=/help", label: "Log in to escalate →" } : null);
            appendMsg("human", meta, d.reply, link);
            if (d.ticket_code) { live = d.ticket_code; sessionStorage.setItem("liveTicket", live); }
          } else {
            var uLabel = d.urgency === "low" ? "Low Urgency" : "Medium Urgency";
            var cLabel = d.category ? " · " + d.category : "";
            appendMsg("bot", "🟢 " + uLabel + cLabel + " · Answered by AI Bot", d.reply);
          }
        })
        .catch(function () {
          appendMsg("bot", "Assistant · Error", "Could not reach support right now. Please use the Contact Support form below.");
        })
        .finally(function () {
          if (btn) btn.disabled = false;
          chatInput.focus();
        });
    });
  }
});
