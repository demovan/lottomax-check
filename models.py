"""Data types and small helpers shared by lottomax_check, ticket_ocr and html_report.

The DrawResult built by lottomax_check.build_results() is the contract with
html_report.render(). Standard library only (Python 3.8+).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set

class LottoMaxError(Exception):
    """An expected failure whose message is meant for the user. lottomax_check.main()
    prints it and exits; anything else is a bug and keeps its traceback."""


DATE_FMT = "%b %d, %Y"  # PlayNow's drawDate format, e.g. "Dec 18, 2026"
FREE_PLAY_CATEGORY = "3/7"  # this main-draw prize is paid as a free play


# --------------------------------------------------------------------------- #
# Game rules
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class GameSpec:
    name: str  # used in messages, e.g. "skipped LottoMax row ..."
    count: int
    lo: int
    hi: int
    allow_duplicates: bool


MAIN = GameSpec("LottoMax", count=7, lo=1, hi=52, allow_duplicates=False)
EXTRA = GameSpec("Extra", count=4, lo=1, hi=99, allow_duplicates=True)


def is_free_play(category):
    return category == FREE_PLAY_CATEGORY


def money(x):
    """None means unknown and shows "-"; any amount, 0 included, shows as $x.xx."""
    return "-" if x is None else f"${x:,.2f}"


# --------------------------------------------------------------------------- #
# Matching results
# --------------------------------------------------------------------------- #
@dataclass
class Selection:
    """One line of numbers to check, before matching."""
    numbers: List[int]
    label: str = ""   # shown next to the line, e.g. "LottoMax-01 · line 2"
    ticket: str = ""  # ticket image name in --images mode, used for per-ticket totals


@dataclass
class MainResult:
    hits: Set[int]
    has_bonus: bool
    category: Optional[str]  # e.g. "6/7+Bonus"; None = no prize
    amount: Optional[float]  # 0 without a prize; None = prize not listed in the draw data


@dataclass
class BonusResult:
    """One line checked against every set of one bonus game. Set indexes are 1-based."""
    name: str  # "MAXMILLIONS" or "MAXPLUS"
    sets: List[List[int]]
    best_index: int  # 0 when no set shares a number with the line
    best_hits: Set[int]
    winners: Dict[int, Optional[float]]  # set index -> prize (None = not listed), for 7/7 matches
    hits_per_set: List[Set[int]]


@dataclass
class ExtraResult:
    hits: Set[int]
    amount: Optional[float]  # 0 without a prize; None = prize not listed in the draw data


@dataclass
class MainLine:
    numbers: List[int]
    label: str
    result: MainResult
    bonus: List[BonusResult]
    ticket: str = ""

    @property
    def won(self):
        return bool(self.result.category) or any(b.winners for b in self.bonus)

    @property
    def total(self):
        return (self.result.amount or 0) + sum(a or 0 for b in self.bonus for a in b.winners.values())


@dataclass
class ExtraLine:
    numbers: List[int]
    label: str
    result: ExtraResult
    ticket: str = ""

    @property
    def won(self):
        return bool(self.result.hits)

    @property
    def total(self):
        return self.result.amount or 0


@dataclass
class DrawResult:
    """Everything the reports need about one draw and the lines checked against it."""
    draw_no: Optional[int]
    draw_date: str
    winning: List[int]
    bonus: Optional[int]
    extra_winning: List[int]
    mm_sets: List[List[int]]
    mp_sets: List[List[int]]
    main: List[MainLine]
    extra: List[ExtraLine]
    checked_at: str
    errors: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    source_file: Optional[str] = None
    show_main: bool = True
    show_extra: bool = True

    @property
    def won(self):
        return any(line.won for line in self.main) or any(line.won for line in self.extra)


# --------------------------------------------------------------------------- #
# Ticket screenshots (--images)
# --------------------------------------------------------------------------- #
@dataclass
class Ticket:
    """One ticket screenshot. ticket_ocr fills in what it reads from the image;
    lottomax_check.check_images fills in the fields below the marker."""
    name: str = ""
    path: str = ""
    draw_date: Optional[dt.date] = None
    main_rows: List[List[int]] = field(default_factory=list)  # raw OCR rows, unvalidated
    extra_rows: List[List[int]] = field(default_factory=list)
    app_won: Optional[float] = None  # "Your ticket has won" amount shown in the app
    wager_id: Optional[str] = None
    errors: List[str] = field(default_factory=list)
    # --- filled in by check_images ---
    main: List[List[int]] = field(default_factory=list)  # validated rows
    extra: List[List[int]] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    date_source: str = ""  # "ticket", "--date" or "latest"


@dataclass
class TicketGroup:
    """Tickets that share a draw date, and that draw's result."""
    date: dt.date
    tickets: List[Ticket]
    result: Optional[DrawResult]  # None when no draw was found for the date


@dataclass
class TicketSummary:
    """One row of the tickets overview."""
    name: str
    draw: str  # formatted with DATE_FMT
    date_source: str
    lines: int
    extras: int
    wager_id: Optional[str]
    app_won: Optional[float]
    total: Optional[float]  # None when the ticket's draw could not be checked
    unread_rows: int = 0  # rows OCR found that failed validation, so were not checked
    read_errors: List[str] = field(default_factory=list)  # the image's numbers could not be read

    @property
    def incomplete(self):
        """Some of the ticket's numbers were not checked, so `total` may be too low."""
        return bool(self.unread_rows or self.read_errors)

    @property
    def incomplete_reason(self):
        """e.g. "1 row not read"; "" when the ticket was read completely."""
        if self.unread_rows:
            return f"{self.unread_rows} row{'s' if self.unread_rows != 1 else ''} not read"
        return "numbers not read" if self.read_errors else ""

    @property
    def mismatch(self):
        return self.total is not None and self.app_won is not None \
            and abs(self.app_won - self.total) > 0.005
