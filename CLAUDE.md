# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

A command-line tool that checks LOTTO MAX (Canada) numbers against the official results published by BCLC on PlayNow, and writes a self-contained HTML (or plain-text) results page.

## Commands

```bash
# Only --images needs dependencies (OCR). --mode and --file use only the stdlib (Python 3.8+).
python -m pip install -r requirements.txt   # use a Python that onnxruntime supports (tested with 3.9)

python3 lottomax_check.py --mode main  --numbers 3,11,19,24,32,40,47   # 7 numbers, 1-52
python3 lottomax_check.py --mode extra --numbers 6,71,90,93            # 4 numbers, 1-99
python3 lottomax_check.py --file [lottomax-numbers.txt] [--output x.html|x.txt] [--open]
python3 lottomax_check.py --images [DIR] [--open]                      # OCR LottoMax-NN.jpeg screenshots
python3 lottomax_check.py --file --date 2026-11-24                     # a specific draw
```

The exit code is 0 when anything wins and 1 otherwise. That is intentional, not an error.

There is no linter config and no build step. Every run of the tool calls the live PlayNow API.

## Tests

```bash
python3 -m unittest                                   # all tests, offline, stdlib only
python3 -m unittest tests.test_matching               # one module
UPDATE_GOLDEN=1 python3 -m unittest tests.test_golden # regenerate golden files, then review `git diff tests/golden`
```

- `tests/fixtures/draw.json` is a real API response (draw #1297, Dec 18, 2026). `tests/helpers.fake_fetch_json` serves it for that date and raises `DrawNotFound` for any other date.
- `tests/fixtures/ocr_items.json` is RapidOCR's output for `LottoMax-00-Example.jpeg`, so `parse_ticket` is tested without RapidOCR.
- `tests/test_golden.py` runs `main()` end to end (`--file`, `--mode`, `--images` with stubbed OCR) and compares the `.txt`/`.html` files with `tests/golden/`. Timestamps and the fixtures path are masked. A refactor must leave these files unchanged; regenerate them only for intended output changes.

## Architecture

There are four modules. `lottomax_check.py` is the entry point and imports the other three.

- **`models.py`**: stdlib-only data types and helpers shared by the other modules. `GameSpec` with `MAIN` (7 numbers, 1-52, no repeats) and `EXTRA` (4 numbers, 1-99, repeats allowed), which `parse_numbers(text, spec)` takes. Dataclasses: `MainResult`, `BonusResult`, `ExtraResult`, `MainLine`/`ExtraLine` (with a computed `total`), `DrawResult`, `Ticket` and `TicketSummary` (with a computed `mismatch`). It also holds `money()`, `is_free_play()` and `DATE_FMT`.

- **`lottomax_check.py`**: fetching, parsing, matching and the CLI.
  - Data source: `API_URL` (`playnow.com/bclc-lottery-be/services2/lotto/draw/lmax/<YYYY-MM-DD>`) is the JSON service behind the PlayNow winning-numbers page. If PlayNow moves it, a non-JSON response exits with a hint to update `API_URL`.
  - `fetch_json` uses `urllib` and falls back to `curl` when Python has no SSL root certificates (common with python.org installs on macOS). `certifi` is optional.
  - `get_draw(None)` walks back from today over draw days (`DRAW_WEEKDAYS` = Tuesday and Friday) until it finds a published draw. An empty response raises `DrawNotFound`.
  - Draw JSON fields used: `drawNbrs`, `bonusNbr`, `extraNbrs`, `bonusDraws`, `gameBreakdown`, `extraBreakdown`, `drawNbr`, `drawDate` (format `"%b %d, %Y"`).
  - `bonusDraws` holds the MAXMILLIONS sets first, then the MAXPLUS sets. `split_bonus_draws` divides them using the highest `seqNbr` of prize division 15 (MAXMILLIONS) in `gameBreakdown`. Division 16 is MAXPLUS.
  - Prize amounts are looked up by matching the description strings in `MAIN_PRIZES` (`"6/7+Bonus"` and so on) against `gameBreakdown`. EXTRA matches in any order (`"n/4"` in `extraBreakdown`). This rule was confirmed against a real ticket.
  - `out = Report()` is a global that prints and also records every line, so `.txt` output is the console transcript.
  - `build_results()` produces the `DrawResult` that is the contract with `html_report.render()`.
- **`ticket_ocr.py`**: reads `LottoMax-NN.jpeg` screenshots of the PlayNow app's "My Tickets" screen with RapidOCR. RapidOCR is imported lazily, so the other modes work without it. Parsing is layout-based. It finds anchor labels ("Draw Date", "Your Numbers", "Extra", "Ticket Details", "has won", "Wager ID") and groups number tokens into rows by normalized y position (`ROW_TOLERANCE`). It returns `Ticket` objects with raw rows. `check_images` validates the rows with `parse_numbers` and fills in `Ticket.main`, `.extra`, `.notes` and `.date_source`. The other layout distances (`WON_AMOUNT_MAX_GAP`, `WAGER_ID_ROW_GAP`) are named constants.
- **`html_report.py`**: `render(results, tickets=None)` takes one `DrawResult` or a list of them (one per draw in `--images` mode) and returns a standalone HTML string with inline CSS.

`--images` flow: OCR each ticket, then pick its draw date (`--date`, else the date on the ticket, else the latest draw). Tickets are grouped by draw date and each group is checked against its own draw. Line labels look like `"LottoMax-01 · line 2"`. Per-ticket totals are recovered by splitting the label on `" · "`, then compared with the app's "has won" amount, and differences are flagged.

## Numbers file format

`lottomax-numbers.txt` has a `1) LottoMax` section (7 numbers per line, no repeats) and a `2) Extra` section (4 numbers per line, repeats allowed). Numbers can be separated by `-`, `,` or spaces. Any line that contains a letter is a section header: `extra` selects the Extra section, `lotto` or `max` selects the main one. Bad lines are collected as errors and shown in the report instead of stopping the run. Blank lines are ignored.
