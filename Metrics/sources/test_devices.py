"""Test devices left out of every GA4 question (Guy, Dec 7 2026: "You used to filter out test devices ... Removing all of California
isn't an accurate approach. We're aiming at precision"). Replaces the Apple HQ-area California cities (Nov 30) and all of California (Nov 25).
Same rules as Beaker Lab tools/test_devices.py. A device = region + city + deviceModel + operatingSystemVersion. Left out:
  1. Connecticut (Guy's own phones).
  2. Apple internal phones: deviceModel begins "iPhone99," or iOS 27.1.
  3. Builds never released: appVersion 1.5.8.
  4. Reinstall-per-build devices: first_open on 2+ different app versions since Oct 20 AND never a level_start on level 2
     (App Review / test phones reinstall every build and stop in level 1; real players install once and update).
The device list is rebuilt once a day (Eastern) and saved in Metrics/test-devices.json.
NO_CT is one shared dict: load() fills it in place, so every module that holds it uses the same filter."""
import datetime as dt
import json
import os
from zoneinfo import ZoneInfo

PROP = "558070583"
SINCE = "2026-10-20"
NEVER_RELEASED = ["1.5.8"]
CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "test-devices.json")
D = ["region", "city", "deviceModel", "operatingSystemVersion"]


def _f(field, value, match="EXACT"):
    return {"filter": {"fieldName": field, "stringFilter": {"matchType": match, "value": value}}}


FIXED = [{"notExpression": _f("region", "Connecticut")},
         {"notExpression": _f("deviceModel", "iPhone99,", "BEGINS_WITH")},
         {"notExpression": _f("operatingSystemVersion", "27.1")}] + [{"notExpression": _f("appVersion", v)} for v in NEVER_RELEASED]
NO_CT = {"andGroup": {"expressions": list(FIXED)}}   # rules 1-3 until load() adds rule 4
DEVICES = []
# GA4 allows 9 fields in a plain report (funnels take 10). The 4-field device key adds one field to the old filter, so the 10 new-players-by-source
# questions went over. For a report that would go over, NO_CT_LITE says the same thing without "region": Connecticut becomes its own list of
# devices, every device is city + deviceModel + operatingSystemVersion. Dec 7 check: that drops 3 extra devices of 1,375 (city "(not set)", iPhone12,5 iOS 26.6.1).
LITE_FIXED = [{"notExpression": _f("deviceModel", "iPhone99,", "BEGINS_WITH")}, {"notExpression": _f("operatingSystemVersion", "27.1")}] + [{"notExpression": _f("appVersion", v)} for v in NEVER_RELEASED]
NO_CT_LITE = {"andGroup": {"expressions": list(LITE_FIXED)}}
CT_DEVICES = []


def _rep(s, ev, extra=None):
    body = {"dateRanges": [{"startDate": SINCE, "endDate": "yesterday"}], "dimensions": [{"name": d} for d in D + ["appVersion"]],
            "metrics": [{"name": "totalUsers"}], "dimensionFilter": {"andGroup": {"expressions": [_f("eventName", ev)] + (extra or [])}}, "limit": 100000}
    r = s.post(f"https://analyticsdata.googleapis.com/v1beta/properties/{PROP}:runReport", json=body, timeout=90)
    r.raise_for_status()
    return [tuple(v["value"] for v in x.get("dimensionValues", [])) for x in r.json().get("rows", [])]


def _ct(s):
    body = {"dateRanges": [{"startDate": SINCE, "endDate": "today"}], "dimensions": [{"name": d} for d in D[1:]], "metrics": [{"name": "totalUsers"}],
            "dimensionFilter": _f("region", "Connecticut"), "limit": 100000}
    r = s.post(f"https://analyticsdata.googleapis.com/v1beta/properties/{PROP}:runReport", json=body, timeout=90)
    r.raise_for_status()
    return sorted(tuple(v["value"] for v in x.get("dimensionValues", [])) for x in r.json().get("rows", []))


def _fields(x, out):
    if isinstance(x, dict):
        for k, v in x.items():
            if k == "fieldName":
                out.add(v)
            _fields(v, out)
    elif isinstance(x, list):
        for v in x:
            _fields(v, out)
    return out


def _swap(x, to):
    if x is NO_CT:
        return to
    if isinstance(x, dict):
        return {k: _swap(v, to) for k, v in x.items()}
    if isinstance(x, list):
        return [_swap(v, to) for v in x]
    return x


def _n(body):
    return len(_fields({k: v for k, v in body.items() if k != "dimensions"}, set()) | {d.get("name") for d in body.get("dimensions", [])})


def fit(body):
    """A question over GA4's field limit (9 in a report, 10 in a funnel) gets NO_CT_LITE in place of NO_CT (same devices, no "region");
    if still over, also without the never-released 1.5.8 rule (appVersion). Every other question keeps the exact 4-field device filter."""
    cap = 10 if "funnel" in body else 9
    if _n(body) <= cap:
        return body
    b = _swap(body, NO_CT_LITE)
    if _n(b) <= cap:
        return b
    return _swap(body, {"andGroup": {"expressions": [x for x in NO_CT_LITE["andGroup"]["expressions"] if "appVersion" not in json.dumps(x)]}})


def load(s):
    """Fill NO_CT with the day's device list (rule 4). One rebuild per Eastern day; the saved list is used if GA4 fails."""
    today = str(dt.datetime.now(ZoneInfo("America/New_York")).date())
    try:
        c = json.load(open(CACHE))
    except Exception:
        c = {}
    devs = [tuple(d) for d in c.get("devices", [])]
    ct = [tuple(d) for d in c.get("ct", [])]
    if c.get("day") != today or not ct:
        try:
            vers = {}
            for k in _rep(s, "first_open"):
                vers.setdefault(k[:4], set()).add(k[4])
            reached2 = {k[:4] for k in _rep(s, "level_start", [_f("customEvent:level", "2")])}
            devs = sorted(d for d, v in vers.items() if len(v) >= 2 and d not in reached2)
            ct = _ct(s)
            json.dump({"day": today, "rule": "first_open on 2+ versions since " + SINCE + ", never level_start 2", "devices": devs, "ct": ct}, open(CACHE, "w"), indent=1)
        except Exception as e:
            print(f"test devices: rebuild failed ({type(e).__name__}: {str(e)[:120]}), using the {len(devs)} saved")
    DEVICES[:] = devs
    ex = list(FIXED)
    if devs:
        ex.append({"notExpression": {"orGroup": {"expressions": [{"andGroup": {"expressions": [_f(d, v) for d, v in zip(D, x)]}} for x in devs]}}})
    NO_CT["andGroup"]["expressions"][:] = ex
    keys = sorted({d[1:] for d in devs} | set(ct))
    CT_DEVICES[:] = ct
    NO_CT_LITE["andGroup"]["expressions"][:] = list(LITE_FIXED) + ([{"notExpression": {"orGroup": {"expressions": [{"andGroup": {"expressions": [_f(d, v) for d, v in zip(D[1:], x)]}} for x in keys]}}}] if keys else [])
    return devs
