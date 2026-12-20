#!/usr/bin/env python3
"""
Check your LOTTO MAX numbers against the results published on PlayNow (BCLC).

The page https://www.playnow.com/lottery/lotto-max-winning-numbers/ loads its
numbers from a JSON service, so this script reads that service directly:
    https://www.playnow.com/bclc-lottery-be/services2/lotto/draw/lmax/<YYYY-MM-DD>

Usage examples:
    # Option 1: 7 numbers -> main draw, all MAXMILLIONS and all MAXPLUS draws
    python3 lottomax_check.py --mode main --numbers 3,11,19,24,32,40,47

    # Option 2: 4 numbers -> EXTRA
    python3 lottomax_check.py --mode extra --numbers 6,71,90,93

    # Option 3: check every line of a numbers file and save an HTML results page
    python3 lottomax_check.py --file                      # uses ./lottomax-numbers
    python3 lottomax_check.py --file --open               # ...and open it in the browser
    python3 lottomax_check.py --file my-numbers --output my-results.html
    python3 lottomax_check.py --file --output results.txt # plain-text report instead

    # Option 4: read ticket screenshots LottoMax-01.jpeg, LottoMax-02.jpeg, ...
    #           (PlayNow app "My Tickets" screen) with OCR and check them
    python3 lottomax_check.py --images                    # images in the current folder
    python3 lottomax_check.py --images ~/Downloads --open
    ~/.venvs/lottomax/bin/python lottomax_check.py --images --open

    # Specific draw date (default: the ticket's draw date, else the most recent draw)
    python3 lottomax_check.py --file --date 2026-11-24

Numbers file format (numbers separated by "-"):
    1) LottoMax
    04-10-13-21-34-41-42
    05-06-13-21-36-38-48

    2) Extra
    16-30-59-81

In the output, matching numbers are shown in [brackets]; a matched bonus
number is shown in (parentheses).
"""

import argparse
import datetime as dt
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
import webbrowser

import html_report
import ticket_ocr

API_URL = "https://www.playnow.com/bclc-lottery-be/services2/lotto/draw/lmax/{date}"
USER_AGENT = "Mozilla/5.0 (lottomax-check script)"
DRAW_WEEKDAYS = (1, 4)  # Tuesday, Friday

MAIN_COUNT, MAIN_MIN, MAIN_MAX = 7, 1, 52
EXTRA_COUNT, EXTRA_MIN, EXTRA_MAX = 4, 1, 99

DIV_MAXMILLIONS = 15
DIV_MAXPLUS = 16

DEFAULT_FILE = "lottomax-numbers.txt"
DEFAULT_RESULTS = "lottomax-results.html"
DEFAULT_TICKET_RESULTS = "lottomax-tickets-results.html"


# --------------------------------------------------------------------------- #
# Output: everything goes to the screen and is kept for the results file
# --------------------------------------------------------------------------- #
class Report:
    def __init__(self):
        self.lines = []

    def __call__(self, text=""):
        print(text)
        self.lines.extend(str(text).split("\n"))

    def save(self, path):
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(self.lines).rstrip() + "\n")


out = Report()


# --------------------------------------------------------------------------- #
# Fetching
# --------------------------------------------------------------------------- #
class DrawNotFound(Exception):
    pass


def _fetch_with_urllib(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    contexts = [None]
    try:  # use certifi's CA bundle if it's installed
        import certifi
        contexts.insert(0, ssl.create_default_context(cafile=certifi.where()))
    except ImportError:
        pass
    last_err = None
    for ctx in contexts:
        try:
            with urllib.request.urlopen(req, timeout=20, context=ctx) as resp:
                return resp.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            if e.code in (400, 404):
                raise DrawNotFound(url) from e
            raise
        except urllib.error.URLError as e:
            last_err = e
            if not isinstance(e.reason, ssl.SSLError):
                raise
    raise last_err


def _fetch_with_curl(url):
    result = subprocess.run(
        ["curl", "-sS", "-L", "-A", USER_AGENT, "-w", "\n%{http_code}", url],
        capture_output=True, text=True, timeout=30, check=True,
    ).stdout
    body, _, code = result.rpartition("\n")
    if code in ("400", "404"):
        raise DrawNotFound(url)
    if code != "200":
        raise RuntimeError(f"HTTP {code} from {url}")
    return body


def fetch_json(url):
    """Fetch JSON. Falls back to curl when Python lacks SSL root certificates
    (common with python.org installs on macOS)."""
    try:
        text = _fetch_with_urllib(url)
    except urllib.error.URLError as e:
        if isinstance(e.reason, ssl.SSLError) and shutil.which("curl"):
            text = _fetch_with_curl(url)
        else:
            raise
    if not text.strip():
        raise DrawNotFound(url)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        raise SystemExit(
            f"Unexpected (non-JSON) response from {url}\n"
            "PlayNow may have moved its draw service again; check API_URL in this script.\n"
            f"Response starts with: {text.strip()[:120]!r}")


def get_draw(date=None):
    """Return the draw for `date`, or the most recent draw if date is None."""
    if date:
        return fetch_json(API_URL.format(date=date.isoformat()))

    day = dt.date.today()
    for _ in range(15):
        if day.weekday() in DRAW_WEEKDAYS:
            try:
                data = fetch_json(API_URL.format(date=day.isoformat()))
                if data.get("drawNbrs"):
                    return data
            except DrawNotFound:
                pass  # today's draw not published yet
        day -= dt.timedelta(days=1)
    raise SystemExit("Could not find a recent LOTTO MAX draw.")


# --------------------------------------------------------------------------- #
# Parsing / formatting helpers
# --------------------------------------------------------------------------- #
def parse_numbers(text, count, lo, hi, allow_duplicates):
    """Parse numbers separated by commas or dashes."""
    parts = [x for x in re.split(r"[,\-\s]+", text.strip()) if x]
    try:
        nums = [int(x) for x in parts]
    except ValueError:
        raise ValueError(f"'{text}' must be whole numbers separated by commas or dashes")
    if len(nums) != count:
        raise ValueError(f"expected {count} numbers, got {len(nums)}")
    bad = [n for n in nums if not lo <= n <= hi]
    if bad:
        raise ValueError(f"numbers must be between {lo} and {hi}: {bad}")
    if not allow_duplicates and len(set(nums)) != len(nums):
        raise ValueError("numbers must not repeat")
    return nums


def parse_numbers_file(path):
    """Return (main_lines, extra_lines, errors). Lines are lists of numbers."""
    sections = {"main": [], "extra": []}
    errors = []
    current = None
    with open(path, encoding="utf-8") as f:
        for no, raw in enumerate(f, 1):
            line = raw.strip()
            if not line:
                continue
            low = line.lower()
            if re.search(r"[a-z]", low):  # section header, e.g. "1) LottoMax"
                if "extra" in low:
                    current = "extra"
                elif "lotto" in low or "max" in low:
                    current = "main"
                else:
                    errors.append(f"line {no}: unknown section '{line}'")
                    current = None
                continue
            if current is None:
                errors.append(f"line {no}: numbers outside a section: '{line}'")
                continue
            try:
                if current == "main":
                    nums = parse_numbers(line, MAIN_COUNT, MAIN_MIN, MAIN_MAX, False)
                else:
                    nums = parse_numbers(line, EXTRA_COUNT, EXTRA_MIN, EXTRA_MAX, True)
            except ValueError as e:
                name = "LottoMax" if current == "main" else "Extra"
                errors.append(f"line {no} ({name}) '{line}': {e}")
                continue
            sections[current].append(nums)
    return sections["main"], sections["extra"], errors


def fmt(nums, highlight=(), bonus=None):
    """Matches in [NN], matched bonus in (NN), others plain."""
    hl = set(highlight)
    cells = []
    for n in nums:
        if n in hl:
            cells.append(f"[{n:02d}]")
        elif bonus is not None and n == bonus:
            cells.append(f"({n:02d})")
        else:
            cells.append(f" {n:02d} ")
    return " ".join(cells)


def money(x):
    return f"${x:,.2f}" if x else "-"


def split_bonus_draws(draw):
    """bonusDraws holds MAXMILLIONS first, then MAXPLUS. The count of each is
    the highest seqNbr of its prize division in gameBreakdown."""
    breakdown = draw.get("gameBreakdown") or []
    mm_count = max((g["seqNbr"] for g in breakdown if g["prizeDiv"] == DIV_MAXMILLIONS), default=0)
    sets = draw.get("bonusDraws") or []
    return sets[:mm_count], sets[mm_count:]


def prize_for(breakdown, desc):
    for g in breakdown:
        if g.get("desc") == desc or g.get("abbrev") == desc:
            return g.get("prizeAmount", 0)
    return 0


# --------------------------------------------------------------------------- #
# Matching logic
# --------------------------------------------------------------------------- #
MAIN_PRIZES = {  # (matches, bonus matched) -> breakdown description
    (7, False): "7/7", (6, True): "6/7+Bonus", (6, False): "6/7",
    (5, True): "5/7+Bonus", (5, False): "5/7", (4, True): "4/7+Bonus",
    (4, False): "4/7", (3, True): "3/7+Bonus", (3, False): "3/7",
}


def main_result(draw, mine):
    """Return (hits, has_bonus, category, amount) for the main draw."""
    mine_set = set(mine)
    hits = mine_set & set(draw["drawNbrs"])
    bonus = draw.get("bonusNbr")
    has_bonus = bonus in mine_set
    category = MAIN_PRIZES.get((len(hits), has_bonus and 3 <= len(hits) <= 6))
    amount = prize_for(draw.get("gameBreakdown") or [], category) if category else 0
    return hits, has_bonus, category, amount


def bonus_results(draw, mine):
    """For MAXMILLIONS and MAXPLUS, return a list of
    (name, sets, best_index, best_hits, winners{index: amount}, hits_per_set)."""
    mine_set = set(mine)
    breakdown = draw.get("gameBreakdown") or []
    mm_sets, mp_sets = split_bonus_draws(draw)
    results = []
    for name, sets, div in (("MAXMILLIONS", mm_sets, DIV_MAXMILLIONS),
                            ("MAXPLUS", mp_sets, DIV_MAXPLUS)):
        prizes = {g["seqNbr"]: g["prizeAmount"] for g in breakdown if g["prizeDiv"] == div}
        best_i, best_hits, winners, per_set = 0, set(), {}, []
        for i, s in enumerate(sets, 1):
            h = mine_set & set(s)
            per_set.append(h)
            if len(h) > len(best_hits):
                best_i, best_hits = i, h
            if len(h) == 7:
                winners[i] = prizes.get(i, 0)
        results.append((name, sets, best_i, best_hits, winners, per_set))
    return results


def extra_result(draw, mine):
    """EXTRA numbers match in any order (PlayNow lists them sorted). Confirmed
    against a real ticket: one number matching in a different position paid $1."""
    hits = set(mine) & set(draw.get("extraNbrs") or [])
    n = len(hits)
    amount = prize_for(draw.get("extraBreakdown") or [], f"{n}/4") if n else 0
    return hits, amount


# --------------------------------------------------------------------------- #
# Option 1 / 2: single selection from the command line (detailed view)
# --------------------------------------------------------------------------- #
def check_main(draw, mine, verbose=False):
    winning, bonus = draw["drawNbrs"], draw.get("bonusNbr")
    hits, has_bonus, category, amount = main_result(draw, mine)

    out("\nMAIN DRAW")
    out(f"  Winning numbers : {fmt(winning, hits)}   Bonus: {bonus:02d}")
    out(f"  Your numbers    : {fmt(sorted(mine), hits, bonus if has_bonus else None)}")
    out(f"  Matched         : {len(hits)}/7" + (" + Bonus" if has_bonus else ""))
    if category:
        free = " (Free Play)" if category == "3/7" else ""
        out(f"  >>> WINNER: {category} - prize {money(amount)}{free}")
    else:
        out("  No prize.")

    won = category is not None
    for name, sets, best_i, best_hits, winners, per_set in bonus_results(draw, mine):
        out(f"\n{name} ({len(sets)} draws)")
        if not sets:
            out("  No draws for this date.")
            continue
        for i, (s, h) in enumerate(zip(sets, per_set), 1):
            mark = ""
            if i in winners:
                mark = f"  <<< WINNER! prize {money(winners[i])} (win or share)"
            elif len(h) >= 5:
                mark = f"  ({len(h)}/7 - close, but only 7/7 wins)"
            if verbose or mark:
                out(f"  {i:3d}. {fmt(s, h)}{mark}")
        out(f"  Best match: {len(best_hits)}/7" + ("" if winners else " - no prize"))
        won = won or bool(winners)
    return won


def check_extra(draw, mine):
    winning = draw.get("extraNbrs") or []
    if not winning:
        out("\nNo EXTRA numbers for this draw.")
        return False
    hits, amount = extra_result(draw, mine)
    n = len(hits)
    out("\nEXTRA")
    out(f"  Winning EXTRA : {fmt(winning, hits)}")
    out(f"  Your EXTRA    : {fmt(mine, hits)}")
    out(f"  Matched       : {n}/4")
    if n:
        out(f"  >>> WINNER: {n}/4 - prize {money(amount)}")
        return True
    out("  No prize.")
    return False


# --------------------------------------------------------------------------- #
# Option 3: every selection from a numbers file
# --------------------------------------------------------------------------- #
def check_file(draw, path):
    main_lines, extra_lines, errors = parse_numbers_file(path)
    out(f"Numbers file: {os.path.abspath(path)}")
    out("Legend: [NN] = number matches   (NN) = bonus number matches")
    for e in errors:
        out(f"WARNING - skipped {e}")
    return check_lines(draw, main_lines, extra_lines)


def check_lines(draw, main_lines, extra_lines, main_labels=None, extra_labels=None):
    """Text report for a list of 7-number lines and 4-number EXTRA lines."""
    main_labels = main_labels or [""] * len(main_lines)
    extra_labels = extra_labels or [""] * len(extra_lines)
    won = False
    winning, bonus = draw["drawNbrs"], draw.get("bonusNbr")
    mm_sets, mp_sets = split_bonus_draws(draw)

    # ---- 1) LottoMax ---------------------------------------------------------
    out("\n" + "=" * 78)
    out("1) LOTTOMAX")
    out("=" * 78)
    out(f"Winning numbers : {fmt(winning)}   Bonus: {bonus:02d}")
    out(f"MAXMILLIONS     : {len(mm_sets)} draws      MAXPLUS: {len(mp_sets)} draws")
    if not main_lines:
        out("\n(no LottoMax numbers)")
    for k, (mine, label) in enumerate(zip(main_lines, main_labels), 1):
        hits, has_bonus, category, amount = main_result(draw, mine)
        tag = f"   ({label})" if label else ""
        out(f"\n#{k}  {fmt(mine, hits, bonus if has_bonus else None)}{tag}")
        result = f"{len(hits)}/7" + (" + Bonus" if has_bonus else "")
        if category:
            free = " (Free Play)" if category == "3/7" else ""
            out(f"    Main draw   : {result:<12} >>> WINNER {category} - {money(amount)}{free}")
            won = True
        else:
            out(f"    Main draw   : {result:<12} no prize")

        for name, sets, best_i, best_hits, winners, _ in bonus_results(draw, mine):
            label = f"{name:<11}"
            if not sets:
                out(f"    {label} : no draws")
            elif winners:
                won = True
                for i, amt in winners.items():
                    out(f"    {label} : 7/7 on set {i:3d}  >>> WINNER {money(amt)} (win or share)")
            elif not best_hits:
                out(f"    {label} : 0/7 in all {len(sets)} sets  no prize")
            else:
                out(f"    {label} : {len(best_hits)}/7 best (set {best_i:3d}: "
                    f"{fmt(sets[best_i - 1], best_hits)})  no prize")

    # ---- 2) Extra ------------------------------------------------------------
    out("\n" + "=" * 78)
    out("2) EXTRA")
    out("=" * 78)
    extra_win = draw.get("extraNbrs") or []
    if not extra_win:
        out("No EXTRA numbers for this draw.")
    else:
        out(f"Winning EXTRA   : {fmt(extra_win)}")
        if not extra_lines:
            out("\n(no Extra numbers)")
        for k, (mine, label) in enumerate(zip(extra_lines, extra_labels), 1):
            hits, amount = extra_result(draw, mine)
            n = len(hits)
            status = f">>> WINNER {n}/4 - {money(amount)}" if n else "no prize"
            tag = f"   ({label})" if label else ""
            out(f"\n#{k}  {fmt(mine, hits)}    {n}/4  {status}{tag}")
            won = won or n > 0
    return won


# --------------------------------------------------------------------------- #
# Structured results (used for the HTML page)
# --------------------------------------------------------------------------- #
def build_results(draw, main_lines, extra_lines, errors=(), source_file=None,
                  show_main=True, show_extra=True, main_labels=None, extra_labels=None,
                  notes=()):
    mm_sets, mp_sets = split_bonus_draws(draw)
    main_labels = main_labels or [""] * len(main_lines)
    extra_labels = extra_labels or [""] * len(extra_lines)
    main = []
    for mine, label in zip(main_lines, main_labels):
        hits, has_bonus, category, amount = main_result(draw, mine)
        bonus = [{"name": name, "sets": sets, "best_index": best_i, "best_hits": best_hits,
                  "winners": winners}
                 for name, sets, best_i, best_hits, winners, _ in bonus_results(draw, mine)]
        main.append({"numbers": mine, "hits": hits, "has_bonus": has_bonus,
                     "category": category, "amount": amount, "bonus": bonus,
                     "label": label,
                     "total": (amount or 0) + sum(sum(b["winners"].values()) for b in bonus)})
    extra = []
    for mine, label in zip(extra_lines, extra_labels):
        hits, amount = extra_result(draw, mine)
        extra.append({"numbers": mine, "hits": hits, "amount": amount, "label": label,
                      "total": amount or 0})
    return {
        "draw_no": draw.get("drawNbr"), "draw_date": draw.get("drawDate", ""),
        "winning": draw["drawNbrs"], "bonus": draw.get("bonusNbr"),
        "extra_winning": draw.get("extraNbrs") or [],
        "mm_sets": mm_sets, "mp_sets": mp_sets,
        "main": main, "extra": extra, "errors": list(errors),
        "source_file": os.path.abspath(source_file) if source_file else None,
        "checked_at": f"{dt.datetime.now():%Y-%m-%d %H:%M}",
        "show_main": show_main, "show_extra": show_extra, "notes": list(notes),
    }


# --------------------------------------------------------------------------- #
# Option 4: ticket screenshots
# --------------------------------------------------------------------------- #
def check_images(folder, date_override):
    """OCR the LottoMax-NN.jpeg images, check each against its own draw.
    Returns (won, list_of_results, tickets_overview)."""
    paths = ticket_ocr.find_ticket_images(folder)
    if not paths:
        sys.exit(f"No LottoMax-NN.jpeg images found in {os.path.abspath(folder)}")
    try:
        tickets = ticket_ocr.read_tickets(paths)
    except ticket_ocr.OCRError as e:
        sys.exit(str(e))
    out(f"Ticket images: {', '.join(t['name'] for t in tickets)}")
    out("Legend: [NN] = number matches   (NN) = bonus number matches")

    latest = None
    groups = {}  # draw date -> {"draw": ..., "tickets": [...]}
    for t in tickets:
        t["notes"] = list(t["errors"])
        # validate OCR rows
        t["main"], t["extra"] = [], []
        for row in t["main_rows"]:
            try:
                t["main"].append(parse_numbers(",".join(map(str, row)), MAIN_COUNT, MAIN_MIN, MAIN_MAX, False))
            except ValueError as e:
                t["notes"].append(f"skipped LottoMax row {row}: {e}")
        for row in t["extra_rows"]:
            try:
                t["extra"].append(parse_numbers(",".join(map(str, row)), EXTRA_COUNT, EXTRA_MIN, EXTRA_MAX, True))
            except ValueError as e:
                t["notes"].append(f"skipped Extra row {row}: {e}")

        if date_override:
            date, t["date_source"] = date_override, "--date"
        elif t["draw_date"]:
            date, t["date_source"] = t["draw_date"], "ticket"
        else:
            if latest is None:
                latest = get_draw()
            date = dt.datetime.strptime(latest["drawDate"], "%b %d, %Y").date()
            t["date_source"] = "latest"
            t["notes"].append("no draw date on the image - checked against the latest draw "
                              f"({date:%b %d, %Y}); use --date to choose another draw")
        groups.setdefault(date, []).append(t)

    won, all_results, overview = False, [], []
    for date in sorted(groups):
        try:
            draw = get_draw(date)
        except DrawNotFound:
            for t in groups[date]:
                t["notes"].append(f"no draw found for {date}")
                overview.append(_ticket_row(t, date, None))
                out(f"\nWARNING - {t['name']}: no LOTTO MAX draw found for {date}")
            continue
        main_lines, extra_lines, main_labels, extra_labels, notes = [], [], [], [], []
        for t in groups[date]:
            short = os.path.splitext(t["name"])[0]
            for i, nums in enumerate(t["main"], 1):
                main_lines.append(nums)
                main_labels.append(f"{short} · line {i}")
            for nums in t["extra"]:
                extra_lines.append(nums)
                extra_labels.append(short)
            notes += [f"{t['name']}: {n}" for n in t["notes"]]

        out("\n" + "#" * 78)
        out(f"LOTTO MAX draw #{draw.get('drawNbr')} - {draw.get('drawDate')}   "
            f"[{', '.join(t['name'] for t in groups[date])}]")
        out("#" * 78)
        for n in notes:
            out(f"NOTE - {n}")
        won = check_lines(draw, main_lines, extra_lines, main_labels, extra_labels) or won
        r = build_results(draw, main_lines, extra_lines, main_labels=main_labels,
                          extra_labels=extra_labels, notes=notes)
        all_results.append(r)
        for t in groups[date]:
            short = os.path.splitext(t["name"])[0]
            total = sum(l["total"] for l in r["main"] + r["extra"]
                        if l["label"].split(" · ")[0] == short)
            overview.append(_ticket_row(t, date, total))

    out("\nTICKETS")
    for row in overview:
        app = money(row["app_won"]) if row["app_won"] is not None else "-"
        ours = f"${row['total']:,.2f}" if row["total"] is not None else "?"
        flag = "  <-- differs from the app" if row["mismatch"] else ""
        out(f"  {row['name']:<18} draw {row['draw']}  lines {row['lines']}  extra {row['extras']}  "
            f"app says {app:<8} we found {ours}{flag}")
    overview.sort(key=lambda r: r["name"])
    return won, all_results, overview


def _ticket_row(t, date, total):
    app = t["app_won"]
    mismatch = total is not None and app is not None and abs(app - total) > 0.005
    return {"name": t["name"], "draw": f"{date:%b %d, %Y}", "date_source": t["date_source"],
            "lines": len(t["main"]), "extras": len(t["extra"]), "wager_id": t["wager_id"],
            "app_won": app, "total": total, "mismatch": mismatch}


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main():
    p = argparse.ArgumentParser(
        description="Check LOTTO MAX numbers against PlayNow results.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Modes:\n"
               "  --mode main  : 7 numbers (1-52), checked against the winning numbers,\n"
               "                 all MAXMILLIONS and all MAXPLUS draws\n"
               "  --mode extra : 4 numbers (1-99), checked against the EXTRA numbers\n"
               "  --file [F]   : check every line of a numbers file (LottoMax and Extra\n"
               f"                 sections, numbers separated by '-'; default {DEFAULT_FILE})\n"
               f"                 and save an HTML results page (default {DEFAULT_RESULTS})\n"
               "  --images [DIR]: read ticket screenshots LottoMax-01.jpeg, LottoMax-02.jpeg...\n"
               "                 with OCR (RapidOCR), check each against its draw date and save\n"
               f"                 an HTML page (default {DEFAULT_TICKET_RESULTS})\n"
               "\n--output ending in .html writes the HTML page, anything else a text report.",
    )
    p.add_argument("-m", "--mode", choices=["main", "extra", "1", "2"],
                   help="main (or 1) = 7 numbers; extra (or 2) = 4 EXTRA numbers")
    p.add_argument("-n", "--numbers",
                   help="numbers separated by commas or dashes, e.g. 3,11,19,24,32,40,47")
    p.add_argument("-f", "--file", nargs="?", const=DEFAULT_FILE,
                   help=f"read numbers from a file (default: {DEFAULT_FILE})")
    p.add_argument("-i", "--images", nargs="?", const=".", metavar="DIR",
                   help="read LottoMax-NN.jpeg ticket screenshots from DIR (default: current folder)")
    p.add_argument("-o", "--output",
                   help=f"results file: .html = HTML page, other = text (with --file "
                        f"defaults to {DEFAULT_RESULTS} next to the numbers file)")
    p.add_argument("--open", action="store_true",
                   help="open the HTML results page in your browser when done")
    p.add_argument("-d", "--date", type=dt.date.fromisoformat,
                   help="draw date YYYY-MM-DD (default: most recent draw)")
    p.add_argument("-v", "--verbose", action="store_true",
                   help="(main mode) list every MAXMILLIONS/MAXPLUS set")
    args = p.parse_args()

    mode = nums = None
    if args.images:
        if args.file or args.mode or args.numbers:
            p.error("use --images on its own (not with --file/--mode/--numbers)")
        if not os.path.isdir(args.images):
            p.error(f"folder not found: {args.images}")
        out(f"Checked on {dt.datetime.now():%Y-%m-%d %H:%M}")
        won, results, overview = check_images(args.images, args.date)
        out("\n" + ("*** You have a winning selection! Verify your ticket with BCLC. ***"
                    if won else "Sorry, no winning matches this time."))
        output = args.output or os.path.join(os.path.abspath(args.images), DEFAULT_TICKET_RESULTS)
        if output.lower().endswith((".html", ".htm")):
            with open(output, "w", encoding="utf-8") as f:
                f.write(html_report.render(results, tickets=overview))
        else:
            out.save(output)
        _finish(output, args.open)
        return 0 if won else 1

    if args.file:
        if args.mode or args.numbers:
            p.error("use either --file or --mode/--numbers, not both")
        if not os.path.isfile(args.file):
            p.error(f"numbers file not found: {args.file}")
        output = args.output or os.path.join(
            os.path.dirname(os.path.abspath(args.file)), DEFAULT_RESULTS)
    else:
        if not (args.mode and args.numbers):
            p.error("give --mode and --numbers, or use --file")
        output = args.output
        mode = {"1": "main", "2": "extra"}.get(args.mode, args.mode)
        try:
            if mode == "main":
                nums = parse_numbers(args.numbers, MAIN_COUNT, MAIN_MIN, MAIN_MAX, False)
            else:
                nums = parse_numbers(args.numbers, EXTRA_COUNT, EXTRA_MIN, EXTRA_MAX, True)
        except ValueError as e:
            p.error(str(e))

    try:
        draw = get_draw(args.date)
    except DrawNotFound:
        sys.exit(f"No LOTTO MAX draw found for {args.date} (draws are Tuesday and Friday).")

    out(f"LOTTO MAX draw #{draw.get('drawNbr')} - {draw.get('drawDate')}")
    out(f"Checked on {dt.datetime.now():%Y-%m-%d %H:%M}")
    if args.file:
        main_lines, extra_lines, errors = parse_numbers_file(args.file)
        won = check_file(draw, args.file)
    elif mode == "main":
        won = check_main(draw, nums, args.verbose)
    else:
        won = check_extra(draw, nums)

    out("\n" + ("*** You have a winning selection! Verify your ticket with BCLC. ***"
                if won else "Sorry, no winning matches this time."))

    if output:
        path = os.path.abspath(output)
        if path.lower().endswith((".html", ".htm")):
            if args.file:
                results = build_results(draw, main_lines, extra_lines, errors, args.file)
            else:
                results = build_results(draw, [nums] if mode == "main" else [],
                                        [nums] if mode == "extra" else [],
                                        show_main=mode == "main", show_extra=mode == "extra")
            with open(path, "w", encoding="utf-8") as f:
                f.write(html_report.render(results))
        else:
            out.save(path)
        _finish(path, args.open)
    return 0 if won else 1


def _finish(path, open_it):
    path = os.path.abspath(path)
    print(f"\nResults saved to: {path}")
    if open_it:
        if path.lower().endswith((".html", ".htm")):
            webbrowser.open("file://" + path)
        else:
            print("(--open only applies to .html results)")


if __name__ == "__main__":
    sys.exit(main())
