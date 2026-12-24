"""Guy, Dec 5 ("How often could social report refresh ... without an issue?" / "Yes"): measure Google Analytics token use.
Every GA4 question asks Google to return its quota with the answer (returnPropertyQuota). This adds up the tokens each step used
and keeps the latest "left this hour / left today" figures, then prints one line per step. Questions and answers are unchanged."""
import requests
import os, random, threading, time

from .test_devices import fit

_LOCK = threading.Lock()
# Dec 24 (Guy: "There's no way it takes 90 minutes ... Stop guessing"): where the pull's time goes, in thread-seconds. Build log only.
TIME = {"raw": 0.0, "raw_n": 0, "http": 0.0, "http_n": 0, "gate": 0.0, "wait": 0.0, "t0": time.time(), "last": time.time()}
def _t(k, sec, n=None):
    with _LOCK:
        TIME[k] += sec
        if n: TIME[n] += 1
        if os.environ.get("GA4_TALLY") and time.time() - TIME["last"] > 60:
            TIME["last"] = time.time(); print("GA4 TIME " + tline(), flush=True)
def tline():
    T = TIME
    return (f"{time.time() - T['t0']:.0f}s in: saved raw events {T['raw']:.0f}s for {T['raw_n']} answers; Google {T['http']:.0f}s for {T['http_n']} calls; "
            f"waiting for a free slot {T['gate']:.0f}s; waiting after busy answers {T['wait']:.0f}s")
USED = {"tokens": 0, "asked": 0, "hour_left": None, "day_left": None, "proj_hour_left": None, "day_start": None}


def _note(q):
    if not q:
        return
    with _LOCK:
        USED["tokens"] += (q.get("tokensPerProjectPerHour") or q.get("tokensPerDay") or {}).get("consumed", 0) or 0
        for k, f in (("hour_left", "tokensPerHour"), ("day_left", "tokensPerDay"), ("proj_hour_left", "tokensPerProjectPerHour")):
            v = (q.get(f) or {}).get("remaining")
            if v is not None:
                USED[k] = v if USED[k] is None else min(USED[k], v)   # several at once: keep the lowest
                if k == "day_left" and USED["day_start"] is None:
                    USED["day_start"] = v + ((q.get(f) or {}).get("consumed") or 0)


# Dec 8: GA4 refuses when more than 10 questions are open at once on the property ("Exhausted concurrent requests quota"), counting
# everyone: this report, the data check, the hourly watch and other Mac tools. A refusal used to fail the whole Game stats pull, which
# retried from scratch (5-12 min each) and after 3 tries showed old numbers ("Google Analytics didn't answer", 4 of 30 runs Dec 8).
# Now: at most 5 open at once from this process, and a busy refusal (or a 500/503 hiccup) waits and asks the same question again.
# A spent hourly/daily token quota is not retried (waiting minutes would not help).
_GATE = threading.BoundedSemaphore(5)
_WAITS = [2, 4, 8, 15, 25, 40]   # ~95 s in all before giving up on one question


def _again(r):
    if r.status_code in (500, 502, 503, 504):
        return True
    if r.status_code == 429:
        try:
            m = r.text
        except Exception:
            m = ""
        return "concurrent" in m.lower() or "<html" in m[:200].lower()   # Dec 9: Google's "Sorry..." busy page (HTML, not a JSON quota answer) is a short traffic block: ask again
    return False


def post(s, url, json=None, _raw=True, **k):
    """Same as s.post(url, json=...) for a GA4 Data API call, plus the token count."""
    if isinstance(json, dict):   # Dec 7: every question passes test_devices.fit (GA4 field limit: report 9, funnel 10)
        # Guy, Dec 12 2026 ("Make it all Eastern time. Even historical."): days GA4 counted on its old UTC-4 clock (Nov 19 - Dec 12) are
        # answered from Google's raw event export in Eastern days (raw_eastern.py); every other day is asked of GA4 as before.
        # Dec 13: raw gets the question before fit(): it has no field limit, so it keeps the full test-device filter (fit's lighter one drops 3 real devices)
        if _raw:
            from . import raw_eastern
            _t0 = time.time()
            ra = raw_eastern.answer(url, json, lambda b, u=None: post(s, u or url, json=b, _raw=False, **k))   # the rest of a batch / GA4 pieces: not asked of raw again
            if ra is not None:
                _t("raw", time.time() - _t0, "raw_n")
                return ra
            _t("raw", time.time() - _t0)
        if "requests" in json:
            json = {**json, "requests": [{**fit(b), "returnPropertyQuota": True} for b in json["requests"]]}
        else:
            json = {**fit(json), "returnPropertyQuota": True}
    _g0 = time.time()
    with _GATE:   # Dec 8 (Guy: "Fix it for good, it keeps happening"): one gate for every GA4 question in this process (game stats, retention, data check)
        _t("gate", time.time() - _g0)
        for wait in _WAITS + [None]:
            try:
                _h0 = time.time()
                try:
                    r = s.post(url, json=json, **k)
                finally:
                    _t("http", time.time() - _h0, "http_n")
            except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):   # Dec 9: one GA4 read timeout (60 s) stopped a whole pull; ask again like a busy answer
                if wait is None:
                    raise
                with _LOCK:
                    USED["retried"] = USED.get("retried", 0) + 1
                time.sleep(wait + random.random() * 2)
                continue
            if not _again(r) or wait is None:
                break
            with _LOCK:
                USED["retried"] = USED.get("retried", 0) + 1
            _t("wait", wait)
            time.sleep(wait + random.random() * 2)   # wait for the busy moment to pass, then ask the SAME question again
    try:
        if r.ok:
            j = r.json()
            with _LOCK:
                USED["asked"] += 1
            if "reports" in j:
                for b, rep in zip((json or {}).get("requests") or [], j.get("reports", [])):
                    _note(rep.get("propertyQuota")); _lag(b, rep.get("propertyQuota"))
            else:
                _note(j.get("propertyQuota")); _lag(json, j.get("propertyQuota"))
    except Exception:
        pass
    return r


# Guy, Dec 15 ("can you generate the report in a more efficient manner?"): daily tokens by how many days before today each GA4 question ends
# (0 = includes today). Build log only: shows how much moving finished days to the saved raw events would save.
LAG = {}
def _lag(b, q):
    try:
        import datetime as _dt
        ends = [d.get("endDate", "") for d in (b or {}).get("dateRanges") or []]
        e = max(ends) if ends else ""
        n = 0 if e in ("today", "") else 1 if e == "yesterday" else int(e[:-7]) if e.endswith("daysAgo") else (_dt.date.today() - _dt.date.fromisoformat(e)).days
        k = str(n) if n < 4 else "4+"
        t = ((q or {}).get("tokensPerDay") or {}).get("consumed", 0) or 0
        with _LOCK:
            x = LAG.setdefault(k, [0, 0]); x[0] += 1; x[1] += t
    except Exception:
        pass


def line(step):
    u = USED
    return (f"GA4 TOKENS {step}: used {u['tokens']} in {u['asked']} calls ({u.get('retried', 0)} asked again after a busy answer); left this hour: project {u['proj_hour_left']} of 14,000, "
            f"property {u['hour_left']} of 40,000; left today {u['day_left']} of 200,000; by end day [questions, day tokens]: {dict(sorted(LAG.items()))}" + "\nGA4 TIME " + tline())
