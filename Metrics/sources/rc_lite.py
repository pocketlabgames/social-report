"""RevenueCat new customers per day (first opens), for a same-day download estimate on the social report.
Key: Private Keys/revenuecat-key.txt (read-only v2 secret key; same as sources/revenuecat.py)."""
import datetime as dt
import json
import os
import time

import pandas as pd
import requests

PROJECT = "projba36f536"
API = "https://api.revenuecat.com"
ET = "America/New_York"


def _chart(key, name, start, today):
    url = f"{API}/v2/projects/{PROJECT}/charts/{name}"
    for attempt in range(4):
        r = requests.get(url, headers={"Authorization": "Bearer " + key}, timeout=60,
                         params={"start_date": start, "end_date": today.isoformat(), "resolution": "day"})
        if r.status_code == 429:
            time.sleep(int(r.headers.get("Retry-After", 5)))
            continue
        if not r.ok:
            raise RuntimeError(f"RevenueCat {name} {r.status_code}: {r.text[:200]}")
        return r.json()
    raise RuntimeError("RevenueCat rate limit")


def _ver(v):
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return ()


RELTIMES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "released-times.json")


def _release_times(keys_dir):
    """{version: App Store release time in ms}. Opens of a version before it went live are review/test devices.
    Apple's lookup gives the live version's exact release time; it is saved while live (released-times.json), so older
    versions keep theirs. Versions from before Dec 17 fall back to their release day (released-days.json), midnight ET."""
    try:
        out = {k: int(v) for k, v in json.load(open(RELTIMES)).items()}
    except Exception:
        out = {}
    try:
        for k, d in json.load(open(os.path.join(os.path.dirname(RELTIMES), "released-days.json"))).items():
            out.setdefault(k, int(pd.Timestamp(d, tz=ET).timestamp() * 1000))
    except Exception:
        pass
    try:
        r = requests.get("https://itunes.apple.com/lookup", params={"id": "6816478290", "country": "us", "t": int(time.time())}, timeout=20).json()["results"][0]
        v, t = r["version"], int(pd.Timestamp(r["currentVersionReleaseDate"]).timestamp() * 1000)
        saved = {}
        try:
            saved = json.load(open(RELTIMES))
        except Exception:
            pass
        if saved.get(v) != t:
            saved[v] = t
            json.dump(saved, open(RELTIMES, "w"), indent=1, sort_keys=True)
        out[v] = t
    except Exception:
        pass
    return out


# Guy, Dec 29 2026 ("are you sure we already have 61 players today?"): 15 of them were this Mac's iPhone simulators running 1.8.13 after it went
# live, so the version rule kept them. A simulator reports its own iOS build (xcrun simctl list runtimes), always from the US.
SIM_BUILDS = {"24A434", "24A94232", "24B91016", "24B91016s", "24B8117"}
SIM_AUTO = 5   # a build on this many first opens in 21 days, every one in the US, is a new simulator too (real iPhones: about 1 in 20 players is in the US)


def _build(c):
    return str(c.get("last_seen_platform_version") or "").split("Build ")[-1].rstrip(")")


def sim_builds(cs):
    seen = {}
    for c in cs:
        seen.setdefault(_build(c), []).append(c.get("last_seen_country"))
    try:   # Guy, Dec 29 ("close that gap too"): every simulator on this Mac, sent by tools/sim-builds.py before each refresh
        saved = set(json.load(open(os.path.join(os.path.dirname(RELTIMES), "sim-builds.json"))))
    except Exception:
        saved = set()
    return SIM_BUILDS | saved | {b for b, x in seen.items() if b and len(x) >= SIM_AUTO and set(x) == {"US"}}


def _customers(key, keys_dir, start):
    """({Eastern date: new customers}, {Eastern date: first opens on a build newer than the live App Store version})
    since start, from RevenueCat's customer list. Guy, Nov 22: the chart counts UTC days, so "today" began at 7 PM ET
    the evening before (58 at 3 AM); the list's first_seen_at gives Eastern days. Same totals as the chart in UTC."""
    try:
        from sources import ga4_game_lite as g
    except ImportError:
        import ga4_game_lite as g
    live = g._live(keys_dir)[0]
    rel = _release_times(keys_dir)   # Guy, Dec 17: an Apple reviewer opened 1.7.9 at 1:47 AM, 6 min before it went live, and counted as an install
    t0 = pd.Timestamp(start, tz=ET).timestamp() * 1000
    kept = []
    url, new, tests = f"{API}/v2/projects/{PROJECT}/customers?limit=1000", {}, {}
    for _ in range(50):
        r = requests.get(url, headers={"Authorization": "Bearer " + key}, timeout=60)
        if r.status_code == 429:
            time.sleep(int(r.headers.get("Retry-After", 5)))
            continue
        if not r.ok:
            raise RuntimeError(f"RevenueCat customers {r.status_code}: {r.text[:200]}")
        j = r.json()
        for c in j.get("items") or []:
            if c.get("first_seen_at", 0) >= t0:
                kept.append(c)
        nxt = j.get("next_page")
        if not nxt:
            sims = sim_builds(kept)
            for c in kept:
                d = pd.Timestamp(c["first_seen_at"], unit="ms", tz="UTC").tz_convert(ET).strftime("%Y-%m-%d")
                new[d] = new.get(d, 0) + 1
                v = c.get("last_seen_app_version")
                if _ver(v) > live or (v in rel and c["first_seen_at"] < rel[v]) or (c.get("last_seen_country") == "US" and _build(c) in sims):
                    tests[d] = tests.get(d, 0) + 1
            return new, tests
        url = nxt if nxt.startswith("http") else API + nxt
    raise RuntimeError("RevenueCat customers: too many pages")


def fetch(keys_dir, today):
    key = open(os.path.join(keys_dir, "revenuecat-key.txt")).read().strip()
    start = (today - dt.timedelta(days=21)).isoformat()
    # Guy, Nov 21: leave test installs out. A first open on a build newer than the App Store's live version can only be
    # TestFlight/Xcode (e.g. 12 on 1.3.19 on Nov 20, when 1.3.18 was live). Guy, Nov 22: Eastern days, not UTC.
    new, tests = _customers(key, keys_dir, start)
    rows = [{"date": d, "new": max(0, n - tests.get(d, 0))} for d, n in sorted(new.items())]
    out = {"RC New Lite": (pd.DataFrame(rows), ["date"]), "RC Test Lite": (pd.DataFrame([{"date": d, "test": n} for d, n in sorted(tests.items())]), ["date"])}
    # Guy, Nov 18: real App Store purchases per day (RevenueCat leaves out sandbox/TestFlight/App Review test buys)
    try:
        j = _chart(key, "revenue", start, today)
        names = [m["display_name"] for m in j.get("measures") or []]
        it = names.index("Transactions") if "Transactions" in names else 1
        tx = [{"date": pd.Timestamp(v["cohort"], unit="s").strftime("%Y-%m-%d"), "tx": v["value"]}
              for v in j.get("values") or [] if v.get("measure") == it and v.get("segment", 0) == 0]
        out["RC Purchases Lite"] = (pd.DataFrame(tx), ["date"])
    except Exception:
        pass
    return out
