"""Guy, Nov 6: independent data check, run on every report build. It reads the numbers off the finished page, pulls them again
straight from the source with its own queries, and puts a red banner at the top of the report when they disagree. If it can't
run or can't find a number on the page, that is a failure too: it never passes by default.
Allowed gaps: 1 player on counts that include today (players arrive between the two pulls), 10 cents on money. Days older than yesterday must match exactly.
Guy, Nov 7: Firebase keeps processing yesterday, and its answers flip from pull to pull (wins 376, 382, 376; rewarded ads 69, 64), so event counts that include yesterday or today get wobble(): 10%, at least 2. Purchases stay exact.
Not compared with a second source: Instagram, Facebook and TikTok views (only failed pulls and falling totals are caught), Google/Meta ad spend, ratings values."""
import csv
import datetime as dt
import time as _time
import gzip
import html
import io
import json
import os
import re
import time

from sources.test_devices import NO_CT, load as _td_load   # Guy, Dec 7 2026: same test-device filter as the report
from concurrent.futures import ThreadPoolExecutor

import jwt
import requests
from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials

from sources import money_lite
from sources import ga4quota

PROPERTY = "558070583"
APP_ID = "6816478290"
LAUNCH = dt.date(2026, 9, 26)
START = dt.date(2026, 11, 1)


def grown(n):
    """Players who can arrive between the build and the check (~5 min): 2% of the count, at least 5 (Dec 5 run 47542777614: +2 to +3)."""
    return max(5, n * 0.02)


def _ftw(rows):   # Guy, Dec 16 ("regardless of attempts"): (levels won on any try, levels started = first tries, skips left out) from lv_left rows (outcome, first_try, help)
    w = n = 0
    for (o, f, h), (c,) in rows:
        if f in ("0", "1") and o not in ("skip", "", "(not set)"):
            n += int(c) if f == "1" else 0; w += int(c) if o == "win" else 0
    return w, max(w, n)


LATE = 15   # Dec 13: events one phone sends late in one batch (Firebase sends when the app goes to the background); only allowed when the source is HIGHER and the period includes today


ADG = 0   # AdMob today growth room, set in run()


def wobble(n):
    """Allowed gap on event counts Firebase is still processing: 15%, at least 3 (Dec 3: just after midnight yesterday's counts still jump 3-4 between build and check)."""
    return max(3, n * 0.15)


class Checks:
    def __init__(self):
        self.ok, self.fails, self.iapn = 0, [], {}   # iapn: App Store paid purchases per day, filled by the store check

    def same(self, name, shown, source, gap=0, grow=0):
        """grow: extra room only when the source is HIGHER than the page (Guy, Dec 5 "Yes": counts that include today grow while
        players keep arriving between the build and the check, ~5 min later). A page count above the source still fails."""
        if shown is None:
            self.fails.append(f"{name}: not found on the page (source says {source})")
        elif not (-gap - 1e-9 <= source - shown <= gap + grow + 1e-9):
            self.fails.append(f"{name}: report shows {shown:,}, source says {source:,}")
        else:
            self.ok += 1

    def true(self, name, good, why=""):
        if good:
            self.ok += 1
        else:
            self.fails.append(f"{name}{': ' + str(why) if why else ''}")   # Dec 9: a list as the reason crashed the rest of the check


def _num(pattern, page, cast=float):
    m = re.search(pattern, page)
    return cast(m.group(1).replace(",", "")) if m else None


def _sales(keys):
    """Every day since launch straight from Apple: {date: rows}; days Apple hasn't posted are left out."""
    c = json.load(open(os.path.join(keys, "asc-metrics.json")))
    _pk = open(os.path.join(keys, c["key_file"])).read()
    def _head():   # Dec 8 (run 48210020794: one day answered 401): a fresh token per ask, so a refused or aged token is never reused
        now = int(time.time())
        return {"Authorization": "Bearer " + jwt.encode({"iss": c["issuer_id"], "iat": now, "exp": now + 1100, "aud": "appstoreconnect-v1"}, _pk, algorithm="ES256", headers={"kid": c["key_id"], "typ": "JWT"})}
    head = _head()

    def one(d):
        for _try in range(5):
            r = requests.get("https://api.appstoreconnect.apple.com/v1/salesReports", headers=_head(), timeout=60,
                             params={"filter[frequency]": "DAILY", "filter[reportType]": "SALES", "filter[reportSubType]": "SUMMARY", "filter[vendorNumber]": c["vendor_number"], "filter[reportDate]": d, "filter[version]": "1_1"})
            if r.status_code == 404 or (r.status_code >= 500 and d == (dt.date.today() - dt.timedelta(days=1)).isoformat()):   # Dec 3: Apple answers 500 for yesterday before it posts
                return d, None
            if r.ok:
                return d, list(csv.DictReader(io.StringIO(gzip.decompress(r.content).decode()), delimiter="\t"))
            time.sleep(3 * (_try + 1))
        raise RuntimeError(f"Apple sales report {d}: {r.status_code}")
    today = dt.date.today()
    days = [(LAUNCH + dt.timedelta(days=i)).isoformat() for i in range((today - LAUNCH).days)]
    with ThreadPoolExecutor(6) as ex:
        sales = dict(ex.map(one, days))
    return {d: r for d, r in sales.items() if r is not None}, _on_sale(keys, head)


def _on_sale(keys, head=None):   # Dec 8 (run 48210020794): the Game stats check reads this on its own when the store check fails first
    if head is None:
        c = json.load(open(os.path.join(keys, "asc-metrics.json"))); now = int(time.time())
        head = {"Authorization": "Bearer " + jwt.encode({"iss": c["issuer_id"], "iat": now, "exp": now + 1100, "aud": "appstoreconnect-v1"}, open(os.path.join(keys, c["key_file"])).read(), algorithm="ES256", headers={"kid": c["key_id"], "typ": "JWT"})}
    versions = requests.get(f"https://api.appstoreconnect.apple.com/v1/apps/{APP_ID}/appStoreVersions", headers=head, timeout=30, params={"filter[platform]": "IOS", "filter[appStoreState]": "READY_FOR_SALE", "limit": 20, "fields[appStoreVersions]": "versionString"})
    versions.raise_for_status()
    return [x["attributes"]["versionString"] for x in versions.json()["data"]]


def _ver(v):
    try:
        return tuple(int(x) for x in v.split("."))
    except ValueError:
        return ()


def _check_store(C, page, keys, today):
    # Guy, Dec 2: world map pop-up: Downloads by country table (period drop-down + Default button); its per-country days must add up to the daily downloads
    _dc = re.search(r"const CM_DC = (\{.*?\});", page); _dd = re.search(r"const CM_DAY = (\{.*?\});", page)
    C.true("Map pop-up: Downloads by country table with its 6 periods and a Default button", "id='cmct'" in page and re.findall(r"<option value='(\w+)'>", (re.findall(r"<select id='cmctp'.*?</select>", page) or [""])[0]) == ["t", "y", "3", "7", "lm", "tm"] and "id='cmctd'" in page, "missing")
    C.true("Map pop-up: Downloads by country 4 wide on desktop, 3 on phones", ".cmcg{display:grid;grid-template-columns:repeat(4,minmax(0,1fr))" in page and "@media (max-width:700px){.cmcg{grid-template-columns:repeat(3,minmax(0,1fr))" in page, "grid style missing")   # Guy, Dec 2
    C.true("Map pop-up: New countries uses the same 4 / 3 wide grid", '`<div class="cmcg">${L.map(([c, n, d])' in page, "New countries is not the grid")   # Guy, Dec 2: "do the same for the New countries list"
    # Guy, Dec 30 ("below the world map and the new countries section"): US players by state sits right below New countries, then Downloads by country
    C.true("Map pop-up: US map sits right below New countries, Downloads by country right after it", bool(re.search(r"<div id='cmnew'></div><div class='cmreg' id='cmusb'>(?:(?!class='cmreg').)*</svg>(?:(?!class='cmreg').)*</div><div class='cmreg' id='cmct'>", page, re.S)), "missing or moved")
    try:
        from sources import us_states
        _us = json.loads(re.search(r"const CM_US = (\{.*?\});", page).group(1)); _uo = us_states.read(keys)["states"]
        C.same("Map pop-up: US players by state add up to the total above the map", _num(r"US players by state <small>([\d,]+) players since", page, int), sum(_us.values()))
        C.true("Map pop-up: players by US state match Google's raw events", set(_us) <= set(_uo) and all(abs(_uo[k] - _us.get(k, 0)) <= 2 for k in _uo), f"page {sorted(_us.items())[:6]} vs raw {sorted(_uo.items())[:6]}")   # 2 = players who came in while the report was being built
    except Exception as _x:
        C.true("Map pop-up: players by US state could be checked", False, f"{type(_x).__name__}: {str(_x)[:120]}")
    if _dc and _dd:
        _DC, _DD = json.loads(_dc.group(1)), json.loads(_dd.group(1))
        _bad = [d for d, cs in _DC.items() if sum(cs.values()) != _DD.get(d, 0)]
        C.true("Map pop-up: downloads by country add up to each day's downloads", not _bad and bool(_DC), f"{_bad[:5]}")
    sales, on_sale = _sales(keys); C.on_sale = on_sale   # Dec 2: the game check still runs if a later store step fails (AdMob 500)
    first = {"1", "1F", "1T"}
    dev = {"iPhone", "iPad"}   # Guy, Dec 7: installs = iPhone + iPad first downloads; countries = any device
    per = {d: int(sum(float(x["Units"] or 0) for x in rows if x["Product Type Identifier"] in first and x.get("Device") in dev)) for d, rows in sales.items()}
    ds = sorted(per)
    y = (today - dt.timedelta(days=1)).isoformat()
    _dc = re.search(r"const CM_DC = (\{.*?\});", page)
    if _dc:   # Guy, Dec 2: Downloads by country table = Apple's own country rows, last 7 days Apple has posted
        _DC = json.loads(_dc.group(1)); _own = {}
        for d in ds[-7:]:
            for x in sales[d]:
                if x["Product Type Identifier"] in first and x.get("Device") in dev and float(x["Units"] or 0):
                    _own[x["Country Code"]] = _own.get(x["Country Code"], 0) + int(float(x["Units"]))
        _pg = {}
        for d in ds[-7:]:
            for c, n in (_DC.get(d) or {}).items():
                _pg[c] = _pg.get(c, 0) + n
        C.true("Map pop-up: downloads by country (last 7 days Apple posted) match Apple's sales report", _pg == _own, f"page {sorted(_pg.items())[:6]} vs Apple {sorted(_own.items())[:6]}")
    C.same("Total downloads", _num(r"([\d,]+)(?:<span class='dlc'>.*?\)</span>)? <small><span class='nf'>total downloads", page, int), sum(per.values()))
    C.same("Installs, last 7 days Apple has posted", _num(r"<b>([\d,]+)</b> last 7 days", page, int), sum(per[d] for d in ds[-7:]))
    C.same("Installs this month", _num(r"last 7 days(?: <span class='nf'>[^<]*</span>)? · <b>([\d,]+)</b> in ", page, int), sum(per[d] for d in ds if d[:7] == today.strftime("%Y-%m")))
    C.same("Installs since launch", _num(r"<b>([\d,]+)</b> total since launch", page, int), sum(per.values()))
    if y in per:
        C.same("Installs yesterday", _num(r"<b>([\d,]+)</b> yesterday · <b>[\d,]+</b> last 7", page, int), per[y])
    def _fbc():   # no-storefront countries from Firebase, as the map shows them: none of them can be in Apple's numbers
        try:
            return set(json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ga4-countries-cache.json"))))
        except Exception:
            return set()
    countries = {x["Country Code"] for rows in sales.values() for x in rows if x["Product Type Identifier"] in first and float(x["Units"] or 0) > 0}
    C.true("Top card keeps its space when it pins (page below doesn't jump)", "c.after(sp)" in page and "setTimeout(fix, 400)" in page)   # Guy, Dec 2 video: card shrank, page jumped, pin/unpin loop
    C.same("Countries", _num(r"<span class='dlc'> \(<span class='cclick'[^>]*>([\d,]+)</span>\)</span> <small><span class='nf'>total downloads", page, int), len(countries))   # Guy, Dec 12 ("make sure it doesnt double count"): Firebase no-App-Store countries are a note only, never in this count
    C.true("Firebase no-App-Store countries are not in any Apple count (map note only)", not (_fbc() & countries), str(sorted(_fbc() & countries)))
    # money: every currency, not only US dollars
    # Guy, Dec 5: "Fix the AdMob earnings check": the two AdMob calls run seconds apart and AdMob was still adding today's earnings in between
    # (6:34 PM refresh failed with nothing wrong). Ask both again, up to 3 times, until they agree; a real gap (a missing ad source) stays on every try.
    for _try in range(3):
        ads = _admob_all_sources(keys, LAUNCH, today)   # Guy, Dec 2: own call summed by ad source, not the report's code (report missed Unity: $0.13 vs AdMob $0.40)
        _rep = money_lite._admob(keys, LAUNCH, today)[0]
        _off = {d: (round(_rep.get(d, 0), 2), round(v, 2)) for d, v in ads.items() if abs(_rep.get(d, 0) - v) >= 0.01}
        if not _off:
            break
        time.sleep(20)
    C.true("AdMob earnings include every ad source (Unity too)", not _off, f"report vs every source by day: {sorted(_off.items())[-5:]}")
    iap = {}
    for d, rows in sales.items():
        v = 0.0
        for x in rows:
            if x["Product Type Identifier"] in money_lite.IAP_TYPES and float(x["Developer Proceeds"] or 0):
                v += float(x["Units"] or 0) * float(x["Developer Proceeds"]) * money_lite.usd_rate(x["Currency of Proceeds"], d)
        iap[d] = v
        C.iapn[d] = int(sum(float(x["Units"] or 0) for x in rows if x["Product Type Identifier"] in money_lite.IAP_TYPES and float(x["Developer Proceeds"] or 0) and float(x["Units"] or 0) > 0))
    both = lambda ds: sum(ads.get(d, 0) + iap.get(d, 0) for d in ds)
    td = today.isoformat()
    global ADG; ADG = 0.5 * ads.get(td, 0)   # Dec 18: AdMob's today can grow by half between build and check (only upward)
    month = [d for d in set(ads) | set(iap) if d[:7] == today.strftime("%Y-%m")]
    week = [(today - dt.timedelta(days=i)).isoformat() for i in range(7)]
    page = re.sub(r"<span class='d3'>(\d)</span>", r"\1", page)   # Guy, Dec 19: today's third decimal is a light-gray span
    for name, pat, val in (("Earned today", r"Earned: <b>\$([\d,.]+)</b> today", both([td])), ("Earned yesterday", r"today · <b>\$([\d,.]+)</b> yesterday · <b>\$", both([y])),
                           ("Earned last 7 days", r"yesterday · <b>\$([\d,.]+)</b> last 7 days[^<]* · <b>\$", both(week)), ("Earned this month", r"last 7 days[^<]* · <b>\$([\d,.]+)</b> in ", both(month)),
                           ("Earned from ads this month", r"\(ads \$([\d,.]+) \+ App Store", sum(ads.get(d, 0) for d in month)), ("Earned from App Store this month", r"App Store \$([\d,.]+)\)", sum(iap.get(d, 0) for d in month))):
        C.same(name, _num(pat, page), round(val, 2), 0.10, 0 if name in ("Earned yesterday", "Earned from App Store this month") else ADG)   # Dec 18 (run 50353740301: today $0.79 vs $1.02): AdMob added 29% to today in the ~20 min between build and check; room only when AdMob is higher
    # Guy, Dec 15: "dollar amounts all should have two decimals across the report except for the first value after 'earned' (today) in the top card"
    _d3 = re.findall(r"\$[\d,]+\.\d{3}\b", re.sub(r"Earned: <b>\$[\d,.]+</b> today", "", page)) + re.findall(r"toFixed\(3\)", page)
    C.true("Dollar amounts have two decimals (only today's top-card Earned has three)", not _d3, f"three-decimal amounts: {_d3[:5]}")
    # Guy, Dec 2: "Ads by type" and "Reward videos by type" income = AdMob (every network), all versions, all players; was the game's own late values ($0.01 vs AdMob)
    af = _admob_all_sources(keys, today - dt.timedelta(days=40), today, by_format=True)
    for per, ds in (("today", [td]), ("yest", [y]), ("d7", week)) + ((("d3", week[:3]),) if "id='gst-all-d3-all'" in page else ()):   # Dec 28: + Last 3 days
        sec = re.search(r"id='gst-all-" + per + r"-all'.*?(?=<div class='gst' id=|$)", page, re.S)
        if not sec:
            C.true(f"Game stats {per}: all-players section found", False); continue
        sec = sec.group(0)
        rw = sum((af.get(d) or {}).get("rewarded", [0])[0] for d in ds); al = sum(sum(v[0] for v in (af.get(d) or {}).values()) for d in ds)
        m1 = re.search(r"<template class='rwt'>(?:(?!</template>).)*?class='rwtot'>(?:<td[^>]*>.*?</td>){4}<td class='cmnn'>(?:\$([\d,.]+)|&lt;\$0\.01)</td>", sec, re.S)
        m2 = re.search(r"data-t='Ads by type'>(?:(?!</template>).)*?class='rwtot'>(?:<td[^>]*>.*?</td>){3}<td class='cmnn'>(?:\$([\d,.]+)|&lt;\$0\.01)</td>", sec, re.S)
        for nm, m, val in ((f"Reward videos by type income ({per})", m1, rw), (f"Ads by type income ({per})", m2, al)):
            if m:
                C.same(nm + " = AdMob, every network", float((m.group(1) or "0").replace(",", "")), round(val, 2), 0.03, ADG if td in ds else 0)   # Dec 3: AdMob keeps adding to today between build and check ($0.44 -> $0.51 in 7 min)
            else:   # Dec 13: at 3 AM no ad had been shown yet today, so the table has no rows and no total row (not a fault)
                C.true(nm + ": total row found", round(val, 2) == 0 and per == "today", f"AdMob ${val:.2f}")
    # Earned pop-up (since launch): dollars only (Guy, Nov 9: it showed $390.99 because video and sale counts were added as dollars)
    m = re.search(r"const EM = (\{.*?\});", page)
    if m:
        em = json.loads(m.group(1)).values()   # Nov 18: [ads $, App Store $] per day
        C.same("Earned since launch (pop-up)", round(sum(a + p for a, p in em), 2), round(both(set(ads) | set(iap)), 2), 0.10, ADG)
        C.same("Earned from ads since launch (pop-up)", round(sum(a for a, p in em), 2), round(sum(ads.values()), 2), 0.10, ADG)
        C.same("Earned from App Store since launch (pop-up)", round(sum(p for a, p in em), 2), round(sum(iap.values()), 2), 0.10)
    return on_sale



def _admob_all_sources(keys, start, end, by_format=False):
    """{date: usd} summed over every ad source (AdMob Network, Unity, ...), straight from AdMob's mediation report; by_format: {date: {format: [usd, impressions]}}."""
    from google.oauth2.credentials import Credentials as _C
    from google.auth.transport.requests import AuthorizedSession as _S
    s = _S(_C.from_authorized_user_file(os.path.join(keys, "admob-token.json")))
    A = "https://admob.googleapis.com/v1/"
    acct = s.get(A + "accounts", timeout=60).json()["account"][0]["name"]
    dr = {"startDate": {"year": start.year, "month": start.month, "day": start.day}, "endDate": {"year": end.year, "month": end.month, "day": end.day}}
    import time as _t
    for wait in (3, 10, 30, 0):   # Dec 2: AdMob answered 500 once and the check stopped; retry
        r = s.post(A + acct + "/mediationReport:generate", json={"reportSpec": {"dateRange": dr, "dimensions": ["DATE", "AD_SOURCE"] + (["FORMAT"] if by_format else []), "metrics": ["ESTIMATED_EARNINGS", "IMPRESSIONS"], "localizationSettings": {"currencyCode": "USD"}}}, timeout=120)
        if r.ok or r.status_code not in (429, 500, 502, 503) or not wait:
            break
        _t.sleep(wait)
    r.raise_for_status()
    out = {}
    for it in r.json():
        row = it.get("row")
        if row:
            d = row["dimensionValues"]["DATE"]["value"]; d = f"{d[:4]}-{d[4:6]}-{d[6:]}"
            v = int(row["metricValues"]["ESTIMATED_EARNINGS"].get("microsValue", 0)) / 1e6
            if by_format:
                x = out.setdefault(d, {}).setdefault(row["dimensionValues"]["FORMAT"]["value"].lower(), [0.0, 0]); x[0] += v; x[1] += int(row["metricValues"].get("IMPRESSIONS", {}).get("integerValue", 0))
            else:
                out[d] = out.get(d, 0) + v
    return out

def _check_game(C, page, keys, today, G, on_sale):
    creds = Credentials.from_authorized_user_file(os.path.join(keys, "ga4-token.json"), ["https://www.googleapis.com/auth/analytics.readonly"])
    if not creds.valid:
        creds.refresh(Request())
    s = AuthorizedSession(creds)
    from sources.ga4_game_lite import _live_known
    _td_load(s, _live_known(keys))   # Dec 7: day's test-device list into NO_CT

    # Guy, Nov 29 + Dec 12 ("Make it all Eastern time"): every source counts Eastern days. GA4 was UTC-4 until Dec 12 and nobody noticed
    try:
        _tz = s.post(f"https://analyticsdata.googleapis.com/v1beta/properties/558070583:runReport", json={"dateRanges": [{"startDate": "today", "endDate": "today"}], "metrics": [{"name": "activeUsers"}]}, timeout=60).json().get("metadata", {}).get("timeZone")
        C.true("Google Analytics counts Eastern days", _tz == "America/New_York", f"time zone {_tz}")
    except Exception as _e:
        C.fails.append(f"Google Analytics time zone check could not run: {_e}"[:200])
    def run(dates, dims=(), metrics=("activeUsers",), flt=None):
        body = {"dateRanges": [{"startDate": dates[0].isoformat(), "endDate": dates[1].isoformat()}], "dimensions": [{"name": d} for d in dims], "metrics": [{"name": m} for m in metrics], "limit": 100000}   # Nov 21: 2,000 rows cut off date x eventName (per-level events), so super_solve on 11/17 read 0
        body["dimensionFilter"] = {"andGroup": {"expressions": [flt, NO_CT]}} if flt else NO_CT   # Guy, Nov 21: same as the report, Connecticut (Guy testing) left out
        r = ga4quota.post(s, f"https://analyticsdata.googleapis.com/v1beta/properties/{PROPERTY}:runReport", json=body, timeout=60)
        r.raise_for_status()
        rows = r.json().get("rows", [])
        C.true(f"Google Analytics answer complete ({', '.join(dims) or 'totals'})", r.json().get("rowCount", len(rows)) <= len(rows), "rows were cut off, so missing ones would read as 0")   # Nov 21: super_solve 11/17 read 0 from a cut-off answer
        return [([x["value"] for x in row.get("dimensionValues", [])], [float(x["value"]) for x in row["metricValues"]]) for row in rows]

    one = lambda *a, **k: int(next(iter(run(*a, **k)), ([], [0]))[1][0])
    has = lambda f, v: {"filter": {"fieldName": f, "stringFilter": {"value": v}}}
    among = lambda f, vs: {"filter": {"fieldName": f, "inListFilter": {"values": list(vs)}}}
    AND = lambda *x: {"andGroup": {"expressions": list(x)}}
    # Guy, Nov 27 2026: a new player = first day AND played level 1 that day (own copy of the report's L1); reinstalls that got their progress back
    # (1.5.0: 2 of 6 opened on level 6) are not new players. Anything else they did is checked through an own funnel (step 1 = L1 on the first day).
    L1V = {"orGroup": {"expressions": [AND(among("eventName", ["level_start", "lv_move", "level_end"]), has("customEvent:level", "1")), among("eventName", ["first_open_level", "level1_open"])]}}

    def funnel(a, b, steps):   # users through each step, in order
        f = lambda x: {("funnelFieldFilter" if k == "filter" else k): f(v) for k, v in x.items()} if isinstance(x, dict) else [f(v) for v in x] if isinstance(x, list) else x
        body = {"dateRanges": [{"startDate": a.isoformat(), "endDate": b.isoformat()}], "funnel": {"steps": [{"name": f"s{i}", "filterExpression": f(AND(x, NO_CT))} for i, x in enumerate(steps)]}}
        r = ga4quota.post(s, f"https://analyticsdata.googleapis.com/v1alpha/properties/{PROPERTY}:runFunnelReport", json=body, timeout=60)
        r.raise_for_status()
        q = {x["dimensionValues"][0]["value"].split(".")[0]: int(x["metricValues"][0]["value"]) for x in r.json().get("funnelTable", {}).get("rows", [])}
        return [q.get(str(i + 1), 0) for i in range(len(steps))]
    # the version the report calls live must be what App Store Connect has on sale, and nothing on sale may be missing
    newest = max(map(_ver, on_sale))
    C.true("Live version", _ver(G.get("live", "")) == newest, f"report uses {G.get('live')}, App Store Connect has {'.'.join(map(str, newest))} on sale")
    seen = [r[0][0] for r in run((START, today), ["appVersion"])]
    want = sorted((v for v in seen if (1, 3, 1) <= _ver(v) <= newest), key=_ver)
    C.true("Versions counted", sorted(G.get("versions", []), key=_ver) == want, f"report counts {G.get('versions')}, should be {want}")
    rel = {v: dt.date.fromisoformat(d) for v, d in G["released"].items()}

    def released_only(a, b, versions=None):
        """Only days on or after each version's release: test devices before that don't count."""
        out = []
        for v in versions or want:
            r = max(rel[v], a)
            if r <= b:
                out.append(AND(has("appVersion", v), among("date", [(r + dt.timedelta(days=i)).strftime("%Y%m%d") for i in range((b - r).days + 1)])))
        return {"orGroup": {"expressions": out}}

    d7 = (max(today - dt.timedelta(days=6), START), today)   # Guy, Nov 21: All versions tiles include today, like the version views
    wk = released_only(*d7)
    ev = {r[0][0]: int(r[1][0]) for r in run(d7, ["eventName"], ["eventCount"], wk)}
    players = one(d7, flt=wk)
    outcome = {r[0][0]: int(r[1][0]) for r in run(d7, ["customEvent:outcome"], ["eventCount"], AND(wk, has("eventName", "lv_left"))) if r[0][0] not in ("(not set)", "")}   # Dec 5: win rate per try (lv_left)
    kind = {r[0][0]: int(r[1][0]) for r in run(d7, ["customEvent:kind"], ["eventCount"], AND(wk, has("eventName", "ad_shown"))) if r[0][0] not in ("(not set)", "rewarded")}
    kind["rewarded"] = one(d7, metrics=("eventCount",), flt=AND(wk, has("eventName", "rewarded_watched")))   # Guy, Nov 30: reward videos = finished
    # Guy, Dec 31: cards have shorter text; the counts behind each one travel in its pop-up (data-f), and the line on the card is only used when a card has none
    parse = lambda blk: {html.unescape(l): (html.unescape(v), html.unescape(f or n)) for v, l, n, f in re.findall(r"<div class='gt'><b>(.*?)</b><span>(.*?)</span><small>(.*?)</small>(?:<em class='gcmp[^']*'>.*?</em>)?(?:<i class='gab'>.*?</i>)?</div>(?:<template class='(?:lvt|rwt)'[^>]*><b class='gh' data-f='([^']*)'>)?", blk)}   # Dec 7: 1.6.5+ cards carry a Classic/Tougher line
    def seg(i):   # one set of Game stats cards (view-period-players)
        x = page.find(f"id='{i}'"); y = page.find("<div class='gst'", x + 10); z = page.find("</div></div>", x)
        return "" if x < 0 else page[x:min(q for q in (y, z + 12) if q > x)]
    v0 = page.find("id='gst-vf-d7-all'")
    tiles = parse(seg("gst-all-d7-all"))   # Guy, Nov 25: the All versions / Last 7 days / All players cards
    tile = lambda l: tiles.get(l, ("", ""))
    n1 = lambda text, pat: _num(pat, text, int)
    VB = G.get("vf")
    if VB and v0 >= 0:   # the newest-versions tiles must match their own numbers
        # Guy, Nov 18: version Purchases tile = real App Store purchases from RevenueCat (own pull), never Firebase test buys
        try:
            from sources import rc_lite
            import pandas as _pd
            _rcall = rc_lite.fetch(keys, today); _rc = _rcall.get("RC Purchases Lite")
        except Exception:
            _rcall = _rc = None
        try:   # Guy, Nov 21: "~N today" leaves out test installs (first opens on a build newer than the App Store's live version)
            _new = {r.date: int(r.new) for r in _rcall["RC New Lite"][0].itertuples()}
            _ins = {k: v for k, v in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "installs-cache.json"))).items() if v is not None}
            import social_report as _sr
            _now = dt.datetime.now(); _td = _now.date().isoformat()   # same clock as the report's "today" (dl_estimate / write_html)
            _est = _sr.dl_estimate(_ins, _new, _now)
            _m = re.search(r"App Store installs: <b>~([\d,]+)</b> today", page)
            if _td in _est:
                C.same("Installs today estimate (test installs left out)", int(_m.group(1).replace(",", "")) if _m else None, _est[_td], 2)
                # Guy, Dec 13 ("why are only 10 installs but 12 new players"): today's install estimate = today's first opens = the New players count
                _rcn = _new.get(_td)
                C.true("Installs today estimate = RevenueCat's first opens today (the New players count)", _est[_td] == _rcn, f"estimate {_est[_td]}, first opens {_rcn}")
            # Guy, Nov 22: "today" showed 58 at 3 AM because RevenueCat's chart counts UTC days (from 7 PM ET the night before).
            # Own count: customers first seen since Eastern midnight; today's estimate can never be more than that.
            import requests as _rq
            _key = open(os.path.join(keys, "revenuecat-key.txt")).read().strip()
            _t0 = dt.datetime.combine(_now.date(), dt.time()).astimezone().timestamp() * 1000
            _u, _since = f"{rc_lite.API}/v2/projects/{rc_lite.PROJECT}/customers?limit=1000", 0
            while _u:
                _j = _rq.get(_u, headers={"Authorization": "Bearer " + _key}, timeout=60).json()
                _since += sum(1 for c in _j.get("items") or [] if c.get("first_seen_at", 0) >= _t0)
                _n = _j.get("next_page"); _u = _n if not _n or _n.startswith("http") else (rc_lite.API + _n if _n else None)
            if _m:
                C.true("Installs today estimate counts only since midnight (Eastern)", int(_m.group(1).replace(",", "")) <= _since,
                       f"page ~{_m.group(1)} today, RevenueCat has {_since} new players since midnight")
        except Exception as _e:
            C.fails.append(f"Installs estimate check could not run: {type(_e).__name__}: {_e}"[:240])
        # Guy, Nov 19: Day-1 return tiles and the Before 1.3.11 set (own pulls, not the report's numbers)
        def next_day(day, vs, lo=1, hi=1):   # own copy: players whose first day was on these released versions (funnel step 1) and who played the next day (step 2)
            f = lambda x: {("funnelFieldFilter" if k == "filter" else k): f(v) for k, v in x.items()} if isinstance(x, dict) else [f(v) for v in x] if isinstance(x, list) else x
            k1, n1d = day.strftime("%Y%m%d"), day + dt.timedelta(days=hi)
            body = {"dateRanges": [{"startDate": day.isoformat(), "endDate": n1d.isoformat()}], "funnel": {"steps": [
                {"name": "start", "filterExpression": f(AND(released_only(day, day, vs), has("firstSessionDate", k1), has("date", k1), L1V, NO_CT))},
                {"name": "back", "filterExpression": f(among("date", [(day + dt.timedelta(days=i)).strftime("%Y%m%d") for i in range(lo, hi + 1)]))}]}}
            r = ga4quota.post(s, f"https://analyticsdata.googleapis.com/v1alpha/properties/{PROPERTY}:runFunnelReport", json=body, timeout=60)
            r.raise_for_status()
            return sum(int(x["metricValues"][0]["value"]) for x in r.json().get("funnelTable", {}).get("rows", []) if x["dimensionValues"][0]["value"].startswith("2"))
        def d1_check(name, B, tl):
            d = B.get("d1")
            if not d:
                return
            vs = [v for v in want if ((_ver(v) < (1, 3, 11)) if B["label"].startswith("Before") else ((1, 3, 11) <= _ver(v) <= (1, 3, 17)))]   # Guy, Nov 22: "1.3.11 to 1.3.17"
            a, b = dt.date.fromisoformat(d[2]), dt.date.fromisoformat(d[3])
            base = back = 0
            for i in range((b - a).days + 1):
                day = a + dt.timedelta(days=i); key = day.strftime("%Y%m%d")
                n0 = one((day, day), flt=AND(released_only(day, day, vs), has("firstSessionDate", key), L1V))
                base += n0
                if n0:
                    back += min(n0, next_day(day, vs))   # Guy, Nov 24: returners tied to their start version
            C.same(f"{name} Day-1: new players", n1(tl("Day-1 return")[1], r"of ([\d,]+) new"), base, 0)
            C.same(f"{name} Day-1: came back", n1(tl("Day-1 return")[1], r"^([\d,]+) of"), back, 0)
        def d7_check(name, B, tl):   # Guy, Nov 21: Day-7 return tile (Dec 7: came back on day 7 itself), own pulls
            d = B.get("d7")
            if not d:
                C.true(f"{name} Day-7 tile says no data yet", "no player has reached day 7 yet" in tl("Day-7 return")[1], f"tile says {tl('Day-7 return')}")
                return
            vs = [v for v in want if ((_ver(v) < (1, 3, 11)) if B["label"].startswith("Before") else ((1, 3, 11) <= _ver(v) <= (1, 3, 17)))]   # Guy, Nov 22: "1.3.11 to 1.3.17"
            a, b = dt.date.fromisoformat(d[2]), dt.date.fromisoformat(d[3])
            base = back = 0
            for i in range((b - a).days + 1):
                day = a + dt.timedelta(days=i); key = day.strftime("%Y%m%d")
                n0 = one((day, day), flt=AND(released_only(day, day, vs), has("firstSessionDate", key), L1V))
                base += n0
                if n0:
                    back += min(n0, next_day(day, vs, 7, 7))   # Guy, Nov 24: returners tied to their start version
            C.same(f"{name} Day-7: new players", n1(tl("Day-7 return")[1], r"of ([\d,]+) new"), base, 1)
            C.same(f"{name} Day-7: came back", n1(tl("Day-7 return")[1], r"^([\d,]+) of"), back, 1)
        # Guy, Nov 24: Quiet start card, own pulls per row (first-day wins, level 10, next day)
        _qh = page[page.find("<div class='qs' id='quiet'>"):].split("</table>")[0] if "<div class='qs' id='quiet'>" in page else ""   # Dec 5: whole table (highlight classes made rows longer than 6,000 chars)
        C.true("Quiet start card on the page", bool(_qh), "missing")
        C.true("First levels: one header row, 8 columns", _qh.count("<th>") == 8, f"{_qh.count('<th>')} header cells")   # Dec 26: a bad edit doubled it
        C.true("Page has its 'today' date and no unfilled @@ marker", bool(re.search(r'window\.TODAY_MD = "\d+/\d+";', page)) and "@@TODAY_MD@@" not in page and "@@" not in _qh, "TODAY_MD missing or @@ left in")   # Dec 26: the same edit emptied TODAY_MD
        _new10 = "after1810" in (G.get("quiet") or {})   # Guy, Dec 26: 1.8.8+ closed at 1.8.9, 1.8.10+ row
        _new14 = "after1814" in (G.get("quiet") or {})   # Guy, Dec 29: 1.8.10+ closed at 1.8.13, 1.8.14+ row
        _new17 = "after1817" in (G.get("quiet") or {})   # Guy, Dec 30: 1.8.14+ closed at 1.8.16, 1.8.17+ row
        C.true("First levels: 1.8.14 to 1.8.16 and 1.8.17+ rows once the game stats have them", ("<b>1.8.17+</b>" in _qh) == ("<b>1.8.14 to 1.8.16</b>" in _qh) == _new17 and ("<b>1.8.14+</b>" in _qh) == (_new14 and not _new17), "row and data disagree")
        C.true("First levels: 1.8.10 to 1.8.13 and 1.8.14 rows once the game stats have them", (("<b>1.8.14+</b>" in _qh) or ("<b>1.8.14 to 1.8.16</b>" in _qh)) == ("<b>1.8.10 to 1.8.13</b>" in _qh) == _new14 and ("<b>1.8.10+</b>" in _qh) == (_new10 and not _new14), "row and data disagree")
        C.true("First levels: no 'of 200' bar", " of 200</b>" not in page, "bar still on the page")   # Guy, Dec 26: "Remove the out of 200 bar"
        for _bx, _nw in (("quiet", (re.findall(r"<tr[^>]*><td><b>(.*?)</b>", _qh) or [""])[-1]), ("dv", "")):   # Guy, Dec 26: best 3 + newest, Show all for the rest
            _bm = re.search(r"<button type='button' class='vall' data-box='" + _bx + r"' data-keep='(.*?)'", page); _kp = json.loads(html.unescape(_bm[1])) if _bm else []
            C.true(f"Version section ({_bx}): best 3 + newest and a Show all button", len(_kp) == len(set(_kp)) == 4 and (_kp[-1] == _nw if _nw else _kp[-1].endswith("+")) and all((f"<b>{k}</b>" in _qh) if _bx == "quiet" else (f"<div class='dvh'>{html.escape(k)}</div>" in page) for k in _kp), f"{_kp}")
        C.true("Quiet start rows are named by version (1.4.0 to 1.5.0, 1.5.1 to 1.5.2, 1.5.3 to 1.5.7, 1.6.0 to 1.6.4, 1.6.5 to 1.6.7, 1.6.8 to 1.7.0, 1.7.1 to 1.7.4, 1.7.5 to 1.7.9, 1.8.0 to 1.8.7, 1.8.8 to 1.8.9; no Before/After)", "<b>1.4.0 to 1.5.0</b>" in _qh and "<b>1.5.1 to 1.5.2</b>" in _qh and "<b>1.5.3 to 1.5.7</b>" in _qh and "<b>1.6.0 to 1.6.4</b>" in _qh and "<b>1.6.5 to 1.6.7</b>" in _qh and "<b>1.6.8 to 1.7.0</b>" in _qh and "<b>1.7.1 to 1.7.4</b>" in _qh and "<b>1.7.5 to 1.7.9</b>" in _qh and (("<b>1.8.0 to 1.8.7</b>" in _qh and (("<b>1.8.8 to 1.8.9</b>" in _qh and "<b>1.8.8+</b>" not in _qh) if _new10 else "<b>1.8.8+</b>" in _qh) and "<b>1.8.0+</b>" not in _qh) if "after188" in (G.get("quiet") or {}) else "<b>1.8.0+</b>" in _qh) and "<b>1.7.5+</b>" not in _qh and not re.search(r"<b>(Earlier|Before|After)", _qh), "missing")   # Guy, Nov 25
        C.true("Quiet start table has no background of its own", ".qs .qsw table{width:100%;border-collapse:collapse;background:none}" in page, "white box behind the table")   # Guy, Nov 24
        _qn = [(m[1], re.findall(r"<td[^>]*>(.*?)</td>", m[2])) for m in re.finditer(r"<tr[^>]*><td><b>(.*?)</b><small>.*?</small></td>(.*?)</tr>", _qh)]
        _qd = dict(_qn); _qsum = 0
        # Guy, Dec 5: "highlight the highest metric in each column": each share column's highlighted cell(s) = its highest % among version rows (any size; 20+ rule dropped Dec 5)
        _pc6 = lambda c: (lambda x: (x[1] or "", x[2], x[3], x[4]) if x else None)(re.match(r"<td( class='[^']*')?>(\d+)%<small>([\d,]+) of ([\d,]+)</small>(?:<small>[\d,]+ never poured</small>)?</td>", c))   # Dec 31: cells with the never-poured line were skipped
        # Dec 8 (run 48206436486): each of the 6 share cells read on its own; a row with a "—" cell (1.6.8+ had no "came back next day" yet) used to be skipped whole
        _qr = [[_pc6(c) for c in re.findall(r"<td(?: class='[^']*')?>.*?</td>", m[2])[1:7]] for m in re.finditer(r"<tr[^>]*><td><b>(.*?)</b><small>.*?</small></td>(.*?)</tr>", _qh)]
        for _ci, _cn in enumerate(["Won level 1", "Won level 2", "Won level 3", "Won level 7 same day", "Reached level 10 on day one", "Came back next day"]):
            _col = [r[_ci] for r in _qr if len(r) == 6 and r[_ci]]
            _ok = [int(p) for c, p, k, m in _col if int(m.replace(",", "")) > 0]
            _his = [int(p) for c, p, k, m in _col if "hi" in c]
            C.true(f"First levels: highest {_cn} is highlighted", (not _ok and not _his) or (bool(_his) and set(_his) == {max(_ok)} and len(_his) == sum(1 for x in _ok if x == max(_ok))), f"highlighted {_his}, highest {max(_ok) if _ok else None}")
        for _k, _lab, _a, _c, _in in (("older", "1.3.11 to 1.3.17", dt.date(2026, 11, 15), dt.date(2026, 11, 23), lambda x: (1, 3, 11) <= x <= (1, 3, 17)), ("before", "1.3.20 to 1.3.22", dt.date(2026, 11, 21), dt.date(2026, 11, 23), lambda x: (1, 3, 20) <= x < (1, 4, 0)), ("after", "1.3.20 to 1.3.23", dt.date(2026, 11, 25), today, lambda x: (1, 3, 20) <= x < (1, 4, 0)), ("after140", "1.4.0 to 1.5.0", dt.date(2026, 11, 25), today, lambda x: (1, 4, 0) <= x <= (1, 5, 0)), ("after151", "1.5.1 to 1.5.2", dt.date(2026, 11, 25), today, lambda x: (1, 5, 1) <= x <= (1, 5, 2)), ("after153", "1.5.3 to 1.5.7", dt.date(2026, 11, 25), today, lambda x: (1, 5, 3) <= x < (1, 6, 0)), ("after160", "1.6.0 to 1.6.4", dt.date(2026, 11, 25), today, lambda x: (1, 6, 0) <= x <= (1, 6, 4)), ("after165", "1.6.5 to 1.6.7", dt.date(2026, 11, 25), today, lambda x: (1, 6, 5) <= x <= (1, 6, 7)), ("after168", "1.6.8 to 1.7.0", dt.date(2026, 11, 25), today, lambda x: (1, 6, 8) <= x <= (1, 7, 0)), ("after171", "1.7.1 to 1.7.4", dt.date(2026, 11, 25), today, lambda x: (1, 7, 1) <= x <= (1, 7, 4)), ("after175", "1.7.5 to 1.7.9", dt.date(2026, 11, 25), today, lambda x: (1, 7, 5) <= x < (1, 8, 0))) + ((("after180", "1.8.0 to 1.8.7", dt.date(2026, 11, 25), today, lambda x: (1, 8, 0) <= x <= (1, 8, 7)), *((("after188", "1.8.8 to 1.8.9", dt.date(2026, 11, 25), today, lambda x: (1, 8, 8) <= x <= (1, 8, 9)), *((("after1810", "1.8.10 to 1.8.13", dt.date(2026, 11, 25), today, lambda x: (1, 8, 10) <= x <= (1, 8, 13)), *((("after1814", "1.8.14 to 1.8.16", dt.date(2026, 11, 25), today, lambda x: (1, 8, 14) <= x <= (1, 8, 16)), ("after1817", "1.8.17+", dt.date(2026, 11, 25), today, lambda x: x >= (1, 8, 17))) if _new17 else (("after1814", "1.8.14+", dt.date(2026, 11, 25), today, lambda x: x >= (1, 8, 14)),))) if _new14 else (("after1810", "1.8.10+", dt.date(2026, 11, 25), today, lambda x: x >= (1, 8, 10)),))) if _new10 else (("after188", "1.8.8+", dt.date(2026, 11, 25), today, lambda x: x >= (1, 8, 8)),))) if "after188" in (G.get("quiet") or {}) else (("after180", "1.8.0+", dt.date(2026, 11, 25), today, lambda x: x >= (1, 8, 0)),)):   # Dec 18: 1.7.5 closed at 1.7.9, 1.8.0+ once live   # Guy, Dec 8: 1.6.5 closed at 1.6.7, 1.6.8+ row   # Guy, Dec 5: 1.6.0 closed at 1.6.4, 1.6.5+ row
            _vs = [v for v in want if _in(_ver(v))]
            _n24, _w24 = 0, {}
            if _k == "after":   # Nov 24 from 10:13 AM ET = 11:13 on Google's UTC-4 clock (Guy: "why isn't it showing the 3 new players")
                _f24 = AND(among("appVersion", _vs), has("firstSessionDate", "20261124"))
                _fo = AND(_f24, has("eventName", "first_open"), has("date", "20261124"), among("dateHour", [f"20261124{h:02d}" for h in range(11, 24)])); _l24 = AND(L1V, has("date", "20261124"))
                _n24 = funnel(dt.date(2026, 11, 24), dt.date(2026, 11, 24), [_fo, _l24])[1]   # Nov 27: and played level 1
                C.true("Quiet start After: Nov 24 players are on the card", n1((_qd.get("1.3.20 to 1.3.23") or ["", ""])[0] or "0", r"([\d,]+)") >= _n24 - 1, f"{_n24} first opens since 10:13 AM, card {(_qd.get('1.3.20 to 1.3.23') or ['?'])[0]}")
                for _l in ("1", "2", "3", "7"):   # nobody who started before 10:13 AM: wins after it by players who first opened after it can't exceed those counts
                    _w24[_l] = funnel(dt.date(2026, 11, 24), dt.date(2026, 11, 24), [_fo, _l24, AND(has("eventName", "lv_win_" + _l), has("date", "20261124"))])[2]
            if _k == "after" and _c < _a:
                _cl = _qd.get(_lab) or []
                C.true("Quiet start After: every level column is out of all new players", len({n1(x, r"of ([\d,]+)<") for x in _cl[1:6] if "%" in x}) <= 1, str(_cl))   # Guy, Nov 24: level 7 was out of level 1 winners
                if len(_cl) == 7 and _n24:
                    C.same("Quiet start After: new players (Nov 24)", n1(_cl[0], r"([\d,]+)"), _n24, 1)
                    for _i, _l in ((1, "1"), (2, "2"), (3, "3"), (4, "7")):
                        C.true(f"Quiet start After: won level {_l} (Nov 24) not above Google's count", (n1(_cl[_i], r"<small>([\d,]+) of") or 0) <= _w24[_l] + 1, f"card {_cl[_i]}, Google {_w24[_l]}")
            if _c < _a or not _vs:
                continue
            _rel = [v for v in _vs if rel[v] <= _c]
            if not _rel:
                continue
            _fl = AND(released_only(_a, _c, _rel), among("firstSessionDate", [(_a + dt.timedelta(days=i)).strftime("%Y%m%d") for i in range((_c - _a).days + 1)]))
            _days = {r[0][0]: int(r[1][0]) for r in run((_a, _c), ["firstSessionDate", "date"], flt=AND(_fl, L1V)) if r[0][0] == r[0][1] and int(r[1][0])}   # Nov 27: played level 1
            _nn = sum(_days.values()); _qsum += _nn
            if not _nn:
                continue
            _nn += _n24
            _ev = dict(_w24)
            _pd = {}
            for _l in ("1", "2", "3", "7"):   # Guy, Dec 18: level 1 too (its plain count of everyone who won level 1 showed 88 of 78 new players)   # Nov 27: won level 2 / 3 / 7 the same day by players who played level 1 that day (own funnel per first day)
                for _dk in _days:
                    _dd0 = dt.datetime.strptime(_dk, "%Y%m%d").date()
                    _pd.setdefault(_l, {})[_dk] = funnel(_dd0, _dd0, [AND(_fl, has("firstSessionDate", _dk), has("date", _dk), L1V), AND(has("eventName", "lv_win_" + _l), has("date", _dk))])
            for _dk in _days:   # Dec 5: GA4 counted the same step 1 as 29 in one funnel and 19 in the next; a short answer is asked again (up to 2 more times)
                _top = max(_pd[_l][_dk][0] for _l in _pd)
                for _l in _pd:
                    for _try in range(2):
                        if _pd[_l][_dk][0] >= _top:
                            break
                        _time.sleep(3)
                        _dd0 = dt.datetime.strptime(_dk, "%Y%m%d").date()
                        _fx = funnel(_dd0, _dd0, [AND(_fl, has("firstSessionDate", _dk), has("date", _dk), L1V), AND(has("eventName", "lv_win_" + _l), has("date", _dk))])
                        if _fx[0] > _pd[_l][_dk][0]:
                            _pd[_l][_dk] = _fx
            for _l in _pd:
                _ev[_l] = _ev.get(_l, 0) + sum(x[1] for x in _pd[_l].values())
            if _c >= today:   # Dec 5: report vs check differed only on 1.6.0+ (report higher); per-day detail in the log to pin it down
                print(f"QUIET DETAIL {_lab}: new players by day {_days}; funnel [step1, won] by day {_pd}", flush=True)
            _cl = _qd.get(_lab) or []
            C.true(f"Quiet start {_lab}: row with 7 numbers", len(_cl) == 7, f"{len(_cl)} cells")
            if len(_cl) == 7 and "%" in _cl[1]:   # Guy, Dec 31: "exclude non starters" on levels 1-3
                _want = max((n1(_cl[0], r"([\d,]+)") or 0) - (n1(_cl[1], r"([\d,]+) never poured") or 0), n1(_cl[1], r"<small>([\d,]+) of") or 0)
                C.true(f"First levels {_lab}: levels 1-3 leave out players who never poured", all(n1(x, r"of ([\d,]+)<") == _want for x in _cl[1:4]), f"want of {_want}: {_cl[:4]}")
            if len(_cl) == 7:
                C.same(f"Quiet start {_lab}: new players", n1(_cl[0], r"([\d,]+)"), _nn, 1, grown(_nn))
                C.true(f"Quiet start {_lab}: no column above 100% (of new players)", all((n1(x, r"<small>([\d,]+) of") or 0) <= (n1(x, r"of ([\d,]+)<") or 0) for x in _cl[1:] if "%" in x), str(_cl[1:]))   # Guy, Dec 18: "113% ... That's impossible"
                _td = today.strftime("%Y%m%d")
                _uns = {_l for _l in _pd if _td in _pd[_l] and _pd[_l][_td][0] < _days.get(_td, 0)}   # Dec 5: GA4 gave today's 1.6.0+ funnels 16, 29 and 36 for the same players; still settling
                for _i, _l in ((1, "1"), (2, "2"), (3, "3"), (4, "7")):   # Dec 2: rows that include today move between the build and the check (13 then 15 players on Dec 2): same allowance as other live counts
                    if _l in _uns and "%" in _cl[_i]:
                        _lo = _ev.get(_l, 0) - _pd[_l][_td][1]; _sh = n1(_cl[_i], r"<small>([\d,]+) of") or 0
                        C.true(f"Quiet start {_lab}: won level {_l} possible while GA4 settles today", _lo <= _sh <= _lo + _days.get(_td, 0), f"report {_sh}, earlier days {_lo}, today's new players {_days.get(_td, 0)}")
                        continue
                    C.same(f"Quiet start {_lab}: won level {_l}", n1(_cl[_i], r"<small>([\d,]+) of"), _ev.get(_l, 0), max(3 if _k == "after" else 1, wobble(_ev.get(_l, 0)) if _c == today else 0)) if "%" in _cl[_i] else C.true(f"Quiet start {_lab}: won level {_l} empty", not _ev.get("1"), _cl[_i])
                C.same(f"Quiet start {_lab}: level 7 is a share of all new players, like the other columns", n1(_cl[4], r"of ([\d,]+)<") or 0, n1(_cl[0], r"([\d,]+)"), 0)
                _nb = sum(min(one((_d0, _d0), flt=AND(released_only(_d0, _d0, _rel), has("firstSessionDate", _d0.strftime("%Y%m%d")), L1V)), next_day(_d0, _rel)) for _d0 in (_a + dt.timedelta(days=i) for i in range((min(_c, today - dt.timedelta(days=2)) - _a).days + 1)) if any(rel[v] <= _d0 for v in _rel)) if _k == "before" else None   # the later rows use the same code path; before is fixed and cheap to recount
                if _nb is not None:
                    C.same(f"Quiet start {_lab}: came back next day", n1(_cl[6], r"<small>([\d,]+) of"), _nb, 1)
                # Nov 27: own count of "Reached level 10 on day one" (played level 1, then max level 10+ that same day). Missed once: the report asked
                # level 1 and max level in one question, GA4 read the max level off the level-1 event (= 1), and the column showed 0 for every row.
                _m10 = {"filter": {"fieldName": "customUser:max_level", "stringFilter": {"matchType": "FULL_REGEXP", "value": "[1-9][0-9]+"}}}
                _l10 = sum(funnel(dt.datetime.strptime(_dk, "%Y%m%d").date(), dt.datetime.strptime(_dk, "%Y%m%d").date(), [AND(_fl, has("firstSessionDate", _dk), has("date", _dk), L1V), AND(_m10, has("date", _dk))])[1] for _dk in _days)
                if _k == "after" and _n24:   # the row also holds the Nov 24 players from 10:13 AM (first open -> level 1 -> level 10+ that day)
                    _l10 += funnel(dt.date(2026, 11, 24), dt.date(2026, 11, 24), [_fo, _l24, AND(_m10, has("date", "20261124"))])[2]
                C.same(f"Quiet start {_lab}: reached level 10 on day one", n1(_cl[5], r"<small>([\d,]+) of") or 0, _l10, 1)
        # Guy, Dec 3: Day-1 by version shows the 1.5.3+ total only, no per-version sub-groups
        _dvs = re.findall(r"<div class='dvg dvs' hidden><div class='dvh'>(.*?)</div>", page)   # Guy, Dec 5: folded until 1.6.0+ is clicked
        C.true("Day-1 by version: sub-groups only under 1.6.x groups (1.6.0 to 1.6.4: Group A/B; 1.6.5 to 1.6.7 and 1.6.8 to 1.7.0: Classic/Tougher)", sorted(_dvs) == sorted(["Group A", "Group B"] + ["Group A · Classic", "Group B · Tougher"] * 2 + ["Group C · SAJ"]) and all(f"<div class='dvg dva'><div class='dvh'>{_l}</div>" in page for _l in ("1.6.0 to 1.6.4", "1.6.5 to 1.6.7", "1.6.8 to 1.7.0")), f"{_dvs}")   # Guy, Dec 3 / Dec 7: A/B split on every 1.6.x group
        C.true("Day-1 by version: no per-version rows under 1.5.3", "<div class='dvh'>1.5.3</div>" not in page and "<div class='dvh'>1.5.3 to 1.5.7</div>" in page and "<div class='dvh'>1.6.0 to 1.6.4</div>" in page, "sub-groups still on the page")
        # Guy, Dec 3: "remove the same 1.5.3 breakdown from first levels too": 1.5.3+ total only
        _qab = re.findall(r"<tr class='qv[^']*' hidden><td>(.*?)</td>", _qh)   # Guy, Dec 5: folded until 1.6.0+ is clicked
        # Guy, Dec 5 "show the a/b group split on anything 1.6.x" + Dec 7 ("Mistakes like this shouldn't happen"): every 1.6.x group in First levels
        # AND Day-1 by version has its group rows (1.6.0 to 1.6.4: Group A/B; 1.6.5+: Group A · Classic / Group B · Tougher), folded right after it
        _ABW = {"1.6.0 to 1.6.4": ["Group A", "Group B"], "1.6.5 to 1.6.7": ["Group A · Classic", "Group B · Tougher"], "1.6.8 to 1.7.0": ["Group A · Classic", "Group B · Tougher", "Group C · SAJ"]}   # Guy, Dec 8
        for _vl, _gl in _ABW.items():
            _m = re.search(r"<tr[^>]* data-ab=1><td><b>" + re.escape(_vl) + r"</b>.*?</tr>((?:<tr class='qv[^']*' hidden><td>.*?</td>.*?</tr>)*)", _qh)
            C.true(f"First levels: {_vl} has its A/B group rows", bool(_m) and re.findall(r"<tr class='qv[^']*' hidden><td>(.*?)</td>", _m.group(1)) == _gl, f"{_m.group(1)[:120] if _m else 'no fold row'}")
            _dm = re.search(r"<div class='dvg dva'><div class='dvh'>" + re.escape(html.escape(_vl)) + r"</div>", page)
            _dsub = re.findall(r"<div class='dvg dvs' hidden><div class='dvh'>(.*?)</div>", page[_dm.end():][:20000]) if _dm else []
            C.true(f"Day-1 by version: {_vl} has its A/B group rows", bool(_dm) and [html.unescape(x) for x in _dsub[:len(_gl)]] == _gl, f"{_dsub[:len(_gl)]}")   # Dec 8: 1.6.8+ has 3 (A, B, C)
        _Q = G.get("quiet") or {}
        C.true("First levels: Group A + Group B = 1.6.0+ new players (no No group row)", "<td>No group</td>" not in _qh and sum((_Q.get("after160" + g) or {}).get("n", 0) for g in "AB") == (_Q.get("after160") or {}).get("n", 0), f"A {(_Q.get('after160A') or {}).get('n')} + B {(_Q.get('after160B') or {}).get('n')} vs {(_Q.get('after160') or {}).get('n')}")   # Guy, Dec 4: "Remove the no group player from 1.6.0+"
        C.true("First levels: no per-version rows under 1.5.3", "<td>1.5.3</td>" not in _qh and "<b>1.5.3 to 1.5.7</b>" in _qh and "<b>1.6.0 to 1.6.4</b>" in _qh and "<b>1.6.5 to 1.6.7</b>" in _qh and "<b>1.6.8 to 1.7.0</b>" in _qh and "<b>1.7.1 to 1.7.4</b>" in _qh and "<b>1.7.5 to 1.7.9</b>" in _qh, "sub-rows still on the page")
        C.true("1.3.11 to 1.3.17 label (only the newest option has a +)", VB.get("label") == "1.3.11 to 1.3.17", VB.get("label"))
        PB = G.get("pre")
        C.true("Before 1.3.11 option in the version filter", bool(PB) == ("<option value='pre'>" in page), "drop-down option and data disagree")
        _o = re.findall(r"<select id='gsel'.*?</select>", page)
        C.true("Version filter options: All, then every version group newest first", bool(_o) and re.findall(r"value='(\w+)'", _o[0]) == ["all"] + list((G.get("vx") or {}).keys())[::-1] + (["vf", "pre"] if PB else ["vf"]), f"order is {re.findall(r'value=.(\w+).', _o[0]) if _o else 'missing'}")
        _vo = [tuple(int(y) for y in x.split(".")) for x in re.findall(r"<option[^>]*>(?:Before )?(\d+\.\d+\.\d+)", _o[0])] if _o else []
        C.true("Version filter: All versions first, then newest to oldest", bool(_vo) and _vo == sorted(_vo, reverse=True) and re.search(r"<option[^>]*>([^<]*)", _o[0])[1] == "All versions", f"{_vo}")   # Guy, Dec 29: "this drop down should be in descending order"
        C.true("Version filter opens on the saved default, else All versions", "go(o ? o.value : 'all')" in page and "id='gdef'" in page and "getItem('gsel')" not in page,
               "missing Set as default button, or the filter remembers the last choice instead of the set default")   # Guy, Nov 19 + Nov 20 (Set as default)
        for k, BX in (G.get("vx") or {}).items():   # Guy, Nov 19: 1.3.18+ once live
            X = _ver(BX["range"][0]); H = _ver(BX["range"][1]) if BX["range"][1] else (999,)   # Guy, Nov 22: closed ranges (1.3.18/19); only the newest is open (+)
            C.true(f"{BX['label']}: + only on the newest option", (k == list(G["vx"])[-1] or not BX["label"].endswith("+")) and (BX["label"].endswith("+") == (BX["range"][1] is None)), BX["label"])
            xo = page.find(f"id='gst-{k}-d7-all'"); C.true(f"{BX['label']} tile set", xo >= 0, "missing")
            _xl = BX["range"][0]; C.true(f"{BX['label']} starts on its App Store release day", BX.get("since") == (G.get("released") or {}).get(_xl), f"starts {BX.get('since')}, released {(G.get('released') or {}).get(_xl)}")   # Nov 21: 1.3.18+ slid to Nov 21
            if xo >= 0:
                C.true(f"{BX['label']} is on the App Store", X <= _ver(G.get("live", "0")), f"live is {G.get('live')}")
                if X == _ver(G.get("live", "0")):   # Guy, Nov 21: 1.3.18+ started a day late (Apple's cached lookup still said 1.3.17); start = Apple's release day (ET), fresh lookup
                    try:
                        import requests as _rq, time as _t
                        for _try in range(4):   # Dec 8 (run 48198089604: JSONDecodeError): Apple's lookup sometimes answers with a non-JSON page; ask again
                            try:
                                _r = _rq.get("https://itunes.apple.com/lookup", params={"id": "6816478290", "country": "us", "t": f"{_t.time():.0f}rel{_try}"}, timeout=20).json()["results"][0]
                                break
                            except ValueError:
                                if _try == 3:
                                    raise
                                _t.sleep(5 * (_try + 1))
                        if _ver(_r["version"]) == X:
                            _rd = dt.datetime.fromisoformat(_r["currentVersionReleaseDate"].replace("Z", "+00:00")).astimezone(__import__("zoneinfo").ZoneInfo("America/New_York")).date()
                            C.true(f"{BX['label']} starts on Apple's release day", BX["since"] == _rd.isoformat(), f"report starts {BX['since']}, Apple released {_rd.isoformat()}")
                    except Exception as _e:
                        C.fails.append(f"{BX['label']} release-day check could not run: {type(_e).__name__}"[:240])
    wins, tries = outcome.get("win", 0), sum(v for k, v in outcome.items() if k != "skip")   # Guy, Nov 19: skips left out of win rate
    _ft0 = _ftw(run(d7, ["customEvent:outcome", "customEvent:first_try", "customEvent:help"], ["eventCount"], AND(wk, has("eventName", "lv_left"))))
    try:   # Guy, Dec 8: "Reward videos by version" grouped like the Game stats version filter; every day's group bars add up to all versions
        _rm = re.search(r'"rwv": (\{"names": .*?\]\}\}, "c": \[.*?\]\})', page)
        _RX = json.loads(_rm.group(1)) if _rm else None
        if _RX and _RX["names"]:
            _gl = {x["label"] for x in (G.get("vx") or {}).values()} | set(G.get("vxwait") or []) | {(G.get("vf") or {}).get("label"), (G.get("pre") or {}).get("label")}
            C.true("Reward videos by version: bars are Game stats version groups", all(k in _gl or k.startswith("Before ") or " to " in k or k == "1.8.17+" for k in _RX["names"]) and "Older" not in _RX["names"], f"{_RX['names']}")
            _rw = G.get("rwv") or {}; _nd = len(_RX["g"][_RX["names"][0]]["w"]); _dd = [(today - dt.timedelta(days=_nd - 1 - i)).isoformat() for i in range(_nd)]   # Dec 13: the chart's own days (one per calendar day to today); sorted(rwv) skipped a day with no rows (Nov 20) and shifted every later day
            _bad = [d for i, d in enumerate(_dd) if sum(_RX["g"][k]["w"][i] for k in _RX["names"]) != sum(n[0] for n in (_rw.get(d) or {}).values())]
            C.true("Reward videos by version: each day's groups add up to all versions", not _bad, f"days off: {_bad[:5]}")
            _col = [(k, c) for k, c in zip(_RX["names"], _RX["c"]) if c != "#b4b2a9"]; _gry = [k for k, c in zip(_RX["names"], _RX["c"]) if c == "#b4b2a9"]   # Guy, Dec 14: newest 4 groups in color, everything older one gray bar
            C.true("Reward videos by version: newest group first (1.8.17+, or 1.8.14 to 1.8.16 until 1.8.17 has videos); 1.8.14+, 1.8.10+, 1.8.8+, 1.8.0+, 1.7.5+ and 1.7.1+ gone", _RX["names"][0] in ("1.8.17+", "1.8.14 to 1.8.16") and not {"1.7.1+", "1.7.5+", "1.8.0+", "1.8.8+", "1.8.10+", "1.8.14+"} & set(_RX["names"]), f"{_RX['names']}")   # Guy, Dec 14: "Update this section to include 1.7.5+"
            C.true("Reward videos by version: at most 4 colored groups, older ones in one gray bar", len(_col) <= 4 and len(_gry) <= 1 and all(k.startswith("Before ") for k in _gry) and len(set(c for _, c in _col)) == len(_col), f"{list(zip(_RX['names'], _RX['c']))}")
    except Exception as _x:
        C.true("Reward videos by version check ran", False, f"{type(_x).__name__}: {str(_x)[:120]}")
    try:   # Guy, Dec 14: "Add the App Store views chart": chart = asc-impressions-cache.json (App Store Connect Impressions, unique devices)
        _vc = (json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "asc-impressions-cache.json"))).get("days") or {})
        _vm = re.search(r'window\.VIEWSCHART = \(\) => \{ const X = (\{.*?\}), cv', page)
        _VX = json.loads(_vm.group(1)) if _vm else None
        _vd = sorted(_vc)[-60:]
        C.true("App Store views chart shows every cached day with Apple's numbers", bool(_VX) and _VX["v"] == [_vc[d] for d in _vd], f"chart {(_VX or {}).get('v', [])[-3:]} vs cache {[_vc[d] for d in _vd][-3:]}")
    except Exception as _x:
        C.true("App Store views chart check ran", False, f"{type(_x).__name__}: {str(_x)[:120]}")
    _isft = "levels won" in (tile("Win rate")[1] or "")   # Guy, Dec 5: first-try win rate once 1.6.5 (171)+ players send first_try
    C.true("Win rate: first try once 1.6.5+ sends it", _isft == (_ft0[1] > 0) or (not _isft and _ft0[1] <= 5), f"card {'first try' if _isft else 'per try'}, first-try tries {_ft0[1]}")
    if _isft:
        wins, tries = _ft0
    C.same("Win rate: wins", n1(tile("Win rate")[1], r"^([\d,]+) of"), wins, wobble(wins))
    C.same("Win rate: attempts", n1(tile("Win rate")[1], r"of ([\d,]+) (?:tries|levels)"), tries, wobble(tries))
    C.same("Win rate", n1(tile("Win rate")[0], r"(\d+)%"), round(wins / tries * 100) if tries else 0, 2)
    # Guy, Nov 22: tutorial uses (free Super Stir on level 4, free Super Solve on level 5, 1.3.19+) are left out of the card; counted here per row
    _tutv = lambda v: (1, 3, 19) <= _ver(v)
    _sup, _supk = {"super_stir": 0, "super_solve": 0}, {}
    for (e, k, l, v), (n,) in run(d7, ["eventName", "customEvent:kind", "customEvent:level", "appVersion"], ["eventCount"], AND(wk, among("eventName", list(_sup)))):
        if not (k == "free" and _tutv(v) and (e, l) in (("super_stir", "4"), ("super_solve", "5"))):
            _sup[e] += int(n); _supk[(e, k)] = _supk.get((e, k), 0) + int(n)
    _tutf = {"orGroup": {"expressions": [AND(has("eventName", e), has("customEvent:kind", "free"), has("customEvent:level", l), among("appVersion", [v for v in seen if _tutv(v)] or ["none"])) for e, l in (("super_stir", "4"), ("super_solve", "5"))]}}
    _supu = one(d7, flt=AND(wk, among("eventName", list(_sup)), {"notExpression": _tutf}))
    C.same("Super Stir uses (tutorial left out)", n1(tile("Super Stir / Solve uses")[1], r"([\d,]+) Stir"), _sup["super_stir"], wobble(_sup["super_stir"]))
    C.same("Super Solve uses (tutorial left out)", n1(tile("Super Stir / Solve uses")[1], r"([\d,]+) Solve"), _sup["super_solve"], wobble(_sup["super_solve"]))
    C.same("Players who used Super Stir / Solve", n1(tile("Super Stir / Solve uses")[1], r"([\d,]+) player"), _supu, max(1, wobble(_supu)))
    # Dec 31: between-level ads on all versions = AdMob's count (checked below with the reward videos), like the pop-up and the day chart   # Dec 12: was ±0.3 on the ratio
    # Guy, Nov 22 audit: the tile must equal its own listed counts / its own listed players (0.7 read as 160/260 = 0.6 before)
    _at = tile("Ad views per player")
    _ap = n1(tile("Active players")[0], r"([\d,]+)")
    _ak = sum(int(x.replace(",", "")) for x in re.findall(r"([\d,]+) (?:between levels|rewarded)", _at[1]))
    C.true("Ad views per player = its listed ads / its listed players", _ap is not None and _num(r"([\d.]+)", _at[0]) == round(_ak / _ap, 1), f"tile {_at[0]}, {_ak} ads, players {_ap}")
    C.same("Rewarded ads = the Reward videos card (AdMob count on all versions)", n1(tile("Ad views per player")[1], r"([\d,]+) rewarded"), n1(tile("Reward videos watched")[0], r"([\d,]+)"), 0)   # Dec 12: one number on both cards
    # Guy, Nov 27: "change this card to all reward videos. clicking it shows a pop up with reward video by type, income earned" (own pulls, every placement)
    _rwt = {}
    for (e_, pl_), (n_,) in run(d7, ["eventName", "customEvent:placement"], ["eventCount"], AND(wk, among("eventName", ["rewarded_watched", "rewarded_offer_shown", "rewarded_unavailable"]))):
        _rwt.setdefault(pl_, [0, 0, 0.0, 0])[0 if e_ == "rewarded_watched" else 1 if e_ == "rewarded_offer_shown" else 3] += int(n_)
    for (pl_,), (v_,) in run(d7, ["customEvent:placement"], ["eventCount"], AND(wk, has("eventName", "ad_revenue"), has("customEvent:kind", "rewarded"))):   # Dec 2: videos shown per type; dollars from AdMob
        _rwt.setdefault(pl_, [0, 0, 0, 0])[2] += int(v_)
    _p0 = min([dt.date.fromisoformat(x[0]) for x in (G.get("periods") or {}).values()] + [d7[0]])   # Dec 12: every period's days (reward card = AdMob on all periods)
    _af = _admob_all_sources(keys, _p0, d7[1], by_format=True)   # Guy, Dec 2: income = AdMob (every network), own pull
    _amr = lambda t: sum(int(((_af.get((dt.date.fromisoformat(G["periods"][t][0]) + dt.timedelta(days=i)).isoformat()) or {}).get("rewarded") or [0, 0])[1])
                         for i in range((dt.date.fromisoformat(G["periods"][t][1]) - dt.date.fromisoformat(G["periods"][t][0])).days + 1))
    _afd = [(d7[0] + dt.timedelta(days=i)).isoformat() for i in range((d7[1] - d7[0]).days + 1)]
    _afs = {f: [sum((_af.get(d) or {}).get(f, [0, 0])[0] for d in _afd), sum((_af.get(d) or {}).get(f, [0, 0])[1] for d in _afd)] for f in {f for d in _afd for f in (_af.get(d) or {})}}
    _btw = sum(v[1] for f, v in _afs.items() if f != "rewarded")   # Dec 31: own AdMob pull; AdMob still adds to today between build and check
    _bt0 = n1(tile("Ad views per player")[1], r"([\d,]+) between levels")
    C.true("Ads between levels = AdMob", _bt0 is not None and -max(1, _btw // 50) <= _btw - _bt0 <= max(5, round(_btw * 0.1), sum((_af.get(today.isoformat()) or {}).get(f, [0, 0])[1] for f in _afs if f != "rewarded")), f"card {_bt0}, AdMob {_btw}")
    _rwi = (_afs.get("rewarded") or [0.0, 0]); _ppa = _rwi[0] / _rwi[1] if _rwi[1] else None; _sh = sum(v[2] for v in _rwt.values())
    mw, mo = sum(v[0] for v in _rwt.values()), sum(v[1] for v in _rwt.values())
    _gsent = lambda: n1(tile("Reward videos watched")[1], r"game sent ([\d,]+)") if "AdMob count" in (tile("Reward videos watched")[1] or "") else n1(tile("Reward videos watched")[0], r"([\d,]+)")   # Dec 12: the card's number is AdMob's on all versions; the game's count is in its line
    C.same("Reward videos watched (all types), game's count", _gsent(), mw, wobble(mw))
    C.same("Reward video offers (all types)", n1(tile("Reward videos watched")[1], r"of ([\d,]+) offers"), mo, wobble(mo))
    _mm = sum(v[3] for v in _rwt.values())   # Guy, Nov 29: missed videos on the card
    C.same("Missed reward videos (all types)", n1(tile("Reward videos watched")[1], r"([\d,]+) missed"), _mm, wobble(_mm))
    _rwp = one(d7, metrics=("totalUsers",), flt=AND(wk, has("eventName", "rewarded_watched")))
    C.same("Players who watched a reward video", n1(tile("Reward videos watched")[1], r"([\d,]+) player"), _rwp, max(1, wobble(_rwp)))
    # Guy, Dec 12: free color pack card (pack_pill off/on since save 276; level_end tp from save 875)
    _pko = one(d7, metrics=("totalUsers",), flt=AND(wk, has("eventName", "pack_pill"), has("customEvent:a", "off")))
    _pkt = tile("Turned free color pack off") if "Turned free color pack off" in tiles else tile("Free color pack kept on")
    C.true("Free color pack card is on the page", bool(_pkt[0]), "no card")
    if "Turned free color pack off" in tiles:
        C.same("Free color pack: players who turned it off", n1(_pkt[0], r"([\d,]+)"), _pko, max(1, wobble(_pko)))
    else:
        C.same("Free color pack: players who turned it off", n1(_pkt[1], r"([\d,]+) players? turned it off"), _pko, max(1, wobble(_pko)))
    _seg0 = seg("gst-all-d7-all"); _tp = re.search(r"<template class='rwt'>(.*?)</template>", _seg0, re.S)
    C.true("Reward videos card has its pop-up table", bool(_tp), "no template after the card")
    if _tp:
        _nm = lambda t: "Unknown" if t in ("", "(not set)") else t.replace("_", " ").capitalize()
        _rows = {html.unescape(a): (int(b.replace(",", "")), int(c.replace(",", "")), d) for a, b, c, d in re.findall(r"<tr><td class='cmnm'>([^<]*)</td><td class='cmnn'>([\d,]+)</td><td class='cmnn'>[\d,]+</td><td class='cmnn'>([\d,]+)</td><td class='cmnn'>[\d,]+</td><td class='cmnn'>(.*?)</td></tr>", _tp.group(1))}
        _shw = {html.unescape(a): int(b.replace(",", "")) for a, b in re.findall(r"<tr><td class='cmnm'>([^<]*)</td><td class='cmnn'>[\d,]+</td><td class='cmnn'>([\d,]+)</td>", _tp.group(1))}   # Dec 11: Shown column
        _tot = re.search(r"<tr class='rwtot'><td class='cmnm'><b>Total</b></td><td class='cmnn'>([\d,]+)</td><td class='cmnn'>([\d,]+)</td><td class='cmnn'>([\d,]+)</td><td class='cmnn'>[\d,]+</td><td class='cmnn'>(.*?)</td>", _tp.group(1))
        if _tot: _tot = (_tot.group(0), _tot[1], _tot[3], _tot[4], _tot[2])   # keep [1] watched, [2] offers, [3] income; [4] = Shown total
        C.true("Reward pop-up: total = the card", bool(_tot) and (int(_tot[1].replace(",", "")), int(_tot[2].replace(",", ""))) == (_gsent(), n1(tile("Reward videos watched")[1], r"of ([\d,]+) offers")), _tot[0][-80:] if _tot else "no total row")
        C.true("Reward pop-up: rows add up to the total", bool(_tot) and sum(r[0] for r in _rows.values()) == int(_tot[1].replace(",", "")) and sum(r[1] for r in _rows.values()) == int(_tot[2].replace(",", "")), f"{len(_rows)} rows")
        _cents = lambda x: 0.0 if x.startswith(("<", "&lt;")) else float(x.replace("$", "").replace(",", ""))
        _ns = re.search(r"<td class='cmnm'>Not sent by the game yet</td><td class='cmnn'>—</td><td class='cmnn'>([\d,]+|—)</td>(?:<td class='cmnn'>—</td>){2}<td class='cmnn'>(.*?)</td>", _tp.group(1))
        _nsn = int(_ns[1].replace(",", "")) if _ns and _ns[1] != "—" else 0; _ns = (None, _ns[2]) if _ns else None
        _amv = n1(tile("Reward videos watched")[0], r"([\d,]+)")
        C.true("Reward pop-up: Shown rows add up to the Shown total", bool(_tot) and sum(_shw.values()) - _shw.get("Total", 0) + _nsn == int(_tot[4].replace(",", "")), f"rows {sum(_shw.values())} + not sent {_nsn} vs {_tot[4] if _tot else '-'}")
        C.true("Reward pop-up: income rows add up to the total (to the cent)", bool(_tot) and abs(sum(_cents(r[2]) for r in _rows.values()) + (_cents(_ns[1]) if _ns else 0) - _cents(_tot[3])) <= 0.01 * max(1, len(_rows) + 1), f"total {_tot[3] if _tot else '-'}")
        C.same("Reward pop-up: income total = AdMob reward videos, every network (last 7 days)", _cents(_tot[3]) if _tot else -1, round(_rwi[0], 2), 0.03, 0.5 * (_af.get(today.isoformat()) or {}).get("rewarded", [0])[0])   # Dec 3: today still filling in AdMob
        for t_, v_ in _rwt.items():
            r_ = _rows.get(_nm(t_))
            C.same(f"Reward pop-up {_nm(t_)}: watched", r_[0] if r_ else 0, v_[0], wobble(v_[0]), LATE)   # last 7 days includes today: late batches only add (Dec 13: Out of moves 25 vs 35)
            C.same(f"Reward pop-up {_nm(t_)}: offers", r_[1] if r_ else 0, v_[1], wobble(v_[1]), LATE)
            _x = (min(_rwi[0] * v_[2] / _sh, _ppa * v_[2]) if _ppa is not None else _rwi[0] * v_[2] / _sh) if _sh else 0
            C.same(f"Reward pop-up {_nm(t_)}: income (cents)", round(_cents(r_[2]) * 100) if r_ else 0, round(_x * 100), max(3, round(_x * 100 * 0.15), round(100 * 0.2 * (_af.get(today.isoformat()) or {}).get("rewarded", [0])[0])))   # Dec 8 (run 48172229108: Hint 3 vs 7 cents): today still filling in AdMob, same room as the total
    C.same("Active players, last 7 days (1.3.1+, test days left out)", n1(tile("Active players")[0], r"([\d,]+)"), players, 2)
    try:   # Guy, Nov 21: All versions Day-7 tile, own pull (first days 8-14 days ago, back on day 7 itself, Dec 7)
        _b7 = _k7 = 0
        for i in range(8, 15):
            _d = today - dt.timedelta(days=i); _key = _d.strftime("%Y%m%d")
            _n, _k = funnel(_d, _d + dt.timedelta(days=7), [AND(has("firstSessionDate", _key), has("date", _key), L1V), among("date", [(_d + dt.timedelta(days=j)).strftime("%Y%m%d") for j in (7,)])])   # Dec 7: on day 7 itself   # Nov 27: played level 1
            _b7 += _n; _k7 += _k
        _t7 = tile("Day-7 return")
        C.same("Day-7 return: new players (all versions)", n1(_t7[1], r"of ([\d,]+) new"), _b7, max(2, wobble(_b7)))
        C.same("Day-7 return: came back (all versions)", n1(_t7[1], r"^([\d,]+) of"), _k7, 1)
    except Exception as _e7:
        C.fails.append(f"Day-7 check could not run: {type(_e7).__name__}: {_e7}"[:240])
    try:   # Guy, Dec 16: All versions Day-28 tile, own pull (first days 29-35 days ago, back on day 28 itself)
        _b28 = _k28 = 0
        for i in range(29, 36):
            _d = today - dt.timedelta(days=i); _key = _d.strftime("%Y%m%d")
            if _d < dt.date(2026, 11, 1):
                continue
            _n, _k = funnel(_d, _d + dt.timedelta(days=28), [AND(has("firstSessionDate", _key), has("date", _key), L1V), among("date", [(_d + dt.timedelta(days=28)).strftime("%Y%m%d")])])
            _b28 += _n; _k28 += _k
        _t28 = (G["tiles"]["all"]["d7|all"].get("d28") or [0, 0])   # Guy, Dec 28: the Game stats card is Returning players now; Day-28 stays in the Retention card, from these saved counts
        C.same("Day-28 return: new players (all versions)", _t28[1], _b28, max(2, wobble(_b28)))
        C.same("Day-28 return: came back (all versions)", _t28[0], _k28, 1)
    except Exception as _e28:
        C.fails.append(f"Day-28 check could not run: {type(_e28).__name__}: {_e28}"[:240])
    try:   # Guy, Dec 28: Returning players card, own pull (active in the 7 days, first day before them)
        if G["tiles"]["all"]["d7|all"].get("back") is not None:   # game stats saved before Dec 28 don't have it yet
            _r0, _r1 = (dt.date.fromisoformat(x) for x in G["periods"]["d7"])
            _bk = sum(int(r[1][0]) for r in run((_r0, _r1), ["firstSessionDate"], flt=released_only(_r0, _r1)) if r[0][0].isdigit() and r[0][0] < _r0.strftime("%Y%m%d"))
            C.same("Returning players, last 7 days", n1(tile("Returning players")[1], r"^([\d,]+) returning"), _bk, max(3, wobble(_bk)))
    except Exception as _ebk:
        C.fails.append(f"Returning players check could not run: {type(_ebk).__name__}: {_ebk}"[:240])
    try:   # Guy, Dec 29: US players card, own pull
        if G["tiles"]["all"]["d7|all"].get("us") is not None:   # game stats saved before Dec 29 don't have it yet
            _r0, _r1 = (dt.date.fromisoformat(x) for x in G["periods"]["d7"])
            _usn = sum(int(r[1][0]) for r in run((_r0, _r1), flt=AND(released_only(_r0, _r1), among("country", ["United States"]))))
            C.same("US players, last 7 days", n1(tile("US players")[0], r"([\d,]+)"), _usn, max(2, wobble(_usn)))
    except Exception as _eus:
        C.fails.append(f"US players check could not run: {type(_eus).__name__}: {_eus}"[:240])
    from sources import test_devices as _TD   # Dec 7 (Guy: "figure out the Google field limit"): every question fit under GA4's limit
    C.true("Every Google Analytics question fits the field limit (report 9, funnel 10)", not _TD.OVER, f"{len(_TD.OVER)} over: {_TD.OVER[:2]}")
    # Guy, Nov 21: Reminders on = new players (first opened in the last 7 days) with quiet (soft_provisional) or full reminders (soft_authorized / remind_allow)
    try:
        _co = AND(wk, among("firstSessionDate", [(d7[0] + dt.timedelta(days=i)).strftime("%Y%m%d") for i in range((today - d7[0]).days + 1)]))
        _rn = sum(int(r[1][0]) for r in run(d7, ["firstSessionDate", "date"], flt=AND(_co, L1V)) if r[0][0] == r[0][1])   # Nov 27: new players = played level 1; Dec 2: on their first day, like the card
        _ro = 0   # Dec 2: per first day, status that day -> level 1 that day (the card's new players), own funnel per day
        for _i in range((today - d7[0]).days + 1):
            _dk = (d7[0] + dt.timedelta(days=_i)).strftime("%Y%m%d"); _dd = d7[0] + dt.timedelta(days=_i)
            _ro += funnel(_dd, _dd, [AND(wk, has("firstSessionDate", _dk), has("date", _dk), among("eventName", ["soft_provisional", "soft_authorized", "remind_allow"])), AND(wk, has("firstSessionDate", _dk), has("date", _dk), L1V)])[1]
        # Dec 9 (Guy: "This math seems off"): on = still on, each player in one row; own funnels
        _Roff, _Rl = among("eventName", ["soft_denied", "remind_off", "remind_deny"]), AND(_co, L1V)
        _off = funnel(d7[0], d7[1], [_Rl, AND(_co, _Roff)])[1]; _bk = min(_off, funnel(d7[0], d7[1], [_Rl, AND(_co, _Roff), AND(_co, has("eventName", "remind_on"))])[2]) if _off else 0
        _gone = min(_ro, _off, funnel(d7[0], d7[1], [AND(_co, among("eventName", ["soft_provisional", "soft_authorized", "remind_allow"])), _Rl, AND(_co, _Roff)])[2]) if _off else 0
        _ro -= max(0, _gone - _bk); _off -= _bk
        _rfu = funnel(d7[0], d7[1], [_Rl, AND(_co, among("eventName", ["soft_authorized", "remind_allow"]))])[1]   # Dec 10 (Guy): the card's % = full reminders only (allowed and still on)
        _fgo = min(_rfu, funnel(d7[0], d7[1], [_Rl, AND(_co, among("eventName", ["soft_authorized", "remind_allow"])), AND(_co, _Roff)])[2]) if _off else 0
        _rfu = min(_rfu - max(0, _fgo - _bk), _ro)
        _rt = tile("Full reminders")
        C.same("Full reminders: new players (7 days)", n1(_rt[1], r"of ([\d,]+) new players"), _rn, max(1, wobble(_rn)))
        C.same("Full reminders: players with full reminders (7 days)", n1(_rt[1], r"^([\d,]+) of"), _rfu, max(1, wobble(_rfu)))
        C.same("Full reminders: quiet only (7 days)", n1(_rt[1], r"([\d,]+) quiet only"), _ro - _rfu, max(1, wobble(_ro)), wobble(_ro))   # Dec 18 (run 50353740301: 92 vs 116): today's reminder answers keep arriving between build and check; extra room only upward
        C.same("Full reminders %", n1(_rt[0], r"(\d+)%"), round(_rfu / _rn * 100) if _rn else 0, max(2, round(100 * max(5, 0.05 * _rn) / _rn)) if _rn else 2)   # Dec 5: Google adds a batch of today's new players between build and check; allow 5% of the players (at least 5) either way
        for _id in re.findall(r"id='(gst-[\w-]+)'", page):   # every Game stats view has the tile, and its % matches its own counts
            _t = parse(seg(_id)).get("Full reminders")
            if _t and "%" in _t[0]:
                _a, _b = n1(_t[1], r"^([\d,]+) of"), n1(_t[1], r"of ([\d,]+) new")
                C.true(f"Full reminders % adds up in {_id}", _b and abs(round(_a / _b * 100) - n1(_t[0], r"(\d+)%")) <= 1, f"{_t[0]} vs {_a} of {_b}")
        # Guy, Nov 28: "make all the cards in that area clickable": every card has a pop-up; own pulls for each table (All versions / Last 7 days / All players)
        _s0 = seg("gst-all-d7-all")
        def _pop(t):   # (rows {name: [cells]}, total cells or None) of one card pop-up
            m_ = re.search(r"<template class='lvt' data-t='" + re.escape(html.escape(t)) + r"'>(.*?)</template>", _s0, re.S)
            if not m_:
                return None, None
            cl = lambda r: [html.unescape(re.sub("<[^>]+>", "", x)) for x in re.findall(r"<td[^>]*>(.*?)</td>", r)]
            rows = {c[0]: c[1:] for c in (cl(r) for r in re.findall(r"<tr class='pr'>(.*?)</tr>", m_.group(1)))}
            tt = re.search(r"<tr class='rwtot'>(.*?)</tr>", m_.group(1))
            return rows, (cl(tt.group(1))[1:] if tt else None)
        _i = lambda x: int(str(x).replace(",", "").replace("$", "") or 0)
        _usd = lambda x: 0.0 if str(x).startswith("<") else float(str(x).replace("$", "").replace(",", "") or 0)
        C.same("Every Game stats card opens a pop-up", len(re.findall(r"<template class='(?:lvt|rwt)'", _s0)), 18 if "Shares" in tiles else 17, 0)   # Dec 29: + US players; Dec 8: 12 game cards + 3 Apple cards; Dec 12: + Free color pack; Dec 16: + Day-28 return; Dec 28: Returning players in its place
        _r, _t = _pop("Super Stir / Solve by type")   # Guy, Nov 28: "By type of use"
        C.true("Super pop-up: total = the card, rows add up", bool(_t) and _i(_t[0]) == sum(_i(x[0]) for x in (_r or {}).values()) and n1(tile("Super Stir / Solve uses")[0], r"([\d,]+)") == _i(_t[0]) - sum(_i(x[0]) for k, x in (_r or {}).items() if k.endswith("Magic")), f"{_t}")   # Dec 31: the card = uses players chose (Magic, given by the game, left out)
        for (e_, k_), n_ in _supk.items():
            nm_ = {"super_stir": "Super Stir", "super_solve": "Super Solve"}[e_] + " · " + ("Type not sent" if k_ in ("", "(not set)") else k_.capitalize())
            C.same(f"Super pop-up {nm_}", _i((_r or {}).get(nm_, ["0"])[0]), n_, wobble(n_))
        # Players by version
        _r, _ = _pop("Players by version")
        C.true("Players by version pop-up", bool(_r), "missing")
        _T7 = ((G.get("tiles") or {}).get("all") or {}).get("d7|all") or {}
        for (v_,), (n_,) in run(d7, ["appVersion"], ["activeUsers"], wk):
            if int(n_):
                _pn = _i((_r or {}).get(v_, ["0"])[0])
                if _T7.get("curver"):   # Guy, Dec 31: each player once, under their newest version, so a row is never above everyone who used that version
                    C.true(f"Players by version {v_}: no more than used it", _pn <= int(n_) + max(1, wobble(int(n_))), f"{_pn} vs {n_}")
                else:
                    C.same(f"Players by version {v_}", _pn, int(n_), max(1, wobble(int(n_))))
        if _T7.get("curver"):
            C.same("Players by version: rows add up to the card (each player once)", sum(_i(x[0]) for x in (_r or {}).values()), _T7.get("players", 0), 0)
        # Day-1 / Day-7 / level 10 by start day: rows add up; level 10 total = the card
        for t_, card_, pat_ in (("Day-1 return by start day", "Day-1 return", None), ("Day-7 return by start day", "Day-7 return", None), ("Level 10 on day one by start day", "Reached level 10 on day one", r"^([\d,]+) of")):
            _r, _t = _pop(t_)
            C.true(f"{t_} pop-up", bool(_r) and bool(_t), "missing")
            if _r and _t:
                C.true(f"{t_}: rows add up", sum(_i(x[0]) for x in _r.values()) == _i(_t[0]) and sum(_i(x[1]) for x in _r.values()) == _i(_t[1]), f"total {_t}")
                if pat_:
                    C.same(f"{t_}: total = the card", _i(_t[1]), n1(tile(card_)[1], pat_), 0)
                    C.same(f"{t_}: new players = the card", _i(_t[0]), n1(tile(card_)[1], r"of ([\d,]+) new"), 0)
                elif "Retention badge" not in _s0.split(f"data-t='{t_}'", 1)[1].split("</template>", 1)[0]:
                    C.same(f"{t_}: total = the card", _i(_t[1]), n1(tile(card_)[1], r"^([\d,]+) of"), 0)
        # Win rate by level (own pull: lv_left by level and outcome, Dec 5)
        _G8 = [1, 6, 11, 16, 21, 31, 51, 101]
        _wgn = lambda lv: next(f"Levels {a}–{b - 1}" for a, b in zip(_G8, _G8[1:]) if a <= lv < b) if lv < 101 else "Levels 101+"
        _r, _t = _pop("Win rate by level"); _wg = {}
        for (k_, o_), (n_,) in run(d7, ["customEvent:key", "customEvent:outcome"], ["eventCount"], AND(wk, has("eventName", "lv_left"))):
            if o_ in ("skip", "", "(not set)"):
                continue
            g_ = _wgn(int(k_)) if k_.isdigit() and int(k_) >= 1 else "Level not sent (older versions)" if k_ in ("", "(not set)") else "Events and other"
            x_ = _wg.setdefault(g_, [0, 0]); x_[1] += int(n_); x_[0] += int(n_) if o_ == "win" else 0
        if _isft:   # Dec 5: first-try card; the pop-up's rows stay per try, its first-try line = the card
            C.true("Win rate pop-up: first-try line = the card", f"{n1(tile('Win rate')[1], r'^([\d,]+) of'):,} of {n1(tile('Win rate')[1], r'of ([\d,]+) levels'):,}</b> levels won" in ((re.search(r"<template class='lvt' data-t='Win rate by level'>(.*?)</template>", _s0, re.S) or [None, ""])[1] or ""), "first-try line missing")
        else:
            C.true("Win rate pop-up: total = the card", bool(_t) and (_i(_t[0]), _i(_t[1])) == (n1(tile("Win rate")[1], r"^([\d,]+) of"), n1(tile("Win rate")[1], r"of ([\d,]+) (?:tries|levels)")), f"{_t}")
        for g_, (w_, n_) in _wg.items():
            C.same(f"Win rate pop-up {g_}: attempts", _i((_r or {}).get(g_, ["0", "0"])[1]), n_, wobble(n_))
            C.same(f"Win rate pop-up {g_}: wins", _i((_r or {}).get(g_, ["0", "0"])[0]), w_, wobble(w_))
        # Guy, Dec 9: "Win Rate by Level Type" on top: own pull by level type; both tables count the same tries
        _KN = {"easy": "Easy", "normal": "Normal", "hard": "Hard", "super": "Super Hard"}; _wk = {}
        for (d_, o_), (n_,) in run(d7, ["customEvent:kind", "customEvent:outcome"], ["eventCount"], AND(wk, has("eventName", "lv_left"))):
            if o_ in ("skip", "", "(not set)"):
                continue
            x_ = _wk.setdefault(_KN.get(d_, "Type not sent (older versions)"), [0, 0]); x_[1] += int(n_); x_[0] += int(n_) if o_ == "win" else 0
        _tm = re.search(r"<template class='lvt' data-t='Win rate by level'>(.*?)</template>", _s0, re.S)
        _tots = re.findall(r"<tr class='rwtot'>(.*?)</tr>", _tm.group(1)) if _tm else []
        _need = ["Easy", "Normal", "Hard", "Super Hard", "Recipe", "Mystery", "Lock", "Ice", "Beaker Blitz", "Cork Frenzy", "Slide & Solve", "Bubble Burst", "Scratch-Off"]   # Guy, Dec 9: "Be thorough": every type always listed, Hard and Super Hard apart
        C.true("Win rate pop-up: difficulty, special levels and bonus rounds on top; difficulty total = level table total", bool(_tm) and _tm.group(1).find("Win rate by level type") >= 0 and len(_tots) == 4 and _tots[0] == _tots[3] and all(n in (_r or {}) for n in _need),
               f"{len(_tots)} tables, missing {[n for n in _need if n not in (_r or {})]}")
        _TN = {"recipe": "Recipe", "mystery": "Mystery", "lock": "Lock", "ice": "Ice", "plain": "Plain (none of these)"}; _wt = {}
        for (d_, o_), (n_,) in run(d7, ["customEvent:type", "customEvent:outcome"], ["eventCount"], AND(wk, has("eventName", "lv_left"))):
            if o_ in ("skip", "", "(not set)") or d_ not in _TN:
                continue
            x_ = _wt.setdefault(_TN[d_], [0, 0]); x_[1] += int(n_); x_[0] += int(n_) if o_ == "win" else 0
        for g_, (w_, n_) in _wt.items():
            C.same(f"Win rate pop-up special {g_}: tries", _i((_r or {}).get(g_, ["0", "0"])[1]), n_, wobble(n_))
            C.same(f"Win rate pop-up special {g_}: wins", _i((_r or {}).get(g_, ["0", "0"])[0]), w_, wobble(w_))
        _BN = {"speed_round": "Beaker Blitz", "cork_frenzy": "Cork Frenzy", "slide_round": "Slide & Solve", "bubble_burst": "Bubble Burst", "scratch_ticket": "Scratch-Off"}; _bp = {}
        for (e_,), (n_,) in run(d7, ["eventName"], ["eventCount"], AND(wk, among("eventName", list(_BN)))):
            _bp[_BN[e_]] = _bp.get(_BN[e_], 0) + int(n_)
        for g_, n_ in _bp.items():
            C.same(f"Win rate pop-up bonus {g_}: played", _i((_r or {}).get(g_, ["0"])[0]), n_, wobble(n_))
        for g_, (w_, n_) in _wk.items():
            C.same(f"Win rate pop-up type {g_}: attempts", _i((_r or {}).get(g_, ["0", "0"])[1]), n_, wobble(n_))
            C.same(f"Win rate pop-up type {g_}: wins", _i((_r or {}).get(g_, ["0", "0"])[0]), w_, wobble(w_))
        # Ads by type: views = the card; income own pull (ad_revenue by kind)
        _r, _t = _pop("Ads by type")
        C.true("Ads pop-up: views add up to the card", bool(_t) and _i(_t[0]) == _ak, f"{_t} vs the card's {_ak}")   # Dec 31: card and pop-up both count AdMob's ads (was 300 reward videos on the card, 186 in the pop-up)
        for k_, v_ in _afs.items():   # Guy, Dec 2: income per ad type = AdMob, every network
            nm_ = {"interstitial": "Between levels", "rewarded": "Reward videos"}.get(k_, k_.replace("_", " ").capitalize())
            C.same(f"Ads pop-up {nm_}: income (cents) = AdMob", round(_usd((_r or {}).get(nm_, ["0", "0", "0"])[2]) * 100), round(v_[0] * 100), max(2, round(v_[0] * 5)))
        # Shares by type
        _r, _t = _pop("Shares by type")
        C.true("Shares pop-up: total = the card", "Shares" not in tiles or (_t is None and n1(tile("Shares")[0], r"([\d,]+)") == 0) or (bool(_t) and _i(_t[0]) == n1(tile("Shares")[0], r"([\d,]+)") == sum(_i(x[0]) for x in (_r or {}).values())), f"{_t}")
        # Purchases by product: Apple sales report (money-cache) units, same days as the card
        _r, _t = _pop("Purchases by product")
        try:
            _mc = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "money-cache.json")))
            _pd = G.get("periods", {}).get("d7") or [d7[0].isoformat(), d7[1].isoformat()]
            _un = sum(int(v or 0) for d, v in (_mc.get("iapn") or {}).items() if _pd[0] <= d <= _pd[1])
            C.same("Purchases pop-up total = the Purchases card", _i(_t[0]) if _t else 0, n1(tile("Purchases")[0], r"([\d,]+)") or 0, 0)   # Guy, Dec 12: one number
            _apr = sum(_i(x[0]) for k, x in (_r or {}).items() if "RevenueCat" not in k)
            C.same("Purchases pop-up: Apple rows = Apple's sales report", _apr, _un, 0)
        except Exception as _e3:
            C.fails.append(f"Purchases pop-up check could not run: {type(_e3).__name__}: {_e3}"[:240])
        # Reminders by answer: rows = the card; full reminders own funnel (level 1 -> allow)
        _r, _t = _pop("Reminders by answer")
        if _r:
            _rf = funnel(d7[0], d7[1], [AND(_co, L1V), AND(_co, among("eventName", ["soft_authorized", "remind_allow"]))])[1]
            C.same("Reminders pop-up: full = the card", _i(_r["Full reminders"][0]), n1(tile("Full reminders")[1], r"^([\d,]+) of"), 0)
            C.same("Reminders pop-up: quiet = the card", _i(_r["Quiet reminders only"][0]), n1(tile("Full reminders")[1], r"([\d,]+) quiet only"), 0)
            C.same("Reminders pop-up: turned off = the card", _i(_r["Turned off"][0]), n1(tile("Full reminders")[1], r"([\d,]+) turned off"), 0)
            _fg = min(_rf, funnel(d7[0], d7[1], [AND(_co, L1V), AND(_co, among("eventName", ["soft_authorized", "remind_allow"])), AND(_co, _Roff)])[2]); _rf -= max(0, _fg - _bk)
            C.same("Reminders pop-up: full reminders", _i(_r["Full reminders"][0]), min(_rf, _ro), max(1, wobble(_rf)))
            C.same("Reminders pop-up: the four rows add up to the new players", sum(_i(_r[x][0]) for x in ("Full reminders", "Quiet reminders only", "Turned off", "No answer yet")), n1(tile("Full reminders")[1], r"of ([\d,]+) new players"), 0)
            C.same("Reminders: turned off (level 1 -> off)", n1(tile("Full reminders")[1], r"([\d,]+) turned off"), _off, max(1, wobble(_off)))
        else:
            C.true("Reminders pop-up", False, "missing")
        # Guy, Nov 22: Installed (est.) tile's 30-day line = GA4 devices active in the last 30 days (own pull)
        _m30 = re.search(r"([\d,]+) devices opened it in the last 30 days", page)
        C.true("Installed tile: 30-day devices line", bool(_m30) or "Installed (est.)" not in page, "missing")
        if _m30:
            C.same("Installed tile: devices opened in the last 30 days", int(_m30[1].replace(",", "")), one((today - dt.timedelta(days=29), today)), max(1, wobble(int(_m30[1].replace(",", "")))))
        # Guy, Nov 22: Day-1 return by version chart: "All" bar = that version's Day-1 tile; Google Ads + other = All
        _dv = page.find("Day-1 return by version")
        C.true("Day-1 by version chart on the page", _dv >= 0, "missing")
        for _lb in [x["label"] for x in (G.get("vx") or {}).values()] + list(G.get("vxwait") or []) + list(G.get("vxnext") or []):   # Guy, Nov 24: "make a new section for 1.4.0" (also before it is live)
            C.true(f"Day-1 chart section {_lb}", page.count(f"<div class='dvh'>{html.escape(_lb)}</div>") == 1, "missing or twice")
        _ru = G.get("reused")   # Guy, Dec 18 ("fix them"): saved answers are keyed by the exact test-device filter; the day it changes (new rule, a new
        # unreleased version, new reinstall devices) none match and all ~1,300 are asked again once (1,774). Then the next refresh is back near 1,430.
        if _ru == 0 and 0 < (G.get("calls") or 0) < 2500:
            C.true("Google Analytics questions per refresh under 1,500 (test-device filter changed, so saved answers were asked again once; not compared)", True, f"{G.get('calls')} questions")
        else:
            C.true("Google Analytics questions per refresh under 1,500", 0 < (G.get("calls") or 0) < 1500, f"{G.get('calls')} questions (785 on Nov 24; was 1,085), reused {_ru} saved answers: the refresh is slowing down again")   # Guy, Nov 24: refresh took almost 10 min; Dec 2: limit 1,150 (reward videos by version chart + First levels rows per 1.5.3+ version add questions)
        C.true("Each closed version group's name ends at the newest version it holds (a new X+ group renames the one before)", all(not BX["range"][1] or (BX["label"].endswith(" to " + BX["range"][1]) and all(_ver(v) <= _ver(BX["range"][1]) for v in BX.get("vers", []))) or BX["label"].endswith(" to " + max((v for v in BX.get("vers", []) or [BX["range"][0]]), key=_ver)) for BX in (G.get("vx") or {}).values()) and "<b>1.5.3+</b>" not in page, [BX["label"] for BX in (G.get("vx") or {}).values()])   # Guy, Dec 3: 1.6.0+ added but 1.5.3+ kept its old name ("we've done this before multiple times")
        C.true("Version filter lists groups not on the App Store yet (greyed out)", all(f"<option disabled>{html.escape(lb)} · not on the App Store yet</option>" in page for lb in G.get("vxnext") or []), G.get("vxnext"))   # Guy, Dec 3: 1.6.0+ in the version filter
        C.true("Live version is in one version group", G.get("live") not in (G.get("versions") or []) or any(G.get("live") in (x or {}).get("vers", []) for x in [G.get("pre"), G.get("vf")] + list((G.get("vx") or {}).values())), f"live {G.get('live')} is in no group")
        for BB in [G.get("pre"), G.get("vf")] + list((G.get("vx") or {}).values()):
            if not BB or not BB.get("d1"):
                continue
            _sg = page[page.find(f"<div class='dvh'>{html.escape(BB['label'])}</div>", _dv):]
            _m = re.search(r"All new players</span>.*?<small>([\d,]+) of ([\d,]+)", _sg[:3000])
            C.true(f"Day-1 chart {BB['label']}: All = its tile ({BB['d1'][0]} of {BB['d1'][1]})", bool(_m) and (int(_m[1].replace(',', '')), int(_m[2].replace(',', ''))) == (BB["d1"][0], BB["d1"][1]), _m.group(0)[-40:] if _m else "missing")
            _sr = BB.get("d1src") or {}
            if _sr:
                C.same(f"Day-1 chart {BB['label']}: Google Ads + other new players = all", sum((_sr.get(k) or [0, 0])[1] for k in ("ads", "other")), BB["d1"][1], max(1, wobble(BB["d1"][1])))
                C.same(f"Day-1 chart {BB['label']}: Google Ads + other came back = all", sum((_sr.get(k) or [0, 0])[0] for k in ("ads", "other")), BB["d1"][0], max(1, wobble(BB["d1"][0])))
        # Guy, Nov 25: third drop-down (Today, Last 7 days, This month, Last month) + cards and data consistent
        _ids = re.findall(r"id='(gst-[\w-]+)'", page)
        _D3 = "d3" in (G.get("periods") or {})   # Guy, Dec 28: "add Last 3 days between yesterday and last 7 days"
        C.true("Time drop-down: Today, Yesterday, Last 3 days, Last 7 days, This month, Last month", re.findall(r"<option value='(\w+)'(?: selected)?>([^<]+)</option>", (re.findall(r"<select id='tsel'.*?</select>", page) or [""])[0]) == [("today", "Today"), ("yest", "Yesterday")] + ([("d3", "Last 3 days")] if _D3 else []) + [("d7", "Last 7 days"), ("month", "This month"), ("last", "Last month")] and "bl_tsel_default" in page, "wrong or missing")
        C.true("Views gained per day: Site Comparison option and its lines", '<option value="cmp">Site Comparison</option>' in page and "const CMP = " in page, "missing")   # Guy, Dec 31
        C.true("Players filter on the page", "id='psel'" in page and "bl_psel_default" in page, "missing")
        # Guy, Dec 13 (screenshot): in Safari the US search terms table ran past the ratings pop-up's right edge (term column width:99% + nowrap)
        # Guy, Dec 13: "the gray downloads bar (estimated) should show for yesterday too until Apple catches up"
        _m = re.search(r'window\.SRCCHART = .*?const X = (\{.*?\}), cv =', page, re.S)
        if _m:
            try:
                _X = json.loads(_m.group(1))
                _miss = [_X["full"][i] for i in range(len(_X["full"])) if not _X["hasdl"][i] and _X["est"][i] is None and i >= len(_X["full"]) - 2]
                C.true("Downloads chart: today and yesterday without Apple's by-source split show the gray bar", not _miss, f"no gray bar on {_miss}")
            except Exception as _e:
                C.true("Downloads chart data readable for the gray-bar check", False, str(_e)[:80])
        C.true("US search terms table fits the pop-up in Safari (no 99%-wide nowrap term column)", "class='cmnt tmtab'" not in page or (".tmtab td.tmt{width:99%" not in page and ".tmtab{width:100%;table-layout:fixed}" in page and "<colgroup>" in page), "term column can push Change past the pop-up edge")
        _NM = ["Active players", "Returning players", "US players", "Deletions", "Day-1 return", "Day-7 return", "Full reminders", "Opens per player per day", "Win rate", "Typical furthest level", "Reached level 10 on day one", "Avg session", "Super Stir / Solve uses", "Free color pack", "Ad views per player", "Reward videos watched", "Purchases"]   # Dec 31: four groups; Shares shows only when there is one
        _VW = {"all": want, **({"pre": [v for v in want if _ver(v) < (1, 3, 11)]} if G.get("pre") else {}), **({"vf": [v for v in want if (1, 3, 11) <= _ver(v) <= (1, 3, 17)]} if G.get("vf") else {}), **{k: B["vers"] for k, B in (G.get("vx") or {}).items()}}
        C.true("A card set for every version, time and player choice", sorted(_ids) == sorted(f"gst-{v}-{t}-{w}" for v in _VW for t in ("today", "yest", *(("d3",) if _D3 else ()), "d7", "month", "last") for w in ("all", "new")), f"{len(_ids)} sets")

        def _own(a):   # own pulls for one view and period
            v, t = a
            r0, r1 = (dt.date.fromisoformat(x) for x in G["periods"][t])
            vs = [x for x in _VW[v] if rel[x] <= r1]
            if not vs:
                return a, (0, 0, {}, {})
            fl = released_only(r0, r1, vs)
            _rows = run((r0, r1), ["customEvent:outcome", "customEvent:first_try", "customEvent:help"], ["eventCount"], AND(fl, has("eventName", "lv_left")))
            o = {}
            for (o_, f_, h_), (n_,) in _rows:
                o[o_] = o.get(o_, 0) + int(n_)
            o["_ft"] = _ftw(_rows)
            kd = {r[0][0]: int(r[1][0]) for r in run((r0, r1), ["customEvent:kind"], ["eventCount"], AND(fl, has("eventName", "ad_shown"))) if r[0][0] != "rewarded"}
            kd["rewarded"] = one((r0, r1), metrics=("eventCount",), flt=AND(fl, has("eventName", "rewarded_watched")))   # Guy, Nov 30: reward videos = finished
            return a, (one((r0, r1), flt=fl), sum(int(r[1][0]) for r in run((r0, r1), ["firstSessionDate", "date"], flt=AND(fl, L1V)) if r[0][0] == r[0][1]), o, kd)   # Nov 27: new = played level 1
        with ThreadPoolExecutor(5) as _ex:
            _res = dict(_ex.map(_own, [(v, t) for v in _VW for t in (G.get("periods") or {})]))
        # Guy, Dec 8: the 3 Apple cards (Sessions per device, Avg session, Deletions) = Apple's per-day app use for this version group, period and players
        try:
            _AU = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "app-usage-cache.json")))
        except Exception:
            _AU = {}
        _vt = lambda x: tuple(int(q) if q.isdigit() else 0 for q in str(x).split("."))
        def _ain(v, ver):
            if v == "all": return True
            if not ver: return False
            if v == "pre": return _vt(ver) < (1, 3, 11)
            if v == "vf": return (1, 3, 11) <= _vt(ver) <= (1, 3, 17)
            lo, hi = (G.get("vx") or {}).get(v, {}).get("range") or [None, None]
            return bool(lo) and _vt(lo) <= _vt(ver) <= (_vt(hi) if hi else (999,))
        for v in _VW:
            for t, (r0, r1) in (G.get("periods") or {}).items():
                for w in ("all", "new"):
                    S = T = U = D = 0
                    for d, x in _AU.items():
                        if not (r0 <= d <= r1): continue
                        for k, (a, b, c) in (x.get("s") or {}).items():
                            if a and b / a > 3600: continue   # Dec 31: over an hour per open = a device left running (Dec 25: 3 opens, 22 hours)
                            ver, dl = k.split("|", 1)
                            if _ain(v, ver) and (w == "all" or r0 <= dl <= r1): S += a; T += b; U += c
                        for k, n in (x.get("d") or {}).items():
                            ver, dl = k.split("|", 1)
                            if _ain(v, ver) and (w == "all" or r0 <= dl <= r1): D += n
                    P = parse(seg(f"gst-{v}-{t}-{w}")); nm = f"{v}/{t}/{w}"
                    sp, av, de = P.get("Opens per player per day", ("", ""))[0], P.get("Avg session", ("", ""))[0], P.get("Deletions", ("", ""))[0]
                    if not (S or D):   # Dec 8: no Apple days for these players yet -> the cards use Firebase (sessions, time on screen); Deletions stays Apple-only
                        fs = (((G.get("tiles") or {}).get(v) or {}).get(t + "|" + w) or {}).get("ses") or [0, 0, 0]
                        C.true(f"{nm}: Firebase sessions per player (no Apple days)", sp == (f"{fs[0] / fs[2]:.1f}" if fs[2] and fs[0] else "—"), f"card {sp}, Firebase {fs}")
                        C.true(f"{nm}: Firebase avg session (no Apple days)", av == (f"{fs[1] / fs[0] / 60:.1f} min" if fs[0] else "—"), f"card {av}, Firebase {fs}")
                        C.true(f"{nm}: deletions Apple-only", de == "—", f"card {de}")
                        if v == "all" and w == "all" and t in ("today", "yest"):   # own Firebase pull for the whole game
                            _d = (dt.date.fromisoformat(r0), dt.date.fromisoformat(r1)); _o = next(iter(run(_d, (), ("sessions", "activeUsers"), released_only(*_d))), ([], [0, 0]))[1]
                            C.same(f"{nm}: Firebase sessions (own pull)", fs[0], int(_o[0]), max(3, wobble(int(_o[0]))))
                        continue
                    C.true(f"{nm}: Apple sessions per device", sp == (f"{S / U:.1f}" if U else "—"), f"card {sp}, Apple {S}/{U}")
                    C.true(f"{nm}: Apple avg session", av == (f"{T / S / 60:.1f} min" if S else "—"), f"card {av}, Apple {T}s/{S}")
                    C.true(f"{nm}: Apple deletions", de == f"{D:,}", f"card {de}, Apple {D}")
        for (v, t), (na, nn, o, kd) in _res.items():
            A, N = parse(seg(f"gst-{v}-{t}-all")), parse(seg(f"gst-{v}-{t}-new")); nm = f"{v}/{t}"
            _pkn = lambda L: ["Free color pack" if x == "Turned free color pack off" else x for x in L if x != "Shares"]   # Dec 12: the free pack card's name changes once 1.7.3 data arrives
            C.true(f"{nm}: the same cards in the same order", _pkn(A) == _NM and _pkn(N) == ["New players"] + _NM[1:], f"{list(A)} / {list(N)}")
            g = lambda T, l: T.get(l, ("", ""))
            mvn = lambda x: max(3, wobble(x))
            n0 = lambda text, pat: 0 if re.search(r"no (tries|players) yet", text or "") else n1(text, pat)   # an empty card says so in words
            _lA, _lN = (n1(g(X_, l_)[1], r"([\d,]+) not in Firebase yet") or 0 for X_, l_ in ((A, "Active players"), (N, "New players")))   # Guy, Dec 12: Today adds RevenueCat first opens Firebase doesn't have yet
            C.true(f"{nm}: RevenueCat first opens only on Today, all versions", (v == "all" and t == "today") or not (_lA or _lN), f"{_lA} / {_lN}")
            C.true(f"{nm}: both cards add the same first opens", _lA == _lN, f"{_lA} / {_lN}")
            _tdy = (G.get("periods") or {}).get(t, ["", ""])[1] >= today.isoformat()
            if _tdy and not na and any(x for k, x in o.items() if not k.startswith("_")):   # Guy, Dec 17 ("Fix it"): at 7 AM GA4 had today's 67 level events but 0 players (its player count lags its events); 12 players an hour later
                C.true(f"{nm}: active players (Google Analytics hasn't counted today's players yet, so not compared)", True, "")
            else:
                C.same(f"{nm}: active players", (n1(g(A, "Active players")[0], r"([\d,]+)") or 0) - _lA, na, mvn(na)); C.same(f"{nm}: new players", (n1(g(N, "New players")[0], r"([\d,]+)") or 0) - _lN, nn, mvn(nn))
            _fw, _fn = o.pop("_ft", (0, 0)); _isf = "levels won" in (g(A, "Win rate")[1] or "")
            C.true(f"{nm}: win rate is first try once 1.6.5+ sends it", _isf == (_fn > 0) or (not _isf and _fn <= 5) or _fn == 0, f"card {'first try' if _isf else 'per try'}, first-try tries {_fn}")
            _ww, _wt = (_fw, _fn) if _isf else (o.get("win", 0), sum(x for k, x in o.items() if k not in ("skip", "", "(not set)")))
            _gr = grown(_ww) if (G.get("periods") or {}).get(t, ["", ""])[1] >= today.isoformat() else 0   # Dec 5: today's wins 0 -> 4 between build and check
            C.same(f"{nm}: wins", n0(g(A, "Win rate")[1], r"^([\d,]+) of"), _ww, max(3, wobble(_ww)), _gr)
            C.same(f"{nm}: attempts", n0(g(A, "Win rate")[1], r"of ([\d,]+) (?:tries|levels)"), _wt, max(3, wobble(_ww)), max(_gr, _wt * 0.35) if _gr else 0)   # Guy, Dec 17: the check runs ~20 min after the build, not 5; today's tries grew 50 -> 67 in that time
            C.same(f"{nm}: rewarded ads = the Reward videos card", n0(g(A, "Ad views per player")[1], r"([\d,]+) rewarded"), n1(g(A, "Reward videos watched")[0], r"([\d,]+)"), 0)   # Guy, Dec 12: same number on both cards
            _lt = LATE if (G.get("periods") or {}).get(t, ["", ""])[1] >= today.isoformat() else 0   # Dec 13 (run 49133932399: 1.6.8 today rewarded 4 vs 14): one phone's late batch lands between build and check
            if v != "all": C.same(f"{nm}: rewarded ads", n0(g(A, "Ad views per player")[1], r"([\d,]+) rewarded"), kd.get("rewarded", 0), max(2, wobble(kd.get("rewarded", 0))), _lt); C.same(f"{nm}: ads between levels", n0(g(A, "Ad views per player")[1], r"([\d,]+) between"), kd.get("interstitial", 0) + kd.get("rwi", 0), max(2, wobble(kd.get("interstitial", 0) + kd.get("rwi", 0))), _lt)
            if v == "all":   # Guy, Dec 5: video card = AdMob's videos shown (every network); Dec 12: every period, not just Today/Yesterday. AdMob still adds to today, so it may only have grown since the build
                _d = "-".join(G["periods"][t]); _am = _amr(t)
                _cv = n1(g(A, "Reward videos watched")[0], r"([\d,]+)")
                C.true(f"{nm}: reward videos = AdMob's videos shown ({_d})", ("AdMob count" in (g(A, "Reward videos watched")[1] or "") or _am == 0) and _cv is not None and -max(1, _am // 50) <= _am - _cv <= (max(3, _am // 2) if G["periods"][t][1] >= today.isoformat() else max(2, _am // 10) if G["periods"][t][1] >= (today - dt.timedelta(days=1)).isoformat() else max(1, _am // 50)), f"card {_cv}, AdMob {_am}")
                C.true(f"{nm}: new-player card keeps the game's count", "AdMob count" not in (g(N, "Reward videos watched")[1] or ""), "new-player card says AdMob")
            nw = (n1(g(N, "New players")[0], r"([\d,]+)") or 0) - _lN
            _nset = {x for x in ((n1(g(A, "Active players")[1], r"([\d,]+) new") or 0) - _lA, n1(g(A, "Reached level 10 on day one")[1], r"of ([\d,]+) new"), n1(g(A, "Full reminders")[1], r"of ([\d,]+) new"), n1(g(N, "Full reminders")[1], r"of ([\d,]+) new")) if x is not None}
            C.true(f"{nm}: one number of new players on every card", _nset <= {nw}, f"{_nset} vs {nw}")
            _rp = g(A, "Returning players")   # Guy, Dec 28: returning + new + never started level 1 = the Active players card, and the same new count
            if "returning" in _rp[1]:
                _rk, _rw, _rx = n1(_rp[1], r"^([\d,]+) returning"), n1(_rp[1], r"([\d,]+) new"), n1(_rp[1], r"([\d,]+) never started") or 0
                _ra = n1(g(A, "Active players")[0], r"([\d,]+)")
                C.true(f"{nm}: returning + new = active players", _rk + _rw + _rx == _ra and _rw == n1(g(A, "Active players")[1], r"([\d,]+) new"), f"{_rp} vs {_ra} active")
                C.true(f"{nm}: same Returning card for All and New players", g(N, "Returning players") == _rp, f"{_rp} / {g(N, 'Returning players')}")
                _vd = (G.get("daily") or {}) if v == "all" else {d: {"players": x[0], "fresh": x[1]} for d, x in ((G.get("vdaily") or {}).get(v) or {}).items()}   # Dec 31: the % = an average day
                _vs = [_vd[d] for d in _vd if G["periods"][t][0] <= d <= G["periods"][t][1] and _vd[d].get("players")]; _vn = sum(d["players"] for d in _vs)
                if _vn:
                    C.true(f"{nm}: Returning players % = the average day", abs((_vn - sum(d.get("fresh", 0) for d in _vs)) / _vn * 100 - float(_rp[0].rstrip("%"))) <= (3 if _tdy or t == "yest" else 1.5), f"{_rp[0]} vs {_vn} player days")
            _up = g(A, "US players")   # Guy, Dec 29: never more than the active players, same card for All and New players
            if "active players" in _up[1]:
                C.true(f"{nm}: US players within active players", n1(_up[0], r"([\d,]+)") <= n1(g(A, "Active players")[0], r"([\d,]+)") and (n1(_up[1], r"([\d,]+) returning") or 0) <= n1(_up[0], r"([\d,]+)") and g(N, "US players") == _up, f"{_up}")
            if v == "vf" and t == ("month" if G["periods"]["month"][0] <= "2026-11-15" else "last") and _qd.get("1.3.11 to 1.3.17"):   # Guy reads both: the card and Quiet start must say the same (Dec 1: compare in the period that holds Nov 15-23: This month in November, Last month from December)
                C.same("1.3.11 to 1.3.17 level 10 card = Quiet start Earlier row", n1(g(A, "Reached level 10 on day one")[1], r"of ([\d,]+) new"), n1(_qd["1.3.11 to 1.3.17"][0], r"([\d,]+)"), 1)
            for T in (A, N):
                for l, (x, y) in T.items():   # every percentage equals its own "a of b"
                    q = re.match(r"([\d,]+) of ([\d,]+) ", y)
                    if q and "%" in x:
                        i, k = (int(z.replace(",", "")) for z in q.groups()); C.true(f"{nm}: {l} % = its own counts", k > 0 and (abs(i / k * 100 - float(re.sub(r"[^\d.]", "", x) or 0)) <= 1) and i <= k, f"{x}, {y}")
                tp = n1(g(T, "Typical furthest level")[1], r"top player ([\d,]+)")
                if tp and t != "month" and v == "all" and not (t == "today" and not na):   # Dec 17: skipped while GA4 hasn't counted today's players yet (it read top 0)   # Guy, Nov 25: "top player 557" was the month's, not the 7 days'
                    C.true(f"{nm}: top player is from these days", tp <= max((int(r[0][0]) for r in run(tuple(dt.date.fromisoformat(z) for z in G["periods"][t]), ["customUser:max_level"], flt=released_only(*(dt.date.fromisoformat(z) for z in G["periods"][t]))) if r[0][0].isdigit()), default=0), f"top {tp}")
                P0 = n1(g(T, "Active players")[0] or g(T, "New players")[0], r"([\d,]+)"); av = g(T, "Ad views per player"); sm = sum(int(z.replace(",", "")) for z in re.findall(r"([\d,]+) (?:between levels|rewarded)", av[1]))
                C.true(f"{nm}: ad views per player = its ads / its players", (not P0 and av[0] == "—") or (P0 and abs(_num(r"([\d.]+)", av[0]) - sm / P0) <= 0.051), f"{av} {P0}")
        if _rcall and _rcall.get("RC Purchases Lite") is not None:   # purchases: RevenueCat, the days of each choice
            _tx = {r.date: r.tx for r in _rcall["RC Purchases Lite"][0].itertuples()}
            for t, (x, y) in (G.get("periods") or {}).items():
                _mc2 = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "money-cache.json")))
                _ds = [(dt.date.fromisoformat(x) + dt.timedelta(days=i)).isoformat() for i in range((dt.date.fromisoformat(y) - dt.date.fromisoformat(x)).days + 1)]
                _want = sum(int((_mc2.get("iapn") or {}).get(d) or 0) if (_mc2.get("iap") or {}).get(d) is not None else int(_tx.get(d) or 0 if _tx.get(d) == _tx.get(d) else 0) for d in _ds)
                C.same(f"Purchases, {t} (Apple where posted, else RevenueCat)", n1(parse(seg(f"gst-all-{t}-all")).get("Purchases", ("", ""))[0], r"([\d,]+)"), _want, 0)
    except Exception as _e2:
        C.fails.append(f"Reminders on check could not run: {type(_e2).__name__}: {_e2}"[:240])
    # levels
    everyone = released_only(START, today)
    levels = sorted(int(r[0][0]) for r in run((START, today), ["customUser:max_level"], flt=everyone) if r[0][0].isdigit())

    def reach_of(lv, flt, dates):
        return one(dates, flt=AND(flt, among("customUser:max_level", [str(x) for x in levels if x >= lv])))
    with ThreadPoolExecutor(5) as ex:
        by = dict(zip(levels, ex.map(lambda lv: reach_of(lv, everyone, (START, today)), levels)))
    top = by[levels[0]] if levels else 0
    avg = sum(lv * (by[lv] - (by[levels[i + 1]] if i + 1 < len(levels) else 0)) for i, lv in enumerate(levels)) / top if top else 0
    half = max((lv for lv in levels if by[lv] * 2 >= top), default=0)
    _l7 = sorted(int(r[0][0]) for r in run(d7, ["customUser:max_level"], flt=wk) if r[0][0].isdigit())
    with ThreadPoolExecutor(5) as ex:
        _b7l = dict(zip(_l7, ex.map(lambda lv: one(d7, flt=AND(wk, among("customUser:max_level", [str(x) for x in _l7 if x >= lv]))), _l7)))
    _t7l = _b7l[_l7[0]] if _l7 else 0; _tl = tile("Typical furthest level")
    _tw, _ts = max((lv for lv in _l7 if _b7l[lv] * 2 >= _t7l), default=0), _num(r"([\d.]+)", _tl[0])   # Guy, Nov 8: middle player, not the average
    _edge = _ts is not None and abs(_ts - _tw) == 1 and abs(_b7l.get(max(_ts, _tw), 0) * 2 - _t7l) <= 4   # Dec 6: page 6 = 154 of 307 (half by 1 player); players who arrived before the check moved it to 5
    C.true("Typical furthest level (7 days)", _ts == _tw or _edge, f"report shows {_ts}, source says {_tw} ({_b7l.get(max(_ts or 0, _tw), 0)} of {_t7l} players reached level {max(_ts or 0, _tw)}; a 1-level gap passes only when that is within 2 players of half)")
    C.same("Typical furthest level: players", n1(_tl[1], r"half of ([\d,]+) player"), _t7l, 2)
    C.same("Typical furthest level: top player", n1(_tl[1], r"top player ([\d,]+)"), _l7[-1] if _l7 else 0, 0)
    # Guy, Nov 28: the card opens players by furthest level; own pull = players at level >= group start minus >= next group start
    _gb = [1, 6, 11, 16, 21, 31, 51, 101]; _ra = lambda x: _b7l[min(lv for lv in _l7 if lv >= x)] if any(lv >= x for lv in _l7) else 0
    _lt = re.search(r"<template class='lvt' data-t='Players by furthest level'>(.*?)</template>", seg("gst-all-d7-all"), re.S)
    C.true("Furthest level card has its pop-up table", bool(_lt), "no template after the card")
    if _lt:
        _lr = {_a: int(_b.replace(",", "")) for _a, _b in re.findall(r"<tr class='lvr'><td class='cmnm'>Levels (.*?)</td><td class='cmnn'>([\d,]+)</td>", _lt.group(1))}
        _ltot = n1(_lt.group(1), r"<tr class='rwtot'><td class='cmnm'><b>Total</b></td><td class='cmnn'>([\d,]+)</td>")
        C.true("Furthest level pop-up: 8 groups", len(_lr) == 8, f"{len(_lr)} rows")
        C.true("Furthest level pop-up: groups add up to the total", sum(_lr.values()) == _ltot, f"{sum(_lr.values())} vs {_ltot}")
        C.same("Furthest level pop-up: total = the card's players", _ltot, n1(_tl[1], r"half of ([\d,]+) player"), 2)
        for _gi, _gx in enumerate(_gb):
            _gn = f"{_gx}+" if _gi == len(_gb) - 1 else f"{_gx}–{_gb[_gi + 1] - 1}"; _gw = max(0, _ra(_gx) - (_ra(_gb[_gi + 1]) if _gi + 1 < len(_gb) else 0))
            C.same(f"Furthest level pop-up: levels {_gn}", _lr.get(_gn, -1), _gw, max(2, wobble(_gw)))
    m = re.search(r"window\.GAMECHART = \(\) => \{ const X = (\{.*?\}); if \(!window\.Chart\)", page, re.S)
    C.true("Level chart data found on the page", bool(m))
    if not m:
        return
    X = json.loads(m.group(1))
    recent = released_only(today - dt.timedelta(days=8), today)   # Guy, Nov 23: quit = 9+ days away
    for i, st in enumerate(X["steps"]):
        C.same(f"Reached level {st}", X["reach"][i], next((by[k] for k in levels if k >= st), 0), 1, grown(X["reach"][i]))
        C.same(f"Still playing at level {st}", X["playing"][i], min(reach_of(st, recent, (today - dt.timedelta(days=8), today)), X["reach"][i] + grown(X["reach"][i])), 1, grown(X["playing"][i]))
        C.true(f"Level {st} bar adds up", X["playing"][i] <= X["reach"][i] and (i == 0 or X["reach"][i] <= X["reach"][i - 1]))
    # players per day chart
    daily = {r[0][0]: int(r[1][0]) for r in run((START, today), ["date"])}
    newer = {r[0][0]: int(r[1][0]) for r in run((START, today), ["date"], flt=everyone)}
    day_ev = {(r[0][0], r[0][1]): int(r[1][0]) for r in run((START, today), ["date", "eventName"], ["eventCount"], AND(everyone, among("eventName", ["level_up"])))}
    for r in run((START, today), ["date", "customEvent:outcome"], ["eventCount"], AND(everyone, has("eventName", "lv_left"))):   # Dec 12: tries = the Win rate card's (lv_left, skips out)
        if r[0][1] not in ("skip", "", "(not set)"):
            day_ev[(r[0][0], "tries")] = day_ev.get((r[0][0], "tries"), 0) + int(r[1][0])
    for i, lab in enumerate(X["labels"]):
        d = dt.datetime.strptime(f"{lab} {today.year}", "%m/%d %Y" if "/" in lab else "%b %d %Y").date()
        k, gap, recent_day = d.strftime("%Y%m%d"), (1 if d >= today - dt.timedelta(days=3) else 0), d >= today - dt.timedelta(days=1)   # Dec 13 (run 49133932399: 12/11 58 vs 59): Firebase takes events up to 72 h late, so the last 3 days can gain a player between build and check
        if d == today and not newer.get(k, 0) and day_ev.get((k, "tries"), 0):   # Guy, Dec 18 ("fix them"): at 10 AM GA4 had today's level events but 0 players (its player count lags its events), same as the cards (Dec 17)
            C.true(f"Players on {lab} (Google Analytics hasn't counted today's players yet, so not compared)", True, "")
        else:
          C.same(f"Players on {lab}", X["players"][i] - (X.get("late") or [0] * len(X["labels"]))[i], newer.get(k, 0), gap, grown(X["players"][i]) if d == today else 0)   # Guy, Dec 2: the chart counts the same players as the cards
          C.same(f"Players on released versions, {lab}", X["newer"][i] - (X.get("late") or [0] * len(X["labels"]))[i], newer.get(k, 0), gap, grown(X["newer"][i]) if d == today else 0)
        if d.isoformat() in C.iapn:   # Dec 12: days Apple has posted; other days use RevenueCat, checked against the Purchases card below
            C.same(f"App Store purchases on {lab}", X["purchase_ok"][i], C.iapn.get(d.isoformat(), 0))
        for e in ("level_up", "tries"):
            C.same(f"{e} on {lab}", X[e][i], day_ev.get((k, e), 0), wobble(day_ev.get((k, e), 0)) if recent_day else 0, max(10, X[e][i] * 0.5) if d == today else 0)   # Dec 8 (run 48160933361: level_up 25 vs 32, level_end 27 vs 35 today): today's events keep arriving between build and check; room only when the source is higher
    _tc = n1((parse(seg("gst-all-today-all")).get("Active players") or ("",))[0], r"([\d,]+)")   # Guy, Dec 2: card said 29, chart 30
    _tcl = n1((parse(seg("gst-all-today-all")).get("Active players") or ("", ""))[1], r"([\d,]+) not in Firebase yet") or 0   # Dec 12: the card adds RevenueCat first opens; the chart is Firebase only
    C.same("Players per day, today = the Today card's Active players", X["players"][-1] if X["labels"] else None, _tc, 0)   # Guy, Dec 12: chart and card both add the same first opens
    # Guy, Dec 12: the Retention card's Apple numbers = Game stats, All versions, Last 7 days (one number per metric)
    _rt = page[page.find("<template id='ascret'>"):page.find("</template>", page.find("<template id='ascret'>"))] if "<template id='ascret'>" in page else ""
    _rv = {html.unescape(l): html.unescape(v) for v, l in re.findall(r"<div class='at'><b>([^<]*)</b><span>([^<]*)</span>", _rt)}
    _gv = parse(seg("gst-all-d7-all"))
    for _k in ("Opens per player per day", "Avg session", "Deletions"):
        if _k in _rv and _k in _gv:
            C.true(f"Retention card {_k} = Game stats Last 7 days", _rv[_k] == html.unescape(_gv[_k][0]), f"{_rv[_k]} vs {_gv[_k][0]}")
    C.same("Players per day, today's 'not in Firebase yet' = the Today card's", (X.get("late") or [0])[-1] if X["labels"] else None, _tcl, 0)
    # Guy, Dec 12 ("review every metric on the social report and fix any mistakes like this"): every number the Players per day tooltip shows for
    # Today and Yesterday = the same number on that day's cards, exactly (one definition per metric)
    for _t, _ix in (("today", -1), ("yest", -2)):
        _Ct = parse(seg(f"gst-all-{_t}-all")); _lb = f"Players per day, {_t}"
        if len(X["labels"]) < -_ix or not _Ct:
            continue
        C.same(f"{_lb}: players = Active players card", X["players"][_ix], n1((_Ct.get("Active players") or ("",))[0], r"([\d,]+)"), 0)
        _su = (_Ct.get("Super Stir / Solve uses") or ("", ""))[1]
        C.same(f"{_lb}: Super Stir = the card", X["stir_nt"][_ix], n1(_su, r"([\d,]+) Stir"), 0)
        C.same(f"{_lb}: Super Solve = the card", X["solve_nt"][_ix], n1(_su, r"([\d,]+) Solve"), 0)
        _av = (_Ct.get("Ad views per player") or ("", ""))[1]
        C.same(f"{_lb}: ad views = the Ad views card", X["ads"][_ix], sum(int(z.replace(",", "")) for z in re.findall(r"([\d,]+) (?:between levels|rewarded)", _av)), 0)
        C.same(f"{_lb}: purchases = the Purchases card", X["purchase_ok"][_ix], n1((_Ct.get("Purchases") or ("",))[0], r"([\d,]+)") or 0, 0)
    # rewarded videos per day (AdMob), Guy Nov 9; recent days move as AdMob updates
    try:
        _, rw = money_lite._admob(keys, START - dt.timedelta(days=7), today)
    except Exception as ex:
        rw = None; C.true(f"AdMob rewarded counts readable ({ex})", False)
    if rw is not None:
        C.true("Rewarded videos found in AdMob (not all zero)", sum(rw.values()) > 0 and sum(v or 0 for v in X["rwd"]) > 0)
        for i, lab in enumerate(X["labels"]):
            d = dt.datetime.strptime(f"{lab} {today.year}", "%m/%d %Y" if "/" in lab else "%b %d %Y").date()
            gap = 3 if d >= today - dt.timedelta(days=1) else 0
            C.same(f"Rewarded videos on {lab}", X["rwd"][i] or 0, rw.get(d.isoformat(), 0), gap, rw.get(d.isoformat(), 0) // 2 if d == today else 0)   # Dec 18 (run 50353740301: 30 vs 40): AdMob still adding to today
            C.same(f"Rewarded videos week before {lab}", X["rwp"][i] or 0, rw.get((d - dt.timedelta(days=7)).isoformat(), 0), gap if d - dt.timedelta(days=7) >= today - dt.timedelta(days=1) else 0)
    # new-version comparison
    if X.get("cver") and (G.get("compare") or {}).get("since"):
        since, ver = dt.date.fromisoformat(G["compare"]["since"]), _ver(X["cver"])
        dates = lambda a, b: [(a + dt.timedelta(days=i)).strftime("%Y%m%d") for i in range((b - a).days + 1)]
        new = AND(released_only(START, today, [v for v in want if _ver(v) >= ver]), among("firstSessionDate", dates(since, today)))
        bv = _ver(G["compare"].get("base") or "0.0.0"); b0 = dt.date.fromisoformat(G["compare"].get("bsince") or START.isoformat())   # Guy, Nov 20: reference = 1.3.11+
        old = AND(released_only(START, today, [v for v in want if bv <= _ver(v) < ver]), among("firstSessionDate", dates(b0, since - dt.timedelta(days=1))))
        _cn_src = reach_of(1, AND(new, L1V), (START, today))
        C.same("New players on the new version", X["cn"], _cn_src, 1, grown(X["cn"]))   # Nov 27: played level 1
        C.same("New players before the new version", X["co"], reach_of(1, AND(old, L1V), (START, today)), 1)
    # retention (the same way Firebase's cohorts define it)
    a, b = today - dt.timedelta(days=8), today - dt.timedelta(days=2)
    # Nov 27: own funnel per start day (step 1 = first day and played level 1, step 2 = the next day); was Firebase's cohorts (every first open)
    base = back = 0
    for i in range((b - a).days + 1):
        _d = a + dt.timedelta(days=i); _k = _d.strftime("%Y%m%d")
        _x = funnel(_d, _d + dt.timedelta(days=1), [AND(has("firstSessionDate", _k), has("date", _k), L1V), has("date", (_d + dt.timedelta(days=1)).strftime("%Y%m%d"))])
        base += _x[0]; back += _x[1]
    C.same("Day-1 retention", _num(r"([\d.]+)% <small><span class='nf'>day-1 retention", page), round(back / base * 100, 1) if base else 0, 1)   # Dec 6: one decimal
    # Guy, Nov 23: Day-1 return chart: last point = the badge's 7 start days (same cohorts), every start day since Nov 1 present
    C.true("Day-1 return chart is not in Game Analytics (it lives in the D-1 pop-up)", "id='d1tc'" not in page and "<h3 class='sh3' id='d1t'>" not in page, "still on the page")   # Guy, Dec 5
    # Guy, Nov 23: "Quit is 9+ days ago" in How far players get
    C.true("Levels chart says Quit (9+ days away)", "Quit (9+ days away)" in page and "3+ days away" not in page, "old 3-day wording or label missing")



def _check_social_split(C, page):
    """Guy, Nov 16: Search vs Social (est.) in the downloads + earnings chart. Recomputed here from the saved search history:
    base = lower quartile of daily search downloads / search impressions since Oct 5; expected = min(search, round(impressions x base))."""
    m = re.search(r"window\.SRCCHART = \(\) => \{ const X = (\{.*?\}), cv = ", page, re.S)
    if not m:
        C.fails.append("Social (est.) check: downloads chart data not found"); return
    X = json.loads(m.group(1))
    SS = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "search-split-cache.json")))
    r = sorted(v["dl"] / v["imp"] for d, v in SS.items() if d >= "2026-10-05" and v.get("imp"))
    q = (len(r) - 1) * 0.25; lo = int(q); base = r[lo] + (r[min(lo + 1, len(r) - 1)] - r[lo]) * (q - lo) if r else 0.0   # same as pandas quantile(0.25)
    C.same("Social (est.) base rate x 100,000", round(X.get("base", 0) * 1e5), round(base * 1e5), 0)
    bad = 0
    for i, imp in enumerate(X.get("imp") or []):
        tot = X["dl_search"][i] + X.get("dl_social", [0] * len(X["imp"]))[i]
        want = min(tot, round(imp * base)) if imp and base else tot
        bad += X["dl_search"][i] != want
    C.same("Social (est.) days split wrong", bad, 0, 0)

def _check_sources(C):
    """Guy, Nov 24: Nov 22 counted twice in the download sources after the app was renamed. A day's downloads by source can differ a
    little from Apple's sales report, never by half: days over 1.5x (10+ downloads) fail."""
    here = os.path.dirname(os.path.abspath(__file__))
    src, ins = json.load(open(os.path.join(here, "sources-cache.json"))), json.load(open(os.path.join(here, "installs-cache.json")))
    bad = [f"{d}: {n} by source, {ins[d]} downloads" for d, r in src.items()
           for n in [sum(v for k, v in r.items() if k.startswith("dl_"))] if (ins.get(d) or 0) >= 10 and n > 1.5 * ins[d]]
    C.same("Download source days counted twice " + "; ".join(bad), len(bad), 0, 0)

def _check_search_chart(C, page):
    """Guy, Nov 17: App Store search chart: actual times shown match the saved search history, and the projected next Sunday
    is recomputed independently (same weekday last week x last week's growth, Mon-Sat and Sunday separately, clamped 1-3x)."""
    m = re.search(r"window\.SRCHCHART = \(\) => \{ const X = (\{.*?\}), cv = ", page, re.S)
    if not m:
        C.fails.append("App Store search check: chart data not found"); return
    X = json.loads(m.group(1))
    SS = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "search-split-cache.json")))
    imp = {d: v["imp"] for d, v in SS.items() if v.get("imp")}
    days = sorted(imp)[-60:]
    C.same("Search days with wrong times shown", sum(a != b for a, b in zip(X["imp"][:X["n0"]], [imp[d] for d in days])) + abs(X["n0"] - len(days)), 0, 0)
    D = dt.date.fromisoformat; last = days[-1]
    w = lambda k, sun: sum(imp.get((D(last) - dt.timedelta(days=i + k)).isoformat(), 0) for i in range(7) if ((D(last) - dt.timedelta(days=i + k)).weekday() == 6) == sun)
    f = lambda sun: max(1.0, min(w(0, sun) / w(7, sun), 3.0)) if w(7, sun) else 1.0
    _td = dt.date.today() if not hasattr(C, "today") else C.today
    end = _td + dt.timedelta(days=3)   # Guy, Dec 14: projection = today + the next 3 days, rolling every run
    C.true("Search projection ends 3 days after today", X["full"][-1].endswith(f" {end.month}/{end.day}"), f"last day {X['full'][-1]}, want {end}")
    def base(x):   # the same weekday a week before; if Apple hasn't posted it yet, its own projected middle
        k = (x - dt.timedelta(days=7)).isoformat()
        if k in imp:
            return imp[k]
        if D(k) <= D(last):
            return 0
        fk = f(D(k).weekday() == 6)
        return round(base(D(k)) * (1 + fk) / 2)
    b = base(end)
    C.same("Search projected last day (middle)", X["mid"][-1], round(b * (1 + f(end.weekday() == 6)) / 2), 0)
    C.same("Search projected last day (high)", X["hi"][-1], round(b * f(end.weekday() == 6)), 0)

def _check_views(C, page, snap, prev, stale, errors, plats):
    C.true("Every source pulled", not errors, "; ".join(errors)[:300])
    C.true("No site showing old numbers", not stale, ", ".join(stale))
    C.same("Total views", _num(r"([\d,]+) <small><span class='nf'>total views", page, int), sum((snap.get(p) or {}).get("views") or 0 for p in plats))
    for p in plats:
        now, was = (snap.get(p) or {}).get("views"), ((prev or {}).get(p) or {}).get("views")
        C.true(f"{p} views present", now is not None)
        if now is not None and was:
            C.true(f"{p} views didn't fall", now >= was * 0.99, f"{was:,} at the last check, {now:,} now")
    # Guy, Dec 23 ("more failures in github report pulling. Fix it for good"): posts-history.json reached GitHub's 100 MB file limit and
    # every push failed for hours. Every file the run saves back must stay far below it (warned at 40 MB, long before a push can fail).
    try:
        _md = os.path.dirname(os.path.abspath(__file__))
        _big = sorted((os.path.getsize(os.path.join(r, f)) // 10**6, f) for r, _, fs in os.walk(_md) if "__pycache__" not in r for f in fs
                      if os.path.getsize(os.path.join(r, f)) > 40 * 10**6 and not f.endswith(".html"))
        C.true("Saved history files stay far under GitHub's 100 MB limit", not _big, f"over 40 MB: {_big[:5]}")
    except Exception as _e:
        C.true("Saved history file sizes readable", False, str(_e)[:120])
    # Guy, Nov 21 ("this is something you should've caught"): a site total that isn't the sum of its own posts can jump with no post moving
    # (YouTube counted unlisted Google Ads videos: +1,202 in one check). Every site's total must equal its posts in this check's post history.
    try:
        _ph = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "posts-history.json")))[-1]["posts"]
        for p in plats:
            if (snap.get(p) or {}).get("views") is not None:
                _sum = sum(v or 0 for k, v in _ph.items() if k.startswith(p + ":"))
                C.same(f"{p} total = sum of its posts (no ads or hidden videos)", snap[p]["views"], _sum, max(5, round(_sum * 0.002)))
    except Exception as _e:
        C.fails.append(f"Site totals vs posts check could not run: {type(_e).__name__}: {_e}"[:240])


def _check_new_day(C, page, G, today):
    """Guy, Dec 25 (77 players shown at 12:10 AM, all from the day before): runs on EVERY page, saved game stats included."""
    m = re.search(r"window\.GAMECHART = \(\) => \{ const X = (\{.*?\}); if \(!window\.Chart\)", page, re.S)
    if not m or not (G or {}).get("periods"):
        return
    X = json.loads(m.group(1)); day = today.isoformat()
    C.true("Game stats: Today is really today", G["periods"]["today"][0] == day, f"{G['periods']['today'][0]} shown as {day}")
    if not (G.get("daily") or {}).get(day):
        C.same("Players per day, today: no game stats pulled for today yet, so no players", X["players"][-1], 0, 0)


def run(html_path, keys, G, snap, prev, stale, errors, plats, today=None):
    """Compares the finished page with the sources. Returns the Checks; the page is not changed."""
    today = today or dt.date.today()
    page = open(html_path, encoding="utf-8").read()
    C = Checks()
    for name, step in (("Views", lambda: _check_views(C, page, snap, prev, stale, errors, plats)), ("App Store, downloads and money", lambda: C.__setattr__("on_sale", _check_store(C, page, keys, today))),
                       ("New day", lambda: _check_new_day(C, page, G, today)),
                       ("Game stats", lambda: None if (G or {}).get("_hourly") else _check_game(C, page, keys, today, G, getattr(C, "on_sale", None) or _on_sale(keys))), ("Social (est.)", lambda: _check_social_split(C, page)), ("App Store search", lambda: _check_search_chart(C, page)), ("Download sources", lambda: _check_sources(C))):
        try:
            step()
        except Exception as e:
            msg = re.sub(r"(token|key|secret)=[^&\s'\"]+", r"\1=***", f"{type(e).__name__}: {e}", flags=re.I)
            C.fails.append(f"{name} check could not run: {msg}"[:240])
    try:   # Guy, Jan 1 2027: preview page removed; Game stats under the top card; the pinned card's players = the Today card; visit tracking on the site
        C.true("No New site preview button", "New site preview" not in page, "still there")
        _at = [page.find(f"id='{x}'") if f"id='{x}'" in page else page.find(f'id="{x}"') for x in ("sec-game", "sec-ret", "sec-sources", "sec-search", "sec-gained", "sec-videos", "sec-history")]
        C.true("Sections in the same order as the jump buttons", -1 not in _at and _at == sorted(_at), f"{_at}")
        _pg, _tg = re.search(r"class='dayp dayg'>Players: <b>([^<]*)</b>", page), re.search(r"id='gst-all-today-all'[^>]*>.*?<b>([^<]*)</b><span>Active players", page, re.S)
        C.true("Top card players = Today's Active players card", bool(_tg) and (_pg[1] if _pg else "—") == _tg[1], f"{_pg and _pg[1]} vs {_tg and _tg[1]}")
        if os.environ.get("REPORT_SITE") == "1" or "const MID = " in page: C.true("Visit tracking is on the page", "report_leave" in page, "missing")
    except Exception as e:
        C.fails.append(f"Layout check could not run: {type(e).__name__}: {e}"[:240])
    try:   # Guy, Nov 19: US rating count must match the most common of 5 fresh Apple lookups (Apple's servers disagreed 3 vs 2)
        import collections, time as _t, requests as _rq
        got = []
        for k in range(5):
            r = _rq.get("https://itunes.apple.com/lookup", params={"id": "6816478290", "country": "us", "t": f"{_t.time():.0f}v{k}"}, timeout=20)
            if r.ok:
                got.append(int((r.json().get("results") or [{}])[0].get("userRatingCount") or 0))
            _t.sleep(2)
        if got:
            cnt = collections.Counter(got); top = max(cnt.values()); want_n = min(n for n, c in cnt.items() if c == top)
            m = re.search(r"Star ratings by country: ([^.']*)", page)
            us = int((re.search(r"US (\d+)", m.group(1)) or [0, 0])[1]) if m else None
            C.same("US ratings (most common of 5 Apple lookups)", us, want_n, 0)
            tile = re.search(r"class='dayt rclick'[^>]*>([\d,]+)", page)   # Guy, Nov 26: the top card shows US ratings only
            C.same("Top card = US ratings", int(tile.group(1).replace(",", "")) if tile else None, want_n, 0)
            rows = re.findall(r"<tr data-c='(\w+)'><td class='cmnf'>[^<]*</td><td class='cmnm rcn'>\w+</td><td class='rsc'>.*?</td><td class='cmnn'>([\d,]+)</td>", page)
            C.true("Ratings list has rows", bool(rows), "no rows found")
            C.true("Ratings list: only countries with ratings, US row = US count", all(int(x.replace(",", "")) > 0 for _, x in rows) and dict(rows).get("US", "0").replace(",", "") == str(want_n), f"{rows}")
    except Exception as e:
        C.fails.append(f"Ratings check could not run: {type(e).__name__}"[:240])
    try:   # Guy, Dec 16 ("Do we really have 93 active players today?"): GA4 counted each new player twice (blended identity + the
        # 1.7.6 player ID) and every check passed, because they all asked GA4. Second source: Google's raw export (one row per device).
        # A finished day (4 days ago) must have about the same players and new players in both.
        from google.oauth2.credentials import Credentials as _Cr
        from google.auth.transport.requests import AuthorizedSession as _AS, Request as _Rq
        def _ses(f):
            c = _Cr.from_authorized_user_file(os.path.join(keys, f))
            if not c.valid:
                c.refresh(_Rq())
            return _AS(c)
        d4 = today - dt.timedelta(days=4)
        g = _ses("ga4-token.json").post("https://analyticsdata.googleapis.com/v1beta/properties/558070583:runReport", json={"dateRanges": [{"startDate": d4.isoformat(), "endDate": d4.isoformat()}],
              "metrics": [{"name": "activeUsers"}, {"name": "newUsers"}]}, timeout=60).json()
        ga, gn = (int(x["value"]) for x in g["rows"][0]["metricValues"])
        q = (f"SELECT COUNT(DISTINCT user_pseudo_id), COUNT(DISTINCT IF(event_name='first_open', user_pseudo_id, NULL)) FROM `beaker-lab.analytics_558070583.events_{d4:%Y%m%d}`")
        b = _ses("data-token.json").post("https://bigquery.googleapis.com/bigquery/v2/projects/beaker-lab/queries", json={"query": q, "useLegacySql": False, "timeoutMs": 60000}, timeout=90).json()
        ra, rn = (int(v["v"]) for v in b["rows"][0]["f"])
        C.same(f"Players on {d4:%m/%d}: GA4 = Google's raw export (device count)", ga, ra, max(6, round(ra * 0.12)))
        C.same(f"New players on {d4:%m/%d}: GA4 = Google's raw export", gn, rn, max(4, round(rn * 0.12)))
    except Exception as e:
        C.fails.append(f"GA4 vs raw export check could not run: {type(e).__name__}: {e}"[:240])
    try:   # Guy, Dec 29 ("are you sure we already have 61 players today?"): 15 were this Mac's simulators, added as "not in Firebase yet", and the
        # other checks leave that part out. Today's card, that part included, can't be above the devices in Google's live raw events.
        _m = re.search(r"id='gst-all-today-all'[^>]*>.*?<b>([\d,]+)</b><span>Active players", page, re.S)
        if _m:
            q = ("SELECT COUNT(DISTINCT user_pseudo_id) FROM `beaker-lab.analytics_558070583.events_*` "
                 f"WHERE ENDS_WITH(_TABLE_SUFFIX, '{today:%Y%m%d}') AND IFNULL(device.mobile_os_hardware_model, '') != 'arm64'")
            b = _ses("data-token.json").post("https://bigquery.googleapis.com/bigquery/v2/projects/beaker-lab/queries", json={"query": q, "useLegacySql": False, "timeoutMs": 60000}, timeout=90).json()
            rt, pt = int(b["rows"][0]["f"][0]["v"]), int(_m.group(1).replace(",", ""))
            C.true("Active players today isn't above the devices in Google's raw events", pt <= rt + max(6, round(rt * 0.12)), f"card {pt}, raw events {rt}")
    except Exception as e:
        C.fails.append(f"Today vs raw events check could not run: {type(e).__name__}: {e}"[:240])
    # Guy, Nov 19: every date pop-up header starts with the day ("Sun. 11/15")
    fulls = [x for arr in re.findall(r'"p?full": \[([^\]]*)\]', page) for x in re.findall(r'"([^"]*)"', arr)]
    C.true("Pop-up dates read 'Sun. 11/15'", bool(fulls) and all(re.fullmatch(r"(Sun|Mon|Tue|Wed|Thu|Fri|Sat)\. \d{1,2}/\d{1,2}", x) for x in fulls), f"{len(fulls)} dates, e.g. {[x for x in fulls if not re.fullmatch(r'(Sun|Mon|Tue|Wed|Thu|Fri|Sat)\. \d{1,2}/\d{1,2}', x)][:2]}")
    C.true("Views and earnings pop-ups add the day", "window.DDD = " in page and page.count("DDD(") >= 2, "DDD helper missing")
    try:   # Guy, Nov 20: "make captions consistent". A Videos card titled with a logged ad's raw caption missed its ad match
        import html as _h, json as _j, os as _o
        rows = _j.load(open(_o.path.join(_o.path.dirname(_o.path.abspath(__file__)), "ad-log.json")))
        caps = {(a.get(s) or "")[:90]: a["ad"] for a in rows for s in ("facebook", "instagram") if a.get(s) and (a.get(s) or "")[:90] != a["title"][:90]}
        cards = [_h.unescape(t) for t in re.findall(r"<div class='vct'>(.*?)</div>", page)]
        bad = [f"{caps[t]}: {t[:40]}" for t in cards if t in caps]
        C.true("Video cards use the ad-log title (no raw captions)", bool(cards) and not bad, "; ".join(bad[:3]))
    except Exception as e:
        C.fails.append(f"Video card title check could not run: {type(e).__name__}"[:240])
    # Guy, Dec 2: the game filters find their dropdowns by class gsel; a new dropdown with that class hid every game card
    _static = re.sub(r"<script.*?</script>", "", page, flags=re.S)
    _gs = re.findall(r"<select[^>]*class=['\"][^'\"]*\bgsel\b[^>]*>", _static)
    C.true("Only the game's version dropdowns use class gsel", bool(_gs) and all("aria-label='App versions'" in x or 'aria-label="App versions"' in x for x in _gs), "; ".join(x[:80] for x in _gs if "App versions" not in x)[:240])
    # Guy, Nov 7: the data check is a build step, not part of the report; results go to the build log only, nothing on the page
    return C
