#!/usr/bin/env python3
"""Web version of lottomax_check: choose ticket screenshots in the browser and see the results.

    python lottomax_web.py              # http://127.0.0.1:8000, opens your browser
    python lottomax_web.py --lan        # also reachable from your phone on the same network
    python lottomax_web.py --port 8001 --no-browser

Needs the --images dependencies plus Flask (python -m pip install -r requirements.txt).
The checking itself is lottomax_check.check_images(), the same code as --images; this
module only handles uploads and pages. Uploaded images are never stored: they live in
a temporary folder for the length of one request.
"""

import argparse
import base64
import datetime as dt
import io
import os
import socket
import sys
import tempfile
import webbrowser
from html import escape

from flask import Flask, request
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.serving import make_server

import html_report
import lottomax_check as lc
import ticket_ocr
from models import EXTRA, MAIN, LottoMaxError

MAX_IMAGES = 20
MAX_IMAGE_BYTES = 10 * 1024 * 1024        # one screenshot is usually 1-3 MB
MAX_REQUEST_BYTES = 60 * 1024 * 1024      # Flask rejects bigger uploads with 413
ALLOWED_FORMATS = {"JPEG": ".jpg", "PNG": ".png"}  # Pillow format -> file extension
THUMB_WIDTH = 320                         # px, for the "what we read" panel
DEFAULT_PORT = 8000


class UploadError(Exception):
    """A problem with what the user sent (no files, not an image...): shown above the form."""


# --------------------------------------------------------------------------- #
# App
# --------------------------------------------------------------------------- #
def create_app(max_request_bytes=MAX_REQUEST_BYTES):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = max_request_bytes

    @app.get("/")
    def index():
        return page()

    @app.post("/check")
    def check():
        date_text = request.form.get("date", "").strip()
        try:
            date = parse_date(date_text)
            uploads = read_uploads(request.files.getlist("images"))
        except UploadError as e:
            return page(error=str(e), date_text=date_text), 400
        try:
            body = check_uploads(uploads, date)
        except LottoMaxError as e:
            return page(error=str(e), date_text=date_text), error_status(e)
        return page(body, date_text=date_text)

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(_):
        mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
        return page(error=f"The upload is too big (more than {mb} MB in total). "
                          "Choose fewer images at a time."), 413

    return app


def error_status(e):
    if isinstance(e, (lc.FetchFailed, lc.ApiChanged)):
        return 502  # PlayNow is unreachable or changed
    if isinstance(e, ticket_ocr.OCRError):
        return 503  # OCR is not available on this server
    return 422      # e.g. no recent draw


# --------------------------------------------------------------------------- #
# Uploads
# --------------------------------------------------------------------------- #
class Upload:
    """One validated image: its bytes, a unique display name and its format."""

    def __init__(self, name, data, fmt):
        self.name, self.data, self.format = name, data, fmt


def parse_date(text):
    if not text:
        return None
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        raise UploadError(f"'{text}' is not a date (use YYYY-MM-DD).") from None


def read_uploads(files):
    """Validate the uploaded files and give them unique display names."""
    files = [f for f in files if f and f.filename]
    if not files:
        raise UploadError("Choose at least one ticket screenshot.")
    if len(files) > MAX_IMAGES:
        raise UploadError(f"Choose at most {MAX_IMAGES} images at a time ({len(files)} chosen).")
    uploads, problems, taken = [], [], set()
    for f in files:
        name = unique_name(display_name(f.filename), taken)
        data = f.read(MAX_IMAGE_BYTES + 1)
        if len(data) > MAX_IMAGE_BYTES:
            problems.append(f"{name} is bigger than {MAX_IMAGE_BYTES // (1024 * 1024)} MB.")
            continue
        fmt = image_format(data)
        if fmt is None:
            hint = (" iPhone HEIC photos can't be read: take a screenshot, or set Camera > Formats "
                    "to Most Compatible." if name.lower().endswith((".heic", ".heif")) else "")
            problems.append(f"{name} is not a JPEG or PNG image.{hint}")
            continue
        uploads.append(Upload(name, data, fmt))
    if problems:
        raise UploadError(" ".join(problems))
    return uploads


def display_name(filename):
    """The file's own name, without any folder a browser may send, safe to show."""
    name = filename.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ch.isprintable()).strip()
    return name[:80] or "image"


def unique_name(name, taken):
    """image.jpeg, image (2).jpeg, image (3).jpeg... (phones often send every photo as image.jpeg)."""
    stem, ext = os.path.splitext(name)
    candidate, n = name, 1
    while candidate.lower() in taken:
        n += 1
        candidate = f"{stem} ({n}){ext}"
    taken.add(candidate.lower())
    return candidate


def image_format(data):
    """'JPEG' or 'PNG' if Pillow can read the image, else None."""
    from PIL import Image  # installed with the OCR dependencies
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.verify()
            fmt = im.format
    except Exception:
        return None
    return fmt if fmt in ALLOWED_FORMATS else None


def thumbnail(data):
    """A small JPEG of the image as a data: URL, so the page needs no stored files."""
    from PIL import Image
    with Image.open(io.BytesIO(data)) as im:
        im = im.convert("RGB")
        im.thumbnail((THUMB_WIDTH, THUMB_WIDTH * 4))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


# --------------------------------------------------------------------------- #
# Checking: the same code path as --images
# --------------------------------------------------------------------------- #
def check_uploads(uploads, date):
    """Save the uploads to a temporary folder, run check_images and return the results HTML.
    The folder and the images in it are deleted before this returns."""
    with tempfile.TemporaryDirectory(prefix="lottomax-web-") as folder:
        paths = []
        for i, u in enumerate(uploads, 1):
            path = os.path.join(folder, f"{i:02d}{ALLOWED_FORMATS[u.format]}")
            with open(path, "wb") as f:
                f.write(u.data)
            paths.append(path)
        tickets, groups = lc.check_images(paths, date, names=[u.name for u in uploads])
    summaries = lc.summarize_tickets(tickets, groups)
    results = [g.result for g in groups if g.result is not None]
    thumbs = {u.name: thumbnail(u.data) for u in uploads}
    return (incomplete_banner(summaries)
            + html_report.render_content(results, tickets=summaries)
            + ocr_panel(tickets, thumbs))


def incomplete_banner(summaries):
    bad = [s for s in summaries if s.incomplete]
    if not bad:
        return ""
    names = ", ".join(f"{escape(s.name)} ({escape(s.incomplete_reason)})" for s in bad)
    return (f'\n  <div class="warn"><strong>Not every number could be read:</strong> {names}. '
            f'Compare with the image under <a href="#ocr">What we read</a> and check those lines by hand.</div>')


def ocr_panel(tickets, thumbs):
    """6c: each screenshot next to what OCR read from it, so misreads are easy to spot."""
    cards = "".join(ticket_card(t, thumbs.get(t.name, "")) for t in tickets)
    return f"""
  <section id="ocr" class="ocr">
    <div class="section-head">
      <h2><span class="num">&#128269;</span> What we read from your images</h2>
      <div class="meta">Compare each image with the numbers below. A row that could not be read is
        marked and was not checked.</div>
    </div>
    {cards}
  </section>"""


def ticket_card(t, thumb):
    facts = [("Draw date", t.draw_date.strftime("%a, %b %d, %Y") if t.draw_date else "not found"),
             ("App says won", html_report.money(t.app_won)),
             ("Wager ID", t.wager_id or "-")]
    fact_html = "".join(f"<div><span class='label'>{escape(k)}</span> {escape(v)}</div>" for k, v in facts)
    rows = ([row_html(r, MAIN) for r in t.main_rows] + [row_html(r, EXTRA) for r in t.extra_rows])
    rows_html = "".join(rows) or '<p class="dim">No numbers were found on this image.</p>'
    errors = "".join(f"<li>{escape(e)}</li>" for e in t.errors)
    errors_html = f'<ul class="ocr-errors">{errors}</ul>' if errors else ""
    img = (f'<img src="{thumb}" alt="Screenshot {escape(t.name)}" width="{THUMB_WIDTH}">'
           if thumb else "")
    return f"""
    <article class="card ocr-card">
      <div class="line-label">{escape(t.name)}</div>
      <div class="ocr-grid">
        <div class="ocr-img">{img}</div>
        <div class="ocr-read">
          <div class="ocr-facts">{fact_html}</div>
          {rows_html}
          {errors_html}
        </div>
      </div>
    </article>"""


def row_html(row, spec):
    """One row as OCR read it; rows that fail validation say why (same check as --images)."""
    try:
        lc.parse_numbers(",".join(map(str, row)), spec)
        status = ""
    except ValueError as e:
        status = html_report.badge(f"not checked: {e}", "warn")
    kind = "extra" if spec is EXTRA else "main"
    return (f'<div class="ocr-row{" skipped" if status else ""}">'
            f'<span class="sub-name {kind}">{escape(spec.name)}</span>'
            f'{html_report.balls(row, size="sm")}{status}</div>')


# --------------------------------------------------------------------------- #
# Page
# --------------------------------------------------------------------------- #
def page(body="", error="", date_text=""):
    error_html = f'\n  <div class="warn form-error" role="alert">{escape(error)}</div>' if error else ""
    form = f"""
  <header class="hero upload">
    <div class="eyebrow">LOTTO MAX · ticket checker</div>
    <h1>Check your tickets</h1>
    <p>Choose screenshots of tickets from the PlayNow app's <strong>My Tickets</strong> screen.
      They are read on this computer and are not stored.</p>
    <form method="post" action="/check" enctype="multipart/form-data" id="check-form">
      <label class="field">
        <span>Ticket screenshots (JPEG or PNG, up to {MAX_IMAGES})</span>
        <input type="file" name="images" accept="image/jpeg,image/png,.jpg,.jpeg,.png" multiple required>
      </label>
      <label class="field">
        <span>Draw date <small>(optional: by default, the date on each ticket)</small></span>
        <input type="date" name="date" value="{escape(date_text)}">
      </label>
      <button type="submit">Check tickets</button>
      <span class="busy" hidden>Reading images: this takes a few seconds per image...</span>
    </form>
  </header>{error_html}"""
    return html_report.page(form + body, title="LOTTO MAX ticket checker",
                            extra_css=WEB_CSS, extra_head=WEB_SCRIPT)


WEB_SCRIPT = """
<script>
document.addEventListener("DOMContentLoaded", function () {
  var form = document.getElementById("check-form");
  form.addEventListener("submit", function () {
    form.querySelector("button").disabled = true;
    form.querySelector(".busy").hidden = false;
  });
});
</script>"""

WEB_CSS = """
.upload form{display:grid;gap:16px;margin-top:6px}
.field{display:grid;gap:6px;font-weight:600;min-width:0}
.field small{font-weight:400;color:var(--muted)}
.field input{font:inherit;color:var(--text);background:var(--surface);border:1px solid var(--border-strong);
  border-radius:10px;padding:10px 12px;width:100%;max-width:100%}
.field input:focus{outline:2px solid var(--blue-200);border-color:var(--blue)}
.field input[type=file]{border:2px dashed var(--blue-200);background:var(--blue-50);padding:14px;cursor:pointer}
.field input[type=file]::file-selector-button{font:inherit;font-weight:600;color:var(--blue);background:#fff;
  border:1px solid var(--blue-200);border-radius:8px;padding:6px 12px;margin-right:12px;cursor:pointer}
.field input[type=date]{max-width:240px}
.upload button{justify-self:start;font:inherit;font-weight:700;border:0;border-radius:10px;
  padding:11px 24px;cursor:pointer;color:#fff;background:var(--blue)}
.upload button:hover{background:var(--blue-dark)}
.upload button:disabled{opacity:.6;cursor:progress}
.busy{color:var(--muted)}
div.form-error{font-weight:600;background:var(--bad-bg);color:var(--bad);border-color:#f6c4c4;
  border-left-color:var(--bad)}
.ocr-card{padding:16px}
.ocr-grid{display:grid;grid-template-columns:minmax(0,220px) 1fr;gap:18px;align-items:start}
.ocr-img img{width:100%;height:auto;border-radius:12px;border:1px solid var(--border);display:block}
.ocr-facts{display:grid;gap:2px;margin-bottom:12px;font-size:14px}
.ocr-row{display:flex;flex-wrap:wrap;align-items:center;gap:8px 10px;padding:6px 0;
  border-top:1px solid var(--surface-2)}
.ocr-row .sub-name{min-width:72px}
.ocr-row.skipped .ball{border:2px solid var(--warn-border);color:var(--warn);background:var(--warn-bg)}
.ocr-errors{margin:8px 0 0;padding-left:18px;color:var(--warn)}
@media (max-width:640px){.ocr-grid{grid-template-columns:1fr}.ocr-img img{max-width:240px}
  .field input[type=date]{max-width:100%}}
"""


# --------------------------------------------------------------------------- #
# Command line
# --------------------------------------------------------------------------- #
def lan_address():
    """This computer's address on the local network (no packets are sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return None


def port_problem(host, port):
    """Why the server can't listen on host:port, or None. (Werkzeug's make_server exits
    the process on its own when the port is taken, so check first.)"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # as the server does
        try:
            s.bind((host, port))
        except OSError as e:
            return e.strerror or str(e)
    return None


def main(argv=None):
    p = argparse.ArgumentParser(description="Web version of the LOTTO MAX checker.")
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port (default {DEFAULT_PORT})")
    p.add_argument("--lan", action="store_true",
                   help="also accept other devices on your network, e.g. your phone. There is no "
                        "password: anyone on the network can use the page while it runs, so don't "
                        "use this on public Wi-Fi.")
    p.add_argument("--no-browser", action="store_true", help="don't open the page in your browser")
    args = p.parse_args(argv)

    host = "0.0.0.0" if args.lan else "127.0.0.1"
    problem = port_problem(host, args.port)
    if problem:
        print(f"Could not start the server on port {args.port}: {problem}\n"
              f"Try another port, e.g. --port {args.port + 1}", file=sys.stderr)
        return lc.EXIT_ERROR
    server = make_server(host, args.port, create_app(), threaded=True)

    local_url = f"http://127.0.0.1:{args.port}/"
    print(f"LOTTO MAX ticket checker: {local_url}")
    if args.lan:
        ip = lan_address()
        print(f"On your network:          http://{ip or '<this computer>'}:{args.port}/")
        print("No password: anyone on this network can use the page while it runs.")
    print("Press Ctrl+C to stop.", flush=True)
    if not args.no_browser:
        webbrowser.open(local_url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
