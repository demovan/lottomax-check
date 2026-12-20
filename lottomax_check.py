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
import text_report
import ticket_ocr
from models import (DATE_FMT, EXTRA, MAIN, BonusResult, DrawResult, ExtraLine, ExtraResult,
                    LottoMaxError, MainLine, MainResult, Selection, TicketGroup, TicketSummary)

API_URL = "https://www.playnow.com/bclc-lottery-be/services2/lotto/draw/lmax/{date}"
USER_AGENT = "Mozilla/5.0 (lottomax-check script)"
DRAW_WEEKDAYS = (1, 4)  # Tuesday, Friday
MAX_LOOKBACK_DAYS = 15  # how far back get_draw(None) looks for the latest draw

DIV_MAXMILLIONS = 15
DIV_MAXPLUS = 16

DEFAULT_FILE = "lottomax-numbers.txt"
DEFAULT_RESULTS = "lottomax-results.html"
DEFAULT_TICKET_RESULTS = "lottomax-tickets-results.html"


# --------------------------------------------------------------------------- #
# Errors: all are LottoMaxError, whose message main() shows to the user
# --------------------------------------------------------------------------- #
class DrawNotFound(LottoMaxError):
    """No published draw for the requested date."""


class FetchFailed(LottoMaxError):
    """PlayNow could not be reached, or answered with an unexpected HTTP error."""


class ApiChanged(LottoMaxError):
    """PlayNow answered with something that isn't draw JSON."""


class NoTicketImages(LottoMaxError):
    """--images found no LottoMax-NN.jpeg files."""


# --------------------------------------------------------------------------- #
# Fetching
# --------------------------------------------------------------------------- #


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
        raise FetchFailed(f"Could not fetch {url}: HTTP {code}")
    return body


def fetch_json(url):
    """Fetch JSON. Falls back to curl when Python lacks SSL root certificates
    (common with python.org installs on macOS).
    Raises DrawNotFound (HTTP 400/404 or empty body), FetchFailed or ApiChanged."""
    try:
        try:
            text = _fetch_with_urllib(url)
        except urllib.error.URLError as e:
            if isinstance(e.reason, ssl.SSLError) and shutil.which("curl"):
                text = _fetch_with_curl(url)
            else:
                raise
    except (OSError, subprocess.SubprocessError) as e:  # URLError is an OSError
        raise FetchFailed(f"Could not fetch {url}: {e}") from e
    if not text.strip():
        raise DrawNotFound(url)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        raise ApiChanged(
            f"Unexpected (non-JSON) response from {url}\n"
            "PlayNow may have moved its draw service again; check API_URL in this script.\n"
            f"Response starts with: {text.strip()[:120]!r}") from None


def get_draw(date=None, today=None):
    """Return the draw for `date`, or the most recent draw if date is None.
    Raises DrawNotFound with a message for the user when there is none."""
    if date:
        try:
            data = fetch_json(API_URL.format(date=date.isoformat()))
        except DrawNotFound:
            data = {}
        if not data.get("drawNbrs"):
            raise DrawNotFound(f"No LOTTO MAX draw found for {date} (draws are Tuesday and Friday).")
        return data

    day = today or dt.date.today()
    for _ in range(MAX_LOOKBACK_DAYS):
        if day.weekday() in DRAW_WEEKDAYS:
            try:
                data = fetch_json(API_URL.format(date=day.isoformat()))
                if data.get("drawNbrs"):
                    return data
            except DrawNotFound:
                pass  # today's draw not published yet
        day -= dt.timedelta(days=1)
    raise DrawNotFound("Could not find a recent LOTTO MAX draw.")


# --------------------------------------------------------------------------- #
# Parsing / formatting helpers
# --------------------------------------------------------------------------- #
def parse_numbers(text, spec):
    """Parse numbers separated by commas, dashes or spaces, checked against a GameSpec."""
    parts = [x for x in re.split(r"[,\-\s]+", text.strip()) if x]
    try:
        nums = [int(x) for x in parts]
    except ValueError:
        raise ValueError(f"'{text}' must be whole numbers separated by commas or dashes")
    if len(nums) != spec.count:
        raise ValueError(f"expected {spec.count} numbers, got {len(nums)}")
    bad = [n for n in nums if not spec.lo <= n <= spec.hi]
    if bad:
        raise ValueError(f"numbers must be between {spec.lo} and {spec.hi}: {bad}")
    if not spec.allow_duplicates and len(set(nums)) != len(nums):
        raise ValueError("numbers must not repeat")
    return nums


def parse_numbers_file(path):
    """Return (main_lines, extra_lines, errors). Lines are lists of numbers."""
    sections = {MAIN: [], EXTRA: []}
    errors = []
    current = None  # the GameSpec of the section being read
    with open(path, encoding="utf-8") as f:
        for no, raw in enumerate(f, 1):
            line = raw.strip()
            if not line:
                continue
            low = line.lower()
            if re.search(r"[a-z]", low):  # section header, e.g. "1) LottoMax"
                if "extra" in low:
                    current = EXTRA
                elif "lotto" in low or "max" in low:
                    current = MAIN
                else:
                    errors.append(f"line {no}: unknown section '{line}'")
                    current = None
                continue
            if current is None:
                errors.append(f"line {no}: numbers outside a section: '{line}'")
                continue
            try:
                nums = parse_numbers(line, current)
            except ValueError as e:
                errors.append(f"line {no} ({current.name}) '{line}': {e}")
                continue
            sections[current].append(nums)
    return sections[MAIN], sections[EXTRA], errors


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
    """Check one line against the main draw."""
    mine_set = set(mine)
    hits = mine_set & set(draw["drawNbrs"])
    bonus = draw.get("bonusNbr")
    has_bonus = bonus in mine_set
    category = MAIN_PRIZES.get((len(hits), has_bonus and 3 <= len(hits) <= 6))
    amount = prize_for(draw.get("gameBreakdown") or [], category) if category else 0
    return MainResult(hits, has_bonus, category, amount)


def bonus_results(draw, mine):
    """Check one line against every MAXMILLIONS and MAXPLUS set: [BonusResult, BonusResult]."""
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
        results.append(BonusResult(name, sets, best_i, best_hits, winners, per_set))
    return results


def extra_result(draw, mine):
    """EXTRA numbers match in any order (PlayNow lists them sorted). Confirmed
    against a real ticket: one number matching in a different position paid $1."""
    hits = set(mine) & set(draw.get("extraNbrs") or [])
    n = len(hits)
    amount = prize_for(draw.get("extraBreakdown") or [], f"{n}/4") if n else 0
    return ExtraResult(hits, amount)


# --------------------------------------------------------------------------- #
# Results: all matching happens here; text_report and html_report only format
# --------------------------------------------------------------------------- #
def build_results(draw, main, extra, errors=(), source_file=None,
                  show_main=True, show_extra=True, notes=()):
    """Check Selections against one draw. `main` holds 7-number lines, `extra` 4-number lines."""
    mm_sets, mp_sets = split_bonus_draws(draw)
    main_lines = [MainLine(s.numbers, s.label, main_result(draw, s.numbers),
                           bonus_results(draw, s.numbers), s.ticket) for s in main]
    extra_lines = [ExtraLine(s.numbers, s.label, extra_result(draw, s.numbers), s.ticket)
                   for s in extra]
    return DrawResult(
        draw_no=draw.get("drawNbr"), draw_date=draw.get("drawDate", ""),
        winning=draw["drawNbrs"], bonus=draw.get("bonusNbr"),
        extra_winning=draw.get("extraNbrs") or [],
        mm_sets=mm_sets, mp_sets=mp_sets, main=main_lines, extra=extra_lines,
        checked_at=now_text(),
        errors=list(errors), notes=list(notes),
        source_file=os.path.abspath(source_file) if source_file else None,
        show_main=show_main, show_extra=show_extra,
    )


def now_text():
    return f"{dt.datetime.now():%Y-%m-%d %H:%M}"


# --------------------------------------------------------------------------- #
# --images: ticket screenshots
# --------------------------------------------------------------------------- #
def check_images(paths, date_override):
    """OCR the ticket images and check each ticket against its own draw.
    Returns (tickets in image order, TicketGroups in draw-date order)."""
    tickets = ticket_ocr.read_tickets(paths)

    latest = None
    by_date = {}
    for t in tickets:
        t.notes = list(t.errors)
        # validate OCR rows
        for rows, valid, spec in ((t.main_rows, t.main, MAIN), (t.extra_rows, t.extra, EXTRA)):
            for row in rows:
                try:
                    valid.append(parse_numbers(",".join(map(str, row)), spec))
                except ValueError as e:
                    t.notes.append(f"skipped {spec.name} row {row}: {e}")

        if date_override:
            date, t.date_source = date_override, "--date"
        elif t.draw_date:
            date, t.date_source = t.draw_date, "ticket"
        else:
            if latest is None:
                latest = get_draw()
            date = dt.datetime.strptime(latest["drawDate"], DATE_FMT).date()
            t.date_source = "latest"
            t.notes.append("no draw date on the image - checked against the latest draw "
                           f"({date.strftime(DATE_FMT)}); use --date to choose another draw")
        by_date.setdefault(date, []).append(t)

    groups = []
    for date in sorted(by_date):
        group = by_date[date]
        try:
            draw = get_draw(date)
        except DrawNotFound:
            for t in group:
                t.notes.append(f"no draw found for {date}")
            groups.append(TicketGroup(date, group, None))
            continue
        main, extra, notes = [], [], []
        for t in group:
            short = os.path.splitext(t.name)[0]
            main += [Selection(nums, f"{short} · line {i}", t.name) for i, nums in enumerate(t.main, 1)]
            extra += [Selection(nums, short, t.name) for nums in t.extra]
            notes += [f"{t.name}: {n}" for n in t.notes]
        groups.append(TicketGroup(date, group, build_results(draw, main, extra, notes=notes)))
    return tickets, groups


def summarize_tickets(groups):
    """One TicketSummary per ticket, in draw-date order. The total is what we found for
    the ticket's lines (None when its draw could not be checked)."""
    rows = []
    for g in groups:
        for t in g.tickets:
            total = None
            if g.result is not None:
                total = sum(line.total for line in g.result.main + g.result.extra
                            if line.ticket == t.name)
            rows.append(TicketSummary(
                name=t.name, draw=g.date.strftime(DATE_FMT), date_source=t.date_source,
                lines=len(t.main), extras=len(t.extra), wager_id=t.wager_id,
                app_won=t.app_won, total=total))
    return rows


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_parser():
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
    return p


def main(argv=None):
    """Exit code: 0 when anything wins, 1 otherwise (also on errors)."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.images:
            if args.file or args.mode or args.numbers:
                parser.error("use --images on its own (not with --file/--mode/--numbers)")
            if not os.path.isdir(args.images):
                parser.error(f"folder not found: {args.images}")
            won = run_images(args)
        elif args.file:
            if args.mode or args.numbers:
                parser.error("use either --file or --mode/--numbers, not both")
            if not os.path.isfile(args.file):
                parser.error(f"numbers file not found: {args.file}")
            won = run_file(args)
        else:
            if not (args.mode and args.numbers):
                parser.error("give --mode and --numbers, or use --file")
            spec = MAIN if args.mode in ("main", "1") else EXTRA
            try:
                numbers = parse_numbers(args.numbers, spec)
            except ValueError as e:
                parser.error(str(e))
            won = run_single(args, spec, numbers)
    except LottoMaxError as e:
        sys.exit(str(e))
    return 0 if won else 1


def run_single(args, spec, numbers):
    """--mode main / --mode extra. Returns True when the selection wins."""
    selection = [Selection(numbers)]
    is_main = spec is MAIN
    results = build_results(get_draw(args.date), selection if is_main else [],
                            [] if is_main else selection,
                            show_main=is_main, show_extra=not is_main)
    text = text_report.render_single(results, detail=args.verbose)
    print(text)
    if args.output:
        write_output(args.output, text, lambda: html_report.render(results), args.open)
    return results.won


def run_file(args):
    """--file. Returns True when any line wins."""
    draw = get_draw(args.date)
    main_lines, extra_lines, errors = parse_numbers_file(args.file)
    results = build_results(draw, [Selection(n) for n in main_lines],
                            [Selection(n) for n in extra_lines], errors, args.file)
    text = text_report.render_file(results)
    print(text)
    output = args.output or os.path.join(os.path.dirname(os.path.abspath(args.file)),
                                         DEFAULT_RESULTS)
    write_output(output, text, lambda: html_report.render(results), args.open)
    return results.won


def run_images(args):
    """--images. Returns True when any ticket line wins."""
    paths = ticket_ocr.find_ticket_images(args.images)
    if not paths:
        raise NoTicketImages(f"No LottoMax-NN.jpeg images found in {os.path.abspath(args.images)}")
    checked_at = now_text()
    print(f"Reading {len(paths)} ticket image{'s' if len(paths) != 1 else ''}...")
    tickets, groups = check_images(paths, args.date)
    summaries = summarize_tickets(groups)
    text = text_report.render_tickets(tickets, groups, summaries, checked_at)
    print(text)
    results = [g.result for g in groups if g.result is not None]
    output = args.output or os.path.join(os.path.abspath(args.images), DEFAULT_TICKET_RESULTS)
    write_output(output, text, lambda: html_report.render(
        results, tickets=sorted(summaries, key=lambda s: s.name)), args.open)
    return any(r.won for r in results)


def is_html(path):
    return path.lower().endswith((".html", ".htm"))


def write_output(path, text, render_html, open_it=False):
    """Save the HTML page (render_html()) for .html/.htm paths, else the text report."""
    path = os.path.abspath(path)
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_html() if is_html(path) else text.rstrip() + "\n")
    print(f"\nResults saved to: {path}")
    if open_it:
        if is_html(path):
            webbrowser.open("file://" + path)
        else:
            print("(--open only applies to .html results)")


if __name__ == "__main__":
    sys.exit(main())
