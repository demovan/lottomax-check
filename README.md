# lottomax-check

Check your LOTTO MAX (Canada) numbers against the official results published by BCLC on [PlayNow](https://www.playnow.com/lottery/lotto-max-winning-numbers/).

The tool checks:

- the main draw (7 numbers plus the bonus number)
- every MAXMILLIONS and MAXPLUS draw
- EXTRA

It shows which of your numbers matched, what you won, and saves an HTML results page.

There are three ways to use it:

- **Numbers on the command line or in a file**: `lottomax_check.py --mode` / `--file`
- **Ticket screenshots from the PlayNow app**, read with OCR: `lottomax_check.py --images`
- **A web page** where you choose screenshots in the browser, also from your phone: `lottomax_web.py` (see [Web version](#web-version))

## How it works

<img src="lottomax-check-diagram.png" alt="Architecture diagram: the command line and the web page feed ticket checking, which uses the PlayNow draw results and produces text and HTML reports" width="600">

## Install

You need Python 3.8+. Checking numbers from the command line or from a file uses only the Python standard library: there is nothing to install.

Reading ticket screenshots (`--images`) and the web version need a few packages: RapidOCR for the OCR and Flask for the web page. Install them in a virtual environment, with a Python version that `onnxruntime` supports (tested with 3.9; very new versions such as 3.15 aren't supported yet):

```bash
python3.9 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Then run those modes with `.venv/bin/python` (on Windows, `.venv\Scripts\python`). The examples below use `python3` for the modes that need nothing installed.

## Usage

```bash
# 7 numbers (1-52): main draw, all MAXMILLIONS and all MAXPLUS draws
python3 lottomax_check.py --mode main --numbers 3,11,19,24,32,40,47

# 4 numbers (1-99): EXTRA
python3 lottomax_check.py --mode extra --numbers 6,71,90,93

# Every line of a numbers file, saved as an HTML page and opened in the browser
python3 lottomax_check.py --file lottomax-numbers.txt --open

# Ticket screenshots LottoMax-01.jpeg, LottoMax-02.jpeg, ... in a folder (needs the packages)
.venv/bin/python lottomax_check.py --images ~/Downloads --open

# A specific draw (draws are on Tuesday and Friday; the default is the most recent one)
python3 lottomax_check.py --file --date 2026-12-08
```

Run `python3 lottomax_check.py --help` to see all the options. Use `--output results.txt` to get a plain-text report instead of HTML.

The exit code tells scripts what happened:

| Code | Meaning                                                                                                                    |
| ---- | -------------------------------------------------------------------------------------------------------------------------- |
| 0    | Something won                                                                                                              |
| 1    | Nothing won                                                                                                                |
| 2    | Bad arguments                                                                                                              |
| 3    | The check could not run (no draw for that date, no network, no images, OCR not installed, the web server's port is in use) |

### Numbers file

Numbers can be separated by `-`, `,` or spaces. LottoMax lines can't repeat a number; Extra lines can.

```text
1) LottoMax
04-09-12-28-40-43-52
03-13-15-26-31-34-41

2) Extra
16-30-59-81
```

### Ticket screenshots

Take a screenshot of a ticket on the PlayNow app's **My Tickets** screen and save it as `LottoMax-01.jpeg`, `LottoMax-02.jpeg`, and so on. The tool reads the draw date and your numbers with [RapidOCR](https://github.com/RapidAI/RapidOCR), which runs locally. Each ticket is checked against its own draw. The tool also compares its result with the "Your ticket has won" amount shown in the app.

OCR can misread a number (for example `09` read as `60`). A line with a number that can't be right is not checked, and the TICKETS table marks the ticket as **incomplete** ("1 row not read, check by hand") so a $0.00 total isn't mistaken for a checked losing ticket. The web version also shows each image next to what was read, which makes these misreads easy to spot.

[`LottoMax-00-Example.jpeg`](LottoMax-00-Example.jpeg) shows the kind of screen it reads. To try it, rename a copy to `LottoMax-01.jpeg`.

<img src="LottoMax-00-Example.jpeg" alt="Example ticket screenshot" width="300">

## Web version

A page where you choose ticket screenshots in the browser and see the results. It runs on your own computer and uses the same checking code as `--images`. It needs the packages from [Install](#install).

```bash
.venv/bin/python lottomax_web.py                          # opens http://127.0.0.1:8000 in your browser
.venv/bin/python lottomax_web.py --lan                    # also reachable from your phone on the same Wi-Fi
.venv/bin/python lottomax_web.py --port 8001 --no-browser
```

The server keeps running until you press **Ctrl+C** in the terminal. If port 8000 is already in use, it says so and suggests another one, for example `--port 8001`.

### Using it

1. Use the file button (**Choose Files** or **Browse…**, depending on the browser) to pick one or more ticket screenshots (up to 20 JPEG or PNG images, 10 MB each). Any file names work: they don't need to be called `LottoMax-01.jpeg`.
2. Leave **Draw date** empty to check each ticket against the date shown on it, or pick a date to check them all against that draw.
3. Click **Check tickets**. Reading takes a few seconds per image.

The results page shows the same summary, tickets table and draw details as the `--images` HTML page, with the form at the top for the next check. Below them, **What we read from your images** shows each screenshot next to the numbers read from it, and marks any row that was not checked with the reason. If a ticket wasn't fully read, a banner at the top says so.

Mistakes such as a file that isn't an image, too many files or a bad date are shown just below the form. So are problems on the server side, such as PlayNow being unreachable.

### From your phone

Start the server with `--lan`. It prints a second address, such as `http://192.168.1.20:8000/`. Open that address on a phone connected to the same Wi-Fi and choose screenshots from your photo library.

- `--lan` has **no password**: anyone on the same network can use the page while it runs. Don't use it on public Wi-Fi, and stop the server with Ctrl+C when you're done.
- Your computer's firewall may ask whether to allow incoming connections the first time.
- iPhone HEIC photos can't be read; screenshots are PNG, so they work.

### Privacy

Images are read on your computer, not sent to any online service. They are saved to a temporary folder only while they're being checked, and deleted before the results page is shown. Nothing is stored between checks. The only network requests go to PlayNow, for the draw results.

## Tests

The tests run offline against a saved draw and need nothing installed:

```bash
python3 -m unittest
```

The web version's tests need Flask; without it they are skipped. To run everything, use the Python you installed the requirements in:

```bash
.venv/bin/python -m unittest
```

## Disclaimer

This is an unofficial tool and is not affiliated with BCLC or PlayNow. Always confirm your results with BCLC before you throw a ticket away.
