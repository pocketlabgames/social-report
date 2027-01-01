"""Firebase / Google Analytics 4 game stats for the social report (Guy, Nov 2): players, furthest level, win rate, ads,
Super Stir / Super Solve and purchases. Only released builds count (1.3.1 up to the App Store's live version, from Nov 1). Only builds 1.3.1+ send these events (save 167 mirrors the game's TelemetryDeck
events to Firebase); custom dimensions level / outcome / kind / placement / max_level / has_everything exist from Nov 2.
Key: Private Keys/ga4-token.json (same as ga4_lite). Property: beaker-lab (558070583)."""
import datetime as dt
import hashlib
import json
import os
import threading
import time

import jwt
import pandas as pd
import requests
from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials

from . import ga4quota

PROPERTY = "558070583"
SCOPES = ["https://www.googleapis.com/auth/analytics.readonly"]
FIRST = (1, 3, 1)   # first app version that sends the game events
START = dt.date(2026, 11, 1)   # 1.3.1 went live Nov 1; earlier days were test devices only (Guy, Nov 2)
APP_ID = "6816478290"
QUIT_DAYS = 9   # Guy, Nov 23: "Quit is 9+ days ago" (was 3): still playing = played today or in the 8 days before
RELFILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "released-days.json")   # Apple release day of each version, saved while it is live
STEPS = list(range(1, 11)) + [11, 16, 21, 26, 31]   # Guy, Nov 6: "Where players stop" bars: levels 1-10 one by one, then steps of 5, then 31+
RELEASED = {"1.3.1": START, "1.3.2": dt.date(2026, 11, 4), "1.3.3": dt.date(2026, 11, 6), "1.3.11": dt.date(2026, 11, 15), "1.3.18": dt.date(2026, 11, 20), "1.3.19": dt.date(2026, 11, 21), "1.3.20": dt.date(2026, 11, 21)}   # App Store release days; later versions use Apple's date while live
VF = (1, 3, 11)   # Guy, Nov 16: Game stats filter "1.3.11+"
VF_TO = (1, 3, 17)   # Guy, Nov 22: "1.3.11 to 1.3.17" (only the newest option keeps the +)
VX = [((1, 3, 18), (1, 3, 23), "1.3.18 to 1.3.23"), ((1, 4, 0), (1, 5, 0), "1.4.0 to 1.5.0"), ((1, 5, 1), (1, 5, 2), "1.5.1 to 1.5.2"), ((1, 5, 3), (1, 5, 99), "1.5.3 to 1.5.7"), ((1, 6, 0), (1, 6, 4), "1.6.0 to 1.6.4"), ((1, 6, 5), (1, 6, 7), "1.6.5 to 1.6.7"), ((1, 6, 8), (1, 7, 0), "1.6.8 to 1.7.0"), ((1, 7, 1), (1, 7, 4), "1.7.1 to 1.7.4"), ((1, 7, 5), (1, 7, 99), "1.7.5 to 1.7.9"), ((1, 8, 0), (1, 8, 7), "1.8.0 to 1.8.7"), ((1, 8, 8), (1, 8, 9), "1.8.8 to 1.8.9"), ((1, 8, 10), (1, 8, 13), "1.8.10 to 1.8.13"), ((1, 8, 14), (1, 8, 16), "1.8.14 to 1.8.16"), ((1, 8, 17), None, None)]   # Guy, Dec 30 ("Use 1.8.17+"): 1.8.14+ closed at 1.8.16, 1.8.17+ added   # Guy, Dec 29 ("Add 1.8.14+ group"): 1.8.10+ closed at 1.8.13, 1.8.14+ added   # Guy, Dec 26 ("cap it at 1.8.9 and make a new section for 1.8.10+"): 1.8.8+ closed at 1.8.9, 1.8.10+ added   # Guy, Dec 24 ("Update this chart to be 1.8.8+. Same with retention and other similar charts"): 1.8.0+ closed at 1.8.7, 1.8.8+ added   # Dec 18 (1.8.0 prep, Guy via Game Dev session): 1.7.5+ closed as "1.7.5 to 1.7.9", 1.8.0+ row (shows once 1.8.0 is on the App Store)   # Guy, Dec 17: 1.7.1+ closed at 1.7.4, 1.7.5+ row   # Guy, Dec 11: 1.6.8 closed at 1.7.0, 1.7.1+ row (1.7.1 = new first levels)   # Guy, Dec 8: "close out 1.6.5 a 1.6.7 and add a 1.6.8+ section"   # Guy, Dec 5: "Close out the 1.6.0 group with up to 1.6.4. Add a 1.6.5+ line below it"   # Guy, Dec 3: "add 1.6.0+"; 1.5.3+ keeps its name but stops before 1.6.0 ("They shouldn't" include 1.6.0+)   # Guy, Nov 29: Day-1 chart regrouped like Quiet start (1.5.1 to 1.5.2, 1.5.3+)   # Guy, Nov 28: same groups as Quiet start   # Guy, Nov 26: "Build a 1.5.0+ section into game analytics wherever it needs it"; 1.4.0+ became 1.4.0 to 1.4.2
   # Guy, Nov 24: 1.3.18 to 1.3.23 grouped, new 1.4.0+ (was 1.3.18/19 and 1.3.20+, Nov 22); only an open-ended option has a +; each option shows once that version is on the App Store (vers stops at the live version), until then "vxnext" lists its label for the Day-1 chart
AB = lambda g: {"filter": {"fieldName": "customUser:open_ab", "stringFilter": {"value": g}}}
DAB_ = lambda g: {"filter": {"fieldName": "customUser:diff_ab", "stringFilter": {"value": g}}}   # Guy, Dec 5: 1.6.5 difficulty A/B (user property diff_ab, registered in GA4 Dec 5): A = existing difficulty, B = increased difficulty
ABANY = {"filter": {"fieldName": "customUser:open_ab", "inListFilter": {"values": ["A", "B"]}}}   # Guy, Dec 4: "Remove the no group player from 1.6.0+": 1.6.0+ = Group A + Group B only   # Guy, Dec 3: 1.6.0 full-game A/B group (save 723)
QS_FROM = dt.date(2026, 11, 25)   # Guy, Nov 24: "track the quiet start update made today" (live config, done Nov 24 10:13 AM ET). "why isn't it showing the 3 new players": Nov 24 counts from 10:13 AM (Google's clock here is UTC-4, so hour 11+; nobody first opened 11:00-11:12), today so far included
QS_OLDER = (dt.date(2026, 11, 15), dt.date(2026, 11, 23))   # Guy, Nov 25: "add the version before" = 1.3.11 to 1.3.17, the same first days as its tiles
QS_BEFORE = (dt.date(2026, 11, 21), dt.date(2026, 11, 23))   # before = new players on 1.3.20+ on these first days
COMPARE = (1, 3, 20)   # Guy, Nov 21: "Did 1.3.20+ help?" vs 1.3.11+ (1.3.11 to 1.3.19); Nov 20 was 1.3.18; was 1.3.11 vs before.
BASE = (1, 3, 11)   # reference line: new players who started on BASE..COMPARE-1, from BASE's release to the day before COMPARE's
# Guy, Nov 16: "Did 1.3.11 help?" (was 1.3.4); first version with the new-player changes; new players on it vs new players before it
EVENTS = ["level_end", "level_up", "ad_shown", "purchase_ok", "super_stir", "super_solve"]


from .test_devices import NO_CT, equal as _td_equal, load as _td_load   # Guy, Dec 7 2026: test devices left out by device (was Apple HQ-area California cities)


# Guy, Nov 27 2026 ("how come only 50% passed level one?" ... "fix the card. fix other areas of social report that have this bug too"):
# a reinstall that gets its saved progress back (iCloud / Keychain) has a new first day but opens past level 1 (1.5.0 card: 2 of 6 "new" players opened
# on level 6). New player = first day on these versions AND a level-1 event that day (level_start / lv_move / level_end on level 1, first_open_level,
# level1_open). 84 of 758 first-day players since Nov 2 never touched level 1. Counts of new players use L1 as an event filter; anything else they did
# (came back, won level 2+, reminders) goes through a funnel with step 1 = L1 on the first day (_fun).
L1 = {"orGroup": {"expressions": [{"andGroup": {"expressions": [{"filter": {"fieldName": "eventName", "inListFilter": {"values": ["level_start", "lv_move", "level_end"]}}},
                                                                {"filter": {"fieldName": "customEvent:level", "stringFilter": {"value": "1"}}}]}},
                                  {"filter": {"fieldName": "eventName", "inListFilter": {"values": ["first_open_level", "level1_open"]}}}]}}
L1X = {"filter": {"fieldName": "eventName", "inListFilter": {"values": ["lv_start_1", "lv_win_1", "first_open_level", "level1_open"]}}}   # Dec 5: same players as L1 (148 = 148 on 1.5.x, Nov 25-Dec 4) without customEvent:level, so an open_ab group stays under GA4's 9 fields
_td_equal(L1, L1X)   # Dec 7: the field-limit guard (test_devices.fit) may use L1X for L1 in any question over the limit
l1of = lambda f: L1X if ("customUser:open_ab" in json.dumps(f) or "customUser:diff_ab" in json.dumps(f)) else L1   # Dec 5: 1.6.0+ / Group A / Group B questions hit "limited to 9 dimensions" once Dec 3 was a complete day


def no_ct(body):
    """Same question without test devices (test_devices.py)."""
    f = body.get("dimensionFilter")
    return {**body, "dimensionFilter": {"andGroup": {"expressions": [f, NO_CT]}} if f else NO_CT}


# Guy, Nov 24: refresh took almost 10 min (1,085 questions, one version group at a time). Now at most 8 at once over every group
# (GA4 allows 10 per property) and each group asks only for the levels its tile needs. CALLS is checked in verify_report.py.
_SEM, CALLS, TALLY = threading.BoundedSemaphore(6), [0], {}   # Guy, Dec 5 "lower it to 6": GA4 allows 10 at once per property; 8 plus other GA4 questions hit "Exhausted concurrent requests quota" (run 47531984396)


def _post(s, *a, **k):
    with _SEM:
        CALLS[0] += 1
        if os.environ.get("GA4_TALLY"):
            import traceback, collections
            fr = [f for f in traceback.extract_stack()[:-1] if f.name not in ("_post", "_run", "_fun1", "_runs", "plays")][-1]
            TALLY[f"{fr.name}:{fr.lineno}"] = TALLY.get(f"{fr.name}:{fr.lineno}", 0) + 1
        r = ga4quota.post(s, *a, **k)
        if getattr(r, "_j", None) is not None and (r._j.get("metadata") or {}).get("dataSource") == "raw-eastern":
            CALLS[0] -= 1   # Dec 12: answered from saved raw events, not a GA4 question
        return r


# Guy, Dec 5 ("Can we speed up the social report pulls?" / "Yes, build it"): every question whose dates all end 3+ days ago has a final
# answer (GA4 takes events up to 72 h late), so its answer is kept in cache/ga4-cache.json (key = fingerprint of the exact question) and
# not asked again. Was funnels only, keyed by the whole question (10 MB) and never carried between GitHub runs; the workflow now restores it.
HITS = [0]
def _ge_re(n):
    """RE2 for whole numbers >= n (no leading zeros). Dec 5: the level filters listed every max_level seen so far, so each new level a player
    reached changed ~400 questions and the saved answers never matched on the live refreshes; a pattern stays the same."""
    n = max(int(n), 0); s = str(n); d = len(s)
    alts = [r"[1-9]\d{%d,}" % d] if d >= 1 else []
    for i in range(d):
        lo = int(s[i]) + 1
        if lo <= 9 and not (i == 0 and d > 1 and lo == 0):
            alts.append(s[:i] + (f"[{lo}-9]" if lo < 9 else "9") + (r"\d{%d}" % (d - i - 1) if d - i - 1 else ""))
    alts.append(s)
    return "^(?:" + "|".join(alts) + ")$"


def GE(n, field="customUser:max_level"):
    return {"filter": {"fieldName": field, "stringFilter": {"matchType": "FULL_REGEXP", "value": _ge_re(n)}}}


def _fin(body):
    cut = (dt.date.today() - dt.timedelta(days=3)).isoformat()
    ends = [r.get("endDate", "") for b in [body] + list(body.get("requests") or []) for r in b.get("dateRanges") or []]
    return bool(ends) and all(len(e) == 10 and e[4] == "-" and e <= cut for e in ends)
def _canon(x):
    """Same question, same fingerprint: inListFilter values sorted (Dec 5, "track it down": the version list comes back from GA4 ranked
    by players, so 1.6.3 passing an older version reordered it and ~400 saved answers stopped matching every other refresh)."""
    if isinstance(x, dict):
        return {k: (sorted(v) if k == "values" and isinstance(v, list) and all(isinstance(i, str) for i in v) else
                    sorted((_canon(i) for i in v), key=lambda i: json.dumps(i, sort_keys=True)) if k == "expressions" and isinstance(v, list) else _canon(v)) for k, v in x.items()}   # Dec 5: and/or groups in any order (the per-version test-day rules follow the same player ranking; live still reused only 6 of 411)
    if isinstance(x, list):
        return [_canon(i) for i in x]
    return x


_DESC = {}
def _short(x):   # Dec 5 diagnostic: a question's shape with long lists cut to a fingerprint, to see which part changes when saved answers stop matching
    if isinstance(x, dict):
        return {k: _short(v) for k, v in x.items()}
    if isinstance(x, list):
        j = json.dumps(x, sort_keys=True)
        return [_short(i) for i in x] if len(j) < 160 else f"[{len(x)} items #{hashlib.sha1(j.encode()).hexdigest()[:8]}]"
    return x
def _trim(x, last):
    """Fingerprint only: "date is one of [...]" / "first day is one of [...]" without the days after the question's last day.
    Dec 24 (Guy: "Be 100% sure"): the offline replay of Dec 24 -> 25 -> 26 (Google stubbed) still lost 42 of 1,122 saved answers each midnight: lists of
    first days that run up to today (the 1.3.x comparison groups). A player whose first day is after a question's last day has no events in it."""
    if isinstance(x, dict):
        f = x.get("filter") or x.get("funnelFieldFilter")
        if isinstance(f, dict) and f.get("fieldName") in ("date", "firstSessionDate") and isinstance((f.get("inListFilter") or {}).get("values"), list):
            k = "filter" if "filter" in x else "funnelFieldFilter"
            return {**x, k: {**f, "inListFilter": {**f["inListFilter"], "values": [v for v in f["inListFilter"]["values"] if not (isinstance(v, str) and len(v) == 8 and v.isdigit() and v > last)]}}}
        return {k: _trim(v, last) for k, v in x.items()}
    if isinstance(x, list):
        return [_trim(i, last) for i in x]
    return x
def _simp(f):
    """Fingerprint only: a question about certain versions, without the rules about OTHER versions (they can't match any of its events).
    Dec 28: the 1.8.13 test build reached Google at ~3 AM, "leave out 1.8.13" went into every question, every fingerprint changed and the 3:10 run
    reused 0 answers. The same happened on every release day (the version list and each version's test days sit in every question)."""
    V = _vset(f)
    if V is None:
        return f
    out = []
    def lone(x):   # (values) of a plain "version is ..." filter
        g = x.get("filter") or x.get("funnelFieldFilter") or {}
        return _vset(x) if g.get("fieldName") == "appVersion" else None
    def go(x):
        if "andGroup" in x:
            for y in x["andGroup"].get("expressions") or []: go(y)
            return
        if lone(x) is not None:
            return   # V already says it
        n = x.get("notExpression")
        if isinstance(n, dict):
            w = lone(n)
            if w is not None and not w & V:
                return
            if "orGroup" in n:
                alts = [a for a in n["orGroup"].get("expressions") or [] if (lambda w: w is None or w & V)(_vset(a))]
                if not alts:
                    return
                x = {"notExpression": {"orGroup": {"expressions": alts}}}
        out.append(x)
    go(f)
    return {"andGroup": {"expressions": [{"versions": sorted(V)}] + out}}
def _simp_body(b):
    b = dict(b)
    if b.get("requests"): b["requests"] = [_simp_body(x) for x in b["requests"]]
    if b.get("dimensionFilter"): b["dimensionFilter"] = _simp(b["dimensionFilter"])
    if b.get("funnel"): b["funnel"] = {**b["funnel"], "steps": [{**x, "filterExpression": _simp(x["filterExpression"])} if x.get("filterExpression") else x for x in b["funnel"]["steps"]]}
    return b
def _hk(kind, body):
    from . import raw_eastern   # Dec 12: answers from the Eastern raw events get their own keys (old saved GA4 answers were on the UTC-4 clock)
    kind = kind + ("E" if raw_eastern.handles(body) else "")
    # Guy, Dec 16: GA4 switched from blended to device-based player counts (the player ID from 1.7.6 made GA4 count each new
    # player twice). Saved answers for questions reaching Dec 13 or later were blended counts, so those get new keys and are asked again
    ends = [r.get("endDate", "") for b in [body] + list(body.get("requests") or []) for r in b.get("dateRanges") or []]
    if any(not (len(e) == 10 and e[4] == "-") or e >= "2026-12-13" for e in ends):
        kind += "D"
    c = _canon(_simp_body(body) if "dateRanges" in body or "requests" in body else body)
    # Guy, Dec 24 ("Fix the game stats pull"): PROVEN from the saved game stats of Dec 23-24: a version with no release day yet (1.3.14,
    # 1.3.15: never 5 players in a day) gets "today" as its release day, so its list of test days grew by one day every midnight, the
    # fingerprint of nearly every question changed and all ~1,400 saved answers were asked again (22:32 -> 3:54 run: kept 0). A day after a
    # question's last day can't match any of its events, so the fingerprint leaves those days out. The question sent to Google is unchanged.
    if ends and all(len(e) == 10 and e[4] == "-" for e in ends):
        c = _trim(c, max(ends).replace("-", ""))
    key = kind + hashlib.sha1(json.dumps(c, sort_keys=True).encode()).hexdigest()[:24]
    _DESC[key] = _short(c)
    return key
def _kept(key):
    if key in _KEEP:
        HITS[0] += 1
        _KEEP_NEW[key] = _KEEP[key]
        return True
    return False


# Guy, Dec 28 ("make the game stats run faster"): every hour the pull asked everything again for all 14 version groups, though only 1-3 of them get any
# new event in an hour (Dec 26-28, BigQuery by hour). A question that isn't final yet is now answered from the last run when nothing can have changed it:
# no version it counts has a new event since (STATE: Google's own events / players / sessions / seconds per version for the last 4 days + the streamed raw
# events), same days, same sources. A new event on any of its versions, a new day, or a changed filter = asked again. Each saved answer is also asked
# again at least every 6 hours (spread out, about a sixth of them each hour), so a short answer from Google can't stay.
STATE = {}       # {version: fingerprint}; "" = which recent days come from raw events. Empty = nothing is reused
SHADOW = os.environ.get("GA4_SHADOW") == "1"   # test run: ask anyway and compare with the saved answer
SHADOWED = [0, []]   # [compared, differences]
REUSED = [0]


def _vset(f):
    """Versions a filter can count events of, or None = any version."""
    if not isinstance(f, dict):
        return None
    if "andGroup" in f:
        o = None
        for x in f["andGroup"].get("expressions") or []:
            v = _vset(x)
            if v is not None:
                o = v if o is None else o & v
        return o
    if "orGroup" in f:
        vs = [_vset(x) for x in f["orGroup"].get("expressions") or []]
        return None if not vs or any(v is None for v in vs) else set().union(*vs)
    g = f.get("filter") or f.get("funnelFieldFilter")
    if isinstance(g, dict) and g.get("fieldName") == "appVersion":
        if "inListFilter" in g:
            return set(g["inListFilter"].get("values") or [])
        sf = g.get("stringFilter") or {}
        if sf.get("matchType", "EXACT") == "EXACT" and "value" in sf:
            return {sf["value"]}
    return None


def _load_state(s, today):
    """What each version has so far, asked once at the start of the pull (before any answer, so a later event only means one more question next time)."""
    STATE.clear()
    try:
        from . import raw_eastern as rw
        a = today - dt.timedelta(days=3); st = {}
        for (v, d), m in _run(s, {"dateRanges": [{"startDate": a.isoformat(), "endDate": today.isoformat()}], "dimensions": [{"name": "appVersion"}, {"name": "date"}],
                                  "metrics": [{"name": x} for x in ("eventCount", "activeUsers", "sessions", "userEngagementDuration")], "limit": 100000}):
            st.setdefault(v, []).append(["g", d] + m)
        for v, d, n, t, u in rw._db().cursor().execute(f"SELECT ver, CAST(CAST(et AS DATE) AS VARCHAR), count(*), max(ts), count(DISTINCT uid) FROM ev WHERE et >= TIMESTAMP '{a.isoformat()} 00:00:00' GROUP BY 1, 2").fetchall():
            st.setdefault(v or "(not set)", []).append(["r", d, n, t, u])
        cov = sorted(d.isoformat() for d in rw.covered() if d >= a)
        fp = lambda x: hashlib.sha1(json.dumps(x, sort_keys=True).encode()).hexdigest()[:12]
        STATE.update({v: fp(sorted(x, key=str)) for v, x in st.items()}); STATE[""] = fp(cov)
    except Exception as x:
        STATE.clear(); print(f"GA4 REUSE off this run: {type(x).__name__}: {str(x)[:160]}", flush=True)


def _skey(kind, body):
    """Key of a not-yet-final question: the question + what its versions have so far. None = always ask."""
    if not STATE:
        return None
    fs = [b.get("dimensionFilter") for b in body.get("requests") or []] or ([x.get("filterExpression") for x in body["funnel"]["steps"]] if body.get("funnel") else [body.get("dimensionFilter")])
    vs = [_vset(f) for f in fs]
    if any(v is None for v in vs):   # counts events of any version: everything is its state
        sv = sorted(STATE)
    else:
        sv = sorted(set().union(*vs))
    q = _hk(kind, body); h = int(hashlib.sha1(q.encode()).hexdigest()[:8], 16) % 6
    return "S" + q + "-" + hashlib.sha1(json.dumps([STATE[""], [[v, STATE.get(v)] for v in sv], (int(time.time() // 3600) + h) // 6]).encode()).hexdigest()[:16]


def _skept(key):
    if not key or key not in _KEEP or SHADOW:
        return False
    REUSED[0] += 1
    return _kept(key)


def _ssave(key, out, body):
    if not key:
        return
    if SHADOW and key in _KEEP:
        SHADOWED[0] += 1; norm = lambda x: sorted((norm(i) for i in x), key=json.dumps) if isinstance(x, (list, tuple)) else x   # Dec 28: rows in any order at every depth (187 of 216 "different" answers were ties in another order)
        if norm(_KEEP[key]) != norm(out):
            SHADOWED[1].append(f"{key[:14]} saved {json.dumps(_KEEP[key])[:300]} now {json.dumps(out)[:300]} asked {json.dumps(_short(_canon(body)))[:700]}")
    _KEEP_NEW[key] = out


def _run(s, body):
    body = no_ct(body)
    fin = _fin(body); key = _hk("r", body) if fin else _skey("r", body)
    if _kept(key) if fin else _skept(key):
        return [tuple(x) for x in _KEEP[key]]
    for wait in (2, 5, 10, 0):   # 429 / 5xx: wait and ask again (queries now run several at a time)
        r = _post(s, f"https://analyticsdata.googleapis.com/v1beta/properties/{PROPERTY}:runReport", json=body, timeout=60)
        if r.ok or r.status_code not in (429, 500, 503) or not wait:
            break
        time.sleep(wait)
    if not r.ok:
        raise RuntimeError(f"GA4 {r.status_code}: {r.text[:200]}")
    rows = [([d["value"] for d in row.get("dimensionValues", [])], [float(m["value"]) for m in row["metricValues"]]) for row in r.json().get("rows", [])]
    if fin:
        _KEEP_NEW[key] = rows
    else:
        _ssave(key, rows, body)
    return rows


def _runs(s, bodies):
    """Guy, Dec 1 ("fix the 2 failing data checks": 1,228 questions per refresh, limit 1,000): up to 5 of the same questions in one
    batchRunReports call (GA4's batch limit). Every question and answer is the same as asking them one at a time with _run."""
    if len(bodies) == 1:
        return [_run(s, bodies[0])]
    body = {"requests": [no_ct(b) for b in bodies]}
    fin = _fin(body); key = _hk("b", body) if fin else _skey("b", body)
    if _kept(key) if fin else _skept(key):
        return [[tuple(x) for x in rep] for rep in _KEEP[key]]
    for wait in (2, 5, 10, 0):
        r = _post(s, f"https://analyticsdata.googleapis.com/v1beta/properties/{PROPERTY}:batchRunReports", json=body, timeout=90)
        if r.ok or r.status_code not in (429, 500, 503) or not wait:
            break
        time.sleep(wait)
    if not r.ok:
        raise RuntimeError(f"GA4 batch {r.status_code}: {r.text[:200]}")
    reps = r.json().get("reports", [])
    if len(reps) != len(bodies):
        raise RuntimeError(f"GA4 batch: {len(reps)} answers for {len(bodies)} questions")
    out = [[([d["value"] for d in row.get("dimensionValues", [])], [float(m["value"]) for m in row["metricValues"]]) for row in rep.get("rows", [])] for rep in reps]
    if fin:
        _KEEP_NEW[key] = out
    else:
        _ssave(key, out, body)
    return out


def _ff(x):
    """A Data API filter as a funnel filter (same fields, "filter" is called "funnelFieldFilter" there)."""
    if isinstance(x, dict):
        return {("funnelFieldFilter" if k == "filter" else k): _ff(v) for k, v in x.items()}
    return [_ff(v) for v in x] if isinstance(x, list) else x


_BACK = {}
# Nov 27: funnel answers for finished days (end date 3+ days ago) are kept in cache/funnel-cache.json and not asked again; the level-1 rule added
# per-day funnels and took a refresh to 1,009 questions (limit 1,000). A new version changes the version filter, so its questions are new.
FCACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cache", "ga4-cache.json")   # Dec 5: was funnel-cache.json
try:
    _KEEP = json.load(open(FCACHE))
except Exception:
    _KEEP = {}
_KEEP_NEW = {}


def _back(s, days, flt, until=None, n_days=None):   # Guy, Dec 16: n_days=28 for the Day-28 tiles (came back on day 28 itself)
    """Guy, Nov 24: new players of each first day (YYYYMMDD) who played the next day, tied to the version they STARTED on (funnel: step 1 = first
    day on these versions, step 2 = next day). Before, anyone with that first day who came back on these or later versions was counted, so players
    who started on 1.3.18/19 were added to "1.3.11 to 1.3.17" (29 shown, really 16). With until set: came back on day 7 itself (Day-7 tiles; Guy, Dec 7)."""
    from concurrent.futures import ThreadPoolExecutor

    # Nov 27: step 1 also needs a level-1 event that first day (L1), so reinstalls that got their progress back are not "new players"
    def nxt(d):
        d0 = dt.datetime.strptime(d, "%Y%m%d").date()
        a = d0 + dt.timedelta(days=n_days or (7 if until else 1)); n = a   # Guy, Dec 7: Day-7 = came back ON day 7 (was day 7 or later, which made recent start days look worse)
        return {"filter": {"fieldName": "date", "inListFilter": {"values": [(a + dt.timedelta(days=i)).strftime("%Y%m%d") for i in range((n - a).days + 1)]}}}, n
    return _fun(s, days, flt, nxt)


def _fun1(s, steps, start, end, fresh=False):
    """One funnel question: users through every step (each step = one event matching its filter, in order). Returns [users at step 1, step 2, ...].
    fresh=True asks GA4 again even if this run already has an answer (Dec 5: GA4 sometimes answers today's funnels from incomplete data)."""
    body = {"dateRanges": [{"startDate": start, "endDate": end}], "funnel": {"steps": [{"name": f"s{i}", "filterExpression": _ff(x)} for i, x in enumerate(steps)]}}
    key = _hk("f", body)
    if key not in _BACK and key in _KEEP:
        _BACK[key] = _KEEP[key]; HITS[0] += 1
    _sk = None if _fin(body) else _skey("f", body)   # Dec 28: not final yet, but nothing new on its versions
    if key not in _BACK and _skept(_sk):
        _BACK[key] = _KEEP[_sk]
    if key not in _BACK or fresh:
        for wait in (2, 5, 10, 0):
            r = _post(s, f"https://analyticsdata.googleapis.com/v1alpha/properties/{PROPERTY}:runFunnelReport", json=body, timeout=60)
            if r.ok or r.status_code not in (429, 500, 503) or not wait:
                break
            time.sleep(wait)
        if not r.ok:
            raise RuntimeError(f"GA4 funnel {r.status_code}: {r.text[:200]}")
        q = {row["dimensionValues"][0]["value"].split(".")[0]: int(row["metricValues"][0]["value"]) for row in r.json().get("funnelTable", {}).get("rows", [])}
        _new = [q.get(str(i + 1), 0) for i in range(len(steps))]
        if key not in _BACK or _new[0] >= _BACK[key][0]:
            _BACK[key] = _new
    if end <= (dt.date.today() - dt.timedelta(days=3)).isoformat():
        _KEEP_NEW[key] = _BACK[key]
    else:
        _ssave(_sk, _BACK[key], body)
    return _BACK[key]


_S1, _S1L = {}, threading.Lock()   # most players seen at each funnel's step 1 this run


def never_poured(base, poured, won1):
    """Dec 30: per first day, new players minus those with a level 1 pour. A winner always poured, so a day's pours are never below its wins."""
    return sum(max(0, n - max(poured.get(d, 0), won1.get(d, 0))) for d, n in base.items())


def _fun(s, days, flt, step2, first=False):
    """Nov 27: new players of each first day d (on these versions, played level 1 that day) who then did step2(d) -> (filter, last date).
    first=True: step2's event comes BEFORE the level-1 event (the quiet-reminder status is sent at launch, before the first pour)."""
    from concurrent.futures import ThreadPoolExecutor
    on = lambda f, v: {"filter": {"fieldName": f, "stringFilter": {"value": v}}}

    def ask(d):
        f2, n = step2(d)
        s1 = {"andGroup": {"expressions": [flt, on("firstSessionDate", d), on("date", d), l1of(flt), NO_CT]}}
        if first:
            return _fun1(s, [{"andGroup": {"expressions": [flt, on("firstSessionDate", d), f2, NO_CT]}}, s1], f"{d[:4]}-{d[4:6]}-{d[6:]}", n.isoformat())[1]
        # Dec 5 ("track it down"): GA4 counted the same step 1 (1.6.0+ new players, Dec 5) as 29 in one funnel and 19 in the next. Every funnel
        # with this step 1 must see the same players, so an answer below the most seen this run is asked again (up to 2 more times).
        k = (_hk("s", s1), d)
        for i in range(3):
            r = _fun1(s, [s1, f2], f"{d[:4]}-{d[4:6]}-{d[6:]}", n.isoformat(), fresh=i > 0)
            with _S1L:
                top = _S1[k] = max(_S1.get(k, 0), r[0])
            if r[0] >= top:
                break
            time.sleep(3)
        return r[1]
    with ThreadPoolExecutor(8) as ex:
        return dict(zip(days, ex.map(ask, days)))


# Guy, Nov 22: "remove tutorial uses from the super stir/solve card". From 1.3.19 every new player gets a free Super Stir
# on level 4 and a free Super Solve on level 5 as part of the tutorial (kind "free", level param = that level); those are left out.
TUT_VERS = r"1\.3\.(19|[2-9][0-9])|1\.([4-9]|[1-9][0-9])\..*|([2-9]|[1-9][0-9])\..*"
SUPERS = ["super_stir", "super_solve"]


def _tut():
    v = {"filter": {"fieldName": "appVersion", "stringFilter": {"matchType": "FULL_REGEXP", "value": TUT_VERS}}}
    f = lambda e, l: {"andGroup": {"expressions": [{"filter": {"fieldName": "eventName", "stringFilter": {"value": e}}}, {"filter": {"fieldName": "customEvent:kind", "stringFilter": {"value": "free"}}},
                                                   {"filter": {"fieldName": "customEvent:level", "stringFilter": {"value": l}}}, v]}}
    return {"orGroup": {"expressions": [f("super_stir", "4"), f("super_solve", "5")]}}


def _supers(s, dr, fil):
    """Super Stir / Super Solve uses without the tutorial ones, plus how many players made them."""
    f = {"andGroup": {"expressions": [fil, {"filter": {"fieldName": "eventName", "inListFilter": {"values": SUPERS}}}, {"notExpression": _tut()}]}}
    n = {e: int(c) for (e,), (c,) in _run(s, {"dateRanges": [dr], "dimensions": [{"name": "eventName"}], "metrics": [{"name": "eventCount"}], "dimensionFilter": f})}
    u = _run(s, {"dateRanges": [dr], "metrics": [{"name": "activeUsers"}], "dimensionFilter": f})
    return {"super_stir": n.get("super_stir", 0), "super_solve": n.get("super_solve", 0), "super_users": int(u[0][1][0]) if u else 0}


def _many(s, bodies):
    """Guy, Nov 20: the per-level questions ran one after another and the step took ~10 min (one more question per new
    highest level, every day). Same questions, 8 at a time (GA4 allows 10 at once per property); answers in the same order."""
    from concurrent.futures import ThreadPoolExecutor
    # Dec 5 (Guy: "fix the questions check too"): 5 per batchRunReports call, like the cards' questions (_runs); ~270 calls became ~60, same answers
    chs = [bodies[i:i + 5] for i in range(0, len(bodies), 5)]
    with ThreadPoolExecutor(8) as ex:
        return [r for rs in ex.map(lambda ch: _runs(s, ch), chs) for r in rs]


def _side(fs, n=6):
    """Guy, Dec 28 ("make the game stats run faster"): independent questions side by side instead of one after another; answers in the same order.
    Google never sees more than 5 at once (ga4quota's gate). Same questions, same answers."""
    from concurrent.futures import ThreadPoolExecutor
    fs = list(fs)
    if len(fs) < 2:
        return [f() for f in fs]
    with ThreadPoolExecutor(n) as ex:
        return [x.result() for x in [ex.submit(f) for f in fs]]


def newest_only(order, by, total, sets):
    """Guy, Dec 31 2026 ("only count what version they are on now"): each player once, under the newest version they played in the days (the game only
    updates forward, so newest = the one they are on). order = versions newest first; by = {version: players} (a player on two versions is in both);
    total = players, each once (the card); sets = the versions of every player seen on two or more (raw events, no Google Analytics questions).
    The rows always add up to the card: if raw and Google Analytics differ by a player or two, the overlap is scaled to the card's."""
    C, O = [0], [0]
    for i, v in enumerate(order, 1):
        top = set(order[:i])
        C.append(C[-1] + by.get(v, 0)); O.append(sum(max(0, len(top & set(x)) - 1) for x in sets))
    extra = max(0, C[-1] - total); out, last = {}, 0
    for i, v in enumerate(order, 1):
        u = total if i == len(order) else min(total, max(last, C[i] - (round(O[i] * extra / O[-1]) if O[-1] else 0)))
        if u > last:
            out[v] = u - last
        last = u
    return out


class _Once(dict):
    """Each question asked once even when two threads want it at the same moment."""
    def __init__(self):
        super().__init__(); self.lk = threading.Lock()
    def ask(self, k, f):
        with self.lk:
            x = self.setdefault(k, [threading.Lock(), None, False])
        with x[0]:
            if not x[2]:
                x[1] = f(); x[2] = True
            return x[1]


def _ver(v):
    try:
        return tuple(int(x) for x in v.split("."))
    except ValueError:
        return ()


def _asc_live(keys_dir):
    """Newest version on sale per App Store Connect. Guy, Nov 6: Apple's public lookup kept telling the report's server 1.3.2 hours after 1.3.3 went live, which dropped 1.3.3 players."""
    c = json.load(open(os.path.join(keys_dir, "asc-metrics.json")))
    now = int(time.time())
    tok = jwt.encode({"iss": c["issuer_id"], "iat": now, "exp": now + 600, "aud": "appstoreconnect-v1"}, open(os.path.join(keys_dir, c["key_file"])).read(), algorithm="ES256", headers={"kid": c["key_id"], "typ": "JWT"})
    r = requests.get(f"https://api.appstoreconnect.apple.com/v1/apps/{APP_ID}/appStoreVersions", headers={"Authorization": "Bearer " + tok}, timeout=30,
                     params={"filter[platform]": "IOS", "filter[appStoreState]": "READY_FOR_SALE", "limit": 20, "fields[appStoreVersions]": "versionString"})
    r.raise_for_status()
    return max((_ver(x["attributes"]["versionString"]) for x in r.json()["data"]), default=())


def _live(keys_dir):
    """Version on the App Store now + its release date (None = unknown); builds newer than this (in review / TestFlight) are test devices, so they're left out."""
    ver, day = (), None
    for _ in range(3):
        try:
            r = requests.get("https://itunes.apple.com/lookup", params={"id": APP_ID, "country": "us", "t": int(time.time())}, timeout=20).json()["results"][0]   # Guy, Nov 21: "t" skips Apple's cached answer (said 1.3.17 for 9+ hours after 1.3.18 went live, so 1.3.18+ started a day late)
            ver, day = _ver(r["version"]), pd.Timestamp(r["currentVersionReleaseDate"]).tz_convert("America/New_York").date()
            break
        except Exception:
            pass
    try:
        asc = _asc_live(keys_dir)
        if asc and asc != ver:
            ver, day = asc, None
    except Exception:
        pass
    return (ver, day) if ver else (FIRST, START)


def _live_known(keys_dir):
    """The App Store's version, or () when neither App Store Connect nor Apple's lookup answered (Dec 9: the test-device filter must never guess)."""
    v, day = _live(keys_dir)
    return () if (v, day) == (FIRST, START) else v


def fetch(keys_dir, today):
    creds = Credentials.from_authorized_user_file(os.path.join(keys_dir, "ga4-token.json"), SCOPES)
    if not creds.valid:
        creds.refresh(Request())
    s = AuthorizedSession(creds)
    _td_load(s, _live_known(keys_dir))   # Dec 7: day's test-device list into NO_CT; Dec 9: + versions not on the App Store yet
    rng = lambda days, end=0: {"startDate": max(today - dt.timedelta(days=days), START).isoformat(), "endDate": max(today - dt.timedelta(days=end), START).isoformat()}
    ev = lambda name: {"filter": {"fieldName": "eventName", "stringFilter": {"value": name}}}
    d14, d7, dall = rng(14), rng(6, 0), rng(9999)   # d7 = last 7 days incl. today (Guy, Nov 21: "All versions should include today too"); dall = everything since Nov 1
    CALLS[0] = 0
    _load_state(s, today)   # Dec 28: what each version has so far (saved answers of quiet version groups are reused)
    live, released = _live(keys_dir)
    first_day = lambda v: min((dt.date(int(d[:4]), int(d[4:6]), int(d[6:])) for (d,), (n,) in _run(s, {"dateRanges": [dall], "dimensions": [{"name": "date"}], "metrics": [{"name": "activeUsers"}], "dimensionFilter": {"filter": {"fieldName": "appVersion", "stringFilter": {"value": v}}}}) if n >= 5), default=None)   # first day a version had 5+ players
    # Guy, Nov 21: 1.3.18+ moved from Nov 20 to Nov 21 once 1.3.19 shipped (a version no longer live fell back to its first 5-player day).
    # Apple's own date is saved while a version is live and used from then on.
    _lv = ".".join(map(str, live))
    try: _saved = json.load(open(RELFILE))
    except Exception: _saved = {}
    if released and _lv not in RELEASED and _saved.get(_lv) != released.isoformat():
        _saved[_lv] = released.isoformat()
        try: json.dump(_saved, open(RELFILE, "w"), indent=1, sort_keys=True)
        except Exception: pass
    for _v, _d in _saved.items():
        RELEASED.setdefault(_v, dt.date.fromisoformat(_d))
    released = released or RELEASED.get(_lv) or first_day(_lv) or today
    vers = [v[0] for v, _ in _run(s, {"dateRanges": [dall], "dimensions": [{"name": "appVersion"}], "metrics": [{"name": "activeUsers"}]}) if FIRST <= _ver(v[0]) <= live]
    out = {"versions": vers, "live": ".".join(map(str, live)), "daily": {}, "week": {}, "outcome": {}, "kind": {}, "reach": {}, "all": {}}
    if not vers:
        return {"GA4 Game Lite": (pd.DataFrame([{"json": json.dumps(out)}]), None)}
    newer = {"filter": {"fieldName": "appVersion", "inListFilter": {"values": vers}}}
    # Guy, Nov 4: before its release day a version only ran on review/test devices (1.3.2: 2 purchases, 14 Super Solves), so those days don't count.
    # Nov 6: this must hold for every version, not just the live one, or old test data comes back each time a new version ships.
    rel = lambda v: RELEASED.get(v) or (released if _ver(v) == live else first_day(v) or today)
    out["released"] = {v: rel(v).isoformat() for v in vers}
    tests = [{"andGroup": {"expressions": [{"filter": {"fieldName": "appVersion", "stringFilter": {"value": v}}},
                                           {"filter": {"fieldName": "date", "inListFilter": {"values": pre}}}]}}
             for v in vers for pre in [[(START + dt.timedelta(days=i)).strftime("%Y%m%d") for i in range((rel(v) - START).days)]] if pre]
    if tests:
        newer = {"andGroup": {"expressions": [newer, {"notExpression": {"orGroup": {"expressions": tests}}}]}}
    for (d,), (n,) in _run(s, {"dateRanges": [dall], "dimensions": [{"name": "date"}], "metrics": [{"name": "activeUsers"}], "dimensionFilter": newer}):
        out["daily"].setdefault(f"{d[:4]}-{d[4:6]}-{d[6:]}", {})["players"] = int(n)
    # Guy, Dec 12 ("How many players are active today? 46? 37?"): players whose first day is that day, ANY event (level 1 or not), the same filters as
    # "players": the report adds RevenueCat first opens beyond this number (people Firebase hasn't heard from yet), never beyond level-1 new players
    for (d, d2), (n,) in _run(s, {"dateRanges": [dall], "dimensions": [{"name": "date"}, {"name": "firstSessionDate"}], "metrics": [{"name": "activeUsers"}], "dimensionFilter": newer, "limit": 100000}):
        if d == d2:
            out["daily"].setdefault(f"{d[:4]}-{d[4:6]}-{d[6:]}", {})["fresh"] = int(n)
    evf = {"andGroup": {"expressions": [{"filter": {"fieldName": "eventName", "inListFilter": {"values": EVENTS}}}, newer]}}
    one = lambda name: {"andGroup": {"expressions": [ev(name), newer]}}
    for (d, e), (n,) in _run(s, {"dateRanges": [dall], "dimensions": [{"name": "date"}, {"name": "eventName"}], "metrics": [{"name": "eventCount"}], "dimensionFilter": evf}):
        out["daily"].setdefault(f"{d[:4]}-{d[4:6]}-{d[6:]}", {})[e] = int(n)
    # Guy, Dec 12 ("review every metric ... fix any mistakes like this"): per-day counts made the SAME way as the Game stats cards, so the
    # Players per day tooltip and the cards never disagree: ads = between-level ads + FINISHED reward videos; Super Stir / Solve without
    # tutorial uses; tries = lv_left (a restart counts, skips don't), the Win rate card's tries
    _dk = lambda d: f"{d[:4]}-{d[4:6]}-{d[6:]}"
    _dq = lambda dims, f: _run(s, {"dateRanges": [dall], "dimensions": [{"name": "date"}] + [{"name": x} for x in dims], "metrics": [{"name": "eventCount"}], "dimensionFilter": {"andGroup": {"expressions": [f, newer]}}, "limit": 100000})
    for (d, k), (n,) in _dq(["customEvent:kind"], ev("ad_shown")):
        if k not in ("", "(not set)", "rewarded"):
            x = out["daily"].setdefault(_dk(d), {}); x["ads"] = x.get("ads", 0) + int(n)
    for (d,), (n,) in _dq([], ev("rewarded_watched")):
        x = out["daily"].setdefault(_dk(d), {}); x["ads"] = x.get("ads", 0) + int(n); x["rwatched"] = int(n)
    for (d, e), (n,) in _dq(["eventName"], {"andGroup": {"expressions": [{"filter": {"fieldName": "eventName", "inListFilter": {"values": SUPERS}}}, {"notExpression": _tut()}]}}):
        out["daily"].setdefault(_dk(d), {})[e.replace("super_", "") + "_nt"] = int(n)
    for (d, o), (n,) in _dq(["customEvent:outcome"], ev("lv_left")):
        if o not in ("skip", "", "(not set)"):
            x = out["daily"].setdefault(_dk(d), {}); x["tries"] = x.get("tries", 0) + int(n)
    # Guy, Dec 2: reward videos per day by version, finished (rewarded_watched) and offered (rewarded_offer_shown); 1.5.4-1.5.6 had 0 of 72
    out["rwv"] = {}
    for (d, v, e), (n,) in _run(s, {"dateRanges": [dall], "dimensions": [{"name": "date"}, {"name": "appVersion"}, {"name": "eventName"}], "metrics": [{"name": "eventCount"}],
                                    "dimensionFilter": {"andGroup": {"expressions": [{"filter": {"fieldName": "eventName", "inListFilter": {"values": ["rewarded_watched", "rewarded_offer_shown"]}}}, newer]}}, "limit": 100000}):
        r = out["rwv"].setdefault(f"{d[:4]}-{d[4:6]}-{d[6:]}", {}).setdefault(v, [0, 0])
        r[0 if e == "rewarded_watched" else 1] += int(n)
    wk = _run(s, {"dateRanges": [d7], "metrics": [{"name": "activeUsers"}], "dimensionFilter": newer})
    out["week"]["players"] = int(wk[0][1][0]) if wk else 0
    for (e,), (n,) in _run(s, {"dateRanges": [d7], "dimensions": [{"name": "eventName"}], "metrics": [{"name": "eventCount"}], "dimensionFilter": evf}):
        out["week"][e] = int(n)
    out["week"].update(_supers(s, d7, newer))   # Guy, Nov 22: tutorial uses left out
    for (o,), (n,) in _run(s, {"dateRanges": [d7], "dimensions": [{"name": "customEvent:outcome"}], "metrics": [{"name": "eventCount"}], "dimensionFilter": one("level_end")}):
        if o != "(not set)":
            out["outcome"][o] = int(n)
    for (k,), (n,) in _run(s, {"dateRanges": [d7], "dimensions": [{"name": "customEvent:kind"}], "metrics": [{"name": "eventCount"}], "dimensionFilter": one("ad_shown")}):
        if k != "(not set)":
            out["kind"][k] = int(n)
    # Guy, Nov 12: finished shares (game save 205+ logs share_done; kind = what was shared), last 7 days incl. today
    out["shares"] = {"by": {}}
    for (k,), (c, u) in _run(s, {"dateRanges": [d7], "dimensions": [{"name": "customEvent:kind"}], "metrics": [{"name": "eventCount"}, {"name": "totalUsers"}], "dimensionFilter": one("share_done")}):
        out["shares"]["by"][k] = int(c)
    r = _run(s, {"dateRanges": [d7], "metrics": [{"name": "eventCount"}, {"name": "totalUsers"}], "dimensionFilter": one("share_done")})
    out["shares"]["n"], out["shares"]["players"] = (int(r[0][1][0]), int(r[0][1][1])) if r else (0, 0)
    # Guy, Nov 9: +Moves videos (out of moves popup) are revenue: offers vs watched, last 7 complete days
    out["moves"] = {}
    for e in ("rewarded_offer_shown", "rewarded_watched"):
        f = {"andGroup": {"expressions": [one(e), {"filter": {"fieldName": "customEvent:placement", "stringFilter": {"value": "out_of_moves"}}}]}}
        r = _run(s, {"dateRanges": [d7], "metrics": [{"name": "eventCount"}, {"name": "totalUsers"}], "dimensionFilter": f})
        out["moves"][e] = [int(r[0][1][0]), int(r[0][1][1])] if r else [0, 0]
    # Guy, Nov 4: a player whose furthest level changes shows up once per level in a by-level report (285 "players" vs 53 real),
    # so ask for each level how many different players reached it or beyond
    lvs = sorted(int(lv) for (lv,), _ in _run(s, {"dateRanges": [dall], "dimensions": [{"name": "customUser:max_level"}], "metrics": [{"name": "activeUsers"}], "dimensionFilter": newer, "limit": 1000}) if lv.isdigit())
    # Nov 27: the report only shows the "Where players stop" steps, so ask only for the first level at or past each step (+ the lowest level =
    # all players): ~15 questions instead of one per level ever reached (~300; the refresh hit 1,010 questions). Same numbers on the page.
    need = sorted({lvs[0]} | {min(x for x in lvs if x >= st) for st in STEPS if any(x >= st for x in lvs)}) if lvs else []
    rs = _many(s, [{"dateRanges": [{"startDate": dall["startDate"], "endDate": dall["endDate"]}], "metrics": [{"name": "activeUsers"}],
                    "dimensionFilter": {"andGroup": {"expressions": [newer, GE(lv)]}}} for lv in need])
    for lv, r in zip(need, rs):
        out["reach"][str(lv)] = int(r[0][1][0]) if r else 0
    # Guy, Nov 6: split each bar: played in the last 3 days (today + 2 before) = still playing; the rest of that bar has left
    def reached(base, dr, st, l1=False):   # l1 (Nov 27): new players only = played level 1, then reached the level (funnel; only where the plain count is above 0)
        ks = [lv for lv in st if any(x >= lv for x in lvs)]
        if l1:
            plain = reached(base, dr, st)
            ml = lambda lv: GE(lv)
            # Dec 14 (page 632 vs data check 621; run 49311695761): GA4's funnel counted 11 more players at step 1 than a plain count with the very
            # same filter (621 = 621 on every first day), so the level-1 bar is the plain count, one number with the check and the other cards
            def _l1n():
                r = _run(s, {"dateRanges": [dr], "metrics": [{"name": "totalUsers"}], "dimensionFilter": {"andGroup": {"expressions": [base, l1of(base), NO_CT]}}})
                return int(r[0][1][0]) if r else 0
            def _one(lv):
                return ((_l1n() if lv <= 1 else _fun1(s, [{"andGroup": {"expressions": [base, l1of(base), NO_CT]}}, {"andGroup": {"expressions": [base, ml(lv), NO_CT]}}], dr["startDate"], dr["endDate"])[1])
                              if plain.get(str(lv)) else 0)
            return dict(zip([str(lv) for lv in ks], _side([lambda lv=lv: _one(lv) for lv in ks])))
        rs = _many(s, [{"dateRanges": [dr], "metrics": [{"name": "activeUsers"}], "dimensionFilter": {"andGroup": {"expressions": [base] + [GE(lv)]}}} for lv in ks])
        return {str(lv): int(next(iter(r), ([], [0]))[1][0]) for lv, r in zip(ks, rs)}
    out["active"] = reached(newer, {"startDate": max(today - dt.timedelta(days=QUIT_DAYS - 1), START).isoformat(), "endDate": today.isoformat()}, STEPS)
    # Guy, Nov 6: did 1.3.4 help? New players only (first opened the game after it came out) vs new players before it, so updaters with high levels don't flatter it
    cmp = {"version": ".".join(map(str, COMPARE)), "live": live >= COMPARE}
    if live >= COMPARE:
        since = released if live == COMPARE else RELEASED.get(cmp["version"])
        since = since or first_day(cmp["version"])   # a later version is live, so Apple only gives that one's date
        if since:
            dates = lambda a, b: [(a + dt.timedelta(days=i)).strftime("%Y%m%d") for i in range((b - a).days + 1)]
            group = lambda vs, ds: {"andGroup": {"expressions": [newer, {"filter": {"fieldName": "appVersion", "inListFilter": {"values": vs}}}, {"filter": {"fieldName": "firstSessionDate", "inListFilter": {"values": ds}}}]}}
            cmp["since"] = since.isoformat()
            cmp["new"] = reached(group([v for v in vers if _ver(v) >= COMPARE], dates(since, today)), dall, STEPS, True)
            b0 = RELEASED.get(".".join(map(str, BASE))) or START
            cmp["base"], cmp["bsince"] = ".".join(map(str, BASE)), b0.isoformat()
            cmp["old"] = reached(group([v for v in vers if BASE <= _ver(v) < COMPARE], dates(b0, since - dt.timedelta(days=1))), dall, STEPS, True)
    out["compare"] = cmp
    # Guy, Nov 8: win rate per level. 1.3.4+ sends lv_start_N / lv_win_N for levels 1-25 (players = different people; tries = every start)
    lvf = {"andGroup": {"expressions": [newer, {"filter": {"fieldName": "eventName", "stringFilter": {"matchType": "BEGINS_WITH", "value": "lv_"}}}]}}
    out["lv"] = {}
    for (e,), (u, c) in _run(s, {"dateRanges": [dall], "dimensions": [{"name": "eventName"}], "metrics": [{"name": "totalUsers"}, {"name": "eventCount"}], "dimensionFilter": lvf}):
        kind, _, n = e.rpartition("_")
        if kind in ("lv_start", "lv_win") and n.isdigit():
            row = out["lv"].setdefault(n, {})
            row[kind[3:]], row[kind[3:] + "s"] = int(u), int(c)
    # Guy, Nov 21: "add quiet reminders opt-in rate". New players (first opened in the window, on these versions) who get reminders:
    # soft_provisional = Apple's quiet trial (game save 290+, 1.3.19+), soft_authorized / remind_allow = full permission; off = soft_denied / remind_off
    R_ON, R_OFF = ["soft_provisional", "soft_authorized", "remind_allow"], ["soft_denied", "remind_off", "remind_deny"]   # Dec 9: + remind_deny ("no" to Apple's prompt)
    # Guy, Nov 16: the same tiles for the newest versions only (1.3.11+), from the first one's release day to today
    # Guy, Nov 19: and for the versions before 1.3.11, over the same number of days just before 1.3.11 came out (each 1.3.11+ tile compares to it)
    # Guy, Nov 25: "add another drop down: Today, last 7 days, this month, last month" + "clean up the section to make the cards and data consistent":
    # every card of a view counts the same players over the same days. One question answers up to four periods (GA4 takes 4 date ranges) and both player
    # filters (the first-day dimension: each player has exactly one first day, so the days add up to the players).
    m0 = today.replace(day=1); m1 = (m0 - dt.timedelta(days=1)).replace(day=1)
    PER = [(k, max(a, START), b) for k, a, b in (("today", today, today), ("yest", today - dt.timedelta(days=1), today - dt.timedelta(days=1)), ("d7", today - dt.timedelta(days=6), today), ("month", m0, today), ("last", m1, m0 - dt.timedelta(days=1)), ("d3", today - dt.timedelta(days=2), today)) if b >= START]   # Guy, Dec 28: "add Last 3 days" (today and the 2 days before, like Last 7 days). Last in the list: it shares the "last" question (4 date ranges each), so no extra calls there
    out["periods"] = {k: [a.isoformat(), b.isoformat()] for k, a, b in PER}
    key = lambda d: d.strftime("%Y%m%d")
    span = lambda a, b: [a + dt.timedelta(days=i) for i in range((b - a).days + 1)] if b >= a else []
    FDS = {k: {key(d) for d in span(a, b)} for k, a, b in PER}
    AND = lambda *x: {"andGroup": {"expressions": [y for y in x if y]}}
    INN = lambda f, v: {"filter": {"fieldName": f, "inListFilter": {"values": list(v)}}}
    GB = [1, 6, 11, 16, 21, 31, 51, 101]   # Guy, Nov 28: furthest-level groups 1-5, 6-10, 11-15, 16-20, 21-30, 31-50, 51-100, 101+

    def tiles(vs, allv, since=START, until=today, extra=None):   # extra (Guy, Dec 5): A/B group filter for the 1.6.0+ cards' Group A / Group B lines   # since / until = the version group's own days: new players of a group started on it (players who updated into it are not new)
        FD = {k: {d for d in v if key(since) <= d <= key(until)} for k, v in FDS.items()}
        fil = AND(INN("appVersion", vs) if extra else newer, INN("appVersion", vs), extra)
        L1 = l1of(fil)   # Dec 5: same players, under GA4's 9-field limit when a group filter is on (plain L1 otherwise, so saved answers stay the same)
        rgs = [{"startDate": a.isoformat(), "endDate": b.isoformat(), "name": k} for k, a, b in PER]
        if extra:   # Dec 5: difficulty groups (diff_ab, 1.6.5+ only): GA4 takes one field too many with the test-day date rule, so the days start on 1.6.5's
            g0 = min((rel(v) for v in vs if v in vers), default=None)   # Dec 8: the group's own first release day (1.6.5 to 1.6.7, 1.6.8+)   # release day instead (same effect: review/test days before it are out)
            if not g0:
                return {}   # 1.6.5 not live yet: no split, no GA4 questions
            rgs = [{"startDate": max(a, g0).isoformat(), "endDate": b.isoformat(), "name": k} for k, a, b in PER if b >= g0]
            if not rgs:
                return {}

        _qs = _Once()
        def q(dims, mets, *f):
            return _qs.ask(json.dumps([dims, mets, f], sort_keys=True), lambda: _q(dims, mets, *f))
        def _q(dims, mets, *f):   # rows as (first day, other dims..., period), values
            chs = [rgs[i:i + 4] for i in range(0, len(rgs), 4)]   # GA4: at most 4 date ranges per question; the questions go in one batch call (Dec 1)
            bodies = [{"dateRanges": ch, "dimensions": [{"name": d} for d in ["firstSessionDate"] + dims], "metrics": [{"name": m} for m in mets], "dimensionFilter": AND(fil, *f), "limit": 100000} for ch in chs]
            try:
                ans = _runs(s, bodies)
            except RuntimeError as x:   # Dec 5: a difficulty-group question over GA4's 9-field limit leaves only that card's Classic/Tougher line blank
                if not extra or "limited to 9" not in str(x):
                    raise
                print(f"GROUP TILE SKIPPED {dims}: over GA4's 9 fields", flush=True)
                return []
            return [(r[0], r[1]) if len(ch) > 1 else (r[0] + [ch[0]["name"]], r[1]) for ch, rows in zip(chs, ans) for r in rows]

        def add(rows, pick=lambda d: "n", i=0):   # {(period, who): {name: total}}
            o = {}
            for d, v in rows:
                for who in ("all",) + (("new",) if d[0] in FD[d[-1]] else ()):
                    x = o.setdefault((d[-1], who), {}); k = pick(d); x[k] = x.get(k, 0) + int(v[i])
            return o
        def plays(*f):   # Guy, Dec 17 ("cut them": 1,785 questions, limit 1,500): players by first day AND the once-only "all" count in ONE batch call
            # (was two calls; same questions, same answers). Dec 14: "all" = no firstSessionDate split, so a player GA4 lists under two first days counts once
            chs = [rgs[i:i + 4] for i in range(0, len(rgs), 4)]
            b1 = [{"dateRanges": ch, "dimensions": [{"name": "firstSessionDate"}], "metrics": [{"name": "activeUsers"}], "dimensionFilter": AND(fil, *f), "limit": 100000} for ch in chs]
            b2 = [{"dateRanges": ch, "metrics": [{"name": "activeUsers"}], "dimensionFilter": AND(fil, *f), "limit": 1000} for ch in chs]
            if len(b1) + len(b2) > 5:   # GA4 takes at most 5 questions per batch
                o = add(q([], ["activeUsers"], *f)); a2 = _runs(s, b2) if o else []
            else:
                try:
                    ans = _runs(s, b1 + b2)
                except RuntimeError as x:
                    if not extra or "limited to 9" not in str(x):
                        raise
                    print("GROUP TILE SKIPPED players: over GA4's 9 fields", flush=True)
                    return {}
                o = add([(r[0], r[1]) if len(ch) > 1 else (r[0] + [ch[0]["name"]], r[1]) for ch, rows in zip(chs, ans[:len(b1)]) for r in rows]); a2 = ans[len(b1):]
            for ch, rows in zip(chs, a2):
                for r in rows:
                    k = r[0][-1] if len(ch) > 1 else ch[0]["name"]
                    if (k, "all") in o:
                        o[(k, "all")]["n"] = int(r[1][0])
            return o
        # Dec 28: every question below that needs no other answer, asked ahead side by side (q hands back the same answer when its line comes).
        # A question missing from this list still works, it just waits its turn; one that fails here is asked again on its own line, as before
        _sf = AND(INN("eventName", SUPERS), {"notExpression": _tut()}); _e, _u = ["eventCount"], ["activeUsers"]; _k = "customEvent:kind"; _o = "customEvent:outcome"
        _rwk = {"filter": {"fieldName": "customEvent:kind", "stringFilter": {"value": "rewarded"}}}; _skp = {"filter": {"fieldName": "customEvent:outcome", "stringFilter": {"value": "skip"}}}
        def _try(f):
            try: return f()
            except Exception: return None
        F_US = {"filter": {"fieldName": "country", "stringFilter": {"value": "United States"}}}
        _p0 = _side([plays, lambda: _try(lambda: plays(F_US))] + [lambda a=a: _try(lambda: q(*a)) for a in (
            ([], ["sessions", "userEngagementDuration", "activeUsers"]), ([_o], _e, ev("lv_left")), ([_k], _e, ev("ad_shown")), (["eventName"], _e, _sf), ([], _u, _sf), (["eventName", _k], _e, _sf),
            (["eventName", "customEvent:placement"], _e, INN("eventName", ["rewarded_offer_shown", "rewarded_watched", "rewarded_unavailable"])), ([], ["totalUsers"], ev("rewarded_watched")),
            (["customEvent:placement"], _e, ev("ad_revenue"), _rwk), ([_k], _e, ev("share_done")), ([], ["totalUsers"], ev("share_done")), (["customEvent:a"], _e, ev("pack_pill")),
            (["customEvent:a"], ["totalUsers"], ev("pack_pill")), (["customEvent:tp", _o], _e, ev("level_end")), (["appVersion"], _u), ([_k, _o], _e, ev("lv_left")), (["customEvent:type", _o], _e, ev("lv_left")),
            (["eventName", _o], _e, INN("eventName", ["speed_round", "slide_round", "cork_frenzy", "bubble_burst", "scratch_ticket"])), ([_k], _e, ev("bonus_skip")), (["customEvent:key", _o], _e, ev("lv_left")),
            (["customEvent:first_try", "customEvent:help"], _e, ev("lv_left")), (["customEvent:first_try"], _e, ev("lv_left"), _skp), ([_k], _e, ev("ad_revenue")), (["customUser:max_level"], _u))])
        players = _p0[0]
        usp = _p0[1]   # Guy, Dec 29 ("add a US players card to the social report"): active players in the United States, each counted once, same test-device rules as every card
        # Guy, Dec 8: "Can some of these empty cards fallback on firebase": sessions + foreground time for the Apple cards on days Apple hasn't posted (Today/Yesterday)
        ses = {}; _g1 = {"today": {}, "yest": {}}   # _g1 = Google Analytics' own rows for today and yesterday, by first day
        for d, v in q([], ["sessions", "userEngagementDuration", "activeUsers"]):
            if d[-1] in _g1:
                _g1[d[-1]][d[0]] = [int(float(v[0])), int(float(v[1])), int(float(v[2]))]
            for who in ("all",) + (("new",) if d[0] in FD[d[-1]] else ()):
                x = ses.setdefault((d[-1], who), [0, 0, 0]); x[0] += int(float(v[0])); x[1] += int(float(v[1])); x[2] += int(float(v[2]))
        # Guy, Dec 22 ("sessions and time per session are missing. Fix it"): Google Analytics has almost none of today's sessions until hours into
        # the day (4 AM: 2 sessions vs 15 in the stream), so Today read "-". While the stream has more of a day's sessions than GA4, that day's part
        # of every period that holds it comes from the stream instead (same count: sessions, time on screen, active players).
        # Guy, Dec 22 ("Use the stream"): yesterday too, while it is still a streaming table.
        from . import raw_eastern as _rw
        _yd = today - dt.timedelta(days=1)
        for _nm, _dy in (("today", today),) + ((("yest", _yd),) if _rw.streamed(_yd) else ()):
            if not any(r["name"] == _nm for r in rgs):
                continue
            _gt = _g1[_nm]; _lt = {d0: [a, b, c] for d0, a, b, c in _rw.sessions_day(AND(fil, NO_CT), _dy)}   # NO_CT = test devices out, as every GA4 question gets
            if sum(v[0] for v in _lt.values()) <= sum(v[0] for v in _gt.values()):
                continue
            for k, a, b in PER:
                if not (a <= _dy <= b) or not any(r["name"] == k for r in rgs):
                    continue
                for who in ("all", "new"):
                    x = ses.setdefault((k, who), [0, 0, 0])
                    for src, sign in ((_gt, -1), (_lt, 1)):
                        for d0, v in src.items():
                            if who == "all" or d0 in FD[k]:
                                for i in range(3):
                                    if i < 2 or k == _nm or d0 == key(_dy):   # sessions and seconds add up across days; players don't (a player of
                                        x[i] += sign * v[i]                      # that day may have played earlier in the period), so only its new ones are added
        outc = add(q(["customEvent:outcome"], ["eventCount"], ev("lv_left")), lambda d: d[1])   # Dec 5 (Guy: "Can you do both?"): win rate per try from lv_left (a restart = a try; level_end only ended on a win or leave, so it read ~100%)
        kind = add(q(["customEvent:kind"], ["eventCount"], ev("ad_shown")), lambda d: d[1])   # Guy, Nov 30: "make them both finished": the tiles replace rewarded with finished videos (rewarded_watched)
        sf = AND(INN("eventName", SUPERS), {"notExpression": _tut()})
        sup, supu = add(q(["eventName"], ["eventCount"], sf), lambda d: d[1]), add(q([], ["activeUsers"], sf))
        supk = add(q(["eventName", "customEvent:kind"], ["eventCount"], sf), lambda d: d[1] + "|" + d[2])   # Guy, Nov 28: Super Stir / Solve pop-up "by type of use"
        # Guy, Nov 27: "change this card to all reward videos. clicking it shows a pop up with reward video by type, income earned"
        mv = add(q(["eventName", "customEvent:placement"], ["eventCount"], INN("eventName", ["rewarded_offer_shown", "rewarded_watched", "rewarded_unavailable"])), lambda d: d[1] + "|" + d[2])   # Guy, Nov 29: + missed videos (tapped, none could load or play)
        mvu = add(q([], ["totalUsers"], ev("rewarded_watched")))
        mvd = add(q(["customEvent:placement"], ["eventCount"], ev("ad_revenue"), {"filter": {"fieldName": "customEvent:kind", "stringFilter": {"value": "rewarded"}}}), lambda d: d[1])   # Guy, Dec 2: rewarded videos shown per type (counts); the dollars come from AdMob in the report
        sh, shu = add(q(["customEvent:kind"], ["eventCount"], ev("share_done")), lambda d: d[1]), add(q([], ["totalUsers"], ev("share_done")))
        def _safe(f):   # Guy, Dec 12: a field GA4 hasn't finished registering must not stop the report
            try:
                return f()
            except Exception as x:
                print(f"FREE PACK QUESTION SKIPPED: {str(x)[:120]}", flush=True)
                return {}
        # Guy, Dec 12: "see when players turn off the free color pack preview" (pack_pill a = off / on / shop, since save 276) and
        # "a metric that tracks if they finished the level with color pack trial on" (level_end tp = 1 on / 0 off, save 875+, free pack levels only)
        pkt = _safe(lambda: add(q(["customEvent:a"], ["eventCount"], ev("pack_pill")), lambda d: d[1]))
        pku = _safe(lambda: add(q(["customEvent:a"], ["totalUsers"], ev("pack_pill")), lambda d: d[1]))
        tpe = _safe(lambda: add(q(["customEvent:tp", "customEvent:outcome"], ["eventCount"], ev("level_end")), lambda d: d[1] + "|" + d[2]))
        # Guy, Nov 28: "make all the cards in that area clickable": breakdowns for the card pop-ups
        byv = add(q(["appVersion"], ["activeUsers"]), lambda d: d[1])   # players by version (a player on two versions counts in both)
        # Guy, Dec 31 ("only count what version they are on now?" -> "Yes, switch it"): All versions cards: each player once, under the newest version
        def _cur():
            from . import raw_eastern as _rw
            o = {}
            for k, a_, b_ in PER:
                ps = _rw.player_versions(AND(fil, NO_CT), a_, b_)
                if ps is None:   # days from before the raw export (Nov 22): the old by-version count stays
                    continue
                for who in ("all", "new"):
                    n_ = players.get((k, who), {}).get("n", 0); by = {v: c for v, c in byv.get((k, who), {}).items() if c}
                    if n_ and by:
                        o[(k, who)] = newest_only(sorted(by, key=lambda v: _ver(v) or (0,), reverse=True), by, n_, [vs_ for d0, vs_ in ps if who == "all" or d0 in FD[k]])
            return o
        cur = (_try(_cur) or {}) if allv else {}
        wkd = add(q(["customEvent:kind", "customEvent:outcome"], ["eventCount"], ev("lv_left")), lambda d: d[1] + "|" + d[2])
        wty = add(q(["customEvent:type", "customEvent:outcome"], ["eventCount"], ev("lv_left")), lambda d: d[1] + "|" + d[2])   # Guy, Dec 9: "add recipe levels as a type in 1.7.1": lv_left type (save 837) = recipe / mystery / lock / ice / plain
        bon = add(q(["eventName", "customEvent:outcome"], ["eventCount"], INN("eventName", ["speed_round", "slide_round", "cork_frenzy", "bubble_burst", "scratch_ticket"])), lambda d: d[1] + "|" + d[2])   # Guy, Dec 9: "also account for bonus levels"; outcome from save 837 (1.7.1)
        bsk = add(q(["customEvent:kind"], ["eventCount"], ev("bonus_skip")), lambda d: d[1])   # 2 fields: level + type + outcome went past GA4's 9-field cap   # Guy, Dec 9: "Win Rate by Level Type (easy, hard, puzzle, etc)" on top of the Win rate pop-up
        wlv = add(q(["customEvent:key", "customEvent:outcome"], ["eventCount"], ev("lv_left")), lambda d: d[1] + "|" + d[2])   # tries by level and outcome (lv_left, Dec 5)
        # Guy, Dec 5: first-try win rate (first_try / help arrive as text from save 769, 1.6.5 (171)). GA4 allows 9 fields per question (filters count),
        # so two small questions: help is only sent on wins, so first_try 1 + help 0 = won first try with no paid help; skips come off the tries.
        ftq = add(q(["customEvent:first_try", "customEvent:help"], ["eventCount"], ev("lv_left")), lambda d: d[1] + "|" + d[2])
        fts = add(q(["customEvent:first_try"], ["eventCount"], ev("lv_left"), {"filter": {"fieldName": "customEvent:outcome", "stringFilter": {"value": "skip"}}}), lambda d: d[1])
        adk = {}
        for d, v in q(["customEvent:kind"], ["eventCount"], ev("ad_revenue")):   # ads shown by type (1.3.19+); Guy, Dec 2: dollars come from AdMob, the game's own values were late and partial ($0.07 vs $0.41)
            for who in ("all",) + (("new",) if d[0] in FD[d[-1]] else ()):
                x = adk.setdefault((d[-1], who), {}); x[d[1]] = x.get(d[1], 0) + int(v[0])
        # furthest level of the middle player
        # Nov 27: the "new" side only counts players who played level 1 (L1), so a reinstall that came back on level 6 is not a new player on level 6
        lvl = {}
        for d, v in q(["customUser:max_level"], ["activeUsers"]):   # GA4 lists every level in every period, with 0 players
            if d[1].isdigit() and v[0]:
                for who in ("all",) + (("new",) if d[0] in FD[d[-1]] else ()):
                    lvl.setdefault((d[-1], who), set()).add(int(d[1]))
        every, cache = sorted({x for v in lvl.values() for x in v}), _Once()

        def reach(lv):   # plain counts; for "new" an upper bound (reinstalls included), see half_new
            return cache.ask(lv, lambda: plays(GE(lv)) if any(x >= lv for x in every) else {})   # Dec 14: "all" counted once (292 vs 289); Dec 17: both in one batch call
        half, grp = {}, {}
        def _half(sr, ls):
            v = sorted(ls); top = reach(v[0]).get(sr, {}).get("n", 0); lo, hi = 0, len(v)
            while hi - lo > 1:
                m = (lo + hi) // 2
                if reach(v[m]).get(sr, {}).get("n", 0) * 2 >= top: lo = m
                else: hi = m
            return [v[lo], top, v[-1]], _side([lambda x=x: reach(x).get(sr, {}).get("n", 0) if x > v[0] else top for x in GB])   # Guy, Nov 28: players by furthest level, groups GB (count = reached this group or higher)
        _sr = [x for x in lvl if x[1] != "new"]
        for x, (h, g) in zip(_sr, _side([lambda x=x: _half(x, lvl[x]) for x in _sr])):
            half[x], grp[x] = h, g
        # first days: level 10 on day one, next day, day 7 (Dec 7: on day 7 itself)
        first = min(a for _, a, _ in PER); whole = {"startDate": first.isoformat(), "endDate": today.isoformat()}
        first14 = max(START, min(first, today - dt.timedelta(days=35))); fw = {"startDate": first14.isoformat(), "endDate": today.isoformat()}   # Guy, Dec 16: back 35 days (was 14) so the Day-28 tiles have their start days
        two = lambda *f: {(d, d2): int(n) for (d, d2), (n,) in _run(s, {"dateRanges": [fw], "dimensions": [{"name": "firstSessionDate"}, {"name": "date"}], "metrics": [{"name": "activeUsers"}], "dimensionFilter": AND(fil, INN("firstSessionDate", [key(d) for d in span(first14, today)]), *f), "limit": 100000})}
        # Nov 27: new players = first day on these versions AND a level-1 event that day (L1); level 10 = the same players (max level is per player)
        _m10 = GE(10)
        pair, _t10 = _side([lambda: two(L1), lambda: two(_m10)]); base = {d: n for (d, d2), n in pair.items() if d == d2}
        # level 10 on day one: the max level can't sit in the same question as L1 (GA4 reads it off the level-1 event = 1), so funnel L1 -> level 10+ that day,
        # only on days where the plain count (reinstalls included) is above 0
        D = lambda k: dt.datetime.strptime(k, "%Y%m%d").date()
        _h = [d for (d, d2), n in _t10.items() if d == d2 and n and base.get(d)]
        _hi = lambda: {(d, d): n for d, n in _fun(s, _h, fil, lambda d: (AND(_m10, INN("date", [d])), D(d))).items()}
        W1 = {"today": span(max(START, today - dt.timedelta(days=1)), today - dt.timedelta(days=1)), "yest": span(max(START, today - dt.timedelta(days=2)), today - dt.timedelta(days=2)), "d7": span(max(START, today - dt.timedelta(days=8)), today - dt.timedelta(days=2)), "d3": span(max(START, today - dt.timedelta(days=4)), today - dt.timedelta(days=2))}
        W7 = {"today": [], "yest": span(max(START, today - dt.timedelta(days=8)), today - dt.timedelta(days=8)), "d7": span(max(START, today - dt.timedelta(days=14)), today - dt.timedelta(days=8)), "d3": span(max(START, today - dt.timedelta(days=10)), today - dt.timedelta(days=8))}
        W28 = {"today": [], "yest": span(max(START, today - dt.timedelta(days=29)), today - dt.timedelta(days=29)), "d7": span(max(START, today - dt.timedelta(days=35)), today - dt.timedelta(days=29)), "d3": span(max(START, today - dt.timedelta(days=31)), today - dt.timedelta(days=29))}   # Guy, Dec 16: Day-28 = came back on day 28 itself (GameAnalytics' long benchmark)
        for k, a, b in PER:
            if k in ("month", "last"):
                W1[k], W7[k], W28[k] = span(a, min(b, today - dt.timedelta(days=2))), span(a, min(b, today - dt.timedelta(days=8))), span(a, min(b, today - dt.timedelta(days=29)))
        W1, W7, W28 = ({k: [d for d in w if since <= d <= until] for k, w in W.items()} for W in (W1, W7, W28))
        n1 = sorted({key(d) for w in W1.values() for d in w if base.get(key(d))}); n7 = sorted({key(d) for w in W7.values() for d in w if base.get(key(d))})
        D = lambda k: dt.datetime.strptime(k, "%Y%m%d").date()
        n28 = sorted({key(d) for w in W28.values() for d in w if base.get(key(d))})
        hi10, b1, b7, b28 = _side([_hi, lambda: _back(s, n1, fil), lambda: _back(s, n7, fil, until=today), lambda: _back(s, n28, fil, until=today, n_days=28)])   # Nov 27: every group through the funnel (step 1 = played level 1 on the first day); all versions used plain counts before
        ret = lambda w, bk: [sum(min(bk.get(key(d), 0), base.get(key(d), 0)) for d in w), sum(base.get(key(d), 0) for d in w)] + ([w[0].isoformat(), w[-1].isoformat()] if w else [None, None])
        # reminders: new players of the period (counted up to today)
        # Nov 27: only new players who played level 1: funnel reminder status (sent at launch) -> level-1 event, first day in the period
        def rq(names, ds):
            if not ds:
                return 0
            fd = INN("firstSessionDate", sorted(ds))
            return _fun1(s, [AND(fil, fd, INN("eventName", names), NO_CT), AND(fil, fd, L1, NO_CT)], min(D(d) for d in ds).isoformat(), today.isoformat())[1]

        def rq2(names, ds):   # Guy, Nov 28: full reminders / turned off come after level 1 (the reminder card shows after a win), so the order is level 1 -> answer
            if not ds:
                return 0
            fd = INN("firstSessionDate", sorted(ds))
            return _fun1(s, [AND(fil, fd, L1, NO_CT), AND(fil, fd, INN("eventName", names), NO_CT)], min(D(d) for d in ds).isoformat(), today.isoformat())[1]
        # Dec 2: "on" = the card's new players (level 1 on the first day) whose reminder status came that same first day; one funnel per first day (was every
        # player with a status who played level 1 on ANY day, so it passed the card's new players and the card was stuck at 100%: 100 vs Google 94-97)
        _rd = sorted({d for k, _, _ in PER for d in FD[k] if base.get(d)})
        _pk = [k for k, _, _ in PER]
        _rr = _side([lambda: _fun(s, _rd, fil, lambda d: (AND(INN("eventName", R_ON), INN("date", [d])), D(d)), first=True)] + [lambda n=n, k=k: rq2(n, FD[k]) for n in (R_OFF, ["soft_authorized", "remind_allow"]) for k in _pk])
        _ron = _rr[0]
        ron, roff = {k: sum(min(_ron.get(d, 0), base.get(d, 0)) for d in FD[k]) for k, _, _ in PER}, dict(zip(_pk, _rr[1:]))   # Nov 28: turned off read 0 with the launch-first order
        rfull = dict(zip(_pk, _rr[1 + len(_pk):]))   # Guy, Nov 28: full reminders (the rest of "on" = quiet only)
        # Guy, Dec 9 ("This math seems off": 1 + 6 + 1 = 8 of 7 players, 114%): each player is in ONE row, by how reminders stand now. On = still on:
        # players who were on and later turned off leave "on"; off, then back on (remind_on) leaves "off". Asked only where someone turned off.
        def rq3(a, b, c, ds):   # funnel of three steps in order, players at the last
            fd = INN("firstSessionDate", sorted(ds)); st = lambda x: L1 if x == "L1" else INN("eventName", x)
            return _fun1(s, [AND(fil, fd, st(x), NO_CT) for x in (a, b, c)], min(D(d) for d in ds).isoformat(), today.isoformat())[2]
        def _still(k):
            if roff[k]:
                back = min(roff[k], rq3("L1", R_OFF, ["remind_on"], FD[k]))
                gone = min(ron[k], roff[k], rq3(R_ON, "L1", R_OFF, FD[k]))   # was on at launch, then turned off
                fgone = min(rfull[k], rq3("L1", ["soft_authorized", "remind_allow"], R_OFF, FD[k]))
                roff[k] -= back; ron[k] -= max(0, gone - back); rfull[k] -= max(0, fgone - back)
        _side([lambda k=k: _still(k) for k in _pk])
        NEWN = {k: sum(base.get(d, 0) for d in FD[k]) for k, _, _ in PER}   # new players = first day on these versions, one number on every card
        # Nov 27: typical / top level of new players (played level 1): funnel L1 -> max level >= lv, asked only where the plain count could pass
        def _hnew(k):
            ls = sorted(lvl.get((k, "new"), ()))
            top = NEWN[k]
            if not ls or not top:
                return None
            ds = sorted(FD[k]); fd = INN("firstSessionDate", ds); memo = _Once()

            def ex(lv):
                if lv <= ls[0]:
                    return top
                if not reach(lv).get((k, "new"), {}).get("n", 0):
                    return 0
                return memo.ask(lv, lambda: _fun1(s, [AND(fil, fd, L1, NO_CT), AND(fil, fd, GE(lv), NO_CT)], D(ds[0]).isoformat(), today.isoformat())[1])
            lo, hi = 0, len(ls)
            while hi - lo > 1:
                m = (lo + hi) // 2
                if reach(ls[m]).get((k, "new"), {}).get("n", 0) * 2 >= top and ex(ls[m]) * 2 >= top: lo = m
                else: hi = m
            t0, t1 = 0, len(ls)   # top player: highest level a new player reached
            while t1 - t0 > 1:
                m = (t0 + t1) // 2
                if ex(ls[m]) > 0: t0 = m
                else: t1 = m
            return [ls[lo], top, ls[t0]], _side([lambda x=x: ex(x) if x <= ls[t0] else 0 for x in GB])
        for k, x in zip(_pk, _side([lambda k=k: _hnew(k) for k in _pk])):
            if x:
                half[(k, "new")], grp[(k, "new")] = x
        def _ft(t, sk):   # Guy, Dec 5: [won first try (first_try 1, help 0), tries that say first_try, skips left out]
            w = sum(n for x, n in t.items() if x == "1|0")
            # Guy, Dec 16 ("% won should be regardless of attempts"): + [levels won on any try, levels started]. lv_left = one per try of a frontier
            # level; first_try 1 = its first try, so those (skips left out) = levels started; help is only sent on wins, so help 0/1 = a win.
            won = sum(n for x, n in t.items() if x.split("|")[0] in ("0", "1") and x.split("|")[1:] and x.split("|")[1] in ("0", "1"))
            st = sum(n for x, n in t.items() if x.split("|")[0] == "1") - sk.get("1", 0)
            return [w, max(w, sum(n for x, n in t.items() if x.split("|")[0] in ("0", "1")) - sum(n for x, n in sk.items() if x in ("0", "1"))), won, max(won, st)]
        S = {}
        for k, a, b in PER:
            for who in ("all", "new"):
                g = lambda o: o.get((k, who), {})
                S[k + "|" + who] = {"ses": ses.get((k, who), [0, 0, 0]), "players": g(players).get("n", 0) if who == "all" else NEWN[k], "other": NEWN[k] if who == "all" else players.get((k, "all"), {}).get("n", 0),
                                    "back": max(0, players.get((k, "all"), {}).get("n", 0) - players.get((k, "new"), {}).get("n", 0)),   # Guy, Dec 28: returning players = active now, first day before these days (any event; "new" here = every first day, level 1 or not)
                                    "us": [usp.get((k, "all"), {}).get("n", 0), max(0, usp.get((k, "all"), {}).get("n", 0) - usp.get((k, "new"), {}).get("n", 0))] if usp is not None else None,   # Dec 29: [US players, of them returning (same rule as "back")]
                                    "outcome": {x: n for x, n in g(outc).items() if x not in ("", "(not set)")},
                                    "kind": {**{x: n for x, n in g(kind).items() if x not in ("", "(not set)", "rewarded")}, "rewarded": sum(n for x, n in g(mv).items() if x.startswith("rewarded_watched|"))}, "stir": g(sup).get("super_stir", 0), "solve": g(sup).get("super_solve", 0), "superu": g(supu).get("n", 0),
                                    "offers": sum(n for x, n in g(mv).items() if x.startswith("rewarded_offer_shown|")), "watched": sum(n for x, n in g(mv).items() if x.startswith("rewarded_watched|")), "missed": sum(n for x, n in g(mv).items() if x.startswith("rewarded_unavailable|")), "watchu": g(mvu).get("n", 0),
                                    "rwtype": {t: [g(mv).get("rewarded_watched|" + t, 0), g(mv).get("rewarded_offer_shown|" + t, 0), g(mvd).get(t, 0), g(mv).get("rewarded_unavailable|" + t, 0)] for t in sorted({x.split("|", 1)[1] for x in g(mv)} | set(g(mvd)))}, "shares": sum(g(sh).values()), "shareu": g(shu).get("n", 0),
                                    "half": half.get((k, who)), "grp": grp.get((k, who)), "l10": [sum(hi10.get((d, d), 0) for d in FD[k]), NEWN[k]], "d1": ret(W1[k], b1), "d7": ret(W7[k], b7), "d28": ret(W28[k], b28),
                                    "remind": [min(NEWN[k], ron[k]), NEWN[k], min(roff[k], NEWN[k] - min(NEWN[k], ron[k]))], "rfull": rfull[k],
                                    "byver": g(byv), "curver": cur.get((k, who)), "supk": g(supk), "winlv": g(wlv), "winkd": g(wkd), "winty": g(wty), "bonus": g(bon), "bonskip": g(bsk), "ft": _ft(g(ftq), g(fts)), "adcnt": dict(g(adk)), "shkind": g(sh), "pack": {"taps": g(pkt), "users": g(pku), "tp": g(tpe)},
                                    "d1d": [[d.isoformat(), base.get(key(d), 0), min(b1.get(key(d), 0), base.get(key(d), 0))] for d in W1[k]],
                                    "nd": [[f"{d[:4]}-{d[4:6]}-{d[6:]}", base.get(d, 0)] for d in sorted(FD[k])],   # Guy, Dec 16: new players (level 1 on day one) for every start day, today so far included, for the start-week table
                                    "d7d": [[d.isoformat(), base.get(key(d), 0), min(b7.get(key(d), 0), base.get(key(d), 0))] for d in W7[k]],
                                    "d28d": [[d.isoformat(), base.get(key(d), 0), min(b28.get(key(d), 0), base.get(key(d), 0))] for d in W28[k]],
                                    "l10d": [[x, base.get(x, 0), hi10.get((x, x), 0)] for x in sorted(FD[k])]}
        return S

    def block(vf, since, until, label, extra=None):
        vfil = {"andGroup": {"expressions": [newer, {"filter": {"fieldName": "appVersion", "inListFilter": {"values": vf}}}] + ([extra] if extra else [])}}   # Guy, Dec 4: extra = ABANY for 1.6.0+   # newer already drops pre-release test days
        dr = {"startDate": since.isoformat(), "endDate": until.isoformat()}
        B = {"label": label, "vers": vf, "since": since.isoformat(), "until": until.isoformat()}   # Guy, Nov 25: the cards have their own counts (tiles, below); blocks feed the charts
        B["freach"] = reached(vfil, dr, STEPS)   # Guy, Nov 16: "How far players get" for the newest versions (players who reached each step)
        B["factive"] = reached(vfil, {"startDate": max(until - dt.timedelta(days=QUIT_DAYS - 1), since).isoformat(), "endDate": until.isoformat()}, STEPS)   # still playing = played in the last QUIT_DAYS - 1 days
        B["lv"] = {}   # Guy, Nov 16: win rate per level for the newest versions too
        lvf2 = {"andGroup": {"expressions": [vfil, {"filter": {"fieldName": "eventName", "stringFilter": {"matchType": "BEGINS_WITH", "value": "lv_"}}}]}}
        for (e,), (u, c) in _run(s, {"dateRanges": [dr], "dimensions": [{"name": "eventName"}], "metrics": [{"name": "totalUsers"}, {"name": "eventCount"}], "dimensionFilter": lvf2}):
            kind, _, n = e.rpartition("_")
            if kind in ("lv_start", "lv_win") and n.isdigit():
                row = B["lv"].setdefault(n, {})
                row[kind[3:]], row[kind[3:] + "s"] = int(u), int(c)
        B.update(d1part(vfil, since, until))
        return B

    def d1part(vfil, since, until):   # Day-1 return + Google Ads split (was inside block; Guy, Dec 2: also one per 1.5.3+ version)
        B = {}
        # Guy, Nov 19: Day-1 return = new players (first day on these versions) who played again the very next day; complete days only
        c_end = min(until, today - dt.timedelta(days=2))
        if c_end >= since:
            cd = lambda a, b: [(a + dt.timedelta(days=i)).strftime("%Y%m%d") for i in range((b - a).days + 1)]
            base = {d: int(n) for (d, d2), (n,) in _run(s, {"dateRanges": [{"startDate": since.isoformat(), "endDate": c_end.isoformat()}], "dimensions": [{"name": "firstSessionDate"}, {"name": "date"}], "metrics": [{"name": "activeUsers"}],
                    "dimensionFilter": {"andGroup": {"expressions": [vfil, l1of(vfil), {"filter": {"fieldName": "firstSessionDate", "inListFilter": {"values": cd(since, c_end)}}}]}}, "limit": 10000}) if d == d2}   # Nov 27: + played level 1 that day
            back = {d: min(n, base[d]) for d, n in _back(s, list(base), vfil).items()}   # Guy, Nov 24: only players who started on these versions
            B["d1"] = [sum(back.get(d, 0) for d in base), sum(base.values()), since.isoformat(), c_end.isoformat()]
            # Guy, Nov 22: "Day-1 return by version" chart: the same players split by Google Ads (firstUserMedium cpc) vs everyone else
            B["d1src"] = {}
            for med, mf in (("ads", {"filter": {"fieldName": "firstUserMedium", "stringFilter": {"value": "cpc"}}}), ("other", {"notExpression": {"filter": {"fieldName": "firstUserMedium", "stringFilter": {"value": "cpc"}}}})):
                b2 = {d: int(n) for (d, d2), (n,) in _run(s, {"dateRanges": [{"startDate": since.isoformat(), "endDate": c_end.isoformat()}], "dimensions": [{"name": "firstSessionDate"}, {"name": "date"}], "metrics": [{"name": "activeUsers"}],
                      "dimensionFilter": {"andGroup": {"expressions": [vfil, mf, l1of(vfil), {"filter": {"fieldName": "firstSessionDate", "inListFilter": {"values": cd(since, c_end)}}}]}}, "limit": 10000}) if d == d2}
                k2 = {d: min(n, b2[d]) for d, n in _back(s, list(b2), {"andGroup": {"expressions": [vfil, mf]}}).items()}
                B["d1src"][med] = [sum(k2.get(d, 0) for d in b2), sum(b2.values())]
        return B
    from concurrent.futures import ThreadPoolExecutor
    J, R = {}, {}   # every version group, asked side by side
    vf = [v for v in vers if VF <= _ver(v) <= VF_TO]
    if vf:
        since = min(rel(v) for v in vf)
        J["vf"] = (vf, since, today, ".".join(map(str, VF)) + " to " + ".".join(map(str, VF_TO)))
        pv = [v for v in vers if _ver(v) < VF]
        n = (today - since).days + 1
        p0, p1 = max(since - dt.timedelta(days=n), START), since - dt.timedelta(days=1)
        if pv and p1 >= p0:
            J["pre"] = (pv, p0, p1, "Before " + ".".join(map(str, VF)))
    for X, H, L in VX:
        xv = [v for v in vers if X <= _ver(v) <= (H or (999,))]
        if xv:
            k = "v" + "_".join(map(str, X))
            J[k] = (xv, min(rel(v) for v in xv), today, L or ".".join(map(str, X)) + "+")
            R[k] = [".".join(map(str, X)), ".".join(map(str, H)) if H else None]
    def quiet(vs, a, b, extra=None):   # one row of the Quiet start card: new players' first day (today so far included), and the next day (complete days only)
        ds = [(a + dt.timedelta(days=i)).strftime("%Y%m%d") for i in range((b - a).days + 1)]
        if not vs or not ds:
            return {"n": 0}
        fil = {"andGroup": {"expressions": [newer, {"filter": {"fieldName": "appVersion", "inListFilter": {"values": vs}}}] + ([extra] if extra else [])}}   # Guy, Dec 3: extra = 1.6.0 A/B group
        E = ["lv_win_1", "lv_win_2", "lv_win_3", "lv_win_7"]
        ask = lambda dims, m, *x: _run(s, {"dateRanges": [{"startDate": a.isoformat(), "endDate": b.isoformat()}], "dimensions": [{"name": d} for d in dims], "metrics": [{"name": m}], "limit": 10000,
                     "dimensionFilter": {"andGroup": {"expressions": [fil, {"filter": {"fieldName": "firstSessionDate", "inListFilter": {"values": ds}}}, *x]}}})
        r = ask(["firstSessionDate", "date", "eventName"], "totalUsers", {"filter": {"fieldName": "eventName", "inListFilter": {"values": E}}})
        # Nov 27 (Guy: "how come only 50% passed level one?"): new players = played level 1 on their first day (L1); 2 of the 6 "1.5.0+" players were
        # reinstalls that opened on level 6. Won level 2 / 3 / 7 the same day go through a funnel (step 1 = L1 that day), so a reinstall's wins never count.
        base = {d: int(n) for (d, d2), (n,) in ask(["firstSessionDate", "date"], "activeUsers", l1of(fil)) if d == d2}
        m10 = GE(10)
        D0 = lambda d: dt.datetime.strptime(d, "%Y%m%d").date()
        on = lambda f, v: {"filter": {"fieldName": f, "stringFilter": {"value": v}}}
        h10 = [d for d in base if base[d]]   # Guy, Dec 17 ("Fix it"): the plain max-level count skipped days the funnel finds (1.4.0 to 1.5.0 showed 8, funnel 10; 1.7.5+ 7 vs 9). Every day with new players gets the funnel; days 3+ back are saved answers
        L10 = lambda: sum(_fun(s, h10, fil, lambda d: ({"andGroup": {"expressions": [m10, on("date", d)]}}, D0(d))).values())
        nx = [d for d in base if d <= (today - dt.timedelta(days=2)).strftime("%Y%m%d")]
        bk = _back(s, nx, fil)
        hit = lambda e: sorted({d for (d, d2, x), (n,) in r if d == d2 and x == e and n and base.get(d)})   # days where the plain count is above 0
        WPD = lambda: {e[7:]: _fun(s, hit(e), fil, lambda d, e=e: ({"andGroup": {"expressions": [on("eventName", e), on("date", d)]}}, D0(d))) for e in E}   # Guy, Dec 18 ("over a hundred percent win rate on level one. That's impossible": 88 of 78): level 1 goes through the same funnel as 2/3/7
        WPD(); L10()   # first pass sets the most step-1 players seen per day; the second re-asks any funnel that came back short (answers kept this run)
        wpd, l10 = WPD(), L10()
        won = {k: sum(v.values()) for k, v in wpd.items()}
        # Guy, Dec 30 ("Show them separately"): new players who opened level 1 but never made a pour that day, shown under Won level 1; the win rate itself is unchanged.
        # lv1_move = a pour in level 1 (sent from 1.3.20 on; older rows stay without the count). Same funnel as the wins; the A/B sub-rows skip it (saves Google calls)
        np = None
        if all(_ver(v) >= (1, 3, 20) for v in vs) and (extra is None or extra is ABANY):
            pd_ = sorted(d for d in base if base[d])
            po = _fun(s, pd_, fil, lambda d: ({"andGroup": {"expressions": [on("eventName", "lv1_move"), on("date", d)]}}, D0(d)))
            np = never_poured(base, po, wpd["1"])
        if b >= today:   # Dec 5: per-day detail in the log (data check said 1.6.0+ won level 2 was 18, the report 25-27)
            print(f"QUIET REPORT {min(vs, key=_ver)}+{' (group)' if extra else ''}: new players by day {base}; won by day {wpd}", flush=True)
        return {"n": sum(base.values()), "l10": l10, "w": won, "np": np,
                "back": [sum(min(bk[d], base[d]) for d in nx), sum(base[d] for d in nx)], "a": a.isoformat(), "b": b.isoformat()}

    def quiet24(vs):   # Nov 24 from 10:13 AM: the players whose first open was in those hours (funnel step 1), then what they did
        on = lambda f, v: {"filter": {"fieldName": f, "stringFilter": {"value": v}}}
        st = {"andGroup": {"expressions": [on("eventName", "first_open"), on("date", "20261124"), {"filter": {"fieldName": "dateHour", "inListFilter": {"values": [f"20261124{h:02d}" for h in range(11, 24)]}}},
                                           {"filter": {"fieldName": "appVersion", "inListFilter": {"values": vs}}}, NO_CT]}}
        lv1 = {"andGroup": {"expressions": [L1, on("date", "20261124"), NO_CT]}}   # Nov 27: and played level 1 that day (reinstalls with their progress back are not new)

        def two(step2, end="2026-11-24"):
            r = _fun1(s, [st, lv1, step2], "2026-11-24", end)
            return r[1], r[2]
        W = {k: two({"andGroup": {"expressions": [on("eventName", "lv_win_" + k), on("date", "20261124")]}}) for k in ("1", "2", "3", "7")}
        n = W["1"][0]
        l10 = two({"andGroup": {"expressions": [GE(10), on("date", "20261124")]}})[1]
        bk = [two(on("date", "20261125"), "2026-11-25")[1], n] if today >= dt.date(2026, 11, 26) else [0, 0]
        return {"n": n, "l10": l10, "w": {k: v[1] for k, v in W.items()}, "back": bk}

    def quiet_after(vs):
        A, B1 = quiet24([v for v in vs if _ver(v) <= (1, 3, 23)]), quiet(vs, QS_FROM, today)
        if not B1.get("n"):
            return A
        return {"n": A["n"] + B1["n"], "l10": A["l10"] + B1["l10"], "w": {k: A["w"][k] + B1["w"][k] for k in A["w"]}, "back": [A["back"][i] + B1["back"][i] for i in (0, 1)]}
    with ThreadPoolExecutor(12) as ex:
        Q = {"older": ex.submit(quiet, [v for v in vers if (1, 3, 11) <= _ver(v) <= (1, 3, 17)], *QS_OLDER),
             "before": ex.submit(quiet, [v for v in vers if (1, 3, 20) <= _ver(v) < (1, 4, 0)], *QS_BEFORE),
             "after": ex.submit(quiet_after, [v for v in vers if (1, 3, 20) <= _ver(v) < (1, 4, 0)]),
             "after140": ex.submit(quiet, [v for v in vers if (1, 4, 0) <= _ver(v) <= (1, 5, 0)], QS_FROM, today),   # Guy, Nov 28: 1.5.0 joins 1.4.0 to 1.4.2 ("1.4.0 to 1.5.0")
             "after151": ex.submit(quiet, [v for v in vers if (1, 5, 1) <= _ver(v) <= (1, 5, 2)], QS_FROM, today),   # Guy, Nov 29: "Group 1.5.1/2"
             "after153": ex.submit(quiet, [v for v in vers if (1, 5, 3) <= _ver(v) < (1, 6, 0)], QS_FROM, today),   # Guy, Dec 3: 1.6.0+ not inside 1.5.3+
             "after160": ex.submit(quiet, [v for v in vers if (1, 6, 0) <= _ver(v) <= (1, 6, 4)], QS_FROM, today, ABANY),   # Guy, Dec 4: no-group players out   # Guy, Dec 5: 1.6.0 to 1.6.4
             "after165": ex.submit(quiet, [v for v in vers if (1, 6, 5) <= _ver(v) <= (1, 6, 7)], QS_FROM, today),   # Guy, Dec 8: 1.6.5 to 1.6.7
             "after168": ex.submit(quiet, [v for v in vers if (1, 6, 8) <= _ver(v) <= (1, 7, 0)], QS_FROM, today),
             "after171": ex.submit(quiet, [v for v in vers if (1, 7, 1) <= _ver(v) <= (1, 7, 4)], QS_FROM, today),   # Guy, Dec 17: 1.7.1 closed at 1.7.4
             "after175": ex.submit(quiet, [v for v in vers if (1, 7, 5) <= _ver(v) < (1, 8, 0)], QS_FROM, today),   # Dec 18: 1.7.5 closed at 1.7.9
             "after180": ex.submit(quiet, [v for v in vers if (1, 8, 0) <= _ver(v) <= (1, 8, 7)], QS_FROM, today),   # Dec 24: 1.8.0 closed at 1.8.7
             "after188": ex.submit(quiet, [v for v in vers if (1, 8, 8) <= _ver(v) <= (1, 8, 9)], QS_FROM, today),   # Dec 26: 1.8.8 closed at 1.8.9
             "after1810": ex.submit(quiet, [v for v in vers if (1, 8, 10) <= _ver(v) <= (1, 8, 13)], QS_FROM, today),
             "after1814": ex.submit(quiet, [v for v in vers if (1, 8, 14) <= _ver(v) <= (1, 8, 16)], QS_FROM, today),
             "after1817": ex.submit(quiet, [v for v in vers if _ver(v) >= (1, 8, 17)], QS_FROM, today),   # Guy, Dec 30 ("Use 1.8.17+"); 1.8.14 closed at 1.8.16
                   # Guy, Dec 29 ("Add 1.8.14+ group"); 1.8.10 closed at 1.8.13
                 # Guy, Dec 26 ("cap it at 1.8.9 and make a new section for 1.8.10+"): its own card
               # Guy, Dec 24 ("Update this chart to be 1.8.8+. Same with retention and other similar charts")
               # Guy, Dec 11: 1.6.8 closed at 1.7.0, 1.7.1+ row (1.7.1 = new first levels)   # Guy, Dec 8: "add a 1.6.8+ section"   # Guy, Dec 5: "Add a 1.6.5+ line below it"
             **{"after160" + g: ex.submit(quiet, [v for v in vers if (1, 6, 0) <= _ver(v) <= (1, 6, 4)], QS_FROM, today, AB(g)) for g in "AB"},
             **({"after165" + g: ex.submit(quiet, [v for v in vers if (1, 6, 5) <= _ver(v) <= (1, 6, 7)], QS_FROM, today, DAB_(g)) for g in "AB"} if any(_ver(v) >= (1, 6, 5) for v in vers) else {}),
             **({"after168" + g: ex.submit(quiet, [v for v in vers if (1, 6, 8) <= _ver(v) <= (1, 7, 0)], QS_FROM, today, DAB_(g)) for g in "ABC"} if any(_ver(v) >= (1, 6, 8) for v in vers) else {})}   # Guy, Dec 7: 1.6.5+ split into difficulty groups (A Classic / B Tougher)   # Guy, Dec 3: "For 1.6.0 sections in tables and charts split out a/b groups"   # Guy, Dec 3: "add 1.6.0+"   # Guy, Nov 29: "Give 1.5.3 its own row"   # Guy, Nov 28: "add 1.5.1 and 1.5.2+" (0 until on the App Store)
        # Guy, Dec 3: per-version Day-1 rows under 1.5.3+ removed, so no per-version Day-1 pulls
        F = {k: ex.submit(block, *v, ABANY if k == "v1_6_0" else None) for k, v in J.items()}   # Guy, Dec 4: 1.6.0+ chart rows = Group A + Group B
        if "v1_6_0" in J:   # Guy, Dec 3: Day-1 chart, 1.6.0+ split into A/B groups (user property open_ab, registered in GA4 Dec 3)
            _v6, _s6 = J["v1_6_0"][0], J["v1_6_0"][1]
            _f6 = {"andGroup": {"expressions": [newer, {"filter": {"fieldName": "appVersion", "inListFilter": {"values": _v6}}}]}}
            DAB = {g: ex.submit(d1part, {"andGroup": {"expressions": [_f6, AB(g)]}}, _s6, today) for g in "AB"}
        else:
            DAB = {}
        DABX = {}   # Guy, Dec 7: Day-1 chart, 1.6.5+ split into difficulty groups (diff_ab), same as 1.6.0's A/B rows; Dec 8: 1.6.5 to 1.6.7 and 1.6.8+ each
        for _xk in ("v1_6_5", "v1_6_8"):
            if _xk in J:
                _f65 = {"andGroup": {"expressions": [newer, {"filter": {"fieldName": "appVersion", "inListFilter": {"values": J[_xk][0]}}}]}}
                DABX[_xk] = {g: ex.submit(d1part, {"andGroup": {"expressions": [_f65, DAB_(g)]}}, J[_xk][1], today) for g in ("ABC" if _xk == "v1_6_8" else "AB")}   # Guy, Dec 8: "1.6.8+ (includes 1.6.9) has a group C"
        DAB65 = DABX.get("v1_6_5") or {}
        TL = {"all": ex.submit(tiles, vers, True)}
        TL.update({k: ex.submit(tiles, v[0], False, START if k == "pre" else v[1], v[2]) for k, v in J.items()})
        for _xk in ("v1_6_5", "v1_6_8"):   # Guy, Dec 5: "show the a/b group split on anything 1.6.x" (cards + pop-ups, both pages); difficulty test = 1.6.5 to 1.6.7 and 1.6.8+ cards
            if _xk in J:
                TL.update({_xk + g: ex.submit(tiles, J[_xk][0], False, J[_xk][1], J[_xk][2], DAB_(g)) for g in ("ABC" if _xk == "v1_6_8" else "AB")})   # Guy, Dec 8: group C (SAJ) on 1.6.8+   # Guy, Dec 5: "split by difficulty group"
        # Guy, Dec 31 (Game stats pop-ups: players per day, split into returning and first day, for every version group): one question per group, same filters as its cards
        def vday(vs, since):
            o = {}
            a = max(since, min(x for _, x, _ in PER))
            for (d, d0), (n,) in _run(s, {"dateRanges": [{"startDate": a.isoformat(), "endDate": today.isoformat()}], "dimensions": [{"name": "date"}, {"name": "firstSessionDate"}], "metrics": [{"name": "activeUsers"}],
                                          "dimensionFilter": AND(newer, INN("appVersion", vs)), "limit": 100000}):
                x = o.setdefault(f"{d[:4]}-{d[4:6]}-{d[6:]}", [0, 0]); x[0] += int(n); x[1] += int(n) if d == d0 else 0
            return o
        VD = {k: ex.submit(vday, v[0], START if k == "pre" else v[1]) for k, v in J.items()}
    out["vdaily"] = {}
    for k, f in VD.items():
        try:
            out["vdaily"][k] = f.result()
        except Exception as x:   # the pop-ups just show no daily bars for that group
            print(f"PLAYERS PER DAY {k} SKIPPED: {str(x)[:120]}", flush=True)
    out["quiet"] = {k: f.result() for k, f in Q.items()}
    out["d1ab"] = {g: f.result() for g, f in DAB.items()}
    out["d1dab"] = {g: f.result() for g, f in DAB65.items()}
    out["d1dab168"] = {g: f.result() for g, f in (DABX.get("v1_6_8") or {}).items()}   # Guy, Dec 8: 1.6.8+ Day-1 by difficulty group
    for k in ("vf", "pre"):
        if k in F:
            out[k] = F[k].result()
    out["vx"] = {k: {**F[k].result(), "range": R[k]} for k in R}
    out["vxwait"] = [L or ".".join(map(str, X)) + "+" for X, H, L in VX if X <= live and "v" + "_".join(map(str, X)) not in R]   # Guy, Nov 28: 1.5.1 row shows before its first player
    out["vxnext"] = [L or ".".join(map(str, X)) + "+" for X, H, L in VX if X > live]   # Guy, Nov 24: groups not on the App Store yet (1.4.0+)
    out["tiles"] = {}
    for k, f in TL.items():
        try:
            out["tiles"][k] = f.result()
        except Exception as x:   # Dec 5: the 1.6.0+ difficulty-group cards (v1_6_0A / v1_6_0B) can never break the report; the cards just show no split
            if k not in ("v1_6_5A", "v1_6_5B", "v1_6_8A", "v1_6_8B", "v1_6_8C"):
                raise
            print(f"GROUP TILES {k} SKIPPED: {str(x)[:120]}", flush=True)
    # active players on every app version (the game events above only come from 1.3.1+)
    spanx = lambda a: {"startDate": a, "endDate": today.isoformat()}
    total = lambda a: int(next(iter(_run(s, {"dateRanges": [spanx(a)], "metrics": [{"name": "activeUsers"}]})), ([], [0]))[1][0])
    out["all"] = {"today": total(today.isoformat()), "week": total((today - dt.timedelta(days=6)).isoformat()), "m30": total((today - dt.timedelta(days=29)).isoformat()), "ever": total("2026-01-01"),
                  "daily": {f"{d[:4]}-{d[4:6]}-{d[6:]}": int(n) for (d,), (n,) in _run(s, {"dateRanges": [dall], "dimensions": [{"name": "date"}], "metrics": [{"name": "activeUsers"}]})}}
    out["calls"] = CALLS[0]
    out["reused"] = HITS[0]   # Dec 18: 0 = the test-device filter changed, so every saved answer was asked again once
    print(f"GA4 asked {CALLS[0]}, reused {HITS[0]} saved answers ({REUSED[0]} of them not final yet, nothing new on their versions)")
    if SHADOW:
        print(f"GA4 SHADOW: {SHADOWED[0]} reusable answers asked again, {len(SHADOWED[1])} different"); [print("GA4 SHADOW DIFF " + x) for x in SHADOWED[1][:40]]
    print(ga4quota.line("game stats"))
    if TALLY:
        print("GA4 TALLY", sorted(TALLY.items(), key=lambda x: -x[1]))
    try:   # keep only what this refresh used (old versions' questions drop out by themselves)
        json.dump(_KEEP_NEW, open(FCACHE, "w"), sort_keys=True)
        json.dump({k: _DESC.get(k) for k in _KEEP_NEW}, open(FCACHE.replace(".json", "-keys.json"), "w"), sort_keys=True, indent=0)   # Dec 5 diagnostic (see _short)
    except Exception:
        pass
    return {"GA4 Game Lite": (pd.DataFrame([{"json": json.dumps(out)}]), None)}
