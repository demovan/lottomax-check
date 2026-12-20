"""Plain-text results report: what the console shows and what a .txt output holds.

    render_single(result, detail=False)                  --mode main / --mode extra
    render_file(result)                                  --file
    render_tickets(tickets, groups, summaries, checked_at)   --images

Each function returns the whole report as one string, ending with the final
message. They only format: all matching is done by lottomax_check.build_results().
"""

from models import is_free_play, money

RULE = "=" * 78
LEGEND = "Legend: [NN] = number matches   (NN) = bonus number matches"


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


def final_message(won):
    return ("*** You have a winning selection! Verify your ticket with BCLC. ***"
            if won else "Sorry, no winning matches this time.")


def _header(r):
    return [f"LOTTO MAX draw #{r.draw_no} - {r.draw_date}", f"Checked on {r.checked_at}"]


# --------------------------------------------------------------------------- #
# --mode: one selection, detailed view
# --------------------------------------------------------------------------- #
def render_single(r, detail=False):
    """`detail` lists every MAXMILLIONS / MAXPLUS set, not only the close ones."""
    parts = _header(r)
    if r.show_main:
        parts += _single_main(r, r.main[0], detail)
    else:
        parts += _single_extra(r, r.extra[0])
    parts.append("\n" + final_message(r.won))
    return "\n".join(parts)


def _single_main(r, line, detail):
    res = line.result
    parts = [
        "\nMAIN DRAW",
        f"  Winning numbers : {fmt(r.winning, res.hits)}   Bonus: {r.bonus:02d}",
        f"  Your numbers    : {fmt(sorted(line.numbers), res.hits, r.bonus if res.has_bonus else None)}",
        f"  Matched         : {len(res.hits)}/7" + (" + Bonus" if res.has_bonus else ""),
    ]
    if res.category:
        free = " (Free Play)" if is_free_play(res.category) else ""
        parts.append(f"  >>> WINNER: {res.category} - prize {money(res.amount)}{free}")
    else:
        parts.append("  No prize.")

    for b in line.bonus:
        parts.append(f"\n{b.name} ({len(b.sets)} draws)")
        if not b.sets:
            parts.append("  No draws for this date.")
            continue
        for i, (s, h) in enumerate(zip(b.sets, b.hits_per_set), 1):
            mark = ""
            if i in b.winners:
                mark = f"  <<< WINNER! prize {money(b.winners[i])} (win or share)"
            elif len(h) >= 5:
                mark = f"  ({len(h)}/7 - close, but only 7/7 wins)"
            if detail or mark:
                parts.append(f"  {i:3d}. {fmt(s, h)}{mark}")
        parts.append(f"  Best match: {len(b.best_hits)}/7" + ("" if b.winners else " - no prize"))
    return parts


def _single_extra(r, line):
    if not r.extra_winning:
        return ["\nNo EXTRA numbers for this draw."]
    hits = line.result.hits
    n = len(hits)
    return [
        "\nEXTRA",
        f"  Winning EXTRA : {fmt(r.extra_winning, hits)}",
        f"  Your EXTRA    : {fmt(line.numbers, hits)}",
        f"  Matched       : {n}/4",
        f"  >>> WINNER: {n}/4 - prize {money(line.result.amount)}" if n else "  No prize.",
    ]


# --------------------------------------------------------------------------- #
# --file: every line of a numbers file
# --------------------------------------------------------------------------- #
def render_file(r):
    parts = _header(r) + [f"Numbers file: {r.source_file}", LEGEND]
    parts += [f"WARNING - skipped {e}" for e in r.errors]
    parts += _lines(r)
    parts.append("\n" + final_message(r.won))
    return "\n".join(parts)


def _lines(r):
    """The LottoMax and Extra sections: one compact entry per line."""
    parts = ["\n" + RULE, "1) LOTTOMAX", RULE,
             f"Winning numbers : {fmt(r.winning)}   Bonus: {r.bonus:02d}",
             f"MAXMILLIONS     : {len(r.mm_sets)} draws      MAXPLUS: {len(r.mp_sets)} draws"]
    if not r.main:
        parts.append("\n(no LottoMax numbers)")
    for k, line in enumerate(r.main, 1):
        res = line.result
        tag = f"   ({line.label})" if line.label else ""
        parts.append(f"\n#{k}  {fmt(line.numbers, res.hits, r.bonus if res.has_bonus else None)}{tag}")
        result = f"{len(res.hits)}/7" + (" + Bonus" if res.has_bonus else "")
        if res.category:
            free = " (Free Play)" if is_free_play(res.category) else ""
            parts.append(f"    Main draw   : {result:<12} >>> WINNER {res.category} - "
                         f"{money(res.amount)}{free}")
        else:
            parts.append(f"    Main draw   : {result:<12} no prize")

        for b in line.bonus:
            name = f"{b.name:<11}"
            if not b.sets:
                parts.append(f"    {name} : no draws")
            elif b.winners:
                for i, amt in b.winners.items():
                    parts.append(f"    {name} : 7/7 on set {i:3d}  >>> WINNER {money(amt)} (win or share)")
            elif not b.best_hits:
                parts.append(f"    {name} : 0/7 in all {len(b.sets)} sets  no prize")
            else:
                parts.append(f"    {name} : {len(b.best_hits)}/7 best (set {b.best_index:3d}: "
                             f"{fmt(b.sets[b.best_index - 1], b.best_hits)})  no prize")

    parts += ["\n" + RULE, "2) EXTRA", RULE]
    if not r.extra_winning:
        parts.append("No EXTRA numbers for this draw.")
        return parts
    parts.append(f"Winning EXTRA   : {fmt(r.extra_winning)}")
    if not r.extra:
        parts.append("\n(no Extra numbers)")
    for k, line in enumerate(r.extra, 1):
        hits = line.result.hits
        n = len(hits)
        status = f">>> WINNER {n}/4 - {money(line.result.amount)}" if n else "no prize"
        tag = f"   ({line.label})" if line.label else ""
        parts.append(f"\n#{k}  {fmt(line.numbers, hits)}    {n}/4  {status}{tag}")
    return parts


# --------------------------------------------------------------------------- #
# --images: ticket screenshots, one block per draw date
# --------------------------------------------------------------------------- #
def render_tickets(tickets, groups, summaries, checked_at):
    """tickets in image order, TicketGroups in date order, TicketSummary rows (shown as given)."""
    parts = [f"Checked on {checked_at}",
             f"Ticket images: {', '.join(t.name for t in tickets)}",
             LEGEND]
    for g in groups:
        r = g.result
        if r is None:
            parts += [f"\nWARNING - {t.name}: no LOTTO MAX draw found for {g.date}" for t in g.tickets]
            continue
        parts += ["\n" + "#" * 78,
                  f"LOTTO MAX draw #{r.draw_no} - {r.draw_date}   "
                  f"[{', '.join(t.name for t in g.tickets)}]",
                  "#" * 78]
        parts += [f"NOTE - {n}" for n in r.notes]
        parts += _lines(r)

    parts.append("\nTICKETS")
    for row in summaries:
        app, ours = money(row.app_won), money(row.total)
        flags = []
        if row.mismatch:
            flags.append("differs from the app")
        if row.incomplete:
            flags.append(f"incomplete: {row.incomplete_reason}, check by hand")
        flag = f"  <-- {'; '.join(flags)}" if flags else ""
        parts.append(f"  {row.name:<18} draw {row.draw}  lines {row.lines}  extra {row.extras}  "
                     f"app says {app:<8} we found {ours}{flag}")
    won = any(g.result.won for g in groups if g.result)
    parts.append("\n" + final_message(won))
    return "\n".join(parts)
