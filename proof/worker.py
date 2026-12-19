"""Self-contained browser job. Same source for a local process or a Luxor VM."""

import base64
import json
import os
import sys
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright
from reportlab.pdfgen.canvas import Canvas

FORM = """<!doctype html><html lang="en"><meta charset="utf-8"><title>Ledger · Demo</title>
<style>
body{background:#eef1f6;color:#172644;margin:0;font:18px system-ui}
main{margin:42px auto;padding:38px 48px;width:660px;background:white;border-radius:15px;
box-shadow:0 6px 30px #1933620e}header,footer,section{display:flex;align-items:center;justify-content:space-between;gap:22px}
header{font-weight:bold;font-size:23px}small{font:14px monospace;color:#576887}
h1{font-size:33px;letter-spacing:-1px;margin:32px 0 24px;}
label{display:block;flex:1;color:#435572;font-size:16px}input{box-sizing:border-box;width:100%;font:20px system-ui;
border:1px solid #c7ceda;padding:12px;margin:8px 0 20px;border-radius:6px;color:#172644}
footer{border-top:1px solid #dfe5ed;margin-top:8px;padding-top:26px}
button{font:600 17px system-ui;border:0;background:#244fdc;color:white;padding:16px 23px;border-radius:7px}
output{font:bold 25px system-ui}aside{color:#087455;height:22px;margin-top:16px}
</style><main><header>◧ Ledger <small>SAMPLE WORKSPACE</small></header>
<h1>New invoice</h1><form action="/export" onsubmit="document.querySelector('aside').textContent='Export requested'">
<label>Reference<input name="ref" required></label>
<section><label>Quantity<input name="qty" type="number" required></label>
<label>Unit price (USD)<input name="price" type="number" step=".01" required></label></section>
<footer><output>$0.00</output><button>Download PDF</button></footer></form>
<aside></aside></main><script>
const form=document.querySelector('form');
form.oninput=()=>document.querySelector('output').value='$'+(form.qty.value*form.price.value).toFixed(2)
</script></html>"""


def invoice(fields, broken):
    from decimal import Decimal

    qty, price = int(fields["qty"]), Decimal(fields["price"])
    total = qty * price - (1 if broken else 0)
    out = BytesIO()
    pdf = Canvas(out, pagesize=(612, 792), invariant=True)
    pdf.setFillColorRGB(0.08, 0.15, 0.27)
    pdf.setFont("Helvetica-Bold", 30)
    pdf.drawString(52, 710, "Invoice")
    pdf.setFont("Helvetica", 16)
    for i, line in enumerate(
        [f"Reference: {fields['ref']}", f"Quantity: {qty}", f"Unit price: ${price:.2f}"]
    ):
        pdf.drawString(52, 650 - i * 36, line)
    pdf.line(52, 542, 560, 542)
    pdf.setFont("Helvetica-Bold", 22)
    pdf.drawString(52, 495, f"Total: ${total:.2f}")
    pdf.save()
    return out.getvalue()


@contextmanager
def sample(broken):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            path = urlsplit(self.path)
            if path.path == "/":
                body = FORM.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
            elif path.path == "/export":
                fields = {k: v[0] for k, v in parse_qs(path.query).items()}
                body = invoice(fields, broken)
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header(
                    "Content-Disposition", 'attachment; filename="invoice.pdf"'
                )
            else:
                return self.send_error(404)
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()


def capture(url, job):
    origin = urlsplit(url)
    with sync_playwright() as api:
        browser = api.chromium.launch(channel=os.getenv("BROWSER_CHANNEL") or None)
        try:
            context = browser.new_context(
                viewport={"width": 1024, "height": 660}, service_workers="block"
            )

            def restrict(route):
                dest = urlsplit(route.request.url)
                if (dest.scheme, dest.netloc) == (origin.scheme, origin.netloc):
                    route.continue_()
                else:
                    route.abort()

            context.route("**/*", restrict)
            page = context.new_page()
            page.set_default_timeout(3200)
            page.goto(url, wait_until="domcontentloaded")
            for label, key in [
                ("Reference", "ref"),
                ("Quantity", "qty"),
                ("Unit price (USD)", "price"),
            ]:
                page.get_by_label(label, exact=True).fill(str(job[key]))
            photo = page.screenshot(type="png")
            with page.expect_download() as download:
                page.get_by_role("button", name="Download PDF", exact=True).click()
            path = download.value.path()
            if not path or path.stat().st_size > 2_000_000:
                raise ValueError("Missing or oversized export")
            return {"form.png": photo, "invoice.pdf": path.read_bytes()}
        finally:
            browser.close()


def run(job):
    if job["target"] == "staging":
        return capture(job["url"], job)
    with sample(job["target"] == "broken") as url:
        return capture(url, job)


if __name__ == "__main__":
    files = run(json.loads(sys.argv[1]))
    print(json.dumps({k: base64.b64encode(v).decode() for k, v in files.items()}))
