"""Beaker Lab social report: the chat table + chart, outside the Claude app.

Run:  double-click "Refresh Social Report.command" (in this folder), or
      ~/.beakerlab-tools/metrics-venv/bin/python social_report.py
Pulls Instagram, Facebook, YouTube and TikTok from their APIs (same sources as metrics.py, but never
writes Beaker Lab Metrics.xlsx), adds the manual Reddit rows (data/Reddit_Posts_Manual.csv), compares with
the last check in social-stats-history.json (shared with the 7 AM / 2 PM scheduled report), appends this
check, and writes Social Report.html (table + interactive chart) and Social Report.xlsx (table + data).
Daily history for the chart: Azure view metrics.v_views_7d; if the database can't be reached, the last
snapshot per day from social-stats-history.json. Chart style = memory note social-chart-style.
"""
import math
import datetime as dt
import html
import gamecards   # Dec 31 (Guy): Game stats cards and pop-ups
import usetrack
import retpop   # Dec 5 (Guy): search terms in the ratings pop-up + retention pop-up on the D-1 badge
import json
import os
import re
import sys
import time
import webbrowser

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
KEYS = os.path.join(os.path.dirname(HERE), "Private Keys")
HIST = os.path.join(HERE, "social-stats-history.json")
REDDIT = os.path.join(HERE, "data", "Reddit_Posts_Manual.csv")
OUT_HTML = os.path.join(HERE, "Social Report.html")
OUT_XLSX = os.path.join(HERE, "Social Report.xlsx")
LAYOUT = os.path.join(HERE, "report-layout.json")   # saved from the report's Edit Layout button
POSTS_HIST = os.path.join(HERE, "posts-history.json")   # per-post views at every complete check (for +24 h per post)
POSTS = []   # per-post rows from the latest fetch (filled by fetch())
CHECKS = []   # Guy, Nov 3: accuracy warnings shown at the top of the report (missing posts, totals that don't match)
CARRY = {}   # post id -> last known views, for posts a site stopped returning (kept so totals never drop)
YSAME = None   # Guy, Oct 29: views gained yesterday by this time of day (gray line left of today's bar)
INSTALLS = {}   # {date: first downloads} from App Store Connect (filled by fetch(); empty if the key is missing)
REVIEWS = {}    # {app_id, n, avg, top, reviews} App Store star ratings + written reviews (asc_reviews_lite; Guy, Oct 30)
SRCC = os.path.join(HERE, "sources-cache.json")   # last good App Store sources (Guy, Nov 17: chart vanished on Apple 500s)
SSPLIT = os.path.join(HERE, "search-split-cache.json")   # Guy, Nov 16: {day: {imp, dl}} App Store search impressions + search downloads (Search vs Social (est.))
CDAY = {}       # {day: App Store first downloads, all countries} (Guy, Dec 1: downloads bar chart in the countries pop-up)
CDC = {}        # {day: {country: App Store downloads}} (Guy, Dec 2: downloads-by-country table in the world map pop-up)
CFIRST = {}     # {country code: day of its first App Store download} (Guy, Nov 16: "New countries" list)
COUNTRIES = {}  # {country code: first downloads since launch} from App Store Connect (asc_lite; Guy, Oct 29)
MONEY = {}      # {date: {"ads": usd, "iap": usd}} (filled by fetch(); empty if keys are missing)
ASCR = {}       # App Store Connect app numbers for the Retention card (asc_ret_lite; Guy, Oct 26)
ASC_D1_ON = False   # flip to True once ASC Analytics > Retention shows data (Guy wants Apple numbers when reliable)
FBC = {}        # Guy, Dec 12 2026: countries with no App Store, from Firebase first opens {code: [players, first day]} (sources/ga4_countries.py)
USST = {}       # Guy, Dec 30 2026: players by US state {"states": {state: players}, "unknown", "first"} (sources/us_states.py)
GAME = {}       # Firebase / GA4 game stats, builds 1.3.1+ (ga4_game_lite; Guy, Nov 2)
RET = {}        # {"d1": %, "d1_n": players, "d7": %, "d7_n": players} from Firebase / GA4 (ga4_lite)
GADS = {}       # {date: Google Ads spend in USD} (gads_lite; empty if keys are missing)
GADSCONV = {}   # Guy, Dec 17: {date: {"fo": Google Ads First opens, "l5": level-5 wins}} (gads_lite CONV cache)
METAADS = {}    # {date: {spend, clicks, installs}} Meta ads, FB + IG (metaads_lite; empty until the token has ads_read; Guy, Nov 1)
ASCSRC = {}     # {date: {pv_ads, pv_search, pv_browse, pv_other, dl_...}} App Store page views + first downloads by source (asc_ret_lite; Guy, Oct 29)
RCNEW = {}      # {date: RevenueCat new customers (first opens)} for the same-day download estimate
APPLE7 = {}     # Guy, Dec 12: Game stats' All versions / Last 7 days Apple cards, reused by the Retention card so both show the same numbers



def WIL_(a, n):
    """Guy, Dec 16 ("add error ranges"): 95% Wilson range for a return rate (a of n came back). Small groups swing a lot: 30% of 25 could really be 16-50%."""
    if not n:
        return ""
    import math
    z = 1.96; p = a / n; d = 1 + z * z / n; c = (p + z * z / (2 * n)) / d; h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    lo, hi = max(0.0, c - h) * 100, min(1.0, c + h) * 100
    f = (lambda x: f"{x:.1f}") if hi < 10 else (lambda x: f"{x:.0f}")
    return f"likely {f(lo)}–{f(hi)}%"

def purch(d):   # Guy, Dec 12 ("review every metric"): ONE purchases count per day for the card, its pop-up and both charts: Apple's sales report
    """where Apple has posted the day, else RevenueCat (Apple posts a day late)."""
    m = MONEY.get(d) or {}
    return (m.get("n") or 0) if m.get("iap") is not None else RCTX.get(d)
RCTX = {}       # {date: real App Store purchases, RevenueCat (no test buys)} (Guy, Nov 18)
GAMEC = os.path.join(HERE, "game-cache.json")   # last good Game stats + Firebase retention: shown when Google Analytics fails (502s dropped the section Nov 13; Guy: "Wasn't there another section?")
LAST = os.path.join(HERE, "cache", "report-last.json")   # the previous run's table + chart, shown at the bottom (one run only, not a history)
SITE = os.environ.get("REPORT_SITE") == "1"   # GitHub Actions build for the website (no local helper, no xlsx)
ACTIONS = "https://github.com/pocketlabgames/social-report/actions/workflows/report.yml"
PLAT = ["instagram", "facebook", "youtube", "tiktok"]
NAME = {"instagram": "Instagram", "facebook": "Facebook", "youtube": "YouTube", "tiktok": "TikTok"}
IG_HANDLE = "beakerlab.game"
COLOR = {"instagram": "#E87BA4", "facebook": "#2A78D6", "youtube": "#E34948", "tiktok": "#14B8C6"}


def fetch():
    from sources import meta, tiktok, youtube
    try:
        from sources import asc_lite
    except ImportError:
        asc_lite = None
    try:
        from sources import money_lite
    except ImportError:
        money_lite = None
    try:
        from sources import rc_lite
    except ImportError:
        rc_lite = None
    try:
        from sources import ga4_lite
    except ImportError:
        ga4_lite = None
    try:
        from sources import ga4_game_lite
    except ImportError:
        ga4_game_lite = None
    try:
        from sources import asc_ret_lite
    except ImportError:
        asc_ret_lite = None
    try:
        from sources import asc_reviews_lite
    except ImportError:
        asc_reviews_lite = None
    try:
        from sources import gads_lite
    except ImportError:
        gads_lite = None
    try:
        from sources import metaads_lite
    except ImportError:
        metaads_lite = None
    out, errors = {}, []
    import re, time
    from concurrent.futures import ThreadPoolExecutor

    def pull(m):   # one site: up to 3 tries (e.g. YouTube Analytics 500s are usually temporary)
        t0 = time.time()
        for attempt in range(1, 4):
            try:
                got = {k: df for k, (df, _) in m.fetch(KEYS, dt.date.today()).items()}
                print(f"TIMING {m.__name__.split('.')[-1]}: {time.time() - t0:.0f}s", flush=True)   # build log only (Guy, Nov 20: why runs take 5+ min)
                return got, None
            except Exception as e:
                # Guy, Dec 16 ("fix the retry rule"): a bug in our code (NameError etc.) or a used-up Google limit ("Exhausted") fails the same way every
                # try, and each try re-asked Google (Dec 16 9:18 AM run: 21,285 tokens, the hour's 14,000 project limit gone). Those stop at once.
                fatal = isinstance(e, (NameError, AttributeError, TypeError, ImportError, SyntaxError)) or "Exhausted" in str(e) or "#80001" in str(e)   # Dec 16: Meta's page call limit; retrying only kept it tripped
                print(f"RETRY {m.__name__.split('.')[-1]} try {attempt}: {type(e).__name__} after {time.time() - t0:.0f}s" + (" (not retried: code error or a Google/Meta limit used up)" if fatal else ""), flush=True)   # build log only
                if fatal:
                    import traceback; traceback.print_exc()   # build log: where the code error is
                if attempt == 3 or fatal:
                    msg = re.sub(r"(token|key|secret)=[^&\s'\"]+", r"\1=***", f"{type(e).__name__}: {e}", flags=re.I)   # never show keys
                    return {}, f"{m.__name__.split('.')[-1]} ({attempt} {'try' if attempt == 1 else 'tries'}): {msg}"[:200]
                time.sleep(10 * attempt)

    INSTALLS.clear(); APPLE7.clear(); COUNTRIES.clear(); CFIRST.clear(); REVIEWS.clear(); MONEY.clear(); RCNEW.clear(); RCTX.clear(); GADS.clear(); GADSCONV.clear(); METAADS.clear(); RET.clear(); ASCR.clear(); GAME.clear()
    srcs = [youtube, meta, tiktok] + ([asc_lite] if asc_lite and os.path.exists(os.path.join(KEYS, "asc-metrics.json")) else [])
    if money_lite and os.path.exists(os.path.join(KEYS, "asc-metrics.json")) and os.path.exists(os.path.join(KEYS, "admob-token.json")):
        srcs.append(money_lite)
    if rc_lite and os.path.exists(os.path.join(KEYS, "revenuecat-key.txt")):
        srcs.append(rc_lite)
    # Guy, Dec 15 ("Do both, skip 12-4 and hourly game stats"): Google's daily limit (200,000 tokens) ran out at 9:40 PM with a full pull every
    # 30 min. The :40 run (GAME_FROM_CACHE=1) skips both Google Analytics pulls and shows the :10 run's saved game stats.
    HOURLY = os.environ.get("GAME_FROM_CACHE") == "1" and os.path.exists(GAMEC)
    DAYOLD = False
    try:   # Dec 16: saved game stats from an earlier day would show that day under "Today" (1:20 AM run showed Dec 15's ad income as today's): pull fresh instead
        if HOURLY and ((json.load(open(GAMEC))["game"].get("periods") or {}).get("today") or [""])[0] != dt.date.today().isoformat():
            # Dec 24 (Guy: "Social report isn't updating", page stuck at 11:55 PM): the fresh pull now takes 24+ min, longer than this job's
            # 29-min limit, so every run after midnight was cancelled. Show the saved stats with their date; game.yml saves today's.
            DAYOLD = True; print("GAME FROM CACHE: saved game stats are from an earlier day; showing them until the game job saves today's", flush=True)
    except Exception:
        HOURLY = False
    if ga4_lite and os.path.exists(os.path.join(KEYS, "ga4-token.json")) and not HOURLY:
        srcs.append(ga4_lite)
    if ga4_game_lite and os.path.exists(os.path.join(KEYS, "ga4-token.json")) and not HOURLY:
        srcs.append(ga4_game_lite)
    if asc_ret_lite and os.path.exists(os.path.join(KEYS, "asc-metrics.json")):
        srcs.append(asc_ret_lite)
    if asc_reviews_lite and os.path.exists(os.path.join(KEYS, "asc-metrics.json")):
        srcs.append(asc_reviews_lite)
    if gads_lite and os.path.exists(os.path.join(KEYS, "googleads-token.json")):
        srcs.append(gads_lite)
    elif gads_lite and os.path.exists(gads_lite.CACHE):   # no keys here: still show the spend we already have
        GADS.update(json.load(open(gads_lite.CACHE)))
    if metaads_lite and os.path.exists(os.path.join(KEYS, "meta-token.txt")):
        srcs.append(metaads_lite)
    # Guy, Dec 20 ("Fix it": page stuck 8:55-10:20 PM): the game-stats pull takes 16-23 min and every 15-min refresh waited behind it.
    # It now runs in its own job (game.yml, GAME_ONLY=1): only the two Google Analytics pulls, saved to game-cache.json; page refreshes read that.
    GAME_ONLY = os.environ.get("GAME_ONLY") == "1"
    if GAME_ONLY:
        srcs = [m for m in (ga4_lite, ga4_game_lite) if m and os.path.exists(os.path.join(KEYS, "ga4-token.json"))]
    with ThreadPoolExecutor(6) as ex:   # the sites, App Store installs and money in parallel
        for got, err in ex.map(pull, srcs):
            if "ASC Installs Lite" in got:
                d = got.pop("ASC Installs Lite")
                INSTALLS.update({r.date: (None if pd.isna(r.installs) else int(r.installs)) for r in d.itertuples()})
            if "ASC Reviews Lite" in got:
                r0 = got.pop("ASC Reviews Lite").iloc[0].to_dict()
                REVIEWS.update({k: (None if pd.isna(v) else (v.item() if hasattr(v, "item") else v)) for k, v in r0.items()})
            if "ASC Countries Lite" in got:
                for r in got.pop("ASC Countries Lite").itertuples():
                    COUNTRIES[r.country] = COUNTRIES.get(r.country, 0) + int(r.installs)
                    CDAY[str(r.date)] = CDAY.get(str(r.date), 0) + int(r.installs)
                    if int(r.installs):
                        x = CDC.setdefault(str(r.date), {}); x[r.country] = x.get(r.country, 0) + int(r.installs)
                    if int(r.installs) > 0 and (r.country not in CFIRST or str(r.date) < CFIRST[r.country]):
                        CFIRST[r.country] = str(r.date)
            if "GA4 Retention Lite" in got:
                r0 = got.pop("GA4 Retention Lite").iloc[0].to_dict()
                RET.update({k: (None if pd.isna(v) else v) for k, v in r0.items()})
            if "GA4 Game Lite" in got:
                GAME.update(json.loads(got.pop("GA4 Game Lite").iloc[0]["json"]))
            if "ASC Retention Lite" in got:
                r0 = got.pop("ASC Retention Lite").iloc[0].to_dict() if len(got.get("ASC Retention Lite", [])) else {}
                got.pop("ASC Retention Lite", None)
                ASCR.update({k: (None if pd.isna(v) else (v.item() if hasattr(v, "item") else v)) for k, v in r0.items()})
            if "ASC Sources Lite" in got:
                d = got.pop("ASC Sources Lite")
                for r in d.to_dict("records"):
                    ASCSRC[r["date"]] = {k: int(v) for k, v in r.items() if k != "date" and pd.notna(v)}
            if "GAds Spend Lite" in got:
                d = got.pop("GAds Spend Lite")
                GADS.update({r.date: float(r.spend) for r in d.itertuples() if pd.notna(r.spend)})
            if "Meta Ads Lite" in got:
                d = got.pop("Meta Ads Lite")
                METAADS.update({r["date"]: {k: r[k] for k in ("spend", "clicks", "installs")} for r in d.to_dict("records")})
            if "RC New Lite" in got:
                d = got.pop("RC New Lite")
                RCNEW.update({r.date: int(r.new) for r in d.itertuples() if pd.notna(r.new)})
            if "RC Test Lite" in got:   # Guy, Nov 21: test-build first opens, already left out of RCNEW (build log only)
                d = got.pop("RC Test Lite"); print("RC test installs left out:", {r.date: int(r.test) for r in d.itertuples()})
            if "RC Purchases Lite" in got:
                d = got.pop("RC Purchases Lite")
                RCTX.update({r.date: int(r.tx) for r in d.itertuples() if pd.notna(r.tx)})
            if "Money Lite" in got:
                d = got.pop("Money Lite")
                MONEY.update({r.date: {"ads": None if pd.isna(r.ads) else float(r.ads), "iap": None if pd.isna(r.iap) else float(r.iap), "n": None if pd.isna(r.iapn) else int(r.iapn), "rwd": None if pd.isna(r.rwd) else int(r.rwd), "prod": json.loads(r.iapp) if "iapp" in d.columns and isinstance(r.iapp, str) else {}, "adf": json.loads(r.adf) if "adf" in d.columns and isinstance(r.adf, str) else {}} for r in d.itertuples()})
            out.update(got)
            if err:
                errors.append(err)
    # Guy, Nov 17: Apple's API sometimes fails (500s / timeouts) and the downloads chart vanished. Keep the last good
    # Apple data and use it when a pull fails, so the page never loses its App Store charts.
    try:
        if ASCSRC:
            json.dump(ASCSRC, open(SRCC, "w"), indent=0, sort_keys=True)
        elif os.path.exists(SRCC):
            ASCSRC.update(json.load(open(SRCC)))
        if not INSTALLS and asc_lite and os.path.exists(asc_lite.CACHE):
            INSTALLS.update({k: v for k, v in json.load(open(asc_lite.CACHE)).items() if v is not None})
            if not COUNTRIES and os.path.exists(asc_lite.CCACHE):
                for d, cs in sorted(json.load(open(asc_lite.CCACHE)).items()):
                    for c, n in cs.items():
                        COUNTRIES[c] = COUNTRIES.get(c, 0) + int(n)
                        CDAY[d] = CDAY.get(d, 0) + int(n)
                        if int(n):
                            x = CDC.setdefault(d, {}); x[c] = x.get(c, 0) + int(n)
                        if int(n) > 0 and c not in CFIRST:
                            CFIRST[c] = d
        if not MONEY and money_lite and os.path.exists(money_lite.CACHE):
            m = json.load(open(money_lite.CACHE))
            for d in set(m.get("ads", {})) | set(m.get("iap", {})):
                MONEY[d] = {"ads": m.get("ads", {}).get(d), "iap": m.get("iap", {}).get(d), "n": m.get("iapn", {}).get(d), "rwd": m.get("rwd", {}).get(d), "prod": m.get("iapp", {}).get(d) or {}, "adf": m.get("adf", {}).get(d) or {}}
    except Exception as e:
        errors.append(f"Apple cache fallback: {type(e).__name__}: {e}"[:200])
    if GAME:
        try: json.dump({"at": dt.datetime.now().strftime("%b %-d, %-I:%M %p"), "game": GAME, "ret": RET}, open(GAMEC, "w"), default=str)
        except Exception: pass
    if GAME_ONLY:   # Dec 20: game job stops here (no page); a failed pull exits 1 so the last good game-cache.json stays
        print(f"GAME ONLY: game stats {'saved' if GAME else 'NOT saved'}; errors: {errors[:3]}", flush=True)
        sys.exit(0 if GAME else 1)
    elif os.path.exists(GAMEC):
        try:
            c = json.load(open(GAMEC)); GAME.update(c["game"]); GAME["_hourly" if HOURLY else "_stale"] = c["at"]
            __import__("day_roll").roll(GAME, dt.date.today())   # Guy, Dec 25 (77 players at 12:10 AM): yesterday's saved "today" goes under yesterday
            if not RET: RET.update(c.get("ret") or {})
        except Exception: pass
    # Guy, Dec 12 ("How many players are active today? 46? 37? Mistakes like this shouldn't happen"): ONE number for today's players, used by every
    # card, chart, pop-up and the preview. Firebase sends first opens hours late; RevenueCat sees them at once. Extra = RevenueCat first opens today
    # minus Firebase's players whose first day is today (any event), so nobody Firebase already counts is added twice.
    GAME.pop("late", None)
    _td = ((GAME.get("periods") or {}).get("today") or [""])[0]
    _dd = (GAME.get("daily") or {}).get(_td)
    if _td and _dd is not None and _dd.get("fresh") is not None and not GAME.get("_stale") and _td in RCNEW:
        _lx = max(0, RCNEW[_td] - _dd["fresh"])
        if _lx:
            _dd["late"] = _lx; _dd["players"] = _dd.get("players", 0) + _lx; GAME["late"] = [_td, _lx]
    # Guy, Dec 12 ("review every metric"): ONE Day-1 / Day-7 return everywhere (top badge, Retention card, Game stats cards and their pop-ups,
    # retention pop-up charts and table, preview pill): the Game stats method (new players = level 1 on their first day, released versions,
    # pre-release test days out). Was a second Firebase pull (ga4_lite) with no version filter, so the badge and the card pop-ups could differ.
    _TA = (GAME.get("tiles") or {}).get("all") or {}
    if _TA.get("d7|all"):
        _rows = lambda k: sorted({r[0]: r for p in ("last|all", "month|all", "d7|all") for r in ((_TA.get(p) or {}).get(k) or []) if r[1]}.values())
        RET["d1days"] = json.dumps({r[0]: [r[1], r[2]] for r in _rows("d1d")}); RET["d7rows"] = _rows("d7d")
        RET["d28rows"] = _rows("d28d")
        RET["newdays"] = json.dumps({r[0]: r[1] for r in _rows("nd")})   # Guy, Dec 16: every start day's new players (level 1 on day one), today so far included
        for k in ("d1", "d7", "d28"):
            v = (_TA["d7|all"].get(k) or [0, 0])
            RET[k], RET[k + "_n"] = (round(v[0] / v[1] * 100, 1) if v[1] else None), v[1]
            RET[k + "_span"] = v[2:4] if len(v) >= 4 else [None, None]   # Guy, Dec 14: show which start days the badge covers
    snap = {}

    def watch(d):   # views-weighted average watch time (s) over the posts that report one
        col = "avg_watch_s" if "avg_watch_s" in d else "avg_view_s" if "avg_view_s" in d else None
        if not col:
            return None
        w = d[[col, "views"]].dropna()
        w = w[w.views > 0]
        return round(float((w[col] * w.views).sum() / w.views.sum()), 1) if len(w) else None

    def watch_pct(d):   # views-weighted share of the video that is watched (%)
        if "avg_view_pct" in d:
            w = d[["avg_view_pct", "views"]].dropna(); w = w[w.views > 0]
            return round(float((w.avg_view_pct * w.views).sum() / w.views.sum()), 1) if len(w) else None
        if "avg_watch_s" in d and "length_s" in d:
            w = d[["avg_watch_s", "length_s", "views"]].dropna(); w = w[(w.views > 0) & (w.length_s > 0)]
            return round(float((w.avg_watch_s / w.length_s * 100 * w.views).sum() / w.views.sum()), 1) if len(w) else None
        return None

    def v3(d):   # 3-second views: Facebook post_video_views, YouTube engagedViews; others have none
        col = "video_views_3s" if "video_views_3s" in d else "engaged_views" if "engaged_views" in d else None
        if not col or d[col].isna().all():
            return None
        return int(d[col].fillna(0).sum())

    def posts(name, likes):
        d = out.get(name)
        if d is None or d.empty:
            return None
        views, lk = int(d.views.fillna(0).sum()), (int(d[likes].fillna(0).sum()) if likes in d else None)
        return {"posts": len(d), "views": views, "top_views": int(d.views.fillna(0).max()),
                "likes": lk, "comments": int(d.comments.fillna(0).sum()) if "comments" in d else None,
                "top_url": d.sort_values("views").iloc[-1].get("url", ""),
                "top_title": short_title(next((str(d.sort_values("views").iloc[-1].get(c) or "") for c in ("title", "caption") if c in d), "")),   # Guy, Oct 29: shown in the Top post views pop-up
                "avg_watch_s": watch(d), "watch_pct": watch_pct(d),
                "likes_per_k": round(lk / views * 1000, 1) if lk is not None and views else None,
                "views_3s": v3(d)}

    def collect(site, name, likes, title_col, created_col):   # one row per post for the Posts table
        d = out.get(name)
        if d is None or d.empty:
            return
        for _, r in d.iterrows():
            if site == "youtube" and str(r.get("privacy", "public")) != "public":
                continue
            v = r.get("views"); v = int(v) if pd.notna(v) else 0
            lk = r.get(likes) if likes in d else None; lk = int(lk) if pd.notna(lk) else None
            ln = r.get("length_s") if "length_s" in d else None; ln = float(ln) if pd.notna(ln) else None
            aw = r.get("avg_watch_s") if "avg_watch_s" in d else r.get("avg_view_s") if "avg_view_s" in d else None
            aw = float(aw) if pd.notna(aw) else None
            wp = r.get("avg_view_pct") if "avg_view_pct" in d else (aw / ln * 100 if aw is not None and ln else None)
            wp = float(wp) if wp is not None and pd.notna(wp) else None
            POSTS.append({"site": site, "id": f"{site}:{r.get('video_id', r.get('media_id', ''))}",
                          "title": str(r.get(title_col) or "").split("\n")[0][:90], "created": str(r.get(created_col) or "")[:16],
                          "length_s": ln, "views": v, "likes": lk,
                          "comments": int(r.comments) if "comments" in d and pd.notna(r.get("comments")) else None,
                          "avg_watch_s": aw, "watch_pct": wp, "url": str(r.get("url") or "")})

    # Guy, Nov 21: "leave them out": unlisted YouTube videos are Google Ads ads, not social posts; counting them made the total jump +1,202
    # when YouTube's uploads list returned an old ad video again. Social totals = public (and scheduled private) videos only.
    _yv = out.get("YouTube Videos")
    if _yv is not None and not _yv.empty and "privacy" in _yv:
        out["YouTube Videos"] = _yv[_yv.privacy != "unlisted"].copy()
    POSTS.clear()
    collect("instagram", "IG Media", "likes", "caption", "created")
    collect("facebook", "FB Reels", "reactions", "caption", "created")
    collect("youtube", "YouTube Videos", "likes", "title", "published")
    collect("tiktok", "TikTok Videos", "likes", "caption", "created")

    acc = out.get("Meta Accounts")
    acc = acc.iloc[-1].to_dict() if acc is not None and not acc.empty else {}
    ig = posts("IG Media", "likes")
    if ig:
        ig["followers"] = acc.get("ig_followers")
        c = out.get("IG Comments")   # viewer comments only (not our own beakerlab.game comments/replies)
        if c is not None and not c.empty:
            ig["comments"] = int((c.author.astype(str).str.lower() != IG_HANDLE).sum())
        snap["instagram"] = ig
    fb = posts("FB Reels", "reactions")
    if fb:
        fb["followers"] = acc.get("fb_page_followers")
        c = out.get("FB Comments")   # viewer comments only (not the Page's own link comments)
        fb["comments"] = int((~c.from_page.astype(str).isin(["True", "1"])).sum()) if c is not None and not c.empty else 0
        snap["facebook"] = fb
    yt = posts("YouTube Videos", "likes")
    if yt:
        v = out["YouTube Videos"]
        pub = v[v.privacy == "public"]
        yt.update(public_posts=len(pub), public_views=int(pub.views.fillna(0).sum()))
        yt["posts"] = len(pub)   # Guy, Oct 28: count published Shorts only (scheduled ones are private until they go live)
        ch = out.get("YouTube Channel")
        yt["followers"] = int(ch.subscribers.iloc[-1]) if ch is not None and not ch.empty else None
        try:   # viewer comments only: the API count includes our own pinned comments, so subtract the channel's own
            own = yt_own_comments(list(v.video_id))
            if own is not None and yt.get("comments") is not None:
                yt["comments"] = max(0, yt["comments"] - own)
        except Exception as e:
            errors.append(f"youtube own-comment count: {type(e).__name__}"[:200])
        snap["youtube"] = yt
    tt = posts("TikTok Videos", "likes")
    if tt:
        a = out.get("TikTok Account")
        tt["followers"] = int(a.followers.iloc[-1]) if a is not None and not a.empty else None
        snap["tiktok"] = tt
    accuracy_checks(snap, out)
    return snap, errors


def accuracy_checks(snap, out):
    """Guy, Nov 3: YouTube's uploads list dropped 3 public videos and 'Views today' went negative.
    1) A post an earlier check saw but this fetch didn't return keeps its last view count (views never vanish), with a warning. So does one returned with 0 views.
    2) Totals are compared with the site's own count where the API gives one (YouTube channel views, TikTok video count)."""
    CHECKS.clear(); CARRY.clear()
    try:
        phist = json.load(open(POSTS_HIST))
    except Exception:
        return
    last = {}
    for cp in phist[-30:]:   # newest value of every post seen in recent checks
        last.update(cp["posts"])
    seen = {}   # newest non-zero count; Guy, Nov 4: TikTok returned 0 for 11 posts in one check (941 views)
    for cp in phist[-30:]:
        seen.update({k: v for k, v in cp["posts"].items() if v})
    zeroed = {}
    for r in POSTS:
        if not r["views"] and seen.get(r["id"]):
            r["views"] = seen[r["id"]]
            if r["site"] in snap:
                snap[r["site"]]["views"] += r["views"]
                zeroed.setdefault(r["site"], []).append(r["views"])
    for p, vs in zeroed.items():
        if sum(vs) >= 20:   # YouTube's newest Shorts flip between 0 and a few views all day
            CHECKS.append(f"{NAME[p]} returned 0 views for {len(vs)} post{'s' if len(vs) > 1 else ''} this check; "
                          f"{'their' if len(vs) > 1 else 'its'} last count{'s are' if len(vs) > 1 else ' is'} kept ({sum(vs):,} views).")
    have = {r["id"] for r in POSTS}
    yt = out.get("YouTube Videos")
    if yt is not None and not yt.empty:   # private/unlisted videos are left out of POSTS but still in the site total
        have |= {f"youtube:{v}" for v in yt.video_id}
    for p in PLAT:
        if p not in snap:
            continue
        gone = {k: v for k, v in last.items() if k.startswith(p + ":") and k not in have and v}
        if gone:
            CARRY.update(gone)
            snap[p]["views"] += sum(gone.values())
            CHECKS.append(f"{NAME[p]} didn’t return {len(gone)} post{'s' if len(gone) > 1 else ''} this check "
                          f"({sum(gone.values()):,} views); {'their last counts are' if len(gone) > 1 else 'its last count is'} kept so the totals don’t drop.")
    ch = out.get("YouTube Channel")
    if "youtube" in snap and ch is not None and not ch.empty:
        tot, mine = int(ch.total_views.iloc[-1]), snap["youtube"]["views"]
        if tot > mine * 1.03 + 50:   # YouTube's channel count lags a little, so only a clear gap is flagged
            CHECKS.append(f"YouTube says the channel has {tot:,} views, but the report’s posts add up to {mine:,}. Some videos may be missing.")
    a, tv = out.get("TikTok Account"), out.get("TikTok Videos")
    if a is not None and not a.empty and tv is not None and "videos" in a and pd.notna(a.videos.iloc[-1]) and int(a.videos.iloc[-1]) > len(tv):
        CHECKS.append(f"TikTok says the account has {int(a.videos.iloc[-1])} videos, but only {len(tv)} came back. Some views may be missing.")


def yt_own_comments(video_ids):
    """Our own comments on our YouTube videos, from data/youtube-own-comments.json (the read-only API can't see comment authors)."""
    p = os.path.join(HERE, "data", "youtube-own-comments.json")
    if not os.path.exists(p):
        return None
    own = json.load(open(p)).get("videos", {})
    return sum(int(own[vid].get("own_comments", 0)) for vid in video_ids if vid in own)


def reddit():
    if not os.path.exists(REDDIT):
        return None
    d = pd.read_csv(REDDIT)
    if d.empty:
        return None
    d["key"] = d.url.where(d.url.notna() & (d.url.astype(str).str.strip() != ""), d.subreddit.astype(str) + "|" + d.title.astype(str))   # posts with no URL yet: tell them apart by sub + title
    last = d.sort_values("snapshot_date").groupby("key").tail(1)
    removed = last.notes.fillna("").str.contains("REMOVED")
    live = last[~removed]
    views = pd.to_numeric(live.views, errors="coerce")
    ups = pd.to_numeric(live.upvotes, errors="coerce")
    com = pd.to_numeric(live.comments, errors="coerce")
    return {"posts": len(live), "removed": int(removed.sum()), "as_of": str(last.snapshot_date.max()),
            "views": int(views.sum()) if views.notna().any() else None,
            "unknown_views": int(views.isna().sum()),
            "top_views": int(views.max()) if views.notna().any() else None,
            "top_url": str(live.url.loc[views.idxmax()]) if views.notna().any() and pd.notna(live.url.loc[views.idxmax()]) else "",
            "likes": int(ups.sum()) if ups.notna().any() else None,
            "comments": int(com.sum()) if com.notna().any() else None}


def avg(p, s):
    if not s:
        return None
    if p == "youtube":
        return round(s["public_views"] / s["public_posts"]) if s.get("public_posts") else None
    return round(s["views"] / s["posts"]) if s.get("posts") else None


def gains(hist, snap, end, ndays=14):
    """Views gained per day per platform for the ndays ending on `end` (a datetime): last check of each day,
    the end day = `snap` (live) when given; a gap of several days spreads the gain evenly over the gap."""
    days = [end.date() - dt.timedelta(days=n) for n in range(ndays, -1, -1)]   # one extra day in front for the first diff
    level = {p: {} for p in PLAT}
    for h in hist:
        t = dt.datetime.strptime(h["checked_at"], "%Y-%m-%d %H:%M")
        if t > end:
            continue
        for p in PLAT:
            if isinstance(h.get(p), dict) and h[p].get("views") is not None:
                level[p][t.date()] = h[p]["views"]   # later checks overwrite: last check of the day wins
    if snap:
        for p in PLAT:
            if (snap.get(p) or {}).get("views") is not None:
                level[p][end.date()] = snap[p]["views"]
    series = {p: [None] * ndays for p in PLAT}
    for p in PLAT:
        known = sorted(d for d in level[p] if d <= end.date())
        for d in days[1:]:
            earlier = [k for k in known if k < d]
            if d in level[p] and earlier:
                k = earlier[-1]
                per_day = (level[p][d] - level[p][k]) / (d - k).days
                for n in range((d - k).days):   # spread over the gap (incl. this day)
                    dd = d - dt.timedelta(days=n)
                    if dd in days[1:]:
                        series[p][days[1:].index(dd)] = round(per_day)
    labels = [d.strftime("%-m/%-d") for d in days[1:]]   # Guy, Oct 27: short dates so every day gets a label
    return labels, series


def daily(now_label, snap):
    """Running total views per platform for the last 7 days (Eastern)."""
    today = dt.date.today()
    days = [today - dt.timedelta(days=n) for n in range(6, -1, -1)]
    series = {p: [None] * 7 for p in PLAT}
    source = "database"
    try:
        import warehouse
        con = warehouse.connect()
        cur = con.cursor()
        cur.execute("SELECT [Date], Instagram, Facebook, YouTube, TikTok FROM metrics.v_views_7d")
        for r in cur.fetchall():
            if r[0] in days:
                i = days.index(r[0])
                for j, p in enumerate(PLAT):
                    series[p][i] = None if r[j + 1] is None else int(r[j + 1])
        con.close()
    except Exception:
        source = "history file"
        if os.path.exists(HIST):
            for h in json.load(open(HIST)):
                d = dt.date.fromisoformat(h["checked_at"][:10])
                if d in days:
                    for p in PLAT:
                        if h.get(p, {}).get("views") is not None:
                            series[p][days.index(d)] = h[p]["views"]
    for p in PLAT:   # today's point = this run's live totals
        if snap.get(p):
            series[p][6] = snap[p]["views"]
    labels = [d.strftime("%b %-d") for d in days]
    labels[6] += f" ({now_label})"
    return labels, series, source


def fmt(v):
    if isinstance(v, str):
        return v
    return "?" if v is None else (f"{v:,.1f}" if isinstance(v, float) and v < 100 and v != int(v) else f"{v:,.0f}")


def delta(v, old):
    if v is None or old is None or isinstance(v, str) or isinstance(old, str):
        return ""
    d = v - old
    return f" ({'+' if d >= 0 else '−'}{abs(d):,.1f})" if isinstance(d, float) and abs(d) < 100 and d != int(d) else f" ({'+' if d >= 0 else '−'}{abs(d):,.0f})"


def build_rows(snap, prev, rd):
    metrics = [("Total views", "views"), ("Avg views per post", "avg"), ("Top post views", "top_views"),
               ("3-second views", "views_3s"), ("3-s views % of views", "hold_pct"),
               ("Avg watch time (s)", "avg_watch_s"), ("Watched % of video", "watch_pct"), ("Likes per 1K views", "likes_per_k"),
               ("Comments per 1K views", "comments_per_k"), ("Likes / upvotes", "likes"), ("Followers", "followers"), ("Posts", "posts")]   # Oct 26: grouped view rows
    rows = []
    for label, key in metrics:
        vals, olds = {}, {}
        for p in PLAT:
            s, o = snap.get(p), prev.get(p) if prev else None
            vals[p] = avg(p, s) if key == "avg" else (s or {}).get(key)
            olds[p] = avg(p, o) if key == "avg" else (o or {}).get(key)
            if key == "hold_pct":
                for d, src in ((vals, s), (olds, o)):
                    if src and src.get("views_3s") is not None and src.get("views"):
                        d[p] = round(src["views_3s"] / src["views"] * 100, 1)
            if key == "comments_per_k":
                for d, src in ((vals, s), (olds, o)):
                    d[p] = round(src["comments"] / src["views"] * 1000, 1) if src and src.get("comments") is not None and src.get("views") else None
            if key == "likes_per_k":   # older checks stored only likes + views
                for d, src in ((vals, s), (olds, o)):
                    if d[p] is None and src and src.get("likes") is not None and src.get("views"):
                        d[p] = round(src["likes"] / src["views"] * 1000, 1)
        known = [v for v in vals.values() if v is not None]
        top = max(known) if known else None
        best = [NAME[p] for p in PLAT if vals[p] is not None and vals[p] == top] if top is not None else []
        tot = sum(known) if known and key not in ("avg", "top_views") else None
        otot = sum(v for v in olds.values() if v is not None) if prev and key not in ("avg", "top_views") else None
        if key == "avg":
            tv = sum((snap.get(p) or {}).get("views", 0) for p in PLAT)
            tp = sum((snap.get(p) or {}).get("posts", 0) for p in PLAT)
            tot = round(tv / tp) if tp else None
            if prev:
                ov = sum((prev.get(p) or {}).get("views", 0) for p in PLAT)
                op = sum((prev.get(p) or {}).get("posts", 0) for p in PLAT)
                otot = round(ov / op) if op else None
        if key == "top_views":
            tot = otot = "—"
        if key == "avg_watch_s":   # total = views-weighted across the sites that report it
            def wavg(src):
                pairs = [(src[p]["avg_watch_s"], src[p]["views"]) for p in PLAT if src.get(p) and src[p].get("avg_watch_s") is not None and src[p].get("views")]
                return round(sum(a * v for a, v in pairs) / sum(v for _, v in pairs), 1) if pairs else None
            tot, otot = wavg(snap), (wavg(prev) if prev else None)
        if key == "watch_pct":
            def wavg(src):
                pairs = [(src[p]["watch_pct"], src[p]["views"]) for p in PLAT if src.get(p) and src[p].get("watch_pct") is not None and src[p].get("views")]
                return round(sum(a * v for a, v in pairs) / sum(v for _, v in pairs), 1) if pairs else None
            tot, otot = wavg(snap), (wavg(prev) if prev else None)
        if key == "hold_pct":
            def hp(src):
                pairs = [(src[p]["views_3s"], src[p]["views"]) for p in PLAT if src.get(p) and src[p].get("views_3s") is not None and src[p].get("views")]
                return round(sum(a for a, _ in pairs) / sum(v for _, v in pairs) * 100, 1) if pairs else None
            tot, otot = hp(snap), (hp(prev) if prev else None)
        if key == "likes_per_k":
            def lpk(src):
                tv = sum((src.get(p) or {}).get("views") or 0 for p in PLAT); tl = sum((src.get(p) or {}).get("likes") or 0 for p in PLAT)
                return round(tl / tv * 1000, 1) if tv else None
            tot, otot = lpk(snap), (lpk(prev) if prev else None)
        if key == "comments_per_k":
            def cpk(src):
                pr = [((src.get(p) or {}).get("comments"), (src.get(p) or {}).get("views")) for p in PLAT]
                tv = sum(v or 0 for c, v in pr if c is not None); tc = sum(c for c, v in pr if c is not None)
                return round(tc / tv * 1000, 1) if tv else None
            tot, otot = cpk(snap), (cpk(prev) if prev else None)
        rkey = {"comments_per_k": None, "avg": None, "followers": None, "avg_watch_s": None, "watch_pct": None, "likes_per_k": None, "views_3s": None, "hold_pct": None}.get(key, key)
        rv = None if not rd or rkey is None else rd.get(rkey)
        if key == "likes_per_k" and rd and rd.get("views") and rd.get("likes") is not None:
            rv = round(rd["likes"] / rd["views"] * 1000, 1)
        rows.append({"label": label, "vals": vals, "olds": olds, "top": top, "best": best, "total": tot, "ototal": otot, "reddit": rv})
    return rows


PICK_CTX = {"hist": [], "now": None}   # set by main() so pick() can use the last 7 days


def pick(snap):
    """Where to spend ad money: the site with the most views gained in the last 7 days (total views if no history)."""
    hist, now = PICK_CTX["hist"], PICK_CTX["now"]
    gain = {}
    if hist and now:
        target = now - dt.timedelta(days=7)
        for p in PLAT:
            hb = min((h for h in hist if isinstance(h.get(p), dict) and h[p].get("views") is not None),
                     key=lambda h: abs(dt.datetime.strptime(h["checked_at"], "%Y-%m-%d %H:%M") - target), default=None)
            if hb and (snap.get(p) or {}).get("views") is not None and abs(dt.datetime.strptime(hb["checked_at"], "%Y-%m-%d %H:%M") - target) <= dt.timedelta(days=3):
                gain[p] = snap[p]["views"] - hb[p]["views"]
    basis = "views gained in the last 7 days" if len(gain) == len(PLAT) else "total views"
    if len(gain) < len(PLAT):
        gain = {p: (snap.get(p) or {}).get("views") or 0 for p in PLAT}
    tot = sum(max(v, 0) for v in gain.values()) or 1
    order = sorted(PLAT, key=lambda p: -gain[p])
    if set(order[:2]) == {"instagram", "facebook"}:
        share = (max(gain["instagram"], 0) + max(gain["facebook"], 0)) / tot * 100
        return f"Instagram + Facebook (one Meta ad covers both; {share:.0f}% of {basis})"
    return f"{NAME[order[0]]} ({max(gain[order[0]], 0) / tot * 100:.0f}% of {basis})"


def today_change(snap, hist, now):
    """Views gained since midnight (Eastern): current totals minus the complete check closest to today's midnight."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    cur = {p: (snap.get(p) or {}).get("views") for p in PLAT}
    if any(v is None for v in cur.values()):
        return None
    base = None   # the last complete check before midnight (same baseline as today's bar in the chart)
    for h in hist:
        if not all(isinstance(h.get(p), dict) and h[p].get("views") is not None for p in PLAT):
            continue
        t = dt.datetime.strptime(h["checked_at"], "%Y-%m-%d %H:%M")
        if t < midnight and (base is None or t > dt.datetime.strptime(base["checked_at"], "%Y-%m-%d %H:%M")):
            base = h
    if base is None:
        return None
    t = dt.datetime.strptime(base["checked_at"], "%Y-%m-%d %H:%M")
    per = {p: cur[p] - base[p]["views"] for p in PLAT}
    return {"total": sum(per.values()), "per": per, "since": t, "off_h": round((t - midnight).total_seconds() / 3600, 1)}


def day_change(snap, hist, now):
    """Views gained in the last 24 hours: current totals minus the newest complete check at least 24 h old."""
    cur = {p: (snap.get(p) or {}).get("views") for p in PLAT}
    if any(v is None for v in cur.values()):
        return None
    target = now - dt.timedelta(hours=24)
    base = None
    for h in hist:   # the complete check closest to 24 h ago (either side)
        if not all(isinstance(h.get(p), dict) and h[p].get("views") is not None for p in PLAT):
            continue
        t = dt.datetime.strptime(h["checked_at"], "%Y-%m-%d %H:%M")
        if base is None or abs(t - target) < abs(dt.datetime.strptime(base["checked_at"], "%Y-%m-%d %H:%M") - target):
            base = h
    if base is None:
        return None
    t = dt.datetime.strptime(base["checked_at"], "%Y-%m-%d %H:%M")
    per = {p: cur[p] - base[p]["views"] for p in PLAT}
    return {"total": sum(per.values()), "per": per, "since": t, "hours": round((now - t).total_seconds() / 3600)}


def history_html(hist):
    """One row per day, newest first (Guy, Oct 26): views GAINED that day on each site (that day's last complete
    check minus the previous day's last check) and their total. Followers and Likes stay running totals."""
    rows = [h for h in hist if all(isinstance(h.get(p), dict) for p in PLAT)]
    last = {}
    for h in sorted(rows, key=lambda h: h["checked_at"]):
        last[h["checked_at"][:10]] = h
    rows = [last[k] for k in sorted(last)]
    if not rows:
        return ""
    f = lambda v: "—" if v is None else f"{v:,}"
    sg = lambda v: "—" if v is None else (f"{v:,}" if v >= 0 else f"−{-v:,}")
    def d(v, o):
        if v is None or o is None or v == o: return ""
        return f" <span class='dl'>({'+' if v > o else '−'}{abs(v - o):,})</span>"
    out, prev = [], None
    for h in rows:
        v = {p: h[p].get("views") for p in PLAT}
        fol = sum(h[p].get("followers") or 0 for p in PLAT)
        lik = sum(h[p].get("likes") or 0 for p in PLAT)
        t = dt.datetime.strptime(h["checked_at"], "%Y-%m-%d %H:%M")
        when = t.strftime("%a %b %-d") + f" <small class='dl'>{t.strftime('%-I:%M %p')}</small>"
        if prev:
            g = {p: (None if v[p] is None or prev["v"][p] is None else v[p] - prev["v"][p]) for p in PLAT}
            gap = (t.date() - prev["day"]).days
            if gap > 1:   # no check on the days in between: the gain covers all of them
                when += f"<br><small class='dl'>since {prev['day'].strftime('%b %-d')} ({gap} days)</small>"
        else:
            g = {p: None for p in PLAT}
        known = [x for x in g.values() if x is not None]
        tot = sum(known) if known else None
        cells = "".join(f"<td class='hs{' gl' if i == 0 else ''}'>{sg(g[p])}</td>" for i, p in enumerate(PLAT))
        cum = sum(x or 0 for x in v.values())   # Guy, Oct 26: running total first; the day's gain in brackets
        out.append(f"<tr><th class='rl'>{when}</th><td><b>{sg(tot)}</b></td>{cells}"   # Guy, Oct 26: day's views left, running totals right
                   f"<td class='gl'>{f(cum)}</td><td class='hs'>{f(lik)}{d(lik, prev and prev['lik'])}</td><td>{f(fol)}{d(fol, prev and prev['fol'])}</td></tr>")
        prev = {"v": v, "fol": fol, "lik": lik, "day": t.date()}
    head = "".join(f"<th class='hs{' gl' if i == 0 else ''}'>{NAME[p]}</th>" for i, p in enumerate(PLAT))
    return (f"<style>.hist .gl{{border-left:1px solid var(--line)}} @media (max-width:700px){{.hist th.rl small{{display:block}} .hist th.rl br{{display:none}} .hist th,.hist td{{font-size:13px;padding:8px 4px}}}}</style><h2 class='ph' id='sec-history'>History <button type='button' id='htog' class='b gray' aria-expanded='false'>Show</button></h2><div id='hbody' hidden><p class='sub'>One row per day since {html.escape(rows[0]['checked_at'][:10])}, newest first (each day's last check; time beside the date). "
            f"Day's views and the site columns are views gained that day; Total views, Likes and Followers (right) are running totals.</p>"
            f"<div class='wrap hist'><table><thead><tr><th class='rl'>Day</th><th>Day's views</th>{head}<th class='gl'>Total views</th><th class='hs'>Likes</th><th>Followers</th></tr></thead>"
            f"<tbody>{''.join(reversed(out))}</tbody></table></div></div>")   # Guy, Dec 16: History hidden by default (closes #hbody)


VIDEO_MAP = os.path.join(HERE, "video-map.csv")


def short_title(t, n=36):
    """A reel's caption/title cut to a short name: first line, no hashtags, at a word boundary (Guy, Oct 29)."""
    t = re.sub(r"#\w+", "", str(t or "").split("\n")[0]).strip()
    if len(t) <= n:
        return t
    cut = t[:n].rsplit(" ", 1)[0].rstrip(" ,.:;·…-+&×")
    while cut.rsplit(" ", 1)[-1].lower() in ("in", "the", "a", "an", "and", "of", "to", "on", "for", "with", "shown") and " " in cut:
        cut = cut.rsplit(" ", 1)[0].rstrip(" ,.:;·…-+&×")
    return (cut or t[:n]) + "…"


def ad_of(posts):
    """{post id: ad-log.json row}. Guy, Nov 4: cards group by ad number. By post ID when the log has the link; Facebook and
    Instagram posts scheduled without a link go by exact caption within a day of the log date, only when one ad fits."""
    path = os.path.join(HERE, "ad-log.json")
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        rows = json.load(f)
    by_id = {(s, i): a for a in rows for s, i in a["ids"].items()}
    # Guy, Nov 20: "make captions consistent". ad236 (logged Nov 18, slot 11:55 PM) went up on Instagram at 12:00 AM Nov 19
    # and got its own card titled from the raw caption. Allow a day either side; the caption must still match exactly.
    near = lambda a, b: abs((dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days) <= 1
    out = {}
    for r in posts:
        site = r["site"]
        key = r["url"].rstrip("/").rsplit("/", 1)[-1] if site == "instagram" else r["id"].split(":", 1)[1]
        a = by_id.get((site, key))
        if a is None and site in ("facebook", "instagram"):
            cap = [x for x in rows if site not in x["ids"] and x[site] and x[site][:90] == r["title"]]
            fits = [x for x in cap if x["date"] == r["created"][:10]] or [x for x in cap if near(x["date"], r["created"][:10])] or (cap if len(cap) == 1 else [])   # same day first (the 9 AM caption repeats daily); a caption only one ad has is that ad (ad106)
            a = fits[0] if len(fits) == 1 else None
        if a:
            out[r["id"]] = a
    return out


def same_video(r, g):
    """Is post r the video in group g? Guy, Nov 4: going up close in time isn't enough, reels 55 minutes apart got merged.
    Within 90 minutes on another site, and the lengths must agree (YouTube reports about 1 s longer). Then the caption's
    first words must match, or it went up within 10 minutes (older YouTube titles were worded differently)."""
    if any(x["site"] == r["site"] for x in g["posts"]):
        return False
    try:
        t = dt.datetime.strptime(r["created"], "%Y-%m-%d %H:%M")
        mins = max(abs((t - dt.datetime.strptime(x["created"], "%Y-%m-%d %H:%M")).total_seconds()) / 60 for x in g["posts"])
    except ValueError:
        return False
    if mins > 90:
        return False
    secs = lambda x: x["length_s"] - (1 if x["site"] == "youtube" else 0)
    lens = [secs(x) for x in g["posts"] if x["length_s"]]
    if r["length_s"] and any(abs(secs(r) - l) > 1.5 for l in lens):
        return False
    words = lambda x: re.findall(r"[^\W_]+", re.sub(r"#\w+", "", x["title"] or "").lower())
    def same_words(x):
        a, b = words(r), words(x)
        n = min(len(a), len(b), 5)
        return n > 0 and a[:n] == b[:n]
    return (r["length_s"] and lens and mins <= 10) or any(same_words(x) for x in g["posts"])


def group_videos(posts):
    """One group per video: video-map.csv names first, then ad number (ad_of), then posts on different sites that same_video says match."""
    name_of = {}
    if os.path.exists(VIDEO_MAP):
        try:
            vm = pd.read_csv(VIDEO_MAP, dtype=str).fillna("")
            for _, r in vm.iterrows():
                name_of[f"{r.platform.strip().lower()}:{r.post_id.strip()}"] = r.video.strip()
        except Exception:
            pass
    ads = ad_of(posts)
    groups, by_name, by_ad, loose = [], {}, {}, []
    for r in sorted(posts, key=lambda r: r["created"]):
        n = name_of.get(r["id"])
        a = ads.get(r["id"])
        if a and not n:
            g = by_ad.get(a["ad"])
            if g is None:
                g = by_ad[a["ad"]] = {"name": a["title"], "mapped": True, "ad": a["ad"], "posts": []}
                groups.append(g)
            g["posts"].append(r)
        elif n:
            g = by_name.get(n)
            if g is None:
                g = by_name[n] = {"name": n, "mapped": True, "posts": []}
                groups.append(g)
            g["posts"].append(r)
        else:
            loose.append(r)
    # time clustering for unmapped posts; Instagram last, since it reports no length to compare
    for r in sorted(loose, key=lambda r: (not r["length_s"], r["created"])):
        placed = False
        for g in groups:
            if not g["mapped"] and same_video(r, g):
                g["posts"].append(r); placed = True; break
        if not placed:
            groups.append({"name": "", "mapped": False, "posts": [r]})
    try:   # Guy, Nov 20: "make captions consistent". A post the log has no ID for (a second upload) still gets its ad's short title
        rows = json.load(open(os.path.join(HERE, "ad-log.json")))
        caps = {}
        for a in rows:
            for s in ("facebook", "instagram"):
                if a.get(s):
                    caps.setdefault(a[s][:90], set()).add(a["title"])
        short_of = {c: t.pop() for c, t in caps.items() if len(t) == 1}
    except Exception:
        short_of = {}
    for g in groups:
        if not g["name"]:
            t = next((short_of[x["title"][:90]] for x in g["posts"] if x["title"][:90] in short_of), None)
            yt = next((x for x in g["posts"] if x["site"] == "youtube" and x["title"]), None)
            src = yt["title"] if yt else max((x["title"] for x in g["posts"]), key=len, default="")
            g["name"] = t or src.replace("#shorts", "").strip() or "(no title)"
        g["created"] = min(x["created"] for x in g["posts"])
        g["posts"].sort(key=lambda x: PLAT.index(x["site"]) if x["site"] in PLAT else 9)
    return sorted(groups, key=lambda g: g["created"], reverse=True)


def posts_section(posts, phist, now):
    """One card per video with how it did on each site; last 10 days open, older behind a button."""
    if not posts:
        return ""
    e = html.escape
    base = None   # per-post views at the check closest to 24 h ago
    target = now - dt.timedelta(hours=24)
    for h in phist:
        t = dt.datetime.strptime(h["checked_at"], "%Y-%m-%d %H:%M")
        if base is None or abs(t - target) < abs(dt.datetime.strptime(base["checked_at"], "%Y-%m-%d %H:%M") - target):
            base = h
    bviews = base["posts"] if base else {}
    hrs = round((now - dt.datetime.strptime(base["checked_at"], "%Y-%m-%d %H:%M")).total_seconds() / 3600) if base else None
    gain_label = "+24 h" if hrs is not None and 20 <= hrs <= 28 else (f"+{hrs} h" if hrs else "+24 h")
    cutoff = (now - dt.timedelta(days=10)).strftime("%Y-%m-%d")
    def num(v, d=0): return "—" if v is None else f"{v:,.{d}f}"
    def sg(g): return "—" if g is None else ("+" if g >= 0 else "−") + f"{abs(g):,}"
    def when(c):
        try: return dt.datetime.strptime(c, "%Y-%m-%d %H:%M").strftime("%a %b %-d · %-I:%M %p")
        except ValueError: return c[:10]
    cards, hidden = [], 0
    groups = group_videos(posts)
    for g in groups:   # build log only: why a card kept a raw caption (verify_report "Video cards use the ad-log title")
        if not g.get("ad") and len(g["name"]) > 60:
            print("UNMATCHED CARD", [(x["site"], x["created"], x["title"][:90]) for x in g["posts"]])
    def age_h(g):
        try: return (now - dt.datetime.strptime(g["created"], "%Y-%m-%d %H:%M")).total_seconds() / 3600
        except ValueError: return 999
    tot = lambda g: sum(x["views"] for x in g["posts"])
    mature = sorted((g for g in groups if age_h(g) >= 48), key=lambda g: g["created"], reverse=True)[:15]
    typ = sorted(tot(g) for g in mature)
    M = (typ[len(typ) // 2] if len(typ) % 2 else (typ[len(typ) // 2 - 1] + typ[len(typ) // 2]) / 2) if typ else None
    def perf(g):   # Guy, Oct 24: views vs a typical video at the same age (median of the last 15 videos 2+ days old; most views come in the first 2 days)
        h = age_h(g)
        if h < 6 or not M: return "#B8B8B8", "Too early to judge (first 6 hours)"
        exp = M * (1 - math.exp(-h / 18)); sc = tot(g) / exp if exp else 0
        tip = f"{sc:.1f}x a typical video at this age (typical final views: {M:,.0f})"
        if sc >= 1.5: return "#1E9E55", tip
        if sc >= 0.5: return "#F5B400", tip
        return "#E5484D", tip
    def gm(g):   # per-video engagement metrics across sites
        v = tot(g); w = [(x["avg_watch_s"], x["views"]) for x in g["posts"] if x.get("avg_watch_s") is not None and x["views"]]
        lk = [x["likes"] for x in g["posts"] if x.get("likes") is not None]; cm = [x["comments"] for x in g["posts"] if x.get("comments") is not None]
        return {"watch": sum(a * b for a, b in w) / sum(b for a, b in w) if w else None,
                "likes": sum(lk) / v * 1000 if lk and v else None, "comments": sum(cm) / v * 1000 if cm and v else None}
    def med(xs):
        xs = sorted(x for x in xs if x is not None)
        return None if not xs else (xs[len(xs) // 2] if len(xs) % 2 else (xs[len(xs) // 2 - 1] + xs[len(xs) // 2]) / 2)
    base = {k: med(gm(g)[k] for g in mature) for k in ("watch", "likes", "comments")}
    def dist(g):   # Guy, Oct 27: our cross-site take on Meta's Distribution score (Meta's exact formula isn't public)
        if age_h(g) < 6 or not M: return None
        r = [min(tot(g) / (M * (1 - math.exp(-age_h(g) / 18))), 5)]
        m = gm(g)
        for k in ("watch", "likes", "comments"):
            if m[k] is not None and base[k]: r.append(min(m[k] / base[k], 5))
        return sum(r) / len(r) - 1
    # Guy, Dec 2: one sortable table instead of a card per video (about 300 small tables); click a column name to sort
    def cell(v, txt=None, cls=""):
        return f"<td{(' class=' + chr(39) + cls + chr(39)) if cls else ''} data-v='{'' if v is None else v}'>{num(v) if txt is None else txt}</td>"
    trs = []
    for g in groups:
        old = g["created"] < cutoff
        hidden += old
        tv = tot(g)
        gains = [x["views"] - bviews[x["id"]] for x in g["posts"] if x["id"] in bviews]
        tg = sum(gains) if gains else None
        pc, pt = perf(g)
        xh = age_h(g)
        xv = (tot(g) / (M * (1 - math.exp(-xh / 18)))) if (M and xh >= 6) else None
        m = gm(g)
        site = ""
        for p in PLAT:
            x = max((y for y in g["posts"] if y["site"] == p), key=lambda y: y["views"], default=None)
            if x is None:
                site += cell(None, "—")
            else:
                t = f"<a class='tp' href='{e(x['url'])}' target='_blank' rel='noopener'>{num(x['views'])}</a>" if x["url"] else num(x["views"])
                site += cell(x["views"], t)
        name = f"<div class='vct'>{e(g['name'][:90])}</div><small>{(e(g['ad']) + ' · ') if g.get('ad') else ''}{when(g['created'])}</small>"
        trs.append(f"<tr class='{'old' if old else ''}'><th class='rl vtn' data-v='{e(g['created'])}'><span class='pdot' style='background:{pc}' title='{e(pt)}'></span>{name}</th>"
                   + cell(tv, f"<b>{num(tv)}</b>") + cell(tg, sg(tg)) + cell(None if xv is None else round(xv, 2), "—" if xv is None else f"{xv:.1f}×")
                   + site + cell(None if m["watch"] is None else round(m["watch"], 1), "—" if m["watch"] is None else f"{m['watch']:.1f} s")
                   + cell(None if m["likes"] is None else round(m["likes"], 1), num(m["likes"], 1)) + "</tr>")
    head = ("<tr><th class='rl' data-s='t'>Video</th><th data-s='n'>Views</th><th data-s='n'>" + gain_label + "</th><th data-s='n' title='Views compared with a typical video of yours at the same age (1.0× = typical)'>vs typical</th>"
            + "".join(f"<th data-s='n'>{NAME[p]}</th>" for p in PLAT) + "<th data-s='n'>Avg watch</th><th data-s='n'>Likes / 1K</th></tr>")
    more = f"<button id='more' class='b gray' type='button'>Show {hidden} older video(s)</button>" if hidden else ""
    return (f"<h2 class='sh' id='sec-videos'>Videos <button type='button' id='vtog' class='b gray' aria-expanded='false'>Show</button></h2><div id='vbody' hidden><p class='sub'>Dot = views vs a typical video at the same age: <span style='color:#1E9E55'>●</span> 1.5× or more, <span style='color:#F5B400'>●</span> 0.5–1.5×, <span style='color:#E5484D'>●</span> under 0.5×, <span style='color:#B8B8B8'>●</span> first 6 hours. Click a column name to sort.</p>"
            f"<div class='vtw'><table class='vtab' id='vtab'><thead>{head}</thead><tbody>{''.join(trs)}</tbody></table></div>{more}</div>")


def thin_posts_hist(phist, now):
    """Guy, Dec 23 2026 ("more failures in github report pulling. Fix it for good"): posts-history.json reached GitHub's 100 MB file limit
    (one row per check, every post in every row), so every push failed. Keep only what the page reads: every check of the last 48 h
    (+24 h per post), one check per hour for 10 days (best post of the week), and each older day's last check (new vs old reels,
    YouTube's list of every video ever seen). A post only seen in a dropped check is carried into the day's kept row, so no post is forgotten."""
    def T(h): return dt.datetime.strptime(h["checked_at"], "%Y-%m-%d %H:%M")
    out, slot = [], None
    for h in phist:
        age = (now - T(h)).total_seconds()
        key = None if age < 48 * 3600 else (h["checked_at"][:13] if age < 10 * 86400 else h["checked_at"][:10])
        if key is not None and key == slot:
            out[-1] = {"checked_at": h["checked_at"], "posts": {**out[-1]["posts"], **h["posts"]}}
        else:
            out.append(h)
        slot = key
    return out


def level_at(hist, snap, when, now):
    """Total views (all sites) at the complete check closest to `when`; live `snap` counts as a check at `now`."""
    best = None
    for h in hist:
        if not all(isinstance(h.get(p), dict) and h[p].get("views") is not None for p in PLAT):
            continue
        t = dt.datetime.strptime(h["checked_at"], "%Y-%m-%d %H:%M")
        if best is None or abs(t - when) < abs(best[0] - when):
            best = (t, sum(h[p]["views"] for p in PLAT))
    if snap and all((snap.get(p) or {}).get("views") is not None for p in PLAT):
        t, v = now, sum(snap[p]["views"] for p in PLAT)
        if best is None or abs(t - when) < abs(best[0] - when):
            best = (t, v)
    return best


def best_slot(posts, now):
    """(slot name, posts, views per post per day) for the posting-time slot with the best views/day, or None."""
    acc = {}
    for r in posts:
        try:
            t = dt.datetime.strptime(r["created"], "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        h = t.hour if t.hour >= 5 else t.hour + 24
        name = next(n for n, a, b in SLOTS if a <= h < b)
        acc.setdefault(name, []).append(r["views"] / max((now - t).total_seconds() / 86400, 1.0))
    if not acc:
        return None
    name, v = max(acc.items(), key=lambda kv: sum(kv[1]) / len(kv[1]))
    return name, len(v), sum(v) / len(v)


def dl_estimate(installs, rcnew, now):
    """Conservative download estimates from RevenueCat first opens for days Apple hasn't posted yet (today, maybe
    yesterday). Ratio = Apple first downloads / RevenueCat new customers, the lower of the last 7 and 14 complete
    days (capped at 1), times RevenueCat's count, rounded down. Returns {date: estimate}, or {} without data."""
    if not installs or not rcnew:
        return {}
    td = now.date()
    def ratio(n):
        days = [(td - dt.timedelta(days=k)).isoformat() for k in range(2, n + 2)]
        a = sum(installs[d] for d in days if installs.get(d) is not None and rcnew.get(d))
        b = sum(rcnew[d] for d in days if installs.get(d) is not None and rcnew.get(d))
        return a / b if b else None
    rs = [r for r in (ratio(7), ratio(14)) if r is not None]
    if not rs:
        return {}
    # Guy, Dec 13 ("why are only 10 installs but 12 new players"): the ratio (0.85) made today's installs read below the New players card
    # (RevenueCat's same first opens), and Apple then posted more, not fewer: Dec 10-12 Apple 148 vs RevenueCat 98 (Dec 12 estimate ~29, Apple 51).
    # Day by day the two don't track, so the estimate is RevenueCat's first opens as they are: one number with the New players card.
    r = 1.0
    out = {}
    for k in (0, 1):
        d = (td - dt.timedelta(days=k)).isoformat()
        if installs.get(d) is None and rcnew.get(d) is not None:
            out[d] = int(rcnew[d] * r)
    return out


def money_bits(money, now):
    """(all-time total, yesterday, last 7 days, this month, ads total, iap total, yesterday_missing) in USD; None if no data."""
    if not money:
        return None
    td = now.date()
    def tot(days, k=None):
        v = 0.0
        for d in days:
            m = money.get(d) or {}
            for kk in ([k] if k else ("ads", "iap")):
                if m.get(kk) is not None:
                    v += m[kk]
        return v
    allk = sorted(money)
    y = (td - dt.timedelta(days=1)).isoformat()
    w = [d for d in allk if 0 <= (td - dt.date.fromisoformat(d)).days < 7]   # Guy, Oct 27 audit: was 8 days (<= 7); now today + 6 days, same window as views
    mo = [d for d in allk if d[:7] == td.strftime("%Y-%m")]
    return {"all": tot(allk), "t": tot([td.isoformat()]), "y": tot([y]), "w": tot(w), "m": tot(mo), "ads": tot(allk, "ads"), "iap": tot(allk, "iap"), "mads": tot(mo, "ads"), "miap": tot(mo, "iap"),
            "y_missing": (money.get(y) or {}).get("iap") is None, "month": td.strftime("%B")}


def week_box(snap, hist, posts, phist, installs, now):
    """'This week' summary: views and installs vs the week before, best and weakest post, best time, what to try."""
    e = html.escape
    lines = []
    a, b, c = level_at(hist, snap, now, now), level_at(hist, None, now - dt.timedelta(days=7), now), level_at(hist, None, now - dt.timedelta(days=14), now)
    if a and b and (a[0] - b[0]).days >= 5:
        this_w = a[1] - b[1]
        txt = f"<b>{this_w:+,}</b> views in the last 7 days"
        if c and (b[0] - c[0]).days >= 5 and (b[1] - c[1]) > 0:
            last_w = b[1] - c[1]
            txt += f" ({(this_w - last_w) / last_w * 100:+.0f}% vs the 7 days before)"
        lines.append(txt)
    if installs:
        days = sorted(d for d in installs if installs[d] is not None)
        w1, w2 = days[-7:], days[-14:-7]   # Guy, Nov 5 audit: the 7 days Apple has posted vs the 7 before, so a day Apple hasn't posted yet can't shrink this week
        i1, i2 = sum(installs[d] for d in w1), sum(installs[d] for d in w2)
        txt = f"<b>{i1:,}</b> App Store installs in the last 7 days Apple has posted"
        if w2:
            txt += f" ({i1 - i2:+,} vs the 7 days before)"
        if a and b and (a[0] - b[0]).days >= 5 and i1:
            txt += f" · about 1 install per {max(a[1] - b[1], 0) / i1:,.0f} views"
        lines.append(txt)
    # best post of the week: most views gained over ~7 days (posts history), else the best new post
    base = None
    for h in phist:
        t = dt.datetime.strptime(h["checked_at"], "%Y-%m-%d %H:%M")
        if (now - t).total_seconds() >= 7 * 86400 and (base is None or t > base[0]):
            base = (t, h["posts"])
    byid = {r["id"]: r for r in posts}
    if base:
        gains = sorted(((r["views"] - base[1].get(r["id"], 0), r) for r in posts), key=lambda x: -x[0])
        if gains and gains[0][0] > 0:
            g, r = gains[0]
            lines.append(f"Best post this week: <a class='tp' href='{e(r['url'])}' target='_blank' rel='noopener'>{e(r['title'][:70])}</a> on {NAME[r['site']]}, <b>+{g:,}</b> views")
    else:
        new = [r for r in posts if r["created"] >= (now - dt.timedelta(days=7)).strftime("%Y-%m-%d %H:%M")]
        if new:
            r = max(new, key=lambda r: r["views"])
            lines.append(f"Best new post: <a class='tp' href='{e(r['url'])}' target='_blank' rel='noopener'>{e(r['title'][:70])}</a> on {NAME[r['site']]}, <b>{r['views']:,}</b> views")
    older = [r for r in posts if (now - dt.timedelta(days=7)).strftime("%Y-%m-%d %H:%M") <= r["created"] <= (now - dt.timedelta(days=1)).strftime("%Y-%m-%d %H:%M")]
    if older:
        r = min(older, key=lambda r: r["views"])
        lines.append(f"Weakest new post (over a day old): <a class='tp' href='{e(r['url'])}' target='_blank' rel='noopener'>{e(r['title'][:70])}</a> on {NAME[r['site']]}, {r['views']:,} views")
    bs = best_slot(posts, now)
    tries = []
    if bs:
        tries.append(f"post in the <b>{e(bs[0].lower())}</b> slot ({bs[2]:,.0f} views per post per day over {bs[1]} posts)")
    if a and b and (a[0] - b[0]).days >= 5:
        per = {}
        for p in PLAT:
            hb = min((h for h in hist if isinstance(h.get(p), dict) and h[p].get("views") is not None),
                     key=lambda h: abs(dt.datetime.strptime(h["checked_at"], "%Y-%m-%d %H:%M") - (now - dt.timedelta(days=7))), default=None)
            if hb and (snap.get(p) or {}).get("views") is not None:
                per[p] = snap[p]["views"] - hb[p]["views"]
        tot = sum(v for v in per.values() if v > 0)
        if tot > 0:
            p, v = max(per.items(), key=lambda kv: kv[1])
            tries.append(f"lead with <b>{NAME[p]}</b>, {v / tot * 100:.0f}% of this week's new views")
    if tries:
        lines.append("Try next: " + "; ".join(tries) + ".")
    if not lines:
        return ""
    return "<div class='week'><div class='weekh'>This week</div><ul>" + "".join(f"<li>{x}</li>" for x in lines) + "</ul></div>"


SLOTS = [("Morning", 5, 11), ("Midday", 11, 14), ("Afternoon", 14, 17), ("Evening", 17, 21), ("Late night", 21, 29)]   # 21:00-04:59


HELPERS_JS = """<script>   // Guy, Nov 16: shared chart helpers
window.TODAY_MD = "@@TODAY_MD@@";
document.addEventListener('selectstart', e => { const t = e.target && (e.target.closest ? e.target : e.target.parentElement); if (t && t.closest && t.closest('.rng, .rng-l')) e.preventDefault(); });   // Guy, Nov 16: no text selection while dragging a day bar
window.SOFAR = s => { const m = /(\\d+\\/\\d+)\\s*$/.exec(s || ''); return m && m[1] === window.TODAY_MD ? s + ' (so far)' : s; };   // Guy, Dec 16 ("sweep the page"): today's bar is a partial day; every daily pop-up says so
window.DDD = s => { const m = /^(\\d+)\\/(\\d+)/.exec(s || ''); if (!m) return s; const t = new Date(), y = t.getFullYear() - (+m[1] > t.getMonth() + 1 ? 1 : 0); return SOFAR(['Sun','Mon','Tue','Wed','Thu','Fri','Sat'][new Date(y, m[1] - 1, m[2]).getDay()] + '. ' + s); };   // Guy, Nov 19: every pop-up header starts with the day, "Sun. 11/15"
window.TWO = s => { if (typeof s !== 'string' || !/^\\d+\\/\\d+$/.test(s)) return s; const [m, d] = s.split('/').map(Number), t = new Date(), y = t.getFullYear() - (m > t.getMonth() + 1 ? 1 : 0);
 return [s, '(' + new Date(y, m - 1, d).toLocaleDateString('en-US', {weekday: 'short'}) + ')']; };   // 11/16 with (Mon) below
window.RANGE = (ch, labels, tot, box, lab, onSet, start, wn) => {   // drag bar like the views chart: 14 days on a computer, 8 on a phone (wn = fixed window, Guy Dec 8: retention charts 7)
 const N = labels.length, win = wn || (matchMedia('(max-width:700px)').matches ? 8 : 14); if (!box || N <= win) return;
 box.hidden = false; lab.hidden = false; const dark = matchMedia('(prefers-color-scheme: dark)').matches;
 const w = box.querySelector('.rng-w'), c2 = box.querySelector('.rng-c'), L = lab.children, mx = Math.max(1e-9, ...tot), FULL = ch.data.datasets.map(d => d.data.slice());
 const draw = () => { const r = devicePixelRatio || 1, W = box.clientWidth, H = box.clientHeight; c2.width = W * r; c2.height = H * r; const x = c2.getContext('2d'); x.scale(r, r);
  const bw = W / N; x.fillStyle = dark ? 'rgba(255,255,255,.22)' : 'rgba(0,0,0,.16)'; tot.forEach((v, i) => { const h = Math.max(1, (H - 8) * (v || 0) / mx); x.fillRect(i * bw + bw * .2, H - 4 - h, bw * .6, h); }); };
 Object.keys(ch.scales).forEach(id => { if (id !== 'x') ch.options.scales[id].max = ch.scales[id].max; });   // lock the axes so sliding never rescales
 let s = start != null ? start : N - win;   // days open on the latest; levels open on level 1
 const set = v => { s = Math.max(0, Math.min(N - win, Math.round(v))); w.style.left = (100 * s / N) + '%'; w.style.width = (100 * win / N) + '%';
  L[0].textContent = labels[s]; L[1].textContent = labels[s + win - 1]; ch.$off = s;
  ch.data.labels = labels.slice(s, s + win); ch.data.datasets.forEach((d, i) => d.data = FULL[i].slice(s, s + win)); ch.stop(); ch.update('none'); if (onSet) onSet(s, s + win); };
 set(s); draw(); addEventListener('resize', draw);
 let x0 = null, s0 = 0;
 box.addEventListener('pointerdown', e => { e.preventDefault(); box.setPointerCapture(e.pointerId); const bw = box.clientWidth / N;
  if (e.target.closest('.rng-w')) { x0 = e.clientX; s0 = s; box.classList.add('drag'); } else set((e.clientX - box.getBoundingClientRect().left) / bw - win / 2); });
 box.addEventListener('pointermove', e => { if (x0 == null) return; const ns = Math.round(s0 + (e.clientX - x0) / (box.clientWidth / N)); if (ns !== s) set(ns); });
 const up = () => { x0 = null; box.classList.remove('drag'); }; box.addEventListener('pointerup', up); box.addEventListener('pointercancel', up); };
</script>"""
HELPERS_JS = HELPERS_JS.replace("@@TODAY_MD@@", __import__("datetime").datetime.now(__import__("zoneinfo").ZoneInfo("America/New_York")).strftime("%-m/%-d"))   # the report's "today" (Eastern)
RNG = lambda i: f"<div class='rng' id='{i}' hidden><canvas class='rng-c'></canvas><div class='rng-w'><i></i><i></i></div></div><div class='rng-l' id='{i}l' hidden><span></span><span></span></div>"


PIN_JS = """<script>(() => { const c = document.querySelector('.day'), M = matchMedia('(max-width:700px)'); if (!c) return; let T = null;   // Guy, Nov 16 (phone only): totals row hides while the card is pinned, back at the top of the page
 const sp = document.createElement('div'); c.after(sp);   // Guy, Dec 2 ("how glitchy the top card is"): the space the card gives up when it shrinks, so the page below never jumps (the jump pushed scroll back over the line: pin, unpin, pin)
 const f = () => { if (T == null) T = c.getBoundingClientRect().top + scrollY - 8; const p = scrollY > T + 4; if (p === c.classList.contains('pinned')) return; let n = sp.nextElementSibling; while (n && !n.offsetHeight) n = n.nextElementSibling; const at = () => n.getBoundingClientRect().top + scrollY, y0 = n ? at() : 0; c.classList.toggle('pinned', p); sp.style.height = '0px'; if (!p || !n) return; const fix = () => { if (c.classList.contains('pinned')) sp.style.height = Math.max(0, (parseFloat(sp.style.height) || 0) + y0 - at()) + 'px'; }; fix(); requestAnimationFrame(fix); setTimeout(fix, 120); setTimeout(fix, 400); };   // Guy, Dec 1: on a computer too (the full card covered the Day-1 chart)
 addEventListener('scroll', f, {passive: true}); addEventListener('load', () => { T = null; f(); }); addEventListener('resize', () => { T = null; c.classList.remove('pinned'); sp.style.height = '0px'; f(); }); f(); })();</script>"""


GSEL_JS = """<script>(() => { const S = [...document.querySelectorAll('.gsel')]; if (!S.length) return;   // Guy, Nov 16: one version filter; changing either dropdown updates both
 const P = document.getElementById('psel'), T = document.getElementById('tsel'), pv = () => P ? P.value : 'all', tv = () => T ? T.value : 'd7';   // Guy, Nov 22: Players (all, new); Nov 25: Time (today, last 7 days, this month, last month)
 const go = val => { S.forEach(x => x.value = val); const id = 'gst-' + val + '-' + tv() + '-' + pv(); document.querySelectorAll('.gst').forEach(x => x.hidden = x.id !== id); if (window.LVDRAW) LVDRAW(val); if (window.FUNDRAW) FUNDRAW(val); };
 const K = 'bl_gsel_default', KP = 'bl_psel_default', KT = 'bl_tsel_default', lab = v => { const o = [...S[0].options].find(o => o.value === v); return o ? o.text : ''; };   // Guy, Nov 20: "Set as default" saves every drop-down (versions by label: keys can change between builds)
 let d = '', dp = '', dt = ''; try { d = localStorage.getItem(K) || ''; dp = localStorage.getItem(KP) || ''; dt = localStorage.getItem(KT) || ''; } catch (e) {}
 const b = document.getElementById('gdef'), mark = () => { if (b) { const on = (lab(S[0].value) === d || (!d && S[0].value === 'all')) && pv() === (dp || 'all') && tv() === (dt || 'd7'); b.textContent = on ? 'Default ✓' : 'Set as default'; b.disabled = on; } };
 if (b) b.addEventListener('click', () => { d = lab(S[0].value); dp = pv(); dt = tv(); try { localStorage.setItem(K, d); localStorage.setItem(KP, dp); localStorage.setItem(KT, dt); } catch (e) {} mark(); });
 S.forEach(x => x.addEventListener('change', () => { go(x.value); mark(); }));
 if (P && dp === 'new') P.value = 'new'; if (T && dt && [...T.options].some(o => o.value === dt)) T.value = dt;
 [P, T].forEach(x => x && x.addEventListener('change', () => { go(S[0].value); mark(); }));
 const o = d && [...S[0].options].find(o => o.text === d); go(o ? o.value : 'all'); mark(); })();</script>"""   # opens on the saved default, else All versions


SRCKS = ("ads", "search", "browse", "other")


def src_split(d):   # Guy, Dec 12 ("review every metric"): ONE download split per day for the Sources chart and the App Store search chart
    """Apple's sales-report downloads for day d split by Apple's analytics source shares (largest remainder, adds up to the total)."""
    a = {k: (ASCSRC.get(d) or {}).get("dl_" + k, 0) for k in SRCKS}
    T = INSTALLS.get(d)
    if T is None:
        return a
    n = sum(a.values())
    if not n:
        return {**{k: 0 for k in SRCKS}, "other": T}
    raw = {k: T * a[k] / n for k in SRCKS}
    r = {k: int(raw[k]) for k in SRCKS}
    for k in sorted(SRCKS, key=lambda k: -(raw[k] - r[k]))[:T - sum(r.values())]:
        r[k] += 1
    return r


def sources_section(est=None):
    """Guy, Nov 6: App Store downloads by where people came from, as a stacked bar chart; hover/tap a day for each source's
    downloads and Google Ads spend. App referrer = inside another app: Google Ads in games plus Meta ads in the Facebook app (Apple detailed report, Nov 10; was mislabeled "Google Ads"); social posts have no App Store
    link, so their viewers search."""
    days = sorted(d for d, r in ASCSRC.items() if any(k.startswith("pv_") for k in r))[-30:]   # Guy, Nov 16: up to 30 days, scroll bar shows 14 (8 on a phone)
    if not days:
        return ""
    KS = SRCKS
    dlx = {d: src_split(d) for d in days}   # Guy, Oct 29: download totals = Apple's sales report (same as the main chart); the source split = Apple's analytics shares
    # Guy, Nov 16 (via the Ad Pacing session): split Search into expected search + Social (est.).
    # expected = min(search, round(search impressions x base)); base = lower quartile of daily search downloads / search impressions since Oct 5
    SS = json.load(open(SSPLIT)) if os.path.exists(SSPLIT) else {}
    for d, r in ASCSRC.items():   # keep a history so the base doesn't depend on Apple's 3-week window
        if r.get("imp_search") and any(k.startswith("dl_") for k in r):   # only days Apple's download report also covers (edge days of the window have none)
            SS[d] = {"imp": int(r["imp_search"]), "dl": int(r.get("dl_search", 0))}
    if SS:
        json.dump(SS, open(SSPLIT, "w"), indent=0, sort_keys=True)
    rates = [v["dl"] / v["imp"] for d, v in SS.items() if d >= "2026-10-05" and v.get("imp")]
    base = float(pd.Series(rates).quantile(0.25)) if rates else 0.0
    for d in days:
        imp = (SS.get(d) or {}).get("imp")
        sch = dlx[d].get("search", 0)
        exp = min(sch, round(imp * base)) if imp and base else sch   # no impressions yet (Apple runs 1-2 days late): all Search
        dlx[d]["search"], dlx[d]["social"] = exp, sch - exp
    wk = days[-7:]
    tot = lambda k: sum(dlx[d][k] for d in wk)
    spend = sum(GADS.get(d) or 0 for d in wk)
    _cv = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gads-conv-cache.json")   # written by gads_lite.fetch
    if os.path.exists(_cv):
        GADSCONV.update(json.load(open(_cv)))
    ad_dl = tot("ads")
    per = f", ${spend / ad_dl:.2f} per download" if ad_dl and spend else ""
    md = lambda d: dt.date.fromisoformat(d).strftime("%b %-d")
    summ = (f"Last 7 days ({md(wk[0])} – {md(wk[-1])}): <b>Ads in other apps</b> (Google + Meta; Apple's &ldquo;App referrer&rdquo;): <b>{ad_dl:,}</b> downloads, ${spend:,.2f} Google Ads spent{per} · "
            f"<b>Search:</b> <b>{tot('search'):,}</b> · <b>Browse:</b> <b>{tot('browse'):,}</b> · <b>Other:</b> <b>{tot('other'):,}</b>")
    if METAADS:   # Guy, Nov 1: Meta ads line (spend, link clicks, Meta's install count)
        mw = [METAADS.get(d) or {} for d in wk]
        ms, mc, mi = sum(x.get("spend", 0) for x in mw), sum(x.get("clicks", 0) for x in mw), sum(x.get("installs", 0) for x in mw)
        mper = f", ${ms / mi:.2f} per install" if mi and ms else ""
        summ += f"<br><b>Meta ads (FB + IG):</b> ${ms:,.2f} spent, {mc:,} link click{'' if mc == 1 else 's'}, <b>{mi:,}</b> install{'' if mi == 1 else 's'} (Meta's count){mper}"
    else:
        summ += "<br><b>Meta ads (FB + IG):</b> not connected yet (the Meta token needs the ads_read permission)"
    src = [("ads", "Ads", "#E8A23A"), ("other", "Other", "#A8A8A8"), ("search", "Search", "#8E6FD8"), ("browse", "Browse", "#E06C9F")]   # Guy, Nov 16: "Ads", orange-yellow ads, purple search, pink browse
    src.sort(key=lambda x: -sum(dlx[d][x[0]] + (dlx[d].get("social", 0) if x[0] == "search" else 0) for d in days))   # most to least (bottom of the stack = biggest); Search counts with its Social part
    i = [k for k, _, _ in src].index("search")
    src.insert(i + 1, ("social", "Social (est.)", "#2BB5C8"))   # Guy, Nov 16: stacked right above Search
    sd = lambda d: dt.date.fromisoformat(d).strftime("%-m/%-d")   # Guy, Nov 16: short dates ("11/16")
    # Guy, Nov 16: one chart, two bars per day: downloads by source (left bar, left axis) and earnings (right bar, right axis: AdMob ads + App Store purchases, USD)
    today = dt.date.today()
    alld = sorted(set(days) | {d for d in MONEY if (today - dt.timedelta(days=29)).isoformat() <= d <= today.isoformat()})[-30:]
    m = lambda d, k: round(((MONEY.get(d) or {}).get(k) or 0), 2)
    data = {"labels": [sd(d) for d in alld], "full": [dt.date.fromisoformat(d).strftime("%a. %-m/%-d") for d in alld],
            "spend": [GADS.get(d) for d in alld], "gfo": [round((GADSCONV.get(d) or {}).get("fo", 0)) for d in alld], "gl5": [round((GADSCONV.get(d) or {}).get("l5", 0)) for d in alld], "meta": [METAADS.get(d) for d in alld], "src": [{"k": k, "l": l, "c": c} for k, l, c in src],
            "hasdl": [d in dlx for d in alld], "base": base, "imp": [(SS.get(d) or {}).get("imp") for d in alld],
            **{"dl_" + k: [(dlx.get(d) or {}).get(k, 0) for d in alld] for k, _, _ in src},
            "ads": [m(d, "ads") for d in alld], "iap": [m(d, "iap") for d in alld], "n": [purch(d) or 0 for d in alld],
            "posted": [(MONEY.get(d) or {}).get("iap") is not None for d in alld],
            "est": [(None if d in dlx else INSTALLS[d] if INSTALLS.get(d) is not None else (est or {}).get(d)) for d in alld],   # Guy, Dec 12: the same "~N today" estimate as the top card, until Apple posts the day
            # Guy, Dec 13 ("the gray downloads bar (estimated) should show for yesterday too until Apple catches up"): Apple's sales total posts a day
            # before its by-source split, so a day with the total but no split shows the total as the gray bar (exact, no "~")
            "estx": [(d not in dlx and INSTALLS.get(d) is not None) for d in alld]}
    ES = [("ads", "Ads (AdMob)", "#1E9E55"), ("iap", "Purchases (App Store)", "#2A78D6")]
    sw = lambda c: f"<svg width='10' height='10'><rect width='10' height='10' rx='2' fill='{c}'/></svg>"
    legend = ("".join(f"<span class='lg'>{sw(c)}{l} <b class='lgn' data-k='dl_{k}'>{sum(data['dl_' + k]):,}</b></span>" for k, l, c in src)
              + "<br>" + "".join(f"<span class='lg'>{sw(c)}{l} <b class='lgn' data-k='{k}' data-usd='1'>${sum(data[k]):,.2f}</b></span>" for k, l, c in ES))
    js = """<script>window.SRCCHART = () => { const X = __DATA__, cv = document.getElementById('srcc'); if (!cv || !window.Chart || Chart.getChart(cv)) return;   // started by the main chart script (the password page writes this page in after 'load' has fired)
 const dark = matchMedia('(prefers-color-scheme: dark)').matches, grid = dark ? '#2c2c2a' : '#e1e0d9', muted = '#898781', n = v => (v || 0).toLocaleString(), usd = v => '$' + (v || 0).toFixed(2);   // Guy, Dec 15: two decimals everywhere (only today's top-card Earned keeps three)
 const html = i => { const dall = X.src.reduce((a, s) => a + X['dl_' + s.k][i], 0), t = X.ads[i] + X.iap[i];
  const rows = X.src.filter(s => X['dl_' + s.k][i]).sort((a, b) => X['dl_' + b.k][i] - X['dl_' + a.k][i]);   // Guy, Nov 6: most to least, no 0-download sources
  let h = `<div class="ctt-h">${SOFAR(X.full[i])}</div><div class="ctt-y">${X.hasdl[i] ? n(dall) + ' download' + (dall === 1 ? '' : 's') : X.est[i] != null ? (X.estx[i] ? n(X.est[i]) + ' download' + (X.est[i] === 1 ? '' : 's') + ' (Apple hasn’t posted where they came from yet)' : '~' + n(X.est[i]) + ' download' + (X.est[i] === 1 ? '' : 's') + ' (estimate, Apple hasn’t posted the day)') : 'Downloads not posted by Apple yet'} · ${usd(t)} earned</div>`;
  if (dall) h += '<div class="rtt-bar">' + rows.map(s => `<i style="width:${X['dl_' + s.k][i] / dall * 100}%;background:${s.c}"></i>`).join('') + '</div>';
  rows.forEach(s => { const d = X['dl_' + s.k][i]; h += `<div class="ctt-r"><i style="background:${s.c}"></i>${s.l}: ${n(d)} download${d === 1 ? '' : 's'} (${Math.round(d / dall * 100)}%)</div>`; });
  h += `<div class="ctt-sep"></div><div class="ctt-r"><i style="background:#1E9E55"></i>Ads (AdMob): ${usd(X.ads[i])}</div>`;
  h += `<div class="ctt-r"><i style="background:#2A78D6"></i>Purchases (App Store): ` + (X.posted[i] ? usd(X.iap[i]) + (X.n[i] ? ` · ${X.n[i]} purchase${X.n[i] === 1 ? '' : 's'}` : '') : 'not posted by Apple yet' + (X.n[i] ? ` · ${X.n[i]} purchase${X.n[i] === 1 ? '' : 's'} (RevenueCat)` : '')) + '</div>';
  if (X.spend[i] != null) h += `<div class="ctt-sep"></div><div class="ctt-r"><i style="background:#E8A23A"></i>Google Ads spend: $${X.spend[i].toFixed(2)}</div>` + (X.dl_ads[i] ? `<div class="ctt-r"><i style="background:#E8A23A"></i>Cost per install: $${(X.spend[i] / X.dl_ads[i]).toFixed(2)} (${X.dl_ads[i]} from ads)</div>` : '') + (X.gfo && X.gfo[i] ? `<div class="ctt-r"><i style="background:#E8A23A"></i>Google Ads players (Google's count): ${X.gfo[i]} installs, ${X.gl5[i]} won level 5</div>` : '');   // Guy, Nov 29: cost per install on its own line at the bottom; Dec 17 ("Yes, switch it"): Google's own ad-player count (GA4 can't tag iOS Google Ads installs)
  const M = X.meta[i]; if (M && (M.spend || M.clicks || M.installs)) h += `<div class="ctt-r"><i style="background:#1877F2"></i>Meta ads: $${M.spend.toFixed(2)} · ${n(M.clicks)} click${M.clicks === 1 ? '' : 's'} · ${n(M.installs)} install${M.installs === 1 ? '' : 's'} (Meta's count)</div>`;   // Guy, Nov 1
  return h; };
 const tt = ({chart: ch, tooltip: t}) => { let el = ch.canvas.parentNode.querySelector('.ctt');
  if (!el) { el = document.createElement('div'); el.className = 'ctt'; ch.canvas.parentNode.appendChild(el); }
  if (!t.opacity || !t.dataPoints.length) { el.style.opacity = 0; return; }
  el.innerHTML = html(t.dataPoints[0].dataIndex + (ch.$off || 0)); el.style.opacity = 1;
  const W = ch.canvas.parentNode.clientWidth, w = el.offsetWidth, hh = el.offsetHeight;
  let x = t.caretX + 16; if (x + w > W) x = t.caretX - w - 16; if (x < 0) x = Math.max(0, (W - w) / 2);
  el.style.left = x + 'px'; el.style.top = Math.max(0, Math.min(t.caretY - hh / 2, ch.canvas.clientHeight - hh)) + 'px'; };
 const ds = X.src.map(s => ({label: s.l, data: X['dl_' + s.k], backgroundColor: s.c, stack: 'dl', yAxisID: 'y', barPercentage: .74, maxBarThickness: 18}))
  .concat([{label: 'Estimate (not posted)', data: X.est, backgroundColor: dark ? 'rgba(255,255,255,.22)' : 'rgba(0,0,0,.16)', stack: 'dl', yAxisID: 'y', barPercentage: .74, maxBarThickness: 18}])
  .concat([{label: 'Ads (AdMob)', data: X.ads, backgroundColor: '#1E9E55', stack: 'er', yAxisID: 'y2', barPercentage: 1.1, maxBarThickness: 26}, {label: 'Purchases (App Store)', data: X.iap, backgroundColor: '#2A78D6', stack: 'er', yAxisID: 'y2', barPercentage: 1.1, maxBarThickness: 26}]);
 const ch = new Chart(cv, {type: 'bar', data: {labels: X.labels, datasets: ds},
  options: {responsive: true, maintainAspectRatio: false, animation: false, interaction: {mode: 'index', intersect: false}, datasets: {bar: {categoryPercentage: .8, barPercentage: .92}},
   plugins: {legend: {display: false}, tooltip: {enabled: false, external: tt}},
   scales: {x: {stacked: true, grid: {display: false}, ticks: {color: muted, maxRotation: 0, autoSkip: true, font: {size: 12}, callback(v) { return window.TWO ? TWO(this.getLabelForValue(v)) : this.getLabelForValue(v); }}},
    y: {stacked: true, beginAtZero: true, grid: {color: grid}, ticks: {color: muted, precision: 0, callback: v => v.toLocaleString()}, title: {display: true, text: 'Downloads', color: muted}},
    y2: {stacked: true, beginAtZero: true, position: 'right', grid: {display: false}, ticks: {color: '#1E9E55', precision: 0, callback: v => '$' + Math.round(v)}, title: {display: true, text: 'Earned (USD)', color: '#1E9E55'}}}}});
 const sum = (a, i0, i1) => a.slice(i0, i1).reduce((p, v) => p + (v || 0), 0);
 const box = document.getElementById('rngs'), lab = document.getElementById('rngsl'), N = X.labels.length, win = matchMedia('(max-width:700px)').matches ? 8 : 14;
 if (box && N > win) {   // Guy, Nov 16: same drag bar as the views chart (14 days on a computer, 8 on a phone)
  box.hidden = false; lab.hidden = false;
  const tot = X.labels.map((_, i) => X.src.reduce((a, s) => a + X['dl_' + s.k][i], 0)), w = box.querySelector('.rng-w'), c2 = box.querySelector('.rng-c'), L = lab.children, mx = Math.max(1, ...tot), FULL = ch.data.datasets.map(d => d.data.slice());
  const draw = () => { const r = devicePixelRatio || 1, W = box.clientWidth, H = box.clientHeight; c2.width = W * r; c2.height = H * r; const x = c2.getContext('2d'); x.scale(r, r);
   const bw = W / N; x.fillStyle = dark ? 'rgba(255,255,255,.22)' : 'rgba(0,0,0,.16)'; tot.forEach((v, i) => { const h = Math.max(1, (H - 8) * v / mx); x.fillRect(i * bw + bw * .2, H - 4 - h, bw * .6, h); }); };
  ch.options.scales.y.max = ch.scales.y.max; ch.options.scales.y2.max = ch.scales.y2.max;   // lock both axes to the full range so sliding never rescales
  let s = N - win;
  const set = v => { s = Math.max(0, Math.min(N - win, Math.round(v))); w.style.left = (100 * s / N) + '%'; w.style.width = (100 * win / N) + '%';
   L[0].textContent = X.labels[s]; L[1].textContent = X.labels[s + win - 1]; ch.$off = s;
   ch.data.labels = X.labels.slice(s, s + win); ch.data.datasets.forEach((d, i) => d.data = FULL[i].slice(s, s + win)); ch.stop(); ch.update('none');
   document.querySelectorAll('#lgs-src .lgn').forEach(b => { const v = sum(X[b.dataset.k], s, s + win); b.textContent = b.dataset.usd ? usd(v) : n(v); }); };
  set(s); draw(); addEventListener('resize', draw);
  let x0 = null, s0 = 0;
  box.addEventListener('pointerdown', e => { e.preventDefault(); box.setPointerCapture(e.pointerId); const bw = box.clientWidth / N;
   if (e.target.closest('.rng-w')) { x0 = e.clientX; s0 = s; box.classList.add('drag'); } else set((e.clientX - box.getBoundingClientRect().left) / bw - win / 2); });
  box.addEventListener('pointermove', e => { if (x0 == null) return; const ns = Math.round(s0 + (e.clientX - x0) / (box.clientWidth / N)); if (ns !== s) set(ns); });
  const up = () => { x0 = null; box.classList.remove('drag'); }; box.addEventListener('pointerup', up); box.addEventListener('pointercancel', up); }
 const hide = () => { const el = cv.parentNode.querySelector('.ctt'); if (el) el.style.opacity = 0; ch.tooltip.setActiveElements([], {x: 0, y: 0}); ch.update('none'); };
 document.addEventListener('touchstart', e => { if (e.target !== cv) hide(); }, {passive: true}); }; </script>""".replace("__DATA__", json.dumps(data))
    rng = "<div class='rng' id='rngs' hidden><canvas class='rng-c'></canvas><div class='rng-w'><i></i><i></i></div></div><div class='rng-l' id='rngsl' hidden><span></span><span></span></div>"
    return (f"<h2 class='sh' id='sec-sources'>Downloads and earnings by day</h2><div class='lgs' id='lgs-src' style='margin-top:6px'>{legend}</div><div class='chart' style='height:320px'><canvas id='srcc' role='img' aria-label='Per day: App Store downloads by source (left bar) and earnings, AdMob ads and App Store purchases (right bar)'></canvas></div>{rng}{js}")


def search_section(est=None, today=None):
    """Guy, Nov 17: App Store search, times shown (gray dotted, light gray fill, left axis) vs downloads from search
    (solid blue, light blue fill, right axis), with a projection through today + 3 days (Guy, Dec 14; was the next Sunday). Projection: each day = the same weekday
    last week; low = no growth, high = last week's growth (Mon-Sat and Sunday grown separately), line = halfway;
    downloads = times shown x last 7 days' download rate."""
    SS = json.load(open(SSPLIT)) if os.path.exists(SSPLIT) else {}
    imp = {d: v["imp"] for d, v in SS.items() if v.get("imp")}
    if len(imp) < 15:
        return ""
    # Guy, Dec 12 ("review every metric"): downloads from search = the Sources chart's search (+ its Social est. part, which is search too),
    # Apple's sales-report total split by source shares; Apple's raw analytics count only where the day isn't in the sales report
    dl = {d: (src_split(d)["search"] if d in ASCSRC and any(k.startswith("dl_") for k in ASCSRC[d]) else v.get("dl", 0)) for d, v in SS.items() if v.get("imp")}
    for d, r in ASCSRC.items():   # days Apple has downloads for but no search impressions yet (e.g. yesterday)
        if d not in dl and any(k.startswith("dl_") for k in r):
            dl[d] = src_split(d)["search"]
    D = lambda x: dt.date.fromisoformat(x)
    last = max(imp)
    day = lambda d, k: (D(d) + dt.timedelta(days=k)).isoformat()
    wk1 = [day(last, -i) for i in range(7)]; wk0 = [day(last, -i - 7) for i in range(7)]
    g = lambda days, sun: sum(imp.get(d, 0) for d in days if (D(d).weekday() == 6) == sun)
    gw = (g(wk1, False) / g(wk0, False)) if g(wk0, False) else 1.0
    gs = (g(wk1, True) / g(wk0, True)) if g(wk0, True) else 1.0
    gw, gs = max(1.0, min(gw, 3.0)), max(1.0, min(gs, 3.0))
    rate = sum(dl.get(d, 0) for d in wk1) / max(1, sum(imp.get(d, 0) for d in wk1))
    today = today or dt.date.today()
    end = today + dt.timedelta(days=3)   # Guy, Dec 14: "generate today's estimate and the next three days ... dynamic": rolls forward every run (was: through the next Sunday)
    proj = []
    x = D(last) + dt.timedelta(days=1)
    while x <= end:
        _bk = (x - dt.timedelta(days=7)).isoformat()   # Dec 14 (data check: Sunday 0 vs 2,165): when Apple lags 2+ days the base day is itself projected; use its middle
        b = imp[_bk] if _bk in imp else next((q[2] for q in proj if q[0] == _bk), 0); f = gs if x.weekday() == 6 else gw
        proj.append((x.isoformat(), round(b), round(b * (1 + f) / 2), round(b * f)))
        x += dt.timedelta(days=1)
    days = sorted(imp)[-60:] + [p[0] for p in proj]
    n0 = len(days) - len(proj)

    def expect(d):   # Guy, Nov 20: what the projection said the day before (same method, data up to d-1)
        p = day(d, -1); w1 = [day(p, -i) for i in range(7)]; w0 = [day(p, -i - 7) for i in range(7)]
        if not all(x in imp for x in w0 + w1):
            return None, None
        a, b = g(w1, False), g(w0, False); c, e = g(w1, True), g(w0, True)
        f = max(1.0, min((c / e) if e else 1.0, 3.0)) if D(d).weekday() == 6 else max(1.0, min((a / b) if b else 1.0, 3.0))
        m = imp.get(day(d, -7), 0) * (1 + f) / 2
        return round(m), round(m * sum(dl.get(x, 0) for x in w1) / max(1, sum(imp.get(x, 0) for x in w1)))
    ex = [expect(d) for d in days[:n0]]
    # Guy, Dec 4: "Make this chart dynamically updated" -> "Yes, add estimates". Days after Apple's last search day,
    # through today: downloads from search = Apple's number if posted, else the live download estimate (RevenueCat first
    # opens, refreshed every 30 min) x last 7 days' search share; times shown = those downloads / last 7 days' rate.
    # Apple's real numbers replace these as each day lands.
    sw7 = [d for d in sorted(ASCSRC) if d <= last and any(k.startswith("dl_") for k in ASCSRC[d])][-7:]
    tdl = sum(v for d in sw7 for k, v in ASCSRC[d].items() if k.startswith("dl_"))
    share = sum(ASCSRC[d].get("dl_search", 0) for d in sw7) / tdl if tdl else 0
    gap = [d for d in days[n0:] if D(d) <= today]
    xdl, ximp = {}, {}
    for d in gap:
        a = dl.get(d)
        if a is None and (est or {}).get(d) is not None:
            xdl[d] = round(est[d] * share)
        s_ = a if a is not None else xdl.get(d)
        if s_ is not None and rate:
            ximp[d] = round(s_ / rate)
    def xi(X_, base):   # estimate line, joined to the last real point before it
        out = [X_.get(d) for d in days]
        for i in range(len(days) - 1):
            if out[i] is None and days[i + 1] in X_ and days[i] not in X_:
                out[i] = base.get(days[i])
        return out
    sd = lambda d: D(d).strftime("%-m/%-d")
    pad = lambda: [None] * (n0 - 1)
    data = {"labels": [sd(d) for d in days], "full": [D(d).strftime("%a. %-m/%-d") for d in days],
            "imp": [imp.get(d) for d in days[:n0]] + [None] * len(proj),
            "dl": [dl.get(d) for d in days],
            "lo": pad() + [imp[last]] + [p[1] for p in proj], "mid": pad() + [imp[last]] + [p[2] for p in proj], "hi": pad() + [imp[last]] + [p[3] for p in proj],
            "dlo": pad() + [dl.get(last, 0)] + [round(p[1] * rate) for p in proj], "dmid": pad() + [dl.get(last, 0)] + [round(p[2] * rate) for p in proj],
            "dhi": pad() + [dl.get(last, 0)] + [round(p[3] * rate) for p in proj], "n0": n0,
            "ximp": xi(ximp, imp), "xdl": xi(xdl, dl), "today": today.isoformat() in xdl or today.isoformat() in ximp,
            "tdi": days.index(today.isoformat()) if today.isoformat() in days else -1,
            "eimp": [e[0] for e in ex] + [p[2] for p in proj], "edl": [e[1] for e in ex] + [round(p[2] * rate) for p in proj]}
    P = proj[-1]
    note = (f"Projected {D(P[0]).strftime('%a %-m/%-d')}: about <b>{P[2]:,}</b> times shown and "
            f"<b>{round(P[2] * rate):,}</b> downloads.")   # Guy, Dec 2: range numbers removed
    if gap:   # Guy, Dec 4: live estimates
        ts_ = today.isoformat()
        sofar = xdl.get(ts_, dl.get(ts_))
        note = (f"Apple's search numbers run about 2 days behind; {sd(gap[0])}"
                + (f" to {sd(gap[-1])}" if len(gap) > 1 else "") + " are estimates, updated every 30 minutes"
                + (f" (today so far: <b>~{sofar:,}</b> downloads from search)" if sofar is not None else "") + ". " + note)
    js = """<script>window.SRCHCHART = () => { const X = __DATA__, cv = document.getElementById('srchc'); if (!cv || !window.Chart || Chart.getChart(cv)) return;
 const dark = matchMedia('(prefers-color-scheme: dark)').matches, grid = dark ? '#2c2c2a' : '#e1e0d9', muted = '#898781';
 const L = (o) => Object.assign({pointRadius: 0, pointHoverRadius: 3, tension: .2, spanGaps: false}, o);
 const ds = [
  L({label: 'Times shown', data: X.imp, yAxisID: 'y', borderColor: '#888780', borderDash: [2, 3], borderWidth: 2, backgroundColor: dark ? 'rgba(180,178,169,.15)' : 'rgba(180,178,169,.25)', fill: true}),
  L({label: 'hi', data: X.hi, yAxisID: 'y', borderWidth: 0, fill: false}),
  L({label: 'lo', data: X.lo, yAxisID: 'y', borderWidth: 0, backgroundColor: 'rgba(136,135,128,.15)', fill: '-1'}),
  L({label: 'Times shown (projected)', data: X.mid, yAxisID: 'y', borderColor: '#888780', borderDash: [6, 4], borderWidth: 1.5, fill: false}),
  L({label: 'Downloads', data: X.dl, yAxisID: 'y2', borderColor: '#2a78d6', borderWidth: 2, backgroundColor: 'rgba(42,120,214,.15)', fill: true}),
  L({label: 'dhi', data: X.dhi, yAxisID: 'y2', borderWidth: 0, fill: false}),
  L({label: 'dlo', data: X.dlo, yAxisID: 'y2', borderWidth: 0, backgroundColor: 'rgba(42,120,214,.12)', fill: '-1'}),
  L({label: 'Downloads (projected)', data: X.dmid, yAxisID: 'y2', borderColor: '#2a78d6', borderDash: [6, 4], borderWidth: 1.5, fill: false}),
  L({label: 'Times shown (estimated)', data: X.ximp, yAxisID: 'y', borderColor: '#b4b2a9', borderWidth: 2, pointRadius: c => X.ximp[c.dataIndex] != null && c.dataIndex >= X.n0 ? 3 : 0, pointBackgroundColor: '#b4b2a9', fill: false}),
  L({label: 'Downloads (estimated)', data: X.xdl, yAxisID: 'y2', borderColor: '#7aaae6', borderWidth: 2, pointRadius: c => X.xdl[c.dataIndex] != null && c.dataIndex >= X.n0 ? 3 : 0, pointBackgroundColor: '#7aaae6', fill: false})];
 const n = v => v == null ? '-' : Math.round(v).toLocaleString();   // Guy, Nov 20: pop-up = table, Actual vs Expected
 const html = i => `<div class="ctt-h">${SOFAR(X.full[i])}</div><div class="stt"><span></span><small>Actual</small><small>Expected</small>`
  + `<span><i style="background:#c9c8c2"></i>Times shown</span><b>${X.imp[i] != null ? n(X.imp[i]) : (i >= X.n0 && X.ximp[i] != null ? '~' + n(X.ximp[i]) : '-')}</b><b>${n(X.eimp[i])}</b>`
  + `<span><i style="background:#2a78d6"></i>Downloads</span><b>${i < X.n0 || X.dl[i] != null ? n(X.dl[i]) : (X.xdl[i] != null ? '~' + n(X.xdl[i]) : '-')}</b><b>${n(X.edl[i])}</b></div>`
  + (i >= X.n0 && (X.ximp[i] != null || X.xdl[i] != null) ? `<div class="ctt-n" style="font-size:12px;opacity:.75;margin-top:4px">~ = estimate${i === X.tdi ? ', today so far' : ''}; Apple's number replaces it</div>` : '');
 const tt = ({chart: c, tooltip: t}) => { let el = c.canvas.parentNode.querySelector('.ctt');
  if (!el) { el = document.createElement('div'); el.className = 'ctt'; c.canvas.parentNode.appendChild(el); }
  if (!t.opacity || !t.dataPoints.length) { el.style.opacity = 0; return; }
  el.innerHTML = html(t.dataPoints[0].dataIndex + (c.$off || 0)); el.style.opacity = 1;
  const W = c.canvas.parentNode.clientWidth, w = el.offsetWidth, hh = el.offsetHeight;
  let x = t.caretX + 16; if (x + w > W) x = t.caretX - w - 16; if (x < 0) x = Math.max(0, (W - w) / 2);
  el.style.left = x + 'px'; el.style.top = Math.max(0, Math.min(t.caretY - hh / 2, c.canvas.clientHeight - hh)) + 'px'; };
 const ch = new Chart(cv, {type: 'line', data: {labels: X.labels, datasets: ds},
  options: {responsive: true, maintainAspectRatio: false, animation: false, interaction: {mode: 'index', intersect: false},
   plugins: {legend: {display: false}, tooltip: {enabled: false, external: tt}},
   scales: {x: {grid: {display: false}, ticks: {color: muted, maxRotation: 0, autoSkip: true, font: {size: 12}, callback(v) { return window.TWO ? TWO(this.getLabelForValue(v)) : this.getLabelForValue(v); }}},
    y: {beginAtZero: true, grid: {color: grid}, ticks: {color: muted, precision: 0, callback: v => Math.round(v).toLocaleString()}, title: {display: true, text: 'Times shown', color: muted}},
    y2: {beginAtZero: true, position: 'right', grid: {display: false}, ticks: {color: '#2a78d6', precision: 0}, title: {display: true, text: 'Downloads', color: '#2a78d6'}}}}});
 document.addEventListener('touchstart', e => { if (e.target !== cv) { const el = cv.parentNode.querySelector('.ctt'); if (el) el.style.opacity = 0; ch.tooltip.setActiveElements([], {x: 0, y: 0}); ch.update('none'); } }, {passive: true});
 if (window.RANGE) RANGE(ch, X.labels, X.labels.map((_, i) => X.imp[i] != null ? X.imp[i] : X.mid[i]), document.getElementById('rngh'), document.getElementById('rnghl')); }; </script>""".replace("__DATA__", json.dumps(data))
    sw = lambda st: f"<svg width='16' height='10'><line x1='0' y1='5' x2='16' y2='5' stroke-width='2' {st}/></svg>"
    s1, s2, s3 = sw("stroke='#888780' stroke-dasharray='2 3'"), sw("stroke='#2a78d6'"), sw("stroke='#2a78d6' stroke-dasharray='6 4' opacity='.7'")
    s4 = sw("stroke='#7aaae6'")
    legend = (f"<span class='lg'>{s1}Times shown in search (left)</span><span class='lg'>{s2}Downloads from search (right; = Search + Social est. in the chart above)</span>"
              f"<span class='lg'>{s4}Estimated (until Apple posts)</span><span class='lg'>{s3}Projected</span>")
    return (f"<h2 class='sh' id='sec-search'>App Store search</h2><div class='lgs' style='margin-top:6px'>{legend}</div>"
            f"<div class='chart' style='height:300px'><canvas id='srchc' role='img' aria-label='App Store search: times shown and downloads per day, with a projection through the next 3 days'></canvas></div>{RNG('rngh')}"
            f"<p class='sub' style='margin:4px 0 14px'>{note}</p>{js}")


def views_section():
    """Guy, Dec 14: "Add the App Store views chart to the Social Report. This is great news. It's moving in the right direction."
    = App Store Connect > Analytics > Metrics > App Store: Impressions (Unique Devices), by date, all sources (UTC days).
    Apple's Analytics Reports API drops small rows (privacy), so it shows about half of this; the numbers come from the
    App Store Connect page itself, read in Guy's Chrome into asc-impressions-cache.json (one value per day, newest read wins)."""
    f = os.path.join(HERE, "asc-impressions-cache.json")
    V = (json.load(open(f)).get("days") or {}) if os.path.exists(f) else {}
    if len(V) < 7:
        return ""
    days = sorted(V)[-60:]; D = lambda x: dt.date.fromisoformat(x)
    vals = [V[d] for d in days]
    avg = [round(sum(vals[max(0, i - 6):i + 1]) / len(vals[max(0, i - 6):i + 1])) if i >= 6 else None for i in range(len(vals))]
    w1 = sum(vals[-7:]); w0 = sum(vals[-14:-7]) if len(vals) >= 14 else 0
    data = {"labels": [f"{D(d).month}/{D(d).day}" for d in days], "full": [D(d).strftime("%a. %-m/%-d") for d in days], "v": vals, "avg": avg}
    js = """<script>window.VIEWSCHART = () => { const X = __DATA__, cv = document.getElementById('viewsc'); if (!cv || !window.Chart || Chart.getChart(cv)) return;   // Guy, Dec 21: same look as the other charts (lines + fill, two-line dates, table pop-up, drag bar)
 const dark = matchMedia('(prefers-color-scheme: dark)').matches, grid = dark ? '#2c2c2a' : '#e1e0d9', muted = '#898781';
 const L = (o) => Object.assign({pointRadius: 0, pointHoverRadius: 3, tension: .2, spanGaps: false}, o);
 const ds = [L({label: 'Views', data: X.v, borderColor: '#2a78d6', borderWidth: 2, backgroundColor: 'rgba(42,120,214,.15)', fill: true}),
  L({label: '7-day average', data: X.avg, borderColor: '#888780', borderDash: [2, 3], borderWidth: 2, fill: false})];
 const n = v => v == null ? '-' : Math.round(v).toLocaleString();
 const html = i => `<div class="ctt-h">${SOFAR(X.full[i])}</div><div class="stt" style="grid-template-columns:auto auto"><span><i style="background:#2a78d6"></i>Views</span><b>${n(X.v[i])}</b>`
  + `<span><i style="background:#c9c8c2"></i>7-day average</span><b>${n(X.avg[i])}</b></div>`;
 const tt = ({chart: c, tooltip: t}) => { let el = c.canvas.parentNode.querySelector('.ctt');
  if (!el) { el = document.createElement('div'); el.className = 'ctt'; c.canvas.parentNode.appendChild(el); }
  if (!t.opacity || !t.dataPoints.length) { el.style.opacity = 0; return; }
  el.innerHTML = html(t.dataPoints[0].dataIndex + (c.$off || 0)); el.style.opacity = 1;
  const W = c.canvas.parentNode.clientWidth, w = el.offsetWidth, hh = el.offsetHeight;
  let x = t.caretX + 16; if (x + w > W) x = t.caretX - w - 16; if (x < 0) x = Math.max(0, (W - w) / 2);
  el.style.left = x + 'px'; el.style.top = Math.max(0, Math.min(t.caretY - hh / 2, c.canvas.clientHeight - hh)) + 'px'; };
 const ch = new Chart(cv, {type: 'line', data: {labels: X.labels, datasets: ds},
  options: {responsive: true, maintainAspectRatio: false, animation: false, interaction: {mode: 'index', intersect: false},
   plugins: {legend: {display: false}, tooltip: {enabled: false, external: tt}},
   scales: {x: {grid: {display: false}, ticks: {color: muted, maxRotation: 0, autoSkip: true, font: {size: 12}, callback(v) { return window.TWO ? TWO(this.getLabelForValue(v)) : this.getLabelForValue(v); }}},
    y: {beginAtZero: true, grid: {color: grid}, ticks: {color: muted, precision: 0, callback: v => Math.round(v).toLocaleString()}, title: {display: true, text: 'Views', color: muted}}}}});
 document.addEventListener('touchstart', e => { if (e.target !== cv) { const el = cv.parentNode.querySelector('.ctt'); if (el) el.style.opacity = 0; ch.tooltip.setActiveElements([], {x: 0, y: 0}); ch.update('none'); } }, {passive: true});
 if (window.RANGE) RANGE(ch, X.labels, X.v, document.getElementById('rngv'), document.getElementById('rngvl')); }; </script>""".replace("__DATA__", json.dumps(data))
    sw = lambda st: f"<svg width='16' height='10'><line x1='0' y1='5' x2='16' y2='5' stroke-width='2' {st}/></svg>"
    legend = (f"<span class='lg'>{sw("stroke='#2a78d6'")}Views per day</span>"
              f"<span class='lg'>{sw("stroke='#888780' stroke-dasharray='2 3'")}7-day average</span>")
    ch = (f" Last 7 days: <b>{w1:,}</b> vs <b>{w0:,}</b> the 7 days before ({(w1 - w0) / w0 * 100:+.0f}%)." if w0 else "")
    note = f"Times the game was shown anywhere on the App Store (search, browse, ads), one per device per day. Apple's numbers, UTC days, through {D(days[-1]):%b} {D(days[-1]).day}.{ch}"
    return (f"<h2 class='sh' id='sec-views'>App Store views</h2><div class='lgs' style='margin-top:6px'>{legend}</div>"
            f"<div class='chart' style='height:280px'><canvas id='viewsc' role='img' aria-label='App Store views (unique devices) per day'></canvas></div>{RNG('rngv')}"
            f"<p class='sub' style='margin:4px 0 14px'>{note}</p>{js}")


def game_section():
    """Guy, Nov 2: game stats from Firebase / GA4 (builds 1.3.1+ only): players, furthest level, win rate, ads, Super Stir /
    Super Solve and purchases, with a furthest-level funnel (where players stop) and players per day."""
    G = GAME
    if not G.get("versions"):
        return ""
    today = dt.date.today()
    days = [(today - dt.timedelta(days=i)).isoformat() for i in range(59, -1, -1)]   # Guy, Nov 16: up to 60 days; the drag bar shows 14 (8 on a phone)
    D = {d: G.get("daily", {}).get(d, {}) for d in days}
    days = [d for d in days if d >= "2026-11-01"] or days[-1:]   # 1.3.1 went live Nov 1
    D = {d: D[d] for d in days}
    # Guy, Dec 13 (data check: chart 64 vs card 65 yesterday, 39 vs 40 today): the chart's day count and the card were two GA4 questions asked minutes
    # apart while late events still arrive; today's and yesterday's bars now take the Active players card's own Firebase count (one number)
    for _pk, _pd in (("today", today), ("yest", today - dt.timedelta(days=1))):
        _tp = (((G.get("tiles") or {}).get("all") or {}).get(_pk + "|all") or {}).get("players")
        if _tp is not None and _pd.isoformat() in D:
            D[_pd.isoformat()] = {**D[_pd.isoformat()], "players": _tp + (D[_pd.isoformat()].get("late") or 0)}   # Dec 14 (9 vs 13): keep the RevenueCat first opens added at load, like the card
    while len(days) > 1 and not D[days[0]]:   # start at the first day with data
        days.pop(0)
    W, P = G.get("week", {}), G.get("week", {}).get("players", 0)
    per = lambda n, k=1: f"{n / P * k:.1f}" if P else "—"
    MIN = 20   # Guy, Nov 2: always show the real numbers; under 20 players a tile just notes the small sample
    few = lambda n, what="player": f" ({n:,} {what}{'' if n == 1 else 's'} so far)" if n < MIN else ""
    rc = {int(k): v for k, v in G.get("reach", {}).items()}   # level -> different players who reached it or beyond
    lv = sorted(rc)
    reached = lambda s: next((rc[k] for k in lv if k >= s), 0)
    mp = rc[lv[0]] if lv else 0
    avg = sum(k * (rc[k] - (rc[lv[i + 1]] if i + 1 < len(lv) else 0)) for i, k in enumerate(lv)) / mp if mp else 0
    half = max((k for k in lv if rc[k] * 2 >= mp), default=0)
    A = G.get("all", {})
    oc = G.get("outcome", {}); on = sum(oc.values())
    kd = G.get("kind", {})
    MV = G.get("moves") or {}
    mo, mw, mwp = (MV.get("rewarded_offer_shown") or [0, 0])[0], (MV.get("rewarded_watched") or [0, 0])[0], (MV.get("rewarded_watched") or [0, 0])[1]
    SH, SHN = G.get("shares") or {}, {"invite": "invites", "team": "team invites", "result": "win results", "challenge": "challenges", "clip": "solve clips", "other": "other"}
    e = html.escape

    RGS = G.get("periods") or {}
    PERS = [("today", "Today"), ("yest", "Yesterday")] + ([("d3", "Last 3 days")] if "d3" in RGS else []) + [("d7", "Last 7 days"), ("month", "This month"), ("last", "Last month")]   # Guy, Nov 25: third drop-down. Dec 28: + Last 3 days (once the saved game stats have it)

    def rw_pop(B, inc=0.0, per_ad=None, amv=None):   # Guy, Nov 27: the Reward videos card opens this table: videos by type, offers, income. Dec 2: income = AdMob's rewarded earnings (every ad network), split by videos shown per type
        T = dict(B.get("rwtype") or {})
        name = lambda t: "Unknown" if t in ("", "(not set)") else t.replace("_", " ").capitalize()
        mis = lambda v: v[3] if len(v) > 3 else 0   # Guy, Nov 29: missed videos column
        shown = sum(v[2] for v in T.values())
        # each type: videos the game says it showed x AdMob's average per reward video; the rest = AdMob paid, but the game hasn't sent which videos yet (its events come in late)
        money = {t: min(inc * v[2] / shown, per_ad * v[2]) if per_ad is not None else inc * v[2] / shown for t, v in T.items()} if shown else {}
        if inc - sum(money.values()) >= 0.005:
            money["~"] = inc - sum(money.values())
        rows = sorted(((t, v) for t, v in T.items() if v[0] or v[1] or v[2] or mis(v)), key=lambda x: (-x[1][0], -money.get(x[0], 0), -x[1][1], x[0]))
        usd = lambda v: f"${v:,.2f}" if v >= 0.005 or v == 0 else "&lt;$0.01"
        tw, to, tm = sum(v[0] for v in T.values()), sum(v[1] for v in T.values()), sum(mis(v) for v in T.values())
        # Guy, Dec 11 ("Reward videos doesn't add up correctly"): income follows videos SHOWN (what AdMob pays for), so Shown is its own column; the Not sent row carries AdMob's extra videos so Shown adds up to the card
        ns = amv - shown if amv is not None and amv > shown else 0
        body = "".join(f"<tr><td class='cmnm'>{e(name(t))}</td><td class='cmnn'>{v[0]:,}</td><td class='cmnn'>{v[2]:,}</td><td class='cmnn'>{v[1]:,}</td><td class='cmnn'>{mis(v):,}</td><td class='cmnn'>{usd(money.get(t, 0))}</td></tr>" for t, v in rows)
        if "~" in money or ns:
            body += f"<tr><td class='cmnm'>Not sent by the game yet</td><td class='cmnn'>—</td><td class='cmnn'>{f'{ns:,}' if ns else '—'}</td><td class='cmnn'>—</td><td class='cmnn'>—</td><td class='cmnn'>{usd(money.get('~', 0))}</td></tr>"
        return ("<table class='cmnt rwtab'><tr class='rwh'><td class='cmnm'><b>Type</b></td><td class='cmnn'>Watched</td><td class='cmnn'>Shown</td><td class='cmnn'>Offers</td><td class='cmnn'>Missed</td><td class='cmnn'>Income</td></tr>" + body
                + f"<tr class='rwtot'><td class='cmnm'><b>Total</b></td><td class='cmnn'>{tw:,}</td><td class='cmnn'>{shown + ns:,}</td><td class='cmnn'>{to:,}</td><td class='cmnn'>{tm:,}</td><td class='cmnn'>{usd(sum(money.values()))}</td></tr></table>"
                + (f"<p class='cmne'>Shown adds up to the card's AdMob count: {amv:,}. The game's own reports arrive a day or two late; until then those videos sit in Not sent by the game yet.</p>" if amv is not None else "")
                + "<p class='cmne'>Shown = a video played and AdMob paid for it. Watched = played to the end and the reward was earned. Missed = tapped, but no video could load or play. Income = AdMob's reward-video earnings for these days (every ad network, AdMob's own day), each row = Shown × AdMob's average per video.</p>") if T or money else "<p class='cmne'>No reward videos yet.</p>"
    def lv_pop(B):   # Guy, Nov 28: the Typical furthest level card opens players grouped by furthest level reached
        G_ = B.get("grp") or []
        if not G_ or not G_[0]:
            return "<p class='cmne'>No players yet.</p>"
        GB = [1, 6, 11, 16, 21, 31, 51, 101]
        nm = lambda i: f"{GB[i]}+" if i == len(GB) - 1 else f"{GB[i]}–{GB[i + 1] - 1}"
        cnt = [max(0, G_[i] - (G_[i + 1] if i + 1 < len(G_) else 0)) for i in range(len(GB))]
        tot = sum(cnt); mx = max(cnt) or 1
        body = "".join(f"<tr class='lvr'><td class='cmnm'>Levels {nm(i)}</td><td class='cmnn'>{c:,}</td><td class='cmnn'>{'&lt;1' if 0 < c / tot * 100 < 0.5 else f'{c / tot * 100:.0f}'}%</td><td class='lvb'><i style='width:{c / mx * 100:.0f}%'></i></td></tr>" for i, c in enumerate(cnt))
        return ("<table class='cmnt rwtab'><tr class='rwh'><td class='cmnm'><b>Furthest level</b></td><td class='cmnn'>Players</td><td class='cmnn'>Share</td><td class='lvb'></td></tr>" + body
                + f"<tr class='rwtot'><td class='cmnm'><b>Total</b></td><td class='cmnn'>{tot:,}</td><td class='cmnn'>100%</td><td></td></tr></table>"
                + "<p class='cmne'>Each player counts once, in the group of the highest level they reached. Same players and days as the card.</p>")
    def tbl(head, rows, tot=None, note=""):   # Guy, Nov 28: "make all the cards in that area clickable": one table per card pop-up
        h = "<tr class='rwh'>" + "".join(f"<td class='{'cmnm' if i == 0 else 'cmnn'}'>{'<b>' + x + '</b>' if i == 0 else x}</td>" for i, x in enumerate(head)) + "</tr>"
        rr = "".join("<tr class='pr'>" + "".join(f"<td class='{'cmnm' if i == 0 else 'cmnn'}'>{x}</td>" for i, x in enumerate(r)) + "</tr>" for r in rows)
        tt = ("<tr class='rwtot'>" + "".join(f"<td class='{'cmnm' if i == 0 else 'cmnn'}'>{'<b>' + x + '</b>' if i == 0 else x}</td>" for i, x in enumerate(tot)) + "</tr>") if tot else ""
        return (f"<table class='cmnt rwtab'>{h}{rr}{tt}</table>" if rows else "<p class='cmne'>Nothing to show for these days yet.</p>") + (f"<p class='cmne'>{note}</p>" if note else "")
    P_ = lambda a, b: f"{a / b * 100:.0f}%" if b else "—"
    P1_ = lambda a, b: f"{a / b * 100:.1f}%" if b else "—"   # Guy, Dec 6: D-x percentages one decimal
    DAY_ = lambda d: dt.date.fromisoformat(d if "-" in d else f"{d[:4]}-{d[4:6]}-{d[6:]}").strftime("%a %b %-d")
    NAME_ = lambda t: "Unknown" if t in ("", "(not set)") else t.replace("_", " ").capitalize()
    GB_ = [1, 6, 11, 16, 21, 31, 51, 101]
    GN_ = lambda i: f"{GB_[i]}+" if i == len(GB_) - 1 else f"{GB_[i]}–{GB_[i + 1] - 1}"

    def days_pop(rows, what, card=None):   # rows [day, new players, did it]; card = the card's [did, new] when it comes from elsewhere (the D-1 badge)
        rows = [r for r in rows if r[1]]
        a, b = sum(r[2] for r in rows), sum(r[1] for r in rows)
        diff = f" The card uses the Retention badge's count ({card[0]:,} of {card[1]:,}), which is figured separately, so it can differ from these days." if card and [a, b] != list(card[:2]) else ""
        return tbl(["Start day", "New players", what, "%"], [[DAY_(r[0]), f"{r[1]:,}", f"{r[2]:,}", P1_(r[2], r[1])] for r in rows], ["Total", f"{b:,}", f"{a:,}", P1_(a, b)], "New players = first day on these versions and played level 1." + diff)

    def win_pop(B):
        g = [[0, 0] for _ in GB_]; oth, ns = [0, 0], [0, 0]
        fw, fn = (B.get("ft") or [0, 0])[:2]
        _f = B.get("ft") or []
        if len(_f) >= 4 and _f[3]:   # Guy, Dec 16: the card = levels won on any try, of levels started
            top = f"<p class='cmne'>The card: <b>{_f[2]:,} of {_f[3]:,}</b> levels won = {P_(_f[2], _f[3])}, any number of tries (a level counts once, won or not). Won on the first try with no paid help: {fw:,}. Players on 1.6.5+ only. The rows below count every try.</p>"
        else:
            top = (f"<p class='cmne'>First try (the card): <b>{fw:,} of {fn:,}</b> levels won first try = {P_(fw, fn)}. First try = won on the first go, no restart, no paid help; players on 1.6.5+ only. The rows below count every try.</p>") if fn else ""
        for k, c in (B.get("winlv") or {}).items():
            lv, oc = k.rsplit("|", 1)
            if oc in ("skip", "", "(not set)"):
                continue
            x = g[max(i for i, v in enumerate(GB_) if v <= int(lv))] if lv.isdigit() and int(lv) >= 1 else ns if lv in ("", "(not set)") else oth
            x[1] += c; x[0] += c if oc == "win" else 0
        # Guy, Dec 9: "Win Rate by Level Type (easy, hard, puzzle, etc)" on top, then "add recipe levels as a type in 1.7.1 ... also account for bonus levels,
        # hard and super hard should be split out. Be thorough": every difficulty row always shown (Hard and Super Hard apart), the special level types
        # the game sends from 1.7.1 (lv_left type, save 837), and the between-level bonus rounds (own events, not level tries)
        KN = {"easy": "Easy", "normal": "Normal", "hard": "Hard", "super": "Super Hard"}
        def part(src, names, other):
            o = {n: [0, 0] for n in names.values()}
            for k, c in (src or {}).items():
                kd, oc = (k.split("|") + [""])[:2]
                if oc in ("skip", "", "(not set)"):
                    continue
                x = o.setdefault(names.get(kd, other), [0, 0]); x[1] += c; x[0] += c if oc == "win" else 0
            return o
        row = lambda n, x: [n, f"{x[0]:,}", f"{x[1]:,}", P_(*x)]
        kg = part(B.get("winkd"), KN, "Type not sent (older versions)")
        kw, kt = sum(x[0] for x in kg.values()), sum(x[1] for x in kg.values())
        top += ("<p class='cmsec'>Win rate by level type</p>" + tbl(["Difficulty", "Wins", "Tries", "Win rate"], [row(n, x) for n, x in kg.items() if n in KN.values() or x[1]], ["Total", f"{kw:,}", f"{kt:,}", P_(kw, kt)],
                "Difficulty = what the game sends with each level try. Same tries as the level table below."))
        TN = {"recipe": "Recipe", "mystery": "Mystery", "lock": "Lock", "ice": "Ice", "plain": "Plain (none of these)"}
        tg = part(B.get("winty"), TN, "Not sent (before 1.7.1)")
        _t17 = sum(x[1] for n, x in tg.items() if n != "Not sent (before 1.7.1)")
        top += ("<p class='cmsec'>Special levels</p>" + tbl(["Type", "Wins", "Tries", "Win rate"], [row(n, x) for n, x in tg.items() if n in TN.values()],
                ["Total (1.7.1+)", f"{sum(x[0] for n, x in tg.items() if n in TN.values()):,}", f"{_t17:,}", P_(sum(x[0] for n, x in tg.items() if n in TN.values()), _t17)],
                "Type = the special level the player got (each is also in its difficulty row above). Sent from 1.7.1 on" + (f"; {tg.get('Not sent (before 1.7.1)', [0, 0])[1]:,} tries on older versions have no type." if tg.get("Not sent (before 1.7.1)", [0, 0])[1] else ".")))
        BN = {"speed_round": "Beaker Blitz", "cork_frenzy": "Cork Frenzy", "slide_round": "Slide &amp; Solve", "bubble_burst": "Bubble Burst", "scratch_ticket": "Scratch-Off"}   # Guy, Jan 1 2027: "this section should include scratch off bonuses" (every ticket pays a prize, so always a win)
        bg = {n: [0, 0, 0] for n in BN.values()}   # wins, rounds with a result (1.7.1+), all rounds
        for k, c in (B.get("bonus") or {}).items():
            en, oc = (k.split("|") + [""])[:2]
            if en not in BN:
                continue
            x = bg[BN[en]]; x[2] += c
            if oc in ("win", "lose"):
                x[1] += c; x[0] += c if oc == "win" else 0
        SK = {"speed": "Beaker Blitz", "rush": "Cork Frenzy", "slide": "Slide &amp; Solve", "burst": "Bubble Burst"}
        sk = {}
        for k, c in (B.get("bonskip") or {}).items():
            sk[SK.get(k, "Beaker Blitz")] = sk.get(SK.get(k, "Beaker Blitz"), 0) + c
        bt = [sum(x[i] for x in bg.values()) for i in range(3)]
        top += ("<p class='cmsec'>Bonus rounds</p>" + tbl(["Round", "Played", "Skipped", "Wins", "Win rate"], [[n, f"{x[2]:,}", f"{sk.get(n, 0):,}" if n not in ("Bubble Burst", "Scratch-Off") else "—", f"{x[0]:,}" if x[1] else "—", P_(x[0], x[1])] for n, x in bg.items()],
                ["Total", f"{bt[2]:,}", f"{sum(sk.values()):,}", f"{bt[0]:,}" if bt[1] else "—", P_(bt[0], bt[1])],
                "The between-level mini games; not level tries, so not in the totals above. Bubble Burst and Scratch-Off have no Skip count. Win = Beaker Blitz and Slide &amp; Solve finished, Cork Frenzy and Bubble Burst earned Bucks, Scratch-Off scratched to the prize. Wins come from 1.7.1 on (win rate counts only those rounds).")
                + "<p class='cmsec'>Win rate by level</p>")
        rows = [[f"Levels {GN_(i)}", f"{w:,}", f"{t:,}", P_(w, t)] for i, (w, t) in enumerate(g) if t] + ([["Events and other", f"{oth[0]:,}", f"{oth[1]:,}", P_(*oth)]] if oth[1] else []) + ([["Level not sent (older versions)", f"{ns[0]:,}", f"{ns[1]:,}", P_(*ns)]] if ns[1] else [])
        tw, tt = sum(x[0] for x in g) + oth[0] + ns[0], sum(x[1] for x in g) + oth[1] + ns[1]
        return top + tbl(["Levels", "Wins", "Tries", "Win rate"], rows, ["Total", f"{tw:,}", f"{tt:,}", P_(tw, tt)], "Tries = every go at a new level: a win, a restart, or leaving it (skips and replays left out), same as the card. First-try wins (no restart, no paid help) come once the next game version sends them.")

    def ad_pop(B, n, inc, whole):   # Dec 2: income = AdMob's earnings by ad type (every ad network), not the game's own values
        kd = B.get("kind") or {}
        nm = {"interstitial": "Between levels", "rewarded": "Reward videos", "rwi": "Between levels (rewarded)", "rewarded_interstitial": "Between levels (rewarded)"}
        ks = sorted(set(kd) | set(inc), key=lambda k: -kd.get(k, 0))
        usd = lambda v: f"${v:,.2f}" if v >= 0.005 or v == 0 else "&lt;$0.01"
        rows = [[e(nm.get(k, NAME_(k))), f"{kd.get(k, 0):,}", f"{kd.get(k, 0) / n:.1f}" if n else "—", usd(inc.get(k, 0))] for k in ks if kd.get(k, 0) or inc.get(k, 0)]
        T = sum(kd.values())
        return tbl(["Type", "Views", "Per player", "Income"], rows, ["Total", f"{T:,}", f"{T / n:.1f}" if n else "—", usd(sum(inc.values()))], ("Views = ads AdMob counted" if whole else "Views = sent by the game (reward videos = finished)") + ". Income = AdMob's earnings for these days (every ad network, AdMob's own day)" + (" in full." if whole else ", this group's share of the ads shown."))

    def sup_pop(B):   # Guy, Nov 28: "By type of use" = the kind the game sends with each use (free, paid, video, daily, pack)
        K = B.get("supk") or {}
        tn = {"super_stir": "Super Stir", "super_solve": "Super Solve"}
        kn = lambda k: "Type not sent" if k in ("", "(not set)") else k.capitalize()
        rows = [[f"{tn[e]} · {kn(k)}", f"{c:,}"] for (e, k), c in sorted(((tuple(x.split("|", 1)), c) for x, c in K.items()), key=lambda x: (x[0][0] != "super_stir", -x[1])) if c and e in tn]
        return tbl(["Type", "Uses"], rows, ["Total", f"{B.get('stir', 0) + B.get('solve', 0):,}"], "Type = what the game sends with each use. Super Stir paid = bought with Bucks or a video. Tutorial uses left out, like the card.")

    def rem_pop(B):
        on, nn, off = (B.get("remind") or [0, 0, 0])[:3]; full = min(B.get("rfull", 0), on)
        rows = [["Full reminders", f"{full:,}", P_(full, nn)], ["Quiet reminders only", f"{on - full:,}", P_(on - full, nn)], ["Turned off", f"{off:,}", P_(off, nn)], ["No answer yet", f"{max(0, nn - on - off):,}", P_(max(0, nn - on - off), nn)]]
        return tbl(["", "New players", "%"], rows, ["New players", f"{nn:,}", "100%" if nn else "—"], "Quiet = Apple's trial (Notification Center only). Each player is in one row: how their reminders stand now.")

    def buy_pop(r):
        pr = {}
        for d, m in MONEY.items():
            if r and r[0] <= d <= r[1]:
                for t, (u, v) in ((m or {}).get("prod") or {}).items():
                    x = pr.setdefault(t, [0, 0.0]); x[0] += u; x[1] += v
        rows = [[e(t), f"{u:,}", f"${v:,.2f}"] for t, (u, v) in sorted(pr.items(), key=lambda x: (-x[1][1], x[0])) if u]
        nd = [d for d in RCTX if r and r[0] <= d <= r[1] and (MONEY.get(d) or {}).get("iap") is None]   # days Apple hasn't posted: RevenueCat's count, the card's number
        rc = sum(RCTX[d] or 0 for d in nd)
        if rc:
            rows.append(["Not posted by Apple yet (RevenueCat)", f"{rc:,}", "—"])
        return tbl(["Product", "Bought", "Proceeds"], rows, ["Total", f"{sum(x[0] for x in pr.values()) + rc:,}", f"${sum(x[1] for x in pr.values()):,.2f}"] if rows else None,
                   "Apple's daily sales report where Apple has posted the day; RevenueCat for days Apple hasn't posted yet (it comes a day late). The total is the card's number. Proceeds = after Apple's cut, in US dollars.")

    def pack_tile(B):   # Guy, Dec 12: "see when players turn off the free color pack preview. So we can figure out if they're popular or not" + "a metric that tracks if they finished the level with color pack trial on"
        P = B.get("pack") or {}
        tk, us, tp = P.get("taps") or {}, P.get("users") or {}, P.get("tp") or {}
        won = lambda v: tp.get(v + "|win", 0)
        left = lambda v: sum(n for x, n in tp.items() if x.startswith(v + "|") and x != v + "|win")
        f1, f0, fn = won("1"), won("0"), won("1") + won("0")
        pl = lambda n: f"{n:,} player{'' if n == 1 else 's'}"
        rows = [["Won with the free pack on", f"{f1:,}" if fn else "—", "—"],
                ["Won with it turned off", f"{f0:,}" if fn else "—", "—"],
                ["Left or skipped with it on", f"{left('1'):,}" if fn or left("1") else "—", "—"],
                ["Left or skipped with it off", f"{left('0'):,}" if fn or left("0") else "—", "—"],
                ["Turned it off", f"{tk.get('off', 0):,}", f"{us.get('off', 0):,}"],
                ["Turned it back on", f"{tk.get('on', 0):,}", f"{us.get('on', 0):,}"],
                ["Opened the shop from the pack", f"{tk.get('shop', 0):,}", f"{us.get('shop', 0):,}"]]
        pop = tbl(["Free color pack levels", "Times", "Players"], rows, None,
                  "A free color pack level lends one locked pack for that level (from level 15, every 4 to 7 levels, Easy and Normal). "
                  "Counted from Dec 12, the day Google Analytics started keeping these fields (earlier days show 0). Won and left: 1.7.3 and newer (the game didn't record the switch at the end of a level before), "
                  "so older versions show —. Left includes skipped levels.")
        return (f"{us.get('off', 0):,}", "Turned free color pack off", f"players · {tk.get('off', 0):,} taps · {pl(us.get('on', 0))} turned it back on", pop, "Free color pack levels")

    INC = {}
    def _inview(view, ver):   # moved up for the cards (same rule as before)
        return _INV(view, ver)
    GCX = gamecards.Cards(G, MONEY, INSTALLS, _usage(), _inview, purch, today, late=(G.get("late") or [None, 0])[1], us_first=USST.get("first") if USST.get("states") else None)   # Guy, Dec 31: new card look and pop-ups (gamecards.py)
    def mk_tiles(view, per, who):   # Guy, Nov 25: "clean up the section to make the cards and data consistent": 12 cards, each = number, name, one short line; every card covers the same players and the same days
        B = ((G.get("tiles") or {}).get(view) or {}).get(per + "|" + who) or {}
        pl = lambda n: f"{n:,} player{'' if n == 1 else 's'}"
        pct = lambda a, b: f"{a / b * 100:.0f}%" if b else "—"
        n = B.get("players", 0); nw = n if who == "new" else B.get("other", 0)
        # Guy, Dec 12 ("Shouldn't active players include the 17 new opens?" -> "Yes"): Today, all versions: Firebase sends new players hours late,
        # RevenueCat sees a first open at once (test builds left out), so the player cards add the first opens Firebase doesn't have yet
        rcx = (G.get("late") or [None, 0])[1] if view == "all" and per == "today" and B else 0   # the same extra as today's bar in Players per day (one number, set at load)
        n += rcx; nw += rcx
        late = f" · {rcx:,} not in Firebase yet" if rcx else ""
        fbn = " so far in Firebase" if rcx else ""   # Guy, Dec 12: today's first opens Firebase hasn't sent have no levels or answers yet; say so where a card counts Firebase's new players only
        mdx = lambda d: dt.date.fromisoformat(d).strftime('%b %-d')

        def ret(k, name):
            v = B.get(k) or [0, 0, None, None]
            if not v[1]:
                return ("—", name, "no new players to count yet")
            a, b = v[2], v[3]
            sp = mdx(a) + ("" if a == b else "–" + dt.date.fromisoformat(b).strftime('%-d' if a[:7] == b[:7] else '%b %-d'))
            return (f"{v[0] / v[1] * 100:.1f}%", name, f"{v[0]:,} of {v[1]:,} new players · started {sp} · {WIL_(v[0], v[1])}", days_pop(B.get(k + "d") or [], "Came back", v[:2] if view == "all" and per == "d7" and RET.get(k) is not None else None), name + " by start day")
        def back_tile():   # Guy, Dec 28: "Replace d28 in this section with returning players percentage (with total new vs returning actual numbers in the sub text)"
            A_ = ((G.get("tiles") or {}).get(view) or {}).get(per + "|all") or {}   # the same card for All players and New players
            k_ = A_.get("back"); a_ = A_.get("players", 0) + rcx; w_ = A_.get("other", 0) + rcx   # active and new = the Active players card's own numbers
            if k_ is None or not a_:
                return ("—", "Returning players", "no players yet" if k_ is not None else "loads with the next game stats", tbl([], []), "Returning and new players")
            x_ = max(0, a_ - k_ - w_)   # first day in these days, but never started level 1: not on the "new" count
            s_ = GCX.share(view, per)   # Guy, Dec 31: share on an average day (was returning / everyone in the period, which drops just because a longer range is picked)
            return (f"{s_:.0f}%" if s_ is not None else f"{k_ / a_ * 100:.1f}%", "Returning players", f"{k_:,} returning · {w_:,} new" + (f" · {x_:,} never started level 1" if x_ else ""),
                    tbl(["Players", "Count", "%"], [["Returning", f"{k_:,}", P1_(k_, a_)], ["New", f"{w_:,}", P1_(w_, a_)]] + ([["New, never started level 1", f"{x_:,}", P1_(x_, a_)]] if x_ else []), ["Active players", f"{a_:,}", "100%"],
                        "Returning = active in these days and first opened the game before them. New = first opened it in these days."), "Returning and new players")
        def us_tile():   # Guy, Dec 29: "add a US players card to the social report"
            A_ = ((G.get("tiles") or {}).get(view) or {}).get(per + "|all") or {}   # the same card for All players and New players, like Returning players
            u_ = A_.get("us"); a_ = A_.get("players", 0) + rcx
            if u_ is None:
                return ("—", "US players", "loads with the next game stats", tbl([], []), "US players")
            n_, k_ = u_; w_ = n_ - k_
            return (f"{n_:,}", "US players", f"{P1_(n_, a_)} of {a_:,} active players · {k_:,} returning" if a_ else "no players yet",
                    tbl(["US players", "Count", "%"], [["Returning", f"{k_:,}", P1_(k_, n_)], ["First day in these days", f"{w_:,}", P1_(w_, n_)]], ["US players", f"{n_:,}", "100%"],
                        "Players in the United States on these days, by where they played. Your own devices and Apple reviewers are left out."), "US players")
        oc = B.get("outcome") or {}; tries = sum(x for k, x in oc.items() if k not in ("skip", "", "(not set)"))
        fw, fn = (B.get("ft") or [0, 0])[:2]   # Guy, Dec 5: first-try win rate once 1.6.5 (171)+ players send first_try; per try before that
        fa, fs = ((B.get("ft") or [])[2:4] + [0, 0])[:2]   # Guy, Dec 16 ("regardless of attempts"): levels won on any try, of levels started
        kd = B.get("kind") or {}; ads = sum(kd.values())
        hf = B.get("half"); l10 = B.get("l10") or [0, 0]; rm = B.get("remind") or [0, 0, 0]; rf = min(B.get("rfull", 0), rm[0]); r = RGS.get(per)
        _bd = [(r[0] and (dt.date.fromisoformat(r[0]) + dt.timedelta(days=i)).isoformat()) for i in range((dt.date.fromisoformat(r[1]) - dt.date.fromisoformat(r[0])).days + 1)] if r else []
        buy = sum(purch(d) or 0 for d in _bd)
        ALLB_ = ((G.get("tiles") or {}).get("all") or {}).get(per + "|all") or {}
        af = {}   # Guy, Dec 2: AdMob [usd, ads shown] by ad type for these days
        for d, m in MONEY.items():
            if r and r[0] <= d <= r[1]:
                for f, (u, c) in ((m or {}).get("adf") or {}).items():
                    x = af.setdefault(f, [0.0, 0]); x[0] += u; x[1] += c
        ac, aa = B.get("adcnt") or {}, ALLB_.get("adcnt") or {}
        inc = {f: v[0] * (1 if B is ALLB_ else (ac.get(f, 0) / aa[f] if aa.get(f) else 0)) for f, v in af.items()}   # a version / new players: their share of the ads the game saw
        whole = B is ALLB_; INC[(view, per, who)] = inc
        rwa = af.get("rewarded") or [0.0, 0]; per_ad = rwa[0] / rwa[1] if rwa[1] else None
        # Guy, Dec 5: "86 active players today and only 6 videos watched" -> Today/Yesterday, all versions + all players: AdMob's videos shown (every network, near real time); GA4's watched events arrive a day or two late
        # Guy, Dec 12 ("review every metric"): every period, not just Today/Yesterday, so the card = the Rewarded videos per day chart = the preview pill
        amv = int(rwa[1]) if whole and who != "new" and r and any(r[0] <= d <= r[1] for d in MONEY) else None
        rwn = amv if amv is not None else kd.get("rewarded", 0)   # the Ad views card's rewarded part = the Reward videos card
        # Guy, Dec 31 (card 300 reward videos, its pop-up 186): all versions, all players: card, pop-up and day chart all count ads the way AdMob does, both types
        kd = {**{k: v for k, v in kd.items() if k != "rewarded"}, "rewarded": rwn} if amv is None else {f: int(v[1]) for f, v in af.items()}
        ads = sum(kd.values()); B = {**B, "kind": kd}
        return [(f"{n:,}", "New players" if who == "new" else "Active players", (f"of {B.get('other', 0) + rcx:,} active players" if who == "new" else f"{nw:,} new") + late,
                 tbl(["Version", "Players"], [[e(k), f"{c:,}"] for k, c in sorted((B.get("curver") or B.get("byver") or {}).items(), key=lambda x: [int(p) if p.isdigit() else 0 for p in x[0].split(".")], reverse=True) if c], None,
                     ("Each player counts once, under the newest version they played in these days." if B.get("curver") else   # Guy, Dec 31: "only count what version they are on now"
                      "A player who used two versions counts under both, so the rows can add up to more than the card.") + (" New-player rows count everyone whose first day was in these days, reinstalls included." if who == "new" else "")), "Players by version"),
                ret("d1", "Day-1 return"), ret("d7", "Day-7 return"), back_tile(), us_tile(),
                ((pct(fa, fs), "Win rate", f"{fa:,} of {fs:,} levels won · any number of tries · 1.6.5+", win_pop(B), "Win rate by level") if fs else
                 (pct(fw, fn), "Win rate", f"{fw:,} of {fn:,} levels won first try · 1.6.5+", win_pop(B), "Win rate by level") if fn else
                 (pct(oc.get("win", 0), tries), "Win rate", f"{oc.get('win', 0):,} of {tries:,} tries · a restart counts as a try" if tries else "no tries yet", win_pop(B), "Win rate by level")),
                (f"{hf[0]}" if hf else "—", "Typical furthest level", f"half of {pl(hf[1])}{fbn} · top player {hf[2]:,}" if hf else "no players yet", lv_pop(B), "Players by furthest level"),
                (pct(*l10), "Reached level 10 on day one", f"{l10[0]:,} of {l10[1]:,} new players{fbn}" if l10[1] else "no new players yet", days_pop(B.get("l10d") or [], "Reached 10"), "Level 10 on day one by start day"),
                (f"{ads / n:.1f}" if n else "—", "Ad views per player", f"{ads - rwn:,} between levels · {rwn:,} rewarded" if n else "no players yet", ad_pop(B, n, inc, whole), "Ads by type"),
                ((f"{amv:,}", "Reward videos watched", f"AdMob count · game sent {B.get('watched', 0):,} so far · of {B.get('offers', 0):,} offers · {B.get('missed', 0):,} missed · {pl(B.get('watchu', 0))}", rw_pop(B, inc.get("rewarded", 0.0), per_ad, amv)) if amv is not None else
                 (f"{B.get('watched', 0):,}", "Reward videos watched", f"of {B.get('offers', 0):,} offers · {B.get('missed', 0):,} missed · {pl(B.get('watchu', 0))}", rw_pop(B, inc.get("rewarded", 0.0), per_ad))),
                (f"{B.get('stir', 0) + B.get('solve', 0) - sum(c for k, c in (B.get('supk') or {}).items() if k.endswith('|magic')):,}", "Super Stir / Solve uses", f"{B.get('stir', 0):,} Stir · {B.get('solve', 0):,} Solve · {pl(B.get('superu', 0))}", sup_pop(B), "Super Stir / Solve by type"),
                (f"{B.get('shares', 0):,}", "Shares", f"by {pl(B.get('shareu', 0))}", tbl(["What was shared", "Shares"], [[e(NAME_(k)), f"{c:,}"] for k, c in sorted((B.get("shkind") or {}).items(), key=lambda x: -x[1]) if c], ["Total", f"{B.get('shares', 0):,}"]), "Shares by type"),
                (f"{buy:,}" if (RCTX or MONEY) else "—", "Purchases", "all versions and players" if (RCTX or MONEY) else "App Store and RevenueCat not loaded", buy_pop(r), "Purchases by product"),
                pack_tile(B),
                (pct(rf, rm[1]), "Full reminders", f"{rf:,} of {rm[1]:,} new players{fbn} · {rm[0] - rf:,} quiet only · {rm[2]:,} turned off" if rm[1] else "no new players yet", rem_pop(B), "Reminders by answer")]   # Guy, Dec 10 ("fix the reminders tile"): was "Reminders on" = full + quiet (83%), though quiet ones make no sound or banner
    _mk = mk_tiles
    def mk_tiles(view, per, who):   # Guy, Dec 25: right after midnight the new day has no game stats yet: a dash, never a 0 or yesterday's number
        T = _mk(view, per, who)
        if not G.get("_dayold") or per != "today":
            return T
        return [x if x[1] in ("Purchases", "Reward videos watched") and x[0] != "0" else ("—", x[1], "today's count is still loading") for x in T]
    def grid(T):   # a 1.6.0+ card (ab_tiles) carries its A/B line as item 3; the rest is unchanged
        o = ""
        for x in T:
            ab = ""
            if len(x) > 3 and str(x[3]).startswith("<i class='gab'>"):
                ab, x = x[3], x[:3] + x[4:]
            o += f"<div class='gt'><b>{e(x[0])}</b><span>{e(x[1])}</span><small>{e(x[2])}</small>{ab}</div>" + (("<template class='lvt' data-t='" + e(x[4]) + "'>" if len(x) > 4 else "<template class='rwt'>") + x[3] + "</template>" if len(x) > 3 else "")
        return o
    VB, PB = G.get("vf"), G.get("pre")
    XB = G.get("vx") or {}   # Guy, Nov 19: 1.3.18+, once it is on the App Store
    VIEWS = ["all"] + (["pre"] if PB else []) + (["vf"] if VB else []) + list(XB)
    def ab_tiles(v, t, w):   # Guy, Dec 5: "show the a/b group split on anything 1.6.x": every 1.6.0+ card and pop-up gets Group A / Group B
        T = mk_tiles(v, t, w)
        TG = (G.get("tiles") or {})
        if v not in ("v1_6_5", "v1_6_8") or not (TG.get(v + "A") or TG.get(v + "B")):   # Guy, Dec 8: 1.6.5 to 1.6.7 and 1.6.8+
            return T
        k = t + "|" + w
        GS = "ABC" if v == "v1_6_8" else "AB"   # Guy, Dec 8: "1.6.8+ (includes 1.6.9) has a group C" (C = SAJ economy)
        if not any(((TG.get(v + g) or {}).get(k) or {}).get("players") for g in GS):   # no player in any difficulty group yet (1.6.5 not out): plain cards
            return T
        TX = {g: mk_tiles(v + g, t, w) for g in GS}
        NM = {"A": "Classic", "B": "Tougher", "C": "SAJ"}   # Guy, Dec 5: A = "existing difficulty", B = "increased difficulty", "or something catchy"; Dec 8: C = SAJ economy
        out = []
        for i, x in enumerate(T):
            Y = {g: (TX[g][i] if i < len(TX[g]) else ("—", "", "")) for g in GS}
            line = "<i class='gab'>" + " · ".join(f"{NM[g]} {e(Y[g][0])}" for g in GS) + "</i>"
            tab = ("<table class='cmnt abtab'><tr class='rwh'><td>Difficulty</td><td>" + e(x[1]) + "</td><td></td></tr>"
                   + "".join(f"<tr><td class='cmnm'>{g} · {NM[g]}</td><td><b>{e(Y[g][0])}</b></td><td>{e(Y[g][2])}</td></tr>" for g in GS)
                   + "</table><p class='cmne'>Difficulty test: A · Classic = existing difficulty, B · Tougher = increased difficulty" + (", C · SAJ = SAJ economy" if "C" in GS else "") + ". Players with no group are only in the main number.</p><!--ab-->")
            out.append((x[0], x[1], x[2], line) + ((tab + x[3],) + tuple(x[4:]) if len(x) > 3 else (tab,)))
        return out

    AU = _usage()
    _vt = lambda x: tuple(int(p) if p.isdigit() else 0 for p in str(x).split("."))
    _vf_lo = min((_vt(x) for x in ((G.get("vf") or {}).get("vers") or [])), default=None)
    def _INV(view, ver):   # the same version groups as the drop-down
        if view == "all":
            return True
        if not ver:
            return False
        v = _vt(ver)
        if view == "pre":
            return _vf_lo is not None and v < _vf_lo
        if view == "vf":
            vs = [_vt(x) for x in ((G.get("vf") or {}).get("vers") or [])]
            return bool(vs) and min(vs) <= v <= max(vs)
        rg = (XB.get(view) or {}).get("range") or [None, None]
        return bool(rg[0]) and _vt(rg[0]) <= v <= (_vt(rg[1]) if rg[1] else (999,))
    def apple_tiles(view, per, who):   # Guy, Dec 8: "add these cards to the game stats section ... so I can use the filters to determine trends"
        r = RGS.get(per)
        if not r:
            return []
        days = sorted(d for d in AU if r[0] <= d <= r[1] and (AU[d].get("s") or AU[d].get("d")))
        rows, S, T, U, D, got = [], 0, 0, 0, 0, []
        for d in days:
            s_ = t_ = u_ = d_ = 0
            for k, (a, b, c) in (AU[d].get("s") or {}).items():
                v, dl = k.split("|", 1)
                if gamecards.ok_open(a, b) and _inview(view, v) and (who != "new" or (dl and r[0] <= dl <= r[1])):
                    s_ += a; t_ += b; u_ += c
            for k, n in (AU[d].get("d") or {}).items():
                v, dl = k.split("|", 1)
                if _inview(view, v) and (who != "new" or (dl and r[0] <= dl <= r[1])):
                    d_ += n
            if not (s_ or d_):   # this group had nothing on Apple that day
                continue
            S += s_; T += t_; U += u_; D += d_; got.append(d)
            rows.append([DAY_(d), f"{s_ / u_:.1f}" if u_ else "—", f"{t_ / s_ / 60:.1f}" if s_ else "—", f"{d_:,}"])
        late = "Apple posts 2–3 days late; none of these days yet" if not days else "no Apple data for these players in these days"
        days = got
        md = lambda d: dt.date.fromisoformat(d).strftime("%b %-d")
        span = (md(days[0]) + ("" if days[0] == days[-1] else "–" + dt.date.fromisoformat(days[-1]).strftime("%-d" if days[0][:7] == days[-1][:7] else "%b %-d"))) if days else ""
        nw = " · downloaded in these days" if who == "new" else ""
        pop = tbl(["Day", "Opens per player per day", "Avg session (min)", "Deletions"], rows,
                  ["Total", f"{S / U:.1f}" if U else "—", f"{T / S / 60:.1f}" if S else "—", f"{D:,}"] if rows else None,
                  "From Apple's App Analytics (only devices that share analytics with developers), 2–3 days late, so the newest days are missing. Version = the version that was open or deleted."
                  + (" New = devices that downloaded the game in these days." if who == "new" else ""))
        if not days:   # Guy, Dec 8: "Can some of these empty cards fallback on firebase": no Apple days yet -> Firebase sessions + foreground time, same players and days as the other cards
            fs = (((G.get("tiles") or {}).get(view) or {}).get(per + "|" + who) or {}).get("ses") or [0, 0, 0]
            fsrc = "Firebase " + ("today" if per == "today" else "yesterday" if per == "yest" else "these days") + ("; Apple posts 2–3 days late" if per in ("today", "yest", "d3") else "")
            fpop = tbl(["Source", "Sessions", "Players", "Foreground time"], [["Firebase", f"{fs[0]:,}", f"{fs[2]:,}", f"{fs[1] / 60:,.0f} min"]] if fs[0] else [],
                       None, "Apple hasn't posted these days yet (2–3 days late), so these two cards use Firebase: a session = the game in use, ending after 30 minutes away; time = time on screen. Apple counts each app open, so its numbers run a little different. Deletions: only Apple sees them; Firebase can't on iPhone.")
            return [(f"{fs[0] / fs[2]:.1f}" if fs[2] and fs[0] else "—", "Opens per player per day", (f"sessions per player · {fsrc}" if fs[0] else late) + (" · new players" if who == "new" else ""), fpop, "Sessions and time on Firebase"),
                    (f"{fs[1] / fs[0] / 60:.1f} min" if fs[0] else "—", "Avg session", (f"time on screen per session · {fsrc}" if fs[0] else late) + (" · new players" if who == "new" else ""), fpop, "Sessions and time on Firebase"),
                    ("—", "Deletions", "only Apple counts deletions, 2–3 days late; none of these days yet", pop, "Apple app use by day")]
        out = [(f"{S / U:.1f}" if U else "—", "Opens per player per day", f"app opens per active device per day · Apple, {span}{nw}", pop, "Apple app use by day"),
               (f"{T / S / 60:.1f} min" if S else "—", "Avg session", f"time per app open · Apple, {span}{nw}", pop, "Apple app use by day"),
               (f"{D:,}", "Deletions", f"Apple's count, {span}; misses many devices{nw}", pop, "Apple app use by day")]
        if (view, per, who) == ("all", "d7", "all"):
            APPLE7.update({x[1]: x[:3] for x in out})
        return out
    tiles_html = "".join(f"<div class='gst' id='gst-{v}-{t}-{w}'{'' if (v, t, w) == ('all', 'd7', 'all') else ' hidden'}>" + (GCX.draw(v, t, w, ab_tiles(v, t, w) + apple_tiles(v, t, w), INC.get((v, t, w)) or {}) if t in RGS else "<p class='sub gempty'>Game stats start Nov 1, 2026.</p>") + "</div>" for v in VIEWS for t, _ in PERS for w in ("all", "new"))
    tiles_html += (f"<style>{CMAP_CSS} {gamecards.CSS} .gt.rwc{{cursor:pointer}} .gt .gab{{display:block;font-style:normal;font-size:12px;color:var(--muted);margin-top:3px}} .abtab{{margin-bottom:6px}} .gt.rwc span{{text-decoration:underline dotted;text-underline-offset:3px}} .rwtab td{{white-space:nowrap}} .rwtab tr.rwh td{{color:var(--muted);font-size:13px}} .rwtot td{{font-weight:600}} #rwbody{{overflow-x:auto}} .rwtab td.cmnm{{white-space:normal}} @media (max-width:500px){{.rwtab td{{padding-left:5px;padding-right:5px;font-size:13px}} .lvb{{width:60px!important}}}} .lvb{{width:90px}} .lvb i{{display:block;height:10px;border-radius:3px;background:#12A4A4;min-width:2px}}</style>"
                   "<div class='cmo' id='rwpop' hidden><div class='cmc' style='max-width:560px'><button class='cmx' id='rwx' aria-label='Close'>×</button><div class='cmh'><h2 id='rwh2'>Reward videos by type</h2><small id='rwsub'></small></div><div id='rwbody'></div></div></div>"
                   "<script>" + gamecards.JS + "</script>"
                   """<script>(() => { const ov = document.getElementById('rwpop'); if (!ov) return;
  const close = () => { ov.hidden = true; document.body.style.overflow = ''; };
  document.getElementById('rwx').onclick = close; ov.addEventListener('click', e => { if (e.target === ov) close(); });
  addEventListener('keydown', e => { if (e.key === 'Escape' && !ov.hidden) close(); });
  document.querySelectorAll('template.rwt, template.lvt').forEach(t => { const c = t.previousElementSibling; if (!c) return; c.classList.add('rwc'); c.setAttribute('role', 'button'); c.tabIndex = 0;
    const open = () => { const g = c.closest('.gst'); document.getElementById('rwbody').innerHTML = t.innerHTML; const h = document.querySelector('#rwbody .gh'); document.getElementById('rwh2').textContent = h ? h.textContent : t.dataset.t || 'Reward videos by type';
      const f = [...document.querySelectorAll("select[aria-label='App versions'], #psel, #tsel")].filter(x => x.offsetParent && x.closest('.gcard')).map(x => x.options[x.selectedIndex].text);
      document.getElementById('rwsub').textContent = f.join(' · '); ov.hidden = false; document.body.style.overflow = 'hidden'; GCDRAW(document.getElementById('rwbody')); };
    c.addEventListener('click', open); c.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); } }); }); })();</script>""")
    def few_btn(box, keep):   # Guy, Dec 26: version sections show the best 3 + the newest; the button opens the full list. In the short view the highlight goes to the best of the rows on screen
        return f"<button type='button' class='vall' data-box='{box}' data-keep='{html.escape(json.dumps(keep), quote=True)}' aria-expanded='false'>Show all</button>"
    def d1v_chart():   # Guy, Nov 22: "Day-1 return by version" (one bar per version group, Google Ads players vs everyone else, likely range; test days left out like the tiles)
        def wil(k, n):
            z = 1.96; p = k / n; d = 1 + z * z / n; c = (p + z * z / (2 * n)) / d; h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
            return p * 100, max(0, c - h) * 100, min(1, c + h) * 100
        GR = ([PB] if PB else []) + ([VB] if VB else [])
        for _xk, _xb in XB.items():
            GR.append(_xb)
            if _xk == "v1_6_0":   # Guy, Dec 3: "For 1.6.0 sections in tables and charts split out a/b groups"
                GR += [{**((G.get("d1ab") or {}).get(g) or {}), "label": f"Group {g}", "sub": 1} for g in "AB"]
            _dk = {"v1_6_5": "d1dab", "v1_6_8": "d1dab168"}.get(_xk)   # Guy, Dec 7: 1.6.5+ by difficulty group, folded like 1.6.0's; Dec 8: 1.6.5 to 1.6.7 and 1.6.8+ each
            if _dk and G.get(_dk):
                GR += [{**((G.get(_dk) or {}).get(g) or {}), "label": f"Group {g} · {n}", "sub": 1} for g, n in (("A", "Classic"), ("B", "Tougher"), ("C", "SAJ")) if g != "C" or _xk == "v1_6_8"]   # Guy, Dec 8: group C on 1.6.8+
            # Guy, Dec 3: "remove the sub-items that break out 1.5.3": 1.5.3+ total only, no per-version rows
        if not GR:
            return ""
        def _kn(BB, k):
            d1, src = BB.get("d1"), BB.get("d1src") or {}
            return (d1[0], d1[1]) if k == "all" and d1 else tuple(src.get(k) or (0, 0))
        _top = [wil(*kn)[2] for BB in GR for k in ("all", "ads", "other") for kn in [_kn(BB, k)] if kn[1] >= 5]   # Guy, Dec 1: "this chart isn't rendering properly" (43% and 100% ran off a fixed 40% axis)
        MX0 = max([40] + [min(100, -(-int(x + 0.999) // 10) * 10) for x in _top])   # axis = next 10% above every bar's range end (rows of 5+ players); Guy, Dec 1: "43% should be less than full"
        MX, COL, LB = MX0, {"all": "#12A4A4", "ads": "#E8833A", "other": "#6C7BD9"}, {"all": "All new players", "ads": "Google Ads players", "other": "Other players"}
        out = ""
        for BB in GR:
            d1, src = BB.get("d1"), BB.get("d1src") or {}
            _hab = any(x.get("sub") for x in GR[GR.index(BB) + 1:GR.index(BB) + 2]) and not BB.get("sub")   # Guy, Dec 5: "make sections that break out a/b groups hidden, clicking the version number expands"
            out += f"<div class='dvg{' dvs' if BB.get('sub') else ''}{' dva' if _hab else ''}'{' hidden' if BB.get('sub') else ''}><div class='dvh'>{e(BB['label'])}</div>"
            for k in ("all", "ads", "other"):
                kn = (d1[0], d1[1]) if k == "all" and d1 else tuple(src.get(k) or (0, 0))
                if not kn[1]:
                    msg = "no complete day yet" if not d1 else ("Google Analytics can't tag them; tap a day in Downloads and earnings for Google's count" if k == "ads" and (src.get("other") or (0, 0))[1] else "no players")   # Guy, Dec 17: "no players" was wrong; Google Ads still counted 17-27 first opens a day, GA4/BigQuery have no Google Ads tag on any player since Dec 11
                    out += f"<div class='dvr'><span class='dvl'>{LB[k]}</span><div class='dvt'><span class='dve'>{msg}</span></div><span class='dvv'>—</span></div>"
                    continue
                if kn[1] < 5:   # Dec 1: 1 of 1 = 100% filled the whole chart; too few to draw
                    out += f"<div class='dvr'><span class='dvl'>{LB[k]}</span><div class='dvt'><span class='dve'>{kn[1]} player{'s' if kn[1] > 1 else ''} so far, too few to chart</span></div><span class='dvv'>—<small>{kn[0]:,} of {kn[1]:,}</small></span></div>"   # Guy, Dec 1: "how is this still messed up?" (1 of 1 showed as 100%)
                    continue
                p, lo, hi = wil(*kn); few = kn[1] < 100; cut = f"<span class='dvcut' title='range runs to {hi:.0f}%'>▶</span>" if hi > MX or p > MX else ""
                out += (f"<div class='dvr'><span class='dvl'>{LB[k]}</span><div class='dvt'><div class='dvb{' few' if few else ''}' style='width:{min(p, MX) / MX * 100:.1f}%;background:{COL[k]}'></div>"
                        f"<div class='dvc{' open' if hi > MX else ''}' style='left:{min(lo, MX) / MX * 100:.1f}%;width:{(min(hi, MX) - min(lo, MX)) / MX * 100:.1f}%'></div>{cut}</div>"
                        f"<span class='dvv'>{p:.0f}%<small>{kn[0]:,} of {kn[1]:,}</small></span></div>")   # Guy, Dec 1: "this still looks wrong" (· too early wrapped rows to 2 lines; faded = too early, see the note)
            out += "</div>"
        PH_AB = lambda lab: [("dvg dvs", "Group A"), ("dvg dvs", "Group B")] if lab == "1.6.0 to 1.6.4" else ([("dvg dvs", "Group A · Classic"), ("dvg dvs", "Group B · Tougher")] + ([("dvg dvs", "Group C · SAJ")] if lab == "1.6.8 to 1.7.0" else []) if lab.startswith("1.6.") else [])
        for lab in G.get("vxwait") or []:   # Guy, Nov 28: on the App Store, no new players in Google Analytics yet
            for cls, hd in [("dvg", lab)] + PH_AB(lab):   # Guy, Dec 3: 1.6.0+ A/B groups; Dec 8: every 1.6.x group
                out += f"<div class='{cls}{" dva" if cls == "dvg" and PH_AB(lab) else ""}'{" hidden" if "dvs" in cls else ""}><div class='dvh'>{e(hd)}</div>" + "".join(f"<div class='dvr'><span class='dvl'>{LB[k]}</span><div class='dvt'><span class='dve'>no players yet</span></div><span class='dvv'>—</span></div>" for k in ("all", "ads", "other")) + "</div>"
        for lab in G.get("vxnext") or []:   # Guy, Nov 24: "make a new section for 1.4.0"; empty rows until it is on the App Store
            for cls, hd in [("dvg", lab)] + PH_AB(lab):   # Guy, Dec 3: 1.6.0+ A/B groups; Dec 8: every 1.6.x group
                out += f"<div class='{cls}{" dva" if cls == "dvg" and PH_AB(lab) else ""}'{" hidden" if "dvs" in cls else ""}><div class='dvh'>{e(hd)}</div>" + "".join(f"<div class='dvr'><span class='dvl'>{LB[k]}</span><div class='dvt'><span class='dve'>not on the App Store yet</span></div><span class='dvv'>—</span></div>" for k in ("all", "ads", "other")) + "</div>"
        _new = ([BB["label"] for BB in GR if not BB.get("sub")] + list(G.get("vxwait") or []))[-1]
        _d1 = sorted((BB for BB in GR if not BB.get("sub") and BB["label"] != _new and _kn(BB, "all")[1] >= 5), key=lambda BB: -_kn(BB, "all")[0] / _kn(BB, "all")[1])[:3]
        keep = [BB["label"] for BB in _d1] + [_new]   # Guy, Dec 26: best 3 (all new players' Day-1) + the newest
        ax = "".join(f"<span class='{'dvo' if MX > 50 and t % 20 else ''}' style='left:{t / MX * 100:.0f}%'>{t}%</span>" for t in range(0, MX + 1, 10))   # phone: every 20% when the axis is long
        return (f"<h3 class='sh3'>Day-1 return by version</h3><div class='dv'>{out}<div class='dvx'>{ax}</div>{few_btn('dv', keep)}"
                "<p class='dvk'>Black line = likely range; overlapping ranges = no real difference yet. Faded = under 100 players (too early). Each bar = every new player since that version came out (the cards follow the Time drop-down, so their numbers cover fewer days).</p></div>")
    d1v_html = d1v_chart()

    def quiet_card():   # Guy, Nov 24: Quiet start card (preview approved + "add won level 2 and won level 3 after won level 1")
        Q = G.get("quiet") or {}
        B0 = Q.get("before") or {}
        if not B0.get("n"):
            return ""
        def parts(q):   # the 6 share columns as (count, out of)
            n, w = q.get("n", 0), q.get("w") or {}
            p = max(n - (q.get("np") or 0), w.get("1", 0))   # Guy, Dec 31: levels 1-3 leave out players who never poured on level 1 (their count stays under Won level 1); no count before 1.3.20 or on A/B rows
            return [(w.get("1", 0), p), (w.get("2", 0), p), (w.get("3", 0), p), (w.get("7", 0), n), (q.get("l10", 0), n), tuple(q.get("back") or (0, 0))]
        HEAD = "<tr><th></th><th>New<br>players</th><th>Won<br>level 1</th><th>Won<br>level 2</th><th>Won<br>level 3</th><th>Won level 7<br>same day</th><th>Reached level 10<br>on day one</th><th>Came back<br>next day<br><small style='font-weight:400'>finished days only</small></th></tr>"
        BEST = [None] * 6   # Guy, Dec 5: "highlight the highest metric in each column" (version rows only; ties all highlighted; same rounded % as shown)
        def cells(q, top=False):
            n = q.get("n", 0)
            if not n:
                return f"<td>{n}</td>" + "<td>—</td>" * 6
            def pc(i, k, m):
                cl = " ".join(x for x in ("m" if i == 3 else "", "hi" if top and m and BEST[i] is not None and round(k / m * 100) == BEST[i] else "") if x)
                c = f" class='{cl}'" if cl else ""
                np = f"<small>{q['np']:,} never poured</small>" if i == 0 and q.get("np") is not None else ""   # Guy, Dec 30: "Show them separately"
                return f"<td{c}>{k / m * 100:.0f}%<small>{k:,} of {m:,}</small>{np}</td>" if m else f"<td{c}>—</td>"
            return f"<td>{n:,}</td>" + "".join(pc(i, k, m) for i, (k, m) in enumerate(parts(q)))
        rows = ([("1.3.11 to 1.3.17", "Nov 15–23", Q["older"])] if (Q.get("older") or {}).get("n") else []) + [("1.3.20 to 1.3.22", "Nov 21–23", B0), ("1.3.20 to 1.3.23", "from Nov 24, 10:13 AM", Q.get("after") or {})] + [("1.4.0 to 1.5.0", "from Nov 25", Q.get("after140") or {}), ("1.5.1 to 1.5.2", "from 1.5.1's App Store day", Q.get("after151") or {}), ("1.5.3 to 1.5.7", "from 1.5.3's App Store day", Q.get("after153") or {}), ("1.6.0 to 1.6.4", "from 1.6.0's App Store day", Q.get("after160") or {}), ("1.6.5 to 1.6.7", "from 1.6.5's App Store day", Q.get("after165") or {}), ("1.6.8 to 1.7.0", "from 1.6.8's App Store day", Q.get("after168") or {}), ("1.7.1 to 1.7.4", "from 1.7.1's App Store day", Q.get("after171") or {}), ("1.7.5 to 1.7.9", "from 1.7.5's App Store day", Q.get("after175") or {})] + ([("1.8.0 to 1.8.7" if "after188" in Q else "1.8.0+", "from 1.8.0's App Store day" if "after188" in Q else "from its App Store day", Q["after180"])] if (Q.get("after180") or {}).get("a") else []) + ([("1.8.8 to 1.8.9" if "after1810" in Q else "1.8.8+", "from 1.8.8's App Store day" if "after1810" in Q else "from its App Store day", Q["after188"])] if "after188" in Q else []) + ([("1.8.10 to 1.8.13" if "after1814" in Q else "1.8.10+", "from 1.8.10's App Store day" if "after1814" in Q else "from its App Store day", Q["after1810"] or {})] if "after1810" in Q else []) + ([("1.8.14 to 1.8.16" if "after1817" in Q else "1.8.14+", "from 1.8.14's App Store day" if "after1817" in Q else "from its App Store day", Q["after1814"] or {})] if "after1814" in Q else []) + ([("1.8.17+", "from its App Store day", Q["after1817"] or {})] if "after1817" in Q else [])   # Guy, Dec 24 ("Update this chart to be 1.8.8+. Same with retention and other similar charts"): 1.8.0 closed at 1.8.7, 1.8.8+ row (both once the game stats are pulled in these groups)   # Dec 18: 1.7.5 closed at 1.7.9; 1.8.0+ row once 1.8.0 is live   # Guy, Dec 17: 1.7.1 closed at 1.7.4, 1.7.5+ row   # Guy, Dec 11: 1.6.8 closed at 1.7.0, 1.7.1+ row (1.7.1 = new first levels)   # Guy, Dec 8: "close out 1.6.5 a 1.6.7 and add a 1.6.8+ section"   # Guy, Dec 5: "Close out the 1.6.0 group with up to 1.6.4. Add a 1.6.5+ line below it"   # Guy, Dec 3: "add 1.6.0+"   # Guy, Nov 29: "Group 1.5.1/2. Give 1.5.3 its own row"   # Guy, Nov 28: 1.5.0 into the group before, rows for 1.5.1 and 1.5.2+   # Guy, Nov 26: "retitle this section with the version numbers. before and after makes no sense anymore"
        for i in range(6):
            _v = [round(k / m * 100) for _, _, q in rows if q.get("n") for k, m in [parts(q)[i]] if m]   # Guy, Dec 5: "Never asked for the limit of 20 players": the true highest, any group size
            BEST[i] = max(_v) if _v else None
        ABQ = {"1.6.0 to 1.6.4": ("after160", {"A": "Group A", "B": "Group B"}), "1.6.5 to 1.6.7": ("after165", {"A": "Group A · Classic", "B": "Group B · Tougher"}), "1.6.8 to 1.7.0": ("after168", {"A": "Group A · Classic", "B": "Group B · Tougher", "C": "Group C · SAJ"})}   # Guy, Dec 8: 1.6.8+ has a group C   # Guy, Dec 7: 1.6.5+ by difficulty group too
        ab_rows = lambda a: "".join(f"<tr class='qv{'' if (Q.get(ABQ[a][0] + g) or {}).get('n') else ' w'}' hidden><td>{nm}</td>{cells(Q.get(ABQ[a][0] + g) or {})}</tr>" for g, nm in ABQ[a][1].items())
        _hasab = lambda a: a in ABQ and any(ABQ[a][0] + g in Q for g in "AB")
        _avg = lambda q: (lambda x: sum(x) / len(x) if x else -1)([k / m for k, m in parts(q) if m])
        keep = [a for a, _, q in sorted((x for x in rows[:-1] if x[2].get("n")), key=lambda x: -_avg(x[2]))[:3]] + [rows[-1][0]]   # Guy, Dec 26: "4 rows? Best 3 before current version then current/newest version ... With a show all button"
        body = "".join(f"<tr{'' if q.get('n') else ' class=w'}{' data-ab=1' if _hasab(a) else ''}><td><b>{a}</b><small>{b}</small></td>{cells(q, True)}</tr>" + (ab_rows(a) if _hasab(a) else "") for a, b, q in rows)   # Guy, Dec 3: 1.6.0+ split into A/B groups
        # Guy, Dec 3: "remove the same 1.5.3 breakdown from first levels too": 1.5.3+ total only
        return ("<style>.qs{border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin:4px 0 18px;background:var(--bg)} .qs .sh3{margin:0 0 8px} .qsp{display:flex;justify-content:space-between;font-size:13px;color:var(--ink2)} .qsp b{color:var(--ink)} .qsb{height:8px;border-radius:4px;background:var(--line);margin:5px 0 12px;overflow:hidden} .qsb i{display:block;height:100%;background:#12A4A4} "
                ".qsw{overflow-x:auto} .qs .qsw table{width:100%;border-collapse:collapse;background:none} .qs th{font-size:11px;font-weight:500;color:var(--muted);text-align:right;vertical-align:bottom;padding:4px 6px;line-height:1.2} .qs td{text-align:right;padding:8px 6px;border-top:1px solid var(--line);font-weight:600;font-variant-numeric:tabular-nums;vertical-align:top;white-space:nowrap} .qs td:first-child{text-align:left;padding-left:0} .qs td small{display:block;font-weight:400;font-size:11px;color:var(--muted)} .qs td.m{color:#12A4A4} .qs td.hi{background:rgba(18,164,164,.16);border-radius:10px;box-shadow:inset 0 0 0 3px var(--bg)} .qs tr.qv td{font-weight:400;border-top:1px dashed var(--line)} .qs tr.qv td:first-child{padding-left:22px} .qs tr.w td{color:var(--muted)} .qs tr.w td:first-child b{color:var(--ink)}</style>"
                f"<div class='qs' id='quiet'><h3 class='sh3'>First levels by version</h3>"
                f"<div class='qsw'><table>{HEAD}"
                f"{body}</table></div>{few_btn('quiet', keep)}<p class='dvk'>Levels 1–3 leave out players who never poured (1.3.11 to 1.3.17, 1.3.20 to 1.3.23 and the A/B group rows have no count, so they include everyone). Best 3 = highest average of the 6 percentages. Google runs about 4 hours behind. Ads, spare moves, Super cards and the glow/finger also changed Nov 24; forced moves and the finger on 1–3 came back Nov 25, 8:51 AM.</p></div>")
    quiet_html = quiet_card()
    # Guy, Dec 5: A/B groups start folded; clicking the version (1.6.0+) opens or closes them (Day-1 by version and First levels)
    quiet_html += ("<style>.dva>.dvh,#quiet tr[data-ab] td:first-child b{cursor:pointer} .dva>.dvh::after,#quiet tr[data-ab] td:first-child b::after{content:' \\25B8';color:var(--muted);font-weight:400}"
                   " .dva.open>.dvh::after,#quiet tr[data-ab].open td:first-child b::after{content:' \\25BE'}</style>"
                   """<script>addEventListener('DOMContentLoaded', () => {
  const tog = (head, subs) => { head.classList.toggle('open'); const on = head.classList.contains('open'); subs.forEach(x => x.hidden = !on); };
  document.querySelectorAll('.dva').forEach(g => { const subs = []; let x = g.nextElementSibling; while (x && x.classList.contains('dvs')) { subs.push(x); x = x.nextElementSibling; }
    g.querySelector('.dvh').addEventListener('click', () => tog(g, subs)); });
  document.querySelectorAll('#quiet tr[data-ab]').forEach(r => { const subs = []; let x = r.nextElementSibling; while (x && x.classList.contains('qv')) { subs.push(x); x = x.nextElementSibling; }
    r.querySelector('td b').addEventListener('click', () => tog(r, subs)); }); });</script>""")

    quiet_html += ("<style>.vfew .vx0{display:none!important} .vfew td.hi{background:none!important;box-shadow:none!important} .vfew td.h4{background:rgba(18,164,164,.16)!important;border-radius:10px;box-shadow:inset 0 0 0 3px var(--bg)!important} .vall{display:block;margin:10px auto 6px;padding:7px 18px;font:inherit;font-size:13px;font-weight:600;color:var(--ink);background:none;border:1px solid var(--line);border-radius:16px;cursor:pointer}</style>"
                   """<script>addEventListener('DOMContentLoaded', () => document.querySelectorAll('.vall').forEach(b => {
  const box = b.closest(b.dataset.box === 'dv' ? '.dv' : '#' + b.dataset.box), keep = new Set(JSON.parse(b.dataset.keep)); if (!box) return;
  let on = true; const main = [];   // a hidden version also hides its A/B rows
  box.querySelectorAll('tr:has(td), .dvg').forEach(r => { const sub = r.matches('.qv, .dvs'), t = r.querySelector('td b, .dvh'); if (!sub) { on = keep.has(t ? t.textContent.trim() : ''); if (on) main.push(r); } r.classList.toggle('vx0', !on); });
  if (box.id === 'quiet') for (let c = 2; c < 8; c++) { const x = main.map(r => [r.cells[c], parseInt(r.cells[c] && r.cells[c].textContent)]).filter(y => y[1] >= 0), m = Math.max(...x.map(y => y[1])); x.forEach(y => { if (y[1] === m) y[0].classList.add('h4'); }); }
  const set = few => { box.classList.toggle('vfew', few); b.textContent = few ? 'Show all' : 'Show fewer'; b.setAttribute('aria-expanded', !few); };
  set(true); b.addEventListener('click', () => set(!box.classList.contains('vfew'))); }));</script>""")

    # Guy, Dec 5: "remove D-1 chart ... since it's in the D1 pop up at the top card": Day-1 return chart (d1t) dropped from Game Analytics
    psel_html = " <select id='psel' class='psel' aria-label='Players'><option value='all'>All players</option><option value='new'>New players</option></select>"
    tsel_html = " <select id='tsel' class='psel' aria-label='Time'>" + "".join(f"<option value='{k}'{' selected' if k == 'd7' else ''}>{v}</option>" for k, v in PERS) + "</select>"
    # Guy, Dec 16 ("sweep the page" for partial periods): say which days the chosen period covers, and that today is only so far
    _t0 = dt.datetime.now(__import__("zoneinfo").ZoneInfo("America/New_York")).date(); _m0 = _t0.replace(day=1); _l1 = _m0 - dt.timedelta(days=1)
    _rng = lambda a, b: (a.strftime("%b %-d") if a == b else f"{a:%b %-d}–{b:%-d}" if a.month == b.month else f"{a:%b %-d}–{b:%b %-d}")
    _PD = {"today": f"{_rng(_t0, _t0)}, so far", "yest": _rng(_t0 - dt.timedelta(days=1), _t0 - dt.timedelta(days=1)), "d3": f"{_rng(_t0 - dt.timedelta(days=2), _t0)}, today so far", "d7": f"{_rng(_t0 - dt.timedelta(days=6), _t0)}, today so far",
           "month": f"{_rng(_m0, _t0)}, today so far", "last": _rng(_l1.replace(day=1), _l1)}
    if G.get("_dayold"):   # Guy, Dec 25: saved stats end yesterday, so the dates shown are the days they really cover
        _PD.update({"today": f"{_rng(_t0, _t0)}, still loading", **{k: _rng(*(dt.date.fromisoformat(x) for x in RGS[k])) for k in ("d3", "d7", "month", "last") if RGS.get(k)}})
    tsel_html += (f" <small id='tdates' class='nf' style='color:var(--muted)'>{_PD['d7']}</small><script>(() => {{ const P = {json.dumps(_PD)}, s = document.getElementById('tsel'), o = document.getElementById('tdates');"
                  " const u = () => { if (s && o) o.textContent = P[s.value] || ''; }; if (s) s.addEventListener('change', u); setTimeout(u, 0); setTimeout(u, 400); })();</script>")   # Guy, Nov 25
    gsel = lambda i: (f" <select id='{i}' class='gsel' aria-label='App versions'><option value='all'>All versions</option>" + "".join(f"<option disabled>{e(lab)} · not on the App Store yet</option>" for lab in reversed(G.get("vxnext") or [])) + "".join(f"<option value='{k}'>{e(BX['label'])}</option>" for k, BX in reversed(list(XB.items()))) + f"<option value='vf'>{e(VB['label'])}</option>" + (f"<option value='pre'>{e(PB['label'])}</option>" if PB else "") + "</select>")   # Guy, Dec 29: "this drop down should be in descending order"   # Guy, Dec 3: "add 1.6.0+ to the version filter too" (greyed out until it is live) if VB else ""   # Guy, Nov 16: one filter, shown on the tiles and the win rate chart
    gsel_html = gsel("gsel") + psel_html + tsel_html + (" <button id='gdef' type='button' class='gdef'>Set as default</button>" if VB else "")
    top = lv[-1] if lv else 0
    steps = [s for s in list(range(1, 11)) + [11, 16, 21, 26, 31] if s <= top]   # Guy, Nov 6: early levels one by one, then steps of 5, then 31+
    reach = [reached(s) for s in steps]
    ac = G.get("active") or {}
    playing = [min(ac.get(str(s), 0), r) for s, r in zip(steps, reach)] if ac else []
    vfun = None
    fsv = f"<span class='fsv' hidden>{html.escape(VB['label'])} since {dt.date.fromisoformat(VB['since']).strftime('%b %-d')}</span>" if VB else ""
    def fun_of(BB):   # Guy, Nov 16: 1.3.11+ funnel (Nov 19: Before 1.3.11 too)
        FR, FA = BB["freach"], BB.get("factive") or {}
        vsteps = [s for s in steps if s == 1 or FR.get(str(s), 0)] or [1]
        vreach = [FR.get(str(s), 0) for s in vsteps]
        return {"steps": vsteps, "reach": vreach, "playing": [min(FA.get(str(s), 0), r) for s, r in zip(vsteps, vreach)], "mp": vreach[0] if vreach else 0}
    if VB and VB.get("freach"):
        vfun = fun_of(VB)
    pfun = fun_of(PB) if PB and PB.get("freach") else None
    xfun = {k: fun_of(BX) for k, BX in XB.items() if BX.get("freach")}
    if PB:
        _pa, _pb = dt.date.fromisoformat(PB['since']), dt.date.fromisoformat(PB['until'])
        fsv += f"<span class='fsp' hidden>{html.escape(PB['label'])}, {_pa.strftime('%b %-d')}–{_pb.strftime('%-d' if _pa.month == _pb.month else '%b %-d')}</span>"
    CM = G.get("compare") or {}
    cnew, cold = CM.get("new") or {}, CM.get("old") or {}
    CMIN = 1   # Guy, Nov 8: show the comparison right away, small samples noted (was 50)
    cn, co = cnew.get("1", 0), cold.get("1", 0)
    show_cmp = cn >= CMIN and co > 0
    md = lambda d: dt.date.fromisoformat(d).strftime("%-m/%-d")   # Guy, Nov 16: 11/16 (weekday added under it in the chart)
    wk = lambda d: (dt.date.fromisoformat(d) - dt.timedelta(days=7)).isoformat()
    def _rwv():   # Guy, Dec 2: reward videos by version; Dec 8 ("group these like versions are grouped in game stats"): one bar per Game stats version group
        R = G.get("rwv") or {}
        vk = lambda v: tuple(int(x) if x.isdigit() else 0 for x in v.split("."))
        try:
            from sources import ga4_game_lite as _gg   # the group list lives with the Game stats source
        except Exception:
            _gg = None
        VXG = getattr(_gg, "VX", None) or []
        VF0, VF1 = getattr(_gg, "VF", (1, 3, 11)), getattr(_gg, "VF_TO", (1, 3, 17))
        GRP = [("Before " + ".".join(map(str, VF0)), (0,), VF0[:2] + (VF0[2] - 1,)), (".".join(map(str, VF0)) + " to " + ".".join(map(str, VF1)), VF0, VF1)] + \
              [(L or ".".join(map(str, X)) + "+", X, H or (999,)) for X, H, L in VXG]   # same names and ranges as the Game stats version filter
        if G.get("live"):   # Dec 18: a group whose first version isn't on the App Store yet (1.8.0 in review) waits for its App Store day, like the Game stats filter
            GRP = [g for g in GRP if g[1] <= vk(G["live"])]
        if GRP[-1][1] == (1, 7, 1):   # Guy, Dec 14: "Update this section to include 1.7.5+" (this chart only): 1.7.1+ closes at 1.7.4
            GRP = GRP[:-1] + [("1.7.1 to 1.7.4", (1, 7, 1), (1, 7, 4)), ("1.7.5+", (1, 7, 5), (999,))]
        def grp(v):
            x = vk(v)
            for lab, lo, hi in GRP:
                if lo <= x <= hi:
                    return lab
            return GRP[0][0] if x < GRP[0][2] else None
        PAL = ["#5BAE4A", "#C9A227", "#9B6BD1", "#12A4A4"]   # newest group first: fixed color by place from the newest group
        NEW4 = GRP[::-1][:4]   # Guy, Dec 14: "always represent the last 4 major updates in color and anything older in gray"
        OLD = "Before " + ".".join(map(str, NEW4[-1][1]))
        grp = (lambda g0: lambda v: (lambda k: k if k is None or k in [a for a, _, _ in NEW4] else OLD)(g0(v)))(grp)
        seen = {grp(v) for d in days for v, n in (R.get(d) or {}).items() if n[0] or n[1]} - {None}
        allg = [lab for lab, _, _ in NEW4] + [OLD]
        names = [lab for lab in allg if lab in seen or lab == NEW4[0][0]]   # newest first, only groups with videos in these days (Guy, Dec 14: the newest group always shows, even before its first video)
        out = {k: {"w": [], "o": []} for k in names}
        for d in days:
            for k in names:
                out[k]["w"].append(sum(n[0] for v, n in (R.get(d) or {}).items() if grp(v) == k)); out[k]["o"].append(sum(n[1] for v, n in (R.get(d) or {}).items() if grp(v) == k))
        return {"names": names, "g": out, "c": [PAL[allg.index(k)] if allg.index(k) < len(PAL) else "#b4b2a9" for k in names]}
    RWV = _rwv()
    LV = G.get("lv") or {}   # Guy, Nov 8: win rate per level (1.3.4+ lv_start_N / lv_win_N)
    lvn = sorted(int(k) for k, v in LV.items() if v.get("start"))
    mklv = lambda L: (lambda ks: {"lvn": ks, "lvs": [L[str(k)].get("start", 0) for k in ks], "lvw": [min(L[str(k)].get("win", 0), L[str(k)].get("start", 0)) for k in ks], "lvt": [L[str(k)].get("starts", 0) for k in ks]})(sorted(int(k) for k, v in L.items() if v.get("start")))
    LVD = mklv(LV)
    LVD["vlv"] = mklv((VB or {}).get("lv") or {}) if VB else None   # Guy, Nov 16: 1.3.11+ win rate per level
    LVD["plv"] = mklv((PB or {}).get("lv") or {}) if PB else None   # Guy, Nov 19: Before 1.3.11
    LVD["xlv"] = {k: mklv(BX.get("lv") or {}) for k, BX in XB.items()}
    p1 = LVD["lvs"][0] if lvn else 0
    winrate = ("<h3 class='sh3'>Players who beat each level</h3><p class='sub'>Share of players who started a level and beat it, since the version came out (a player, not a try; the Win rate card counts tries in the chosen days).</p><div class='chart' style='height:240px'><canvas id='glv' role='img' aria-label='Win rate per level, levels 1 to 25'></canvas></div>" + RNG('rnglv')) if lvn else \
              "<h3 class='sh3'>Players who beat each level</h3><p class='sub gempty'>Starts once players on 1.3.4 or later play a level (Google Analytics needs up to a day).</p>"
    data = {"steps": steps, "reach": reach, "playing": playing, "mp": mp, "vfun": vfun, "pfun": pfun, "xfun": xfun, "cver": CM.get("version", ""), "cbase": CM.get("base", ""), "cn": cn, "co": co, "cnew": [round(cnew.get(str(s), 0) / cn * 100) for s in steps] if show_cmp else [], "cold": [round(cold.get(str(s), 0) / co * 100) for s in steps] if show_cmp else [], "labels": [md(d) for d in days], "full": [dt.date.fromisoformat(d).strftime("%a. %-m/%-d") for d in days],
            "players": [D[d].get("players", 0) for d in days], "newer": [D[d].get("players", 0) for d in days], **{k: [D[d].get(k, 0) for d in days] for k in ("level_up", "ads", "stir_nt", "solve_nt", "tries")}, "purchase_ok": [purch(d) or 0 for d in days], **LVD,   # Guy, Dec 2: "players" = the cards' players (chart said 30 today, card 29: 1 player GA4 lists as version "(other)")
            # Guy, Nov 9: rewarded videos per day (AdMob, all players) replaces "Did 1.3.4 help?"; dashed = same weekday one week earlier
            "rwv": RWV,
            "rwd": [(MONEY.get(d) or {}).get("rwd") for d in days], "rwp": [(MONEY.get(wk(d)) or {}).get("rwd") for d in days], "pfull": [dt.date.fromisoformat(wk(d)).strftime("%a. %-m/%-d") for d in days]}
    data["wait"] = bool(G.get("_dayold"))   # Guy, Dec 25: today's bar has no game stats yet
    data["late"] = [D[d].get("late", 0) for d in days]
    # Guy, Dec 12: ad views per day = between-level ads (game) + reward videos from AdMob, the same mix as the Ad views and Reward videos cards
    _adm = lambda d: int(sum(v[1] for v in ((MONEY.get(d) or {}).get("adf") or {}).values()))   # Guy, Dec 31: AdMob's count of both ad types, like the card
    data["ads"] = [_adm(d) if (MONEY.get(d) or {}).get("adf") else D[d].get("ads", 0) - D[d].get("rwatched", 0) + ((MONEY.get(d) or {}).get("rwd") if (MONEY.get(d) or {}).get("rwd") is not None else D[d].get("rwatched", 0)) for d in days]   # Guy, Dec 12: today's RevenueCat first opens, already in "players" (set at load)
    funnel = ("<div class='chart' style='height:260px'><canvas id='gfun' role='img' aria-label='How far players get: players who reached each level, split into still playing and quit, with players lost between levels in red'></canvas></div>" if steps else
              f"<p class='sub gempty'>No furthest-level data yet. Bars show once players on released versions send it (Google Analytics needs up to a day).</p>")
    legend = ("<div class='lgs' style='margin-top:6px'><span class='gk'><i style='background:#12A4A4'></i>Still playing</span> <span class='gk'><i style='background:var(--gleft)'></i>Quit (9+ days away)</span></div>" if playing and steps else "")
    cv = CM.get("version", "")
    if show_cmp:
        compare = (f"<h3 class='sh3'>Did {e(cv)}+ help?</h3>"
                   "<div class='chart' style='height:240px'><canvas id='gcmp' role='img' aria-label='Share of new players reaching each level, new version vs earlier'></canvas></div>")
    elif cv:
        compare = (f"<h3 class='sh3'>Did {e(cv)}+ help?</h3><p class='sub gempty'>" + (f"This comparison appears at {CMIN} new players on {e(cv)}; {cn:,} so far." if CM.get("live") else f"This comparison starts when {e(cv)} is live on the App Store and appears at {CMIN} new players.") + "</p>")
    else:
        compare = ""
    rewarded = ("<h3 class='sh3'>Rewarded videos per day</h3>"
                "<div class='chart' style='height:240px'><canvas id='grw' role='img' aria-label='Rewarded videos watched per day, with the same day one week earlier'></canvas></div>") if any(v is not None for v in data["rwd"]) else ""
    rewarded += ("<h3 class='sh3'>Reward videos by version</h3>"
                 "<div class='chart' style='height:240px'><canvas id='grwv' role='img' aria-label='Reward videos finished per day by version group, with videos offered'></canvas></div>" + RNG('rngrv')) if RWV["names"] else ""
    js = """<script>window.GAMECHART = () => { const X = __DATA__; if (!window.Chart) return;
 const dark = matchMedia('(prefers-color-scheme: dark)').matches, grid = dark ? '#2c2c2a' : '#e1e0d9', muted = '#898781', n = v => (v || 0).toLocaleString(), pl = (v, w) => `${n(v)} ${w}${v === 1 ? '' : 's'}`;
 const tip = f => ({chart: ch, tooltip: t}) => { let el = ch.canvas.parentNode.querySelector('.ctt');
  if (!el) { el = document.createElement('div'); el.className = 'ctt'; ch.canvas.parentNode.appendChild(el); }
  if (!t.opacity || !t.dataPoints.length) { el.style.opacity = 0; return; }
  el.innerHTML = f(t.dataPoints[0].dataIndex + (ch.$off || 0)); el.style.opacity = 1;
  const W = ch.canvas.parentNode.clientWidth, w = el.offsetWidth, hh = el.offsetHeight;
  let x = t.caretX + 16; if (x + w > W) x = t.caretX - w - 16; if (x < 0) x = Math.max(0, (W - w) / 2);
  el.style.left = x + 'px'; el.style.top = Math.max(0, Math.min(t.caretY - hh / 2, ch.canvas.clientHeight - hh)) + 'px'; };
 const bar = (cv, labels, data, color, ytitle, f, xp = []) => { if (!cv || Chart.getChart(cv)) return;
  const ch = new Chart(cv, {type: 'bar', data: {labels, datasets: [{data, backgroundColor: color, borderRadius: 4, borderSkipped: 'start', maxBarThickness: 34}]}, plugins: xp,
   options: {responsive: true, maintainAspectRatio: false, interaction: {mode: 'index', intersect: false}, plugins: {legend: {display: false}, tooltip: {enabled: false, external: tip(f)}},
    scales: {x: {grid: {display: false}, ticks: {color: muted, maxRotation: 0, autoSkip: true, font: {size: 12}, callback(v) { return window.TWO ? TWO(this.getLabelForValue(v)) : this.getLabelForValue(v); }}},
     y: {beginAtZero: true, grid: {color: grid}, ticks: {color: muted, precision: 0}, title: {display: true, text: ytitle, color: muted}}}}});
  document.addEventListener('touchstart', e => { if (e.target !== cv) { const el = cv.parentNode.querySelector('.ctt'); if (el) el.style.opacity = 0; ch.tooltip.setActiveElements([], {x: 0, y: 0}); ch.update('none'); } }, {passive: true}); return ch; };
 const pctOf = i => Math.round(X.reach[i] / X.mp * 100), lbl = s => s > 10 ? s + '+' : String(s), has = X.playing.length > 0, leftAt = i => X.reach[i] - (X.playing[i] || 0);
 const range = i => { const a = X.steps[i], b = X.steps[i + 1]; return b === undefined ? `level ${a}+` : b === a + 1 ? `level ${a}` : `levels ${a}–${b - 1}`; };
 const gf = document.getElementById('gfun');
 const FUN1 = X => { const pctOf = i => Math.round(X.reach[i] / X.mp * 100), has = X.playing.length > 0, leftAt = i => X.reach[i] - (X.playing[i] || 0);
  const range = i => { const a = X.steps[i], b = X.steps[i + 1]; return b === undefined ? `level ${a}+` : b === a + 1 ? `level ${a}` : `levels ${a}–${b - 1}`; };
  if (!X.steps.length || !X.mp) return; const left = dark ? '#55544f' : '#c9c7bd';
  const ds = has ? [{label: 'Still playing', data: X.playing, backgroundColor: '#12A4A4', maxBarThickness: 34}, {label: 'Quit (9+ days away)', data: X.steps.map((s, i) => leftAt(i)), backgroundColor: left, maxBarThickness: 34}] : [{data: X.reach, backgroundColor: '#12A4A4', maxBarThickness: 34}];
  const pcts = {id: 'pcts', afterDatasetsDraw(ch) { const c = ch.ctx, m = ch.getDatasetMeta(ch.data.datasets.length - 1); c.save(); c.fillStyle = muted; c.font = '10px system-ui, sans-serif'; c.textAlign = 'center'; c.textBaseline = 'bottom';
   X.steps.forEach((s, i) => { const b = m.data[i]; if (b) c.fillText(pctOf(i) + '%', b.x, ch.scales.y.getPixelForValue(X.reach[i]) - 3); });
   c.fillStyle = '#E24B4A'; c.font = '600 11px system-ui, sans-serif';   // Guy, Nov 8: players lost between back-to-back levels, in red
   X.steps.forEach((s, i) => { const a = m.data[i], b = m.data[i + 1], d = X.reach[i] - X.reach[i + 1]; if (!a || !b || X.steps[i + 1] !== s + 1 || d < Math.max(5, X.mp * 0.05)) return;
    c.fillText('\u2212' + n(d), (a.x + b.x) / 2, ch.scales.y.getPixelForValue(X.reach[i]) - 15); }); c.restore(); }};
  const f = i => `<div class="ctt-h">Reached level ${lbl(X.steps[i])}</div><div class="ctt-r">${pl(X.reach[i], 'player')} (${pctOf(i)}% of ${n(X.mp)})</div>` + (has ? `<div class="ctt-r">${n(X.playing[i])} still playing · ${n(leftAt(i))} quit</div><div class="ctt-r">${n(leftAt(i) - (i + 1 < X.steps.length ? leftAt(i + 1) : 0))} last seen at ${range(i)}</div>` : '');
  const ch = new Chart(gf, {type: 'bar', plugins: [pcts], data: {labels: X.steps.map(lbl), datasets: ds},
   options: {responsive: true, maintainAspectRatio: false, layout: {padding: {top: 30}}, interaction: {mode: 'index', intersect: false}, plugins: {legend: {display: false}, tooltip: {enabled: false, external: tip(f)}},
    scales: {x: {stacked: true, grid: {display: false}, ticks: {color: muted, maxRotation: 0, autoSkip: false, font: {size: innerWidth < 500 ? 9 : 11}}, title: {display: true, text: 'Level reached', color: muted}},
     y: {stacked: true, beginAtZero: true, grid: {color: grid}, ticks: {color: muted, precision: 0}, title: {display: true, text: 'Players', color: muted}}}}});
  document.addEventListener('touchstart', e => { if (e.target !== gf) { const el = gf.parentNode.querySelector('.ctt'); if (el) el.style.opacity = 0; ch.tooltip.setActiveElements([], {x: 0, y: 0}); ch.update('none'); } }, {passive: true}); };
 window.FUNDRAW = set => { if (!gf) return; const o = Chart.getChart(gf); if (o) o.destroy(); FUN1(set === 'vf' && X.vfun ? X.vfun : set === 'pre' && X.pfun ? X.pfun : (X.xfun || {})[set] || X); };   // Guy, Nov 16: All / 1.3.11+
 if (gf && !Chart.getChart(gf)) FUNDRAW((document.getElementById('gsel') || {}).value || 'all');
 const gr = document.getElementById('grw');
 if (gr && !Chart.getChart(gr)) { const f = i => `<div class="ctt-h">${SOFAR(X.full[i])} · ${pl(X.rwd[i] || 0, 'video')}</div><div class="ctt-r">Week before (${X.pfull[i]}): ${pl(X.rwp[i] || 0, 'video')}</div>`;
  const line = (label, data, color, dash) => ({label, data, borderColor: color, backgroundColor: color, borderDash: dash, borderWidth: 2, pointRadius: 3, tension: 0.2, spanGaps: true});
  window.__grw = new Chart(gr, {type: 'line', data: {labels: X.labels, datasets: [line('Rewarded videos', X.rwd, '#12A4A4', []), line('Same day, week before', X.rwp, muted, [5, 4])]},
   options: {responsive: true, maintainAspectRatio: false, interaction: {mode: 'index', intersect: false}, plugins: {legend: {display: true, labels: {color: muted, boxWidth: 18, boxHeight: 2}}, tooltip: {enabled: false, external: tip(f)}},
    scales: {x: {grid: {display: false}, ticks: {color: muted, maxRotation: 0, autoSkip: false, font: {size: innerWidth < 500 ? 11 : 12}, callback(v) { return window.TWO ? TWO(this.getLabelForValue(v)) : this.getLabelForValue(v); }}},   // Guy, Dec 19: same days + labels as Reward videos by version
     y: {beginAtZero: true, grid: {color: grid}, ticks: {color: muted, precision: 0}, title: {display: innerWidth >= 500, text: 'Rewarded videos', color: muted}}}}}); }
 const gv = document.getElementById('grwv');   // Guy, Dec 2: reward videos by version (finished bars, offered line)
 if (gv && !Chart.getChart(gv)) { const R = X.rwv, C = R.c;   // Guy, Dec 4: one fixed color per version; Dec 8: per version group
  const off = X.labels.map((_, i) => R.names.reduce((a, k) => a + R.g[k].o[i], 0));
  const f = i => `<div class="ctt-h">${SOFAR(X.full[i])}</div>` + R.names.map(k => `<div class="ctt-r">${k}: ${n(R.g[k].w[i])} finished of ${n(R.g[k].o[i])} offered</div>`).join('');
  const chv = new Chart(gv, {data: {labels: X.labels, datasets: [...R.names.map((k, j) => ({type: 'bar', label: k, data: R.g[k].w, backgroundColor: C[j], stack: 'w', yAxisID: 'y', maxBarThickness: 34})),
   {type: 'line', label: 'Offered (right)', data: off, borderColor: muted, backgroundColor: muted, borderDash: [4, 3], borderWidth: 1.5, pointRadius: 0, tension: 0.2, yAxisID: 'y2'}]},
   options: {responsive: true, maintainAspectRatio: false, interaction: {mode: 'index', intersect: false}, plugins: {legend: {display: true, labels: {color: muted, boxWidth: 12}}, tooltip: {enabled: false, external: tip(f)}},
    scales: {x: {stacked: true, grid: {display: false}, ticks: {color: muted, maxRotation: 0, autoSkip: false, font: {size: innerWidth < 500 ? 11 : 12}, callback(v) { return window.TWO ? TWO(this.getLabelForValue(v)) : this.getLabelForValue(v); }}},   // every day labeled, like Players per day
     y: {stacked: true, beginAtZero: true, grid: {color: grid}, ticks: {color: muted, precision: 0}, title: {display: innerWidth >= 500, text: 'Finished', color: muted}},
     y2: {position: 'right', beginAtZero: true, grid: {display: false}, ticks: {color: muted, precision: 0}, title: {display: innerWidth >= 500, text: 'Offered', color: muted}}}}});
  const tw = X.labels.map((_, i) => R.names.reduce((a, k) => a + (R.g[k].w[i] || 0), 0)), top = window.__grw;
  if (top) { const M = Math.max(1, ...tw, ...X.rwd.map(v => v || 0), ...X.rwp.map(v => v || 0)), st = M <= 50 ? 10 : M <= 200 ? 20 : M <= 500 ? 50 : 100, ym = Math.ceil(M / st) * st;   // Guy, Dec 19: "the top chart should match the bottom chart in scale/days": one left-axis top for both
   top.options.scales.y.max = ym; chv.options.scales.y.max = ym; top.stop(); top.update('none'); chv.update('none'); }
  const sync = (a, b) => { if (!top) return; top.data.labels = X.labels.slice(a, b); top.data.datasets[0].data = X.rwd.slice(a, b); top.data.datasets[1].data = X.rwp.slice(a, b); top.$off = a; top.stop(); top.update('none'); };   // Dec 20 (Guy's phone: points bunched left): stop the opening animation first, like RANGE does   // Rewarded videos per day follows the drag bar's days
  if (window.RANGE) RANGE(chv, X.labels, tw, document.getElementById('rngrv'), document.getElementById('rngrvl'), sync); }   // Guy, Dec 6: drag bar + day labels like the other bar charts
 const gc = document.getElementById('gcmp');   // Guy, Nov 16: "Did 1.3.11 help?" is back: new players on the new version vs before it
 if (gc && !Chart.getChart(gc) && X.cnew.length) { const f = i => `<div class="ctt-h">Reached level ${lbl(X.steps[i])}</div><div class="ctt-r">${X.cver}+: ${X.cnew[i]}% of ${n(X.cn)}</div><div class="ctt-r">${X.cbase ? X.cbase + '+' : 'Before'}: ${X.cold[i]}% of ${n(X.co)}</div>`;
  const line = (label, data, color, dash) => ({label, data, borderColor: color, backgroundColor: color, borderDash: dash, borderWidth: 2, pointRadius: 3, tension: 0.2});
  new Chart(gc, {type: 'line', data: {labels: X.steps.map(lbl), datasets: [line(X.cver + '+', X.cnew, '#12A4A4', []), line(X.cbase ? X.cbase + '+' : 'Before ' + X.cver, X.cold, muted, [5, 4])]},
   options: {responsive: true, maintainAspectRatio: false, interaction: {mode: 'index', intersect: false}, plugins: {legend: {display: true, labels: {color: muted, boxWidth: 18, boxHeight: 2}}, tooltip: {enabled: false, external: tip(f)}},
    scales: {x: {grid: {display: false}, ticks: {color: muted, maxRotation: 0, autoSkip: false, font: {size: innerWidth < 500 ? 9 : 11}}, title: {display: true, text: 'Level reached', color: muted}},
     y: {beginAtZero: true, max: 100, grid: {color: grid}, ticks: {color: muted, callback: v => v + '%'}, title: {display: true, text: 'New players', color: muted}}}}}); }
 const gl = document.getElementById('glv');
 window.LVDRAW = set => { const Y = set === 'vf' && X.vlv ? X.vlv : set === 'pre' && X.plv ? X.plv : (X.xlv || {})[set] || X; if (!gl) return; const old = Chart.getChart(gl); if (old) old.destroy(); if (!Y.lvn.length) return; LV1(Y); };   // Guy, Nov 16: All / 1.3.11+
 const LV1 = X => { const r = X.lvn.map((k, i) => X.lvs[i] ? Math.round(X.lvw[i] / X.lvs[i] * 100) : 0), g1 = k => k === 1, rr = r.filter((v, i) => !g1(X.lvn[i])), hard = [...rr].sort((a, b) => a - b)[Math.min(2, rr.length - 1)];   // Guy, Nov 12: level 1 is guided, not hard; players who don't finish it left the game
  const f = i => `<div class="ctt-h">Level ${X.lvn[i]} · ${r[i]}% win rate</div><div class="ctt-r">${n(X.lvw[i])} of ${pl(X.lvs[i], 'player')} beat it</div><div class="ctt-r">${pl(X.lvt[i], 'try', )}`.replace('trys', 'tries') + (X.lvs[i] ? ` · ${(X.lvt[i] / X.lvs[i]).toFixed(1)} per player` : '') + '</div>' + (g1(X.lvn[i]) ? `<div class="ctt-r">Guided level: the ${n(X.lvs[i] - X.lvw[i])} who didn't beat it left the game</div>` : '');
  const ch = new Chart(gl, {type: 'bar', data: {labels: X.lvn.map(String), datasets: [{data: r, backgroundColor: c => { const i = c.dataIndex + (c.chart.$off || 0), v = r[i]; return g1(X.lvn[i]) ? muted : v <= hard && v < 100 ? '#E24B4A' : '#12A4A4'; }, borderRadius: 4, borderSkipped: 'start', maxBarThickness: 34}]},
   options: {responsive: true, maintainAspectRatio: false, interaction: {mode: 'index', intersect: false}, plugins: {legend: {display: false}, tooltip: {enabled: false, external: tip(f)}},
    scales: {x: {grid: {display: false}, ticks: {color: muted, maxRotation: 0, autoSkip: false, font: {size: 12}}, title: {display: true, text: 'Level', color: muted}},
     y: {beginAtZero: true, max: 100, grid: {color: grid}, ticks: {color: muted, callback: v => v + '%'}, title: {display: true, text: 'Win rate', color: muted}}}}});
  const ob = document.getElementById('rnglv'), lb = document.getElementById('rnglvl');   // Guy, Dec 6: drag bar like the other bar charts; a fresh bar each redraw (version picker) so old drag handlers don't follow
  if (ob && lb && window.RANGE) { const nb = ob.cloneNode(true); ob.replaceWith(nb); nb.hidden = true; lb.hidden = true; RANGE(ch, X.lvn.map(String), X.lvs, nb, lb, (a, b) => { lb.children[0].textContent = 'Level ' + X.lvn[a]; lb.children[1].textContent = 'Level ' + X.lvn[b - 1]; }, 0); }
  document.addEventListener('touchstart', e => { if (e.target !== gl) { const el = gl.parentNode.querySelector('.ctt'); if (el) el.style.opacity = 0; ch.tooltip.setActiveElements([], {x: 0, y: 0}); ch.update('none'); } }, {passive: true}); };
 if (gl && !Chart.getChart(gl)) LVDRAW((document.getElementById('gsel') || {}).value || 'all');
 const avgLn = {id: 'avgln', afterDatasetsDraw(ch) { const o = ch.$off || 0, T = X.labels.length - 1, v = ch.data.datasets[0].data.filter((_, i) => o + i !== T); if (!v.length) return;   // Guy, Nov 28: dashed line = average players per day over the days shown (today left out, it isn't over)
  const a = v.reduce((t, x) => t + (x || 0), 0) / v.length, y = ch.scales.y.getPixelForValue(a), {left, right} = ch.chartArea, c = ch.ctx, k = dark ? '#e8e6df' : '#3d3d3a';
  c.save(); c.strokeStyle = k; c.lineWidth = 1.5; c.setLineDash([6, 4]); c.beginPath(); c.moveTo(left, y); c.lineTo(right, y); c.stroke(); c.setLineDash([]);
  c.fillStyle = k; c.font = '600 11px system-ui, sans-serif'; c.textAlign = 'right'; c.textBaseline = 'bottom'; c.fillText(`Avg ${Math.round(a)}/day, days shown`, right - 2, y - 3); c.restore(); }};
 const gdc = bar(document.getElementById('gday'), X.labels, X.players, '#8E6FD8', 'Players', i => X.wait && i === X.players.length - 1 ? `<div class="ctt-h">${SOFAR(X.full[i])}</div><div class="ctt-r">Today's count is still loading</div>` : `<div class="ctt-h">${SOFAR(X.full[i])} · ${pl(X.players[i], 'player')}</div>` + ((X.late || [])[i] ? `<div class="ctt-r">${n(X.late[i])} not in Firebase yet</div>` : '')
  + `<div class="ctt-r">${pl(X.level_up[i], 'new level')} beaten · ${n(X.tries[i])} ${X.tries[i] === 1 ? 'try' : 'tries'}</div><div class="ctt-r">${pl(X.ads[i], 'ad view')}` + (X.players[i] ? ` (${(X.ads[i] / X.players[i]).toFixed(1)} per player)` : '') + '</div>'
  + `<div class="ctt-r">${n(X.stir_nt[i])} Super Stir · ${n(X.solve_nt[i])} Super Solve · ${pl(X.purchase_ok[i], 'purchase')}</div>`, [avgLn]);
 if (gdc && window.RANGE) RANGE(gdc, X.labels, X.players, document.getElementById('rngg'), document.getElementById('rnggl')); }; </script>""".replace("__DATA__", json.dumps(data))
    stale_note = f"<p class='sub' style='color:#C0392B'>Google Analytics didn't answer this run; showing the last numbers from {e(GAME['_stale'])}.</p>" if GAME.get("_stale") else ""
    if GAME.get("_hourly"):   # Guy, Dec 15: game stats refresh once an hour (at :10)
        stale_note = f"<p class='sub'>Game stats from {e(GAME['_hourly'])} (they refresh once an hour).</p>"
        if GAME.get("_dayold"):   # Dec 24: first runs after midnight
            stale_note = f"<p class='sub'>Game stats are from {e(GAME['_hourly'])}. Today's are still being pulled.</p>"
    return (f"<style>.sh3{{font-size:18px;margin:22px 0 4px}} .gst{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin:4px 0 18px}} "
            f".gt{{border:1px solid var(--line);border-radius:10px;padding:9px 11px;display:flex;flex-direction:column;gap:1px}} .gt b{{font-size:20px;font-weight:600;font-variant-numeric:tabular-nums}} "
            f".gctl{{display:inline-flex;flex-wrap:wrap;gap:8px;align-items:center;vertical-align:middle}} .gctl>*{{margin:0!important}} @media(max-width:640px){{.gctl{{display:flex;margin-top:8px}}}}"
            f".gdef{{font:inherit;font-size:14px;padding:5px 12px;margin-left:6px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--ink);cursor:pointer;vertical-align:middle}} .gdef:disabled{{color:var(--muted);cursor:default}} .gcard{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin:0 0 14px}} @media (max-width:700px){{.gcard{{padding:14px 12px}}}} .gcard .gt{{background:var(--bg);border-color:transparent}} .gst[hidden]{{display:none}} .dv{{margin:4px 0 18px}} .dvg{{margin:10px 0 4px}} .dvh{{font-weight:600;font-size:14px;margin-bottom:3px}} .dvs .dvh{{font-weight:400;padding-left:22px}} .dvr{{display:grid;grid-template-columns:120px 1fr 84px;align-items:center;gap:8px;margin:3px 0}} @media (max-width:700px){{.dvr{{grid-template-columns:92px 1fr 74px}}}} .dvl{{font-size:12px;color:var(--ink2)}} .dvt{{position:relative;height:16px;background:var(--bg);border-radius:4px}} .dvcut{{position:absolute;right:-7px;top:50%;transform:translateY(-50%);font-size:9px;color:var(--ink);line-height:1}} .dvc.open:after{{display:none}} .dvb{{height:100%;border-radius:4px}} .dvb.few{{opacity:.35}} .dvc{{position:absolute;top:7px;height:2px;background:var(--ink)}} .dvc:before,.dvc:after{{content:'';position:absolute;top:-4px;width:2px;height:10px;background:var(--ink)}} .dvc:before{{left:0}} .dvc:after{{right:0}} .dvv{{font-weight:600;font-size:14px;line-height:1.1}} .dvv small{{display:block;font-weight:400;font-size:10px;color:var(--muted);white-space:nowrap}} .dve{{position:absolute;left:6px;top:1px;font-size:11px;color:var(--muted)}} .dvx{{position:relative;height:14px;margin:6px 92px 0 128px;font-size:10px;color:var(--muted)}} @media (max-width:700px){{.dvx{{margin:6px 82px 0 100px}} .dvx .dvo{{display:none}}}} .dvx span{{position:absolute;transform:translateX(-50%)}} .dvk{{font-size:11px;color:var(--muted);margin:10px 0 0}} .gsel,.psel{{margin-left:8px;font:inherit;font-size:14px;padding:4px 8px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--ink)}} .gt span{{font-size:13px;color:var(--ink2)}} .gt small{{font-size:11px;color:var(--muted);line-height:1.3}} .gcmp{{font-style:normal;font-size:11px;font-weight:600;margin-top:3px}} .gcmp.up{{color:#1a8f4a}} .gcmp.down{{color:#c0392b}} .gcmp.same{{color:var(--muted)}} :root{{--gleft:#c9c7bd}} @media (prefers-color-scheme:dark){{:root{{--gleft:#55544f}}}} .gk{{font-size:12px;color:var(--muted);margin-right:12px;white-space:normal}} .gk i{{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px}} @media (max-width:700px){{.gst{{grid-template-columns:1fr 1fr}} .gt b{{font-size:18px}}}}</style>"
            f"<h2 class='sh' id='sec-game'>Game Analytics</h2><section class='gcard'>{stale_note}<p class='sub' style='margin-top:0'>From Firebase (Google Analytics). <span class='gctl'>{gsel_html}</span></p><h3 class='sh3'>Game stats</h3>{tiles_html}{quiet_html}<span id='sec-ret'></span>{d1v_html}"   # Guy, Nov 16: one header, one note, one filter for all game charts; no descriptions under chart titles
            f"<h3 class='sh3'>How far players get</h3><p class='sub'>Every player since Nov 1 (or since the version came out). Follows the version drop-down only; the Typical furthest level card covers the chosen days.</p>{legend}{funnel}{rewarded}{winrate}"   # Guy, Dec 2: "Did 1.3.20+ help?" removed ("has always and will always look like this")
            f"<h3 class='sh3'>Players per day</h3>"
            f"<div class='chart' style='height:260px'><canvas id='gday' role='img' aria-label='Active players per day on all versions'></canvas></div>{RNG('rngg')}</section>{js}{GSEL_JS if VB else ''}")


def time_section(posts, now):
    """Which posting time gets the most views: public posts grouped by the hour they went up (Eastern)."""
    rows = []
    for r in posts:
        try:
            t = dt.datetime.strptime(r["created"], "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        age = max((now - t).total_seconds() / 86400, 1.0)   # days live, at least 1
        h = t.hour if t.hour >= 5 else t.hour + 24
        slot = next(n for n, a, b in SLOTS if a <= h < b)
        rows.append((slot, r["site"], r["views"], r["views"] / age))
    if not rows:
        return ""
    e = html.escape
    out, best = [], None
    for name, a, b in SLOTS:
        rs = [x for x in rows if x[0] == name]
        if not rs:
            continue
        n, avg_v, per_day = len(rs), sum(x[2] for x in rs) / len(rs), sum(x[3] for x in rs) / len(rs)
        by_site = {p: [x for x in rs if x[1] == p] for p in PLAT}
        site_cells = "".join(f"<td class='hs'>{(sum(x[2] for x in v) / len(v)):,.0f} <small>({len(v)})</small></td>" if v else "<td class='hs'>—</td>" for p, v in by_site.items())
        label = f"{name} <small>{(a % 24):d}:00–{((b - 1) % 24):d}:59</small>"
        out.append([name, n, avg_v, per_day, f"<tr data-slot='{name}'><th class='rl'>{label}</th><td>{n}</td><td>{avg_v:,.0f}</td><td>{per_day:,.0f}</td>{site_cells}</tr>"])
        if best is None or per_day > best[3]:
            best = out[-1]
    trs = "".join(x[4].replace("<tr ", "<tr class='bestrow' ") if x is best else x[4] for x in out)
    heads = "".join(f"<th class='hs'>{NAME[p]}</th>" for p in PLAT)
    return (f"<h2 class='sh' id='sec-best'>Best posting time</h2><p class='sub'>Public posts grouped by the hour they went up (Eastern). "
            f"Views per day = views divided by days since posting, so new posts compare fairly with old ones. Best: <b>{e(best[0])}</b> "
            f"({best[1]} post(s), {best[3]:,.0f} views per post per day). Small numbers; treat as a hint until there are more posts.</p>"
            f"<div class='wrap'><table class='slots'><thead><tr><th class='rl'>Posted</th><th>Posts</th><th>Avg views</th><th>Views / day</th>{heads}</tr></thead>"
            f"<tbody>{trs}</tbody></table></div><p class='note hsn'>Site columns: average views per post (number of posts).</p>")


SHORT = {"instagram": "IG", "facebook": "FB", "youtube": "YT", "tiktok": "TT"}   # phone labels (Guy, Oct 25)



# Guy, Oct 31: click the countries total -> world map (Guy, Nov 5: blue = fewer downloads, orange = more) + every country by region; hover a region for its countries
# ISO alpha-2 + ISO numeric (world-atlas map id; 000 = not on the map) + continent (Guy, Oct 31: traditional continents):
# N North America (incl. Central America + Caribbean), S South America, E Europe (incl. Russia, Cyprus), A Asia (incl. Caucasus), M Middle East (incl. Turkey; Guy, Oct 31: Asia was too big), F Africa, O Oceania
GEO = """US840N CA124N BM060N GL304N PM666N MX484N GT320N BZ084N SV222N HN340N NI558N CR188N PA591N CU192N JM388N HT332N DO214N PR630N BS044N BB052N TT780N AG028N DM212N GD308N KN659N LC662N VC670N AI660N KY136N VG092N VI850N TC796N MS500N AW533N CW531N SX534N MF663N BL652N GP312N MQ474N BQ535N
CO170S VE862S GY328S SR740S EC218S PE604S BO068S BR076S PY600S UY858S AR032S CL152S FK238S GF254S
GB826E IE372E FR250E DE276E NL528E BE056E LU442E CH756E AT040E IT380E ES724E PT620E AD020E MC492E SM674E VA336E MT470E LI438E DK208E NO578E SE752E FI246E IS352E FO234E AX248E EE233E LV428E LT440E PL616E CZ203E SK703E HU348E SI705E HR191E BA070E RS688E ME499E MK807E AL008E XK000E GR300E BG100E RO642E MD498E UA804E BY112E RU643E CY196E JE832E GG831E IM833E GI292E
GE268A AM051A AZ031A KZ398A UZ860A TM795A KG417A TJ762A IN356A PK586A BD050A NP524A BT064A LK144A MV462A AF004A CN156A HK344A MO446A TW158A JP392A KR410A KP408A MN496A VN704A LA418A KH116A TH764A MM104A MY458A SG702A BN096A ID360A PH608A TL626A
TR792M IL376M PS275M LB422M SY760M JO400M IQ368M IR364M SA682M YE887M OM512M AE784M QA634M BH048M KW414M
MA504F DZ012F TN788F LY434F EG818F EH732F DJ262F NG566F GH288F CI384F SN686F ML466F BF854F NE562F TD148F CM120F CF140F GA266F CG178F CD180F GQ226F ST678F CV132F GM270F GW624F GN324F SL694F LR430F TG768F BJ204F MR478F SD729F SS728F ET231F ER232F SO706F KE404F UG800F TZ834F RW646F BI108F MW454F ZM894F ZW716F MZ508F AO024F NA516F BW072F ZA710F LS426F SZ748F MG450F MU480F SC690F KM174F RE638F YT175F SH654F
PG598O AU036O NZ554O FJ242O SB090O VU548O NC540O PF258O WS882O TO776O KI296O FM583O MH584O PW585O NR520O TV798O GU316O MP580O AS016O CK184O NU570O WF876O NF574O"""

CMAP_CSS = """
.cmnt{width:100%;border-collapse:collapse;margin:6px 0 16px} .cmnt td{padding:8px 6px;border-bottom:1px solid var(--line);font-size:15px} .cmnt td small{color:var(--muted);font-size:12px;margin-left:4px}
.cmnt td.cmnf{width:34px;font-size:24px;line-height:1;text-align:left} .cmnt td.cmnm{text-align:left;width:auto} .cmnt td.cmnn{text-align:right;font-weight:600;font-variant-numeric:tabular-nums} .cmne{color:var(--muted);font-size:14px;margin:6px 0 16px}
.cmcg{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:0 18px;margin:6px 0 16px} .cmcg div{display:flex;align-items:center;gap:8px;padding:7px 0;border-bottom:1px solid var(--line);font-size:14px;min-width:0} .cmcg i{font-style:normal;font-size:20px;line-height:1;flex:none} .cmcg span{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap} .cmcg span small{color:var(--muted);font-size:11px} .cmcg b{font-weight:600;font-variant-numeric:tabular-nums;flex:none}
@media (max-width:700px){.cmcg{grid-template-columns:repeat(3,minmax(0,1fr));gap:0 10px} .cmcg div{gap:5px;font-size:12px} .cmcg i{font-size:16px}}   /* Guy, Dec 2: 4 countries wide on desktop, 3 on phones */
.cclick{cursor:pointer;text-decoration:underline dotted;text-underline-offset:3px}
.cmo{position:fixed;inset:0;z-index:50;background:rgba(0,0,0,.45);display:flex;align-items:flex-start;justify-content:center;overflow-y:auto;padding:24px 16px}
.cmo[hidden]{display:none}
.cmc{background:var(--card);color:var(--ink);border-radius:16px;max-width:980px;width:100%;padding:18px 20px 22px;box-shadow:0 12px 40px rgba(0,0,0,.3);position:relative}
.cmh{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;padding-right:40px}
.cmsec{margin:16px 0 4px;font-weight:600;font-size:16px}
.cmh h2{margin:0;font-size:22px} .cmh small{color:var(--muted);font-size:13px}
.cmx{position:absolute;top:12px;right:14px;border:0;background:none;color:var(--ink2);font-size:26px;line-height:1;cursor:pointer;padding:4px 8px}
#cmsvg{width:100%;height:auto;display:block;margin:10px 0 4px}
#cmsvg path{stroke:var(--card);stroke-width:.4}
.cmleg{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--muted);margin-bottom:14px}
.cmleg i{display:block;width:140px;height:9px;border-radius:5px}
.cmreg{border-top:1px solid var(--line);padding:10px 0 6px}
.cmrh{display:inline-flex;gap:8px;align-items:baseline;font-weight:700;font-size:16px}
#cmsvg path[data-n],.usm path{cursor:pointer}
.usm{width:100%;height:auto;display:block;margin:8px auto 4px;max-width:820px} .usm path{stroke:#8a8a8a;stroke-width:1;pointer-events:all} .usm line{stroke:#8a8a8a;stroke-width:1;pointer-events:none} .usm text{font-weight:600;pointer-events:none} .usm .o{fill:var(--ink)}
.usn{display:block;color:var(--muted);font-size:12px;margin:4px 0 8px} .usleg{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12px;color:var(--muted);margin-top:8px} .usleg span{display:flex;align-items:center;gap:5px} .usleg i{width:13px;height:13px;border-radius:3px;box-sizing:border-box;border:1px solid #8a8a8a}
.cmrh small{color:var(--muted);font-weight:500;font-size:13px}
.cmg{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:2px 18px;margin-top:6px;font-size:14px}
.cmg div{display:flex;justify-content:space-between;gap:8px;padding:2px 0;border-bottom:1px dashed var(--line)}
.cmg b{font-weight:600;font-variant-numeric:tabular-nums}
.cmtt{position:fixed;z-index:60;pointer-events:none;background:rgba(18,18,20,.82);-webkit-backdrop-filter:blur(12px);backdrop-filter:blur(12px);color:#fff;border-radius:12px;padding:10px 14px;font-size:14px;line-height:1.5;box-shadow:0 8px 28px rgba(0,0,0,.28);max-width:300px}
.cmtt[hidden]{display:none}
.cmtt h4{margin:0 0 4px;font-size:15px}
.cmtt div{display:flex;justify-content:space-between;gap:16px}
@media (max-width:700px){.cmo{padding:10px 8px}.cmc{padding:14px 12px 18px}.cmh h2{font-size:19px}.cmg{grid-template-columns:repeat(2,minmax(0,1fr));gap:2px 12px;font-size:13px}.cmg span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
"""

CMAP_JS = """
(() => {
  const REG = {N:'North America', S:'South America', E:'Europe', A:'Asia', M:'Middle East', F:'Africa', O:'Oceania'};
  const G = {}; CM_GEO.trim().split(/\\s+/).forEach(e => G[e.slice(0, 2)] = {id: e.slice(2, 5), r: e[5]});
  const dn = (() => { try { return new Intl.DisplayNames(['en'], {type: 'region'}); } catch (e) { return null; } })();
  const nm = c => { try { return (dn && dn.of(c)) || c; } catch (e) { return c; } };
  const ov = document.getElementById('cmap'), tt = document.getElementById('cmtt'), tot = Object.values(CM).reduce((a, b) => a + b, 0);
  const max = Math.max(...Object.values(CM));
  const t = v => Math.log(v) / Math.log(Math.max(max, 2));   // log scale: the US would wash out everyone else
  const LO = [41, 96, 214], HI = [231, 117, 35];   // same blue + orange as the legend
  const heat = v => { const k = max <= 1 ? 1 : t(v); return `rgb(${LO.map((c, i) => Math.round(c + (HI[i] - c) * k)).join(', ')})`; };
  const fmt = n => n.toLocaleString();
  // Guy, Nov 16: new countries (first download in the last 7 days): flag on the left, downloads on the right
  const flag = c => /^[A-Z]{2}$/.test(c) ? String.fromCodePoint(...[...c].map(ch => 127397 + ch.charCodeAt(0))) : '🏳️';
  const md = d => { const [, m, dd] = d.split('-').map(Number); return m + '/' + dd; };
  const newDraw = w => { const L = w === 'y' ? CM_NEW.filter(x => x[2] === CM_YDAY) : CM_NEW;   // Guy, Nov 16: Yesterday (default) / Last 7 days
   document.getElementById('cmnewb').innerHTML = (L.length ? `<div class="cmcg">${L.map(([c, n, d]) => `<div><i>${flag(c)}</i><span title="${nm(c)}">${nm(c)} <small>${md(d)}</small></span><b>${fmt(n)}</b></div>`).join('')}</div>` : `<p class="cmne">None ${w === 'y' ? 'yesterday' : 'in the last 7 days'}.</p>`);
   document.getElementById('cmnewn').textContent = L.length; };
  document.getElementById('cmnew').innerHTML = `<div class="cmreg"><span class="cmrh">New countries <small>first download · <span id="cmnewn"></span></small> <select id="cmnews" class="psel" aria-label="Period"><option value="y">Yesterday</option><option value="w">Last 7 days</option></select></span><div id="cmnewb"></div></div>`;
  document.getElementById('cmnews').addEventListener('change', e => newDraw(e.target.value)); newDraw('y');
  // Guy, Dec 2: downloads by country for a period (Today, Yesterday, Last 3 days, Last 7 days, Last month, This month) + Default button (saved in this browser)
  { const sel = document.getElementById('cmctp'), db = document.getElementById('cmctd'), DK = 'bl_cmct_default';
    const ds = (a, b) => { const o = []; for (let d = new Date(a + 'T12:00:00Z'); d.toISOString().slice(0, 10) <= b; d.setUTCDate(d.getUTCDate() + 1)) o.push(d.toISOString().slice(0, 10)); return o; };
    const back = n => { const d = new Date(CM_TODAY + 'T12:00:00Z'); d.setUTCDate(d.getUTCDate() - n); return d.toISOString().slice(0, 10); };
    const ms = CM_TODAY.slice(0, 8) + '01', lme = back(+CM_TODAY.slice(8, 10)), lms = lme.slice(0, 8) + '01';
    const R = {t: [CM_TODAY, CM_TODAY], y: [back(1), back(1)], '3': [back(2), CM_TODAY], '7': [back(6), CM_TODAY], lm: [lms, lme], tm: [ms, CM_TODAY]};
    const NM = {t: 'today', y: 'yesterday', '3': 'in the last 3 days', '7': 'in the last 7 days', lm: 'last month', tm: 'this month'};
    const last = Object.keys(CM_DC).sort().pop() || '';
    const rd = () => { try { return localStorage.getItem(DK) || '7'; } catch (e) { return '7'; } };
    const dmark = () => { const on = sel.value === rd(); db.textContent = on ? 'Default ✓' : 'Set as default'; db.disabled = on; };
    const ctDraw = () => { const [a, b] = R[sel.value], S = {}; ds(a, b).forEach(d => Object.entries(CM_DC[d] || {}).forEach(([c, n]) => S[c] = (S[c] || 0) + n));
      const L = Object.entries(S).sort((x, y) => y[1] - x[1] || nm(x[0]).localeCompare(nm(y[0]))), sum = L.reduce((t, x) => t + x[1], 0);
      const late = b > last ? ` · Apple's numbers come a day late${last ? ', through ' + md(last) : ''}` : '';
      document.getElementById('cmcts').textContent = `${fmt(sum)} download${sum === 1 ? '' : 's'} · ${L.length} ${L.length === 1 ? 'country' : 'countries'}${late}`;
      document.getElementById('cmctb').innerHTML = L.length ? `<div class="cmcg">${L.map(([c, n]) => `<div><i>${flag(c)}</i><span title="${nm(c)}">${nm(c)}</span><b>${fmt(n)}</b></div>`).join('')}</div>` : `<p class="cmne">No downloads ${NM[sel.value]} yet.</p>`; };
    { const v = rd(); if ([...sel.options].some(o => o.value === v)) sel.value = v; }
    db.addEventListener('click', () => { try { localStorage.setItem(DK, sel.value); } catch (e) {} dmark(); });
    sel.addEventListener('change', () => { ctDraw(); dmark(); }); ctDraw(); dmark(); }
  // list by region (most downloads first), countries most to least
  const by = {}; Object.entries(CM).forEach(([c, n]) => { const r = (G[c] || {}).r || '?'; (by[r] = by[r] || []).push([c, n]); });
  const regs = Object.entries(by).map(([r, l]) => [r, l.sort((a, b) => b[1] - a[1] || nm(a[0]).localeCompare(nm(b[0]))), l.reduce((a, x) => a + x[1], 0)]).sort((a, b) => b[2] - a[2]);
  const fbl = Object.entries(CM_FB).sort((a, b) => b[1] - a[1] || nm(a[0]).localeCompare(nm(b[0])));   // Guy, Dec 12: no App Store there, Firebase players
  const fbh = fbl.length ? `<div class="cmreg"><span class="cmrh">No App Store here · from Firebase <small>note only: ${fmt(fbl.reduce((a, x) => a + x[1], 0))} players since Nov 19 · ${fbl.length} ${fbl.length === 1 ? 'country' : 'countries'} · already counted by Apple under their store's country, not added to any count</small></span>`
    + `<div class="cmg">${fbl.map(([c, n]) => `<div><span>${nm(c)}</span><b>${fmt(n)}</b></div>`).join('')}</div></div>` : '';
  document.getElementById('cmlist').innerHTML = fbh + regs.map(([r, l, s]) => `<div class="cmreg"><span class="cmrh" data-r="${r}">${REG[r] || 'Other'} <small>${fmt(s)} downloads · ${l.length} ${l.length === 1 ? 'country' : 'countries'} · ${Math.round(s / tot * 100)}%</small></span>`
    + `<div class="cmg">${l.map(([c, n]) => `<div><span>${nm(c)}</span><b>${fmt(n)}</b></div>`).join('')}</div></div>`).join('');
  const show = (h, x, y) => { tt.innerHTML = h; tt.hidden = false; const w = tt.offsetWidth, ht = tt.offsetHeight;
    tt.style.left = Math.max(8, Math.min(innerWidth - w - 8, x + 14)) + 'px'; tt.style.top = Math.max(8, Math.min(innerHeight - ht - 8, y + 14)) + 'px'; };
  const hide = () => { tt.hidden = true; };
  let drawn = false;
  const load = src => new Promise((ok, no) => { const s = document.createElement('script'); s.src = src; s.onload = ok; s.onerror = no; document.head.appendChild(s); });
  const draw = async () => {
    if (drawn) return; drawn = true;
    const svg = document.getElementById('cmsvg');
    try {
      if (!window.d3) await load('https://cdnjs.cloudflare.com/ajax/libs/d3/7.8.5/d3.min.js');
      if (!window.topojson) await load('https://cdnjs.cloudflare.com/ajax/libs/topojson/3.0.2/topojson.min.js');
      const w = await fetch('https://cdn.jsdelivr.net/npm/world-atlas@2.0.2/countries-50m.json').then(r => r.json());
      const f = topojson.feature(w, w.objects.countries).features.filter(x => x.id !== '010');   // no Antarctica
      const byId = {}; Object.entries(CM).forEach(([c, n]) => { const g = G[c]; if (g && g.id !== '000') byId[g.id] = n; });
      const fbId = {}; Object.entries(CM_FB).forEach(([c, n]) => { const g = G[c]; if (g && g.id !== '000' && !byId[g.id]) fbId[g.id] = n; });
      const kosovo = CM.XK || 0, idReg = {}, idCode = {}; Object.entries(G).forEach(([c, g]) => { if (g.id !== '000') { idReg[g.id] = idReg[g.id] || g.r; idCode[g.id] = idCode[g.id] || c; } });
      const proj = d3.geoNaturalEarth1().fitSize([960, 470], {type: 'FeatureCollection', features: f}), path = d3.geoPath(proj);
      const empty = getComputedStyle(document.documentElement).getPropertyValue('--line').trim() || '#e1e0d9';
      svg.innerHTML = f.map(x => { const n = x.id ? byId[x.id] : (x.properties.name === 'Kosovo' ? kosovo : 0);
        const r = x.id ? idReg[x.id] : (x.properties.name === 'Kosovo' ? 'E' : null), c = x.id ? idCode[x.id] : (x.properties.name === 'Kosovo' ? 'XK' : null);
        const fv = !n && x.id ? fbId[x.id] : 0;   // Firebase-only country: striped, same colors
        return `<path d="${path(x)}" fill="${n ? heat(n) : fv ? 'url(#cmfb)' : empty}"${r ? ` data-r="${r}"` : ''} data-n="${(c ? nm(c) : x.properties.name).replace(/"/g, '')}" data-v="${n || 0}"${fv ? ` data-f="${fv}"` : ''}></path>`; }).join('')
        + `<defs><pattern id="cmfb" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="6" height="6" fill="${empty}"/><rect width="3" height="6" fill="${heat(1)}"/></pattern></defs>`;
      // Guy, Nov 2: hovering a country on the map shows only that country's downloads (tap on phones)
      const cTip = d => `<h4>${d.n}</h4>` + (+d.v ? `<div><span>Downloads</span><b>${fmt(+d.v)}</b></div>` : +d.f ? `<div><span>Players (Firebase, since Nov 19)</span><b>${fmt(+d.f)}</b></div><small>No App Store here: downloaded through another country's store</small>` : 'No downloads yet');
      svg.addEventListener('mousemove', e => { const d = e.target.dataset; d && d.n ? show(cTip(d), e.clientX, e.clientY) : hide(); });
      svg.addEventListener('mouseleave', hide);
      svg.addEventListener('click', e => { e.stopPropagation(); const d = e.target.dataset; d && d.n ? show(cTip(d), e.clientX, e.clientY) : hide(); });
    } catch (e) { svg.outerHTML = '<p style="color:var(--muted)">Map could not load (no connection?). The list below has every country.</p>'; }
  };
  // Guy, Dec 30 ("add this map to the social report, below the world map and the new countries section"): players by US state. No players = no fill, so it matches the background;
  // yellow, orange, red, dark red = more, the same colors in light and dark mode; every state with players shows its number
  const usDraw = async sv => { sv = sv && sv.tagName ? sv : document.getElementById('cmus'); if (!sv || sv.dataset.d) return; sv.dataset.d = 1;   // Guy, Dec 31: also drawn in the US players card's pop-up
    try {
      if (!window.d3) await load('https://cdnjs.cloudflare.com/ajax/libs/d3/7.8.5/d3.min.js');
      if (!window.topojson) await load('https://cdnjs.cloudflare.com/ajax/libs/topojson/3.0.2/topojson.min.js');
      const u = await fetch('https://cdn.jsdelivr.net/npm/us-atlas@3.0.1/states-10m.json').then(r => r.json()), path = d3.geoPath(d3.geoAlbersUsa().scale(1100).translate([425, 280]));
      const F = topojson.feature(u, u.objects.states).features.filter(x => path(x)), V = x => CM_US[x.properties.name] || 0, fill = v => v >= 10 ? '#8c0f1c' : v >= 5 ? '#dc3a22' : v >= 2 ? '#fb8c2e' : '#ffd84d';
      const fs = sv.clientWidth < 560 ? 25 : 17, OUT = {'Rhode Island': ['RI', 236], 'Massachusetts': ['MA', 168], 'Connecticut': ['CT', 202], 'New Jersey': ['NJ', 270], 'Delaware': ['DE', 304], 'Maryland': ['MD', 338], 'District of Columbia': ['DC', 372]}, NUDGE = {Florida: [14, 0], Alaska: [0, -6], Louisiana: [-12, 0], Michigan: [14, 26]};
      sv.innerHTML = F.map(x => `<path d="${path(x)}" fill="${V(x) ? fill(V(x)) : 'transparent'}" data-n="${x.properties.name}" data-v="${V(x)}"></path>`).join('') + F.filter(V).map(x => { const n = x.properties.name, v = V(x), [a, b] = path.centroid(x), o = OUT[n], d = NUDGE[n] || [0, 0];
        if (n === 'Hawaii') return `<text x="${a}" y="${b + 46}" font-size="${fs}" text-anchor="middle" class="o">HI ${v}</text>`;
        if (o) return `<line x1="${a}" y1="${b}" x2="${892 - fs * 2.9}" y2="${o[1] - 5}"></line><text x="896" y="${o[1]}" font-size="${fs}" text-anchor="end" class="o">${o[0]} ${v}</text>`;
        return `<text x="${a + d[0]}" y="${b + d[1] + fs * .35}" font-size="${fs}" text-anchor="middle" fill="${v >= 5 ? '#fff' : '#3a1400'}">${v}</text>`; }).join('');
      const tip = d => `<h4>${d.n}</h4>` + (+d.v ? `<div><span>Players</span><b>${fmt(+d.v)}</b></div>` : 'No players yet');
      sv.addEventListener('mousemove', e => { const d = e.target.dataset; d && d.n ? show(tip(d), e.clientX, e.clientY) : hide(); });
      sv.addEventListener('mouseleave', hide);
      sv.addEventListener('click', e => { e.stopPropagation(); const d = e.target.dataset; d && d.n ? show(tip(d), e.clientX, e.clientY) : hide(); });
    } catch (e) { sv.outerHTML = '<p class="cmne">US map could not load (no connection?).</p>'; }
  };
  // Guy, Dec 1: downloads by month / week / day (default month) with a dashed average line; the period still running is lighter and left out of the average
  const MO = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  const grp = (w, d) => { const [y, m, dd] = d.split('-').map(Number); if (w === 'm') return d.slice(0, 7); if (w === 'd') return d;
    const t = new Date(Date.UTC(y, m - 1, dd)); t.setUTCDate(t.getUTCDate() - (t.getUTCDay() + 6) % 7); return t.toISOString().slice(0, 10); };   // weeks start Monday
  const lab = (w, k) => { const p = k.split('-').map(Number); return w === 'm' ? MO[p[1] - 1] + ' ' + p[0] : p[1] + '/' + p[2]; };
  let dlc = null;
  const dlDraw = w => { const cv = document.getElementById('cmdlc'); if (!cv || !window.Chart) return;
    // Guy, Dec 1: second drop-down for the dates (All, This year, Last year, This month, Last month, Last 3 months = the 3 full months before this one + this month so far, lighter and out of the average)
    const r = document.getElementById('cmdlr').value, [ty, tm] = CM_TODAY.split('-').map(Number), mk = (y, m) => { while (m < 1) { m += 12; y--; } return y + '-' + String(m).padStart(2, '0'); };
    const inR = d => r === 'ty' ? d.slice(0, 4) === String(ty) : r === 'ly' ? d.slice(0, 4) === String(ty - 1) : r === 'tm' ? d.slice(0, 7) === mk(ty, tm) : r === 'lm' ? d.slice(0, 7) === mk(ty, tm - 1) : r === 'l3' ? d.slice(0, 7) >= mk(ty, tm - 3) : true;
    const ks = Object.keys(CM_DAY).sort().filter(inR), S = {}; ks.forEach(d => { const k = grp(w, d); S[k] = (S[k] || 0) + CM_DAY[d]; });
    if (r === 'l3' && !(grp(w, CM_TODAY) in S)) S[grp(w, CM_TODAY)] = 0;   // this month / week / day shows even before Apple's first numbers for it
    const K = Object.keys(S).sort(), cur = grp(w, CM_TODAY), done = K.filter(k => k !== cur), use = done.length ? done : K, avg = use.length ? use.reduce((a, k) => a + S[k], 0) / use.length : 0;
    document.getElementById('cmdls').textContent = K.length ? `average ${avg.toFixed(avg < 10 ? 1 : 0)} per ${w === 'm' ? 'month' : w === 'w' ? 'week' : 'day'}` : 'no downloads in these dates';
    const dark = matchMedia('(prefers-color-scheme: dark)').matches, muted = '#898781', grid = dark ? '#2c2c2a' : '#e1e0d9';
    if (dlc) dlc.destroy();
    dlc = new Chart(cv, {data: {labels: K.map(k => lab(w, k)), datasets: [
      {type: 'bar', label: 'Downloads', data: K.map(k => S[k]), backgroundColor: K.map(k => k === cur ? 'rgba(42,120,214,.35)' : '#2a78d6'), borderRadius: 3, order: 2},
      {type: 'line', label: 'Average', data: K.map(() => Math.round(avg * 10) / 10), borderWidth: 0, pointRadius: 0, pointHoverRadius: 0, order: 1}]},
      plugins: [{id: 'avgln', afterDatasetsDraw: c => { if (!K.length) return; const y = c.scales.y.getPixelForValue(avg), a = c.chartArea, x = c.ctx; x.save(); x.setLineDash([6, 4]); x.lineWidth = 1.5;
        x.strokeStyle = dark ? '#c9c8c2' : '#5f5e5a'; x.beginPath(); x.moveTo(a.left, y); x.lineTo(a.right, y); x.stroke();
        const t = avg.toFixed(avg < 10 ? 1 : 0); x.setLineDash([]); x.font = '600 12px -apple-system, system-ui, sans-serif'; x.textAlign = 'right'; x.textBaseline = 'bottom';
        const tw = x.measureText(t).width; x.fillStyle = dark ? 'rgba(31,31,29,.85)' : 'rgba(255,255,255,.85)'; x.fillRect(a.right - tw - 6, y - 17, tw + 6, 15);
        x.fillStyle = dark ? '#c9c8c2' : '#5f5e5a'; x.fillText(t, a.right - 3, y - 3); x.restore(); }}],   // full-width dashed average, its number at the far right (Guy, Dec 1)
      options: {responsive: true, maintainAspectRatio: false, animation: false, interaction: {mode: 'index', intersect: false},
        plugins: {legend: {display: false}, tooltip: {callbacks: {title: it => (w === 'w' ? 'Week of ' : '') + it[0].label + (K[it[0].dataIndex] === cur ? ' (so far)' : ''), label: c => `${c.dataset.label}: ${c.parsed.y.toLocaleString()}`}, filter: it => it.datasetIndex === 0}},
        scales: {x: {grid: {display: false}, ticks: {color: muted, maxRotation: 0, autoSkip: true, font: {size: 11}}}, y: {beginAtZero: true, grid: {color: grid}, ticks: {color: muted, precision: 0}}}}}); };
  // Guy, Dec 1: "Add a default button near the drop downs so I can set it" (saved in this browser, like the game stats Default button)
  const DK = 'bl_cmdl_default', sp = document.getElementById('cmdlp'), sr = document.getElementById('cmdlr'), db = document.getElementById('cmdld');
  const rd = () => { try { return (localStorage.getItem(DK) || 'm|all').split('|'); } catch (e) { return ['m', 'all']; } };
  const dmark = () => { const [g, r] = rd(), on = sp.value === g && sr.value === r; db.textContent = on ? 'Default ✓' : 'Set as default'; db.disabled = on; };
  { const [g, r] = rd(); if ([...sp.options].some(o => o.value === g)) sp.value = g; if ([...sr.options].some(o => o.value === r)) sr.value = r; }
  db.addEventListener('click', () => { try { localStorage.setItem(DK, sp.value + '|' + sr.value); } catch (e) {} dmark(); });
  sp.addEventListener('change', () => { dlDraw(sp.value); dmark(); });
  sr.addEventListener('change', () => { dlDraw(sp.value); dmark(); }); dmark();
  window.USMAP = usDraw;
  window.openCMap = () => { ov.hidden = false; document.body.style.overflow = 'hidden'; draw().then(usDraw); if (!dlc) dlDraw(document.getElementById('cmdlp').value); };
  const close = () => { ov.hidden = true; hide(); document.body.style.overflow = ''; };
  document.getElementById('cmx').onclick = close;
  ov.addEventListener('click', e => { if (e.target === ov) close(); else hide(); });
  addEventListener('keydown', e => { if (e.key === 'Escape' && !ov.hidden) close(); });
  document.querySelectorAll('.cclick').forEach(el => el.addEventListener('click', e => { e.preventDefault(); e.stopPropagation(); openCMap(); }));
})();
"""


def rmap_html():
    """Guy, Nov 26: ratings by country, only countries with ratings (click the US ratings tile)."""
    try:
        by = json.loads(REVIEWS.get("by") or "{}")
    except ValueError:
        by = {}
    if not REVIEWS.get("app_id"):
        return ""
    n = sum(v[0] for v in by.values()); avg = sum(v[0] * v[1] for v in by.values()) / n if n else None
    flag = lambda c: "".join(chr(0x1F1E6 + ord(x) - 65) for x in c) if len(c) == 2 and c.isalpha() else ""
    stars = lambda a: f"<span class='rst' role='img' aria-label='{a:.1f} out of 5 stars'><span class='rsb'>★★★★★</span><span class='rsf' style='width:{max(0, min(100, a / 5 * 100)):.0f}%'>★★★★★</span></span>"   # Guy, Nov 26: "look more like ratings on the app store": 5 stars filled to the average, then the count
    rows = "".join(f"<tr data-c='{c}'><td class='cmnf'>{flag(c)}</td><td class='cmnm rcn'>{c}</td><td class='rsc'>{stars(v[1])}</td><td class='cmnn'>{v[0]:,}</td></tr>" for c, v in sorted(by.items(), key=lambda x: (-x[1][0], x[0])))
    body = f"<table class='cmnt' id='rmt'>{rows}</table>" if rows else "<p class='cmne'>No ratings yet.</p>"
    return (f"<style>{CMAP_CSS} .rclick{{cursor:pointer}} .rclick:hover{{text-decoration:underline dotted;text-underline-offset:3px}} .rsc{{text-align:right;white-space:nowrap;padding-right:2px!important}} .rst{{position:relative;display:inline-block;font-size:17px;letter-spacing:1px;line-height:1;vertical-align:middle}} .rsb{{color:var(--muted);opacity:.4}} .rsf{{position:absolute;left:0;top:0;overflow:hidden;white-space:nowrap;color:var(--ink)}} #rmt td.cmnn{{width:1%;padding-left:8px}} .rhd{{display:flex;align-items:center;gap:8px;margin-top:4px;color:var(--muted);font-size:13px}} .rhd b{{font-size:30px;color:var(--ink);font-weight:700}}</style>"
            f"<div class='cmo' id='rmap' hidden><div class='cmc' style='max-width:520px'><button class='cmx' id='rmx' aria-label='Close'>×</button>"
            f"{retpop.ranks_html()}<div class='cmh'><h2>Ratings by country</h2></div>" + (f"<div class='rhd'><b>{avg:.1f}</b>{stars(avg)}<span>{n:,} {'Rating' if n == 1 else 'Ratings'} · {len(by):,} {'country' if len(by) == 1 else 'countries'}</span></div>" if avg is not None else "") + f"{body}{retpop.terms_html()}</div></div>"
            """<script>(() => { const ov = document.getElementById('rmap'); if (!ov) return; let dn = null; try { dn = new Intl.DisplayNames([navigator.language || 'en'], {type: 'region'}); } catch (e) {}
  ov.querySelectorAll('.rcn').forEach(td => { try { td.textContent = (dn && dn.of(td.textContent)) || td.textContent; } catch (e) {} });
  const close = () => { ov.hidden = true; document.body.style.overflow = ''; };
  document.getElementById('rmx').onclick = close; ov.addEventListener('click', e => { if (e.target === ov) close(); });
  addEventListener('keydown', e => { if (e.key === 'Escape' && !ov.hidden) close(); });
  document.querySelectorAll('.rclick').forEach(el => el.addEventListener('click', e => { e.preventDefault(); e.stopPropagation(); ov.hidden = false; document.body.style.overflow = 'hidden'; })); })();</script>""")


def _usage():   # Guy, Dec 8: Apple app use per day (sources/asc_ret_lite.usage) for the Game stats Apple cards
    try:
        return json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "app-usage-cache.json")))
    except Exception:
        return {}


def _reached():
    """{country code: day of its first download on any device} from reach-cache.json (Guy, Dec 7: count every country the game was installed in)."""
    r = {}
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reach-cache.json")
    if os.path.exists(p):
        for d, cs in sorted(json.load(open(p)).items()):
            for c in cs:
                r.setdefault(c, d)
    return r


def us_map():
    """US map in the countries pop-up, below New countries (Guy, Dec 30)."""
    if not USST.get("states"):
        return ""
    f = dt.date.fromisoformat(USST["first"]); k = USST.get("unknown", 0)
    leg = "".join(f"<span><i style='background:{c}'></i>{t}</span>" for t, c in (("No players", "transparent"), ("1", "#ffd84d"), ("2–4", "#fb8c2e"), ("5–9", "#dc3a22"), ("10+", "#8c0f1c")))
    return (f"<div class='cmreg' id='cmusb'><span class='cmrh'>US players by state <small>{sum(USST['states'].values()):,} players since {f:%b} {f.day}</small></span>"
            f"<div class='usleg'>{leg}</div><svg id='cmus' class='usm' viewBox='0 0 900 560' role='img' aria-label='US map of players by state'></svg><small class='usn'>" + (f"{k} more with no state recorded" if k else "") + "</small></div>")


def cmap_html():
    """Overlay + data + script for the countries map (empty without country data)."""
    if not COUNTRIES:
        return ""
    tot = sum(COUNTRIES.values())
    lo = "rgb(41, 96, 214)"; hi = "rgb(231, 117, 35)"
    since = (dt.date.today() - dt.timedelta(days=6)).isoformat()   # Guy, Nov 16: countries whose first download came in the last 7 days, newest first
    R = _reached()   # Guy, Dec 7: countries = first download on any device (Watch, Mac too)
    RF = R or CFIRST
    new = [[c, COUNTRIES.get(c, 0), d] for c, d in sorted(RF.items(), key=lambda x: (x[1], COUNTRIES.get(x[0], 0)), reverse=True) if d >= since]
    fb = {c: v for c, v in FBC.items() if c not in R and c not in COUNTRIES}   # Guy, Dec 12: no App Store there, so Apple can't show them
    nc = len(set(R) | set(COUNTRIES)); only = len(set(R) | set(COUNTRIES)) - len(COUNTRIES)
    xtra = f" · {only} {'country' if only == 1 else 'countries'} with Apple Watch or Mac downloads only" if only > 0 else ""
    if fb:
        xtra += f" · {len(fb)} more {'country' if len(fb) == 1 else 'countries'} with no App Store, from Firebase: {sum(v[0] for v in fb.values()):,} players since Nov 19, already counted by Apple under their store's country, so not added to any count here"
    return (f"<style>{CMAP_CSS}</style>"
            f"<div class='cmo' id='cmap' hidden><div class='cmc'><button class='cmx' id='cmx' aria-label='Close'>×</button>"
            f"<div class='cmh'><h2>{nc:,} countries</h2><small>{tot:,} iPhone + iPad first downloads since launch{xtra}</small></div>"
            f"<svg id='cmsvg' viewBox='0 0 960 470' role='img' aria-label='World map of downloads'></svg>"
            f"<div class='cmleg'>1<i style='background:linear-gradient(90deg,{lo},{hi})'></i>{max(COUNTRIES.values()):,} downloads</div>"
            f"<div id='cmnew'></div>{us_map()}<div class='cmreg' id='cmct'><span class='cmrh'>Downloads by country <small id='cmcts'></small></span><div style='display:flex;gap:8px;flex-wrap:wrap;margin:8px 0 4px'><select id='cmctp' class='psel' style='margin-left:0' aria-label='Dates'><option value='t'>Today</option><option value='y'>Yesterday</option><option value='3'>Last 3 days</option><option value='7'>Last 7 days</option><option value='lm'>Last month</option><option value='tm'>This month</option></select><button id='cmctd' type='button' class='gdef' style='margin-left:0'>Set as default</button></div><div id='cmctb'></div></div><div class='cmreg' id='cmdl'><span class='cmrh'>Downloads <small id='cmdls'></small></span><div style='display:flex;gap:8px;flex-wrap:wrap;margin:8px 0 10px'><select id='cmdlp' class='psel' aria-label='Group by'><option value='m'>By month</option><option value='w'>By week</option><option value='d'>By day</option></select> <select id='cmdlr' class='psel' aria-label='Dates'><option value='all'>All</option><option value='ty'>This year</option><option value='ly'>Last year</option><option value='tm'>This month</option><option value='lm'>Last month</option><option value='l3'>Last 3 months</option></select><button id='cmdld' type='button' class='gdef' style='margin-left:0'>Set as default</button></div><div style='position:relative;height:220px'><canvas id='cmdlc' role='img' aria-label='App Store first downloads per period with the average'></canvas></div></div><div id='cmlist'></div></div></div><div class='cmtt' id='cmtt' hidden></div>"
            f"<script>const CM_US = {json.dumps(USST.get('states') or {}, sort_keys=True)}; const CM = {json.dumps(COUNTRIES, sort_keys=True)}; const CM_NEW = {json.dumps(new)}; const CM_YDAY = {json.dumps((dt.date.today() - dt.timedelta(days=1)).isoformat())}; const CM_GEO = {json.dumps(GEO)}; const CM_FB = {json.dumps({c: v[0] for c, v in sorted(fb.items())})}; const CM_DAY = {json.dumps({d: n for d, n in sorted(CDAY.items())})}; const CM_TODAY = {json.dumps(dt.date.today().isoformat())}; const CM_DC = {json.dumps({d: CDC[d] for d in sorted(CDC) if d >= (dt.date.today() - dt.timedelta(days=70)).isoformat()}, sort_keys=True)};{CMAP_JS}</script>")


EARN_CSS = """
.eclick{cursor:pointer}
.eclick:hover{text-decoration:underline dotted;text-underline-offset:3px}
.ebt{display:flex;gap:6px;margin:12px 0 8px;flex-wrap:wrap}
.ebt button{border:1px solid var(--line);background:var(--bg);color:var(--ink);border-radius:999px;padding:6px 14px;font:inherit;font-size:14px;cursor:pointer}
.ebt button.on{background:#1E9E55;border-color:#1E9E55;color:#fff}
.ecw{position:relative;height:340px}
@media (max-width:700px){.ecw{height:260px}}
"""

EARN_JS = """
(() => {
  const ov = document.getElementById('earn'), btns = ov.querySelectorAll('.ebt button');
  const keys = Object.keys(EM).sort(), M = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  const day = k => { const [y, m, d] = k.split('-').map(Number); return new Date(y, m - 1, d); };
  const iso = d => d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  const group = by => { const g = new Map();
    keys.forEach(k => { const d = day(k); let key, lab;
      if (by === 'day') { key = k; lab = M[d.getMonth()] + ' ' + d.getDate(); }
      else if (by === 'week') { const s = new Date(d); s.setDate(d.getDate() - (d.getDay() + 6) % 7); key = iso(s); lab = 'Week of ' + M[s.getMonth()] + ' ' + s.getDate(); }
      else if (by === 'month') { key = k.slice(0, 7); lab = M[d.getMonth()] + ' ' + d.getFullYear(); }
      else { key = k.slice(0, 4); lab = key; }
      const o = g.get(key) || {lab, k, a: 0, p: 0}; o.a += EM[k][0]; o.p += EM[k][1]; g.set(key, o); });
    return [...g.entries()].sort((a, b) => a[0] < b[0] ? -1 : 1).map(x => x[1]); };
  let ch = null;
  const draw = by => {
    btns.forEach(b => b.classList.toggle('on', b.dataset.by === by));
    const g = group(by), dark = matchMedia('(prefers-color-scheme: dark)').matches, grid = dark ? '#2c2c2a' : '#e1e0d9', ink = dark ? '#c3c2b7' : '#52514e';
    const ta = g.reduce((s, x) => s + x.a, 0), tp = g.reduce((s, x) => s + x.p, 0);
    document.getElementById('etot').textContent = '$' + (ta + tp).toFixed(2) + ' earned since launch (ads $' + ta.toFixed(2) + ' + App Store $' + tp.toFixed(2) + ')';
    if (ch) ch.destroy();
    ch = new Chart(document.getElementById('ecv'), {type: 'bar',
      data: {labels: g.map(x => x.lab), datasets: [
        {label: 'Ads', data: g.map(x => Math.round(x.a * 100) / 100), backgroundColor: '#1E9E55', borderColor: dark ? '#1a1a19' : '#fff', borderWidth: {top: 2}, borderSkipped: 'bottom', maxBarThickness: 60, stack: 'e'},
        {label: 'Purchases (App Store)', data: g.map(x => Math.round(x.p * 100) / 100), backgroundColor: '#2a78d6', borderRadius: 4, maxBarThickness: 60, stack: 'e'}]},
      options: {responsive: true, maintainAspectRatio: false, animation: false, interaction: {mode: 'index', intersect: false},
        plugins: {legend: {display: true, position: 'top', align: 'start', labels: {color: ink, boxWidth: 10, boxHeight: 10, generateLabels: c => c.data.datasets.map((d, i) => ({text: d.label + ' $' + (i ? tp : ta).toFixed(2), fillStyle: d.backgroundColor, strokeStyle: d.backgroundColor, fontColor: ink, datasetIndex: i}))}},
        tooltip: {callbacks: {title: it => it.length && by === 'day' && window.DDD ? DDD((d => (d.getMonth() + 1) + '/' + d.getDate())(day(g[it[0].dataIndex].k))) : it.length ? it[0].label : '', label: c => c.dataset.label + ': $' + c.parsed.y.toFixed(2), footer: it => 'Total: $' + it.reduce((s, c) => s + c.parsed.y, 0).toFixed(2)}}},
        scales: {x: {stacked: true, grid: {display: false}, ticks: {color: ink, autoSkip: true, maxRotation: 0}},
                 y: {stacked: true, beginAtZero: true, grid: {color: grid}, ticks: {color: ink, callback: v => '$' + v}}}}});
  };
  const close = () => { ov.hidden = true; document.body.style.overflow = ''; };
  document.querySelectorAll('.eclick').forEach(el => el.addEventListener('click', e => { e.preventDefault(); e.stopPropagation(); ov.hidden = false; document.body.style.overflow = 'hidden'; draw('month'); }));
  btns.forEach(b => b.onclick = () => draw(b.dataset.by));
  document.getElementById('ecx').onclick = close;
  ov.addEventListener('click', e => { if (e.target === ov) close(); });
  addEventListener('keydown', e => { if (e.key === 'Escape' && !ov.hidden) close(); });
})();
"""


def earn_html(money_daily):
    """Pop-up chart of money earned (ads + App Store) by day, week, month (default) or year; opened from the header tile (Guy, Nov 2)."""
    if not money_daily:
        return ""
    em = {d: [round((m or {}).get("ads") or 0, 4), round((m or {}).get("iap") or 0, 4)] for d, m in money_daily.items()}   # [ads $, App Store $]; dollars only: "n" (sales) and "rwd" (videos) are counts (Guy, Nov 9: popup showed $390.99; Nov 18: stacked ads green / purchases blue)
    return (f"<style>{CMAP_CSS if not COUNTRIES else ''}{EARN_CSS}</style>"
            f"<div class='cmo' id='earn' hidden><div class='cmc'><button class='cmx' id='ecx' aria-label='Close'>×</button>"
            f"<div class='cmh'><h2>Earned</h2><small id='etot'></small></div>"
            f"<div class='ebt'><button data-by='day'>Day</button><button data-by='week'>Week</button><button data-by='month'>Month</button><button data-by='year'>Year</button></div>"
            f"<div class='ecw'><canvas id='ecv'></canvas></div></div></div>"
            f"<script>const EM = {json.dumps(em, sort_keys=True)};{EARN_JS}</script>")


def write_html(stamp, rows, rd, snap, prev, labels, series, source, errors, hist=(), stale=None, day=None, old=None, dry=False, posts_html="", src_html="", game_html="", week_html="", installs=None, today=None, day_base=None, money=None, money_daily=None, est=None):
    e = html.escape
    cols = [{"id": "label", "label": stamp}] + [{"id": p, "label": NAME[p]} for p in PLAT] + [
        {"id": "total", "label": "Total"}, {"id": "best", "label": "Best for ads"}]   # Reddit column paused (Guy, Oct 22)
    trows = []
    for r in rows:
        cells = {}
        for p in PLAT:
            v = r["vals"][p]
            txt = e(fmt(v) + delta(v, r["olds"][p]))
            cells[p] = "<b>" + txt + "</b>" if v is not None and v == r["top"] and r["top"] else txt
            if r["label"] == "Top post views" and v is not None and (snap.get(p) or {}).get("top_url"):
                cells[p] = f"<a class='tp' data-t='{e(snap[p].get('top_title') or '')}' href='{e(snap[p]['top_url'])}' target='_blank' rel='noopener'>{cells[p]}</a>"
        cells["reddit"] = "—" if r["label"] in ("Followers", "Avg views per post", "Avg watch time (s)", "Watched % of video") else fmt(r["reddit"])
        if r["label"] == "Top post views" and rd and rd.get("top_url") and r["reddit"] is not None:
            cells["reddit"] = f"<a class='tp' href='{e(rd['top_url'])}' target='_blank' rel='noopener'>{cells['reddit']}</a>"
        cells["total"] = e(fmt(r["total"]) + delta(r["total"], r["ototal"]))
        cells["best"] = e(" / ".join(r["best"]))
        trows.append({"id": r["label"], "label": r["label"], "cells": cells})
    table = json.dumps({"cols": cols, "rows": trows}).replace("</", "<\\/")
    asc_tpl = ""
    if ASCR.get("spd") is not None or ASCR.get("d1") is not None:   # Guy, Oct 26: App Store Connect numbers in the Retention card
        md = lambda d: dt.date.fromisoformat(d).strftime("%b %-d")
        tiles = []
        wk = f"{md(ASCR['first'])}–{md(ASCR['last'])}" if ASCR.get("first") else "last 7 days posted"
        if ASCR.get("d1") is not None and ASC_D1_ON:   # Guy, Oct 27: hidden until Apple's Retention page shows data (opt-in sample too small); Firebase is the day-1 number for now
            tiles.append((f"{ASCR['d1']:.0f}%", "Day-1 return", f"of {ASCR.get('d1_n', 0):,} new devices opened it again the next day (estimate)"))
        if RET.get("d7") is not None:   # Guy, Oct 27: Day-7 return from Firebase (all players)
            tiles.append((f"{RET['d7']:.1f}%", "Day-7 return", f"of {int(RET.get('d7_n') or 0):,} new players came back on day 7 (Firebase) · {WIL_(round(RET['d7'] * (RET.get('d7_n') or 0) / 100), RET.get('d7_n') or 0)}"))
        if RET.get("d28") is not None:   # Guy, Dec 16: Day-28 return (came back on day 28 itself), same method as Day-1 / Day-7
            tiles.append((f"{RET['d28']:.1f}%", "Day-28 return", f"of {int(RET.get('d28_n') or 0):,} new players came back on day 28 (Firebase) · {WIL_(round(RET['d28'] * (RET.get('d28_n') or 0) / 100), RET.get('d28_n') or 0)}"))
        if APPLE7:   # Guy, Dec 12 ("review every metric"): the same three numbers as Game stats, All versions, Last 7 days
            tiles += [APPLE7[k] for k in ("Opens per player per day", "Avg session", "Deletions") if k in APPLE7]
        elif ASCR.get("spd") is not None:
            tiles.append((f"{ASCR['spd']:.1f}", "Opens per player per day", f"app opens per active device per day (Apple, {wk})"))
        if not APPLE7 and ASCR.get("mins") is not None:
            tiles.append((f"{ASCR['mins']:.1f} min", "Avg session", f"time per app open (Apple, {wk})"))
        if not APPLE7 and ASCR.get("deletes") is not None:
            # Guy, Nov 5 audit: no "% kept"; this Apple report caught 22 installs where the sales report had 83, so the two can't be compared
            tiles.append((f"{ASCR['deletes']:,}", "Deletions", f"Apple's analytics count, {wk}; misses many devices"))
        if installs and ASCR.get("s_first"):   # Guy, Nov 8: estimate of phones that still have the game (same-sample ratio, not sample vs sales)
            dl = sum(v for v in installs.values() if v is not None)
            kept = max(0.0, 1 - ASCR["s_del"] / ASCR["s_first"])
            tiles.append((f"~{round(dl * kept):,}", "Installed (est.)",
                          f"of {dl:,} downloads; in Apple's opt-in sample {ASCR['s_del']:,} deletions per {ASCR['s_first']:,} installs"
                          + (f" · {GAME['all']['m30']:,} devices opened it in the last 30 days (some since deleted)" if (GAME.get("all") or {}).get("m30") else "")))   # Guy, Nov 22: add the 30-day count
        asc_tpl = ("<template id='ascret'><div class='asc'><div class='ash'>App</div><div class='atg'>"   # Guy, Nov 8: short title; dates live on each Apple tile
                   + "".join(f"<div class='at'><b>{e(v)}</b><span>{e(l)}</span><small>{e(n)}</small></div>" for v, l, n in tiles)
                   + "</div></div></template>")
    layout = open(LAYOUT).read().replace("</", "<\\/") if os.path.exists(LAYOUT) else "null"
    rnote = (f"Reddit is entered by hand (Reddit hides views from its API): {rd['posts']} live post(s), {rd['removed']} removed, "
             f"last reading {rd['as_of']}, {rd['unknown_views']} post(s) without a view count yet.") if rd else "No Reddit rows yet."
    tops = sorted(((snap[p]["top_views"], snap[p].get("top_url", ""), NAME[p]) for p in PLAT if snap.get(p)), reverse=True)
    top_line = f"Most popular post: {tops[0][2]}, {tops[0][0]:,} views: <a href='{e(tops[0][1])}'>{e(tops[0][1])}</a>" if tops else ""
    legend = "".join(
        f"<span class='lg'><svg width='10' height='10'><rect width='10' height='10' rx='2' fill='{COLOR[p]}'/></svg>{NAME[p]} {fmt((snap.get(p) or {}).get('views'))}"
        f"{delta((snap.get(p) or {}).get('views'), (prev.get(p) or {}).get('views') if prev else None) or ''}</span>" for p in sorted(PLAT, key=lambda q: -((snap.get(q) or {}).get('views') or 0)))   # Guy, Oct 27: most to least
    inst_series = None
    if installs:
        td = dt.date.today()
        inst_series = [installs.get((td - dt.timedelta(days=len(labels) - 1 - i)).isoformat()) for i in range(len(labels))]
        inst_est = [(est or {}).get((td - dt.timedelta(days=len(labels) - 1 - i)).isoformat()) for i in range(len(labels))]
        inst_series = [v if v is not None else e for v, e in zip(inst_series, inst_est)]
    earn_series, earn_partial = None, []
    if money_daily:
        td = dt.date.today()
        def day_total(d):
            m = money_daily.get(d) or {}
            vals = [m.get("ads"), m.get("iap")]
            return None if all(v is None for v in vals) else round(sum(v or 0 for v in vals), 2)
        earn_series = [day_total((td - dt.timedelta(days=len(labels) - 1 - i)).isoformat()) for i in range(len(labels))]
        earn_partial = [i for i in range(len(labels)) if earn_series[i] is not None and (money_daily.get((td - dt.timedelta(days=len(labels) - 1 - i)).isoformat()) or {}).get("iap") is None]
    spend_series = [GADS.get((dt.date.today() - dt.timedelta(days=len(labels) - 1 - i)).isoformat()) for i in range(len(labels))] if GADS else None
    def _newold():   # Guy, Dec 2: "show total views but delineate new vs old reels": new = reels first seen today or yesterday
        try:
            H = json.load(open(POSTS_HIST)) if os.path.exists(POSTS_HIST) else []
        except Exception:
            return None
        H = H + ([{"checked_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "posts": {r["id"]: r["views"] for r in POSTS}}] if POSTS else [])
        last, first = {}, {}
        for h in H:
            d = h["checked_at"][:10]; last[d] = h["posts"]
            for k, v in h["posts"].items():
                if v and k not in first:
                    first[k] = d
        td = dt.date.today(); out = []
        for i in range(len(labels)):
            d = td - dt.timedelta(days=len(labels) - 1 - i); ds = d.isoformat(); y0 = (d - dt.timedelta(days=1)).isoformat()
            prevd = max((x for x in last if x < ds), default=None)
            if ds not in last or prevd is None:
                out.append(None); continue
            pv = last[prevd]
            out.append(max(0, sum(v - pv.get(k, 0) for k, v in last[ds].items() if first.get(k, "") >= y0)))
        tot = [None if any(series[p][i] is None for p in PLAT) else sum(max(0, series[p][i]) for p in PLAT) for i in range(len(labels))]
        new = [None if t is None or n is None else min(n, t) for n, t in zip(out, tot)]
        return {"New reels (posted today or yesterday)": new, "Older reels": [None if t is None or n is None else t - n for n, t in zip(new, tot)]}
    NEWOLD = _newold()
    data = json.dumps({"labels": labels, "series": {NAME[p]: series[p] for p in PLAT}, "ysame": YSAME, "newold": NEWOLD, "installs": inst_series, "earned": earn_series, "earnPart": earn_partial, "spend": spend_series,
                       "est": [i for i in range(len(labels)) if (est or {}).get((dt.date.today() - dt.timedelta(days=len(labels) - 1 - i)).isoformat()) is not None] if installs else []})
    if dry:
        return {"stamp": stamp, "table": {"cols": cols, "rows": trows}, "legend": legend,
                "data": {"labels": labels, "series": {NAME[p]: series[p] for p in PLAT}}}
    olds = json.dumps(old).replace("</", "<\\/") if old else "null"
    prev_html = (f"""<h2 class="ph">24 hours ago</h2><p class="sub">{e(old['stamp'])} · the check the card above compares with</p>
<div class="wrap ptw"><table id="pt"></table></div>""") if old else ""
    stale = stale or {}
    day_html = ""
    if day:
        sign = "+" if day["total"] >= 0 else "−"
        parts = " · ".join(f"<span style='color:{COLOR[p]}'>●</span> <span class='nf'>{NAME[p]}</span><span class='ns'>{SHORT[p]}</span> {'+' if day['per'][p] >= 0 else '−'}{abs(day['per'][p]):,}" for p in sorted(PLAT, key=lambda q: -day['per'][q]))   # Guy, Oct 28: most to least
        when = "Last 24 hours" if 21 <= day["hours"] <= 27 else f"Last {day['hours']} hours (closest check to 24 h ago: {day['since'].strftime('%b %-d, %-I:%M %p')})"
        inst = ""
        if installs:
            days = sorted(d for d in installs if installs[d] is not None)
            y = (dt.date.today() - dt.timedelta(days=1)).isoformat()
            w = sum(installs[d] for d in days[-7:])
            est = est or {}
            td_s = dt.date.today().isoformat()
            m = sum(installs[d] for d in days if d[:7] == dt.date.today().strftime("%Y-%m"))
            month = dt.date.today().strftime("%B")
            tot = sum(installs[d] for d in days)
            _w0, _w1 = (dt.date.fromisoformat(days[-7:][0]), dt.date.fromisoformat(days[-1])) if days else (None, None)   # Guy, Dec 16 review: the Earned line's "last 7 days" includes today; this one is Apple's last 7 posted days, so say which
            tail = f" · <b>{w:,}</b> last 7 days <span class='nf'>({_w0:%b %-d}–{_w1:%-d} Apple posted)</span> · <b>{m:,}</b> in {month} so far · <b>{tot:,}</b> total since launch</div>"
            today_est = f"<b>~{est[td_s]:,}</b> today · " if td_s in est else ""
            if installs.get(y) is not None:
                inst = f"<div class='dayp dayi'>App Store installs: {today_est}<b>{installs[y]:,}</b> yesterday" + tail
            elif y in est:
                inst = f"<div class='dayp dayi'>App Store installs: {today_est}<b>~{est[y]:,}</b> yesterday" + tail
            else:
                inst = f"<div class='dayp dayi'>App Store installs: {today_est}yesterday not posted by Apple yet" + tail
        big, sub, head = f"{sign}{abs(day['total']):,}", "", e(when)
        if today:
            tsign = "+" if today["total"] >= 0 else "−"
            big = f"{tsign}{abs(today['total']):,}"
            yv = [series[q][-2] for q in PLAT] if series and all(len(series.get(q) or []) >= 2 for q in PLAT) else None
            if yv and all(v is not None for v in yv):   # yesterday = the chart's yesterday bar (same baseline)
                ytot = sum(yv)
                sub = f"<small class='sub2'>({'+' if ytot >= 0 else '−'}{abs(ytot):,} yesterday)</small>"
            else:
                sub = f"<small class='sub2'>({sign}{abs(day['total']):,} past 24 h)</small>"
            if prev and all(isinstance(prev.get(p), dict) and prev[p].get("views") is not None and (snap.get(p) or {}).get("views") is not None for p in PLAT):
                mv = sum(snap[p]["views"] - prev[p]["views"] for p in PLAT)
                since = dt.datetime.strptime(prev["checked_at"], "%Y-%m-%d %H:%M").strftime("%-I:%M %p")
                allv0 = sum((snap.get(p) or {}).get("views") or 0 for p in PLAT)   # Guy, Oct 26: JS swaps this for "since you last looked"
                sub = f"<small class='sub2' id='slv' data-total='{allv0}' data-stamp='{html.escape(stamp)}'>({'+' if mv >= 0 else '−'}{abs(mv):,} since the {since} refresh)</small>" + sub
            head = "Views today" + (f" <small>since the {today['since'].strftime('%b %-d, %-I:%M %p')} check</small>" if abs(today["off_h"]) > 2 else "")
            parts = " · ".join(f"<span style='color:{COLOR[p]}'>●</span> <span class='nf'>{NAME[p]}</span><span class='ns'>{SHORT[p]}</span> {'+' if today['per'][p] >= 0 else '−'}{abs(today['per'][p]):,}" for p in sorted(PLAT, key=lambda q: -today['per'][q]))   # Guy, Oct 28: most to least
        allv = sum((snap.get(p) or {}).get("views") or 0 for p in PLAT)
        tot_dl = sum(v for v in installs.values() if v is not None) if installs else None
        lab = lambda full, short: f"<small><span class='nf'>{full}</span><span class='ns'>{short}</span></small>"   # Guy, Oct 30: short labels on phones
        top = ", ".join(f"{c} {n:,}" for c, n in sorted(COUNTRIES.items(), key=lambda x: -x[1])[:10])
        ctip = f" title='{html.escape(top)} (App Store first downloads since launch)'" if COUNTRIES else ""
        cn = f"<span class='dlc'> (<span class='cclick' title='Downloads by country'>{len(set(_reached()) | set(COUNTRIES)):,}</span>)</span>" if COUNTRIES else ""   # Guy, Dec 7: every country the game was installed in, any device   # countries in parentheses after downloads; Guy, Dec 2: desktop too, one line (was its own tile)
        right = f"<div class='dayt'>{allv:,} {lab('total views', 'Views')}</div>" + (f"<div class='dayt'{ctip}>{tot_dl:,}{cn} {lab('total downloads', 'Downloads')}</div>" if tot_dl is not None else "")
        if REVIEWS.get("app_id"):   # Guy, Oct 30: App Store star ratings (every country with a download) + written reviews; no link
            avg = f" · {REVIEWS['avg']:.1f}★" if REVIEWS.get("avg") is not None else ""
            tip = f"Star ratings by country: {REVIEWS.get('top') or 'none yet'}. Written reviews: {int(REVIEWS.get('reviews') or 0):,}. Countries with ratings are checked every refresh, the rest about every 2 hours."
            un, ua = int(REVIEWS.get("us_n") or 0), REVIEWS.get("us_avg")   # Guy, Nov 26: "only display US ratings in the top card. Clicking it shows a list of ratings by country but only for countries with ratings"
            right += f"<div class='dayt rclick' title='{html.escape(tip)} Click for ratings by country.'>{un:,}{f' · {ua:.1f}★' if ua is not None and un else ''} {lab('US ratings', 'US Ratings')}</div>"
        if RET.get("d1") is not None:   # Guy, Oct 26: Firebase next-day return of new players (last 7 complete days)
            tip = f"Day-1: {RET['d1']:.1f}% of {int(RET.get('d1_n') or 0):,} new players came back the next day ({WIL_(round(RET['d1'] * (RET.get('d1_n') or 0) / 100), RET.get('d1_n') or 0)})" + (f" · Day-7: {RET['d7']:.1f}%" if RET.get("d7") is not None else "") + (f" · Day-28: {RET['d28']:.1f}%" if RET.get("d28") is not None else "") + (lambda a, b: f" (new players who started {dt.date.fromisoformat(a).strftime('%b %-d')}–{dt.date.fromisoformat(b).strftime('%-d')}, back the next day by {(dt.date.fromisoformat(b) + dt.timedelta(days=1)).strftime('%b %-d')}; today not counted)" if a and b else " (last 7 complete days; today not counted)")(*(RET.get("d1_span") or [None, None]))
            right += f"<div class='dayt d1click' title='{tip}. Click for retention charts.'>{RET['d1']:.1f}% {lab('day-1 retention', 'D-1')}</div>"   # Guy, Dec 5: click = Day-1 / Day-7 charts
        if money:
            right += f"<div class='dayt eclick' title='Click for earnings by day, week, month or year'>${money['m']:,.2f} {lab('earned in ' + money['month'], 'Earned ' + money['month'][:3])}</div>"   # Guy, Nov 2: this month only; click = earnings chart"
            _t3 = f"${money['t']:,.3f}"   # Guy, Dec 19 2026: today's third decimal in light gray so $x.xx reads clearly
            inst += (f"<div class='dayp daym'>Earned: <b>{_t3[:-1]}<span class='d3'>{_t3[-1]}</span></b> today · <b>${money['y']:,.2f}</b> yesterday · <b>${money['w']:,.2f}</b> last 7 days (today + 6 days before) · <b>${money['m']:,.2f}</b> in {money['month']} so far"   # Guy, Dec 7: 3 decimals only for today and yesterday
                     f" (ads ${money['mads']:,.2f} + App Store ${money['miap']:,.2f})</div>")
        v3now = {p: (snap.get(p) or {}).get("views_3s") for p in PLAT}
        v3b = {p: (day_base.get(p) or {}).get("views_3s") for p in PLAT} if day_base else {}
        v3parts = " · ".join(f"<span style='color:{COLOR[p]}'>●</span> <span class='nf'>{NAME[p]}</span><span class='ns'>{SHORT[p]}</span> {v3now[p]:,}" + (f" <small>(+{v3now[p] - v3b[p]:,} 24 h)</small>" if v3b.get(p) is not None and v3now[p] - v3b[p] >= 0 else "") for p in sorted(PLAT, key=lambda q: -(v3now[q] or 0)) if v3now[p] is not None)   # most to least
        v3line = f"<div class='dayp day3'>3-second views: {v3parts}</div>" if v3parts else ""
        _gs = (re.search(r"id='gst-all-today-all'.*?(?=<div class='gst' id=|$)", game_html, re.S) or [""])[0]   # Guy, Jan 1 2027: players in the pinned card, read from Game stats' own Today cards so the two always agree
        _gc = {n: (v, sm) for v, n, sm in re.findall(r"<div class='gt'><b>(.*?)</b><span>(.*?)</span><small>(.*?)</small>", _gs)}
        _ga, _gr = _gc.get("Active players", ("—", "")), _gc.get("Returning players", ("—", ""))
        _gk = re.match(r"([\d,]+) ", _gr[1])
        gline = "" if _ga[0] == "—" else (f"<div class='dayp dayg'>Players: <b>{_ga[0]}</b> active today" + (f" · <b>{_gk[1]}</b> returning ({_gr[0]})" if _gk and _gr[0] != "—" else "")
                                          + (f"<span class='pin1'> · <b>{RET['d1']:.1f}%</b> back next day (7 days)</span>" if RET.get("d1") is not None else "") + "</div>")
        inst = v3line + gline + inst
        updated = re.sub(r",? \d{4} · ", ", ", stamp)   # Guy, Nov 7: moved here from the page title line
        day_html = (f"<div class='day'><div class='dayl'>{head}</div><div class='dayv'>{big} <small>views</small> <small class='sub2'>(last updated: {e(updated)})</small>{sub}</div>"
                    f"<div class='dayr'>{right}</div><div class='dayp dayps'>{parts}</div>{inst}</div>" + PIN_JS)
    stale_html = "".join(f"<p class='warn'>{NAME[p]} couldn’t be pulled, so its numbers are from the last good check ({e(t)}).</p>" for p, t in stale.items())
    stale_html += "".join(f"<p class='warn'>⚠️ {e(x)}</p>" for x in CHECKS)
    if len(snap) == len(PLAT) and not stale:   # keep the last complete run (Mac report cache)
        os.makedirs(os.path.dirname(LAST), exist_ok=True)
        json.dump({"stamp": stamp, "table": {"cols": cols, "rows": trows}, "legend": legend,
                   "data": {"labels": labels, "series": {NAME[p]: series[p] for p in PLAT}}}, open(LAST, "w"))
    err = "".join(f"<li>{e(x)}</li>" for x in errors)
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Beaker Lab - Social Report</title>
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'><rect width='64' height='64' rx='14' fill='%232A78D6'/><g fill='%23fff' opacity='.35'><rect x='12' y='40' width='8' height='12' rx='2'/><rect x='25' y='32' width='8' height='20' rx='2'/><rect x='38' y='26' width='8' height='26' rx='2'/></g><polyline points='12,42 25,34 36,38 51,18' fill='none' stroke='%23fff' stroke-width='5' stroke-linecap='round' stroke-linejoin='round'/><polyline points='42,17 52,16 51,26' fill='none' stroke='%23fff' stroke-width='5' stroke-linecap='round' stroke-linejoin='round'/></svg>">
<style>
:root{{--bg:#fcfcfb;--ink:#0b0b0b;--ink2:#52514e;--muted:#898781;--line:#e1e0d9;--card:#fff}}
@media (prefers-color-scheme: dark){{:root{{--bg:#1a1a19;--ink:#f0efec;--ink2:#c3c2b7;--muted:#898781;--line:#2c2c2a;--card:#222220}}}}
body{{margin:0;background:var(--bg);color:var(--ink);font-family:Aptos,-apple-system,"Helvetica Neue",system-ui,sans-serif;font-size:15px}}
main{{max-width:1100px;margin:0 auto;padding:24px 16px}}
h1{{font-size:22px;font-weight:500;margin:0 0 4px}} .sub{{color:var(--muted);margin:0 0 20px}}
html{{overflow-x:clip}} .wrap{{overflow-x:auto}} table{{border-collapse:collapse;width:100%;background:var(--card)}}
th,td{{border-bottom:1px solid var(--line);padding:8px 10px;text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}} #t td:nth-last-child(1),#t th:nth-last-child(1){{border-left:1px solid var(--line);padding-left:16px}} #t td:nth-child(2),#t th:nth-child(2){{padding-right:16px;border-right:1px solid var(--line)}}
th{{font-weight:500;color:var(--ink2)}} th.rl{{text-align:left}} thead th{{border-bottom:1px solid var(--muted)}}
#m{{display:none}} .mc{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px;margin:0 0 10px}}
.mh{{display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:8px}} .ml{{font-weight:600;font-size:16px}}
.mt{{font-size:19px;font-weight:600;font-variant-numeric:tabular-nums}} .mg{{display:grid;grid-template-columns:1fr 1fr;gap:8px}}
.mp{{display:flex;flex-direction:column;gap:2px;padding:6px 9px;border-radius:8px;background:var(--bg)}} .mp span{{font-size:12px;color:var(--muted);display:flex;align-items:center;gap:5px}}
.mp i{{width:8px;height:8px;border-radius:50%;display:inline-block}} .mp b{{font-size:17px;font-weight:600;font-variant-numeric:tabular-nums}} .mp.best{{box-shadow:inset 0 0 0 2px #2A78D6;background:rgba(42,120,214,.14)}} .mp.best span{{color:var(--ink2)}}
.mc small,.mp small{{color:var(--muted);font-size:12px;font-weight:400}} .mc small.up{{color:#1E9E55}} .mpick{{font-size:17px}}
@media (max-width:700px){{main{{padding:16px 14px}} h1{{font-size:24px}} .sub{{font-size:14px}} .tw,.ptw,#edit{{display:none}} #m{{display:block}} table.vt th,table.vt td{{padding:5px 3px;font-size:12px}}

 table.vt .aw{{display:none}} .vch{{flex-wrap:wrap}} .hs{{display:none}} .hist th,.hist td{{padding:8px 6px}} .chart{{height:260px}} .note{{font-size:12px}} .lgs{{gap:10px 16px}} h2.ph{{margin-top:32px}}}}
.day{{display:grid;grid-template-columns:1fr auto;grid-template-areas:"l r" "v r" "p r" "t r" "g r" "i r" "m r";align-items:start;column-gap:16px;row-gap:4px;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 16px;margin:0 0 14px}}
.dayv .sub2{{display:block;font-size:13px}} .dayt{{font-size:26px;font-weight:600;color:#5f5e5a;font-variant-numeric:tabular-nums;margin-top:6px;text-align:right}} .dayt small{{font-size:14px;color:var(--muted);font-weight:400}}
@media (prefers-color-scheme: dark){{.dayt{{color:#a9a89f}}}} .day{{position:sticky;top:8px;z-index:5;box-shadow:0 4px 14px rgba(0,0,0,.14)}} .day .dayr{{max-height:400px;transition:opacity .2s ease}} .day.pinned .dayr{{max-height:0;opacity:0;overflow:hidden;margin-top:0;padding-top:0;border-top-color:transparent}} .day.pinned .dayps,.day.pinned .day3{{display:none}} @media (max-width:700px){{.day .dayps,.day .day3{{display:none}} .day .dayr{{max-height:400px;transition:opacity .2s ease}} .day.pinned .dayr{{max-height:0;opacity:0;overflow:hidden;margin-top:0;padding-top:0;border-top-color:transparent}}}} .dayl{{color:var(--ink2);font-weight:500}} .dayl small{{color:var(--muted);font-weight:400;font-size:12px}} .dayl{{grid-area:l}} .dayv{{grid-area:v;font-size:26px;font-weight:600;font-variant-numeric:tabular-nums;text-align:left;margin-top:2px;line-height:1.15}}
.dayr{{grid-area:r;text-align:right;margin-top:2px;align-self:start}} .day .dayp.dayps{{grid-area:p}} .day .dayp.dayi{{grid-area:i}} .day .dayp.dayg{{grid-area:g}} .pin1{{display:none}} .day.pinned .pin1{{display:inline}} .day .dayp.day3{{grid-area:t}} .day .dayp.daym{{grid-area:m}} .dayr .dayt{{margin-top:0;line-height:1.15}} .dayr .dayt small{{display:block;font-size:13px}} .dayr .dayt+.dayt{{margin-top:8px}} .day .dayp{{grid-column:auto}} .dayv small{{font-size:14px;color:var(--muted);font-weight:400}}
.dayp{{grid-column:1/-1;font-size:13px;color:var(--ink2)}} .d3{{color:#a3a29a}} @media (prefers-color-scheme: dark){{.d3{{color:#77766f}}}} a.tp{{color:inherit;text-decoration:underline;text-decoration-color:#2A78D6;text-underline-offset:3px}}
h2.sh{{font-size:18px;font-weight:500;margin:36px 0 10px}} .dot{{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px;vertical-align:middle}}
.old{{display:none}} .showold .old{{display:revert}} .vgrid{{display:grid;grid-template-columns:1fr 1fr;gap:12px}} @media (max-width:900px){{.vgrid{{grid-template-columns:1fr}}}}
.vtw{{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:12px}} .vtab{{border-collapse:collapse;width:100%;font-size:13px}} .vtab th,.vtab td{{padding:7px 10px;text-align:right;white-space:nowrap;border-bottom:1px solid var(--line)}} .vtab thead th{{position:sticky;top:0;background:var(--card);cursor:pointer;font-weight:600;color:var(--ink2);user-select:none}} .vtab thead th.asc:after{{content:' ▲';font-size:9px}} .vtab thead th.desc:after{{content:' ▼';font-size:9px}} .vtab .vtn{{text-align:left;white-space:normal;min-width:220px;font-weight:400}} .vtab .vtn .vct{{font-weight:600}} .vtab .vtn small{{color:var(--muted)}} .vtab .pdot{{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:7px;vertical-align:1px}} @media (max-width:700px){{.vtab{{font-size:12px}} .vtab .vtn{{min-width:170px}}}} .vc{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px}} .vch{{display:flex;justify-content:space-between;gap:10px;align-items:baseline}}
.rtt{{min-width:260px}} .rtt-bar{{display:flex;height:12px;border-radius:6px;overflow:hidden;margin:2px 0 10px;gap:2px}} .rtt-bar i{{display:block;height:100%}} .rtt .ctt-r{{display:grid;column-gap:10px;align-items:center}} .rtt .ctt-r.rb{{grid-template-columns:13px minmax(84px,1fr) 100px 52px}} .rtt .ctt-r.rs{{grid-template-columns:13px minmax(84px,1fr) 60px 42px}} .rtt .ctt-r b{{text-align:right}} .rtt-n{{white-space:nowrap}} .rtt-t{{font-size:13px;opacity:.75;margin:-3px 0 6px 22px;white-space:nowrap}} .rtt .ctt-r b{{font-weight:600;font-variant-numeric:tabular-nums}} .rtt .ctt-r small{{width:42px;text-align:right;opacity:.75;font-variant-numeric:tabular-nums}} .rtt-m{{width:100px;height:8px;border-radius:4px;background:rgba(255,255,255,.12);overflow:hidden}} .rtt-m em{{display:block;height:100%;border-radius:4px}} .ctt{{position:absolute;pointer-events:none;z-index:5;opacity:0;transition:opacity .15s,left .12s ease-out,top .12s ease-out;background:rgba(18,18,20,.62);-webkit-backdrop-filter:blur(12px) saturate(140%);backdrop-filter:blur(12px) saturate(140%);color:#fff;border-radius:12px;padding:12px 16px 13px;box-shadow:0 8px 28px rgba(0,0,0,.28);font-size:16px;line-height:1.5;white-space:normal;width:max-content;max-width:100%;box-sizing:border-box}} .ctt-h{{font-size:19px;font-weight:700;margin-bottom:6px}} .ctt-y{{font-size:14px;font-weight:700;opacity:.85;margin:-2px 0 8px}} .ctt-r{{display:flex;align-items:center;gap:9px}} .ctt-r i{{width:13px;height:13px;border-radius:3px;flex:none}} .stt{{display:grid;grid-template-columns:auto auto auto;column-gap:22px;row-gap:2px;align-items:center}} .stt span{{display:flex;align-items:center;gap:9px}} .stt span i{{width:13px;height:13px;border-radius:3px;flex:none}} .stt small{{font-size:14px;opacity:.7;text-align:right}} .stt b{{font-weight:600;text-align:right;font-variant-numeric:tabular-nums}} .ctt-sep{{height:1px;background:rgba(255,255,255,.7);margin:10px 0}} @media (max-width:700px){{.ctt{{font-size:14px;padding:10px 12px}} .ctt-h{{font-size:16px}} .ctt-y{{font-size:12.5px}}}} .ns{{display:none}} @media (max-width:700px){{.nf{{display:none}} .ns{{display:inline}}}} .vct{{font-weight:600;line-height:1.3;margin-top:2px}} .pcol{{display:flex;flex-direction:column;align-items:flex-end;gap:4px;flex:none}} .pdist{{font-size:13px;font-weight:700;color:var(--ink2);font-variant-numeric:tabular-nums;white-space:nowrap}} .pdot{{width:14px;height:14px;border-radius:50%;flex:none;align-self:center;box-shadow:0 0 0 3px var(--card),0 0 0 4px var(--line)}} .vcn{{white-space:nowrap;font-size:18px;font-variant-numeric:tabular-nums}} .vcn small{{font-size:12px;color:var(--muted);font-weight:400}}
.vcm{{color:var(--muted);font-size:12px;margin:2px 0 8px}} table.vt{{width:100%;background:transparent}} table.vt th,table.vt td{{padding:5px 6px;font-size:13px;border-bottom:1px solid var(--line)}}
table.vt thead th{{color:var(--muted);font-weight:500;border-bottom:1px solid var(--line)}} table.vt tbody tr:last-child th,table.vt tbody tr:last-child td{{border-bottom:0}}
table.vt tr.lead td,table.vt tr.lead th{{background:rgba(42,120,214,.10)}} table.vt a.tp{{text-decoration:none;color:inherit;border-bottom:1px solid #2A78D6}}
#more{{margin:4px 0 0}} .week{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 16px;margin:0 0 14px}}
.weekh{{color:var(--ink2);font-weight:500;margin-bottom:6px}} .weekh small{{color:var(--muted);font-weight:400;font-size:12px;margin-left:6px}}
 .week ul{{margin:0;padding-left:18px;color:var(--ink)}} .week li{{margin:3px 0;line-height:1.4}} tr.bestrow th,tr.bestrow td{{background:rgba(42,120,214,.12)}} table.slots small{{color:var(--muted);font-weight:400}}
@media (max-width:700px){{.hsn{{display:none}} table.slots th,table.slots td{{padding:8px 5px;font-size:13px}} table.slots small{{display:block;font-size:11px}}
.day{{grid-template-columns:1fr;grid-template-areas:"l" "v" "p" "t" "g" "i" "m" "r"}} .day .dayp{{grid-column:1/-1}}
.dayr{{display:flex;justify-content:space-between;align-items:flex-end;gap:8px;margin-top:10px;padding-top:10px;border-top:1px solid var(--line)}} .dayr .dayt{{font-size:19px}} .dayr .dayt small{{font-size:12px}} .dayr .dayt{{margin:0 !important;text-align:center !important}}}}
tr.pick td{{text-align:left}} .warn{{margin:0 0 10px;padding:8px 12px;border-radius:8px;background:#FFF4CC;color:#5c4a00;font-size:14px}} .hist td,.hist th{{color:var(--ink2);font-size:14px}} .dl{{color:var(--muted);font-size:12px}} b{{font-weight:600}}
.lgs{{display:flex;flex-wrap:wrap;gap:16px;margin:28px 0 8px;font-size:12px;color:var(--ink2)}} .lg{{display:flex;align-items:center;gap:6px}}
.chart{{position:relative;height:340px}}
.rng{{position:relative;height:34px;margin:10px 0 0 52px;margin-right:52px;border-radius:9px;background:var(--line);touch-action:none;user-select:none;cursor:pointer}} .rng-c{{position:absolute;inset:0;width:100%;height:100%;border-radius:9px}}
.rng-w{{position:absolute;top:0;bottom:0;border-radius:9px;background:rgba(59,139,223,.16);border:2px solid #3B8BDF;cursor:grab;transition:left .18s cubic-bezier(.2,.8,.2,1);box-sizing:border-box}} .rng.drag .rng-w{{transition:none;cursor:grabbing}}
.rng-w i{{position:absolute;top:50%;width:3px;height:14px;margin-top:-7px;border-radius:2px;background:#3B8BDF}} .rng-w i:first-child{{left:6px}} .rng-w i:last-child{{right:6px}}
.rng-l{{display:flex;justify-content:space-between;margin:5px 52px 0;font-size:12px;color:var(--muted);user-select:none;-webkit-user-select:none}} .rng{{-webkit-user-select:none;-webkit-touch-callout:none}} body.rngdrag{{user-select:none;-webkit-user-select:none}}
@media (max-width:700px){{.rng,.rng-l{{margin-left:8px;margin-right:8px}}}}
.bar{{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:0 0 14px}} #tools{{display:inline-flex;flex-wrap:wrap;gap:8px}} #tools[hidden]{{display:none}}
.b{{border:0;border-radius:8px;padding:8px 14px;font:inherit;font-weight:600;color:#fff;cursor:pointer}} .b:disabled{{opacity:.6;cursor:default}}
html{{scroll-behavior:smooth}} h2.has-top{{display:flex;align-items:center;justify-content:space-between;gap:12px}} .b.totop{{padding:5px 14px;font-size:14px;font-weight:600;flex:none}} a.b.jump{{text-decoration:none;display:inline-block}} [id^="sec-"]{{scroll-margin-top:12px}} .red{{background:#D93A36}} .blue{{background:#2A78D6}} .green{{background:#1E9E55}} .gray{{background:#77756f}}
select{{font:inherit;padding:7px 8px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--ink)}}
table.fixed{{table-layout:fixed;width:auto}} table.fixed th,table.fixed td{{overflow:hidden;text-overflow:ellipsis}}
table.edit th,table.edit td{{position:relative;outline:1px dashed var(--line)}}
.h{{cursor:grab;color:var(--muted);margin-right:6px;user-select:none}} .x{{cursor:pointer;color:#D93A36;margin-left:6px;font-weight:600;user-select:none}}
.rz{{position:absolute;top:0;right:-3px;width:7px;height:100%;cursor:col-resize;z-index:2}} .rzr{{position:absolute;left:0;bottom:-3px;height:7px;width:100%;cursor:row-resize;z-index:2}}
.ed{{outline:none;min-width:30px;display:inline-block}} table.edit .ed{{background:rgba(42,120,214,.08)}}
h2.ph{{font-size:18px;font-weight:500;margin:48px 0 4px;padding-top:20px;border-top:1px solid var(--line)}} #pt th,#pt td{{color:var(--ink2)}}
.dropL{{box-shadow:inset 3px 0 0 #2A78D6}} .dropR{{box-shadow:inset -3px 0 0 #2A78D6}} .dropT{{box-shadow:inset 0 3px 0 #2A78D6}} .dropB{{box-shadow:inset 0 -3px 0 #2A78D6}} ul{{color:var(--ink2)}} .note{{color:var(--muted);font-size:13px}} a{{color:#2A78D6}}

#g .card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin:0 0 14px}}
#g .gh{{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:10px}} #g h3{{margin:0;font-size:18px}} #g .gs{{color:var(--muted);font-size:13px}}
#g .shh{{font-size:13px;color:var(--ink2);margin-bottom:6px}} #g .sbar{{display:flex;height:14px;border-radius:7px;overflow:hidden;gap:2px}} #g .sbar i{{display:block}}
#g .sl{{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:13px;color:var(--ink2);margin:7px 0 14px}} #g .sl b,#g .gd{{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:5px}}
#g table{{width:100%;table-layout:fixed;border-collapse:collapse;font-variant-numeric:tabular-nums;min-width:0}} #g th{{font-weight:500;color:var(--ink2);font-size:13px;text-align:right;padding:4px 8px;white-space:nowrap;border:0}}
#g th:first-child,#g td.lab{{width:24%}} #g td{{text-align:right;padding:8px;border:0;border-top:1px solid var(--line);white-space:nowrap}} #g td.lab{{text-align:left;color:var(--ink2);white-space:normal}} #g .tot{{font-weight:600}}
#g td.best{{background:rgba(42,120,214,.14);box-shadow:inset 0 0 0 1.5px #2A78D6;border-radius:6px}} #g small{{font-size:12px;color:var(--muted)}} #g small.up{{color:#1E9E55}} #g .na{{color:var(--muted);opacity:.6}} #g a.tp{{color:inherit}} #g .cv{{display:inline-grid;grid-template-columns:auto 66px;column-gap:5px;align-items:baseline}} #g .cv>span{{text-align:right}} #g th .gp{{display:inline-block;padding:3px 12px 4px;border-radius:999px;color:#fff;font-weight:600;font-size:13px;line-height:1.3}} #g .cv>small{{text-align:left}} @media (min-width:701px){{#g th:not(:first-child):not(.tl){{text-align:center}} #g td:not(.lab) .cv{{display:block;width:84px;margin:0 auto;text-align:right}} #g td.tl .cv{{margin:0 0 0 auto}} #g td:not(.lab) .cv>span{{display:block}} #g td:not(.lab) .cv>small{{display:block;text-align:right;line-height:1.2}}}} @media (max-width:1000px){{#g .cv{{display:block}} #g .cv>small{{display:block;text-align:right}}}}
#g .tl{{border-right:1px solid var(--line);padding-right:12px}} #g .gpick{{font-size:16px;margin:0 0 14px}} #g .ns{{display:none}}

#g .asc{{margin-top:14px;padding-top:12px;border-top:1px solid var(--line)}} #g .ash{{font-size:13px;color:var(--ink2);margin-bottom:8px}} #g .ash small{{display:inline;color:var(--muted)}}
#g .atg{{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr);gap:8px}}    #g .at{{background:var(--bg);border-radius:10px;padding:9px 11px;display:flex;flex-direction:column;gap:1px}}
#g .at b{{white-space:pre;font-size:20px;font-weight:600;font-variant-numeric:tabular-nums}} #g .at span{{font-size:13px;color:var(--ink2)}} #g .at small{{display:block;font-size:11px;color:var(--muted);line-height:1.3}}
@media (max-width:700px){{#g .atg{{grid-auto-flow:row;grid-template-columns:1fr 1fr}} #g .at:last-child:nth-child(odd){{grid-column:1/-1}} #g .at b{{font-size:18px}}}}
body.editing #g{{display:none}} body:not(.editing) .tw{{display:none}} #m{{display:none !important}}
@media (max-width:700px){{#g .nf{{display:none}} #g .ns{{display:inline}} #g th,#g td{{padding:7px 3px;font-size:14px}} #g td.lab{{font-size:13px;width:25%}} #g th:first-child{{width:25%}} #g small{{display:block;font-size:11px}} #g .cv{{display:block}} #g .cv>small{{text-align:right}} #g .card{{padding:14px 12px}}}}
</style></head><body><main>
<div class="bar"><button id="refresh" class="b red" aria-label="Refresh"><span class="nf">Refresh</span><span class="ns"><svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-4px"><path d="M20 12a8 8 0 1 1-2.34-5.66"/><path d="M20 4v5h-5"/></svg></span></button><a class="b gray jump" href="#sec-game"><span class="nf">Game Stats</span><span class="ns">Game</span></a><a class="b gray jump" href="#sec-ret">Retention</a><a class="b gray jump" href="#sec-sources"><span class="nf">App Store Sources</span><span class="ns">Sources</span></a><a class="b gray jump" href="#sec-search">Search</a><a class="b gray jump" href="#sec-gained">Views</a><a class="b gray jump" href="#sec-videos">Videos</a><a class="b gray jump" href="#sec-history">History</a><button id="edit" class="b blue">Edit Layout</button>
<span id="tools" hidden><select id="addc"></select><select id="addr"></select><button id="cancel" class="b gray">Cancel</button><button id="reset" class="b gray">Reset Layout</button></span>
<span id="msg" class="note"></span></div>
{HELPERS_JS}{day_html}{game_html}{src_html}<h2 class="sh" id="sec-gained" style="margin-top:36px">Views gained per day<select id="vsplit" class="psel" aria-label="Split views"><option value="site">By site</option><option value="cmp">Site Comparison</option><option value="no">New vs older reels</option></select></h2>
<div class="lgs" id="vlg" style="margin-top:0">{legend}</div>
<div class="chart"><canvas id="c" role="img" aria-label="Views gained per day per platform"></canvas></div>
<div class="rng" id="rng" hidden><canvas class="rng-c"></canvas><div class="rng-w"><i></i><i></i></div></div><div class="rng-l" id="rngl" hidden><span></span><span></span></div>
{stale_html}<div id="g"></div>{asc_tpl}<div class="wrap tw"><table id="t"></table></div><div id="m"></div>
{posts_html}
<p>{top_line}</p>
{('<ul>' + err + '</ul>') if err else ''}
{history_html(hist)}
</main>
<script>
const T = {table}, SAVED = {layout}, OLD = {olds}, SITE = {json.dumps(SITE)}, ACT = {json.dumps(ACTIONS)};
const $ = id => document.getElementById(id), esc = t => String(t).replace(/[&<>"]/g, m => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}})[m]);
const EX = 36, wd = c => (c.w || 110) + (editing ? EX : 0);   // edit mode adds room for the ⠿ and × handles
const served = location.protocol.startsWith('http'), cid = id => T.cols.find(c => c.id === id), rid = id => T.rows.find(r => r.id === id);
let L, editing = false, backup = null;
function load(l) {{   // saved layout + anything new in the data that the saved layout never knew about
  if (!l) return {{cols: T.cols.map(c => ({{id: c.id}})), rows: T.rows.map(r => ({{id: r.id}}))}};
  const known = new Set(l.known || []), n = JSON.parse(JSON.stringify(l));
  n.cols = n.cols.filter(c => c.custom || cid(c.id)); n.rows = n.rows.filter(r => r.custom || rid(r.id));
  if (!n.cols.some(c => c.id === 'label')) n.cols.unshift({{id: 'label'}});
  T.cols.forEach(c => {{ if (!known.has('c:' + c.id) && !n.cols.some(x => x.id === c.id)) n.cols.push({{id: c.id}}); }});
  T.rows.forEach(r => {{ if (!known.has('r:' + r.id) && !n.rows.some(x => x.id === r.id)) {{   // new metric rows go above "Pick for ads"
    const k = n.rows.findIndex(x => x.id === 'Pick for ads'); n.rows.splice(k < 0 ? n.rows.length : k, 0, {{id: r.id}}); }} }});
  return n;
}}
function cell(c, r) {{
  if (c.custom || r.custom) {{ const v = r.custom ? (r.cells || {{}})[c.id] : (c.cells || {{}})[r.id];
    return `<span class="ed" data-cell="${{esc(c.id)}}|${{esc(r.id)}}" ${{editing ? 'contenteditable' : ''}}>${{esc(v || '')}}</span>`; }}
  return rid(r.id).cells[c.id] ?? '';
}}
function render() {{
  const t = $('t'), fixed = L.cols.some(c => c.w);
  t.className = (fixed ? 'fixed ' : '') + (editing ? 'edit' : '');
  t.style.width = fixed ? L.cols.reduce((s, c) => s + wd(c), 0) + 'px' : '';
  let h = '<colgroup>' + L.cols.map(c => `<col style="${{c.w ? 'width:' + wd(c) + 'px' : ''}}">`).join('') + '</colgroup><thead><tr>';
  L.cols.forEach((c, i) => {{
    const lab = c.custom ? `<span class="ed" data-col="${{esc(c.id)}}" ${{editing ? 'contenteditable' : ''}}>${{esc(c.label || '')}}</span>` : esc(cid(c.id).label);
    const tools = editing && c.id !== 'label' ? [`<span class="h" draggable="true" data-dc="${{esc(c.id)}}" title="Drag to move">⠿</span>`, `<span class="x" data-xc="${{esc(c.id)}}" title="Remove column">×</span>`] : ['', ''];
    h += `<th class="${{c.id === 'label' ? 'rl' : ''}}" data-c="${{esc(c.id)}}">${{tools[0]}}${{lab}}${{tools[1]}}${{editing ? `<span class="rz" data-rc="${{i}}"></span>` : ''}}</th>`;
  }});
  h += '</tr></thead><tbody>';
  L.rows.forEach((r, i) => {{
    const d = r.custom ? null : rid(r.id);
    const lab = r.custom ? `<span class="ed" data-row="${{esc(r.id)}}" ${{editing ? 'contenteditable' : ''}}>${{esc(r.label || '')}}</span>` : esc(d.label);
    const tools = editing ? [`<span class="h" draggable="true" data-dr="${{esc(r.id)}}" title="Drag to move">⠿</span>`, `<span class="x" data-xr="${{esc(r.id)}}" title="Remove row">×</span>`] : ['', ''];
    h += `<tr data-r="${{esc(r.id)}}" style="${{r.h ? 'height:' + r.h + 'px' : ''}}" class="${{d && d.full ? 'pick' : ''}}">`;
    let first = true;
    L.cols.forEach(c => {{
      if (c.id === 'label') {{ h += `<th class="rl">${{tools[0]}}${{lab}}${{tools[1]}}${{editing ? `<span class="rzr" data-rr="${{i}}"></span>` : ''}}</th>`; return; }}
      if (d && d.full) {{ if (first) h += `<td colspan="${{L.cols.length - 1}}">${{d.full}}</td>`; first = false; return; }}
      h += `<td>${{cell(c, r)}}</td>`;
    }});
    h += '</tr>';
  }});
  t.innerHTML = h + '</tbody>';
  menus();
}}
function menus() {{
  const hc = T.cols.filter(c => !L.cols.some(x => x.id === c.id)), hr = T.rows.filter(r => !L.rows.some(x => x.id === r.id));
  $('addc').innerHTML = '<option value="">+ Add column…</option>' + hc.map(c => `<option value="${{esc(c.id)}}">${{esc(c.label)}}</option>`).join('') + '<option value="*">New blank column</option>';
  $('addr').innerHTML = '<option value="">+ Add row…</option>' + hr.map(r => `<option value="${{esc(r.id)}}">${{esc(r.label)}}</option>`).join('') + '<option value="*">New blank row</option>';
}}
function grab() {{   // keep typed text from blank columns/rows
  document.querySelectorAll('#t [data-col]').forEach(n => L.cols.find(c => c.id === n.dataset.col).label = n.textContent.trim());
  document.querySelectorAll('#t [data-row]').forEach(n => L.rows.find(r => r.id === n.dataset.row).label = n.textContent.trim());
  document.querySelectorAll('#t [data-cell]').forEach(n => {{ const [ci, ri] = n.dataset.cell.split('|'), c = L.cols.find(x => x.id === ci), r = L.rows.find(x => x.id === ri);
    if (r.custom) (r.cells = r.cells || {{}})[ci] = n.textContent.trim(); else (c.cells = c.cells || {{}})[ri] = n.textContent.trim(); }});
}}
function setEdit(on) {{
  editing = on; $('tools').hidden = !on; document.body.classList.toggle('editing', on);
  $('edit').textContent = on ? 'Save Layout' : 'Edit Layout'; $('edit').className = 'b ' + (on ? 'green' : 'blue');
  if (on) {{ backup = JSON.stringify(L); const ths = document.querySelectorAll('#t thead th'); L.cols.forEach((c, i) => c.w = c.w || Math.ceil(ths[i].getBoundingClientRect().width)); }}
  render();
}}
const msg = t => $('msg').textContent = t;
$('edit').onclick = async () => {{
  if (!editing) return setEdit(true);
  grab();
  const body = JSON.stringify({{...L, known: T.cols.map(c => 'c:' + c.id).concat(T.rows.map(r => 'r:' + r.id))}});
  if (!served) return msg('Can’t save from this copy. Run "Refresh Social Report" once, then use the report it opens.');
  try {{ const r = await fetch('/layout', {{method: 'POST', body}}); if (!r.ok) throw 0; setEdit(false); renderG(); msg('Layout saved. Future reports will use it.'); }}
  catch (e) {{ msg('Save failed: the report helper isn’t running. Run "Refresh Social Report" once, then try again.'); }}
}};
$('cancel').onclick = () => {{ L = JSON.parse(backup); setEdit(false); renderG(); msg(''); }};
$('reset').onclick = async () => {{
  if (!confirm('Go back to the default layout for this and all future reports?')) return;
  if (served) try {{ await fetch('/layout', {{method: 'DELETE'}}); }} catch (e) {{}}
  L = load(null); setEdit(false); renderG(); msg('Layout reset to default.');
}};
$('addc').onchange = e => {{ grab(); const v = e.target.value; if (!v) return;
  L.cols.push(v === '*' ? {{id: 'x' + Date.now(), custom: true, label: 'New column', w: 140}} : {{id: v, w: 120}}); render(); }};
$('addr').onchange = e => {{ grab(); const v = e.target.value; if (!v) return;
  L.rows.push(v === '*' ? {{id: 'x' + Date.now(), custom: true, label: 'New row'}} : {{id: v}}); render(); }};
$('t').addEventListener('click', e => {{
  const x = e.target.dataset; if (!x.xc && !x.xr) return; grab();
  if (x.xc) L.cols = L.cols.filter(c => c.id !== x.xc); else L.rows = L.rows.filter(r => r.id !== x.xr);
  render();
}});
let drag = null;   // move columns / rows by dragging the ⠿ handle
const clearDrop = () => document.querySelectorAll('.dropL,.dropR,.dropT,.dropB').forEach(n => n.classList.remove('dropL', 'dropR', 'dropT', 'dropB'));
$('t').addEventListener('dragstart', e => {{ const d = e.target.dataset; if (!d.dc && !d.dr) return; grab();
  drag = d.dc ? {{k: 'cols', id: d.dc}} : {{k: 'rows', id: d.dr}}; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', 'x'); }});
function target(e) {{
  if (!drag) return null;
  if (drag.k === 'cols') {{ const th = e.target.closest('th[data-c]'); if (!th || th.dataset.c === 'label') return null;
    const b = th.getBoundingClientRect(); return {{n: th, id: th.dataset.c, after: e.clientX > b.left + b.width / 2}}; }}
  const tr = e.target.closest('tbody tr'); if (!tr) return null;
  const b = tr.getBoundingClientRect(); return {{n: tr, id: tr.dataset.r, after: e.clientY > b.top + b.height / 2}};
}}
$('t').addEventListener('dragover', e => {{ const t = target(e); if (!t) return; e.preventDefault(); clearDrop();
  (drag.k === 'cols' ? [t.n] : [...t.n.children]).forEach(n => n.classList.add(drag.k === 'cols' ? (t.after ? 'dropR' : 'dropL') : (t.after ? 'dropB' : 'dropT'))); }});
$('t').addEventListener('drop', e => {{ const t = target(e); clearDrop(); if (!t) return; e.preventDefault();
  const a = L[drag.k], item = a.find(x => x.id === drag.id); if (t.id === drag.id) return;
  a.splice(a.indexOf(item), 1); a.splice(a.findIndex(x => x.id === t.id) + (t.after ? 1 : 0), 0, item); drag = null; render(); }});
$('t').addEventListener('dragend', () => {{ drag = null; clearDrop(); }});
$('t').addEventListener('mousedown', e => {{   // resize: right edge of a header = column width, bottom edge of a row name = row height
  const d = e.target.dataset; if (d.rc === undefined && d.rr === undefined) return; e.preventDefault(); grab();
  const col = d.rc !== undefined, item = col ? L.cols[+d.rc] : L.rows[+d.rr], x0 = e.clientX, y0 = e.clientY;
  const el = col ? $('t').querySelectorAll('col')[+d.rc] : $('t').tBodies[0].rows[+d.rr];
  const start = col ? item.w : el.getBoundingClientRect().height;
  const mv = m => {{ if (col) {{ item.w = Math.max(50, Math.round(start + m.clientX - x0)); el.style.width = wd(item) + 'px';
      $('t').style.width = L.cols.reduce((s, c) => s + wd(c), 0) + 'px'; }}
    else {{ item.h = Math.max(24, Math.round(start + m.clientY - y0)); el.style.height = item.h + 'px'; }} }};
  const up = () => {{ removeEventListener('mousemove', mv); removeEventListener('mouseup', up); }};
  addEventListener('mousemove', mv); addEventListener('mouseup', up);
}});
$('refresh').onclick = async () => {{
  if (SITE) {{ window.open(ACT, '_blank'); return msg('On GitHub, tap Run workflow. This page updates about 10 minutes later.'); }}
  if (!served) return msg('Refresh needs the report helper. Run "Refresh Social Report" once, then use the report it opens.');
  const b = $('refresh'), lbl = b.innerHTML; b.disabled = true; b.textContent = 'Refreshing…'; msg('Pulling Instagram, Facebook, YouTube and TikTok (a few minutes). This page reloads when it’s done.');
  try {{ await fetch('/refresh', {{method: 'POST'}});
    while (true) {{ await new Promise(r => setTimeout(r, 3000)); const s = await (await fetch('/status')).json();
      if (!s.running) {{ if (!s.error) {{ location.reload(); return; }} msg(s.error); break; }} }} }}
  catch (e) {{ msg('Refresh failed: the report helper stopped. Run "Refresh Social Report" again.'); }}
  b.disabled = false; b.innerHTML = lbl;
}};
function renderPrev() {{   // previous run's table, in the current layout's order (no editing)
  if (!OLD || !$('pt')) return; const P = OLD.table, pc = id => P.cols.find(c => c.id === id), pr = id => P.rows.find(r => r.id === id);
  const cols = L.cols.filter(c => !c.custom && pc(c.id)).map(c => pc(c.id)); P.cols.forEach(c => {{ if (!cols.includes(c)) cols.push(c); }});
  let rows = L.rows.filter(r => !r.custom && pr(r.id)).map(r => pr(r.id)); P.rows.forEach(r => {{ if (!rows.includes(r)) rows.push(r); }});
  rows = rows.filter(r => r.full || Object.values(r.cells || {{}}).some(v => v && v !== '?' && v !== '—'));   // skip metrics that check didn't have
  let h = '<thead><tr>' + cols.map(c => `<th class="${{c.id === 'label' ? 'rl' : ''}}">${{esc(c.label)}}</th>`).join('') + '</tr></thead><tbody>';
  rows.forEach(r => {{ h += `<tr class="${{r.full ? 'pick' : ''}}">`; let first = true;
    cols.forEach(c => {{ if (c.id === 'label') {{ h += `<th class="rl">${{esc(r.label)}}</th>`; return; }}
      if (r.full) {{ if (first) h += `<td colspan="${{cols.length - 1}}">${{r.full}}</td>`; first = false; return; }}
      h += `<td>${{(r.cells || {{}})[c.id] ?? ''}}</td>`; }}); h += '</tr>'; }});
  $('pt').innerHTML = h + '</tbody>';
}}
function renderM() {{   // phone view: one card per metric, sites in a 2x2 grid
  const m = $('m'); if (!m) return;
  const PC = {{instagram:'#E87BA4', facebook:'#2A78D6', youtube:'#E34948', tiktok:'#14B8C6', reddit:'#FF6A2A'}};
  const sp = s => {{ const t = String(s ?? '').replace(/<[^>]+>/g, ''); const i = t.indexOf(' ('); return i < 0 ? [t, ''] : [t.slice(0, i), t.slice(i + 1)]; }};
  const dl = d => d ? `<small class="${{/^\\(\\+[1-9]/.test(d) ? 'up' : ''}}">${{esc(d)}}</small>` : '';
  const sites = L.cols.filter(c => !c.custom && PC[c.id] && cid(c.id));
  let h = '';
  L.rows.forEach(r => {{ const d = r.custom ? null : rid(r.id); if (!d) return;
    if (d.full) {{ h += `<div class="mc"><div class="mh"><span class="ml">${{esc(d.label)}}</span></div><div class="mpick">${{d.full}}</div></div>`; return; }}
    const [tv, td] = sp(d.cells.total);
    h += `<div class="mc"><div class="mh"><span class="ml">${{esc(d.label)}}</span>${{tv && tv !== '—' ? `<span class="mt">${{esc(tv)}} ${{dl(td)}}</span>` : ''}}</div><div class="mg">`;
    sites.forEach(c => {{ const raw = d.cells[c.id]; const [v, dd] = sp(raw); if (!v || v === '—' || v === '?') return;
      const href = (raw || '').match(/href='([^']+)'/); const val = href ? `<a class="tp" href="${{href[1]}}" target="_blank" rel="noopener"><b>${{esc(v)}}</b></a>` : `<b>${{esc(v)}}</b>`;
      h += `<div class="mp${{/<b>/.test(raw || '') ? ' best' : ''}}"><span><i style="background:${{PC[c.id]}}"></i>${{esc(cid(c.id).label.replace(' (manual)', ''))}}</span><div>${{val}} ${{dl(dd)}}</div></div>`; }});
    h += '</div></div>';
  }});
  m.innerHTML = h;
}}

function renderG() {{   // Oct 26: Reach / Engagement / Retention cards, best cell highlighted, zero changes hidden, share-of-views bar
  const g = $('g'); if (!g) return;
  const PC = {{instagram:'#E87BA4', facebook:'#2A78D6', youtube:'#E34948', tiktok:'#14B8C6'}};
  const GS = {{instagram:'IG', facebook:'FB', youtube:'YT', tiktok:'TT'}};   // Guy, Oct 26: platform pills (short names on phones)
  const GR = [['Reach', '', ["Today's views", "Yesterday's views", "Total views", "Avg views per post", "Top post views", "Followers", "Posts"]],
              ['Engagement', 'per 1,000 views, so big and small sites compare fairly', ["Likes per 1K views", "Comments per 1K views"]],
              ['Retention', 'how long people keep watching', ["3-s views % of views", "Avg watch time (s)", "Watched % of video"]]];
  const sites = L.cols.filter(c => !c.custom && PC[c.id] && cid(c.id));
  const num = t => {{ const n = parseFloat(String(t).replace(/,/g, '')); return isNaN(n) ? null : n; }};
  const k = (t, sign, lim = 10000) => {{ const n = num(t); if (n == null || Math.abs(n) < lim) return esc(t);
    return `<span class="nf">${{esc(t)}}</span><span class="ns">${{sign || ''}}${{(Math.abs(n) / 1000).toFixed(1)}}K</span>`; }};
  const parse = raw => {{ raw = raw ?? ''; const t = String(raw).replace(/<[^>]+>/g, ''), i = t.indexOf(' (');
    const v = i < 0 ? t : t.slice(0, i), d = i < 0 ? '' : t.slice(i + 2, -1);
    return {{v, d: /^[+−-]0(\\.0)?$/.test(d) ? '' : d, best: /<b>/.test(raw), href: (String(raw).match(/href='([^']+)'/) || [])[1]}}; }};
  const show = x => {{ if (!x.v || x.v === '?' || x.v === '—') return '<span class="cv"><span class="na">–</span><small></small></span>';   // Guy, Oct 26: number right-aligned, change left-aligned in its own slot
    let h = k(x.v); if (x.href) h = `<a class="tp" href="${{x.href}}" target="_blank" rel="noopener">${{h}}</a>`;
    const s = x.d ? x.d[0] : '';
    return `<span class="cv"><span>${{h}}</span><small class="${{s === '+' ? 'up' : ''}}">${{x.d ? `(${{s}}${{k(x.d.slice(1), '', 1000)}})` : ''}}</small></span>`; }};
  const order = L.rows.filter(r => !r.custom).map(r => r.id);
  let h = '';
  GR.forEach(([name, sub, ids]) => {{
    const rows = ids.filter(id => rid(id))   // Guy, Oct 26: fixed order per card (Reach: Today, Yesterday, Total first)
      .filter(id => sites.some(c => {{ const v = parse(rid(id).cells[c.id]).v; return v && v !== '?' && v !== '—'; }}));
    const asc = name === 'Retention' && $('ascret') ? $('ascret').innerHTML : '';
    if (!rows.length && !asc) return;
    h += `<section class="card"><div class="gh"><h3>${{name}}</h3>${{sub ? `<span class="gs">${{sub}}</span>` : ''}}</div>`;
    const tv = rid('Total views');
    if (name === 'Reach' && tv) {{ const vals = sites.map(c => num(parse(tv.cells[c.id]).v) || 0), tot = vals.reduce((a, b) => a + b, 0);
      const ix = sites.map((c, i) => i).sort((a, b) => vals[b] - vals[a]);   // Guy, Oct 27: most to least
      if (tot) h += '<div class="shh">Share of total views</div><div class="sbar">' + ix.map(i => sites[i]).map((c, j, _, i = ix[j]) => `<i style="width:${{vals[i] / tot * 100}}%;background:${{PC[c.id]}}"></i>`).join('') +
        '</div><div class="sl">' + ix.map(i => sites[i]).map((c, j, _, i = ix[j]) => `<span><b style="background:${{PC[c.id]}}"></b>${{esc(cid(c.id).label)}} ${{Math.round(vals[i] / tot * 100)}}%</span>`).join('') + '</div>'; }}
    if (rows.length) h += '<table><thead><tr><th></th><th class="tl">Total</th>' + sites.map(c => `<th><span class="gp" style="background:${{PC[c.id]}}"><span class="nf">${{esc(cid(c.id).label)}}</span><span class="ns">${{GS[c.id] || ''}}</span></span></th>`).join('') + '</tr></thead><tbody>';
    rows.forEach(id => {{ const d = rid(id);
      const t = parse(d.cells.total);   // Guy, Oct 26: Total column first, divider after it
      h += `<tr data-r="${{esc(id)}}" data-g="${{name}}"><td class="lab">${{esc(d.label)}}</td><td class="tot tl">${{show(t)}}</td>` + sites.map(c => {{ const x = parse(d.cells[c.id]); return `<td class="${{x.best ? 'best' : ''}}">${{show(x)}}</td>`; }}).join('');
      h += '</tr>'; }});
    if (rows.length) h += '</tbody></table>';
    h += asc + '</section>';
  }});
  g.innerHTML = h;
  // Guy, Oct 26: hover a row = pop-up with that metric split by site (share bar for counts, side-by-side bars for rates)
  let tip = document.querySelector('.rtt'); if (!tip) {{ tip = document.createElement('div'); tip.className = 'ctt rtt'; tip.style.position = 'fixed'; document.body.appendChild(tip); }}
  const fill = tr => {{ const d = rid(tr.dataset.r); if (!d) return false;
    const vals = sites.map(c => num(parse(d.cells[c.id]).v)), ok = vals.map(v => v != null && v >= 0), tot = vals.reduce((a, v, i) => a + (ok[i] ? v : 0), 0);
    if (!tot) return false;
    const share = tr.dataset.g === 'Reach' && !/^Avg|^Top/.test(d.label), mx = Math.max(...vals.filter((v, i) => ok[i]));
    const ord = sites.map((c, i) => i).filter(i => ok[i]).sort((a, b) => vals[b] - vals[a]);   // Guy, Oct 27: most to least
    let h = `<div class="ctt-h">${{esc(d.label)}}${{d.label === 'Top post views' ? ' <small>(change vs 24 h ago)</small>' : ''}}</div>`;
    if (share) h += '<div class="rtt-bar">' + ord.map(i => vals[i] ? `<i style="width:${{vals[i] / tot * 100}}%;background:${{PC[sites[i].id]}}"></i>` : '').join('') + '</div>';
    ord.forEach(i => {{ const c = sites[i], v = parse(d.cells[c.id]).v, tt = (String(d.cells[c.id] ?? '').match(/data-t=['"]([^'"]*)['"]/) || [])[1];
      h += `<div class="ctt-r ${{share ? 'rs' : 'rb'}}"><i style="background:${{PC[c.id]}}"></i><span class="rtt-n">${{esc(cid(c.id).label)}}</span>` + (share ? `<b>${{esc(v)}}</b><small>${{Math.round(vals[i] / tot * 100)}}%</small>` : `<span class="rtt-m"><em style="width:${{mx ? vals[i] / mx * 100 : 0}}%;background:${{PC[c.id]}}"></em></span><b>${{esc(v)}}</b>`) + '</div>'
        + (tt ? `<div class="rtt-t">${{tt}}</div>` : ''); }});   // Guy, Oct 29: Top post views shows each top reel's short name
    tip.innerHTML = h; return true; }};
  const place = e => {{ const w = tip.offsetWidth, hh = tip.offsetHeight; let x = e.clientX + 16, y = e.clientY + 16;
    if (x + w > innerWidth - 8) x = e.clientX - w - 16; if (y + hh > innerHeight - 8) y = e.clientY - hh - 16; tip.style.left = Math.max(8, x) + 'px'; tip.style.top = Math.max(8, y) + 'px'; }};
  g.querySelectorAll('tr[data-r]').forEach(tr => {{
    tr.addEventListener('mouseenter', e => {{ if (fill(tr)) {{ tip.style.opacity = 1; place(e); }} }});
    tr.addEventListener('mousemove', place);
    tr.addEventListener('mouseleave', () => {{ tip.style.opacity = 0; }}); }});
}}
if (/^#sec-/.test(location.hash)) history.replaceState(null, '', location.pathname + location.search);   // Guy, Oct 26: a reload opens at the top, not at an old jump target
if ('scrollRestoration' in history) history.scrollRestoration = 'manual'; scrollTo(0, 0);
L = load(SAVED); render(); renderPrev(); renderM(); renderG();
(() => {{   // Guy, Oct 26: views gained since this browser last opened the report (kept per device)
  const el = $('slv'); if (!el) return; const tot = +el.dataset.total, stamp = el.dataset.stamp || document.title; let v = null;
  try {{ window.__lv0 = localStorage.getItem('bl_lastview'); v = JSON.parse(__lv0 || 'null'); }} catch (e) {{}}
  // same report reloaded: keep the earlier baseline; new report: the last report seen becomes the baseline
  const base = v ? (v.stamp === stamp ? v.base : {{total: v.total, at: v.at}}) : null;
  if (base && base.total != null) {{ const d = tot - base.total, t = new Date(base.at);
    const when = t.toDateString() === new Date().toDateString() ? t.toLocaleTimeString([], {{hour: 'numeric', minute: '2-digit'}}) : t.toLocaleDateString([], {{weekday: 'short'}}) + ' ' + t.toLocaleTimeString([], {{hour: 'numeric', minute: '2-digit'}});
    el.textContent = `(${{d >= 0 ? '+' : '−'}}${{Math.abs(d).toLocaleString()}} since you last looked, ${{when}})`; }}
  try {{ localStorage.setItem('bl_lastview', JSON.stringify({{stamp, total: tot, at: v && v.stamp === stamp ? v.at : Date.now(), base: base}})); }} catch (e) {{}}
}})();
document.querySelectorAll('h2.sh, h2.ph').forEach(h => {{ if (/Views gained per day/.test(h.textContent)) return;   // Guy, Oct 26: Top button right of each section title
  h.classList.add('has-top'); h.insertAdjacentHTML('beforeend', '<button type="button" class="b gray totop">Top</button>'); }});
document.addEventListener('click', e => {{ if (e.target.closest('.totop')) scrollTo({{top: 0, behavior: 'smooth'}}); }});
document.addEventListener('click', e => {{ const j = e.target.closest('a.jump'); if (!j) return;   // Guy, Oct 26: land below the pinned day card
  const t = document.querySelector(j.getAttribute('href')); if (!t) return; e.preventDefault();
  const pin = document.querySelector('.day'), off = (pin ? pin.offsetHeight + 8 : 0) + 14;
  scrollTo({{top: t.getBoundingClientRect().top + scrollY - off, behavior: 'smooth'}}); }});
const vtab = $('vtab'); if (vtab) vtab.querySelectorAll('thead th').forEach((th, ci) => th.onclick = () => {{ const tb = vtab.tBodies[0], dir = th.classList.contains('desc') ? 1 : -1; vtab.querySelectorAll('thead th').forEach(h => h.classList.remove('asc', 'desc')); th.classList.add(dir > 0 ? 'asc' : 'desc'); const key = r => {{ const c = r.children[ci], v = c.dataset.v; return th.dataset.s === 't' ? v : (v === '' ? null : +v); }}; [...tb.rows].sort((a, b) => {{ const x = key(a), y = key(b); if (x === null) return 1; if (y === null) return -1; return (x > y ? 1 : x < y ? -1 : 0) * dir; }}).forEach(r => tb.appendChild(r)); }});   // Guy, Dec 2: sortable Videos table
[['vtog', 'vbody', 'sec-videos'], ['htog', 'hbody', 'sec-history']].forEach(([t, b, sec]) => {{ const tg = $(t), bd = $(b); if (!tg || !bd) return; const set = on => {{ bd.hidden = !on; tg.textContent = on ? 'Hide' : 'Show'; tg.setAttribute('aria-expanded', on ? 'true' : 'false'); }}; tg.onclick = () => set(bd.hidden); document.querySelectorAll('a[href="#' + sec + '"]').forEach(a => a.addEventListener('click', () => set(true))); }});   // Guy, Dec 16: Videos and History show/hide, hidden by default
const moreBtn = $('more'); if (moreBtn) moreBtn.onclick = () => {{ document.body.classList.toggle('showold'); moreBtn.textContent = document.body.classList.contains('showold') ? 'Hide older videos' : moreBtn.dataset.t; }}; if (moreBtn) moreBtn.dataset.t = moreBtn.textContent;
if (SITE) $('edit').hidden = true;
if (served && !SITE) fetch('/layout').then(r => r.json()).then(l => {{ if (!editing && JSON.stringify(l) !== JSON.stringify(SAVED)) {{ L = load(l); render(); renderPrev(); renderM(); renderG(); }} }}).catch(() => {{}});
</script>
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.js"></script>
<script>if (window.Chart) Chart.defaults.animation = false;   // Guy, Dec 20: "Turn it off": no draw-in animation on any chart</script>
<script>
const D = {data};
const dark = matchMedia('(prefers-color-scheme: dark)').matches, grid = dark ? '#2c2c2a' : '#e1e0d9', muted = '#898781';
const C = {{Instagram:['#E87BA4','circle',[6,4]], Facebook:['#2A78D6','rect',[]], YouTube:['#E34948','triangle',[]], TikTok:['#14B8C6','circle',[]], 'New reels (posted today or yesterday)':['#12A4A4','rect',[]], 'Older reels':['#b4b2a9','rect',[]]}};
const fmt = v => Math.round(v).toLocaleString(), sg = v => (v < 0 ? '−' : '+') + fmt(Math.abs(v));
const prevVal = (d, i) => {{ for(let j = i - 1; j >= 0; j--) if(d[j] != null) return [d[j], j]; return [null, -1]; }};
function mk(canvas, D) {{ if (!canvas) return;
 if (false) {{   // phones: was a hard cut to 8 days; the range slider now picks the window (Guy, Oct 27)
   const k = D.labels.length - 8, cut = a => a ? a.slice(k) : a;
   D = Object.assign({{}}, D, {{labels: cut(D.labels), installs: cut(D.installs), earned: cut(D.earned), spend: cut(D.spend), est: (D.est || []).map(i => i - k).filter(i => i >= 0), earnPart: (D.earnPart || []).map(i => i - k).filter(i => i >= 0),
     series: Object.fromEntries(Object.entries(D.series).map(([n, s]) => [n, cut(s)]))}}); }}
 const EST = new Set(D.est || []), EP = new Set(D.earnPart || []); const O = {{v:0}};   // window offset (range slider)
 const TT = ({{chart: ch, tooltip: t}}) => {{   // HTML pop-up: frosted glass, bigger type, views then installs / earned / spend
   let el = ch.canvas.parentNode.querySelector('.ctt');
   if (!el) {{ el = document.createElement('div'); el.className = 'ctt'; ch.canvas.parentNode.style.position = 'relative'; ch.canvas.parentNode.appendChild(el); }}
   if (!t.opacity) {{ el.style.opacity = 0; return; }}
   const rows = t.dataPoints.map((p, i) => ({{v: p.dataset.stack === 'v', c: t.labelColors[i].backgroundColor, txt: t.body[i].lines.join(' ')}}));
   let h = `<div class="ctt-h">${{t.title.join(' ')}}</div>`, sep = false;
   const di = t.dataPoints.length ? t.dataPoints[0].dataIndex + O.v : -1;   // Guy, Oct 29: today's pop-up compares with this time yesterday
   if (D.ysame != null && di === D.labels.length - 1) {{ const tv = t.dataPoints.filter(p => p.dataset.stack === 'v' || p.dataset.cmp === 'Total').reduce((a, p) => a + (p.parsed.y || 0), 0), dd = tv - D.ysame, pc = D.ysame ? Math.round(dd / D.ysame * 100) : null;
     h += `<div class="ctt-y">This time yesterday: ${{D.ysame.toLocaleString()}}` + (pc == null ? '' : ' ' + ARW(pc)) + '</div>'; }}
   rows.forEach(r => {{ if (!r.v && !sep && rows.some(x => x.v)) {{ h += '<div class="ctt-sep"></div>'; sep = true; }} h += `<div class="ctt-r"><i style="background:${{r.c}}"></i><span>${{r.txt}}</span></div>`; }});
   el.innerHTML = h; el.style.opacity = 1;
   const W = ch.canvas.parentNode.clientWidth, w = el.offsetWidth, hh = el.offsetHeight;
   let x = t.caretX + 16; if (x + w > W) x = t.caretX - w - 16; if (x < 0) x = Math.max(0, (W - w) / 2);
   let y = Math.max(0, Math.min(t.caretY - hh / 2, ch.canvas.clientHeight - hh));
   el.style.left = x + 'px'; el.style.top = y + 'px'; }};
 const LASTV = Object.keys(D.series).length - 1;   // index of the last view dataset (views are added first)
 const TTR = c => c.dataset.cmp ? c.datasetIndex : c.dataset.stack === 'v' ? c.datasetIndex : ({{Installs:100, Earned:101}}[c.dataset.label] ?? 102);   // tooltip: views first, then installs, earned, ad spend
 const SEP = {{id:'ttsep', afterTooltipDraw(ch, args) {{ const t = args.tooltip; if (!t.opacity) return; const o = t.options, H = Chart.helpers, pad = H.toPadding(o.padding);
   const k = t.dataPoints.filter(p => p.dataset.stack === 'v').length; if (!k || k === t.dataPoints.length) return;
   const tf = H.toFont(o.titleFont), bf = H.toFont(o.bodyFont), nt = t.title.length;
   let y = t.y + pad.top + nt*tf.lineHeight + Math.max(0, nt - 1)*o.titleSpacing + o.titleMarginBottom + k*(Math.max(bf.lineHeight, o.boxHeight || bf.size) + o.bodySpacing) - o.bodySpacing + bf.lineHeight/2;
   const x = ch.ctx; x.save(); x.strokeStyle = 'rgba(255,255,255,.75)'; x.lineWidth = 1; x.beginPath(); x.moveTo(t.x + pad.left, Math.round(y) + .5); x.lineTo(t.x + t.width - pad.right, Math.round(y) + .5); x.stroke(); x.restore(); }}}};
 const ARW = pc => `(<span style="color:${{pc >= 0 ? '#34c759' : '#ff453a'}}">${{pc >= 0 ? '▲' : '▼'}}</span>${{pc >= 0 ? '+' : '−'}}${{Math.abs(pc)}}%)`;   // Guy, Oct 31: percent only, green up / red down arrow
const VSP = (a, i) => {{ const c = a && a[i], p = a && i > 0 ? a[i - 1] : null; return c == null || !p ? '' : ' ' + ARW(Math.round((c - p) / p * 100)); }};   // installs/earned vs the day before
const YDL = {{id:'ysame', afterDatasetsDraw(ch) {{   // Guy, Oct 29: medium pale gray line left of today's bar = views at this time yesterday
   if (D.ysame == null || (document.getElementById('vsplit') || {{}}).value === 'cmp') return; const li = ch.data.labels.length - 1; if (O.v + li !== D.labels.length - 1) return;
   const el = ch.getDatasetMeta(0).data[li]; if (!el) return; const y = ch.scales.y.getPixelForValue(D.ysame), y0 = ch.scales.y.getPixelForValue(0), w = el.width || 20, bw = 5;   // Guy, Oct 29: 5 px wide
   const x = ch.ctx; x.save(); x.fillStyle = dark ? 'rgba(160,160,160,.9)' : 'rgba(60,60,60,.75)';   // Guy, Oct 29: thin vertical bar, darker gray
   x.fillRect(Math.round(el.x - w / 2 - 3 - bw), Math.round(y), bw, Math.max(1, Math.round(y0 - y))); x.restore(); }}}};
 const CMP = (() => {{   // Guy, Dec 31: Site Comparison = one line per site + total (purple) + the day before's total (gray)
   const S = Object.entries(D.series).map(([n, a]) => [n, a.map(v => v == null ? v : Math.max(0, v)), C[n][0]]);
   const tot = D.labels.map((_, i) => S.some(([, a]) => a[i] != null) ? S.reduce((s, [, a]) => s + (a[i] || 0), 0) : null);
   return [['Total', tot, '#7B4FD6'], ['Total yesterday', tot.map((_, i) => i ? tot[i - 1] : null), dark ? '#a0a09c' : '#7d7c77'], ...S]; }})();
 const LASTD = i => i + O.v === D.labels.length - 1;
 const chart = new Chart(canvas, {{type:'bar', plugins:[YDL],
 data:{{labels:D.labels, datasets:Object.entries(D.series).map(([n, d]) => ({{label:n, data:d.map(v => v == null ? v : Math.max(0, v)), backgroundColor:C[n][0], borderRadius:3, maxBarThickness:34, stack:'v', barPercentage:0.95, order:2}}))
   .concat(Object.entries(D.newold || {{}}).map(([n, d]) => ({{label:n, data:d, backgroundColor:C[n][0], borderRadius:3, maxBarThickness:34, stack:'v', barPercentage:0.95, order:2, hidden:true, no:1}})))
   .concat(D.spend ? [{{label:'Google Ads', data:D.spend, backgroundColor:'#C9A227', borderRadius:3, maxBarThickness:17, stack:'s', barPercentage:0.475, yAxisID:D.installs ? 'y2' : 'y4', order:3}}] : [])
   .concat(D.installs ? [{{type:'line', label:'Installs', data:D.installs, borderColor:'#7B4FD6', backgroundColor:c => EST.has(c.dataIndex + O.v) ? '#fff' : '#7B4FD6', pointBorderWidth:2, yAxisID:'y2', pointRadius:c => EST.has(c.dataIndex + O.v) ? 4 : 3, segment:{{borderDash:c => EST.has(c.p1DataIndex + O.v) ? [4,3] : undefined}}, borderWidth:2, tension:0.2, spanGaps:true, order:1}}] : [])
   .concat(D.earned ? [{{type:'line', label:'Earned', data:D.earned, borderColor:'#1E9E55', backgroundColor:c => EP.has(c.dataIndex + O.v) ? '#fff' : '#1E9E55', pointBorderWidth:2, yAxisID:'y3', pointRadius:c => EP.has(c.dataIndex + O.v) ? 4 : 3, pointStyle:'rectRot', borderWidth:2, segment:{{borderDash:c => EP.has(c.p1DataIndex + O.v) ? [4,3] : undefined}}, tension:0.2, spanGaps:true, order:0}}] : [])
   .concat(CMP.map(([n, d, c], i) => ({{type:'line', cmp:n, label:n, data:d, borderColor:c, backgroundColor:x => LASTD(x.dataIndex) && n !== 'Total yesterday' ? '#fff' : c, pointBorderWidth:2, pointRadius:x => LASTD(x.dataIndex) ? 4 : 3, borderWidth:2, stack:'c' + i, hidden:true,
     segment:{{borderDash:x => LASTD(x.p1DataIndex) && n !== 'Total yesterday' ? [4,3] : undefined}}, tension:0.2, spanGaps:true, order:i === 0 ? 0 : i === 1 ? 2 : 1}})))}},
 options:{{responsive:true, maintainAspectRatio:false, interaction:{{mode:'index', intersect:false}},
  plugins:{{legend:{{display:false}}, tooltip:{{enabled:false, external:TT, itemSort:(a, b) => TTR(a) - TTR(b), callbacks:{{
   labelColor: c => ({{borderColor:'rgba(0,0,0,0)', backgroundColor: c.dataset.type === 'line' ? c.dataset.borderColor : c.dataset.backgroundColor, borderWidth:1, borderRadius:2}}),
   title: it => {{ const ct = it.find(c => c.dataset.cmp === 'Total'), t = ct ? ct.parsed.y : it.filter(c => c.dataset.type !== 'line' && c.dataset.stack !== 's').reduce((s, c) => s + (c.parsed.y || 0), 0); return (window.DDD ? DDD(it[0].label) : it[0].label) + ' · ' + sg(t) + ' views'; }},
   label: c => c.dataset.cmp ? c.dataset.label + ': ' + sg(c.parsed.y) : c.dataset.stack === 's' ? 'Google Ads spend: $' + (c.parsed.y || 0).toFixed(2) : c.dataset.label === 'Earned' ? 'Earned: $' + c.parsed.y.toFixed(2) + (EP.has(c.dataIndex + O.v) ? ' (Ads only)' : '') + VSP(D.earned, c.dataIndex + O.v) : c.dataset.type === 'line' ? 'Installs: ' + (EST.has(c.dataIndex + O.v) ? '~' : '') + fmt(c.parsed.y) + (EST.has(c.dataIndex + O.v) ? ' (estimate)' : '') + VSP(D.installs, c.dataIndex + O.v) : c.dataset.label + ': ' + sg(c.parsed.y) }}}}}},
  scales:{{x:{{stacked:true, grid:{{display:false}}, ticks:{{color:muted, maxRotation:0, autoSkip:false, font:{{size:12}}, callback(v) {{ return TWO(this.getLabelForValue(v).split(' ')[0]); }}}}}}, y:{{stacked:true, beginAtZero:true, min:0, grid:{{color:grid}}, ticks:{{color:muted, callback:v => v.toLocaleString()}}, title:{{display:true, text:'Views gained', color:muted}}}},
   ...(D.installs ? {{y2:{{position:'right', beginAtZero:true, grid:{{display:false}}, ticks:{{color:'#7B4FD6', precision:0}}, title:{{display:true, text:'Installs', color:'#7B4FD6'}}}}}} : {{}}),
   ...(D.earned ? {{y3:{{display:false, beginAtZero:true}}}} : {{}}),
   ...(D.spend && !D.installs ? {{y4:{{display:false, beginAtZero:true, stacked:false}}}} : {{}})}}}}}}); 
 rangeSlider(chart, D, O); 
 const vsel = document.getElementById('vsplit');   // Guy, Dec 2: By site / New vs older reels; Dec 31: Site Comparison
 if (vsel && !D.newold) {{ const o = vsel.querySelector('option[value=no]'); if (o) o.remove(); }}
 if (vsel) {{ const lg = document.getElementById('vlg'), lg0 = lg ? lg.innerHTML : '';
  const apply = () => {{ const no = vsel.value === 'no', cmp = vsel.value === 'cmp'; chart.data.datasets.forEach(d => {{ d.hidden = d.cmp ? !cmp : cmp ? true : d.stack === 'v' ? (no ? !d.no : !!d.no) : false; }});
   if (chart.options.scales.y2) chart.options.scales.y2.display = !cmp; chart.update('none');
   if (lg) lg.innerHTML = no ? Object.keys(D.newold).map(k => `<span class='lg'><i style='display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px;background:${{C[k][0]}}'></i>${{k}}</span>`).join('') : cmp ? CMP.slice(0, 2).map(([k, , c]) => `<span class='lg'><i style='display:inline-block;width:10px;height:10px;border-radius:2px;background:${{c}}'></i>${{k}}</span>`).join('') + lg0 : lg0;
   try {{ localStorage.setItem('bl_vsplit', vsel.value); }} catch (e) {{}} }};
  try {{ const v = localStorage.getItem('bl_vsplit'); if (v && [...vsel.options].some(o => o.value === v)) vsel.value = v; }} catch (e) {{}}
  vsel.onchange = apply; apply(); }}
 
 const hide = () => {{ if (chart.tooltip.getActiveElements().length) {{ chart.tooltip.setActiveElements([], {{x:0, y:0}}); chart.setActiveElements([]); chart.update('none'); }} const el = canvas.parentNode.querySelector('.ctt'); if (el) el.style.opacity = 0; }};   // phones: no mouse-out, so tap outside the chart or scroll to close the pop-up
 document.addEventListener('touchstart', ev => {{ if (ev.target !== canvas) hide(); }}, {{passive:true}});
 addEventListener('scroll', () => {{ hide(); document.querySelectorAll('canvas').forEach(c => {{ const k = window.Chart && Chart.getChart(c); if (k && k.tooltip && k.tooltip.getActiveElements().length) {{ k.tooltip.setActiveElements([], {{x:0, y:0}}); k.setActiveElements([]); k.update('none'); }} }}); document.querySelectorAll('.ctt').forEach(el => el.style.opacity = 0); const m = document.getElementById('cmtt'); if (m) m.hidden = true; }}, {{passive:true}}); }}   // Guy, Nov 7: every pop-up closes on scroll
function rangeSlider(chart, D, O) {{   // Guy, Oct 27: drag the blue window to look further back
 const n = D.labels.length, win = matchMedia('(max-width:700px)').matches ? 8 : 14, box = document.getElementById('rng'); if (!box || n <= win) return;
 box.hidden = false; document.getElementById('rngl').hidden = false;
 const w = box.querySelector('.rng-w'), cv = box.querySelector('.rng-c'), lab = document.getElementById('rngl').children;
 const tot = D.labels.map((_, i) => Object.values(D.series).reduce((s, a) => s + Math.max(0, a[i] || 0), 0)), mx = Math.max(1, ...tot);
 const draw = () => {{ const r = devicePixelRatio || 1, W = box.clientWidth, H = box.clientHeight; cv.width = W * r; cv.height = H * r; const x = cv.getContext('2d'); x.scale(r, r);
   const bw = W / n; x.fillStyle = dark ? 'rgba(255,255,255,.22)' : 'rgba(0,0,0,.16)'; tot.forEach((v, i) => {{ const h = Math.max(1, (H - 8) * v / mx); x.fillRect(i * bw + bw * .2, H - 4 - h, bw * .6, h); }}); }};
 let s = n - win;
 const set = (v, upd) => {{ s = Math.max(0, Math.min(n - win, Math.round(v))); w.style.left = (100 * s / n) + '%'; w.style.width = (100 * win / n) + '%';
   lab[0].textContent = D.labels[s]; lab[1].textContent = D.labels[s + win - 1];
   O.v = s; chart.data.labels = D.labels.slice(s, s + win); chart.data.datasets.forEach((d, i) => d.data = FULL[i].slice(s, s + win)); chart.stop(); chart.update('none'); }};
 const FULL = chart.data.datasets.map(d => d.data.slice());
 Object.entries(chart.scales).forEach(([id, sc]) => {{ if (id !== 'x') chart.options.scales[id].max = sc.max; }});   // Guy, Oct 27: lock every axis to the full 30 days so sliding never rescales
 set(s, true); draw(); addEventListener('resize', draw);
 let x0 = null, s0 = 0;
 box.addEventListener('pointerdown', e => {{ e.preventDefault(); box.setPointerCapture(e.pointerId); const bw = box.clientWidth / n;
   if (e.target.closest('.rng-w')) {{ x0 = e.clientX; s0 = s; box.classList.add('drag'); }}
   else set((e.clientX - box.getBoundingClientRect().left) / bw - win / 2, true); }});
 box.addEventListener('pointermove', e => {{ if (x0 == null) return; const ns = Math.round(s0 + (e.clientX - x0) / (box.clientWidth / n)); if (ns !== s) set(ns, true); }});
 const up = () => {{ x0 = null; box.classList.remove('drag'); }}; box.addEventListener('pointerup', up); box.addEventListener('pointercancel', up); }}
mk(document.getElementById('c'), D);
if (window.SRCCHART) SRCCHART();
if (window.SRCHCHART) SRCHCHART();   // Guy, Nov 17: App Store search chart
if (window.VIEWSCHART) VIEWSCHART();   // Guy, Dec 14: App Store views chart
if (window.GAMECHART) GAMECHART();   // Guy, Nov 2: Firebase game stats charts   // Guy, Oct 29: App Store sources chart
</script>{cmap_html()}{rmap_html()}{retpop.ret_html(RET, GAME)}{earn_html(money_daily)}{usetrack.html(SITE)}</body></html>"""
    open(OUT_HTML, "w").write(doc)
    return {"stamp": stamp, "table": {"cols": cols, "rows": trows}, "legend": legend,
            "data": {"labels": labels, "series": {NAME[p]: series[p] for p in PLAT}}}


def write_xlsx(stamp, rows, labels, series):
    from openpyxl import Workbook
    from openpyxl.chart import LineChart, Reference
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Report"
    f = lambda **k: Font(name="Aptos", **k)
    ws.append([stamp] + [NAME[p] for p in PLAT] + ["Reddit (manual)", "Total", "Best for ads"])
    for c in ws[1]:
        c.font = f(bold=True)
    for r in rows:
        line = [r["label"]] + [fmt(r["vals"][p]) + delta(r["vals"][p], r["olds"][p]) for p in PLAT]
        line += ["—" if r["label"] in ("Followers", "Avg views per post") else fmt(r["reddit"]),
                 fmt(r["total"]) + delta(r["total"], r["ototal"]), " / ".join(r["best"])]
        ws.append(line)
        for j, p in enumerate(PLAT, start=2):
            if r["vals"][p] is not None and r["vals"][p] == r["top"] and r["top"]:
                ws.cell(ws.max_row, j).font = f(bold=True)
    for col, w in zip("ABCDEFGH", (22, 16, 16, 16, 16, 18, 16, 26)):
        ws.column_dimensions[col].width = w
    d = wb.create_sheet("Daily views")
    d.append(["Day"] + [NAME[p] for p in PLAT])
    for i, lab in enumerate(labels):
        d.append([lab] + [series[p][i] for p in PLAT])
    ch = LineChart()
    ch.title, ch.y_axis.title, ch.height, ch.width = "Total views by platform, last 7 days", "Total views", 10, 20
    ch.add_data(Reference(d, min_col=2, max_col=5, min_row=1, max_row=8), titles_from_data=True)
    ch.set_categories(Reference(d, min_col=1, min_row=2, max_row=8))
    for s, p in zip(ch.series, PLAT):
        s.graphicalProperties.line.solidFill = COLOR[p][1:]
        s.graphicalProperties.line.width = 25400
        if p == "instagram":
            s.graphicalProperties.line.dashStyle = "dash"
    ch.display_blanks = "span"
    ch.x_axis.delete = ch.y_axis.delete = False
    d.add_chart(ch, "G2")
    try:
        wb.save(OUT_XLSX)
    except PermissionError:
        print("Close 'Social Report.xlsx' in Excel to update it (the HTML report was still written).")


def main():
    now = dt.datetime.now()
    stamp = now.strftime("%b %-d, %Y · %-I:%M %p")
    T0 = time.time()
    try:   # Guy, Dec 12 2026 ("Make it all Eastern time. Even historical."): save any new raw-event day first (sources/raw_eastern.py)
        from sources import raw_eastern; raw_eastern.fetch_missing(KEYS)
    except Exception as e:
        print(f"RAW EASTERN: not updated ({type(e).__name__}: {str(e)[:150]})", flush=True)
    snap, errors = fetch()
    try:
        from sources import ga4_countries; FBC.clear(); FBC.update(ga4_countries.fetch(KEYS))
    except Exception as e:
        print(f"FIREBASE COUNTRIES: not read ({type(e).__name__}: {str(e)[:150]})", flush=True)
    try:   # Guy, Dec 30: players by US state (map pop-up)
        from sources import us_states; USST.clear(); USST.update(us_states.fetch(KEYS))
    except Exception as e:
        print(f"US STATES: not read ({type(e).__name__}: {str(e)[:150]})", flush=True)
    print(f"TIMING all sources: {time.time() - T0:.0f}s", flush=True)
    try:
        from sources import ga4quota; print(ga4quota.line("report pull (game stats + retention)"), flush=True)
    except Exception:
        pass
    hist = json.load(open(HIST)) if os.path.exists(HIST) else []
    prev = hist[-1] if hist else None
    stale = {}   # platform -> time of the last good check whose numbers are reused
    for p in PLAT:
        if p not in snap:
            last = next((h for h in reversed(hist) if isinstance(h.get(p), dict)), None)
            if last:
                snap[p] = dict(last[p], top_url="", top_title="")
                stale[p] = dt.datetime.strptime(last["checked_at"], "%Y-%m-%d %H:%M").strftime("%b %-d, %-I:%M %p")
    rd = None   # Reddit tracking paused (Guy, Oct 22); reddit() still works if we bring it back
    rows = build_rows(snap, prev, rd)
    labels, series = gains(hist, snap, now, 30); source = "history file"   # Guy, Oct 27: 30 days; slider shows 14 at a time
    yv = {q: (series.get(q) or [None, None])[-2] for q in PLAT}      # yesterday's bar in the chart
    yo = {q: (series.get(q) or [None, None, None])[-3] if len(series.get(q) or []) >= 3 else None for q in PLAT}   # the day before
    if all(v is not None for v in yv.values()):   # Guy, Oct 23: views gained yesterday, (+/-) vs the day before
        ytop = max(yv.values())
        rows.insert(1, {"label": "Yesterday's views", "vals": yv, "olds": yo, "top": ytop,
                        "best": [NAME[q] for q in PLAT if yv[q] == ytop], "total": sum(yv.values()),
                        "ototal": sum(yo.values()) if all(v is not None for v in yo.values()) else None, "reddit": None})
    tv = {q: (series.get(q) or [None])[-1] for q in PLAT}   # today's bar in the chart (so far); (+N) = since the last check
    if all(v is not None for v in tv.values()):   # Guy, Oct 24
        to = {q: (tv[q] - ((snap.get(q) or {}).get("views", 0) - ((prev or {}).get(q) or {}).get("views", (snap.get(q) or {}).get("views", 0)))) if prev else None for q in PLAT}
        ttop = max(tv.values())
        rows.insert(1, {"label": "Today's views", "vals": tv, "olds": to, "top": ttop,
                        "best": [NAME[q] for q in PLAT if tv[q] == ttop], "total": sum(tv.values()),
                        "ototal": sum(to.values()) if all(v is not None for v in to.values()) else None, "reddit": None})
    global YSAME
    YSAME = None
    if all(v is not None for v in tv.values()) and all(v is not None for v in yv.values()):
        lv = level_at(hist, None, now - dt.timedelta(days=1), now)   # the check closest to this time yesterday
        cur = sum((snap.get(q) or {}).get("views") or 0 for q in PLAT)
        if lv and abs(lv[0] - (now - dt.timedelta(days=1))) <= dt.timedelta(minutes=75):
            YSAME = max(0, lv[1] - (cur - sum(tv.values()) - sum(yv.values())))   # same start-of-day point as yesterday's bar
    complete = len(snap) == len(PLAT) and not stale   # only record complete checks, so the next deltas stay honest
    if complete:
        entry = {"checked_at": now.strftime("%Y-%m-%d %H:%M"), "source": "social_report.py"}
        entry.update({p: {k: v for k, v in snap[p].items() if k not in ("top_url", "top_title")} for p in PLAT})
        hist.append(entry)
    before = hist[:-1] if complete else hist   # history before this run
    PICK_CTX.update(hist=before, now=now)
    day = day_change(snap, before, now)
    today = today_change(snap, before, now)
    old = None
    if day:   # rebuild the comparison check's table + chart from history
        key = day["since"].strftime("%Y-%m-%d %H:%M")
        i = next((n for n, h in enumerate(before) if h["checked_at"] == key), None)
        if i is not None:
            bsnap = {p: dict(before[i][p], top_url="") for p in PLAT}
            bprev = next((h for h in reversed(before[:i]) if all(isinstance(h.get(p), dict) for p in PLAT)), None)
            blabels, bser = gains(before[:i + 1], None, day["since"])
            blabels[-1] += f" (to {day['since'].strftime('%-I:%M %p')})"
            old = write_html(day["since"].strftime("%b %-d, %Y · %-I:%M %p"), build_rows(bsnap, bprev, rd), rd, bsnap, bprev,
                             blabels, bser, "history file", [], (), None, None, None, dry=True)
    phist = json.load(open(POSTS_HIST)) if os.path.exists(POSTS_HIST) else []
    src_html = sources_section(dl_estimate(dict(INSTALLS), dict(RCNEW), now)) + search_section(dl_estimate(dict(INSTALLS), dict(RCNEW), now), now.date()) + views_section()   # Guy, Dec 14: App Store views chart under search   # Guy, Nov 17: search chart under it; Guy, Nov 16: downloads + earnings chart at the top, above the views chart
    game_html, posts_html = game_section(), posts_section(POSTS, phist, now)   # Guy, Jan 1 2027: Game Analytics right under the top card (was after Views gained per day)
    if complete and POSTS:
        phist.append({"checked_at": now.strftime("%Y-%m-%d %H:%M"), "posts": {**CARRY, **{r["id"]: r["views"] for r in POSTS}}})
        phist = thin_posts_hist(phist, now)   # Guy, Dec 23: the file hit GitHub's 100 MB limit and every push failed
        json.dump(phist, open(POSTS_HIST, "w"), separators=(",", ":"))
    base = next((h for h in before if day and h["checked_at"] == day["since"].strftime("%Y-%m-%d %H:%M")), None)
    for r in rows:   # Guy, Oct 30: Top post views change = vs the check closest to 24 h ago, not the last refresh
        if r["label"] == "Top post views":
            r["olds"] = {p: ((base or {}).get(p) or {}).get("top_views") for p in PLAT}
    week_html = week_box(snap, before, POSTS, phist[:-1] if (complete and POSTS) else phist, INSTALLS, now)
    write_html(stamp, rows, rd, snap, prev, labels, series, source, errors, hist, stale, day, old, posts_html=posts_html, src_html=src_html, game_html=game_html,
               week_html=week_html, installs=dict(INSTALLS) or None, today=today,
               day_base=base,
               money=money_bits(dict(MONEY), now), money_daily=dict(MONEY), est=dl_estimate(dict(INSTALLS), dict(RCNEW), now))
    later = False
    if os.environ.get("CHECK_LATER") == "1":   # Guy, Dec 1: "speed up the YML": the site run saves the check's inputs and runs it after the page is live (run_check.py); same check, same inputs
        import pickle
        print(f"TIMING page built: {time.time() - T0:.0f}s", flush=True)
        os.makedirs(os.path.join(HERE, "cache"), exist_ok=True)
        try:
            pickle.dump({"args": (OUT_HTML, KEYS, GAME, snap, prev, stale, list(errors), PLAT), "today": dt.date.today()}, open(os.path.join(HERE, "cache", "check-args.pkl"), "wb"))
            later = True
        except Exception as e:   # can't save the inputs: run the check here as before
            print("DATA CHECK runs now (inputs could not be saved):", type(e).__name__, e); later = False
    if not (os.environ.get("CHECK_LATER") == "1" and later):
      try:   # compare the finished page with the sources; results go to the build log only (Guy, Nov 7: not on the report)
        import verify_report
        print(f"TIMING page built: {time.time() - T0:.0f}s", flush=True)
        chk = verify_report.run(OUT_HTML, KEYS, GAME, snap, prev, stale, errors, PLAT)
        print(f"TIMING data check done: {time.time() - T0:.0f}s", flush=True)
        print(f"DATA CHECK: {chk.ok} matched, {len(chk.fails)} failed")
        from sources import ga4quota; print(ga4quota.line("report + data check"))
        for x in chk.fails:
            print("DATA CHECK FAILED:", x)
      except Exception as e:
        print("DATA CHECK COULD NOT RUN:", type(e).__name__, e)
    if not SITE:
        write_xlsx(stamp, rows, labels, series)
    if complete:
        json.dump(hist, open(HIST, "w"), indent=2)
    for x in errors:
        print("ERROR", x)
    # Guy, Dec 12 2026 ("Yes, add it"): when a Google Analytics / Firebase pull fails, the site keeps the last good page instead of
    # publishing fallback numbers (Active players jumped on the 4:43 PM run after a GA4 429). The workflow skips publishing when this flag exists.
    flag = os.path.join(HERE, "ga4-failed.flag")
    bad = [x for x in errors if str(x).startswith(("ga4", "GA4"))]
    # Guy, Dec 15 ("Yes, add fallback"): when Google's DAILY limit is used up (no answer for hours), publish anyway with the last saved
    # game stats (game-cache.json, red "last numbers from ..." note on the page) so App Store, money and views stay fresh.
    _gday = ((GAME.get("periods") or {}).get("today") or [""])[0]   # Dec 16: only when the saved stats are today's (else "Today" would show an earlier day)
    if bad and GAME.get("_stale") and not GAME.get("_dayold") and _gday == dt.date.today().isoformat() and all("tokens per day" in str(x) for x in bad):
        print("PUBLISHED WITH SAVED GAME STATS from", GAME["_stale"], "(Google Analytics daily limit used up)")
        bad = []
    if bad:
        open(flag, "w").write("\n".join(map(str, bad)))
        print("NOT PUBLISHED: Google Analytics pull failed, the site keeps the last good report:", "; ".join(map(str, bad))[:300])
    elif os.path.exists(flag):
        os.remove(flag)
    print("Saved:", OUT_HTML)
    if "--no-open" not in sys.argv:
        import report_server   # local helper behind the Refresh / Save Layout buttons
        url = report_server.URL if report_server.ensure_running() else "file://" + OUT_HTML
        if os.system(f"open -a 'Google Chrome' '{url}'") != 0:
            webbrowser.open(url)


if __name__ == "__main__":
    main()
