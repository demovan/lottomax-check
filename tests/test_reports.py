"""Formatting rules shared by the text and HTML reports."""

import copy
import datetime as dt
import unittest

import html_report
import lottomax_check as lc
import text_report
from models import Selection, Ticket, TicketGroup, money
from tests.helpers import load_draw


class MoneyTest(unittest.TestCase):
    def test_unknown_vs_zero(self):
        self.assertEqual(money(None), "-")
        self.assertEqual(money(0), "$0.00")
        self.assertEqual(money(0.0), "$0.00")
        self.assertEqual(money(1234567.5), "$1,234,567.50")


class MissingPrizeTest(unittest.TestCase):
    """A prize not listed in the draw data is unknown ("-"), not $0.00, and adds 0 to totals."""

    def setUp(self):
        self.draw = copy.deepcopy(load_draw())
        self.draw["gameBreakdown"] = [g for g in self.draw["gameBreakdown"]
                                      if g.get("desc") != "3/7" and
                                      not (g["prizeDiv"] == lc.DIV_MAXMILLIONS and g["seqNbr"] == 1)]

    def test_prize_for(self):
        self.assertIsNone(lc.prize_for(self.draw["gameBreakdown"], "3/7"))
        self.assertEqual(lc.prize_for(self.draw["gameBreakdown"], "3/7+Bonus"), 20.0)

    def test_reports(self):
        r = lc.build_results(self.draw, [Selection([3, 5, 8, 1, 2, 4, 6]),
                                         Selection([2, 21, 31, 32, 41, 44, 48])], [])
        self.assertEqual([line.total for line in r.main], [0, 0])
        self.assertTrue(r.won)
        text = text_report.render_file(r)
        self.assertIn(">>> WINNER 3/7 - - (Free Play)", text)
        self.assertIn("7/7 on set   1  >>> WINNER - (win or share)", text)
        page = html_report.render(r)
        self.assertIn("WINNER 3/7 · - · Free Play", page)


def ticket(name, date, main=(), app_won=None, bad_rows=(), errors=()):
    """A ticket as check_images leaves it: valid rows in .main, every OCR row in .main_rows."""
    t = Ticket(name=name, path=name, draw_date=date, app_won=app_won, errors=list(errors),
               main_rows=[list(m) for m in main] + [list(b) for b in bad_rows])
    t.main = [list(m) for m in main]
    t.date_source = "ticket"
    return t


class TicketOverviewTest(unittest.TestCase):
    def setUp(self):
        draw = load_draw()
        self.t1 = ticket("LottoMax-01.jpeg", dt.date(2026, 12, 18), [[3, 5, 8, 1, 2, 4, 6]], app_won=6.0)
        self.t2 = ticket("LottoMax-02.jpeg", dt.date(2026, 12, 8))
        self.t10 = ticket("LottoMax-10.jpeg", dt.date(2026, 12, 18), [[1, 4, 6, 7, 9, 10, 12]], app_won=0.0)
        result = lc.build_results(draw, [Selection(self.t1.main[0], "", self.t1.name),
                                         Selection(self.t10.main[0], "", self.t10.name)], [])
        self.tickets = [self.t1, self.t2, self.t10]  # image order
        self.groups = [TicketGroup(dt.date(2026, 12, 8), [self.t2], None),  # date order
                       TicketGroup(dt.date(2026, 12, 18), [self.t1, self.t10], result)]
        self.rows = lc.summarize_tickets(self.tickets, self.groups)

    def test_image_order_not_date_or_name_order(self):
        self.assertEqual([r.name for r in self.rows],
                         ["LottoMax-01.jpeg", "LottoMax-02.jpeg", "LottoMax-10.jpeg"])

    def test_totals(self):
        self.assertEqual([r.total for r in self.rows], [6.0, None, 0])
        self.assertEqual([r.mismatch for r in self.rows], [False, False, False])

    def test_text_shows_zero_and_unknown_differently(self):
        text = text_report.render_tickets(self.tickets, self.groups, self.rows, "now")
        table = text.split("\nTICKETS\n")[1]
        self.assertIn("LottoMax-02.jpeg   draw Dec 08, 2026  lines 0  extra 0  app says -        we found -",
                      table)
        self.assertIn("LottoMax-10.jpeg   draw Dec 18, 2026  lines 1  extra 0  app says $0.00    we found $0.00",
                      table)
        names = [line.split()[0] for line in table.splitlines() if line.startswith("  LottoMax")]
        self.assertEqual(names, ["LottoMax-01.jpeg", "LottoMax-02.jpeg", "LottoMax-10.jpeg"])

    def test_html_uses_the_same_order(self):
        page = html_report.render([self.groups[1].result], tickets=self.rows)
        positions = [page.index(f"<strong>{n}</strong>") for n in
                     ("LottoMax-01.jpeg", "LottoMax-02.jpeg", "LottoMax-10.jpeg")]
        self.assertEqual(positions, sorted(positions))
        self.assertIn('<td class="r" data-label="App says won">$0.00</td>'
                      '<td class="r" data-label="We found"><strong>$0.00</strong></td>', page)


class IncompleteTicketTest(unittest.TestCase):
    """A ticket whose numbers were not all read is flagged, so a $0.00 total isn't trusted."""

    def setUp(self):
        draw = load_draw()
        line = [3, 5, 8, 1, 2, 4, 6]  # 3/7 = $6.00
        self.ok = ticket("LottoMax-01.jpeg", dt.date(2026, 12, 18), [line], app_won=6.0)
        self.skipped = ticket("LottoMax-02.jpeg", dt.date(2026, 12, 18), [line], app_won=26.0,
                              bad_rows=[[60, 17, 24, 26, 40, 46, 48], [1, 2]])
        self.unreadable = ticket("LottoMax-03.jpeg", dt.date(2026, 12, 18),
                                 errors=["could not find 'Your Numbers' on the image"])
        self.tickets = [self.ok, self.skipped, self.unreadable]
        result = lc.build_results(draw, [Selection(line, "", "LottoMax-01.jpeg"),
                                         Selection(line, "", "LottoMax-02.jpeg")], [])
        self.groups = [TicketGroup(dt.date(2026, 12, 18), self.tickets, result)]
        self.rows = lc.summarize_tickets(self.tickets, self.groups)

    def test_summary(self):
        ok, skipped, unreadable = self.rows
        self.assertEqual((ok.unread_rows, ok.incomplete, ok.incomplete_reason), (0, False, ""))
        self.assertEqual((skipped.unread_rows, skipped.incomplete_reason), (2, "2 rows not read"))
        self.assertEqual((unreadable.unread_rows, unreadable.incomplete_reason), (0, "numbers not read"))
        self.assertEqual(unreadable.total, 0)  # looks like "no win" - hence the flag
        self.assertTrue(unreadable.incomplete)

    def test_text_flags(self):
        table = text_report.render_tickets(self.tickets, self.groups, self.rows, "now") \
            .split("\nTICKETS\n")[1].splitlines()
        self.assertTrue(table[0].endswith("we found $6.00"), table[0])
        self.assertTrue(table[1].endswith(
            "we found $6.00  <-- differs from the app; incomplete: 2 rows not read, check by hand"),
            table[1])
        self.assertTrue(table[2].endswith(
            "we found $0.00  <-- incomplete: numbers not read, check by hand"), table[2])

    def test_one_row_wording(self):
        t = ticket("LottoMax-04.jpeg", dt.date(2026, 12, 18), bad_rows=[[60, 1, 2, 3, 4, 5, 6]])
        row = lc.summarize_tickets([t], [TicketGroup(t.draw_date, [t], None)])[0]
        self.assertEqual(row.incomplete_reason, "1 row not read")

    def test_html_badges(self):
        page = html_report.render([self.groups[0].result], tickets=self.rows)
        self.assertEqual(page.count('class="badge warn"'), 2)
        self.assertIn('<span class="badge bad">differs from app</span>'
                      '<span class="badge warn">incomplete · 2 rows not read</span>', page)
        self.assertIn('<span class="badge warn">incomplete · numbers not read</span>', page)


class PageShellTest(unittest.TestCase):
    def test_render_is_page_around_content(self):
        r = lc.build_results(load_draw(), [Selection([3, 5, 8, 1, 2, 4, 6])], [])
        content = html_report.render_content(r)
        self.assertEqual(html_report.render(r), html_report.page(content))
        self.assertNotIn("<html", content)
        self.assertNotIn("<main>", content)

    def test_page_parts(self):
        doc = html_report.page("<p>body</p>", title="A & B", extra_css=".x{}",
                               extra_head="<script>1</script>")
        self.assertIn("<title>A &amp; B</title>", doc)
        self.assertIn(".x{}</style><script>1</script>\n</head>", doc)
        self.assertIn("<main><p>body</p>\n</main>", doc)


class LookTest(unittest.TestCase):
    """The white-and-blue look: light only, flat, and a phone layout for the tickets table."""

    def test_light_only_and_flat(self):
        css = html_report.CSS
        self.assertIn("color-scheme:light", css)
        self.assertNotIn("prefers-color-scheme", css)
        self.assertNotIn("gradient", css)
        self.assertNotIn("backdrop-filter", css)
        for old_purple in ("#7c3aed", "#6d5dfc", "#3b1d6e", "#c4b5fd"):
            self.assertNotIn(old_purple, css)

    def test_banner_styles_do_not_leak_into_badges(self):
        # .badge.warn and the warning banner share the class "warn"; banner rules must be div-only
        self.assertNotRegex(html_report.CSS, r"(?m)^\.warn\b")
        self.assertIn("div.warn{", html_report.CSS)

    def test_every_ticket_cell_is_labelled_for_phones(self):
        t = ticket("LottoMax-01.jpeg", dt.date(2026, 12, 18), [[3, 5, 8, 1, 2, 4, 6]], app_won=6.0)
        result = lc.build_results(load_draw(), [Selection(t.main[0], "", t.name)], [])
        rows = lc.summarize_tickets([t], [TicketGroup(t.draw_date, [t], result)])
        page = html_report.render([result], tickets=rows)
        for label in ("Draw", "Lines", "Extra", "App says won", "We found"):
            self.assertIn(f'data-label="{label}"', page)


class EmptySectionWordingTest(unittest.TestCase):
    def test_file_vs_tickets(self):
        draw = load_draw()
        from_file = lc.build_results(draw, [], [], source_file="numbers.txt")
        page = html_report.render(from_file)
        self.assertIn("No LottoMax numbers in the file.", page)
        self.assertIn("No Extra numbers in the file.", page)
        from_tickets = lc.build_results(draw, [], [Selection([1, 2, 3, 4], "LottoMax-01", "LottoMax-01.jpeg")])
        page = html_report.render([from_tickets, from_tickets])
        self.assertIn("No LottoMax numbers on the tickets.", page)
        self.assertNotIn("in the file", page)


if __name__ == "__main__":
    unittest.main()
