"""Error paths: each expected failure ends in one clear message, never a traceback."""

import contextlib
import datetime as dt
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

import lottomax_check as lc
import ticket_ocr
from models import LottoMaxError
from tests.helpers import DRAW_DATE, fake_fetch_json, load_draw

URL = lc.API_URL.format(date=DRAW_DATE)


class FetchJsonTest(unittest.TestCase):
    def http_error(self, code, msg):
        err = urllib.error.HTTPError(URL, code, msg, {}, io.BytesIO())
        self.addCleanup(err.close)
        return err

    def fetch_with(self, urllib_result=None, urllib_error=None):
        def fake(url):
            if urllib_error:
                raise urllib_error
            return urllib_result
        with mock.patch.object(lc, "_fetch_with_urllib", fake):
            return lc.fetch_json(URL)

    def test_json(self):
        self.assertEqual(self.fetch_with('{"drawNbrs": [1]}'), {"drawNbrs": [1]})

    def test_non_json_means_the_api_moved(self):
        with self.assertRaises(lc.ApiChanged) as cm:
            self.fetch_with("<html>Page moved</html>")
        self.assertIn("check API_URL", str(cm.exception))
        self.assertIn("'<html>Page moved</html>'", str(cm.exception))

    def test_empty_body_is_no_draw(self):
        with self.assertRaises(lc.DrawNotFound):
            self.fetch_with("  \n")

    def test_network_down(self):
        with self.assertRaises(lc.FetchFailed) as cm:
            self.fetch_with(urllib_error=urllib.error.URLError("nodename nor servname provided"))
        self.assertIn("Could not fetch", str(cm.exception))

    def test_http_500(self):
        err = self.http_error(500, "Server Error")
        with self.assertRaisesRegex(lc.FetchFailed, "500"):
            self.fetch_with(urllib_error=err)

    def test_timeout(self):
        with self.assertRaises(lc.FetchFailed):
            self.fetch_with(urllib_error=TimeoutError("timed out"))

    def test_http_404_is_no_draw(self):
        # the real urllib path: urlopen raising HTTPError 404
        err = self.http_error(404, "Not Found")
        with mock.patch.object(lc.urllib.request, "urlopen", side_effect=err):
            with self.assertRaises(lc.DrawNotFound):
                lc.fetch_json(URL)

    def test_curl_fallback_errors(self):
        ssl_error = urllib.error.URLError(lc.ssl.SSLError("CERTIFICATE_VERIFY_FAILED"))
        curl = mock.Mock(stdout='{"oops": 1}\n503')
        with mock.patch.object(lc, "_fetch_with_urllib", side_effect=ssl_error), \
                mock.patch.object(lc.shutil, "which", return_value="/usr/bin/curl"), \
                mock.patch.object(lc.subprocess, "run", return_value=curl):
            with self.assertRaisesRegex(lc.FetchFailed, "HTTP 503"):
                lc.fetch_json(URL)
        failed = subprocess.CalledProcessError(6, ["curl"])
        with mock.patch.object(lc, "_fetch_with_urllib", side_effect=ssl_error), \
                mock.patch.object(lc.shutil, "which", return_value="/usr/bin/curl"), \
                mock.patch.object(lc.subprocess, "run", side_effect=failed):
            with self.assertRaises(lc.FetchFailed):
                lc.fetch_json(URL)


class GetDrawTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(lc, "fetch_json", fake_fetch_json)
        p.start()
        self.addCleanup(p.stop)

    def test_specific_date(self):
        self.assertEqual(lc.get_draw(dt.date(2026, 12, 18))["drawNbr"], 1297)

    def test_no_draw_on_date(self):
        with self.assertRaises(lc.DrawNotFound) as cm:
            lc.get_draw(dt.date(2026, 12, 19))
        self.assertEqual(str(cm.exception),
                         "No LOTTO MAX draw found for 2026-12-19 (draws are Tuesday and Friday).")

    def test_published_but_empty_draw(self):
        with mock.patch.object(lc, "fetch_json", return_value={"drawNbrs": []}):
            with self.assertRaisesRegex(lc.DrawNotFound, "No LOTTO MAX draw found for 2026-12-18"):
                lc.get_draw(dt.date(2026, 12, 18))

    def test_latest_walks_back_over_draw_days(self):
        urls = []

        def fetch(url):
            urls.append(url[-10:])
            return fake_fetch_json(url)
        with mock.patch.object(lc, "fetch_json", fetch):
            draw = lc.get_draw(today=dt.date(2026, 12, 23))  # a Wednesday
        self.assertEqual(draw["drawNbr"], 1297)
        self.assertEqual(urls, ["2026-12-22", "2026-12-18"])  # Tuesday, then Friday

    def test_latest_today_not_published_yet(self):
        self.assertEqual(lc.get_draw(today=dt.date(2026, 12, 18))["drawNbr"], 1297)
        with mock.patch.object(lc, "fetch_json",
                               side_effect=[{"drawNbrs": []}, load_draw()]):
            self.assertEqual(lc.get_draw(today=dt.date(2026, 12, 22))["drawNbr"], 1297)

    def test_no_recent_draw(self):
        with self.assertRaisesRegex(lc.DrawNotFound, "Could not find a recent LOTTO MAX draw"):
            lc.get_draw(today=dt.date(2027, 6, 1))

    def test_network_errors_are_not_swallowed(self):
        with mock.patch.object(lc, "fetch_json", side_effect=lc.FetchFailed("down")):
            with self.assertRaises(lc.FetchFailed):
                lc.get_draw(today=dt.date(2026, 12, 18))


class CliErrorTest(unittest.TestCase):
    """main() turns every LottoMaxError into one line on stderr and exit code 3, with
    nothing on stdout but what was printed before the failure."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        p = mock.patch.object(lc, "fetch_json", fake_fetch_json)
        p.start()
        self.addCleanup(p.stop)

    def run_cli(self, *args):
        """Returns (stderr, stdout) after checking the exit code is EXIT_ERROR."""
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = lc.main(list(args))
        self.assertEqual(code, lc.EXIT_ERROR)
        self.assertEqual(code, 3)
        return stderr.getvalue(), stdout.getvalue()

    def test_unknown_date(self):
        err, _ = self.run_cli("--mode", "extra", "--numbers", "1,2,3,4", "--date", "2026-12-19")
        self.assertEqual(err, "No LOTTO MAX draw found for 2026-12-19 (draws are Tuesday and Friday).\n")

    def test_file_mode_unknown_date_writes_nothing(self):
        numbers = os.path.join(self.tmp, "numbers.txt")
        with open(numbers, "w") as f:
            f.write("1) LottoMax\n1-2-3-4-5-6-7\n")
        err, _ = self.run_cli("--file", numbers, "--date", "2026-12-19")
        self.assertIn("No LOTTO MAX draw found", err)
        self.assertEqual(os.listdir(self.tmp), ["numbers.txt"])

    def test_api_changed(self):
        with mock.patch.object(lc, "fetch_json", side_effect=lc.ApiChanged("moved; check API_URL")):
            err, _ = self.run_cli("--mode", "main", "--numbers", "1,2,3,4,5,6,7")
        self.assertEqual(err, "moved; check API_URL\n")

    def test_no_images(self):
        err, out = self.run_cli("--images", self.tmp)
        self.assertEqual(err, f"No LottoMax-NN.jpeg images found in {os.path.abspath(self.tmp)}\n")
        self.assertEqual(out, "")

    def test_ocr_unavailable(self):
        open(os.path.join(self.tmp, "LottoMax-01.jpeg"), "w").close()
        with mock.patch.object(ticket_ocr, "read_tickets",
                               side_effect=ticket_ocr.OCRError("Reading images needs RapidOCR.")):
            err, out = self.run_cli("--images", self.tmp)
        self.assertEqual(err, "Reading images needs RapidOCR.\n")
        self.assertEqual(out, "Reading 1 ticket image...\n")

    def test_usage_errors_still_exit_2(self):
        stderr = io.StringIO()
        for args in (["--mode", "main", "--numbers", "1,2,3"],
                     ["--file", "/no/such/file.txt"],
                     ["--images", "/no/such/dir"],
                     ["--images", self.tmp, "--mode", "main"],
                     ["--mode", "main"]):
            with contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit) as cm:
                lc.main(args)
            self.assertEqual(cm.exception.code, 2, args)

    def test_bugs_keep_their_traceback(self):
        with mock.patch.object(lc, "build_results", side_effect=KeyError("drawNbrs")):
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(KeyError):
                lc.main(["--mode", "main", "--numbers", "1,2,3,4,5,6,7", "--date", DRAW_DATE])


class ErrorHierarchyTest(unittest.TestCase):
    def test_all_user_errors_share_one_base(self):
        for cls in (lc.DrawNotFound, lc.FetchFailed, lc.ApiChanged, lc.NoTicketImages,
                    ticket_ocr.OCRError):
            self.assertTrue(issubclass(cls, LottoMaxError), cls)


if __name__ == "__main__":
    unittest.main()
