# lottomax-check

Check your LOTTO MAX (Canada) numbers against the official results published by BCLC on [PlayNow](https://www.playnow.com/lottery/lotto-max-winning-numbers/).

The tool checks:
- the main draw (7 numbers plus the bonus number)
- every MAXMILLIONS and MAXPLUS draw
- EXTRA

It shows which of your numbers matched, what you won, and saves an HTML results page.

## Install

You need Python 3.8+. Checking numbers from the command line or from a file uses only the Python standard library.

To read ticket screenshots (`--images`), install the OCR dependencies. Use a Python version that `onnxruntime` supports (tested with 3.9):

```bash
python -m pip install -r requirements.txt
```

## Usage

```bash
# 7 numbers (1-52): main draw, all MAXMILLIONS and all MAXPLUS draws
python3 lottomax_check.py --mode main --numbers 3,11,19,24,32,40,47

# 4 numbers (1-99): EXTRA
python3 lottomax_check.py --mode extra --numbers 6,71,90,93

# Every line of a numbers file, saved as an HTML page and opened in the browser
python3 lottomax_check.py --file lottomax-numbers.txt --open

# Ticket screenshots LottoMax-01.jpeg, LottoMax-02.jpeg, ... in a folder
python3 lottomax_check.py --images ~/Downloads --open

# A specific draw (draws are on Tuesday and Friday; the default is the most recent one)
python3 lottomax_check.py --file --date 2026-12-08
```

Run `python3 lottomax_check.py --help` to see all the options. Use `--output results.txt` to get a plain-text report instead of HTML.

The exit code tells scripts what happened:

| Code | Meaning |
|---|---|
| 0 | Something won |
| 1 | Nothing won |
| 2 | Bad arguments |
| 3 | The check could not run (no draw for that date, no network, no images, OCR not installed) |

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

[`LottoMax-00-Example.jpeg`](LottoMax-00-Example.jpeg) shows the kind of screen it reads. To try it, rename a copy to `LottoMax-01.jpeg`.

<img src="LottoMax-00-Example.jpeg" alt="Example ticket screenshot" width="300">

## Web version

A page where you choose ticket screenshots and see the results, with each image next to the numbers that were read from it. It needs the same packages as `--images`, plus Flask (all in `requirements.txt`):

```bash
python lottomax_web.py              # opens http://127.0.0.1:8000 in your browser
python lottomax_web.py --lan        # also reachable from your phone on the same Wi-Fi
python lottomax_web.py --port 8001 --no-browser
```

- Choose up to 20 JPEG or PNG screenshots (10 MB each). The draw date is optional: by default each ticket is checked against the date on it.
- Images are read on your computer and never stored. They are deleted as soon as the results page is ready.
- `--lan` prints an address like `http://192.168.1.20:8000/` to open on your phone. It has **no password**: anyone on the same network can use the page while it runs, so don't use it on public Wi-Fi.
- iPhone HEIC photos can't be read. Screenshots are PNG, so they work.

## Tests

The tests run offline against a saved draw and need nothing installed:

```bash
python3 -m unittest
```

The web version's tests need Flask; without it they are skipped. To run everything, use the Python you installed the requirements in:

```bash
~/.venvs/lottomax/bin/python -m unittest
```

## Disclaimer

This is an unofficial tool and is not affiliated with BCLC or PlayNow. Always confirm your results with BCLC before you throw a ticket away.
