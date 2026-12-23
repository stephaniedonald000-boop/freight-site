#!/usr/bin/env python3
"""Freight forwarder site backend. Python 3.9+, standard library only."""
import base64, hashlib, hmac, html, json, os, re, secrets, smtplib, sqlite3, time
import urllib.parse, urllib.request
from email.message import EmailMessage
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT / "public"
DB = os.environ.get("DB_PATH", str(ROOT / "data.db"))
PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
PORT = int(os.environ.get("PORT", "8000"))
SECURE = os.environ.get("SECURE_COOKIE") == "1"
SUPPORT_EMAIL = os.environ.get("PAYMENT_EMAIL") or os.environ.get("EMAIL") or "freightlogisticssupport@gmail.com"
PAYMENT_INSTRUCTIONS = os.environ.get("PAYMENT_INSTRUCTIONS") or (
    f"Contact {SUPPORT_EMAIL} for wire-transfer instructions or the mailing address for checks. "
    f"After paying, email your transfer or check confirmation to {SUPPORT_EMAIL}."
)
SERVICES = ["Full container", "Less than container", "Customs brokerage", "Domestic & intermodal"]
QUOTE_STATUS = ["new", "contacted", "won", "lost"]
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
REF_RE = re.compile(r"^[A-Za-z0-9-]{4,30}$")
hits = {}

SCHEMA = """
CREATE TABLE IF NOT EXISTS quotes(id INTEGER PRIMARY KEY, created INTEGER, name TEXT, company TEXT,
  email TEXT, phone TEXT, service TEXT, origin TEXT, destination TEXT, details TEXT, status TEXT DEFAULT 'new');
CREATE TABLE IF NOT EXISTS shipments(ref TEXT PRIMARY KEY, customer TEXT, origin TEXT, destination TEXT,
  service TEXT, status TEXT, created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, ref TEXT, at INTEGER, status TEXT, location TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, expires INTEGER);
"""


EXTRA = ["carrier", "carrier_ref", "shipper", "shipper_addr", "shipper_phone", "shipper_email", "consignee",
         "consignee_addr", "consignee_phone", "consignee_email", "cargo", "weight", "quantity", "mode",
         "packages", "comment", "pickup_date", "pickup_time", "delivery_date", "departure_time"]
BIG = 'class="big"'
DOC_CSS = """body{font:14px/1.4 Arial,sans-serif;margin:0;background:#eef1f2;color:#111}.p{max-width:780px;margin:0 auto;padding:16px}
.top{display:flex;justify-content:space-between;align-items:center;margin-bottom:12px}button{font:inherit;padding:10px 16px;background:#0f2233;color:#fff;border:0;cursor:pointer}
table{width:100%;border-collapse:collapse;background:#fff;margin-bottom:18px;border:3px solid #111;page-break-inside:avoid}
td{border:1px solid #111;padding:8px 10px;vertical-align:top;font-size:13px}.big{font-size:20px}.k{color:#555;font-size:12px;display:block}
.rc{border-color:#1f6f5b}.rc td{border:0;border-bottom:1px solid #ccc}.rc h1{margin:0;font-size:26px}
@media print{body{background:#fff}.top button{display:none}.p{padding:0}}"""


def esc(v):
    return html.escape(str(v if v is not None else ""))


def money(cents):
    return "${:,.2f}".format((cents or 0) / 100)


def mark_paid(c, ref, method, pay_ref):
    r = c.execute("SELECT paid_at FROM shipments WHERE ref=?", (ref,)).fetchone()
    if not r or r["paid_at"]:
        return False
    now = int(time.time())
    c.execute("UPDATE shipments SET paid_at=?, pay_method=?, pay_ref=?, updated=? WHERE ref=?", (now, method, pay_ref, now, ref))
    c.execute("INSERT INTO events(ref,at,status,location,note) VALUES(?,?,?,?,?)", (ref, now, "Payment received", "", "Paid by " + method))
    return True


def waybill(s, label):
    def c(k, v, a=""):
        return f'<td {a}><span class="k">{k}</span>{esc(v)}</td>'
    def party(k, p):
        return (f'<td colspan="2"><span class="k">{k}</span><b>{esc(s[p])}</b><br>{esc(s[p + "_addr"])}'
                f'<br>{esc(s[p + "_phone"])}<br>{esc(s[p + "_email"])}</td>')
    return (f'<table><tr><td rowspan="3" style="width:28%;text-align:center"><svg class="barcode" data-v="{esc(s["ref"])}"></svg>'
            f'<br><b>{esc(s["ref"])}</b><br>{label}</td>{c("Pickup date", s["pickup_date"])}{c("Pickup time", s["pickup_time"])}{c("Delivery date", s["delivery_date"])}</tr>'
            f'<tr>{c("Origin", s["origin"], BIG)}{c("Destination", s["destination"])}{c("Carrier", s["carrier"])}</tr>'
            f'<tr>{c("Carrier reference", s["carrier_ref"])}{c("Departure time", s["departure_time"])}{c("Status", s["status"])}</tr>'
            f'<tr>{party("Shipper", "shipper")}{party("Consignee", "consignee")}</tr>'
            f'<tr>{c("Type of shipment", s["mode"])}{c("Packages", s["packages"])}{c("Product", s["cargo"])}{c("Weight", s["weight"])}</tr>'
            f'<tr>{c("Total freight", money(s["amount_cents"]), BIG + " colspan=2")}{c("Quantity", s["quantity"])}{c("Payment mode", s["pay_method"], "colspan=2")}</tr>'
            f'<tr>{c("Comment", s["comment"], "colspan=4")}</tr></table>')


def render_doc(s):
    co = esc(os.environ.get("COMPANY_NAME", "Freight Global"))
    refresh = "" if s["paid_at"] else '<meta http-equiv="refresh" content="10">'
    head = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta name="robots" content="noindex">{refresh}<title>Documents {esc(s["ref"])}</title><style>{DOC_CSS}</style></head><body><div class="p">')
    if not s["paid_at"]:
        return head + (f'<h1>Payment pending</h1><p>Shipment {esc(s["ref"])} ({money(s["amount_cents"])}). Your receipt and waybill appear here '
                       f'as soon as payment is received. This page refreshes automatically.</p></div></body></html>')
    paid = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(s["paid_at"]))
    receipt = (f'<table class="rc"><tr><td colspan="2"><h1>Payment receipt</h1>{co}</td></tr>'
               f'<tr><td>Receipt no.</td><td>{esc(s["pay_ref"] or s["ref"])}</td></tr><tr><td>Shipment</td><td>{esc(s["ref"])}</td></tr>'
               f'<tr><td>Paid by</td><td>{esc(s["shipper"])} {esc(s["shipper_email"])}</td></tr>'
               f'<tr><td>Date</td><td>{paid}</td></tr><tr><td>Method</td><td>{esc(s["pay_method"])}</td></tr>'
               f'<tr><td><b>Amount paid</b></td><td><b>{money(s["amount_cents"])}</b></td></tr></table>')
    copies = "".join(waybill(s, n) for n in ["Accounts Copy", "Consignee Copy", "Shippers Copy"])
    script = ('<script src="https://cdnjs.cloudflare.com/ajax/libs/jsbarcode/3.11.6/JsBarcode.all.min.js"></script>'
              '<script>document.querySelectorAll(".barcode").forEach(function(e){try{JsBarcode(e,e.dataset.v,{format:"CODE128",height:60,displayValue:false})}catch(x){}})</script>')
    return head + '<div class="top"><span></span><button onclick="window.print()">Print receipt and waybill</button></div>' + receipt + copies + script + "</div></body></html>"


def render_invoice(s):
    company = esc(os.environ.get("COMPANY_NAME") or "Freight Global")
    invoice_no = "INV-" + esc(s["ref"])
    issued = time.strftime("%B %d, %Y", time.localtime(s["created"]))
    customer = esc(s["shipper"] or s["customer"])
    email = esc(s["shipper_email"])
    details = esc(s["cargo"] or s["comment"] or s["service"])
    instructions = esc(PAYMENT_INSTRUCTIONS).replace("\n", "<br>")
    status = "PAID" if s["paid_at"] else "AMOUNT DUE"
    total_label = "Total paid" if s["paid_at"] else "Total due"
    payment = ""
    if not s["paid_at"]:
        payment = f'<section><h2>Payment by wire transfer or check</h2><p>{instructions}</p></section>'
    next_step = ("Payment has been recorded. Contact us if you need another copy of your receipt or tracking details."
                 if s["paid_at"] else "After payment is confirmed, we will send your payment receipt and tracking details.")
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta name="robots" content="noindex"><title>Invoice {invoice_no}</title><style>{DOC_CSS}'
            'h1{font-size:28px}.summary{display:flex;flex-wrap:wrap;justify-content:space-between;gap:20px;margin:20px 0}'
            'section{margin-top:24px;padding:18px;border:1px solid #d8dfd9;background:#fff}'
            'section h2{margin:0 0 8px;font-size:17px}section p{margin:0}</style></head><body><div class="p">'
            f'<div class="top"><span>{company}</span><button onclick="window.print()">Print invoice</button></div>'
            f'<h1>Invoice</h1><div class="summary"><div><b>{invoice_no}</b><br>Issued {issued}<br>Status: {status}</div>'
            f'<div><b>Bill to</b><br>{customer}<br>{email}</div></div>'
            f'<table><tr><td><span class="k">Shipment reference</span><b>{esc(s["ref"])}</b></td>'
            f'<td><span class="k">Origin</span>{esc(s["origin"])}</td><td><span class="k">Destination</span>{esc(s["destination"])}</td></tr>'
            f'<tr><td colspan="3"><span class="k">Service / description</span>{details}</td></tr>'
            f'<tr><td colspan="2"><b>{total_label}</b></td><td><b>{money(s["amount_cents"])}</b></td></tr></table>'
            f'{payment}<section><h2>Questions or payment confirmation</h2><p>Email <a href="mailto:{esc(SUPPORT_EMAIL)}">{esc(SUPPORT_EMAIL)}</a>. '
            f'{next_step}</p></section>'
            '</div></body></html>')


def send_customer_email(to, subject, body):
    host = os.environ.get("SMTP_HOST")
    sender = os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER")
    if not host or not sender:
        raise RuntimeError("Email is not configured. Set SMTP_HOST and SMTP_FROM (or SMTP_USER).")
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = to
    message.set_content(body)
    with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", "587")), timeout=10) as smtp:
        smtp.starttls()
        if os.environ.get("SMTP_USER"):
            smtp.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASS", ""))
        smtp.send_message(message)


def public_base_url():
    base = os.environ.get("BASE_URL", "").strip().rstrip("/")
    parsed = urllib.parse.urlparse(base)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    return base


def render_admin_waybill(s):
    head = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta name="robots" content="noindex"><title>Waybill {esc(s["ref"])}</title><style>{DOC_CSS}</style></head><body><div class="p">')
    copies = "".join(waybill(s, n) for n in ["Accounts Copy", "Consignee Copy", "Shippers Copy"])
    script = ('<script src="https://cdnjs.cloudflare.com/ajax/libs/jsbarcode/3.11.6/JsBarcode.all.min.js"></script>'
              '<script>document.querySelectorAll(".barcode").forEach(function(e){try{JsBarcode(e,e.dataset.v,{format:"CODE128",height:60,displayValue:false})}catch(x){}})</script>')
    return head + '<div class="top"><span></span><button onclick="window.print()">Print waybill</button></div>' + copies + script + "</div></body></html>"


def db():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


def clip(v, n):
    return str(v or "").strip()[:n]


def limited(key, limit, window):
    now = time.time()
    hits[key] = [t for t in hits.get(key, []) if now - t < window]
    if len(hits[key]) >= limit:
        return True
    hits[key].append(now)
    return False


def notify(q):
    host, to = os.environ.get("SMTP_HOST"), os.environ.get("NOTIFY_TO") or SUPPORT_EMAIL
    if not (host and to):
        return
    try:
        m = EmailMessage()
        m["Subject"] = f"New quote request: {q['service']} from {q['name']}"
        m["From"] = os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER") or to
        m["To"] = to
        m["Reply-To"] = q["email"]
        m.set_content("\n".join(f"{k}: {v}" for k, v in q.items()))
        with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", "587")), timeout=10) as s:
            s.starttls()
            if os.environ.get("SMTP_USER"):
                s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASS", ""))
            s.send_message(m)
    except Exception as e:
        print("email notification failed:", e)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, code, obj, headers=()):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 20000:
            raise ValueError("Request too large.")
        try:
            d = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            raise ValueError("Invalid JSON.")
        if not isinstance(d, dict):
            raise ValueError("Invalid JSON.")
        return d

    def token(self):
        c = SimpleCookie(self.headers.get("Cookie", ""))
        return c["sid"].value if "sid" in c else ""

    def authed(self):
        t = self.token()
        if not t:
            return False
        with db() as c:
            r = c.execute("SELECT expires FROM sessions WHERE token=?", (t,)).fetchone()
        return bool(r and r["expires"] > time.time())

    def ip(self):
        return self.headers.get("X-Forwarded-For", self.client_address[0]).split(",")[0].strip()

    def do_GET(self): self.route("GET")
    def do_POST(self): self.route("POST")
    def do_PATCH(self): self.route("PATCH")

    def route(self, method):
        path = self.path.split("?")[0]
        try:
            if method == "GET" and path.startswith("/invoice/"):
                return self.invoice(path[9:])
            if method == "GET" and path.startswith("/docs/"):
                return self.doc(path[6:])
            if method == "GET" and path.startswith("/pay/"):
                return self.pay(path[5:])
            if method == "POST" and path == "/api/stripe-webhook":
                return self.webhook()
            m = re.fullmatch(r"/admin/waybill/([A-Za-z0-9-]{4,30})", path)
            if method == "GET" and m:
                if not self.authed():
                    return self.reply(401, "Sign in required.", "text/plain; charset=utf-8")
                with db() as c:
                    s = c.execute("SELECT * FROM shipments WHERE ref=?", (m.group(1),)).fetchone()
                if not s:
                    return self.reply(404, "Shipment not found.", "text/plain; charset=utf-8")
                return self.reply(200, render_admin_waybill(s))
            if path.startswith("/api/"):
                return self.api(method, path)
            if method == "GET":
                return self.static(path)
            self.send_json(405, {"error": "Method not allowed."})
        except ValueError as e:
            self.send_json(400, {"error": str(e)})
        except Exception as e:
            print("error:", e)
            self.send_json(500, {"error": "Server error."})

    def reply(self, code, text, ctype="text/html; charset=utf-8", extra=()):
        data = text.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def doc(self, token):
        with db() as c:
            r = c.execute("SELECT * FROM shipments WHERE token=?", (token,)).fetchone()
        if not r:
            return self.reply(404, "Not found.", "text/plain")
        self.reply(200, render_doc(dict(r)))

    def invoice(self, token):
        with db() as c:
            r = c.execute("SELECT * FROM shipments WHERE token=?", (token,)).fetchone()
        if not r:
            return self.reply(404, "Not found.", "text/plain")
        return self.reply(200, render_invoice(dict(r)))

    def pay(self, token):
        key, base = os.environ.get("STRIPE_SECRET_KEY"), os.environ.get("BASE_URL", "").rstrip("/")
        with db() as c:
            r = c.execute("SELECT ref,amount_cents,paid_at FROM shipments WHERE token=?", (token,)).fetchone()
        if not r:
            return self.reply(404, "Not found.", "text/plain")
        if r["paid_at"] or not r["amount_cents"]:
            return self.reply(303, "", extra=[("Location", "/docs/" + token)])
        if not (key and base):
            return self.reply(503, "Online payment is not set up yet. Please contact us to pay.", "text/plain")
        form = urllib.parse.urlencode({
            "mode": "payment", "client_reference_id": r["ref"], "success_url": f"{base}/docs/{token}", "cancel_url": f"{base}/",
            "line_items[0][quantity]": 1, "line_items[0][price_data][currency]": "usd",
            "line_items[0][price_data][unit_amount]": r["amount_cents"],
            "line_items[0][price_data][product_data][name]": "Freight " + r["ref"]}).encode()
        req = urllib.request.Request("https://api.stripe.com/v1/checkout/sessions", form,
                                     {"Authorization": "Basic " + base64.b64encode((key + ":").encode()).decode()})
        try:
            url = json.load(urllib.request.urlopen(req, timeout=15))["url"]
        except Exception as e:
            print("stripe error:", e)
            return self.reply(502, "Couldn't start payment. Please try again.", "text/plain")
        self.reply(303, "", extra=[("Location", url)])

    def webhook(self):
        secret = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
        n = int(self.headers.get("Content-Length") or 0)
        if not secret or n > 200000:
            return self.send_json(400, {"error": "Bad request."})
        raw = self.rfile.read(n)
        sig = dict(p.split("=", 1) for p in self.headers.get("Stripe-Signature", "").split(",") if "=" in p)
        try:
            t = int(sig.get("t", "0"))
        except ValueError:
            t = 0
        want = hmac.new(secret.encode(), str(t).encode() + b"." + raw, hashlib.sha256).hexdigest()
        if abs(time.time() - t) > 300 or not hmac.compare_digest(want, sig.get("v1", "")):
            return self.send_json(400, {"error": "Bad signature."})
        ev = json.loads(raw)
        if ev.get("type") in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
            o = ev["data"]["object"]
            if o.get("payment_status") == "paid" and o.get("client_reference_id"):
                with db() as c:
                    mark_paid(c, o["client_reference_id"], "Stripe", o.get("payment_intent") or o.get("id"))
        self.send_json(200, {"received": True})

    def static(self, path):
        if path == "/admin":
            path = "/admin.html"
        f = (PUBLIC / path.lstrip("/") if path != "/" else PUBLIC / "index.html").resolve()
        if PUBLIC not in f.parents or not f.is_file():
            self.send_response(404)
            self.end_headers()
            return
        types = {".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript",
                 ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg"}
        data = f.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", types.get(f.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def api(self, method, path):
        # Public endpoints
        if method == "GET" and path == "/api/config":
            keys = ["COMPANY_NAME", "PHONE", "EMAIL", "ADDRESS"]
            return self.send_json(200, {k.lower(): os.environ.get(k, "") for k in keys} | {"services": SERVICES})
        m = re.fullmatch(r"/api/track/([^/]+)", path)
        if method == "GET" and m:
            if limited("track" + self.ip(), 30, 60):
                return self.send_json(429, {"error": "Too many lookups. Try again in a minute."})
            ref = m.group(1).strip().upper()
            with db() as c:
                s = c.execute("SELECT ref,origin,destination,service,status,created,updated FROM shipments WHERE upper(ref)=?", (ref,)).fetchone()
                if not s:
                    return self.send_json(404, {"error": "No shipment found with that reference."})
                ev = c.execute("SELECT at,status,location,note FROM events WHERE ref=? AND status!='Payment received' ORDER BY at ASC, id ASC", (s["ref"],)).fetchall()
            return self.send_json(200, {**dict(s),
                                        "estimated_delivery_start": s["created"] + 18 * 24 * 60 * 60,
                                        "estimated_delivery_end": s["created"] + 25 * 24 * 60 * 60,
                                        "events": [dict(e) for e in ev]})
        if method == "POST" and path == "/api/quotes":
            if limited("quote" + self.ip(), 5, 3600):
                return self.send_json(429, {"error": "Too many requests. Please call us instead."})
            d = self.body()
            q = {k: clip(d.get(k), n) for k, n in [("name", 120), ("company", 120), ("email", 200), ("phone", 40),
                 ("service", 40), ("origin", 120), ("destination", 120), ("details", 3000)]}
            if not q["name"] or not q["details"]:
                raise ValueError("Name and shipment details are required.")
            if not EMAIL_RE.match(q["email"]):
                raise ValueError("Enter a valid email address.")
            if q["service"] not in SERVICES:
                raise ValueError("Choose a service.")
            with db() as c:
                c.execute("INSERT INTO quotes(created,name,company,email,phone,service,origin,destination,details) VALUES(?,?,?,?,?,?,?,?,?)",
                          (int(time.time()), *[q[k] for k in ["name", "company", "email", "phone", "service", "origin", "destination", "details"]]))
            notify(q)
            return self.send_json(201, {"ok": True})
        if method == "POST" and path == "/api/admin/login":
            if not PASSWORD:
                return self.send_json(503, {"error": "Set ADMIN_PASSWORD to enable admin."})
            if limited("login" + self.ip(), 10, 900):
                return self.send_json(429, {"error": "Too many attempts. Wait 15 minutes."})
            if not secrets.compare_digest(clip(self.body().get("password"), 200).encode(), PASSWORD.encode()):
                return self.send_json(401, {"error": "Wrong password."})
            t = secrets.token_urlsafe(32)
            with db() as c:
                c.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
                c.execute("INSERT INTO sessions VALUES(?,?)", (t, int(time.time()) + 28800))
            ck = f"sid={t}; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800" + ("; Secure" if SECURE else "")
            return self.send_json(200, {"ok": True}, [("Set-Cookie", ck)])

        # Admin endpoints
        if not path.startswith("/api/admin/"):
            return self.send_json(404, {"error": "Not found."})
        if not self.authed():
            return self.send_json(401, {"error": "Sign in required."})
        if method == "GET" and path == "/api/admin/quotes":
            with db() as c:
                return self.send_json(200, [dict(r) for r in c.execute("SELECT * FROM quotes ORDER BY id DESC LIMIT 500")])
        m = re.fullmatch(r"/api/admin/quotes/(\d+)", path)
        if method == "PATCH" and m:
            st = clip(self.body().get("status"), 20)
            if st not in QUOTE_STATUS:
                raise ValueError("Invalid status.")
            with db() as c:
                c.execute("UPDATE quotes SET status=? WHERE id=?", (st, int(m.group(1))))
            return self.send_json(200, {"ok": True})
        if method == "GET" and path == "/api/admin/shipments":
            with db() as c:
                out = []
                for s in c.execute("SELECT * FROM shipments ORDER BY updated DESC LIMIT 500").fetchall():
                    ev = c.execute("SELECT at,status,location,note FROM events WHERE ref=? ORDER BY at DESC, id DESC", (s["ref"],)).fetchall()
                    out.append({**dict(s), "events": [dict(e) for e in ev]})
            return self.send_json(200, out)
        if method == "POST" and path == "/api/admin/shipments":
            d = self.body()
            ref = clip(d.get("ref"), 30) or "FR-" + secrets.token_hex(4).upper()
            if not REF_RE.match(ref):
                raise ValueError("Reference: 4-30 letters, numbers or dashes.")
            now = int(time.time())
            s = {k: clip(d.get(k), n) for k, n in [("customer", 120), ("origin", 120), ("destination", 120), ("service", 40)]}
            x = {k: clip(d.get(k), 3000 if k == "comment" else 300) for k in EXTRA}
            s["customer"] = s["customer"] or x["shipper"]
            try:
                cents = int(round(float(d.get("amount") or 0) * 100))
            except ValueError:
                raise ValueError("Amount must be a number.")
            if cents < 0:
                raise ValueError("Amount can't be negative.")
            if not s["origin"] or not s["destination"]:
                raise ValueError("Origin and destination are required.")
            st = clip(d.get("status"), 80) or "Booked"
            try:
                with db() as c:
                    cols = "ref,customer,origin,destination,service,status,created,updated,token,amount_cents," + ",".join(EXTRA)
                    c.execute(f"INSERT INTO shipments({cols}) VALUES({','.join('?' * (10 + len(EXTRA)))})",
                              (ref, s["customer"], s["origin"], s["destination"], s["service"], st, now, now,
                               secrets.token_urlsafe(16), cents, *x.values()))
                    c.execute("INSERT INTO events(ref,at,status,location,note) VALUES(?,?,?,?,?)", (ref, now, st, s["origin"], ""))
            except sqlite3.IntegrityError:
                raise ValueError("That reference already exists.")
            return self.send_json(201, {"ref": ref})
        m = re.fullmatch(r"/api/admin/shipments/([^/]+)/(invoice-email|receipt-email)", path)
        if method == "POST" and m:
            ref, action = m.groups()
            with db() as c:
                s = c.execute("SELECT * FROM shipments WHERE ref=?", (ref,)).fetchone()
            if not s:
                return self.send_json(404, {"error": "Shipment not found."})
            if not EMAIL_RE.match(s["shipper_email"] or ""):
                return self.send_json(400, {"error": "Add a valid customer email address to this shipment first."})
            if not s["amount_cents"]:
                return self.send_json(400, {"error": "Add the shipment amount before sending an invoice or receipt."})
            if action == "invoice-email" and s["paid_at"]:
                return self.send_json(409, {"error": "This shipment is already marked paid."})
            if action == "receipt-email" and not s["paid_at"]:
                return self.send_json(409, {"error": "Record confirmed payment before sending the receipt."})
            base = public_base_url()
            if not base:
                return self.send_json(503, {"error": "Set BASE_URL to your public website URL before emailing customers."})
            if not os.environ.get("SMTP_HOST") or not (os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER")):
                return self.send_json(503, {"error": "Email is not configured. Set SMTP_HOST and SMTP_FROM (or SMTP_USER)."})
            try:
                int(os.environ.get("SMTP_PORT", "587"))
            except ValueError:
                return self.send_json(503, {"error": "SMTP_PORT must be a valid port number."})
            if action == "invoice-email":
                link = f"{base}/invoice/{s['token']}"
                body = (f"Hello {s['shipper'] or s['customer']},\n\n"
                        f"Your invoice for shipment {s['ref']} is ready. Total: {money(s['amount_cents'])}.\n"
                        f"View and print your invoice: {link}\n\n{PAYMENT_INSTRUCTIONS}\n\n"
                        "After payment, please email your transfer confirmation or check details to "
                        f"{SUPPORT_EMAIL}.\n\nThank you.")
                subject = f"Freight invoice INV-{s['ref']}"
            else:
                invoice_link = f"{base}/docs/{s['token']}"
                tracking_link = f"{base}/?ref={urllib.parse.quote(s['ref'])}"
                paid = time.strftime("%B %d, %Y at %H:%M UTC", time.gmtime(s["paid_at"]))
                body = (f"Hello {s['shipper'] or s['customer']},\n\n"
                        f"We have confirmed your payment of {money(s['amount_cents'])} for shipment {s['ref']}.\n"
                        f"Payment date: {paid}\nPayment method: {s['pay_method']}\n"
                        f"Payment reference: {s['pay_ref'] or 'Not provided'}\n\n"
                        f"Print your payment receipt and waybill: {invoice_link}\n"
                        f"Track your shipment: {tracking_link}\n\nThank you.")
                subject = f"Payment receipt and tracking details for {s['ref']}"
            try:
                send_customer_email(s["shipper_email"], subject, body)
            except (OSError, smtplib.SMTPException) as e:
                print("customer email failed:", e)
                return self.send_json(502, {"error": "Email could not be sent. Check SMTP settings and try again."})
            return self.send_json(200, {"ok": True, "to": s["shipper_email"]})
        m = re.fullmatch(r"/api/admin/shipments/([^/]+)/payment", path)
        if method == "POST" and m:
            d = self.body()
            meth = clip(d.get("method"), 60)
            if not meth:
                raise ValueError("Payment method is required.")
            with db() as c:
                if not mark_paid(c, m.group(1), meth, clip(d.get("reference"), 100)):
                    raise ValueError("Shipment not found or already paid.")
            return self.send_json(200, {"ok": True})
        m = re.fullmatch(r"/api/admin/shipments/([^/]+)/events", path)
        if method == "POST" and m:
            d = self.body()
            st = clip(d.get("status"), 80)
            if not st:
                raise ValueError("Status is required.")
            now = int(time.time())
            with db() as c:
                if not c.execute("SELECT 1 FROM shipments WHERE ref=?", (m.group(1),)).fetchone():
                    return self.send_json(404, {"error": "Shipment not found."})
                c.execute("INSERT INTO events(ref,at,status,location,note) VALUES(?,?,?,?,?)",
                          (m.group(1), now, st, clip(d.get("location"), 120), clip(d.get("note"), 500)))
                c.execute("UPDATE shipments SET status=?, updated=? WHERE ref=?", (st, now, m.group(1)))
            return self.send_json(201, {"ok": True})
        self.send_json(404, {"error": "Not found."})


if __name__ == "__main__":
    with db() as c:
        c.executescript(SCHEMA)
        have = {r[1] for r in c.execute("PRAGMA table_info(shipments)")}
        for col, typ in [("token", "TEXT"), ("amount_cents", "INTEGER"), ("paid_at", "INTEGER"), ("pay_method", "TEXT"),
                         ("pay_ref", "TEXT")] + [(k, "TEXT") for k in EXTRA]:
            if col not in have:
                c.execute(f"ALTER TABLE shipments ADD COLUMN {col} {typ}")
        for r in c.execute("SELECT ref FROM shipments WHERE token IS NULL").fetchall():
            c.execute("UPDATE shipments SET token=? WHERE ref=?", (secrets.token_urlsafe(16), r[0]))
    if not PASSWORD:
        print("ADMIN_PASSWORD is not set: the admin area is disabled.")
    print(f"Serving on http://localhost:{PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
