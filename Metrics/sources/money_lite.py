"""Money for the social report: AdMob estimated earnings per day (networkReport, USD) and App Store proceeds per day
(Apple SALES/SUMMARY 'Developer Proceeds' for in-app purchases and paid units; other currencies converted to US dollars at that day's European Central Bank rate, so the figure is close to what Apple pays, not exact).
Keys: Private Keys/youtube-oauth-client.json + admob-token.json (same as sources/admob.py) and asc-metrics.json + .p8.
Cached per day in Metrics/money-cache.json; only missing days and the last 3 are re-fetched."""
import datetime as dt
import gzip
import io
import json
import os
import time

import jwt
import pandas as pd
import requests
from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials

LAUNCH = dt.date(2026, 9, 26)
CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "money-cache.json")
ADMOB = "https://admob.googleapis.com/v1/"
ASC = "https://api.appstoreconnect.apple.com"
IAP_TYPES = {"IA1", "IA9", "IAY", "IAC", "FI1", "1", "1F", "1T"}   # in-app purchases, subscriptions, paid downloads


def _admob(keys_dir, start, end):
    """({date: usd}, {date: rewarded videos shown}) from AdMob for start..end, all ad sources (AdMob Network + Unity, ...)."""
    tok = os.path.join(keys_dir, "admob-token.json")
    creds = Credentials.from_authorized_user_file(tok, ["https://www.googleapis.com/auth/admob.readonly", "https://www.googleapis.com/auth/admob.report"])
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        with open(tok, "w") as f:
            f.write(creds.to_json())
    s = AuthorizedSession(creds)
    accounts = s.get(ADMOB + "accounts", timeout=60).json().get("account", [])
    if not accounts:
        raise RuntimeError("AdMob: no account visible")
    acct = accounts[0]["name"]
    body = {"reportSpec": {"dateRange": {"startDate": {"year": start.year, "month": start.month, "day": start.day},
                                         "endDate": {"year": end.year, "month": end.month, "day": end.day}},
                           "dimensions": ["DATE", "FORMAT"], "metrics": ["ESTIMATED_EARNINGS", "IMPRESSIONS"],
                           "localizationSettings": {"currencyCode": "USD"}}}
    for wait in (3, 10, 30, 0):   # Dec 2: AdMob answered 500 once and the whole check stopped; retry like the GA4 calls
        r = s.post(f"{ADMOB}{acct}/mediationReport:generate", json=body, timeout=120)
        if r.ok or r.status_code not in (429, 500, 502, 503) or not wait:
            break
        time.sleep(wait)   # Guy, Dec 2: networkReport is AdMob Network only and missed Unity (today $0.13 vs AdMob $0.40); mediation = every ad source, matches AdMob Home
    if not r.ok:
        raise RuntimeError(f"AdMob report {r.status_code}: {r.text[:200]}")
    out, rwd, fmt = {}, {}, {}
    for item in r.json():
        row = item.get("row")
        if not row:
            continue
        d = row["dimensionValues"]["DATE"]["value"]; d = f"{d[:4]}-{d[4:6]}-{d[6:]}"
        v = row["metricValues"]["ESTIMATED_EARNINGS"]
        out[d] = round(out.get(d, 0) + int(v.get("microsValue", 0)) / 1e6, 4)
        rwd.setdefault(d, 0)
        if row["dimensionValues"].get("FORMAT", {}).get("value", "").upper() == "REWARDED":   # Guy, Nov 9: rewarded videos per day chart
            rwd[d] += int(row["metricValues"].get("IMPRESSIONS", {}).get("integerValue", 0))
        f = fmt.setdefault(d, {}).setdefault(row["dimensionValues"].get("FORMAT", {}).get("value", "").lower() or "other", [0.0, 0])   # Guy, Dec 2: ad income pop-ups from AdMob, not the game's own (late, partial) ad_revenue events
        f[0] = round(f[0] + int(v.get("microsValue", 0)) / 1e6, 6); f[1] += int(row["metricValues"].get("IMPRESSIONS", {}).get("integerValue", 0))
    _admob.fmt = fmt
    return out, rwd


_RATES = {}


def usd_rate(cur, day):
    """US dollars per 1 unit of cur on that day (European Central Bank rates). Guy, Nov 6: non-US sales were being dropped. Raises if there's no rate, so a sale is never silently lost."""
    if cur == "USD":
        return 1.0
    if (cur, day) not in _RATES:
        r = requests.get(f"https://api.frankfurter.dev/v1/{day}", params={"base": cur, "symbols": "USD"}, timeout=30)
        r.raise_for_status()
        _RATES[(cur, day)] = float(r.json()["rates"]["USD"])
    return _RATES[(cur, day)]


def _asc_day(c, key, day):
    """(Apple proceeds in USD, paid in-app purchases) for one day, or None when Apple hasn't posted it."""
    n = int(time.time())
    token = jwt.encode({"iss": c["issuer_id"], "iat": n, "exp": n + 1100, "aud": "appstoreconnect-v1"}, key,
                       algorithm="ES256", headers={"kid": c["key_id"], "typ": "JWT"})
    r = requests.get(ASC + "/v1/salesReports", headers={"Authorization": "Bearer " + token}, timeout=60,
                     params={"filter[frequency]": "DAILY", "filter[reportType]": "SALES", "filter[reportSubType]": "SUMMARY",
                             "filter[vendorNumber]": c["vendor_number"], "filter[reportDate]": day.isoformat(), "filter[version]": "1_1"})
    if r.status_code == 404:
        return None
    if not r.ok:
        raise RuntimeError(f"salesReports {day} {r.status_code}: {r.text[:200]}")
    df = pd.read_csv(io.StringIO(gzip.decompress(r.content).decode("utf-8")), sep="\t", dtype=str)
    units = pd.to_numeric(df["Units"], errors="coerce").fillna(0)
    proceeds = pd.to_numeric(df["Developer Proceeds"], errors="coerce").fillna(0)
    sel = df["Product Type Identifier"].isin(IAP_TYPES) & (proceeds != 0)
    usd = round(sum(u * v * usd_rate(c, day.isoformat()) for u, v, c in zip(units[sel], proceeds[sel], df["Currency of Proceeds"][sel])), 2)
    prod = {}   # Guy, Nov 28: purchases by product for the Purchases card pop-up: {title: [units, usd]}
    for t, u, v, cu in zip(df.get("Title", df.get("SKU", pd.Series(["?"] * len(df))))[sel], units[sel], proceeds[sel], df["Currency of Proceeds"][sel]):
        x = prod.setdefault(str(t), [0, 0.0]); x[0] += int(u) if u > 0 else 0; x[1] = round(x[1] + u * v * usd_rate(cu, day.isoformat()), 2)
    return usd, int(sum(u for u in units[sel] if u > 0)), prod   # paid purchases only: App Review / sandbox buys never reach this report (Guy, Nov 7)


def fetch(keys_dir, today):
    cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {"ads": {}, "iap": {}}
    ads, iap, iapn, rwd, iapp, adf = cache.get("ads", {}), cache.get("iap", {}), cache.get("iapn", {}), cache.get("rwd", {}), cache.get("iapp", {}), cache.get("adf", {})
    # ads: refetch every day since launch (one API call). AdMob revises earlier days (Nov 3: $0.47 -> $0.12), so a 3-day window went stale (Nov 8)
    start = LAUNCH
    try:
        a, w = _admob(keys_dir, start, today); ads.update(a); rwd.update(w); adf.update(_admob.fmt)
    except Exception as e:
        if not ads:
            raise
    # iap: per day, cached
    c = json.load(open(os.path.join(keys_dir, "asc-metrics.json")))
    key = open(os.path.join(keys_dir, c["key_file"])).read()
    day = LAUNCH
    while day < today:
        d = day.isoformat()
        age = (today - day).days
        if d not in iap or iap[d] is None or d not in iapn or d not in iapp or age <= 3:
            try:
                v = _asc_day(c, key, day)
            except RuntimeError:
                if age > 1:
                    raise
                v = None   # Dec 3: Apple answers 500 for yesterday before it posts; that killed the fresh AdMob pull (report $1.99 vs AdMob $2.57)
            if v is not None or age > 1:
                iap[d], iapn[d], iapp[d] = v if v is not None else (0.0, 0, {})
        day += dt.timedelta(days=1)
    json.dump({"ads": ads, "iap": iap, "iapn": iapn, "rwd": rwd, "iapp": iapp, "adf": adf}, open(CACHE, "w"), indent=0, sort_keys=True)
    days = sorted(set(ads) | set(iap))
    return {"Money Lite": (pd.DataFrame({"date": days, "ads": [ads.get(d) for d in days], "iap": [iap.get(d) for d in days], "iapn": [iapn.get(d) for d in days], "rwd": [rwd.get(d) for d in days], "iapp": [json.dumps(iapp.get(d) or {}) for d in days], "adf": [json.dumps(adf.get(d) or {}) for d in days]}), ["date"])}
