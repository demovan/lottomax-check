"""Unit tests for parsing and prize matching (no network)."""

import unittest

import lottomax_check as lc
from models import EXTRA, MAIN, ExtraResult, Selection
from tests.helpers import fixture_path, load_draw


class ParseNumbersTest(unittest.TestCase):
    def main(self, text):
        return lc.parse_numbers(text, MAIN)

    def extra(self, text):
        return lc.parse_numbers(text, EXTRA)

    def test_separators(self):
        expected = [3, 11, 19, 24, 32, 40, 47]
        for text in ("3,11,19,24,32,40,47", "03-11-19-24-32-40-47",
                     "3 11 19 24 32 40 47", " 3, 11 -19  24,32-40 47 "):
            self.assertEqual(self.main(text), expected, text)

    def test_keeps_order(self):
        self.assertEqual(self.extra("93,6,71,90"), [93, 6, 71, 90])

    def test_wrong_count(self):
        with self.assertRaisesRegex(ValueError, "expected 7 numbers, got 3"):
            self.main("1,2,3")

    def test_out_of_range(self):
        with self.assertRaisesRegex(ValueError, r"between 1 and 52: \[53\]"):
            self.main("1,2,3,4,5,6,53")
        with self.assertRaisesRegex(ValueError, r"between 1 and 99: \[0\]"):
            self.extra("0,1,2,3")

    def test_not_a_number(self):
        with self.assertRaisesRegex(ValueError, "whole numbers"):
            self.main("1,2,3,4,5,6,x")

    def test_duplicates(self):
        with self.assertRaisesRegex(ValueError, "must not repeat"):
            self.main("1,1,2,3,4,5,6")
        self.assertEqual(self.extra("11-11-11-11"), [11, 11, 11, 11])


class ParseNumbersFileTest(unittest.TestCase):
    def test_fixture_file(self):
        main, extra, errors = lc.parse_numbers_file(fixture_path("numbers.txt"))
        self.assertEqual(len(main), 7)
        self.assertEqual(main[0], [3, 5, 8, 1, 2, 4, 6])
        self.assertEqual(main[6], [1, 4, 6, 7, 9, 10, 12])  # space-separated
        self.assertEqual(extra, [[11, 22, 60, 74], [74, 60, 1, 2], [1, 2, 3, 4], [11, 11, 11, 11]])
        self.assertEqual(len(errors), 6)
        self.assertIn("(LottoMax) '1,2,3': expected 7 numbers", errors[0])
        self.assertIn("between 1 and 52", errors[1])
        self.assertIn("must not repeat", errors[2])
        self.assertIn("(Extra) '01-02-03-100'", errors[3])
        self.assertIn("unknown section '3) Something else'", errors[4])
        self.assertIn("numbers outside a section", errors[5])


class SplitBonusDrawsTest(unittest.TestCase):
    def test_fixture(self):
        mm, mp = lc.split_bonus_draws(load_draw())
        self.assertEqual(len(mm), 12)
        self.assertEqual(len(mp), 75)
        self.assertEqual(mm[0], [2, 21, 31, 32, 41, 44, 48])
        self.assertEqual(mp[0], [1, 2, 10, 15, 36, 40, 45])

    def test_no_maxmillions(self):
        draw = {"gameBreakdown": [{"prizeDiv": 16, "seqNbr": 1, "prizeAmount": 1.0}],
                "bonusDraws": [[1, 2, 3, 4, 5, 6, 7]]}
        self.assertEqual(lc.split_bonus_draws(draw), ([], [[1, 2, 3, 4, 5, 6, 7]]))

    def test_missing_fields(self):
        self.assertEqual(lc.split_bonus_draws({}), ([], []))


class MainResultTest(unittest.TestCase):
    def setUp(self):
        self.draw = load_draw()  # 03-05-08-15-31-33-35, bonus 47

    def check(self, mine, hits, has_bonus, category, amount):
        r = lc.main_result(self.draw, mine)
        self.assertEqual((len(r.hits), r.has_bonus, r.category, r.amount),
                         (hits, has_bonus, category, amount))

    def test_prize_categories(self):
        self.check([3, 5, 8, 15, 31, 33, 35], 7, False, "7/7", 75000000.0)
        self.check([3, 5, 8, 15, 31, 33, 47], 6, True, "6/7+Bonus", 139821.7)
        self.check([3, 5, 8, 15, 31, 33, 1], 6, False, "6/7", 3097.1)
        self.check([3, 5, 8, 15, 31, 47, 1], 5, True, "5/7+Bonus", 890.2)
        self.check([3, 5, 8, 15, 47, 1, 2], 4, True, "4/7+Bonus", 46.3)
        self.check([3, 5, 8, 15, 1, 2, 4], 4, False, "4/7", 20.0)
        self.check([3, 5, 8, 47, 1, 2, 4], 3, True, "3/7+Bonus", 20.0)
        self.check([3, 5, 8, 1, 2, 4, 6], 3, False, "3/7", 6.0)

    def test_bonus_alone_does_not_win(self):
        self.check([3, 5, 47, 1, 2, 4, 6], 2, True, None, 0)
        self.check([1, 2, 4, 6, 7, 9, 10], 0, False, None, 0)

    def test_order_does_not_matter(self):
        self.check([35, 33, 31, 15, 8, 5, 3], 7, False, "7/7", 75000000.0)


class BonusResultsTest(unittest.TestCase):
    def setUp(self):
        self.draw = load_draw()

    def test_maxmillions_win(self):
        mm, _ = lc.bonus_results(self.draw, [48, 44, 41, 32, 31, 21, 2])
        self.assertEqual(mm.name, "MAXMILLIONS")
        self.assertEqual(len(mm.sets), 12)
        self.assertEqual(mm.best_index, 1)
        self.assertEqual(len(mm.best_hits), 7)
        self.assertEqual(mm.winners, {1: 500000.0})
        self.assertEqual(len(mm.hits_per_set), 12)

    def test_maxplus_win_uses_maxplus_prize(self):
        _, mp = lc.bonus_results(self.draw, [1, 2, 10, 15, 36, 40, 45])
        self.assertEqual(mp.name, "MAXPLUS")
        self.assertEqual(mp.winners, {1: 50000.0})

    def test_no_win_reports_best(self):
        mm, mp = lc.bonus_results(self.draw, [2, 21, 31, 32, 41, 44, 1])
        self.assertEqual(mm.winners, {})
        self.assertEqual((mm.best_index, len(mm.best_hits)), (1, 6))
        self.assertEqual(mp.winners, {})


class ExtraResultTest(unittest.TestCase):
    def setUp(self):
        self.draw = load_draw()  # EXTRA 11-22-60-74

    def check(self, draw, mine, hits, amount):
        self.assertEqual(lc.extra_result(draw, mine), ExtraResult(hits, amount))

    def test_any_order(self):
        self.check(self.draw, [74, 60, 22, 11], {11, 22, 60, 74}, 500000.0)
        self.check(self.draw, [74, 60, 1, 2], {60, 74}, 10.0)

    def test_no_match(self):
        self.check(self.draw, [1, 2, 3, 4], set(), 0)

    def test_repeated_number_counts_once(self):
        self.check(self.draw, [11, 11, 11, 11], {11}, 1.0)

    def test_no_extra_numbers(self):
        self.check({}, [1, 2, 3, 4], set(), 0)


class CheckImagesNamesTest(unittest.TestCase):
    def test_duplicate_names_rejected(self):
        with self.assertRaisesRegex(ValueError, "unique"):
            lc.check_images(["/a/1.png", "/b/2.png"], None, names=["image.jpeg", "image.jpeg"])


class BuildResultsTest(unittest.TestCase):
    def test_totals_and_labels(self):
        r = lc.build_results(load_draw(),
                             [Selection([2, 21, 31, 32, 41, 44, 48], "a", "T1"),
                              Selection([3, 5, 8, 1, 2, 4, 6], "b", "T2")],
                             [Selection([74, 60, 1, 2], "c", "T1")])
        self.assertEqual([line.total for line in r.main], [500000.0, 6.0])
        self.assertEqual([line.label for line in r.main], ["a", "b"])
        self.assertEqual([line.ticket for line in r.main + r.extra], ["T1", "T2", "T1"])
        self.assertEqual(r.extra[0].total, 10.0)
        self.assertTrue(r.won)
        self.assertEqual((r.draw_no, r.draw_date), (1297, "Dec 18, 2026"))
        self.assertEqual((len(r.mm_sets), len(r.mp_sets)), (12, 75))

    def test_won(self):
        draw = load_draw()
        no_win = lc.build_results(draw, [Selection([3, 5, 47, 1, 2, 4, 6])], [Selection([1, 2, 3, 4])])
        self.assertFalse(no_win.won)
        bonus_only = lc.build_results(draw, [Selection([1, 2, 10, 15, 36, 40, 45])], [])
        self.assertTrue(bonus_only.won)  # MAXPLUS 7/7 with 1/7 in the main draw
        self.assertTrue(lc.build_results(draw, [], [Selection([11, 1, 2, 3])]).won)


if __name__ == "__main__":
    unittest.main()
