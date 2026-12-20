"""
HTML results page for lottomax_check.py.

render(results, tickets=None) -> str
    Builds a self-contained HTML page (no internet needed). `results` is one
    models.DrawResult or a list of them (one per draw); `tickets` is the
    optional list of models.TicketSummary from the --images option.

render_content(results, tickets=None) -> str
    The same results without the page around them (what goes inside <main>),
    for pages that add their own parts, like the web version's upload form.
page(body, title=..., extra_css="", extra_head="") -> str
    The page shell (doctype, <head>, CSS, <main>) around `body`.
render() is page(render_content(...)).
"""

from html import escape

from models import is_free_play, money

SOURCE_PAGE = "https://www.playnow.com/lottery/lotto-max-winning-numbers/"


# --------------------------------------------------------------------------- #
# Small building blocks
# --------------------------------------------------------------------------- #
def ball(n, kind="", size=""):
    """kind: '' plain | hit | bonus | win | win-bonus | near ; size: '' | sm"""
    cls = " ".join(c for c in ("ball", kind, size) if c)
    return f'<span class="{cls}">{n:02d}</span>'


def balls(nums, hits=(), bonus=None, size="", near=()):
    hits, near = set(hits), set(near)
    parts = []
    for n in nums:
        if n in hits:
            parts.append(ball(n, "hit", size))
        elif bonus is not None and n == bonus:
            parts.append(ball(n, "bonus", size))
        elif n in near:
            parts.append(ball(n, "near", size))
        else:
            parts.append(ball(n, "", size))
    return f'<div class="balls">{"".join(parts)}</div>'


def pips(count, total):
    on = "".join('<i class="on"></i>' for _ in range(count))
    off = "".join("<i></i>" for _ in range(total - count))
    return f'<span class="pips" aria-label="{count} of {total}">{on}{off}</span>'


def badge(text, kind=""):
    return f'<span class="badge {kind}">{escape(text)}</span>'


def stat(label, value, sub="", kind=""):
    sub_html = f'<div class="stat-sub">{sub}</div>' if sub else ""
    return (f'<div class="stat {kind}"><div class="stat-label">{label}</div>'
            f'<div class="stat-value">{value}</div>{sub_html}</div>')


# --------------------------------------------------------------------------- #
# Sections
# --------------------------------------------------------------------------- #
def main_card(k, line, bonus_nbr):
    nums, r = line.numbers, line.result
    hits, has_bonus = r.hits, r.has_bonus
    category, amount = r.category, r.amount
    bonus_wins = [(b.name, i, amt) for b in line.bonus for i, amt in b.winners.items()]
    is_winner = bool(category or bonus_wins)

    result_txt = f"{len(hits)}/7" + (" + Bonus" if has_bonus else "")
    if category:
        free = " · Free Play" if is_free_play(category) else ""
        main_status = badge(f"WINNER {category} · {money(amount)}{free}", "win")
    else:
        main_status = badge("no prize", "muted")

    rows = []
    for b in line.bonus:
        name, sets = b.name, b.sets
        if not sets:
            continue  # e.g. no MAXMILLIONS this draw (count shown in section header)
        if b.winners:
            i = next(iter(b.winners))
            body = (f'<span class="set-no">set {i}</span>'
                    f'{balls(sets[i - 1], sets[i - 1], size="sm")}')
            status = badge("WINNER 7/7 · " + " + ".join(money(a) for a in b.winners.values()), "win")
        elif not b.best_hits:
            body = f'<span class="dim">no matches in {len(sets)} sets</span>'
            status = badge("0/7", "muted")
        else:
            i = b.best_index
            body = (f'<span class="set-no">best · set {i}</span>'
                    f'{balls(sets[i - 1], b.best_hits, size="sm")}')
            status = badge(f'{len(b.best_hits)}/7 · no prize', "muted")
        rows.append(
            f'<div class="sub-row"><div class="sub-name {name.lower()}">{name}'
            f'<small>{len(sets)} sets</small></div>'
            f'<div class="sub-body">{body}</div><div class="sub-status">{status}</div></div>')

    tag = '<span class="win-tag">★ WINNER</span>' if is_winner else ""
    label = f'<div class="line-label">{escape(line.label)}</div>' if line.label else ""
    return f"""
    <article class="card{' winner' if is_winner else ''}">
      {label}
      <div class="card-head">
        <span class="line-no">#{k}{tag}</span>
        {balls(nums, hits, bonus_nbr if has_bonus else None)}
        <div class="score">
          <div class="score-num">{result_txt}</div>
          {pips(len(hits), 7)}
        </div>
      </div>
      <div class="sub-row main-row">
        <div class="sub-name main">MAIN DRAW</div>
        <div class="sub-body dim">{len(hits)} of 7 numbers{' + bonus' if has_bonus else ''}</div>
        <div class="sub-status">{main_status}</div>
      </div>
      {''.join(rows)}
    </article>"""


def extra_card(k, line):
    nums, hits = line.numbers, line.result.hits
    n = len(hits)
    status = badge(f"WINNER {n}/4 · {money(line.result.amount)}", "win") if n else badge("no prize", "muted")
    label = f'<div class="line-label">{escape(line.label)}</div>' if line.label else ""
    return f"""
    <article class="card{' winner' if n else ''}">
      {label}
      <div class="card-head">
        <span class="line-no">#{k}{'<span class="win-tag">★ WINNER</span>' if n else ''}</span>
        {balls(nums, hits)}
        <div class="score"><div class="score-num">{n}/4</div>{pips(n, 4)}</div>
      </div>
      <div class="sub-row main-row">
        <div class="sub-name extra">EXTRA</div>
        <div class="sub-body dim">{n} of 4 numbers</div>
        <div class="sub-status">{status}</div>
      </div>
    </article>"""


def all_sets_block(name, sets, my_numbers):
    """Collapsible list of every MAXMILLIONS / MAXPLUS set; numbers that are on
    any of your lines get a subtle outline."""
    if not sets:
        return ""
    rows = "".join(
        f'<div class="set-row"><span class="set-no">{i:3d}</span>'
        f'{balls(s, size="sm", near=my_numbers)}</div>'
        for i, s in enumerate(sets, 1))
    return (f'<details class="all-sets"><summary>All {len(sets)} {name} sets drawn</summary>'
            f'<div class="set-grid">{rows}</div></details>')


# --------------------------------------------------------------------------- #
# Page
# --------------------------------------------------------------------------- #
def summarize(r):
    wins, total = 0, 0.0
    for line in r.main:
        wins += bool(line.result.category) + sum(len(b.winners) for b in line.bonus)
        total += line.total
    for line in r.extra:
        wins += bool(line.result.hits)
        total += line.total
    best_main = max((len(line.result.hits) for line in r.main), default=0)
    return wins, total, best_main


def render_draw(r, multi=False):
    """Hero + LottoMax + Extra sections for one draw."""
    main_lines, extra_lines = r.main, r.extra
    bonus_nbr = r.bonus
    wins, total, best_main = summarize(r)
    checked = len(main_lines) + len(extra_lines)
    # only --file and --images can have an empty section; --file sets source_file
    where = "in the file" if r.source_file else "on the tickets"

    hero_kind = "hero-win" if wins else ""
    headline = ("You have a winning selection!" if wins
                else "No winning matches this time")
    subline = ("Verify your ticket with BCLC before celebrating." if wins
               else "Better luck next draw.")

    # ---- sections ----
    sections = []
    if r.show_main:
        cards = "".join(main_card(k, l, bonus_nbr) for k, l in enumerate(main_lines, 1)) \
            or f'<p class="dim empty">No LottoMax numbers {where}.</p>'
        mine_all = {n for line in main_lines for n in line.numbers}
        sections.append(f"""
      <section>
        <div class="section-head">
          <h2><span class="num">1</span> LottoMax</h2>
          <div class="draw-line">
            <span class="label">Winning numbers</span>
            <div class="balls">{''.join(ball(n, 'win') for n in r.winning)}
              <span class="plus">+</span>{ball(bonus_nbr, 'win-bonus')}</div>
          </div>
          <div class="meta">{len(r.mm_sets)} MAXMILLIONS · {len(r.mp_sets)} MAXPLUS sets
            · only a 7/7 match wins MAXMILLIONS / MAXPLUS</div>
        </div>
        {cards}
        {all_sets_block('MAXMILLIONS', r.mm_sets, mine_all)}
        {all_sets_block('MAXPLUS', r.mp_sets, mine_all)}
      </section>""")

    if r.show_extra:
        if r.extra_winning:
            win_slots = "".join(ball(x, "win-extra") for x in r.extra_winning)
            cards = "".join(extra_card(k, l) for k, l in enumerate(extra_lines, 1)) \
                or f'<p class="dim empty">No Extra numbers {where}.</p>'
        else:
            win_slots, cards = "", '<p class="dim empty">No EXTRA numbers for this draw.</p>'
        sections.append(f"""
      <section>
        <div class="section-head">
          <h2><span class="num">2</span> Extra</h2>
          <div class="draw-line">
            <span class="label">Winning EXTRA</span>
            <div class="balls">{win_slots}</div>
          </div>
          <div class="meta">your EXTRA numbers match in any order</div>
        </div>
        {cards}
      </section>""")

    warnings = ""
    if r.errors:
        items = "".join(f"<li>{escape(e)}</li>" for e in r.errors)
        warnings = f'<div class="warn"><strong>Skipped lines</strong><ul>{items}</ul></div>'
    if r.notes:
        items = "".join(f"<li>{escape(e)}</li>" for e in r.notes)
        warnings += f'<div class="warn"><strong>Notes</strong><ul>{items}</ul></div>'

    return f"""
<div class="draw-block{' multi' if multi else ''}">
  <header class="hero {hero_kind}">
    <div class="eyebrow">LOTTO MAX · Draw #{r.draw_no} · {escape(r.draw_date)}</div>
    <h1>{headline}</h1>
    <p>{subline}</p>
    <div class="stats">
      {stat('Lines checked', checked, f"{len(main_lines)} LottoMax · {len(extra_lines)} Extra")}
      {stat('Winning selections', wins, '', 'good' if wins else '')}
      {stat('Prizes', money(total), 'win-or-share amounts' if total else '', 'good' if total else '')}
      {stat('Best main match', f'{best_main}/7' if main_lines else '-')}
    </div>
  </header>
  {warnings}
  {''.join(sections)}
</div>"""


def tickets_block(tickets):
    rows = []
    for t in tickets:
        app = money(t.app_won) if t.app_won is not None else '<span class="dim">-</span>'
        ours = money(t.total) if t.total is not None else '<span class="dim">-</span>'
        if t.mismatch:
            check = badge("differs from app", "bad")
        elif t.app_won is not None:
            check = badge("matches app", "ok")
        else:
            check = ""
        if t.incomplete:
            check += badge(f"incomplete · {t.incomplete_reason}", "warn")
        src = {"ticket": "", "--date": " (--date)", "latest": " (latest draw - no date on image)"}
        rows.append(
            f'<tr class="{"win-row" if t.total else ""}"><td><strong>{escape(t.name)}</strong>'
            f'<div class="dim small">{escape(t.wager_id or "")}</div></td>'
            f'<td>{escape(t.draw)}<div class="dim small">{src.get(t.date_source, "")}</div></td>'
            f'<td class="r">{t.lines}</td><td class="r">{t.extras}</td>'
            f'<td class="r">{app}</td><td class="r"><strong>{ours}</strong></td><td>{check}</td></tr>')
    return f"""
  <section class="tickets">
    <div class="section-head">
      <h2><span class="num">★</span> Tickets</h2>
      <div class="table-wrap"><table>
        <thead><tr><th>Image</th><th>Draw</th><th class="r">Lines</th><th class="r">Extra</th>
        <th class="r">App says won</th><th class="r">We found</th><th></th></tr></thead>
        <tbody>{''.join(rows)}</tbody>
      </table></div>
    </div>
  </section>"""


def render(results, tickets=None):
    return page(render_content(results, tickets))


def render_content(results, tickets=None):
    """Everything inside <main>: overall summary, tickets table, legend, draws, footer."""
    results = results if isinstance(results, list) else [results]
    multi = len(results) > 1
    blocks = "".join(render_draw(r, multi) for r in results)
    if not results:
        blocks = '<p class="dim empty">No draws could be checked.</p>'

    overall = ""
    if multi:
        wins = sum(summarize(r)[0] for r in results)
        total = sum(summarize(r)[1] for r in results)
        lines = sum(len(r.main) + len(r.extra) for r in results)
        kind = "hero-win" if wins else ""
        overall = f"""
  <header class="hero overall {kind}">
    <div class="eyebrow">LOTTO MAX · {len(tickets or [])} ticket{'s' if len(tickets or []) != 1 else ''} · {len(results)} draw{'s' if len(results) != 1 else ''}</div>
    <h1>{'You have winning selections!' if wins else 'No winning matches'}</h1>
    <div class="stats">
      {stat('Lines checked', lines)}
      {stat('Winning selections', wins, '', 'good' if wins else '')}
      {stat('Prizes', money(total), '', 'good' if total else '')}
      {stat('Draws', len(results), ', '.join(escape(r.draw_date) for r in results))}
    </div>
  </header>"""

    first = results[0] if results else None
    source = (f'<div>Numbers file: <code>{escape(first.source_file)}</code></div>'
              if first and first.source_file else "")
    checked_at = first.checked_at if first else ""

    return f"""
  {overall}
  {tickets_block(tickets) if tickets else ''}
  <div class="legend">
    <span>{ball(7, 'hit', 'sm')} matched</span>
    <span>{ball(7, 'bonus', 'sm')} bonus matched</span>
    <span>{ball(7, 'near', 'sm')} on one of your lines</span>
    <span>{ball(7, '', 'sm')} no match</span>
  </div>
  {blocks}
  <footer>
    {source}
    <div>Checked {escape(checked_at)} · results from <a href="{SOURCE_PAGE}">PlayNow</a>.
    Always confirm with the official results.</div>
  </footer>"""


def page(body, title="Lotto Max Results", extra_css="", extra_head=""):
    """The standalone page around `body`. `title` is escaped; `extra_css` and
    `extra_head` (e.g. a <script>) are inserted as given."""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<style>{CSS}{extra_css}</style>{extra_head}
</head>
<body>
<main>{body}
</main>
</body>
</html>
"""


CSS = """
:root{
  --bg:#f4f5fb; --surface:#ffffff; --surface-2:#eef0f7; --text:#1b1d2a; --muted:#6b7085;
  --border:#dfe2ee; --accent:#4f46e5; --accent-2:#7c3aed;
  --gold-1:#ffe27a; --gold-2:#f5a623; --gold-text:#4a2f00;
  --purple-1:#c4b5fd; --purple-2:#7c3aed;
  --win-1:#1e40af; --win-2:#4f46e5;
  --good:#0f9d58; --good-bg:#e3f6ec; --warn-bg:#fff4e0; --warn-text:#8a5300;
  --shadow:0 1px 2px rgba(20,20,50,.06),0 8px 24px rgba(20,20,50,.06);
}
@media (prefers-color-scheme: dark){
  :root{
    --bg:#0f1020; --surface:#181a2e; --surface-2:#22253d; --text:#eceefb; --muted:#9aa0bd;
    --border:#2c3050; --accent:#8b83ff; --accent-2:#b58bff;
    --win-1:#3b4fd8; --win-2:#7b6dff;
    --good:#4ade80; --good-bg:#12321f; --warn-bg:#3a2a0c; --warn-text:#ffcf7a;
    --shadow:0 1px 2px rgba(0,0,0,.3),0 8px 24px rgba(0,0,0,.25);
  }
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);
  font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
main{max-width:960px;margin:0 auto;padding:24px 16px 48px}
a{color:var(--accent)}
code{font-size:12px;word-break:break-all}
.dim{color:var(--muted)}

/* hero */
.hero{border-radius:20px;padding:28px;color:#fff;box-shadow:var(--shadow);
  background:radial-gradient(1200px 400px at 0% 0%,#6d5dfc 0%,transparent 60%),
             linear-gradient(135deg,#1f2a6b,#3b1d6e)}
.hero-win{background:radial-gradient(900px 400px at 0% 0%,#ffd45c 0%,transparent 55%),
             linear-gradient(135deg,#b45309,#7c2d12)}
.eyebrow{font-size:12px;letter-spacing:.12em;text-transform:uppercase;opacity:.85;font-weight:600}
.hero h1{margin:6px 0 2px;font-size:30px;line-height:1.15}
.hero p{margin:0 0 20px;opacity:.85}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}
.stat{background:rgba(255,255,255,.12);border:1px solid rgba(255,255,255,.18);
  border-radius:14px;padding:12px 14px;backdrop-filter:blur(4px)}
.stat-label{font-size:12px;opacity:.8}
.stat-value{font-size:24px;font-weight:700;font-variant-numeric:tabular-nums}
.stat-sub{font-size:11px;opacity:.75}
.stat.good .stat-value{color:#d9ffe6}

.legend{display:flex;flex-wrap:wrap;gap:8px 18px;margin:18px 4px;color:var(--muted);font-size:13px}
.legend span{display:inline-flex;align-items:center;gap:6px}

/* balls */
.balls{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.ball{--s:40px;width:var(--s);height:var(--s);border-radius:50%;display:inline-grid;place-items:center;
  font-weight:700;font-size:15px;font-variant-numeric:tabular-nums;flex:none;
  background:var(--surface-2);color:var(--muted);border:1px solid var(--border)}
.ball.sm{--s:28px;font-size:12px}
.ball.hit{color:var(--gold-text);border-color:transparent;
  background:radial-gradient(circle at 32% 28%,#fff8d6 0 12%,var(--gold-1) 30%,var(--gold-2) 100%);
  box-shadow:0 0 0 3px rgba(245,166,35,.25),0 4px 10px rgba(245,166,35,.35)}
.ball.bonus{color:#fff;border-color:transparent;
  background:radial-gradient(circle at 32% 28%,#efe9ff 0 10%,var(--purple-1) 30%,var(--purple-2) 100%);
  box-shadow:0 0 0 3px rgba(124,58,237,.25)}
.ball.near{border:2px dashed var(--accent);color:var(--text)}
.ball.win,.ball.win-extra{color:#fff;border-color:transparent;
  background:radial-gradient(circle at 32% 28%,#dfe6ff 0 10%,var(--win-2) 35%,var(--win-1) 100%);
  box-shadow:0 4px 10px rgba(79,70,229,.3)}
.ball.win-extra{background:radial-gradient(circle at 32% 28%,#d6fff0 0 10%,#14b8a6 35%,#0f766e 100%)}
.ball.win-bonus{color:#fff;border-color:transparent;
  background:radial-gradient(circle at 32% 28%,#ffe3ec 0 10%,#f43f5e 35%,#be123c 100%)}
.plus{color:var(--muted);font-weight:700;margin:0 2px}
.slot{display:inline-flex;flex-direction:column;align-items:center;gap:2px}
.slot small{font-size:10px;color:var(--muted)}

/* sections */
section{margin-top:28px}
.section-head{background:var(--surface);border:1px solid var(--border);border-radius:16px;
  padding:16px 18px;box-shadow:var(--shadow);margin-bottom:12px}
.section-head h2{margin:0 0 10px;font-size:20px;display:flex;align-items:center;gap:10px}
.section-head .num{width:28px;height:28px;border-radius:8px;display:inline-grid;place-items:center;
  color:#fff;font-size:14px;background:linear-gradient(135deg,var(--accent),var(--accent-2))}
.draw-line{display:flex;flex-wrap:wrap;align-items:center;gap:10px 14px}
.label{font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);font-weight:600;min-width:120px}
.meta{margin-top:10px;font-size:13px;color:var(--muted)}

/* cards */
.card{position:relative;overflow:hidden;background:var(--surface);border:1px solid var(--border);
  border-radius:16px;padding:14px 16px;margin-bottom:10px;box-shadow:var(--shadow)}
.card.winner{border:2px solid var(--gold-2);
  background:linear-gradient(180deg,rgba(255,226,122,.18),transparent 60%),var(--surface)}
.win-tag{display:block;margin-top:4px;font-size:10px;font-weight:800;letter-spacing:.08em;white-space:nowrap;
  color:var(--gold-text);background:linear-gradient(135deg,var(--gold-1),var(--gold-2));
  border-radius:999px;padding:2px 7px}
.card-head{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
.line-no{font-weight:800;color:var(--muted);min-width:28px;text-align:center}
.card-head .balls{flex:1}
.score{text-align:right}
.score-num{font-size:20px;font-weight:800;font-variant-numeric:tabular-nums}
.pips{display:inline-flex;gap:3px}
.pips i{width:10px;height:6px;border-radius:3px;background:var(--surface-2);border:1px solid var(--border)}
.pips i.on{background:var(--gold-2);border-color:var(--gold-2)}

.sub-row{display:grid;grid-template-columns:120px 1fr auto;gap:12px;align-items:center;
  padding:8px 0 0;margin-top:8px;border-top:1px dashed var(--border)}
.sub-name{font-size:11px;font-weight:800;letter-spacing:.08em;color:var(--muted)}
.sub-name small{display:block;font-weight:500;letter-spacing:0}
.sub-name.maxmillions{color:#c2410c}
.sub-name.maxplus{color:var(--accent)}
.sub-name.extra{color:#0f766e}
.sub-body{display:flex;align-items:center;gap:10px;flex-wrap:wrap;min-width:0}
.set-no{font-size:12px;color:var(--muted);white-space:nowrap}
.badge{display:inline-block;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:700;white-space:nowrap}
.badge.muted{background:var(--surface-2);color:var(--muted)}
.badge.win{background:linear-gradient(135deg,var(--gold-1),var(--gold-2));color:var(--gold-text)}
.note{font-size:13px;color:var(--muted)}
.empty{padding:8px 4px}

/* all sets */
details.all-sets{background:var(--surface);border:1px solid var(--border);border-radius:14px;
  padding:10px 16px;margin-top:10px}
details.all-sets summary{cursor:pointer;font-weight:600;color:var(--accent)}
.set-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:6px 18px;margin-top:10px}
.set-row{display:flex;align-items:center;gap:8px}
.set-row .ball.sm{--s:26px}

.line-label{font-size:11px;font-weight:600;color:var(--muted);margin:-4px 0 6px;letter-spacing:.02em}
.draw-block.multi{margin-top:36px;padding-top:4px}
.draw-block.multi .hero{padding:22px 24px}
.draw-block.multi .hero h1{font-size:24px}
.hero.overall{margin-bottom:12px}
.hero.overall h1{margin-bottom:16px}
.tickets{margin-top:16px}
.table-wrap{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:14px}
th{font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);text-align:left;
  padding:6px 10px;border-bottom:1px solid var(--border);white-space:nowrap}
td{padding:10px;border-bottom:1px dashed var(--border);vertical-align:top}
tbody tr:last-child td{border-bottom:0}
tr.win-row td{background:rgba(255,226,122,.12)}
td.r,th.r{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.small{font-size:11px}
.badge.ok{background:var(--good-bg);color:var(--good)}
.badge.bad{background:#fde2e2;color:#b42318}
.badge.warn{background:var(--warn-bg);color:var(--warn-text)}
.badge+.badge{margin-left:6px}
.warn{background:var(--warn-bg);color:var(--warn-text);border-radius:12px;padding:12px 16px;margin-top:12px;overflow-wrap:anywhere}
.warn ul{margin:6px 0 0;padding-left:18px}
footer{margin-top:32px;font-size:12px;color:var(--muted);display:grid;gap:4px}

@media (max-width:700px){
  .stats{grid-template-columns:repeat(2,1fr)}
  .hero{padding:20px}
  .hero h1{font-size:24px}
  .ball{--s:34px;font-size:13px}
  .sub-row{grid-template-columns:1fr;gap:6px}
  .card-head{gap:10px}
  .card-head .balls{order:3;flex-basis:100%}
  .score{margin-left:auto}
  .label{min-width:0;flex-basis:100%}
  .tickets th:nth-child(3),.tickets td:nth-child(3),
  .tickets th:nth-child(4),.tickets td:nth-child(4){display:none}
  .tickets td,.tickets th{padding:8px 6px}
  .tickets td:first-child{overflow-wrap:anywhere}
}
"""
