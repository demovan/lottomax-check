"""
Read LOTTO MAX ticket screenshots (PlayNow app "My Tickets" screen) with OCR.

OCR uses RapidOCR (pip install rapidocr onnxruntime), which runs locally on
Windows, macOS and Linux. Its models ship inside the pip package, so no extra
download or separate OCR program is needed.

    find_ticket_images(folder)        -> sorted list of LottoMax-NN.jpeg paths
    read_tickets(paths, names=None)   -> list of models.Ticket

Safe to call from several threads (the web version): OCR runs one image at a time.
"""

import datetime as dt
import os
import re
import threading
import warnings

from models import LottoMaxError, Ticket

IMAGE_RE = re.compile(r"^lottomax-(\d+)\.jpe?g$", re.IGNORECASE)
DATE_RE = re.compile(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})",
                     re.IGNORECASE)
MONEY_RE = re.compile(r"^\$\s?([\d,]+\.\d{2})$")
# Layout distances, as fractions of the image height (y grows downwards).
ROW_TOLERANCE = 0.012       # number rows are ~0.045 apart
WON_AMOUNT_MAX_GAP = 0.12   # the "$x.xx" amount sits at most this far below "has won"
WAGER_ID_ROW_GAP = 0.02     # the wager id sits on the same row as its "Wager ID" label


class OCRError(LottoMaxError):
    """OCR can't run at all (e.g. RapidOCR missing). A single unreadable image is not
    an OCRError: it becomes an error on that ticket."""


# --------------------------------------------------------------------------- #
# Finding images
# --------------------------------------------------------------------------- #
def find_ticket_images(folder):
    found = []
    for name in os.listdir(folder):
        m = IMAGE_RE.match(name)
        if m:
            found.append((int(m.group(1)), os.path.join(folder, name)))
    return [path for _, path in sorted(found)]


# --------------------------------------------------------------------------- #
# Running OCR
# --------------------------------------------------------------------------- #
_ENGINE = None
_OCR_LOCK = threading.Lock()  # one shared engine: create it once, run one image at a time


def _engine():
    """Create the RapidOCR engine once (loading the models takes ~1-2 s)."""
    global _ENGINE
    if _ENGINE is None:
        try:
            with warnings.catch_warnings():  # urllib3 warns on import with some Pythons
                warnings.filterwarnings("ignore", module="urllib3")
                from rapidocr import RapidOCR
        except ImportError as e:
            raise OCRError(
                "Reading images needs RapidOCR. Install it with:\n"
                "    python -m pip install -r requirements.txt\n"
                f"({e})") from e
        _ENGINE = RapidOCR(params={"Global.log_level": "error"})
    return _ENGINE


def _ocr_image(path):
    """OCR one image -> [ {text, x, y, w, h}, ... ] normalized 0..1, y from the top."""
    engine = _engine()  # raises a clear OCRError if RapidOCR isn't installed
    from PIL import Image  # installed together with rapidocr

    with Image.open(path) as im:
        width, height = im.size
    result = engine(path)
    items = []
    if result.boxes is None:
        return items
    for box, text in zip(result.boxes, result.txts):
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        items.append({"text": str(text),
                      "x": min(xs) / width, "y": min(ys) / height,
                      "w": (max(xs) - min(xs)) / width, "h": (max(ys) - min(ys)) / height})
    return items


def run_ocr(paths):
    """Return {path: [ {text, x, y, w, h}, ... ]} or {path: {"error": ...}}."""
    results = {}
    for path in paths:
        try:
            with _OCR_LOCK:
                results[path] = _ocr_image(path)
        except OCRError:
            raise
        except Exception as e:  # unreadable image, etc.
            results[path] = {"error": f"OCR failed: {e}"}
    return results


# --------------------------------------------------------------------------- #
# Interpreting the OCR text
# --------------------------------------------------------------------------- #
def _number_tokens(items, y_min, y_max):
    """Split OCR items into individual 1-2 digit numbers with estimated x."""
    tokens = []
    for it in items:
        cy = it["y"] + it["h"] / 2
        if not (y_min < cy < y_max):
            continue
        parts = it["text"].split()
        if not parts or not all(re.fullmatch(r"\d{1,2}", p) for p in parts):
            continue
        for i, p in enumerate(parts):
            x = it["x"] + it["w"] * (i + 0.5) / len(parts)
            tokens.append({"n": int(p), "x": x, "y": cy})
    return tokens


def _group_rows(tokens):
    rows = []
    for t in sorted(tokens, key=lambda t: t["y"]):
        if rows and abs(rows[-1][-1]["y"] - t["y"]) <= ROW_TOLERANCE:
            rows[-1].append(t)
        else:
            rows.append([t])
    return [[t["n"] for t in sorted(row, key=lambda t: t["x"])] for row in rows]


def _find(items, pattern):
    rx = re.compile(pattern, re.IGNORECASE)
    return [it for it in items if rx.search(it["text"])]


def parse_ticket(items):
    """Return a Ticket with the OCR fields filled in (name and path left empty)."""
    t = Ticket()
    center = lambda it: it["y"] + it["h"] / 2  # noqa: E731

    # ---- draw date ----
    label = _find(items, r"draw\s*date")
    candidates = [it for it in items if DATE_RE.search(it["text"])
                  and not re.search(r"purchas", it["text"], re.IGNORECASE)]
    if label:
        ly = center(label[0])
        candidates.sort(key=lambda it: abs(center(it) - ly))
    if candidates:
        m = DATE_RE.search(candidates[0]["text"])
        try:
            t.draw_date = dt.datetime.strptime(
                f"{m.group(1)[:3].title()} {m.group(2)} {m.group(3)}", "%b %d %Y").date()
        except ValueError:
            pass

    # ---- "Your ticket has won: $x.xx" ----
    won_label = _find(items, r"has won")
    if won_label:
        wy = center(won_label[0])
        amounts = [it for it in items if MONEY_RE.match(it["text"].strip())
                   and 0 < center(it) - wy < WON_AMOUNT_MAX_GAP]
        if amounts:
            t.app_won = float(MONEY_RE.match(amounts[0]["text"].strip()).group(1).replace(",", ""))

    # ---- wager id ----
    wager = _find(items, r"wager\s*id")
    if wager:
        wy = center(wager[0])
        ids = [it for it in items if re.fullmatch(r"\d{8,}", it["text"].strip())
               and abs(center(it) - wy) < WAGER_ID_ROW_GAP]
        if ids:
            t.wager_id = ids[0]["text"].strip()

    # ---- numbers ----
    your = _find(items, r"your\s*numbers")
    if not your:
        t.errors.append("could not find 'Your Numbers' on the image")
        return t
    top = center(your[0])
    details = _find(items, r"ticket\s*details")
    bottom = center(details[0]) if details else 1.0
    extra_label = [it for it in _find(items, r"^\W*e?x?tra\W*$") if top < center(it) < bottom]
    extra_y = center(extra_label[0]) if extra_label else None

    main_bottom = extra_y - ROW_TOLERANCE if extra_y else bottom
    t.main_rows = _group_rows(_number_tokens(items, top, main_bottom))
    if extra_y:
        t.extra_rows = _group_rows(_number_tokens(items, extra_y - ROW_TOLERANCE,
                                                  extra_y + ROW_TOLERANCE))
    if not t.main_rows and not t.extra_rows:
        t.errors.append("no numbers found under 'Your Numbers'")
    return t


def read_tickets(paths, names=None):
    """OCR and parse each image. `names` (same order as `paths`) are the ticket names
    shown in reports; the default is each file's base name."""
    if names is None:
        names = [os.path.basename(p) for p in paths]
    if len(names) != len(paths):
        raise ValueError("read_tickets: names and paths differ in length")
    ocr = run_ocr(paths)
    tickets = []
    for path, name in zip(paths, names):
        items = ocr.get(path)
        if isinstance(items, dict):  # {"error": ...}
            tickets.append(Ticket(name=name, path=path, errors=[items.get("error", "OCR error")]))
            continue
        t = parse_ticket(items or [])
        t.name, t.path = name, path
        tickets.append(t)
    return tickets
