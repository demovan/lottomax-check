"""Unit tests for reading OCR output (no RapidOCR needed: OCR items are fixtures)."""

import datetime as dt
import os
import tempfile
import unittest
from unittest import mock

import ticket_ocr
from models import Ticket
from tests.helpers import load_json


def item(text, x, y, w=0.05, h=0.02):
    return {"text": text, "x": x, "y": y, "w": w, "h": h}


class ParseExampleScreenshotTest(unittest.TestCase):
    """ocr_items.json is RapidOCR's output for LottoMax-00-Example.jpeg."""

    def test_example(self):
        t = ticket_ocr.parse_ticket(load_json("ocr_items.json"))
        self.assertEqual(t.draw_date, dt.date(2026, 12, 8))  # not the "Purchased" date
        self.assertEqual(t.main_rows, [
            [4, 9, 12, 28, 40, 43, 52],
            [3, 13, 15, 26, 31, 34, 41],
            [3, 10, 14, 21, 26, 37, 49],
            [5, 6, 13, 29, 31, 49, 50],
        ])
        self.assertEqual(t.extra_rows, [])
        self.assertIsNone(t.app_won)
        self.assertIsNone(t.wager_id)
        self.assertEqual(t.errors, [])


class ParseSyntheticTicketTest(unittest.TestCase):
    """A hand-built layout that also has an Extra row, a won amount and a wager id."""

    def items(self):
        return [
            item("Draw Date:", 0.05, 0.10), item("Fri, Dec 18, 2026", 0.5, 0.10),
            item("Purchased: Wed, Dec 16, 2026", 0.05, 0.13),
            item("Your Numbers", 0.05, 0.20),
            # one OCR box holding several numbers is split into separate tokens
            item("03 05 08", 0.10, 0.25, w=0.30), item("15", 0.45, 0.255), item("31", 0.55, 0.25),
            item("33", 0.65, 0.252), item("35", 0.75, 0.25),
            item("02", 0.10, 0.30), item("21", 0.2, 0.30), item("31", 0.3, 0.30),
            item("32", 0.4, 0.30), item("41", 0.5, 0.30), item("44", 0.6, 0.30), item("48", 0.7, 0.30),
            item("Extra", 0.05, 0.36), item("11", 0.3, 0.36), item("22", 0.4, 0.36),
            item("60", 0.5, 0.36), item("74", 0.6, 0.36),
            item("Ticket Details", 0.05, 0.45),
            item("99", 0.3, 0.50),  # below Ticket Details: ignored
            item("Your ticket has won:", 0.05, 0.55), item("$1,234.50", 0.05, 0.60),
            item("Wager ID", 0.05, 0.70), item("123456789012", 0.5, 0.70),
        ]

    def test_fields(self):
        t = ticket_ocr.parse_ticket(self.items())
        self.assertEqual(t.draw_date, dt.date(2026, 12, 18))
        self.assertEqual(t.main_rows, [[3, 5, 8, 15, 31, 33, 35], [2, 21, 31, 32, 41, 44, 48]])
        self.assertEqual(t.extra_rows, [[11, 22, 60, 74]])
        self.assertEqual(t.app_won, 1234.50)
        self.assertEqual(t.wager_id, "123456789012")
        self.assertEqual(t.errors, [])

    def test_missing_your_numbers(self):
        t = ticket_ocr.parse_ticket([i for i in self.items() if i["text"] != "Your Numbers"])
        self.assertEqual(t.errors, ["could not find 'Your Numbers' on the image"])
        self.assertEqual(t.main_rows, [])

    def test_no_numbers(self):
        t = ticket_ocr.parse_ticket([item("Your Numbers", 0.05, 0.2)])
        self.assertEqual(t.errors, ["no numbers found under 'Your Numbers'"])


class ReadTicketsTest(unittest.TestCase):
    def test_names_paths_and_ocr_errors(self):
        ocr = {"/x/LottoMax-01.jpeg": load_json("ocr_items.json"),
               "/x/LottoMax-02.jpeg": {"error": "OCR failed: broken file"}}
        with mock.patch.object(ticket_ocr, "run_ocr", lambda paths: ocr):
            good, bad = ticket_ocr.read_tickets(list(ocr))
        self.assertEqual((good.name, good.path), ("LottoMax-01.jpeg", "/x/LottoMax-01.jpeg"))
        self.assertEqual(len(good.main_rows), 4)
        self.assertEqual(bad, Ticket(name="LottoMax-02.jpeg", path="/x/LottoMax-02.jpeg",
                                     errors=["OCR failed: broken file"]))


class ReadTicketsNamesTest(unittest.TestCase):
    def setUp(self):
        self.ocr = {"/tmp/upload-1": load_json("ocr_items.json"),
                    "/tmp/upload-2": {"error": "OCR failed: broken file"}}
        p = mock.patch.object(ticket_ocr, "run_ocr", lambda paths: self.ocr)
        p.start()
        self.addCleanup(p.stop)

    def test_display_names(self):
        good, bad = ticket_ocr.read_tickets(list(self.ocr), names=["IMG_0001.PNG", "image.jpeg"])
        self.assertEqual((good.name, good.path), ("IMG_0001.PNG", "/tmp/upload-1"))
        self.assertEqual((bad.name, bad.path), ("image.jpeg", "/tmp/upload-2"))

    def test_names_must_match_paths(self):
        with self.assertRaises(ValueError):
            ticket_ocr.read_tickets(list(self.ocr), names=["only-one.png"])


class OcrLockTest(unittest.TestCase):
    def test_one_image_at_a_time(self):
        """Several threads calling run_ocr never run _ocr_image at the same time."""
        import threading
        import time
        running, peak, guard = [0], [0], threading.Lock()

        def slow_ocr(path):
            with guard:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            time.sleep(0.01)
            with guard:
                running[0] -= 1
            return []
        with mock.patch.object(ticket_ocr, "_ocr_image", slow_ocr):
            threads = [threading.Thread(target=ticket_ocr.run_ocr, args=([f"/x/{i}.png"] * 3,))
                       for i in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(peak[0], 1)


class FindTicketImagesTest(unittest.TestCase):
    def test_sorted_numerically_and_filtered(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("LottoMax-10.jpeg", "lottomax-2.JPG", "LottoMax-01.jpeg",
                         "LottoMax-00-Example.jpeg", "notes.txt", "LottoMax-03.png"):
                open(os.path.join(d, name), "w").close()
            found = [os.path.basename(p) for p in ticket_ocr.find_ticket_images(d)]
        self.assertEqual(found, ["LottoMax-01.jpeg", "lottomax-2.JPG", "LottoMax-10.jpeg"])


if __name__ == "__main__":
    unittest.main()
