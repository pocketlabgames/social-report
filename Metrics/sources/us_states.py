"""Guy, Dec 30 2026 ("add this map to the social report, below the world map and the new countries section"): players in each US state.
Counted from Google's raw event export (BigQuery, first day with events Nov 21 2026), with the same test-device rules as the countries note
(ga4_countries._test) and every other Firebase number. A player counts once in each state they played in. Cached in Metrics/us-states-cache.json."""
import datetime as dt
import json
import os
from zoneinfo import ZoneInfo

from . import ga4_countries as G

CACHE = os.path.join(G.HERE, "us-states-cache.json")


def read(keys_dir):
    """{"states": {state: players}, "unknown": players with no state recorded anywhere, "first": first day (Eastern)}, straight from Google."""
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import AuthorizedSession, Request
    c = Credentials.from_authorized_user_file(os.path.join(keys_dir, "data-token.json"))
    if not c.valid and c.refresh_token:
        c.refresh(Request())
    s = AuthorizedSession(c)
    sql = ("SELECT geo.region, geo.city, device.mobile_os_hardware_model, device.operating_system_version, app_info.version, user_pseudo_id, MIN(event_timestamp) "
           f"FROM `beaker-lab.analytics_558070583.events_*` WHERE _TABLE_SUFFIX >= '{G.SINCE}' AND geo.country = 'United States' AND user_pseudo_id IS NOT NULL GROUP BY 1,2,3,4,5,6")
    r = s.post("https://bigquery.googleapis.com/bigquery/v2/projects/beaker-lab/queries",
               json={"query": sql, "useLegacySql": False, "timeoutMs": 60000, "maxResults": 100000}, timeout=90).json()
    if not r.get("jobComplete") or not r.get("rows") or r.get("pageToken"):
        raise RuntimeError(str(r)[:200])
    dev = set(map(tuple, json.load(open(os.path.join(G.HERE, "test-devices.json"))).get("devices", [])))
    new = {f["filter"]["stringFilter"]["value"] for e in G.T.NO_CT["andGroup"]["expressions"] if "notExpression" in e
           for f in [e["notExpression"]] if "filter" in f and f["filter"]["fieldName"] == "appVersion"}   # versions not on the App Store yet
    rows = []; flags = {}
    for row in r["rows"]:
        rg, ci, m, o, v, u, ts = [x.get("v") for x in row["f"]]
        o = (o or "").replace("iOS ", "") or "(not set)"
        t = G._test(rg or "(not set)", ci or "(not set)", m or "(not set)", o, v or "", dev) or v in new
        rows.append((t, rg, u, int(ts))); flags.setdefault(u, []).append(t)
    st, seen, first = {}, set(), None
    for t, rg, u, ts in rows:
        # Guy's own phone is a test device only inside New Haven, so a day trip put it on the map as a Connecticut player: a phone that is a test
        # device in most of its records is left out everywhere
        if t or sum(flags[u]) * 2 > len(flags[u]):
            continue
        seen.add(u); first = min(first or ts, ts)
        if rg and rg != "(not set)":
            st.setdefault(rg, set()).add(u)
    if not st:
        raise RuntimeError("no states in the answer")
    return {"states": {k: len(v) for k, v in sorted(st.items())}, "unknown": len(seen - set().union(*st.values())),
            "first": dt.datetime.fromtimestamp(first / 1e6, ZoneInfo("America/New_York")).date().isoformat()}


def fetch(keys_dir, log=print):
    try:
        res = read(keys_dir)
        json.dump(res, open(CACHE, "w"), indent=1, sort_keys=True)
        return res
    except Exception as e:
        log(f"US STATES: saved answer used ({type(e).__name__}: {str(e)[:150]})")
        try:
            return json.load(open(CACHE))
        except Exception:
            return {}
