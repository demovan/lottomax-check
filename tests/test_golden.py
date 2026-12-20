"""End-to-end tests: run the CLI offline and compare its output files with saved
"golden" copies in tests/golden/.

These pin down the current text and HTML output so refactors can prove they
changed nothing. When an output change is intended, regenerate and review:

    UPDATE_GOLDEN=1 python3 -m unittest tests.test_golden
    git diff tests/golden
"""

import contextlib
import datetime as dt
import io
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import lottomax_check as lc
import ticket_ocr
from models import Ticket
from tests.helpers import DRAW_DATE, GOLDEN, fake_fetch_json, fixture_path, load_json

UPDATE = os.environ.get("UPDATE_GOLDEN") == "1"
TIMESTAMP_RE = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}")


def fake_tickets(paths, names=None):
    """Three tickets standing in for OCR results:
    01 - the real example screenshot (draw Dec 8: not in the fixtures -> "no draw found")
    02 - draw Dec 18 with winning lines and an Extra; the app's amount differs from ours
    03 - no draw date (-> latest draw), one bad row; the app's amount matches ours
    """
    example = ticket_ocr.parse_ticket(load_json("ocr_items.json"))
    example.name = example.path = "LottoMax-01.jpeg"
    return [
        example,
        Ticket("LottoMax-02.jpeg", "LottoMax-02.jpeg", draw_date=dt.date(2026, 12, 18), wager_id="123456789012",
               main_rows=[[3, 5, 8, 15, 31, 33, 47], [2, 21, 31, 32, 41, 44, 48]],
               extra_rows=[[74, 60, 1, 2]], app_won=5.0),
        Ticket("LottoMax-03.jpeg", "LottoMax-03.jpeg", main_rows=[[3, 5, 8, 1, 2, 4, 6], [1, 2, 3]], app_won=6.0,
               errors=["sample OCR warning"]),
    ]


class GoldenOutputTest(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        real_get_draw = lc.get_draw
        latest = dt.date.fromisoformat(DRAW_DATE)
        patches = [
            mock.patch.object(lc, "fetch_json", fake_fetch_json),
            # "latest draw" must not depend on today's date
            mock.patch.object(lc, "get_draw", lambda date=None: real_get_draw(date or latest)),
            mock.patch.object(ticket_ocr, "find_ticket_images",
                              lambda folder: ["LottoMax-01.jpeg", "LottoMax-02.jpeg",
                                              "LottoMax-03.jpeg"]),
            mock.patch.object(ticket_ocr, "read_tickets", fake_tickets),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def run_cli(self, *args):
        self.stdout = io.StringIO()
        with mock.patch.object(sys, "argv", ["lottomax_check.py", *args]), \
                contextlib.redirect_stdout(self.stdout):
            return lc.main()

    def normalize(self, text):
        text = TIMESTAMP_RE.sub("<TIMESTAMP>", text)
        return text.replace(os.path.dirname(fixture_path("x")), "<FIXTURES>")

    def assert_golden(self, produced, golden_name):
        with open(produced, encoding="utf-8") as f:
            actual = self.normalize(f.read())
        golden = os.path.join(GOLDEN, golden_name)
        if UPDATE:
            os.makedirs(GOLDEN, exist_ok=True)
            with open(golden, "w", encoding="utf-8") as f:
                f.write(actual)
        with open(golden, encoding="utf-8") as f:
            self.assertEqual(actual, f.read(), f"output differs from tests/golden/{golden_name}")

    def check(self, golden_name, expected_exit, *args):
        output = os.path.join(self.tmp, golden_name)
        code = self.run_cli(*args, "--output", output)
        self.assertEqual(code, expected_exit)
        self.assert_golden(output, golden_name)

    # --file ------------------------------------------------------------------
    def test_file_text(self):
        self.check("file.txt", 0, "--file", fixture_path("numbers.txt"), "--date", DRAW_DATE)

    def test_file_html(self):
        self.check("file.html", 0, "--file", fixture_path("numbers.txt"), "--date", DRAW_DATE)

    def test_file_default_output_name(self):
        numbers = os.path.join(self.tmp, "numbers.txt")
        shutil.copy(fixture_path("numbers.txt"), numbers)
        self.assertEqual(self.run_cli("--file", numbers, "--date", DRAW_DATE), 0)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, lc.DEFAULT_RESULTS)))

    # --mode / --numbers ------------------------------------------------------
    def test_main_win_verbose_text(self):
        self.check("main-win-verbose.txt", 0, "--mode", "main",
                   "--numbers", "2,21,31,32,41,44,48", "--verbose", "--date", DRAW_DATE)

    def test_main_no_win_text(self):
        self.check("main-no-win.txt", 1, "--mode", "1",
                   "--numbers", "2,21,31,32,41,44,1", "--date", DRAW_DATE)

    def test_main_html(self):
        self.check("main.html", 0, "--mode", "main",
                   "--numbers", "3-5-8-15-31-33-47", "--date", DRAW_DATE)

    def test_extra_text(self):
        self.check("extra.txt", 0, "--mode", "extra", "--numbers", "74,60,1,2", "--date", DRAW_DATE)

    def test_extra_html(self):
        self.check("extra.html", 1, "--mode", "2", "--numbers", "1,2,3,4", "--date", DRAW_DATE)

    def test_latest_draw(self):
        self.check("extra-latest.txt", 0, "--mode", "extra", "--numbers", "11,22,60,74")

    def test_console_shows_the_report(self):
        for args, extra_first_line in (
                (["--file", fixture_path("numbers.txt")], ""),
                (["--mode", "main", "--numbers", "2,21,31,32,41,44,48"], ""),
                (["--images", self.tmp], "Reading 3 ticket images...\n")):
            output = os.path.join(self.tmp, "report.txt")
            self.run_cli(*args, "--date", DRAW_DATE, "--output", output)
            with open(output, encoding="utf-8") as f:
                report = f.read()
            self.assertEqual(self.stdout.getvalue(),
                             f"{extra_first_line}{report}\nResults saved to: {output}\n", args[0])

    # --images ----------------------------------------------------------------
    def test_images_text(self):
        self.check("images.txt", 0, "--images", self.tmp)

    def test_images_html(self):
        self.check("images.html", 0, "--images", self.tmp)

    def test_images_with_date_override(self):
        self.check("images-date.txt", 0, "--images", self.tmp, "--date", DRAW_DATE)


if __name__ == "__main__":
    unittest.main()
