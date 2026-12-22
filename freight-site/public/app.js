const $ = s => document.querySelector(s);
const fmt = t => new Date(t * 1000).toLocaleString([], {dateStyle: "medium", timeStyle: "short"});
const fmtDate = t => new Date(t * 1000).toLocaleDateString([], {year: "numeric", month: "short", day: "numeric"});
const el = (tag, text, cls) => { const e = document.createElement(tag); if (text) e.textContent = text; if (cls) e.className = cls; return e; };

document.querySelectorAll(".nav-dropdown .dropdown-menu a").forEach(link => {
  link.addEventListener("click", () => { link.closest(".nav-dropdown").open = false; });
});

fetch("/api/config").then(r => r.json()).then(c => {
  if (c.company_name) document.title = c.company_name + " | Freight forwarding";
  if (c.phone) { const a = $("#phone"); a.textContent = c.phone; a.href = "tel:" + c.phone.replace(/[^\d+]/g, ""); a.hidden = false; }
  $("#service").append(new Option("Choose a service", ""));
  c.services.forEach(s => $("#service").append(new Option(s, s)));
});

$("#trackForm").addEventListener("submit", async e => {
  e.preventDefault();
  const box = $("#result"), err = $("#trackErr");
  box.hidden = true; err.textContent = "";
  const ref = $("#ref").value.trim();
  if (!ref) return;
  try {
    const r = await fetch("/api/track/" + encodeURIComponent(ref));
    const d = await r.json();
    if (!r.ok) { err.textContent = d.error; return; }
    box.replaceChildren();

    const heading = el("div", null, "tracking-result-heading");
    const waybill = el("div", null, "waybill-heading");
    waybill.append(el("span", "Waybill / tracking ID"), el("strong", d.ref));
    heading.append(waybill, el("span", d.status, "tracking-status"));
    box.append(heading);

    const route = el("div", null, "tracking-route");
    const origin = el("div", null, "route-stop");
    origin.append(el("span", "Shipment origin", "route-label"), el("strong", d.origin));
    const destination = el("div", null, "route-stop");
    destination.append(el("span", "Destination", "route-label"), el("strong", d.destination));
    route.append(origin, destination);
    box.append(route);

    const estimate = el("section", null, "delivery-estimate");
    estimate.append(el("span", "Estimated delivery window", "route-label"));
    estimate.append(el("strong", fmtDate(d.estimated_delivery_start) + " – " + fmtDate(d.estimated_delivery_end)));
    estimate.append(el("p", "Estimated 18–25 days from waybill creation. Dates are estimates and may change."));
    box.append(estimate);

    const timeline = el("section", null, "tracking-history");
    timeline.append(el("h3", "Shipment timeline"));
    const ol = el("ol", null, "tracking-timeline");
    const updates = d.events.filter(ev => !(ev.at === d.created && ev.location === d.origin));
    [{at: d.created, status: "Shipment created", location: d.origin, note: "Waybill and tracking ID created"}, ...updates].forEach(ev => {
      const li = el("li", null, "tracking-event");
      li.append(el("time", fmt(ev.at), null));
      li.append(el("strong", ev.status));
      if (ev.location) li.append(el("span", ev.location));
      if (ev.note) li.append(el("p", ev.note));
      ol.append(li);
    });
    timeline.append(ol);
    box.append(timeline);
    box.hidden = false;
  } catch { err.textContent = "Tracking is unavailable right now. Try again in a minute."; }
});

$("#quoteForm").addEventListener("submit", async e => {
  e.preventDefault();
  const m = $("#qmsg"); m.className = ""; m.textContent = "Sending...";
  try {
    const r = await fetch("/api/quotes", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(Object.fromEntries(new FormData(e.target)))});
    const d = await r.json();
    if (!r.ok) { m.className = "bad"; m.textContent = d.error; return; }
    e.target.reset(); m.className = "ok"; m.textContent = "Quote request sent. We'll reply by email.";
  } catch { m.className = "bad"; m.textContent = "Couldn't send your request. Check your connection and try again."; }
});

const trackingRef = new URLSearchParams(location.search).get("ref");
if (trackingRef) {
  $("#ref").value = trackingRef;
  $("#trackForm").dispatchEvent(new Event("submit", {bubbles: true, cancelable: true}));
}
