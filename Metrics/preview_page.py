# Guy, Dec 3: "build a new version of the Social Report site... a streamlined version", reached from a "new site preview" pill.
# The preview is the same page (same numbers, same charts, same pop-ups) rearranged: a week-vs-week summary on top, then
# money, retention, ads, players, App Store search, social; History and other detail folded away. Order comes from what Guy
# checks most across the Beaker Lab sessions (revenue first, then D1 / players / downloads, ads and reward videos, search, views).
import datetime as dt
import html
import json

PILL_CSS = (".npill{display:inline-flex;align-items:center;gap:6px;height:30px;padding:0 14px;border-radius:15px;background:#2A78D6;color:#fff !important;"
            "font-size:13px;font-weight:600;text-decoration:none;white-space:nowrap;margin-right:6px} .npill:hover{filter:brightness(1.08)}")


def pill(href, text):
    return f"<style>{PILL_CSS}</style><a class='npill' href='{href}'>{html.escape(text)}</a>"


def _days(end, n):
    return [(end - dt.timedelta(days=i)).isoformat() for i in range(n)]


def _last_full(vals, today):
    """Latest day before today that has a value (Apple / AdMob post yesterday late some mornings)."""
    d = today - dt.timedelta(days=1)
    for _ in range(4):
        if vals.get(d.isoformat()) is not None:
            return d
        d -= dt.timedelta(days=1)
    return None


def _wk(vals, today):
    """(this 7 days, the 7 before, end day) for a {day: number} dict, complete days only."""
    end = _last_full(vals, today)
    if not end:
        return None
    a = [vals.get(k) for k in _days(end, 7)]
    b = [vals.get(k) for k in _days(end - dt.timedelta(days=7), 7)]
    if any(v is None for v in a):
        return None
    return sum(a), (sum(b) if all(v is not None for v in b) else None), end


def _chg(cur, old, pts=False):
    if cur is None or old is None:
        return ""
    if pts:
        d = cur - old
        if abs(d) < 0.05:
            return "<small class='nf0'>same as week before</small>"
        return f"<small class='{'nup' if d > 0 else 'ndn'}'>{'▲' if d > 0 else '▼'} {abs(d):.1f} pts vs week before</small>"
    if not old:
        return ""
    p = (cur - old) / old * 100
    if abs(p) < 0.5:
        return "<small class='nf0'>same as week before</small>"
    return f"<small class='{'nup' if p > 0 else 'ndn'}'>{'▲' if p > 0 else '▼'} {abs(p):.0f}% vs week before</small>"


def summary(money, installs, ret, game, labels, series, plat, today, est=None, mt=None):
    """The six summary tiles: last 7 complete days vs the 7 before. Every number comes from the same data as the main page."""
    T = []
    ts = today.isoformat()
    so = lambda v: f"Today so far: <b>{v}</b>"   # Guy, Dec 3: "yes, add it": each card also shows today, so it moves during the day
    md = lambda d: f"{d.month}/{d.day}"
    rng = lambda e: f"{md(e - dt.timedelta(days=6))}–{md(e)}"
    earn = {k: ((m or {}).get("ads") or 0) + ((m or {}).get("iap") or 0) if (m or {}).get("ads") is not None else None for k, m in (money or {}).items()}
    w = _wk(earn, today)
    if w:
        y = earn.get(w[2].isoformat())
        T.append(("earn", f"${w[0]:,.3f}", f"Earned {rng(w[2])}", _chg(w[0], w[1]), so(f"${(mt if mt is not None else (earn.get(ts) or 0)):,.3f}")))
    w = _wk({k: v for k, v in (installs or {}).items()}, today)
    if w:
        y = installs.get(w[2].isoformat())
        T.append(("dl", f"{w[0]:,}", f"Downloads {rng(w[2])}", _chg(w[0], w[1]), so(f"~{(est or {})[ts]:,}") if ts in (est or {}) else f"{y:,} on {md(w[2])}"))
    try:
        dd = json.loads((ret or {}).get("d1days") or "{}")
    except Exception:
        dd = {}
    ks = sorted(dd)
    if len(ks) >= 7:
        r = lambda kk: (sum(dd[k][1] for k in kk) / sum(dd[k][0] for k in kk) * 100) if sum(dd[k][0] for k in kk) else None
        cur, old = r(ks[-7:]), (r(ks[-14:-7]) if len(ks) >= 14 else None)
        if cur is not None:
            T.append(("d1", f"{cur:.1f}%", "Day-1 return", _chg(cur, old, pts=True), f"{sum(dd[k][0] for k in ks[-7:]):,} new players, last 7 start days"))
    D = (game or {}).get("daily") or {}
    pv = {k: (v or {}).get("players") for k, v in D.items()}
    w = _wk(pv, today)
    if w:
        T.append(("pl", f"{w[0] / 7:,.0f}", "Players per day", _chg(w[0], w[1]), so(f"{pv[ts]:,}") if pv.get(ts) is not None else f"average {rng(w[2])}"))
    rv = {k: (m or {}).get("rwd") for k, m in (money or {}).items()}
    w = _wk(rv, today)
    if w:
        T.append(("rw", f"{w[0]:,}", f"Reward videos {rng(w[2])}", _chg(w[0], w[1]), so(f"{rv[ts]:,}") if rv.get(ts) is not None else f"{rv.get(w[2].isoformat()):,} on {md(w[2])}"))
    if labels and all(len(series.get(p) or []) >= 15 for p in plat):
        tot = [sum((series[p][i] or 0) for p in plat) for i in range(-15, 0)]
        T.append(("vw", f"{sum(tot[7:14]):,}", f"Social views {rng(today - dt.timedelta(days=1))}", _chg(sum(tot[7:14]), sum(tot[0:7])), so(f"+{tot[14]:,}")))
    return T


CSS = """<style>
body.np .bar,body.np .day,body.np .dayspacer,body.np #g,body.np h2.ph:not(#sec-history),body.np .np-hide{display:none !important}
body.np main{padding-top:10px}
.nph{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin:4px 0 14px}
.nph h1{font-size:22px;font-weight:600;margin:0;letter-spacing:-.01em} .nph small{display:block;color:var(--muted);font-size:13px;font-weight:400;margin-top:2px}
.nk{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin:0 0 8px}
.nk .t{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 14px;display:flex;flex-direction:column;gap:2px;cursor:default;text-align:left;font:inherit;color:inherit}
.nk a.t{text-decoration:none;cursor:pointer} .nk a.t:hover{border-color:#2A78D6}
.nk b{font-size:26px;font-weight:600;font-variant-numeric:tabular-nums;line-height:1.15} .nk span{font-size:13px;color:var(--ink2)}
.nk small{font-size:12px;color:var(--muted)} .nk small b{font-size:12px;font-weight:600;color:var(--ink2)} .nk small.nup{color:#1E9E55;font-weight:600} .nk small.ndn{color:#E5484D;font-weight:600}
.ns2{font-size:20px;font-weight:600;margin:34px 0 4px;padding-top:16px;border-top:1px solid var(--line)} .ns2:first-of-type{border-top:0}
body.np h2.sh:not(.ns2){font-size:16px;font-weight:500;margin:18px 0 4px;border:0;padding:0} body.np h2.sh .totop{display:none}
body.np p.sub{display:none} body.np p.sub:has(.gctl),body.np p.sub.gempty{display:block;margin:0 0 6px}
.npd{margin:30px 0 10px;border-top:1px solid var(--line);padding-top:14px} .npd>summary{cursor:pointer;font-size:16px;font-weight:600;color:var(--ink2);list-style:none}
.npd>summary::before{content:'▸ ';color:var(--muted)} .npd[open]>summary::before{content:'▾ '}
@media (max-width:700px){.nk{grid-template-columns:1fr 1fr;gap:8px}.nk b{font-size:22px}.nk .t{padding:10px 12px}.ns2{font-size:18px;margin-top:26px}}
</style>"""

# Sections in the new order: (title, [blocks]); a block is the main page's heading (h2 id, h2/h3 text start, or element id) plus what follows it.
JS = r"""<script>(() => {
document.body.classList.add('np');
const M = document.querySelector('main'), G = document.querySelector('.gcard');
const kids = el => [...el.children].filter(c => !['SCRIPT','STYLE','TEMPLATE'].includes(c.tagName));
// one block = a heading + its siblings up to the next heading (in main or in the Game Analytics card)
function block(test, inGame) {
  const P = inGame ? G : M; if (!P) return null;
  const all = kids(P), i = all.findIndex(test); if (i < 0) return null;
  const out = [all[i]];
  for (let j = i + 1; j < all.length && !all[j].matches('h2,h3,.qs,#rwpop,.gst'); j++) out.push(all[j]);
  return out;
}
const h = (tag, txt) => c => c.matches(tag) && c.textContent.trim().startsWith(txt);
const W = (title, parts, game) => { const s = document.createElement('section'); s.className = 'nps';
  if (title) { const t = document.createElement('h2'); t.className = 'ns2'; t.textContent = title; s.appendChild(t); }
  let box = s; if (game) { box = document.createElement('section'); box.className = 'gcard'; s.appendChild(box); }
  parts.filter(Boolean).forEach(p => p.forEach(n => box.appendChild(n))); return s; };
const filt = G ? [kids(G).find(c => c.matches('p.sub'))].filter(Boolean) : [];
const gst = G ? [kids(G).find(c => c.matches('h3') && c.textContent.startsWith('Game stats')), ...kids(G).filter(c => c.matches('.gst,#rwpop'))].filter(Boolean) : null;
const S = [
  W(null, [block(c => c.id === 'sec-sources')]),
  W('Retention', [block(c => c.id === 'd1t', 1), block(h('h3', 'Day-1 return by version'), 1), G && [G.querySelector('#quiet')].filter(Boolean)], 1),
  W('Ads and reward videos', [block(h('h3', 'Rewarded videos per day'), 1), block(h('h3', 'Reward videos by version'), 1)], 1),
  W('Players and levels', [filt, gst, block(h('h3', 'How far players get'), 1), block(h('h3', 'Win rate per level'), 1), block(h('h3', 'Players per day'), 1), G && [G.querySelector('#rngg'), G.querySelector('#rnggl')].filter(Boolean)], 1),
  W(null, [block(c => c.id === 'sec-search')]),
  W('Social views', [block(h('h2', 'Views gained per day')), block(c => c.id === 'sec-videos'), [M.querySelector('#more')].filter(Boolean)]),
];
const K = document.querySelector('.nph'), N = document.querySelector('.nk');
['sec-sources', 'sec-search'].forEach(i => { const e = document.getElementById(i); if (e) e.classList.add('ns2'); });
let at = N || K; S.forEach(s => { at.after(s); at = s; });
const hist = block(c => c.id === 'sec-history');
if (hist) { const d = document.createElement('details'); d.className = 'npd'; d.innerHTML = '<summary>History</summary>'; hist.forEach(n => d.appendChild(n)); at.after(d); at = d; }
// what's left of the old layout (old Game Analytics header, empty card) stays hidden
kids(M).forEach(c => { if (!c.closest('.nps,.npd') && !c.matches('.nph,.nk,.bar,.day,.dv,#cmap,#rmap,#earn,.cmo,.ctt,.cmtt')) c.classList.add('np-hide'); });
// summary tiles open the same pop-ups as the main page (earnings: the .eclick handler; downloads: the world map)
document.querySelectorAll(".nk a.t[data-k='dl']").forEach(a => a.addEventListener('click', e => { e.preventDefault(); if (window.openCMap) window.openCMap(); }));
window.dispatchEvent(new Event('resize'));
})();</script>"""


def build(doc, tiles, stamp, back_href):
    """The preview page: the main page's HTML + the summary on top + the script that moves sections into the new order."""
    tl = "".join(
        (f"<a class='t{' eclick' if k == 'earn' else ''}' href='#' data-k='{k}'>" if k in ("dl", "earn") else "<div class='t'>")
        + f"<b>{html.escape(v)}</b><span>{html.escape(lab)}</span>{chg}<small>{sub}</small>"
        + ("</a>" if k in ("dl", "earn") else "</div>")
        for k, v, lab, chg, sub in tiles)
    head = (f"<div class='nph'><h1>Beaker Lab<small>Updated {html.escape(stamp)} · each card: last 7 full days vs the 7 before</small></h1>"
            f"{pill(back_href, 'Current site')}</div><div class='nk'>{tl}</div>")
    doc = doc.replace("</head>", CSS + "</head>", 1)
    doc = doc.replace("<body><main>", "<body><main>" + head, 1)
    doc = doc.replace("</body></html>", JS + "</body></html>", 1)
    doc = doc.replace("<title>", "<title>Preview · ", 1)
    return doc
