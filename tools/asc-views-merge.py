#!/usr/bin/env python3
"""Guy, Dec 14: App Store views chart. Merge App Store Connect page text (Metrics > App Store: Impressions (Unique Devices),
By Date) into Metrics/asc-impressions-cache.json. Usage: asc-views-merge.py <page-text-file>. Prints the days changed."""
import datetime as dt, json, os, re, sys
P = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "Metrics", "asc-impressions-cache.json")
t = open(sys.argv[1]).read()
assert "Impressions (Unique Devices)" in t or "IMPRESSIONS (UNIQUE DEVICES)" in t, "not the Impressions (Unique Devices) page"
rows = {dt.datetime.strptime(f"{m} {d} {y}", "%b %d %Y").date().isoformat(): int(n.replace(",", ""))
        for m, d, y, n in re.findall(r"([A-Z][a-z]{2}) (\d{1,2}), (\d{4})\s+([\d,]+)", t)}
assert rows, "no day rows found"
c = json.load(open(P)) if os.path.exists(P) else {"days": {}}
ch = {d: (c["days"].get(d), n) for d, n in rows.items() if c["days"].get(d) != n}
c["days"].update(rows); c["days"] = dict(sorted(c["days"].items())); c["read_at"] = dt.date.today().isoformat()
json.dump(c, open(P, "w"), indent=0)
print(f"{len(rows)} days read, {len(ch)} changed:", ch)
