"""App Store Connect installs for the social report: daily SALES/SUMMARY reports (first downloads on iPhone + iPad = installs)
from launch (Sep 26, 2026) to yesterday. Same key as sources/appstore.py (Private Keys/asc-metrics.json + .p8).
Days are cached in Metrics/installs-cache.json; only missing days and the last 3 (Apple restates them) are fetched.
First downloads by country (the report's Country Code column) are cached per day in Metrics/countries-cache.json (Guy, Oct 29)."""
import gzip
import io
import json
import os
import time

import jwt
import pandas as pd
import requests

API = "https://api.appstoreconnect.apple.com"
FIRST = {"1", "1F", "1T"}   # Apple product type codes for a first download
# Guy, Dec 7: count iPhone + iPad only. Apple Watch (98) and Mac (14) downloads Nov 29-Dec 6 never open the phone game, so
# Apple's total ran 37% above GA4 players. The sales report's "Device" column says where the download was made.
DEVICES = {"iPhone", "iPad"}
LAUNCH = pd.Timestamp("2026-09-26").date()
CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "installs-cache.json")
CCACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "countries-cache.json")
COUNTRIES = {}   # {date: {country code: first downloads}}, filled by installs()
# Guy, Dec 7: "if the game was installed in 113 countries the site should reflect that". Installs count iPhone + iPad only, but a country
# counts as reached when it has a first download on ANY device (Apple Watch, Mac too): {date: [country codes]}.
RCACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "reach-cache.json")
REACH = {}


def _token(c, key):
    n = int(time.time())
    return jwt.encode({"iss": c["issuer_id"], "iat": n, "exp": n + 1100, "aud": "appstoreconnect-v1"},
                      key, algorithm="ES256", headers={"kid": c["key_id"], "typ": "JWT"})


def installs(keys_dir, today):
    """{date: first downloads} for every day from launch to yesterday (None = not posted by Apple yet)."""
    c = json.load(open(os.path.join(keys_dir, "asc-metrics.json")))
    key = open(os.path.join(keys_dir, c["key_file"])).read()
    cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}
    ccache = json.load(open(CCACHE)) if os.path.exists(CCACHE) else {}
    rcache = json.load(open(RCACHE)) if os.path.exists(RCACHE) else {}
    out, day = {}, LAUNCH
    while day < today:
        d = day.isoformat()
        age = (today - day).days
        if d in cache and cache[d] is not None and age > 3 and (d in ccache or cache[d] == 0) and d in rcache:
            out[d] = cache[d]
            COUNTRIES[d] = ccache.get(d, {})
            REACH[d] = rcache[d]
        else:
            r = requests.get(API + "/v1/salesReports", headers={"Authorization": "Bearer " + _token(c, key)}, timeout=60,
                             params={"filter[frequency]": "DAILY", "filter[reportType]": "SALES", "filter[reportSubType]": "SUMMARY",
                                     "filter[vendorNumber]": c["vendor_number"], "filter[reportDate]": d, "filter[version]": "1_1"})
            if r.status_code == 404 or (age == 1 and r.status_code >= 500):   # no units that day, or (yesterday) not posted yet; Dec 3: Apple answers 500 before it posts
                out[d] = None if age == 1 else 0
                if out[d] == 0:
                    COUNTRIES[d] = {}
                    REACH[d] = []
            elif not r.ok:
                raise RuntimeError(f"salesReports {d} {r.status_code}: {r.text[:200]}")
            else:
                df = pd.read_csv(io.StringIO(gzip.decompress(r.content).decode("utf-8")), sep="\t", dtype=str, keep_default_na=False)   # Dec 26: Namibia is country code "NA"; pandas read it as blank and every Apple pull crashed
                units = pd.to_numeric(df["Units"], errors="coerce").fillna(0)
                first = df["Product Type Identifier"].isin(FIRST) & df["Device"].isin(DEVICES)
                out[d] = int(units[first].sum())
                by = units[first].groupby(df.loc[first, "Country Code"]).sum()
                COUNTRIES[d] = {k: int(v) for k, v in by.items() if v > 0}
                anyf = df["Product Type Identifier"].isin(FIRST) & (units > 0)   # every device: the country is reached
                REACH[d] = sorted(set(df.loc[anyf, "Country Code"]))
        day += pd.Timedelta(days=1)
    cache.update({k: v for k, v in out.items() if v is not None})
    json.dump(cache, open(CACHE, "w"), indent=0, sort_keys=True)
    ccache.update({k: v for k, v in COUNTRIES.items() if out.get(k) is not None})
    json.dump(ccache, open(CCACHE, "w"), indent=0, sort_keys=True)
    rcache.update({k: v for k, v in REACH.items() if out.get(k) is not None})
    json.dump(rcache, open(RCACHE, "w"), indent=0, sort_keys=True)
    return out


def reached():
    """{country code: day of its first download on any device} (Guy, Dec 7: the country count = every country the game was installed in)."""
    r = {}
    if os.path.exists(RCACHE):
        for d, cs in sorted(json.load(open(RCACHE)).items()):
            for c in cs:
                r.setdefault(c, d)
    return r


def fetch(keys_dir, today):
    d = installs(keys_dir, today)
    rows = [{"date": k, "country": c, "installs": n} for k, cs in COUNTRIES.items() for c, n in cs.items()]
    return {"ASC Installs Lite": (pd.DataFrame({"date": list(d), "installs": list(d.values())}), ["date"]),
            "ASC Countries Lite": (pd.DataFrame(rows, columns=["date", "country", "installs"]), ["date", "country"])}
