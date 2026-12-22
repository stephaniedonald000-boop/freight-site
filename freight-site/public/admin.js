const $ = s => document.querySelector(s);
const el = (t, x, c) => { const e = document.createElement(t); if (x != null) e.textContent = x; if (c) e.className = c; return e; };
const fmt = t => new Date(t * 1000).toLocaleString([], {dateStyle: "medium", timeStyle: "short"});
const STATUSES = ["Booked", "Picked up", "Departed origin", "In transit", "Arrived at port", "Customs hold", "Customs cleared", "Out for delivery", "Delivered"];
const say = (t, ok) => { $("#msg").className = ok ? "ok" : "bad"; $("#msg").textContent = t; };

async function api(path, method = "GET", body) {
  const r = await fetch("/api/admin/" + path, {method, headers: {"Content-Type": "application/json"}, body: body ? JSON.stringify(body) : undefined});
  const d = await r.json();
  if (r.status === 401 && path !== "login") { show(false); throw new Error(d.error); }
  if (!r.ok) throw new Error(d.error || "Request failed.");
  return d;
}
function show(on) { $("#login").hidden = on; $("#app").hidden = !on; }

$("#loginForm").addEventListener("submit", async e => {
  e.preventDefault();
  try { await api("login", "POST", {password: $("#pw").value}); $("#pw").value = ""; say(""); show(true); load(); }
  catch (x) { $("#loginMsg").textContent = x.message; $("#loginMsg").className = "bad"; }
});
for (const [id, other, a, b] of [["#tq", "#ts", "#quotes", "#ships"], ["#ts", "#tq", "#ships", "#quotes"]])
  $(id).addEventListener("click", () => {
    $(id).setAttribute("aria-pressed", true); $(other).setAttribute("aria-pressed", false);
    $(a).hidden = false; $(b).hidden = true;
    $("#pageTitle").textContent = id === "#ts" ? "Shipments" : "Quote requests";
  });
$("#refresh").addEventListener("click", load);

async function load() {
  try {
    const [q, s] = await Promise.all([api("quotes"), api("shipments")]);
    renderQuotes(q); renderShips(s); say(""); return true;
  } catch (x) { say(x.message); return false; }
}

function renderQuotes(list) {
  const box = $("#quotes"); box.replaceChildren();
  if (!list.length) { box.append(el("p", "No quote requests yet. They appear here when someone submits the form on your site.", "muted")); return; }
  list.forEach(q => {
    const c = el("div", null, "card");
    c.append(el("strong", q.name + (q.company ? ", " + q.company : "")));
    c.append(el("div", [q.service, [q.origin, q.destination].filter(Boolean).join(" to "), fmt(q.created)].filter(Boolean).join(" | "), "muted"));
    const contact = el("div"); const a = el("a", q.email); a.href = "mailto:" + q.email; contact.append(a);
    if (q.phone) contact.append(" | " + q.phone);
    c.append(contact, el("pre", q.details));
    const sel = el("select"); ["new", "contacted", "won", "lost"].forEach(s => sel.append(new Option(s, s, false, s === q.status)));
    sel.setAttribute("aria-label", "Status for " + q.name);
    sel.addEventListener("change", async () => { try { await api("quotes/" + q.id, "PATCH", {status: sel.value}); say("Quote status saved.", true); } catch (x) { say(x.message); } });
    const create = el("button", "Create shipment from quote", "alt");
    create.type = "button";
    create.style.marginTop = "10px";
    create.addEventListener("click", () => {
      const form = $("#newShip");
      for (const [name, value] of Object.entries({
        service: q.service, origin: q.origin, destination: q.destination,
        shipper: q.name, shipper_email: q.email, shipper_phone: q.phone, comment: q.details
      })) {
        const field = form.elements.namedItem(name);
        if (field) field.value = value || "";
      }
      $("#ts").click();
      form.scrollIntoView({behavior: "smooth", block: "start"});
    });
    c.append(sel, create); box.append(c);
  });
}

function renderShips(list) {
  const box = $("#shipList"); box.replaceChildren();
  if (!list.length) { box.append(el("p", "No shipments yet. Add one above, then post updates as it moves.", "muted")); return; }
  list.forEach(s => {
    const c = el("div", null, "card");
    c.append(el("strong", s.ref + ": " + s.status));
    c.append(el("div", [s.customer, s.origin + " to " + s.destination, s.service].filter(Boolean).join(" | "), "muted"));
    s.events.forEach(ev => c.append(el("div", fmt(ev.at) + " | " + ev.status + (ev.location ? " at " + ev.location : "") + (ev.note ? " | " + ev.note : ""), "muted")));
    const amt = s.amount_cents ? "$" + (s.amount_cents / 100).toFixed(2) : "no amount set";
    const pay = el("div", s.paid_at ? "Paid " + amt + " by " + s.pay_method + " on " + fmt(s.paid_at) : "Unpaid, " + amt);
    pay.style.margin = "8px 0";
    const wa = el("a", "Print 3-copy waybill"); wa.href = "/admin/waybill/" + encodeURIComponent(s.ref); wa.target = "_blank"; wa.rel = "noopener";
    pay.append(" | ", wa);
    if (s.paid_at) {
      const da = el("a", "Print receipt and waybill"); da.href = "/docs/" + encodeURIComponent(s.token); da.target = "_blank"; da.rel = "noopener";
      const emailReceipt = el("button", "Email receipt & tracking", "alt");
      emailReceipt.type = "button";
      emailReceipt.addEventListener("click", async () => {
        emailReceipt.disabled = true;
        try {
          const result = await api("shipments/" + encodeURIComponent(s.ref) + "/receipt-email", "POST", {});
          if (await load()) say("Receipt and tracking email sent to " + result.to + ".", true);
        } catch (x) { say(x.message); }
        finally { emailReceipt.disabled = false; }
      });
      pay.append(" | ", da, " ", emailReceipt);
    }
    if (!s.paid_at) {
      const invoice = el("a", "View invoice"); invoice.href = "/invoice/" + encodeURIComponent(s.token); invoice.target = "_blank"; invoice.rel = "noopener";
      const emailInvoice = el("button", "Email invoice", "alt");
      emailInvoice.type = "button";
      emailInvoice.addEventListener("click", async () => {
        emailInvoice.disabled = true;
        try {
          const result = await api("shipments/" + encodeURIComponent(s.ref) + "/invoice-email", "POST", {});
          say("Invoice emailed to " + result.to + ".", true);
        } catch (x) { say(x.message); }
        finally { emailInvoice.disabled = false; }
      });
      pay.append(" | ", invoice, " ", emailInvoice);
      const pm = el("input"); pm.placeholder = "Method (wire transfer, check...)";
      const pr = el("input"); pr.placeholder = "Payment reference";
      const pb = el("button", "Confirm & record payment", "alt");
      pb.addEventListener("click", async () => {
        try {
          await api("shipments/" + encodeURIComponent(s.ref) + "/payment", "POST", {method: pm.value, reference: pr.value});
          if (await load()) say("Payment recorded. The receipt is ready to print or email.", true);
        }
        catch (x) { say(x.message); }
      });
      const pg = el("div", null, "grid"); pg.style.marginTop = "8px"; pg.append(pm, pr, pb); pay.append(pg);
    }
    c.append(pay);
    const f = el("form"); f.style.marginTop = "12px";
    const g = el("div", null, "grid");
    const st = el("select"); STATUSES.forEach(x => st.append(new Option(x, x))); st.name = "status";
    const loc = el("input"); loc.name = "location"; loc.placeholder = "Location";
    const note = el("input"); note.name = "note"; note.placeholder = "Note (shown to customer)";
    const b = el("button", "Post update");
    g.append(st, loc, note, b); f.append(g);
    f.addEventListener("submit", async e => {
      e.preventDefault();
      try { await api("shipments/" + encodeURIComponent(s.ref) + "/events", "POST", {status: st.value, location: loc.value, note: note.value}); say("Update posted for " + s.ref + ".", true); load(); }
      catch (x) { say(x.message); }
    });
    c.append(f); box.append(c);
  });
}

$("#newShip").addEventListener("submit", async e => {
  e.preventDefault();
  try {
    const d = await api("shipments", "POST", Object.fromEntries(new FormData(e.target)));
    e.target.reset();
    if (await load()) say("Created " + d.ref + ". You can now email the invoice.", true);
  }
  catch (x) { say(x.message); }
});

fetch("/api/config").then(r => r.json()).then(c => { ["", ...c.services].forEach(s => $("#svcSel").append(new Option(s || "Service", s))); });
api("quotes").then(() => { show(true); load(); }).catch(() => show(false));
