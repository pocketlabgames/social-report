"""Test devices left out of every GA4 question (Guy, Dec 7 2026: "You used to filter out test devices ... Removing all of California
isn't an accurate approach. We're aiming at precision"). Replaces the Apple HQ-area California cities (Nov 30) and all of California (Nov 25).
Same rules as Beaker Lab tools/test_devices.py. A device = region + city + deviceModel + operatingSystemVersion. Left out:
  1. Guy's own devices (GUY_MODELS) in New Haven, Connecticut (Guy, Dec 18 2026; was the whole New Haven area, Dec 11); every other CT device
     counts. Every Mac test simulator (deviceModel "arm64"), anywhere.
  2. Apple internal phones: deviceModel begins "iPhone99," or iOS 27.1.
  3. Builds never released: appVersion 1.5.8.
  4. Reinstall-per-build devices: first_open on 2+ different app versions since Oct 20 AND never a level_start on level 2
     (App Review / test phones reinstall every build and stop in level 1; real players install once and update).
  5. Apple reviewers (Guy, Dec 9 2026: "exclude Apple's reviewers from the report"): a device in an Apple-area California city (APPLE_CITIES)
     that never reached level 2 or higher since Oct 20, even with one install. "Level 2 or higher", not "started level 2": a San Jose player on
     levels 9-12 came in with saved progress and has no level 2 start. Inferred from place + pattern, not confirmed by Apple.
  6. Versions newer than the one on the App Store now (App Review / TestFlight); read live, so a version comes back in by itself on release day.
The device list is rebuilt once a day (Eastern) and saved in Metrics/test-devices.json.
NO_CT is one shared dict: load() fills it in place, so every module that holds it uses the same filter."""
import datetime as dt
import json
import os
from zoneinfo import ZoneInfo

PROP = "558070583"
SINCE = "2026-10-20"
NEVER_RELEASED = ["1.5.8"]
SIM = "arm64"   # Mac test simulators
NH_AREA = ["New Haven"]   # Guy, Dec 18 2026: "Unhide the two iPads. I haven't played the game on my phone outside my home": only his own devices, only in New Haven
GUY_MODELS = [SIM, "iPad16,6", "iPad16,1", "iPhone18,2"]   # his Mac simulators, iPad Pro 13" M4, iPad mini A17 Pro, iPhone 17 Pro Max (any iOS)
APPLE_CITIES = ["Cupertino", "San Jose", "Santa Clara", "Saratoga", "Sunnyvale", "Mountain View", "Los Altos", "Los Altos Hills", "Campbell", "Los Gatos", "Boulder Creek"]
RULE = f"v5 Dec 18: CT = Guy's devices in New Haven only; 2+ versions since {SINCE} and no level_start 2; or Apple-area city and never level 2+"   # a new text rebuilds the saved list


def _vt(v):
    try:
        return tuple(int(x) for x in v.split("."))
    except ValueError:
        return ()


def _any(name, values):
    return {"filter": {"fieldName": name, "inListFilter": {"values": list(values)}}}


AREA = [_any("city", APPLE_CITIES), {"filter": {"fieldName": "region", "stringFilter": {"matchType": "EXACT", "value": "California"}}}]
LV2 = [_any("eventName", ["level_start", "level_end"]), {"notExpression": _any("customEvent:level", ["1", "(not set)", ""])}]
CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "test-devices.json")
D = ["region", "city", "deviceModel", "operatingSystemVersion"]


def _f(field, value, match="EXACT"):
    return {"filter": {"fieldName": field, "stringFilter": {"matchType": match, "value": value}}}


CT_MINE = {"andGroup": {"expressions": [_f("region", "Connecticut"), _any("city", NH_AREA), _any("deviceModel", GUY_MODELS)]}}
FIXED = [{"notExpression": CT_MINE},
         {"notExpression": _f("deviceModel", SIM)},
         {"notExpression": _f("deviceModel", "iPhone99,", "BEGINS_WITH")},
         {"notExpression": _f("operatingSystemVersion", "27.1")}] + [{"notExpression": _f("appVersion", v)} for v in NEVER_RELEASED]
NO_CT = {"andGroup": {"expressions": list(FIXED)}}   # rules 1-3 until load() adds rule 4
DEVICES = []
# GA4 allows 9 fields in a plain report (funnels take 10). The 4-field device key adds one field to the old filter, so the 10 new-players-by-source
# questions went over. For a report that would go over, NO_CT_LITE says the same thing without "region": the New Haven area becomes its own list of
# devices, every device is city + deviceModel + operatingSystemVersion. Dec 7 check: that drops 3 extra devices of 1,375 (city "(not set)", iPhone12,5 iOS 26.6.1).
LITE_FIXED = [{"notExpression": _f("deviceModel", SIM)}, {"notExpression": _f("deviceModel", "iPhone99,", "BEGINS_WITH")}, {"notExpression": _f("operatingSystemVersion", "27.1")}] + [{"notExpression": _f("appVersion", v)} for v in NEVER_RELEASED]
NO_CT_LITE = {"andGroup": {"expressions": list(LITE_FIXED)}}
CT_DEVICES = []


def _rep(s, ev, extra=None):
    body = {"dateRanges": [{"startDate": SINCE, "endDate": "yesterday"}], "dimensions": [{"name": d} for d in D + ["appVersion"]],
            "metrics": [{"name": "totalUsers"}], "dimensionFilter": {"andGroup": {"expressions": [_f("eventName", ev)] + (extra or [])}}, "limit": 100000}
    r = s.post(f"https://analyticsdata.googleapis.com/v1beta/properties/{PROP}:runReport", json=body, timeout=90)
    r.raise_for_status()
    return [tuple(v["value"] for v in x.get("dimensionValues", [])) for x in r.json().get("rows", [])]


def _vals(s, dims, ex, end="yesterday"):
    body = {"dateRanges": [{"startDate": SINCE, "endDate": end}], "dimensions": [{"name": d} for d in dims], "metrics": [{"name": "eventCount"}], "limit": 100000}
    if ex:
        body["dimensionFilter"] = {"andGroup": {"expressions": ex}}
    r = s.post(f"https://analyticsdata.googleapis.com/v1beta/properties/{PROP}:runReport", json=body, timeout=90)
    r.raise_for_status()
    return {tuple(v["value"] for v in x.get("dimensionValues", [])) for x in r.json().get("rows", [])}


UNRELEASED = []


def _unreleased(s, live):
    """Versions GA4 has seen that are newer than the App Store's (rule 6). live = version tuple, () = unknown: nothing is dropped."""
    try:
        return sorted(v for (v,) in _vals(s, ["appVersion"], [], "today") if _vt(v) > tuple(live)) if live else []
    except Exception as e:
        print(f"test devices: unreleased versions not read ({type(e).__name__})")
        return list(UNRELEASED)


def _ct(s):
    body = {"dateRanges": [{"startDate": "2026-10-01", "endDate": "today"}], "dimensions": [{"name": d} for d in D[1:]], "metrics": [{"name": "totalUsers"}],
            "dimensionFilter": CT_MINE, "limit": 100000}
    r = s.post(f"https://analyticsdata.googleapis.com/v1beta/properties/{PROP}:runReport", json=body, timeout=90)
    r.raise_for_status()
    return sorted(tuple(v["value"] for v in x.get("dimensionValues", [])) for x in r.json().get("rows", []))


# ---- GA4 field limit (Guy, Dec 7 2026: "Please figure out the Google field limit. This issue comes up often and causes delays") ----
# GA4 counts every distinct field a question names (its dimensions + every fieldName in its filters). Tested Dec 7: a report with 10 fields
# fails ("Requests are limited to 9 dimensions"), a funnel with 10 works. So: report 9, funnel 10. Every question goes through fit() in
# ga4quota.post. A question over the limit swaps in equal filters that use fewer fields, in this order, until it fits:
#   1. registered pairs, e.g. L1 -> L1X (the same level-1 players without customEvent:level; 148 = 148 checked Dec 5)
#   2. NO_CT -> NO_CT_LITE (no "region" field; also drops 3 real devices of 1,375, so only when 1 is not enough)
#   3. both, then NO_CT_LITE without the 1.5.8 rule (appVersion)
# A question still over the limit is listed in OVER (printed as "GA4 FIELD LIMIT") and sent as is, so GA4's own error names it.
CAP = {"report": 9, "funnel": 10}
EQUIV = []   # (full filter, smaller equal filter); modules register theirs with equal()
OVER = []


def equal(full, small):
    EQUIV.append((full, small))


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


def _fun_form(x):   # the same filter as a funnel filter ("filter" is "funnelFieldFilter" there)
    if isinstance(x, dict):
        return {("funnelFieldFilter" if k == "filter" else k): _fun_form(v) for k, v in x.items()}
    return [_fun_form(v) for v in x] if isinstance(x, list) else x


def _n(body):
    return len(_fields({k: v for k, v in body.items() if k not in ("dimensions", "metrics", "metricFilter")}, set()) | {d.get("name") for d in body.get("dimensions", [])})


def _swap(x, pairs):
    for a, b in pairs:
        if x == a:
            return b
    if isinstance(x, dict):
        return {k: _swap(v, pairs) for k, v in x.items()}
    if isinstance(x, list):
        return [_swap(v, pairs) for v in x]
    return x


def fit(body):
    """The question with as few fields as it needs to stay under GA4's limit; unchanged if it already fits."""
    cap = CAP["funnel" if "funnel" in body else "report"]
    if _n(body) <= cap:
        return body
    lite_no15 = {"andGroup": {"expressions": [x for x in NO_CT_LITE["andGroup"]["expressions"] if "appVersion" not in json.dumps(x)]}}
    tries = [list(EQUIV), [(NO_CT, NO_CT_LITE)], [(NO_CT, NO_CT_LITE)] + EQUIV, [(NO_CT, lite_no15)] + EQUIV]   # Dec 7: exact swaps (L1 -> L1X) first; NO_CT_LITE also drops 3 real devices (473 vs 471 new players)
    for t in tries:
        out = _swap(body, [p for a, b in t for p in ((a, b), (_fun_form(a), _fun_form(b)))])
        if _n(out) <= cap:
            return out
    OVER.append(sorted(_fields({k: v for k, v in out.items() if k not in ("dimensions", "metrics", "metricFilter")}, set()) | {d.get("name") for d in out.get("dimensions", [])}))
    print(f"GA4 FIELD LIMIT: still {_n(out)} fields after every swap (cap {cap}): {OVER[-1]}")
    return out


def load(s, live=()):
    """Fill NO_CT with the day's device list (rules 4 and 5) and the versions not released yet (rule 6; live = the App Store's version). One rebuild per Eastern day; the saved list is used if GA4 fails."""
    today = str(dt.datetime.now(ZoneInfo("America/New_York")).date())
    try:
        c = json.load(open(CACHE))
    except Exception:
        c = {}
    devs = [tuple(d) for d in c.get("devices", [])]
    ct = [tuple(d) for d in c.get("ct", [])]
    if c.get("day") != today or c.get("rule") != RULE or not ct:
        try:
            vers = {}
            for k in _rep(s, "first_open"):
                vers.setdefault(k[:4], set()).add(k[4])
            reached2 = {k[:4] for k in _rep(s, "level_start", [_f("customEvent:level", "2")])}
            apple = _vals(s, D, AREA) - _vals(s, D, AREA + LV2)   # rule 5
            devs = sorted({d for d, v in vers.items() if len(v) >= 2 and d not in reached2} | apple)
            ct = _ct(s)
            json.dump({"day": today, "rule": RULE, "devices": devs, "ct": ct}, open(CACHE, "w"), indent=1)
        except Exception as e:
            print(f"test devices: rebuild failed ({type(e).__name__}: {str(e)[:120]}), using the {len(devs)} saved")
    DEVICES[:] = devs
    UNRELEASED[:] = _unreleased(s, live)
    new = [{"notExpression": _f("appVersion", v)} for v in UNRELEASED]
    ex = list(FIXED) + new
    if devs:
        ex.append({"notExpression": {"orGroup": {"expressions": [{"andGroup": {"expressions": [_f(d, v) for d, v in zip(D, x)]}} for x in devs]}}})
    NO_CT["andGroup"]["expressions"][:] = ex
    # Dec 24 (Guy: "Stop guessing"): every saved GA4 answer was asked again 3-4 times a day and the stored fingerprints could not show why.
    # This line names each part of the filter that sits in every question, so the build log shows which part changed. Build log only.
    import hashlib as _h
    print(f"TEST DEVICE FILTER: day {today}; {len(devs)} devices #{_h.sha1(json.dumps(devs).encode()).hexdigest()[:8]}; ct {len(ct)} #{_h.sha1(json.dumps(ct).encode()).hexdigest()[:8]}; "
          f"not released yet {UNRELEASED}; store version {'.'.join(map(str, live)) or 'unknown'}; whole filter #{_h.sha1(json.dumps(ex, sort_keys=True).encode()).hexdigest()[:8]}", flush=True)
    keys = sorted({d[1:] for d in devs} | set(ct))
    CT_DEVICES[:] = ct
    NO_CT_LITE["andGroup"]["expressions"][:] = list(LITE_FIXED) + new + ([{"notExpression": {"orGroup": {"expressions": [{"andGroup": {"expressions": [_f(d, v) for d, v in zip(D[1:], x)]}} for x in keys]}}}] if keys else [])
    return devs
