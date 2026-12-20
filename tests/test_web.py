"""The web version (lottomax_web). Skipped when Flask or Pillow is not installed, so the
rest of the suite still runs on a Python with nothing installed:

    ~/.venvs/lottomax/bin/python -m unittest tests.test_web
"""

import datetime as dt
import io
import os
import unittest
from unittest import mock

try:
    import flask  # noqa: F401
    from PIL import Image
    import lottomax_web as web
except ImportError:  # pragma: no cover
    web = None

import lottomax_check as lc
import ticket_ocr
from models import Ticket
from tests.helpers import DRAW_DATE, fake_fetch_json


def image_bytes(fmt="PNG", size=(60, 120)):
    buf = io.BytesIO()
    Image.new("RGB" if fmt == "JPEG" else "RGBA", size, (200, 220, 255)).save(buf, fmt)
    return buf.getvalue()


@unittest.skipIf(web is None, "Flask or Pillow not installed")
class WebTest(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.app = web.create_app()
        self.client = self.app.test_client()
        self.ocr_calls = []
        real_get_draw = lc.get_draw
        latest = dt.date.fromisoformat(DRAW_DATE)
        for p in (mock.patch.object(lc, "fetch_json", fake_fetch_json),
                  mock.patch.object(lc, "get_draw", lambda date=None: real_get_draw(date or latest)),
                  mock.patch.object(ticket_ocr, "read_tickets", self.fake_read_tickets)):
            p.start()
            self.addCleanup(p.stop)

    def fake_read_tickets(self, paths, names=None):
        """Stands in for OCR: every image reads as the same Dec 18 ticket, with one misread row."""
        self.ocr_calls.append((list(paths), list(names), [os.path.exists(p) for p in paths]))
        return [Ticket(name=n, path=p, draw_date=dt.date(2026, 12, 18), app_won=6.0,
                       wager_id="100675548938",
                       main_rows=[[3, 5, 8, 1, 2, 4, 6], [60, 17, 24, 26, 40, 46, 48]],
                       extra_rows=[[74, 60, 1, 2]])
                for p, n in zip(paths, names)]

    def post(self, files, date=""):
        data = {"date": date, "images": [(io.BytesIO(b), name) for name, b in files]}
        return self.client.post("/check", data=data, content_type="multipart/form-data")

    # --- the form -------------------------------------------------------------------
    def test_index(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('enctype="multipart/form-data"', html)
        self.assertIn('name="images"', html)
        self.assertIn('accept="image/jpeg,image/png,.jpg,.jpeg,.png" multiple', html)
        self.assertNotIn('id="ocr"', html)

    # --- a successful check -----------------------------------------------------------
    def test_check(self):
        r = self.post([("IMG_0001.PNG", image_bytes("PNG")), ("ticket.jpg", image_bytes("JPEG"))])
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        # the same results page as --images
        self.assertIn("LOTTO MAX · Draw #1297", html)
        self.assertIn("<strong>IMG_0001.PNG</strong>", html)
        self.assertIn("<strong>ticket.jpg</strong>", html)
        # 3/7 $6.00 + Extra 2/4 $10.00 per ticket, but the app says $6.00
        self.assertEqual(html.count('<span class="badge bad">differs from app</span>'), 2)
        # incomplete: banner + table badge
        self.assertIn("Not every number could be read:", html)
        self.assertEqual(html.count('<span class="badge warn">incomplete · 1 row not read</span>'), 2)
        # 6c: thumbnail and the rows as read, with the reason for the skipped one
        self.assertEqual(html.count('src="data:image/jpeg;base64,'), 2)
        self.assertIn('id="ocr"', html)
        self.assertIn("not checked: numbers must be between 1 and 52: [60]", html)
        self.assertIn("100675548938", html)
        # the form stays on the page for the next check
        self.assertIn('id="check-form"', html)

    def test_uploads_are_saved_only_during_the_check(self):
        self.post([("a.png", image_bytes()), ("b.jpg", image_bytes("JPEG"))])
        (paths, names, existed), = self.ocr_calls
        self.assertEqual(names, ["a.png", "b.jpg"])
        self.assertEqual(existed, [True, True])
        self.assertEqual([os.path.basename(p) for p in paths], ["01.png", "02.jpg"])
        self.assertFalse(any(os.path.exists(p) for p in paths))
        self.assertFalse(os.path.exists(os.path.dirname(paths[0])))

    def test_duplicate_names_from_phones(self):
        r = self.post([("image.jpeg", image_bytes("JPEG"))] * 3)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.ocr_calls[0][1], ["image.jpeg", "image (2).jpeg", "image (3).jpeg"])

    def test_folder_in_filename_is_dropped_and_names_escaped(self):
        # (Werkzeug itself drops backslashes from uploaded names; display_name handles
        # Windows paths too, see HelpersTest.test_display_name)
        r = self.post([("/Users/x/<b>bold.png", image_bytes())])
        self.assertEqual(self.ocr_calls[0][1], ["<b>bold.png"])
        html = r.get_data(as_text=True)
        self.assertIn("&lt;b&gt;bold.png", html)
        self.assertNotIn("<b>bold", html)

    def test_date_override(self):
        r = self.post([("a.png", image_bytes())], date=DRAW_DATE)
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("(--date)", html)
        self.assertIn(f'value="{DRAW_DATE}"', html)  # kept in the form

    def test_no_draw_for_date_is_shown_in_the_results(self):
        r = self.post([("a.png", image_bytes())], date="2026-12-19")
        self.assertEqual(r.status_code, 200)
        self.assertIn("No draws could be checked.", r.get_data(as_text=True))

    # --- bad input ----------------------------------------------------------------------
    def assert_error(self, r, status, message):
        self.assertEqual(r.status_code, status)
        html = r.get_data(as_text=True)
        self.assertIn('class="warn form-error"', html)
        self.assertIn(message, html)
        self.assertIn('id="check-form"', html)
        self.assertEqual(self.ocr_calls, [])

    def test_no_files(self):
        self.assert_error(self.post([]), 400, "Choose at least one ticket screenshot.")

    def test_not_an_image(self):
        r = self.post([("notes.png", b"hello"), ("ok.png", image_bytes())])
        self.assert_error(r, 400, "notes.png is not a JPEG or PNG image.")

    def test_other_image_formats(self):
        buf = io.BytesIO()
        Image.new("RGB", (10, 10)).save(buf, "GIF")
        self.assert_error(self.post([("a.gif", buf.getvalue())]), 400, "a.gif is not a JPEG or PNG image.")

    def test_heic_hint(self):
        self.assert_error(self.post([("IMG_0001.HEIC", b"\x00\x00\x00\x18ftypheic")]), 400,
                          "iPhone HEIC photos can&#x27;t be read")

    def test_too_many_images(self):
        files = [(f"{i}.png", image_bytes()) for i in range(web.MAX_IMAGES + 1)]
        self.assert_error(self.post(files), 400, f"Choose at most {web.MAX_IMAGES} images")

    def test_image_too_big(self):
        with mock.patch.object(web, "MAX_IMAGE_BYTES", 100):
            self.assert_error(self.post([("big.png", image_bytes())]), 400, "big.png is bigger than")

    def test_request_too_big(self):
        self.client = web.create_app(max_request_bytes=1024).test_client()
        self.assert_error(self.post([("big.png", image_bytes(size=(400, 400)))]), 413,
                          "The upload is too big")

    def test_bad_date(self):
        self.assert_error(self.post([("a.png", image_bytes())], date="18/12/2026"), 400,
                          "is not a date (use YYYY-MM-DD).")

    # --- the check can't run ------------------------------------------------------------
    def test_errors_from_the_checker(self):
        cases = [(lc.FetchFailed("Could not fetch https://x: down"), 502),
                 (lc.ApiChanged("check API_URL"), 502),
                 (ticket_ocr.OCRError("Reading images needs RapidOCR."), 503),
                 (lc.DrawNotFound("Could not find a recent LOTTO MAX draw."), 422)]
        for error, status in cases:
            with mock.patch.object(lc, "check_images", side_effect=error):
                r = self.post([("a.png", image_bytes())])
            self.assertEqual(r.status_code, status, error)
            self.assertIn(str(error), r.get_data(as_text=True))

    def test_get_check_is_not_allowed(self):
        self.assertEqual(self.client.get("/check").status_code, 405)


@unittest.skipIf(web is None, "Flask or Pillow not installed")
class HelpersTest(unittest.TestCase):
    def test_unique_name(self):
        taken = set()
        self.assertEqual([web.unique_name(n, taken) for n in
                          ("image.jpeg", "IMAGE.jpeg", "image.jpeg", "other.png")],
                         ["image.jpeg", "IMAGE (2).jpeg", "image (3).jpeg", "other.png"])

    def test_display_name(self):
        self.assertEqual(web.display_name("/a/b/c.png"), "c.png")
        self.assertEqual(web.display_name("a\\b.png"), "b.png")
        self.assertEqual(web.display_name("\x00\n"), "image")
        self.assertEqual(len(web.display_name("x" * 200 + ".png")), 80)

    def test_thumbnail_is_small(self):
        url = web.thumbnail(image_bytes(size=(1179, 2556)))
        self.assertTrue(url.startswith("data:image/jpeg;base64,"))
        import base64
        with Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))) as im:
            self.assertEqual(im.size[0], web.THUMB_WIDTH)

    def test_port_in_use(self):
        import socket
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            port = s.getsockname()[1]
            err = io.StringIO()
            with mock.patch("sys.stderr", err):
                code = web.main(["--port", str(port), "--no-browser"])
        self.assertEqual(code, lc.EXIT_ERROR)
        self.assertIn(f"--port {port + 1}", err.getvalue())


if __name__ == "__main__":
    unittest.main()
