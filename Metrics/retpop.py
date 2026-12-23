"""Pinned-card pop-ups added Dec 5, 2026 (Guy):
- terms_html(): US App Store search-terms table with emoji changes, shown inside the ratings pop-up
  ("add this to the social report as a pop up on the app store ratings pop up").
  Data: Metrics/terms-cache.json, written by ~/Developer/Beaker Lab/tools/terms-rank.py (3, 7 AM, 1, 7 PM ET).
- ret_html(RET, GAME): retention pop-up opened by the D-1 badge ("charts for retention in a pop up when
  clicking D1 retention. We need a D7 and any other relevant charts").
  Day-1 = RET d1days (same numbers as the D-1 badge); Day-7 = game tiles all / last|all d7d; same method:
  new players who started level 1 on day one.
"""
import datetime as dt, html, json, os

HERE = os.path.dirname(os.path.abspath(__file__))
TERMS = os.path.join(HERE, "terms-cache.json")


def _esc(s):
    return html.escape(str(s), quote=True)


def terms_html():
    try:
        c = json.load(open(TERMS))
    except Exception:
        return ""
    rows = c.get("rows") or []
    if not rows:
        return ""
    small = lambda d, old: d <= 2 or d < 0.05 * old   # Guy, Dec 5: blue/yellow for small moves (2 spots or less, or under 5% of the old rank)
    up = sup = down = sdown = same = new = lost = 0
    out = []
    # Guy, Dec 23: "move the game specific search terms to the bottom of the list in a separate section ... Do not count game specific search terms in the rankings summary"
    game = set(c.get("game") or [])
    gout = []
    def k(r):
        return (r[1] is None, r[1] if isinstance(r[1], int) else 999, r[0])
    for t, now, before in sorted(rows, key=k):
        g = t in game
        cnt = (up, sup, down, sdown, same, new, lost)
        if now == "ERR":
            em, ch = "⚠️", "not read"
        elif now is not None and before is None:
            em, ch = "🆕", "new"; new += 1
        elif now is None and before is not None:
            em, ch = "❌", "dropped out"; lost += 1
        elif now is None:
            em, ch = "⚫", ""   # Guy, Dec 16: "not in top 250" is implied by the — rank
        elif now < before:
            if small(before - now, before): em, ch = "🔵▲", f"{before - now}"; sup += 1
            else: em, ch = "🟢▲", f"{before - now}"; up += 1
        elif now > before:
            if small(now - before, before): em, ch = "🟡▼", f"{now - before}"; sdown += 1
            else: em, ch = "🔴▼", f"{now - before}"; down += 1
        else:
            em, ch = "⚪", ""; same += 1
        f = lambda r: "—" if r is None else ("?" if r == "ERR" else f"#{r}")
        if g:
            up, sup, down, sdown, same, new, lost = cnt   # other games' names: shown below, not counted
        (gout if g else out).append(f"<tr><td>{em}</td><td class='tmt'>{_esc(t)}</td><td class='tmn'><b>{f(now)}</b></td><td class='tmn'>{f(before)}</td><td class='tmn tmc'>{ch}</td></tr>")
    summ = f"🟢▲ {up} · 🔵▲ {sup} · ⚪ {same} · 🟡▼ {sdown} · 🔴▼ {down}" + (f" · 🆕 {new}" if new else "") + (f" · ❌ {lost}" if lost else "")   # Guy, Dec 5: legend = icons + counts only
    at = c.get("at") or ""   # Guy, Dec 11: header time stamp = when the search ranks were last pulled; right side, not bold, smaller, on the title's baseline
    return (f"<div style='display:flex;justify-content:space-between;align-items:baseline;gap:10px;margin:22px 0 2px'><h2 style='margin:0'>US search terms</h2>"
            + (f"<span style='font-size:13px;font-weight:400;color:var(--muted);white-space:nowrap'>{_esc(at)}</span>" if at else "") + "</div>"
            f"<div class='sub' style='margin:0 0 8px'>{summ}</div>"   # Guy, Dec 5: "remove the text in the legend. The icons are enough" (no refresh times)
            f"<table class='cmnt tmtab'><colgroup><col style='width:46px'><col><col style='width:52px'><col style='width:60px'><col style='width:62px'></colgroup><tr><th></th><th style='text-align:left'>Term</th><th class='tmn'>Now</th><th class='tmn'>Before</th><th class='tmn'>Change</th></tr>{''.join(out)}"
            + (f"<tr><td colspan='5' class='tmg'>Other games' names · {len(gout)} · not counted above</td></tr>{''.join(gout)}" if gout else "") + "</table>"
            "<style>/* Guy, Dec 13: Safari laid the table out wider than the pop-up (term column width:99% + nowrap pushed Change past the edge); fixed layout with set column widths, the only layout WebKit kept inside the pop-up (Dec 13, second try) */ .tmtab th{font-size:12px;color:var(--muted);font-weight:500;padding:4px 6px} .tmtab td{padding:5px 6px} .tmtab{width:100%;table-layout:fixed} .tmtab td:first-child{white-space:nowrap;overflow:hidden} .tmn{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums} .tmc{color:var(--muted)} .tmtab td.tmg{white-space:normal;font-size:12px;font-weight:600;color:var(--muted);padding-top:16px;border-bottom:1px solid var(--line)} .tmtab td.tmt{text-align:left;white-space:normal;overflow-wrap:anywhere}</style>")


def ranks_html():
    """Guy, Dec 16: top of the ratings pop-up: how many search terms rank in the top 10 / 20 / 50 / 250 now vs the last check,
    then the plain-English lines the search-terms session writes (drops, top-10 change, which 🆕 terms were just added)."""
    try:
        c = json.load(open(TERMS))
    except Exception:
        return ""
    game = set(c.get("game") or [])   # Guy, Dec 23: other games' names are not counted in the rankings summary
    rows = [r for r in c.get("rows") or [] if r[1] != "ERR" and r[0] not in game]
    if not rows:
        return ""
    pa = c.get("prev_at") or "the last check"
    isn = lambda v: isinstance(v, int)
    cnt = lambda i, n: sum(1 for r in rows if isn(r[i]) and r[i] <= n)
    def cell(n, lab):
        a, b = cnt(1, n), cnt(2, n); d = a - b
        ch = f"<span style='color:{'#2E9E5B' if d > 0 else '#C0392B'}'>{'+' if d > 0 else ''}{d}</span>" if d else "<span class='tmc'>same</span>"
        return f"<div class='gt'><b>{a}</b><span>{lab} · {ch}</span></div>"
    new = [r for r in rows if isn(r[1]) and r[2] is None]
    lost = [r for r in rows if r[1] is None and isn(r[2])]
    added = set(c.get("added") or [])
    lines = []
    t10, p10 = cnt(1, 10), cnt(2, 10)
    if lost:
        lines.append(f"🔴 {len(lost)} dropped out of the top 250: {', '.join(_esc(r[0]) for r in lost)}. {t10} terms are in the top 10 ({'up' if t10 > p10 else 'down' if t10 < p10 else 'same as'} {p10} at {_esc(pa)}).")
    else:
        lines.append(f"🟢 Nothing dropped, and {t10} terms are now in the top 10" + (f", up from {p10} at {_esc(pa)}." if t10 > p10 else f", down from {p10} at {_esc(pa)}." if t10 < p10 else f", same as at {_esc(pa)}."))
    if new:
        na = [r for r in new if r[0] in added]; nb = [r for r in new if r[0] not in added]
        best = min(new, key=lambda r: r[1])
        if na and nb:
            lines.append(f"○ {len(na)} of the {len(new)} 🆕 are terms you added. The other {len(nb)} ({', '.join(_esc(r[0]) for r in nb)}) were outside the top 250 at {_esc(pa)} and are back now.")
        elif na:
            lines.append(f"○ All {len(new)} 🆕 are terms you added.")
        else:
            lines.append(f"○ The {len(new)} 🆕 ({', '.join(_esc(r[0]) for r in nb)}) were outside the top 250 at {_esc(pa)} and are back now.")
        lines.append(f"“{_esc(best[0])}” is the best 🆕 at #{best[1]}.")
    tiles = cell(10, "Top 10") + cell(20, "Top 20") + cell(50, "Top 50") + cell(250, "Top 250")
    extra = f"🆕 {len(new)} new · ❌ {len(lost)} dropped · {len(rows)} terms"
    return (f"<div style='display:flex;justify-content:space-between;align-items:baseline;gap:10px;margin:4px 0 6px'><h2 style='margin:0'>US search ranks</h2>"
            f"<span style='font-size:13px;font-weight:400;color:var(--muted);white-space:nowrap'>{_esc(c.get('at') or '')} vs {_esc(pa)}</span></div>"
            f"<div class='rkg'>{tiles}</div><div class='sub' style='margin:6px 0 4px'>{extra}</div>"
            f"<ul class='rkl'>{''.join(f'<li>{x}</li>' for x in lines)}</ul>"
            "<style>.rkg{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px} .rkg .gt{border:1px solid var(--line);border-radius:10px;padding:8px 10px;display:flex;flex-direction:column;gap:1px}"
            " .rkg .gt b{font-size:20px;font-weight:600;font-variant-numeric:tabular-nums} .rkg .gt span{font-size:12px;color:var(--muted)} .rkl{margin:6px 0 18px;padding-left:18px} .rkl li{margin:4px 0;line-height:1.4}</style>")


def _series(days):
    """days: sorted [(date, new, back)] -> labels, new, back, day %, 7-start-day %"""
    ks = [d for d, _, _ in days]
    base = [n for _, n, _ in days]; back = [b for _, _, b in days]
    day = [round(b / n * 100, 1) if n else None for n, b in zip(base, back)]
    roll = [None] * 6 + [round(sum(back[i - 6:i + 1]) / sum(base[i - 6:i + 1]) * 100, 1) if sum(base[i - 6:i + 1]) else None for i in range(6, len(ks))]
    D = lambda k: dt.date.fromisoformat(k)
    return {"labels": [D(k).strftime("%-m/%-d") for k in ks], "full": [D(k).strftime("%a. %-m/%-d") for k in ks],
            "base": base, "back": back, "day": day, "roll": roll,
            "avg": round(sum(back) / sum(base) * 100, 1) if sum(base) else None}


RNG = lambda i: f"<div class='rng' id='{i}' hidden><canvas class='rng-c'></canvas><div class='rng-w'><i></i><i></i></div></div><div class='rng-l' id='{i}l' hidden><span></span><span></span></div>"   # same drag bar as social_report.RNG


def ret_html(RET, GAME):
    try:
        dd = json.loads(RET.get("d1days") or "{}")
    except Exception:
        dd = {}
    d1 = [(k, int(v[0]), int(v[1])) for k, v in sorted(dd.items())]
    try:
        d7 = [(r[0], int(r[1]), int(r[2])) for r in RET.get("d7rows") or []]   # Guy, Dec 12: every start day (last month + this month), same rows as the cards
    except Exception:
        d7 = []
    if RET.get("d1") is None or len(d1) < 8:
        return ""
    S1, S7 = _series(d1), (_series(d7) if len(d7) >= 8 else None)
    # weekly table: start week (Mon) -> new, Day-1 back, Day-7 back (Day-7 only for start days already 7+ days old)
    wk = {}
    m7 = {d: (n, b) for d, n, b in d7}
    for d, n, b in d1:
        w = (dt.date.fromisoformat(d) - dt.timedelta(days=dt.date.fromisoformat(d).weekday())).isoformat()
        x = wk.setdefault(w, [0, 0, 0, 0, 0, 0])
        x[0] += n; x[1] += b; x[4] += 1
        if d in m7:
            x[2] += m7[d][0]; x[3] += m7[d][1]; x[5] += 1
    P = lambda a, b: f"{a / b * 100:.1f}%" if b else "—"   # Guy, Dec 6: one decimal
    # Guy, Dec 16 ("18 new players? No way that's correct"): a start day only counts once its Day-1 is finished, so the newest week
    # held 1 start day (Dec 14) and the next week's Day-7 only 2. Partial weeks now say which start days they cover.
    # Guy, Dec 16 ("show all new players this week but continue to only count those who start level 1"): New players = every start
    # day of the week so far (level 1 on day one); Day-1 still only from start days whose next day is over, and says which
    try:
        nd = {k: int(v) for k, v in json.loads(RET.get("newdays") or "{}").items()}
    except Exception:
        nd = {}
    for d, n in nd.items():
        w = (dt.date.fromisoformat(d) - dt.timedelta(days=dt.date.fromisoformat(d).weekday())).isoformat()
        if w in wk or w > max(wk or [""]):
            x = wk.setdefault(w, [0, 0, 0, 0, 0, 0])
            x.extend([0] * (7 - len(x))); x[6] += n
    first = min(wk) if wk else None
    def _days(w, k):
        a = dt.date.fromisoformat(w); have = sorted(d for d, *_ in (d1 if k == 4 else d7) if a <= dt.date.fromisoformat(d) < a + dt.timedelta(days=7))
        if w == first or not have or len(have) >= 7:
            return ""
        f = lambda x: dt.date.fromisoformat(x).strftime('%b %-d')
        return f"<small style='display:block;font-weight:400;color:var(--muted)'>{f(have[0])}{'–' + dt.date.fromisoformat(have[-1]).strftime('%-d') if len(have) > 1 else ''} only</small>"
    _nw = lambda v: v[6] if len(v) > 6 and v[6] >= v[0] else v[0]   # all new players of the week so far (falls back to the Day-1 count)
    _sf = lambda w: " so far" if dt.date.fromisoformat(w) + dt.timedelta(days=6) >= dt.date.today() else ""
    wrows = "".join(f"<tr><td>Week of {dt.date.fromisoformat(w).strftime('%b %-d')}{_sf(w)}</td><td class='tmn'>{_nw(v):,}</td><td class='tmn'><b>{P(v[1], v[0]) if v[0] else 'not yet'}</b>{_days(w, 4) if v[0] and _nw(v) != v[0] else ''}</td><td class='tmn'><b>{P(v[3], v[2]) if v[2] else 'not yet'}</b>{_days(w, 5) if v[2] else ''}</td></tr>"
                    for w, v in sorted(wk.items(), reverse=True))
    d7v = f"{RET['d7']:.1f}%" if RET.get("d7") is not None else "—"
    # Guy, Dec 22: "Make the large percentages above their respective chart" (both sat together at the top, away from the Day-7 chart)
    h1 = f"<div class='rph'><div><b>{RET['d1']:.1f}%</b><span>Day-1 · {int(RET.get('d1_n') or 0):,} new players, last 7 start days</span></div></div>"
    h7 = f"<div class='rph'><div><b>{d7v}</b><span>Day-7 · {int(RET.get('d7_n') or 0):,} new players, last 7 start days old enough</span></div></div>"
    c7 = ("<h3 class='sh3' style='margin-top:22px'>Day-7 return by start day</h3>" + h7 +
          "<div class='chart' style='height:240px'><canvas id='rp7'></canvas></div>" + RNG('rp7r') +
          "<p class='sub' style='margin:4px 0 0'>Came back on day 7. A start day shows once it is 7 days old.</p>") if S7 else "<h3 class='sh3' style='margin-top:22px'>Day-7 return</h3>" + h7 + "<p class='sub'>Day-7 chart: not enough start days yet.</p>"
    data = json.dumps({"d1": S1, "d7": S7})
    return (
        "<style>.d1click{cursor:pointer} .d1click:hover{text-decoration:underline dotted;text-underline-offset:3px}"
        " .rph{display:flex;gap:28px;flex-wrap:wrap;margin:6px 0 4px} .rph div{display:flex;flex-direction:column} .rph b{font-size:30px;font-weight:700;line-height:1.1}"
        " .rph span{color:var(--muted);font-size:13px} .rptab th{font-size:12px;color:var(--muted);font-weight:500;padding:4px 6px;text-align:right} .rptab th:first-child{text-align:left} .rptab td{padding:5px 6px}"
        " .rptab .tmn{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}</style>"
        "<div class='cmo' id='rpop' hidden><div class='cmc' style='max-width:760px'><button class='cmx' id='rpx' aria-label='Close'>×</button>"
        "<div class='cmh'><h2>Retention</h2></div>"
        "<h3 class='sh3' style='margin-top:14px'>Day-1 return by start day</h3>" + h1 +
        "<div class='chart' style='height:240px'><canvas id='rp1'></canvas></div>" + RNG('rp1r') +
        "<p class='sub' style='margin:4px 0 0'>Blue = last 7 start days (the D-1 badge) · grey dots = each start day · bars = new players (right) · dashed = average.</p>"
        f"{c7}"
        "<h3 class='sh3' style='margin-top:18px'>By start week</h3>"
        f"<table class='cmnt rptab'><tr><th>Start week</th><th>New players</th><th>Day-1</th><th>Day-7</th></tr>{wrows}</table>"
        "<p class='sub' style='margin:6px 0 0'>New players = started level 1 on their first day, every day of the week so far. Day-1 counts only start days whose next day is over.</p>"
        "</div></div>"
        "<script>(() => { const ov = document.getElementById('rpop'); if (!ov) return; const X = " + data + ";\n"
        " const mk = (id, S, lab) => { const cv = document.getElementById(id); if (!S || !cv || !window.Chart || Chart.getChart(cv)) return;\n"
        "  const o = c => (c.chart.$off || 0) + c.dataIndex;   // Guy, Dec 8: 7 start days at a time with a drag bar like the other charts\n"
        "  const dark = matchMedia('(prefers-color-scheme: dark)').matches, grid = dark ? '#2c2c2a' : '#e1e0d9', muted = '#898781';\n"
        "  const ch = new Chart(cv, {data: {labels: S.labels, datasets: [\n"
        "   {type: 'line', label: lab + ', 7 start days', data: S.roll, yAxisID: 'y', borderColor: '#2a78d6', borderWidth: 2.5, backgroundColor: 'rgba(42,120,214,.15)', fill: true, tension: .3, pointRadius: 0, order: 1},\n"
        "   {type: 'line', label: lab + ', that day', data: S.day, yAxisID: 'y', borderColor: '#888780', borderDash: [2, 3], borderWidth: 2, pointRadius: 2, pointBackgroundColor: '#888780', tension: .3, fill: false, order: 2},\n"
        "   {type: 'bar', label: 'New players', data: S.base, yAxisID: 'y2', backgroundColor: dark ? 'rgba(180,178,169,.18)' : 'rgba(180,178,169,.3)', barPercentage: .6, order: 3}]},\n"
        "   options: {responsive: true, maintainAspectRatio: false, animation: false, interaction: {mode: 'index', intersect: false},\n"
        "    plugins: {legend: {display: false}, tooltip: {callbacks: {title: i => S.full[o(i[0])], label: c => c.dataset.type === 'bar' ? `New players: ${S.base[o(c)]} (${S.back[o(c)]} came back)` : `${c.dataset.label}: ${c.raw == null ? '-' : c.raw + '%'}`}}},\n"
        "    scales: {x: {grid: {display: false}, ticks: {color: muted, maxRotation: 0, autoSkip: true}},\n"
        "     y: {beginAtZero: true, suggestedMax: 25, grid: {color: grid}, ticks: {color: muted, callback: v => v + '%'}},\n"
        "     y2: {beginAtZero: true, position: 'right', grid: {display: false}, ticks: {color: muted, precision: 0}}}},\n"
        "   plugins: [{id: 'avg', afterDatasetsDraw: c => { if (S.avg == null) return; const y = c.scales.y.getPixelForValue(S.avg), a = c.chartArea, x = c.ctx, t = S.avg.toFixed(1) + '% avg';\n"
        "    x.save(); x.setLineDash([6, 4]); x.lineWidth = 1.5; x.strokeStyle = dark ? '#c9c8c2' : '#5f5e5a'; x.beginPath(); x.moveTo(a.left, y); x.lineTo(a.right, y); x.stroke(); x.setLineDash([]);\n"
        "    x.font = '600 12px -apple-system, system-ui, sans-serif'; x.textAlign = 'right'; x.textBaseline = 'bottom'; x.fillStyle = dark ? '#c9c8c2' : '#5f5e5a'; x.fillText(t, a.right - 3, y - 3); x.restore(); }}]});\n"
        "  window.RANGE && RANGE(ch, S.labels, S.base, document.getElementById(id + 'r'), document.getElementById(id + 'rl'), null, null, 7); };\n"
        " const close = () => { ov.hidden = true; document.body.style.overflow = ''; };\n"
        " document.getElementById('rpx').onclick = close; ov.addEventListener('click', e => { if (e.target === ov) close(); });\n"
        " addEventListener('keydown', e => { if (e.key === 'Escape' && !ov.hidden) close(); });\n"
        " document.querySelectorAll('.d1click').forEach(el => el.addEventListener('click', e => { e.preventDefault(); e.stopPropagation(); ov.hidden = false; document.body.style.overflow = 'hidden';\n"
        "  requestAnimationFrame(() => { mk('rp1', X.d1, 'Day-1'); mk('rp7', X.d7, 'Day-7'); }); })); })();</script>")
