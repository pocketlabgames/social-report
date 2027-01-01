"""Which Social Report sections Guy reads most (Guy, Jan 1 2027). Read-only. Its own Google Analytics property, so the game's limits are untouched.
Run: ~/.beakerlab-tools/metrics-venv/bin/python tools/report-use.py [days, default 14]"""
import datetime as dt, glob, json, os, sys
from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials
PROP, START = "572185420", "2027-01-02"   # Jan 1 = setup tests
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = next(p for p in (os.path.join(HERE, "Private Keys", "ga4-token.json"), os.path.expanduser("~/Library/Mobile Documents/com~apple~CloudDocs/[Projects]/Game Development/Beaker Lab/Private Keys/ga4-token.json")) if os.path.exists(p))
c = Credentials.from_authorized_user_info(json.load(open(KEY)), ["https://www.googleapis.com/auth/analytics.readonly"]); c.refresh(Request()); s = AuthorizedSession(c)
days = int(sys.argv[1]) if len(sys.argv) > 1 else 14
b = dt.date.today().isoformat(); a = max(START, (dt.date.today() - dt.timedelta(days=days - 1)).isoformat())
if "--all" in sys.argv[2:] or a > b: a = "2027-01-01"
def q(event, dims, metric):
    r = s.post(f"https://analyticsdata.googleapis.com/v1beta/properties/{PROP}:runReport", timeout=60, json={"dateRanges": [{"startDate": a, "endDate": b}], "dimensions": [{"name": d} for d in dims],
        "metrics": [{"name": metric}], "orderBys": [{"metric": {"metricName": metric}, "desc": True}], "limit": 60, "dimensionFilter": {"filter": {"fieldName": "eventName", "stringFilter": {"value": event}}}})
    r.raise_for_status(); return [([d["value"] for d in x["dimensionValues"]], float(x["metricValues"][0]["value"])) for x in r.json().get("rows", [])]
print(f"Social Report use, {a} to {b}")
for title, args, unit in (("Time by section and device", ("section_time", ["customEvent:section", "deviceCategory"], "customEvent:seconds"), "s"), ("Taps", ("report_tap", ["customEvent:section", "customEvent:tap_item"], "eventCount"), ""),
                          ("Where visits end", ("report_leave", ["customEvent:section"], "eventCount"), ""), ("Visits by device", ("session_start", ["deviceCategory"], "eventCount"), "")):
    rows = q(*args); print(f"\n{title}" + ("" if rows else ": nothing yet"))
    for d, v in rows: print(f"  {v:8,.0f}{unit}  {' | '.join(d)}")
