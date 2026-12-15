"""HTML report of a verdict (P1-17), rendered from `verdict.json` and `equity.json` alone.

One self-contained page in French, light and dark, readable offline and printable: the ten
criteria first, then what supports them. Every figure of a chart is also in a table.
"""

from __future__ import annotations

import html
import json
import math
from collections.abc import Callable, Sequence
from datetime import date
from typing import Any

Json = dict[str, Any]
NNBSP = "\N{NARROW NO-BREAK SPACE}"
NBSP = "\N{NO-BREAK SPACE}"
MINUS = "\N{MINUS SIGN}"
TIMES = "\N{MULTIPLICATION SIGN}"
MONTH_DAYS = 365.25 / 12

PROFILES = {"constant_risk": "Risque constant", "defensive": "Défensif (paliers DD)"}
STATUS = {
    "met": ("\N{CHECK MARK}", "rempli", "good"),
    "not_met": ("\N{BALLOT X}", "non rempli", "critical"),
    "not_evaluated": ("\N{EN DASH}", "non évalué", "muted"),
}
OUTCOME = {
    "met": "Tous les critères sont remplis",
    "not_met": "Critères de D64 non remplis",
    "not_evaluated": "Critères de l'entraînement remplis, test à jouer",
}
OPERATORS = {">=": "≥", ">": ">", "<=": "≤"}
LEVELS = ("START", "DD1", "DD2", "DD3", "DD4")


# --- figures --------------------------------------------------------------------------------


def number(value: float | None, digits: int = 2, *, sign: bool = False) -> str:
    """French figures: 1 234,5 with a true minus sign."""
    if value is None:
        return "—"
    rounded = round(float(value), digits)
    text = f"{abs(rounded):,.{digits}f}".replace(",", NNBSP).replace(".", ",")
    prefix = MINUS if rounded < 0 else ("+" if sign and rounded > 0 else "")
    return prefix + text


def percent(value: float | None, digits: int = 1, *, sign: bool = False) -> str:
    return "—" if value is None else number(100.0 * value, digits, sign=sign) + NBSP + "%"


def in_r(value: float | None, digits: int = 3) -> str:
    return "—" if value is None else number(value, digits, sign=True) + NBSP + "R"


def day(value: str | date) -> str:
    d = value if isinstance(value, date) else date.fromisoformat(value)
    return f"{d.day:02d}/{d.month:02d}/{d.year}"


def measured(value: float | None, unit: str) -> str:
    """A value of a criterion in its unit."""
    if value is None:
        return "—"
    match unit:
        case "trades":
            return number(value, 0)
        case "r":
            return in_r(value)
        case "fraction":
            return percent(value)
        case "months":
            return number(value, 1) + NBSP + "mois"
        case _:
            return number(value, 2)


def threshold(c: Json) -> str:
    v = float(c["threshold"])
    match c["unit"]:
        case "trades":
            text = number(v, 0)
        case "r":
            text = number(v, 2 if v else 0) + NBSP + "R"
        case "fraction":
            text = percent(v, 0)
        case "months":
            text = number(v, 0) + NBSP + "mois"
        case _:
            text = number(v, 1)
    return f"{html.escape(OPERATORS[c['operator']])}{NBSP}{text}"


def table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """`rows` hold HTML already escaped."""
    head = "".join(f'<th scope="col">{html.escape(h)}</th>' for h in headers)
    body = "".join(
        f'<tr><th scope="row">{r[0]}</th>' + "".join(f"<td>{c}</td>" for c in r[1:]) + "</tr>"
        for r in rows
    )
    return (
        f'<div class="scroll"><table><thead><tr>{head}</tr></thead>'
        f"<tbody>{body}</tbody></table></div>"
    )


def _step(span: float, target: int) -> float:
    """A round step (1, 2, 2.5 or 5 x 10^n) giving at most `target` intervals."""
    raw = span / target
    power = 10.0 ** math.floor(math.log10(raw))
    return next((m * power for m in (1.0, 2.0, 2.5, 5.0) if m * power >= raw - 1e-12), 10 * power)


# --- histogram of the draws -----------------------------------------------------------------


def histogram(values: Sequence[float], mark: float) -> tuple[str, list[tuple[float, float, int]]]:
    """SVG of the distribution with the strategy as a reference line, and its bins."""
    low, high = min(*values, mark), max(*values, mark)
    step = _step(max(high - low, 0.02), 18)
    first = math.floor(low / step + 1e-9)
    last = max(math.floor(high / step + 1e-9), first) + 1
    counts = [0] * (last - first)
    for v in values:
        counts[min(max(math.floor(v / step + 1e-9) - first, 0), len(counts) - 1)] += 1
    bins = [((first + i) * step, (first + i + 1) * step, n) for i, n in enumerate(counts)]
    width, height, left, right, top, bottom = 720, 270, 44, 16, 34, 40
    plot_w, plot_h = width - left - right, height - top - bottom
    y_step = max(1.0, _step(max(counts), 4))
    y_top = math.ceil(max(counts) / y_step) * y_step

    def x(v: float) -> float:
        return left + (v / step - first) / (last - first) * plot_w

    def y(n: float) -> float:
        return top + plot_h * (1 - n / y_top)

    label = f"Distribution de l'espérance des tirages au hasard ; stratégie à {in_r(mark)}"
    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(label)}">']
    for i in range(round(y_top / y_step) + 1):
        n = i * y_step
        parts.append(
            f'<line class="{"grid" if i else "axis"}" x1="{left}" x2="{width - right}" '
            f'y1="{y(n):.1f}" y2="{y(n):.1f}"/>'
            f'<text x="{left - 8}" y="{y(n) + 4:.1f}" text-anchor="end">{number(n, 0)}</text>'
        )
    band = plot_w / len(bins)
    bar = min(24.0, band - 2)
    digits = 2 if step >= 0.01 else 3
    for a, b, count in bins:
        if not count:
            continue
        middle, h, y0 = (x(a) + x(b)) / 2, y(0) - y(count), y(0)
        r = min(4.0, h, bar / 2)
        x0, x1 = middle - bar / 2, middle + bar / 2
        tip = f"{count} tirages\nde {number(a, digits)} à {number(b, digits)} R"
        parts.append(
            f'<g class="hit" tabindex="0" data-tip="{html.escape(tip)}">'
            f'<rect class="target" x="{x(a):.1f}" y="{top}" width="{band:.1f}" '
            f'height="{plot_h}"/><path class="bar" d="M{x0:.1f} {y0:.1f}V{y0 - h + r:.1f}'
            f"Q{x0:.1f} {y0 - h:.1f} {x0 + r:.1f} {y0 - h:.1f}H{x1 - r:.1f}"
            f'Q{x1:.1f} {y0 - h:.1f} {x1:.1f} {y0 - h + r:.1f}V{y0:.1f}Z"/></g>'
        )
    every = max(1, math.ceil(len(bins) / 9))
    for i in range(0, len(bins) + 1, every):
        v = (first + i) * step
        parts.append(
            f'<text x="{x(v):.1f}" y="{height - bottom + 18}" text-anchor="middle">'
            f"{number(v, digits)}</text>"
        )
    at = x(mark)
    anchor, shift = ("end", -8) if at > width * 0.62 else ("start", 8)
    parts.append(
        f'<line class="ref" x1="{at:.1f}" x2="{at:.1f}" y1="{top - 24}" y2="{y(0):.1f}"/>'
        f'<text class="strong" x="{at + shift:.1f}" y="{top - 14}" text-anchor="{anchor}">'
        f"Stratégie {in_r(mark)}</text>"
        f'<text x="{left + plot_w / 2:.1f}" y="{height - 4}" text-anchor="middle">'
        "Espérance du tirage (R par trade)</text></svg>"
    )
    return "".join(parts), bins


# --- equity curve ---------------------------------------------------------------------------


def equity_chart(points: Sequence[Json], capital: float) -> str:
    if len(points) < 2:
        return ""
    width, height, left, right, top, bottom = 720, 290, 62, 78, 14, 30
    plot_w, plot_h = width - left - right, height - top - bottom
    own = [float(p["equity"]) for p in points]
    spy = [float(p["benchmark"]) for p in points]
    low, high = min(*own, *spy, capital), max(*own, *spy, capital)
    step = _step(max(high - low, 1.0), 5)
    floor, ceil = math.floor(low / step), math.ceil(high / step)
    ceil = max(ceil, floor + 1)

    def x(i: int) -> float:
        return left + plot_w * i / (len(points) - 1)

    def y(v: float) -> float:
        return top + plot_h * (1 - (v / step - floor) / (ceil - floor))

    def line(values: Sequence[float], css: str) -> str:
        d = "L".join(f"{x(i):.1f} {y(v):.1f}" for i, v in enumerate(values))
        return (
            f'<path class="{css}" d="M{d}"/><circle class="{css}-dot" '
            f'cx="{x(len(values) - 1):.1f}" cy="{y(values[-1]):.1f}" r="4"/>'
        )

    parts = [
        f'<svg id="equity" viewBox="0 0 {width} {height}" tabindex="0" role="img" '
        f'aria-label="Valeur du compte et de SPY, en dollars" data-left="{left}" '
        f'data-width="{plot_w}">'
    ]
    for i in range(floor, ceil + 1):
        v = i * step
        parts.append(
            f'<line class="grid" x1="{left}" x2="{width - right}" y1="{y(v):.1f}" '
            f'y2="{y(v):.1f}"/><text x="{left - 8}" y="{y(v) + 4:.1f}" text-anchor="end">'
            f"{number(v, 0)}</text>"
        )
    seen: set[str] = set()
    for i, p in enumerate(points):
        year = str(p["date"])[:4]
        if year not in seen:
            seen.add(year)
            parts.append(f'<text x="{x(i):.1f}" y="{height - 8}">{year}</text>')
    parts.append(
        f'<line class="ref" x1="{left}" x2="{width - right}" y1="{y(capital):.1f}" '
        f'y2="{y(capital):.1f}"/>'
    )
    parts.append(line(spy, "bench") + line(own, "own"))
    a, b = y(own[-1]), y(spy[-1])
    if abs(a - b) < 16:  # keep the two end labels apart
        middle = (a + b) / 2
        a, b = (middle - 8, middle + 8) if a <= b else (middle + 8, middle - 8)
    end_x = width - right + 10
    parts.append(
        f'<text class="strong" x="{end_x}" y="{a + 4:.1f}">Stratégie</text>'
        f'<text x="{end_x}" y="{b + 4:.1f}">SPY</text>'
        f'<line class="cross" x1="0" x2="0" y1="{top}" y2="{top + plot_h}"/></svg>'
    )
    return "".join(parts)


# --- page -----------------------------------------------------------------------------------

_STYLE = """
:root{color-scheme:light;--plane:#f9f9f9;--surface:#fff;--ink:#191919;--ink2:#666;
--grid:#e7e7e7;--axis:#c2c2c2;--series:#257de0;--other:#f47230;--good:#0aac23;
--critical:#dc3c3d;--ring:rgba(11,11,11,.1)}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--plane:#0b0b0b;--surface:#191919;
--ink:#efefef;--ink2:#9c9c9c;--grid:#303030;--axis:#474747;--series:#338ced;--other:#e76624;
--ring:rgba(255,255,255,.1)}}
*{box-sizing:border-box}
body{margin:0;background:var(--plane);color:var(--ink);
font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:60rem;margin:0 auto;padding:2.5rem 1rem 4rem}
h1{font-size:1.7rem;line-height:1.25;margin:0 0 .25rem}
h2{font-size:1.15rem;margin:2.5rem 0 .5rem}
p{margin:.4rem 0;max-width:46rem}.meta,figcaption,.note{color:var(--ink2);font-size:.88rem}
.outcome{margin:1.25rem 0;padding:1rem 1.25rem;background:var(--surface);
border:1px solid var(--ring);border-radius:10px}
.outcome strong{font-size:1.2rem}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;margin:.6rem 0;background:var(--surface);
font-variant-numeric:tabular-nums}
th,td{padding:.45rem .7rem;border-bottom:1px solid var(--grid);text-align:right;
vertical-align:top}
thead th{color:var(--ink2);font-weight:500;font-size:.85rem}
tbody th{font-weight:400}th:first-child{text-align:left}
.status{white-space:nowrap;font-weight:600}.status i{font-style:normal;margin-right:.35em}
.good i{color:var(--good)}.critical i{color:var(--critical)}.muted{color:var(--ink2)}
figure{margin:.8rem 0;padding:1rem;background:var(--surface);border:1px solid var(--ring);
border-radius:10px}
svg{display:block;width:100%;height:auto;overflow:visible;outline-offset:4px}
svg text{fill:var(--ink2);font-size:12px;font-variant-numeric:tabular-nums}
svg text.strong{fill:var(--ink);font-weight:600}
.grid{stroke:var(--grid)}.axis{stroke:var(--axis)}
.ref{stroke:var(--ink2);stroke-width:1.5;stroke-dasharray:6 4}
.bar{fill:var(--series)}.target{fill:transparent}.hit:hover .bar,.hit:focus .bar{opacity:.75}
.hit{outline:none}.hit:focus-visible .target{stroke:var(--ink2)}
.own,.bench{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.own{stroke:var(--series)}.bench{stroke:var(--other)}
.own-dot{fill:var(--series);stroke:var(--surface);stroke-width:2}
.bench-dot{fill:var(--other);stroke:var(--surface);stroke-width:2}
.cross{stroke:var(--axis);visibility:hidden}
#tip{position:fixed;pointer-events:none;display:none;padding:.4rem .6rem;border-radius:6px;
background:var(--ink);color:var(--plane);font-size:.82rem;white-space:pre}
details{margin:.4rem 0}summary{cursor:pointer;color:var(--ink2)}
li{margin:.3rem 0;max-width:46rem}
@media print{body{background:#fff}figure,.outcome{break-inside:avoid}}
"""

_SCRIPT = """
const tip=document.getElementById('tip');
const show=(t,x,y)=>{tip.textContent=t;tip.style.display='block';
tip.style.left=Math.max(4,Math.min(x+14,innerWidth-tip.offsetWidth-8))+'px';
tip.style.top=Math.max(4,y-tip.offsetHeight-8)+'px'};
const hide=()=>{tip.style.display='none'};
for(const g of document.querySelectorAll('.hit')){
g.addEventListener('pointermove',e=>show(g.dataset.tip,e.clientX,e.clientY));
g.addEventListener('pointerleave',hide);g.addEventListener('blur',hide);
g.addEventListener('focus',()=>{const b=g.getBoundingClientRect();show(g.dataset.tip,b.x,b.y+60)})}
const svg=document.getElementById('equity');
if(svg){const pts=JSON.parse(document.getElementById('points').textContent);
const left=+svg.dataset.left,width=+svg.dataset.width,cross=svg.querySelector('.cross');
const usd=v=>Math.round(v).toLocaleString('fr-FR')+' $';let at=pts.length-1;
const put=(i,y)=>{at=Math.max(0,Math.min(pts.length-1,i));const b=svg.getBoundingClientRect();
const k=b.width/svg.viewBox.baseVal.width,x=left+width*at/(pts.length-1),p=pts[at];
cross.setAttribute('x1',x);cross.setAttribute('x2',x);cross.style.visibility='visible';
show(p[0].split('-').reverse().join('/')+'\\n'+usd(p[1])+'  Stratégie\\n'+usd(p[2])+'  SPY',
b.x+x*k,y??b.y+80)};
svg.addEventListener('pointermove',e=>{const b=svg.getBoundingClientRect();
const x=(e.clientX-b.x)*svg.viewBox.baseVal.width/b.width;
put(Math.round((x-left)/width*(pts.length-1)),e.clientY)});
const off=()=>{hide();cross.style.visibility='hidden'};
svg.addEventListener('pointerleave',off);svg.addEventListener('blur',off);
svg.addEventListener('focus',()=>put(at));
svg.addEventListener('keydown',e=>{const s=e.key==='ArrowRight'?5:e.key==='ArrowLeft'?-5:0;
if(s){e.preventDefault();put(at+s)}})}
"""


def _status(value: str) -> str:
    icon, label, css = STATUS[value]
    return f'<span class="status {css}"><i aria-hidden="true">{icon}</i>{label}</span>'


def _profile(name: str) -> str:
    return PROFILES.get(name, html.escape(name))


def _head(v: Json) -> list[str]:
    judged = [c for c in v["criteria"] if c["status"] != "not_evaluated"]
    missed = [str(c["id"]) for c in judged if c["status"] == "not_met"]
    sentence = f"{len(judged) - len(missed)} critères remplis sur {len(judged)} évalués."
    if missed:
        sentence += f" Non remplis : {', '.join(missed)}."
    if len(judged) < len(v["criteria"]):
        sentence += " Le critère 10 (période de test) n'a pas été joué."
    strategy = v["strategy"]
    return [
        f"<h1>Verdict {html.escape(strategy['id'])} v{html.escape(strategy['version'])}</h1>",
        f'<p class="meta">Entraînement du {day(v["period"]["start"])} au '
        f"{day(v['period']['end'])}, capital {number(v['capital'], 0)}{NBSP}USD, profil "
        f"«{NBSP}{_profile(v['profile']).lower()}{NBSP}» (D77), net de coûts. "
        f"Run {html.escape(v['run_id'])}, hash {html.escape(strategy['hash'][:12])}, commit "
        f"{html.escape(str(v['git_commit'])[:12])}, graine {v['seed']}.</p>",
        f'<div class="outcome"><strong>{OUTCOME[v["outcome"]]}</strong>'
        f"<p>{sentence} D64 demande que les dix soient remplis, sans changer un seuil après "
        "coup.</p></div>",
    ]


def _criteria(v: Json) -> list[str]:
    companion = v["companion"] is not None
    headers = ["Critère", "Valeur mesurée", "Seuil", "Résultat"]
    if companion:
        headers.append("Défensif (comparaison)")
    rows: list[list[str]] = []
    for c in v["criteria"]:
        row = [
            f"{c['id']}. {html.escape(c['label'])}",
            measured(c["value"], c["unit"]),
            threshold(c),
            _status(c["status"]),
        ]
        if companion:
            row.append(f'<span class="muted">{measured(c["companion_value"], c["unit"])}</span>')
        rows.append(row)
    out = ["<h2>Les dix critères de D64</h2>", table(headers, rows)]
    if companion:
        out.append(
            '<p class="note">Le verdict porte sur le profil de référence. Le profil défensif est '
            "mesuré à côté (EXE-008). L'entrée au hasard n'est jouée que pour le profil de "
            "référence.</p>"
        )
    return out


def _uncertainty(v: Json) -> list[str]:
    e = float(v["metrics"]["expectancy_r"])
    trade, month, without = v["interval"]["by_trade"], v["interval"]["by_month"], v["without_best"]

    def row(label: str, pair: Json | None) -> list[str]:
        return [label, in_r(pair["low"]) if pair else "—", in_r(pair["high"]) if pair else "—"]

    removed = ", ".join(in_r(x, 1) for x in without["removed_r"])
    return [
        "<h2>Espérance et incertitude</h2>",
        f"<p>Espérance mesurée : <strong>{in_r(e)}</strong> par trade, sur "
        f"{v['metrics']['trades']} trades.</p>",
        table(
            [f"Intervalle à 95{NBSP}%", "Borne basse", "Borne haute"],
            [
                row("Trades tirés un par un (critère 3)", trade),
                row("Mois d'entrée tirés en bloc (information)", month),
            ],
        ),
        f"<p>Sans les {without['removed']} meilleurs trades, l'espérance est de "
        f"<strong>{in_r(without['expectancy_r'])}</strong>. Trades retirés : {removed}.</p>",
    ]


def _random(v: Json) -> list[str]:
    r = v["random_entry"]
    drawn = r["random_open"]
    svg, bins = histogram(drawn["expectancies_r"], float(v["metrics"]["expectancy_r"]))
    digits = 2 if bins[0][1] - bins[0][0] >= 0.01 - 1e-12 else 3

    def row(label: str, d: Json) -> list[str]:
        q = d["quantiles_r"]
        return [
            label,
            percent(d["beaten"]),
            in_r(d["mean_expectancy_r"]),
            f"{in_r(q['p5'])} à {in_r(q['p95'])}",
            number(d["median_trades"], 0),
        ]

    return [
        "<h2>Entrée au hasard (D67)</h2>",
        f"<p>La stratégie fait mieux que <strong>{percent(drawn['beaten'])}</strong> des "
        f"{drawn['draws']} tirages. Même liste ACTIONNABLE, jour tiré au sort dans la fenêtre de "
        f"validité, entrée à l'Open de 09:35, stop à {number(r['k_atr'], 3)} ATR14 de l'entrée, "
        "gestion et portefeuille identiques.</p>",
        f"<figure>{svg}<figcaption>Nombre de tirages par tranche d'espérance. Trait pointillé : "
        "la stratégie.</figcaption></figure>",
        "<details><summary>Tableau de la distribution</summary>"
        + table(
            ["Espérance (R)", "Tirages"],
            [[f"{number(a, digits)} à {number(b, digits)}", str(n)] for a, b, n in bins],
        )
        + "</details>",
        table(
            ["Référence", "Tirages battus", "Espérance moyenne", "De 5 à 95 %", "Trades (médiane)"],
            [
                row("Open de 09:35 (critère 9)", drawn),
                row("Premier déclenchement du jour tiré (information)", r["first_trigger"]),
            ],
        ),
    ]


def _stress(v: Json) -> list[str]:
    companion = v["companion"] is not None
    headers = ["Coûts", "Trades", "Espérance", "Profit factor", "Mêmes trades (information)"]
    if companion:
        headers.append("Défensif (trades)")
    rows: list[list[str]] = []
    for s in v["stress"]:
        row = [
            f"{TIMES}{number(s['multiplier'], 0)}",
            str(s["trades"]),
            in_r(s["expectancy_r"]),
            number(s["profit_factor"], 2),
            in_r(s["same_trades"]["expectancy_r"]),
        ]
        if companion:
            second = s["companion"]
            row.append(f"{in_r(second['expectancy_r'])} ({second['trades']})" if second else "—")
        rows.append(row)
    return [
        "<h2>Stress des coûts (EXE-004)</h2>",
        table(headers, rows),
        '<p class="note">Commissions et slippage multipliés, chemins de prix inchangés. La passe C '
        "est rejouée avec ces coûts : le contrôle des 20 % peut refuser des trades (critère 5). "
        "La colonne «\N{NO-BREAK SPACE}mêmes trades\N{NO-BREAK SPACE}» garde les trades et les "
        "quantités du run et ne change que leurs coûts.</p>",
    ]


def _account(v: Json, points: Sequence[Json]) -> list[str]:
    m, water = v["metrics"], v["underwater"]
    text = f"<p>Drawdown maximal : <strong>{percent(abs(m['max_drawdown']))}</strong>"
    if m.get("max_drawdown_date"):
        text += f", atteint le {day(m['max_drawdown_date'])}"
    text += "."
    if water:
        back = (
            f"avec un retour au sommet le {day(water['end'])}"
            if water["recovered"]
            else f"sans retour au sommet au {day(water['end'])}"
        )
        text += (
            " Plus longue période sous l'eau : <strong>"
            f"{number(water['days'] / MONTH_DAYS, 1)} mois</strong>, depuis le "
            f"{day(water['start'])}, {back}."
        )
    out = ["<h2>Compte et drawdown</h2>", text + "</p>"]
    chart = equity_chart(points, float(v["capital"]))
    if chart:
        out.append(
            f"<figure>{chart}<figcaption>Valeur du compte en dollars à chaque clôture, et même "
            "capital placé sur SPY. Trait pointillé : capital de départ. Rendements par année "
            "dans le tableau plus bas.</figcaption></figure>"
        )
    return out


_LINES: tuple[tuple[str, Callable[[Json], str]], ...] = (
    ("Trades", lambda x: number(x["trades"], 0)),
    ("Trades par mois", lambda x: number(x["trades_per_month"], 2)),
    ("Espérance", lambda x: in_r(x["expectancy_r"])),
    ("Taux de réussite", lambda x: percent(x["win_rate"])),
    ("Gain moyen", lambda x: in_r(x["avg_win_r"], 2)),
    ("Perte moyenne", lambda x: in_r(x["avg_loss_r"], 2)),
    ("Profit factor", lambda x: number(x["profit_factor"], 2)),
    ("Rendement annualisé", lambda x: percent(x["cagr"], sign=True)),
    ("Drawdown maximal", lambda x: percent(abs(x["max_drawdown"]))),
    ("Sharpe", lambda x: number(x["sharpe"], 2)),
    ("Sortino", lambda x: number(x["sortino"], 2)),
    ("Exposition moyenne", lambda x: percent(x["exposure"])),
    ("Durée moyenne (séances)", lambda x: number(x["avg_holding_sessions"], 1)),
    ("Coût par trade", lambda x: number(x["cost_per_trade"], 2) + NBSP + "USD"),
)


def _profiles(v: Json) -> list[str]:
    m, companion = v["metrics"], v["companion"]
    other = None if companion is None else companion["metrics"]
    rows = [[label, f(m), *([f(other)] if other else [])] for label, f in _LINES]
    bench = m.get("benchmark")
    if bench:
        name = f"Rendement annualisé de {html.escape(bench['symbol'])}"
        rows.append([name, percent(bench["cagr"], sign=True), *(["—"] if other else [])])
    headers = ["Mesure", _profile(v["profile"]), *(["Défensif (comparaison)"] if other else [])]
    out = [f"<h2>Mesures {'des deux profils' if other else 'du run'}</h2>", table(headers, rows)]
    if companion:
        levels: dict[str, int] = companion["sessions_by_level"]
        total = sum(levels.values()) or 1
        out.append(
            table(
                ["Palier du profil défensif", "Séances", "Part"],
                [
                    [k, number(levels.get(k, 0), 0), percent(levels.get(k, 0) / total)]
                    for k in LEVELS
                ],
            )
        )
        out.append(
            '<p class="note">Trades à blanc du profil défensif (D76) : '
            f"{number(companion['shadow_trades'], 0)}.</p>"
        )
    return out


def _breakdown(v: Json) -> list[str]:
    years = [
        [
            str(y["year"]),
            str(y["trades"]),
            percent(y["win_rate"]),
            in_r(y["expectancy_r"]),
            percent(y["return"], sign=True),
            percent(abs(y["max_drawdown"])),
        ]
        for y in v["by_year"]
    ]
    regimes = [
        [
            number(y["size_multiplier"], 2),
            str(y["trades"]),
            percent(y["win_rate"]),
            in_r(y["expectancy_r"]),
        ]
        for y in v["by_regime"]
    ]
    return [
        "<h2>Par année</h2>",
        table(["Année", "Trades", "Réussite", "Espérance", "Rendement", "Drawdown max"], years),
        "<h2>Par régime (multiplicateur SA à l'entrée)</h2>",
        table(["Multiplicateur", "Trades", "Réussite", "Espérance"], regimes),
    ]


def _readings(v: Json) -> str:
    samples = number(v["interval"]["samples"], 0)
    block = v["random_entry"]["valid_sessions"]
    items = (
        f"Intervalle : bootstrap par percentiles, {samples} rééchantillonnages des trades, graine "
        "du run.",
        "Coûts doublés : passe C rejouée, dimensionnement et contrôle des coûts compris.",
        f"Fenêtre de validité : blocs de {block} séances consécutives de candidature. Un rang est "
        "tiré dans chaque bloc. Si le titre n'est pas ACTIONNABLE ce jour-là, il n'y a pas "
        "d'entrée.",
        "Sous l'eau : du sommet au retour au sommet, en dates de calendrier. Une période non "
        "terminée compte jusqu'à la fin de l'entraînement.",
        "Meilleurs trades : les plus forts en R.",
    )
    return (
        "<h2>Lectures fixées avant le calcul (ADR 0029)</h2><ul>"
        + "".join(f"<li>{i}</li>" for i in items)
        + "</ul>"
    )


def render(v: Json, points: Sequence[Json]) -> str:
    """The page of a verdict; `points`: the items of `equity.json`."""
    body = [
        *_head(v),
        *_criteria(v),
        *_uncertainty(v),
        *_random(v),
        *_stress(v),
        *_account(v, points),
        *_profiles(v),
        *_breakdown(v),
        _readings(v),
    ]
    data = json.dumps(
        [[str(p["date"]), round(p["equity"], 2), round(p["benchmark"], 2)] for p in points],
        separators=(",", ":"),
    )
    title = f"Verdict {v['strategy']['id']} v{v['strategy']['version']}"
    return (
        '<!DOCTYPE html>\n<html lang="fr"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{html.escape(title)}</title><style>{_STYLE}</style></head><body><main>"
        + "\n".join(body)
        + '</main><div id="tip" role="status"></div><script type="application/json" id="points">'
        f"{data}</script><script>{_SCRIPT}</script></body></html>\n"
    )
