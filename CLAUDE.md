# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

A command-line tool that checks LOTTO MAX (Canada) numbers against the official results published by BCLC on PlayNow, and writes a self-contained HTML (or plain-text) results page.

## Commands

```bash
# Only --images and the web version need dependencies (OCR, Flask). --mode and --file use only the stdlib (Python 3.8+).
python -m pip install -r requirements.txt   # use a Python that onnxruntime supports (tested with 3.9)

python3 lottomax_check.py --mode main  --numbers 3,11,19,24,32,40,47   # 7 numbers, 1-52
python3 lottomax_check.py --mode extra --numbers 6,71,90,93            # 4 numbers, 1-99
python3 lottomax_check.py --file [lottomax-numbers.txt] [--output x.html|x.txt] [--open]
python3 lottomax_check.py --images [DIR] [--open]                      # OCR LottoMax-NN.jpeg screenshots
python3 lottomax_check.py --file --date 2026-11-24                     # a specific draw
python lottomax_web.py [--lan] [--port 8000] [--no-browser]               # web version (OCR venv)
```

Exit codes (`EXIT_WIN`, `EXIT_NO_WIN`, `EXIT_ERROR`): 0 when anything wins, 1 when nothing wins (intentional, not an error), 2 for usage errors (argparse), 3 when the check could not run (no draw, network down, API moved, no images, OCR missing), with a one-line message on stderr.

There is no linter config and no build step. Every run of the tool calls the live PlayNow API.

## Tests

```bash
python3 -m unittest                                   # all tests, offline, stdlib only
python3 -m unittest tests.test_matching               # one module
UPDATE_GOLDEN=1 python3 -m unittest tests.test_golden # regenerate golden files, then review `git diff tests/golden`
```

- `tests/fixtures/draw.json` is a real API response (draw #1297, Dec 18, 2026). `tests/helpers.fake_fetch_json` serves it for that date and raises `DrawNotFound` for any other date.
- `tests/fixtures/ocr_items.json` is RapidOCR's output for `LottoMax-00-Example.jpeg`, so `parse_ticket` is tested without RapidOCR.
- `tests/test_errors.py` covers fetch failures (urllib and the curl fallback), `get_draw` edge cases and that `main()` turns each `LottoMaxError` into a message.
- `tests/test_reports.py` covers formatting rules the golden fixtures don't reach: unknown vs zero money, prizes missing from the draw data, ticket order, and the HTML empty-section wording.
- `tests/test_web.py` uses Flask's test client with the same stubs (fixture draw, fake OCR); it is skipped when Flask or Pillow isn't installed, so run it with the OCR venv: `~/.venvs/lottomax/bin/python -m unittest`.
- `tests/test_golden.py` runs `main()` end to end (`--file`, `--mode`, `--images` with stubbed OCR) and compares the `.txt`/`.html` files with `tests/golden/`. Timestamps and the fixtures path are masked. A refactor must leave these files unchanged; regenerate them only for intended output changes.

## Architecture

There are five core modules. `lottomax_check.py` is the CLI entry point and imports the other four. `lottomax_web.py` is a second entry point (the web version) built on top of them. Matching happens only in `lottomax_check.build_results()`; the two report modules only format its `DrawResult`.

- **`models.py`**: stdlib-only data types and helpers shared by the other modules. `GameSpec` with `MAIN` (7 numbers, 1-52, no repeats) and `EXTRA` (4 numbers, 1-99, repeats allowed), which `parse_numbers(text, spec)` takes. Dataclasses: `Selection` (a line to check, with its `label` and `ticket`), `MainResult`, `BonusResult`, `ExtraResult`, `MainLine`/`ExtraLine` (with a computed `total`), `DrawResult` (with a computed `won`), `Ticket`, `TicketGroup` (tickets sharing a draw date, with that draw's result or `None`) and `TicketSummary` (with computed `mismatch`, `incomplete` and `incomplete_reason`). It also holds `money()`, `is_free_play()` and `DATE_FMT`. Money rule for both reports: `None` means unknown and shows `-`; any number, 0 included, shows as `$x.xx`. `prize_for` returns `None` when a prize isn't in the draw data, and totals count it as 0.

- **`lottomax_check.py`**: fetching, parsing, matching and the CLI. It prints nothing and exits nowhere except through `main()` and its `run_single`/`run_file`/`run_images` helpers.
  - Errors: every expected failure is a `models.LottoMaxError` subclass with a message for the user (`DrawNotFound`, `FetchFailed`, `ApiChanged`, `NoTicketImages`, `ticket_ocr.OCRError`). `main()` catches `LottoMaxError` in one place, prints its message to stderr and returns `EXIT_ERROR` (3). Raise one of these instead of calling `sys.exit` in library code; any other exception is a bug and keeps its traceback.
  - Data source: `API_URL` (`playnow.com/bclc-lottery-be/services2/lotto/draw/lmax/<YYYY-MM-DD>`) is the JSON service behind the PlayNow winning-numbers page. If PlayNow moves it, a non-JSON response raises `ApiChanged` with a hint to update `API_URL`. Network and unexpected HTTP errors (urllib or curl) raise `FetchFailed`.
  - `fetch_json` uses `urllib` and falls back to `curl` when Python has no SSL root certificates (common with python.org installs on macOS). `certifi` is optional.
  - `get_draw(None)` walks back from today (or `today=`, for tests) over draw days (`DRAW_WEEKDAYS` = Tuesday and Friday), up to `MAX_LOOKBACK_DAYS`, until it finds a published draw. `get_draw(date)` raises `DrawNotFound` for HTTP 400/404, an empty body or an empty `drawNbrs`.
  - Draw JSON fields used: `drawNbrs`, `bonusNbr`, `extraNbrs`, `bonusDraws`, `gameBreakdown`, `extraBreakdown`, `drawNbr`, `drawDate` (format `"%b %d, %Y"`).
  - `bonusDraws` holds the MAXMILLIONS sets first, then the MAXPLUS sets. `split_bonus_draws` divides them using the highest `seqNbr` of prize division 15 (MAXMILLIONS) in `gameBreakdown`. Division 16 is MAXPLUS.
  - Prize amounts are looked up by matching the description strings in `MAIN_PRIZES` (`"6/7+Bonus"` and so on) against `gameBreakdown`. EXTRA matches in any order (`"n/4"` in `extraBreakdown`). This rule was confirmed against a real ticket.
  - `build_results(draw, main, extra, ...)` takes lists of `Selection` and produces the `DrawResult` that both reports render.
  - The `run_*` functions print the text report and pass the same string to `write_output()`, which writes it for `.txt` output or calls the HTML renderer for `.html`/`.htm`. So the console and the `.txt` file always match. `main(argv=None)` accepts an argument list for tests.
- **`ticket_ocr.py`**: reads `LottoMax-NN.jpeg` screenshots of the PlayNow app's "My Tickets" screen with RapidOCR. RapidOCR is imported lazily, so the other modes work without it. Parsing is layout-based. It finds anchor labels ("Draw Date", "Your Numbers", "Extra", "Ticket Details", "has won", "Wager ID") and groups number tokens into rows by normalized y position (`ROW_TOLERANCE`). `read_tickets(paths, names=None)` returns `Ticket` objects with raw rows; `names` overrides the displayed ticket names (default: file names). OCR calls are serialized by `_OCR_LOCK`, so it is safe to call from several threads. `check_images` validates the rows with `parse_numbers` and fills in `Ticket.main`, `.extra`, `.notes` and `.date_source`. The other layout distances (`WON_AMOUNT_MAX_GAP`, `WAGER_ID_ROW_GAP`) are named constants.
- **`text_report.py`**: `render_single` (`--mode`, `detail` = `--verbose`), `render_file` (`--file`) and `render_tickets` (`--images`). Each returns the whole report as one string, ending with `final_message(won)`. `fmt()` (the `[NN]`/`(NN)` number formatting) lives here.
- **`lottomax_web.py`**: Flask web version (`python lottomax_web.py [--lan] [--port N] [--no-browser]`). `create_app()` has `GET /` (upload form) and `POST /check`. Uploads are validated (at most `MAX_IMAGES`, `MAX_IMAGE_BYTES` each, `MAX_REQUEST_BYTES` total, JPEG/PNG checked by opening them with Pillow), given unique display names (`image.jpeg`, `image (2).jpeg`), written to a `TemporaryDirectory` that is deleted before the response, and checked with the same `lc.check_images` / `summarize_tickets` / `html_report.render_content` as `--images`. The page adds an incomplete-ticket banner and "What we read" cards (6c): a JPEG thumbnail as a `data:` URL next to each OCR row, with the `parse_numbers` reason for rows that were not checked. Errors: bad input (`UploadError`) is 400, too big is 413, `FetchFailed`/`ApiChanged` 502, `OCRError` 503, other `LottoMaxError` 422; all are shown above the form. The server is Werkzeug's `make_server(threaded=True)`; `port_problem()` checks the port first because Werkzeug exits the process itself when it is taken. Binds `127.0.0.1` unless `--lan` (`0.0.0.0`, no authentication).
- **`html_report.py`**: `render(results, tickets=None)` takes one `DrawResult` or a list of them (one per draw in `--images` mode) and returns a standalone HTML string with inline CSS. It is `page(render_content(results, tickets))`: `render_content` is what goes inside `<main>`, and `page(body, title, extra_css, extra_head)` is the shell, so other pages (the web version) can put their own parts around the results.

`--images` flow: `main()` finds the images, then `check_images(paths, date, names=None)` OCRs each ticket (names must be unique, since totals are matched by name) and picks its draw date (`--date`, else the date on the ticket, else the latest draw). It returns the tickets and a list of `TicketGroup`, one per draw date, each checked against its own draw. Line labels look like `"LottoMax-01 · line 2"` and are for display only. `summarize_tickets(tickets, groups)` adds up each ticket's lines by `line.ticket` and compares the total with the app's "has won" amount, flagging differences. It also records `unread_rows` (OCR rows that failed validation) and `read_errors` (the image's numbers could not be read); either makes `TicketSummary.incomplete` true, and both reports flag the ticket so a low total isn't trusted. Both reports list tickets in image order (the numeric order `find_ticket_images` returns).

## Numbers file format

`lottomax-numbers.txt` has a `1) LottoMax` section (7 numbers per line, no repeats) and a `2) Extra` section (4 numbers per line, repeats allowed). Numbers can be separated by `-`, `,` or spaces. Any line that contains a letter is a section header: `extra` selects the Extra section, `lotto` or `max` selects the main one. Bad lines are collected as errors and shown in the report instead of stopping the run. Blank lines are ignored.
