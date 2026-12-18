"""Guy, Dec 12 2026 ("add countries from ga4 data, as long as its accurate"): countries with no App Store storefront (Iran, Bangladesh,
Palestine...) never show in Apple's numbers: players there download through another country's store, so Apple counts them under that
country. These countries come from Firebase instead: players whose first open was there, counted from Google's raw event export
(BigQuery, from Nov 19 2026, the export's first day) with the same test-device rules as every other Firebase number (test_devices.py).
Only countries Apple has no storefront for are added, so no download is counted twice on the map; they are marked "Firebase" there.
Cached in Metrics/ga4-countries-cache.json; the export comes once a day, so the newest day is yesterday or the day before."""
import datetime as dt
import json
import os
from zoneinfo import ZoneInfo

from . import test_devices as T

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(HERE, "ga4-countries-cache.json")
SINCE = "20261119"
# Firebase country name -> ISO code, for sovereign countries with no App Store storefront (App Store Connect territories, read Dec 12 2026:
# 175 storefronts). Places inside another storefront (French Guiana, Puerto Rico...) are left out: Apple counts them under that storefront.
NO_STORE = {"Iran": "IR", "Syria": "SY", "Somalia": "SO", "Palestine": "PS", "Bangladesh": "BD", "Guinea": "GN", "Togo": "TG",
            "Timor-Leste": "TL", "Cuba": "CU", "North Korea": "KP", "Sudan": "SD", "South Sudan": "SS", "Ethiopia": "ET", "Eritrea": "ER",
            "Burundi": "BI", "Djibouti": "DJ", "Haiti": "HT", "Lesotho": "LS", "Equatorial Guinea": "GQ", "Central African Republic": "CF",
            "Comoros": "KM", "Western Sahara": "EH", "Andorra": "AD", "Monaco": "MC", "San Marino": "SM", "Liechtenstein": "LI",
            "Vatican City": "VA", "Marshall Islands": "MH", "Kiribati": "KI", "Tuvalu": "TV", "Samoa": "WS"}


def _test(region, city, model, osv, ver, dev):
    return ((region == "Connecticut" and city in T.NH_AREA and model in T.GUY_MODELS) or model == T.SIM or model.startswith("iPhone99,") or osv == "27.1"
            or ver in T.NEVER_RELEASED or (region, city, model, osv) in dev)


def fetch(keys_dir, log=print):
    """{ISO code: [players (first opens), first day Eastern]} for no-storefront countries; the saved answer when BigQuery can't be read."""
    try:
        old = json.load(open(CACHE))
    except Exception:
        old = {}
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import AuthorizedSession, Request
        c = Credentials.from_authorized_user_file(os.path.join(keys_dir, "data-token.json"))
        if not c.valid and c.refresh_token:
            c.refresh(Request())
        s = AuthorizedSession(c)
        names = ", ".join("'" + n.replace("'", "''") + "'" for n in NO_STORE)
        sql = (f"SELECT geo.country, geo.region, geo.city, device.mobile_os_hardware_model, device.operating_system_version, app_info.version, "
               f"user_pseudo_id, event_timestamp FROM `beaker-lab.analytics_558070583.events_*` "
               f"WHERE _TABLE_SUFFIX >= '{SINCE}' AND event_name = 'first_open' AND geo.country IN ({names})")
        r = s.post("https://bigquery.googleapis.com/bigquery/v2/projects/beaker-lab/queries",
                   json={"query": sql, "useLegacySql": False, "timeoutMs": 60000, "maxResults": 100000}, timeout=90).json()
        if not r.get("jobComplete") or "rows" not in r and int(r.get("totalRows", 0) or 0):
            raise RuntimeError(str(r)[:200])
        td = json.load(open(os.path.join(HERE, "test-devices.json")))
        dev = set(map(tuple, td.get("devices", [])))
        live = None
        try:   # rule 6: versions newer than the one on the App Store (App Review / TestFlight) - same list the report uses
            from .test_devices import NO_CT
            live = {f["filter"]["stringFilter"]["value"] for e in NO_CT["andGroup"]["expressions"] if "notExpression" in e
                    for f in [e["notExpression"]] if "filter" in f and f["filter"]["fieldName"] == "appVersion"}
        except Exception:
            live = set()
        ny = ZoneInfo("America/New_York")
        out = {}
        for row in r.get("rows", []):
            co, rg, ci, m, o, v, u, ts = [x.get("v") for x in row["f"]]
            o = (o or "").replace("iOS ", "") or "(not set)"
            if _test(rg or "(not set)", ci or "(not set)", m or "(not set)", o, v or "", dev) or v in live:
                continue
            k = NO_STORE[co]
            day = dt.datetime.fromtimestamp(int(ts) / 1e6, ny).date().isoformat()
            e = out.setdefault(k, [set(), day])
            e[0].add(u); e[1] = min(e[1], day)
        res = {k: [len(v[0]), v[1]] for k, v in sorted(out.items())}
        json.dump(res, open(CACHE, "w"), indent=1, sort_keys=True)
        return res
    except Exception as e:
        log(f"FIREBASE COUNTRIES: saved answer used ({type(e).__name__}: {str(e)[:150]})")
        return old
