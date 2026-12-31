"""Guy, Dec 12 2026 ("Make it all Eastern time. Even historical." / "can't you keep a timestamp and timezone on data so you can fix it?"):
Firebase (GA4) counted days on a UTC-4 clock until Dec 12, 2026 (the property was set to "GMT-04:00"; America/New_York from Dec 12 ~4 PM ET).
GA4 never redoes old days, so for Nov 19 - Dec 12 (the days Google's raw event export has) every GA4 question is answered here instead,
from the raw events' own timestamps, in Eastern days. Same questions, same answer shape as the GA4 Data API (_run) and Funnel API (_fun1),
so every card, chart and check reads the same numbers for the same day.

Days and engines:
  before Nov 22   GA4 (raw export didn't exist yet; those days stay on the UTC-4 clock; Nov 1-18 only, before Nov 1 UTC-4 = Eastern)
  Nov 22 - Dec 12 these raw events, Eastern days (a day counts once the next day's export table is saved, so its last hour is in)
  Dec 13 on       GA4 (the property counts Eastern days now)

Raw events: Metrics/raw/events-*.parquet, one file per export table (beaker-lab.analytics_558070583.events_YYYYMMDD), saved once and never
changed. fetch_missing() saves tables that aren't saved yet (needs Private Keys/data-token.json, BigQuery read-only).
"""
import datetime as dt
import glob
import json
import os
import re
import threading

TZ = "America/New_York"
FIRST = dt.date(2026, 11, 22)   # first Eastern day with a full raw record (Dec 13: the export started Nov 22; tables Nov 19-21 hold only late events, 17-28 KB vs 548 KB)
LAST = dt.date(2026, 12, 12)    # last day GA4 counted on the old clock (the property switched to Eastern during Dec 12)
TABLES = [(FIRST + dt.timedelta(days=i)).strftime("%Y%m%d") for i in range((LAST - FIRST).days + 2)]   # Nov 19 .. Dec 13
RAW = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "raw")
# Guy, Dec 16 ("pull all data, store on GitHub, then query that data" / streaming export on): Dec 13 on, every day Google has exported is
# answered here too, so Google Analytics' daily token limit stops capping the refreshes. Finished days (4+ days old, final) are saved in raw/
# and committed; newer daily tables and today's streaming table (events_intraday_) go to raw/live/, fetched fresh every run, never committed.
LIVE = os.path.join(RAW, "live")
STREAM_FROM = dt.date(2026, 12, 17)   # streaming export started Dec 16 ~1:34 AM ET: a day read from its streaming table is whole from Dec 17
FINAL_AFTER = 4                        # GA4 adds late events to a daily table for up to 72 h
_LIVEDAYS = set()                      # days whose data came from a streaming table (no daily table yet)
_LOCK = threading.Lock()
_DB = [None, set()]   # connection, saved table suffixes
_MEMO = {}   # Dec 13: SQL -> rows (saved days never change; a batch is worked out twice, see answer())

PCOL = "coalesce(x.value.string_value, cast(x.value.int_value as varchar), cast(x.value.double_value as varchar), cast(x.value.float_value as varchar))"


def _db():
    import duckdb
    with _LOCK:
        files = sorted(glob.glob(os.path.join(RAW, "events-*.parquet")))
        have = {re.search(r"events-(\d{8})", f).group(1) for f in files}
        lv = [f for f in sorted(glob.glob(os.path.join(LIVE, "events-*.parquet"))) if re.search(r"events-(\d{8})", f).group(1) not in have]
        files += lv; have |= {re.search(r"events-(\d{8})", f).group(1) for f in lv}
        if _DB[0] is None or have != _DB[1]:
            con = duckdb.connect()
            if files:
                _build(con, files)
            _DB[0], _DB[1] = con, have
        return _DB[0]


# Guy, Dec 24 2026 ("Fix the game stats pull"; measured in run 51552545216: 1,800 s, of which 7,789 thread-seconds went to 1,107 answers
# from these saved events and only 1,843 to Google). Every query worked out, for every one of ~300,000 events, the Eastern time, each
# custom field (a search through the event's key/value list) and the test-device rule (25,000 characters of SQL, 113 devices x 4 fields):
# 55-100 ms of processor per query, tens of thousands of queries per pull, on GitHub's small runner. Now each of those is worked out ONCE,
# when the table is built, with the very same expression, and saved as a column; queries read the column. Same rows, same answers.
_SEP = chr(31)   # joins a device's fields into one key; a value holding this character switches the key columns off (old SQL is used)
_PC = {}         # ("ep" | "up", key) -> column that holds _param0(list, key)
_KEYCOLS = {}    # (field, field, ...) -> column that holds those fields joined by _SEP
_FIELD0 = {"date": lambda: f"strftime({_ET0}, '%Y%m%d')", "dateHour": lambda: f"strftime({_ET0}, '%Y%m%d%H')", "firstSessionDate": lambda: f"strftime({_FT0}, '%Y%m%d')",
           "appVersion": lambda: "coalesce(ver, '(not set)')", "city": lambda: "coalesce(city, '(not set)')", "region": lambda: "coalesce(region, '(not set)')",
           "country": lambda: "coalesce(country, '(not set)')", "deviceModel": lambda: "coalesce(model, '(not set)')",
           "operatingSystemVersion": lambda: "coalesce(regexp_replace(osv, '^iOS ', ''), '(not set)')", "firstUserMedium": lambda: "coalesce(medium, '(not set)')"}
_FCOL = {"date": "c_date", "dateHour": "c_datehour", "firstSessionDate": "c_firstday", "appVersion": "c_ver", "city": "c_city", "region": "c_region",
         "country": "c_country", "deviceModel": "c_model", "operatingSystemVersion": "c_osv", "firstUserMedium": "c_medium"}
_KEYSETS = [("region", "city", "deviceModel", "operatingSystemVersion"), ("city", "deviceModel", "operatingSystemVersion")]   # test_devices.D and D[1:]


def _pcol(lst, k):
    import hashlib
    return f"p_{lst}_{hashlib.sha1(k.encode()).hexdigest()[:12]}"   # from the key itself, so a rebuilt table keeps every name


def _build(con, files):
    con.execute(f"CREATE TABLE ev0 AS SELECT * FROM read_parquet({json.dumps(files)})")
    cols = [f"{_ET0} AS et", f"{_FT0} AS ftt"] + [f"{_FIELD0[n]()} AS {c}" for n, c in _FCOL.items()]
    pc = {}
    for lst in ("ep", "up"):
        for (k,) in con.execute(f"SELECT DISTINCT x.k FROM (SELECT unnest({lst}) AS x FROM ev0) WHERE x.k IS NOT NULL").fetchall():
            if "'" in k:
                continue   # can't be written into the SQL as it is: stays on the expression
            pc[(lst, k)] = _pcol(lst, k); cols.append(f"{_param0(lst, k)} AS {pc[(lst, k)]}")
    con.execute(f"CREATE TABLE ev1 AS SELECT *, {', '.join(cols)} FROM ev0"); con.execute("DROP TABLE ev0")
    kc = {}
    dims = sorted({n for t in _KEYSETS for n in t})
    if not con.execute("SELECT count(*) FROM ev1 WHERE " + " OR ".join(f"contains({_FCOL[n]}, chr(31))" for n in dims)).fetchone()[0]:
        kc = {t: "k_" + "_".join(_FCOL[n][2:] for n in t) for t in _KEYSETS}
    con.execute("CREATE TABLE ev AS SELECT *" + "".join(f", concat_ws(chr(31), {', '.join(_FCOL[n] for n in t)}) AS {c}" for t, c in kc.items()) + " FROM ev1")
    con.execute("DROP TABLE ev1")
    _PC.clear(); _PC.update(pc); _KEYCOLS.clear(); _KEYCOLS.update(kc)


def covered():
    """Eastern days answered from raw events: a day needs its own table and the next one (the old clock's next day held its last hour)."""
    _db()
    have = _DB[1]
    out = set()
    for i in range((LAST - FIRST).days + 1):
        d = FIRST + dt.timedelta(days=i)
        if d.strftime("%Y%m%d") in have and (d + dt.timedelta(days=1)).strftime("%Y%m%d") in have and (d == FIRST or (d - dt.timedelta(days=1)).strftime("%Y%m%d") in have):
            out.add(d)
    # Dec 16: Dec 13 on (property counts Eastern days): a day needs its own table and the next one (late events), today needs only its own
    today = dt.datetime.now(dt.timezone.utc).astimezone(__import__("zoneinfo").ZoneInfo(TZ)).date()
    try:
        _LIVEDAYS.update(dt.date.fromisoformat(x) for x in json.load(open(os.path.join(LIVE, "streaming-days.json"))))
    except Exception:
        pass
    ok = lambda d: d.strftime("%Y%m%d") in have and (d not in _LIVEDAYS or d >= STREAM_FROM)
    d = LAST + dt.timedelta(days=1)
    while d <= today:
        # Dec 16 (data check: Dec 15 players 43 raw vs 69 GA4): Google keeps adding late events to a day's export table for ~3 days, so a past
        # day is answered from raw only once it is FINAL_AFTER days old (like the committed tables); newer days are asked of GA4; today = the stream
        # Guy, Dec 22 ("Use the stream"): yesterday too, while it is still only a streaming table (no daily table yet). Google Analytics is
        # behind on yesterday in the morning (Dec 21 at 4 AM: 57 players and 122 wins vs 59 and 132 in the stream); once Google writes the
        # day's own table, yesterday is asked of GA4 again as before.
        if ok(d) and (d == today or (d == today - dt.timedelta(days=1) and d in _LIVEDAYS) or (d <= today - dt.timedelta(days=FINAL_AFTER) and (d + dt.timedelta(days=1)).strftime("%Y%m%d") in have)):
            out.add(d)
        d += dt.timedelta(days=1)
    return out


def fetch_missing(keys_dir, log=print):
    """Save every export table from Nov 19 to Dec 13 that isn't saved yet (each once; finished tables never change)."""
    import pandas as pd
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import AuthorizedSession, Request
    os.makedirs(LIVE, exist_ok=True)
    tok = os.path.join(keys_dir, "data-token.json")
    c = Credentials.from_authorized_user_file(tok)
    if not c.valid and c.refresh_token:
        c.refresh(Request())
    s = AuthorizedSession(c)
    B = "https://bigquery.googleapis.com/bigquery/v2/projects/beaker-lab"
    # Dec 16: one free table list instead of a (billed) INFORMATION_SCHEMA query per day
    tl = s.get(B + "/datasets/analytics_558070583/tables", params={"maxResults": 1000}, timeout=60).json()
    names = {x["tableReference"]["tableId"] for x in tl.get("tables", [])}
    today = dt.datetime.now(dt.timezone.utc).astimezone(__import__("zoneinfo").ZoneInfo(TZ)).date()
    have = {re.search(r"events-(\d{8})", f).group(1) for f in glob.glob(os.path.join(RAW, "events-*.parquet"))}
    jobs = []   # (source table, saved name, folder)
    for n in sorted(names):
        m = re.fullmatch(r"events_(\d{8})", n)
        if m:
            t = m.group(1); day = dt.datetime.strptime(t, "%Y%m%d").date()
            if t in TABLES or day > LAST:
                if (today - day).days >= FINAL_AFTER:
                    if t not in have:
                        jobs.append((n, t, RAW))
                elif day > LAST:
                    jobs.append((n, t, LIVE))
    for n in sorted(names):   # streaming tables: only days with no daily table yet
        m = re.fullmatch(r"events_intraday_(\d{8})", n)
        if m and f"events_{m.group(1)}" not in names:
            jobs.append((n, m.group(1), LIVE)); _LIVEDAYS.add(dt.datetime.strptime(m.group(1), "%Y%m%d").date())
    for f in glob.glob(os.path.join(LIVE, "events-*.parquet")):   # live copies of days no longer in the job list (now final, or gone)
        if not any(j[1] in f and j[2] == LIVE for j in jobs):
            os.remove(f)
    json.dump(sorted(d.isoformat() for d in _LIVEDAYS), open(os.path.join(LIVE, "streaming-days.json"), "w"))   # read by covered() in other processes (data check)
    got = []
    for n, t, folder in jobs:
        # Guy, Dec 19 ("0 active players but there's a win rate"): the streaming table leaves is_active_user false for everyone until Google
        # finalizes the day, so today's Active players read 0 while wins counted. Streaming days: a player is active when any of their events
        # that day is an engagement (user_engagement / first_open / first_visit / engagement_time_msec > 0); Dec 14-17 final days match exactly (47/56/69/65).
        act = ("(is_active_user OR LOGICAL_OR(event_name IN ('user_engagement', 'first_open', 'first_visit') OR COALESCE((SELECT value.int_value FROM UNNEST(event_params) "
               "WHERE key = 'engagement_time_msec'), 0) > 0) OVER (PARTITION BY user_pseudo_id))") if n.startswith("events_intraday_") else "is_active_user"
        sql = (f"SELECT event_timestamp ts, event_name, user_pseudo_id uid, {act} active, user_first_touch_timestamp ft, app_info.version ver, "
               f"geo.city city, geo.region region, geo.country country, device.mobile_os_hardware_model model, device.operating_system_version osv, "
               f"traffic_source.medium medium, TO_JSON_STRING(event_params) ep, TO_JSON_STRING(user_properties) up "
               f"FROM `beaker-lab.analytics_558070583.{n}`")
        r = s.post(B + "/queries", json={"query": sql, "useLegacySql": False, "timeoutMs": 120000, "maxResults": 50000}, timeout=180).json()
        if "jobReference" not in r:
            raise RuntimeError(f"BigQuery events_{t}: {str(r)[:200]}")
        jid, loc = r["jobReference"]["jobId"], r["jobReference"].get("location")
        rows = []; cols = []
        while True:
            while not r.get("jobComplete"):
                r = s.get(f"{B}/queries/{jid}", params={"location": loc, "maxResults": 50000, "timeoutMs": 60000}, timeout=120).json()
            cols = [f["name"] for f in r["schema"]["fields"]] if r.get("schema") else cols
            rows += [[c.get("v") for c in row["f"]] for row in r.get("rows", [])]
            if not r.get("pageToken"):
                break
            r = s.get(f"{B}/queries/{jid}", params={"location": loc, "maxResults": 50000, "pageToken": r["pageToken"], "timeoutMs": 60000}, timeout=120).json()
        _save(t, pd.DataFrame(rows, columns=cols), folder)
        got.append(t)
        log(f"RAW EASTERN: saved {n} ({len(rows):,} events){' (live)' if folder == LIVE else ''}")
    with _LOCK:
        _DB[0] = None   # reload with the new files
    return got


def _save(t, df, folder=RAW):
    """One export table -> Metrics/raw/events-YYYYMMDD.parquet with flat columns and params as key/value lists."""
    import duckdb
    con = duckdb.connect()
    con.register("d", df)
    con.execute(f"""COPY (SELECT CAST(ts AS BIGINT) ts, event_name, uid, CAST(active AS BOOLEAN) active, CAST(ft AS BIGINT) ft, ver, city, region, country, model, osv, medium,
        list_transform(CAST(json(ep) AS JSON[]), lambda x: struct_pack(k := json_extract_string(x, '$.key'),
            v := coalesce(json_extract_string(x, '$.value.string_value'), json_extract_string(x, '$.value.int_value'), json_extract_string(x, '$.value.double_value'), json_extract_string(x, '$.value.float_value')))) ep,
        list_transform(CAST(json(coalesce(up, '[]')) AS JSON[]), lambda x: struct_pack(k := json_extract_string(x, '$.key'),
            v := coalesce(json_extract_string(x, '$.value.string_value'), json_extract_string(x, '$.value.int_value'), json_extract_string(x, '$.value.double_value'), json_extract_string(x, '$.value.float_value')))) up
        FROM d) TO '{os.path.join(folder, f"events-{t}.parquet")}' (FORMAT PARQUET)""")


# ---- GA4 question -> SQL --------------------------------------------------------------------------------------------------------------
_ET0 = f"timezone('{TZ}', to_timestamp(ts / 1000000))"   # the expressions themselves: used once, to fill the columns (_build)
_FT0 = f"timezone('{TZ}', to_timestamp(ft / 1000000))"
_ET, _FT = "et", "ftt"                                    # Dec 24: the saved columns


def _param0(lst, k):
    return f"coalesce(list_extract(list_transform(list_filter({lst}, lambda x: x.k = '{k}'), lambda x: x.v), 1), '(not set)')"


def _param(lst, k):
    return _PC.get((lst, k)) or _param0(lst, k)   # a key no event has: the expression itself (it gives '(not set)')


def field(name):
    if name in _FCOL:
        return _FCOL[name]
    if name == "eventName":
        return "event_name"
    if name.startswith("customEvent:"):
        return _param("ep", name.split(":", 1)[1])
    if name.startswith("customUser:"):
        return _param("up", name.split(":", 1)[1])
    raise NotImplementedError(f"raw_eastern: field {name}")


NOT_EXPORTED = {"ad_impression", "ad_click"}   # GA4 shows these (AdMob link) but the BigQuery export doesn't have them


def _lit(v):
    return "'" + str(v).replace("'", "''") + "'"


def _keylist(xs):
    """(A=a1 AND B=b1 ...) OR (A=a2 AND B=b2 ...) OR ... over the same fields, all exact matches (the test-device list): one lookup of the
    joined key column in the list of joined values. The fields are never empty (NULL), so it is true for exactly the same events."""
    if len(xs) < 2 or not _KEYCOLS:
        return None
    fields, vals = None, []
    for x in xs:
        ys = (x.get("andGroup") or {}).get("expressions") if isinstance(x, dict) and set(x) == {"andGroup"} else None
        if not ys:
            return None
        fs, vs = [], []
        for y in ys:
            f = (y.get("filter") or y.get("funnelFieldFilter")) if isinstance(y, dict) and len(y) == 1 else None
            sf = f.get("stringFilter") if isinstance(f, dict) and set(f) == {"fieldName", "stringFilter"} else None
            if not isinstance(sf, dict) or set(sf) - {"matchType", "value"} or sf.get("matchType", "EXACT") != "EXACT" or not isinstance(sf.get("value"), str) or _SEP in sf["value"]:
                return None
            fs.append(f["fieldName"]); vs.append(sf["value"])
        if fields is None:
            fields = tuple(fs)
        if tuple(fs) != fields:
            return None
        vals.append(_SEP.join(vs))
    col = _KEYCOLS.get(fields)
    return f"({col} IN ({', '.join(_lit(v) for v in vals)}))" if col else None


def cond(e):
    """A GA4 FilterExpression (dimensionFilter or funnel filterExpression) as SQL."""
    if not e:
        return "TRUE"
    if "andGroup" in e:
        xs = e["andGroup"].get("expressions") or []
        return "(" + " AND ".join(cond(x) for x in xs) + ")" if xs else "TRUE"
    if "orGroup" in e:
        xs = e["orGroup"].get("expressions") or []
        k = _keylist(xs)
        if k:
            return k
        return "(" + " OR ".join(cond(x) for x in xs) + ")" if xs else "FALSE"
    if "notExpression" in e:
        return f"(NOT {cond(e['notExpression'])})"
    f = e.get("filter") or e.get("funnelFieldFilter")
    if f is None:
        raise NotImplementedError(f"raw_eastern: filter {list(e)}")
    col = field(f["fieldName"])
    if f["fieldName"] == "eventName" and NOT_EXPORTED & set((f.get("inListFilter") or {}).get("values") or [(f.get("stringFilter") or {}).get("value")]):
        raise NotImplementedError("raw_eastern: AdMob-linked events aren't in the export")
    if "inListFilter" in f:
        vs = f["inListFilter"].get("values") or []
        return f"({col} IN ({', '.join(_lit(v) for v in vs)}))" if vs else "FALSE"
    if "stringFilter" in f:
        sf = f["stringFilter"]; v = sf.get("value", ""); m = sf.get("matchType", "EXACT")
        if sf.get("caseSensitive") is False:
            col, v = f"lower({col})", v.lower()
        return {"EXACT": f"({col} = {_lit(v)})", "BEGINS_WITH": f"starts_with({col}, {_lit(v)})", "ENDS_WITH": f"ends_with({col}, {_lit(v)})",
                "CONTAINS": f"contains({col}, {_lit(v)})", "FULL_REGEXP": f"regexp_full_match({col}, {_lit(v)})",
                "PARTIAL_REGEXP": f"regexp_matches({col}, {_lit(v)})"}[m]
    raise NotImplementedError(f"raw_eastern: filter kind {list(f)}")


_MET = {"eventCount": "count(*)", "activeUsers": "count(DISTINCT CASE WHEN active THEN uid END)", "totalUsers": "count(DISTINCT uid)",
        }   # Dec 12 check vs GA4 (Dec 1-7 on its own clock): these 3 match exactly; sessions and engagement time don't, so they stay on GA4


def _day(x, today):
    if x == "today":
        return today
    if x == "yesterday":
        return today - dt.timedelta(days=1)
    m = re.fullmatch(r"(\d+)daysAgo", x)
    return today - dt.timedelta(days=int(m.group(1))) if m else dt.date.fromisoformat(x)


def _span(a, b):
    return f"({_ET} >= TIMESTAMP '{a.isoformat()} 00:00:00' AND {_ET} < TIMESTAMP '{(b + dt.timedelta(days=1)).isoformat()} 00:00:00')"


def run(body, a, b):
    """A runReport body over Eastern days a..b -> [(dims), (metrics)] like ga4_game_lite._run."""
    _db()   # Dec 24: the columns are known before the SQL is written
    dims = [d["name"] for d in body.get("dimensions") or []]
    mets = [m["name"] for m in body.get("metrics") or []]
    for m in mets:
        if m not in _MET:
            raise NotImplementedError(f"raw_eastern: metric {m}")
    sel = [f"{field(d)} AS d{i}" for i, d in enumerate(dims)] + [f"{_MET[m]} AS m{i}" for i, m in enumerate(mets)]
    sql = f"SELECT {', '.join(sel)} FROM ev WHERE {_span(a, b)} AND {cond(body.get('dimensionFilter'))}"
    if dims:
        sql += " GROUP BY " + ", ".join(f"d{i}" for i in range(len(dims)))
    with _LOCK:
        hit = _MEMO.get(sql)
    if hit is None:
        con = _db().cursor()
        hit = con.execute(sql).fetchall()
        with _LOCK:
            _MEMO[sql] = hit
    rows = hit
    out = [([str(r[i]) for i in range(len(dims))], [float(r[len(dims) + j] or 0) for j in range(len(mets))]) for r in rows]
    if not dims:
        out = [x for x in out if any(x[1])]   # GA4 answers an all-zero total with no rows
    if body.get("metricFilter"):
        raise NotImplementedError("raw_eastern: metricFilter")
    return out


def funnel(steps, a, b):
    """Closed funnel like GA4's runFunnelReport: users with step 1 in a..b, then each later step after the one before. -> [users at each step]."""
    con = _db().cursor()   # before the SQL is written (cond reads the column list)
    ctes, prev = [], None
    for i, st in enumerate(steps):
        if prev is None:
            ctes.append(f"s0 AS (SELECT uid, min(ts) t FROM ev WHERE {_span(a, b)} AND {cond(st)} GROUP BY uid)")
        else:
            ctes.append(f"s{i} AS (SELECT e.uid, min(e.ts) t FROM (SELECT uid, ts FROM ev WHERE {_span(a, b)} AND {cond(st)}) e JOIN {prev} p ON e.uid = p.uid AND e.ts >= p.t GROUP BY e.uid)")
        prev = f"s{i}"
    sql = "WITH " + ", ".join(ctes) + " SELECT " + ", ".join(f"(SELECT count(*) FROM s{i})" for i in range(len(steps)))
    return [int(x) for x in con.execute(sql).fetchone()]


def cohorts(body, today):
    """cohortSpec question (cohort = firstSessionDate day) -> rows [cohort, nthDay] cohortActiveUsers, or None if a day isn't covered."""
    spec = body["cohortSpec"]; cov = covered(); n = int(spec["cohortsRange"].get("endOffset", 0)); out = []
    con = _db().cursor()
    for c in spec["cohorts"]:
        d = dt.date.fromisoformat(c["dateRange"]["startDate"])
        if c["dateRange"]["endDate"] != c["dateRange"]["startDate"] or any(d + dt.timedelta(days=i) not in cov for i in range(n + 1)):
            return None
        sql = (f"WITH c AS (SELECT DISTINCT uid FROM ev WHERE strftime({_FT}, '%Y%m%d') = '{d.strftime('%Y%m%d')}' AND {cond(body.get('dimensionFilter'))}) "
               f"SELECT date_diff('day', DATE '{d.isoformat()}', CAST({_ET} AS DATE)) k, count(DISTINCT ev.uid) FROM ev JOIN c USING (uid) "
               f"WHERE active AND {_span(d, d + dt.timedelta(days=n))} AND {cond(body.get('dimensionFilter'))} GROUP BY k")
        out += [([c["name"], str(k).zfill(4)], [float(v)]) for k, v in con.execute(sql).fetchall() if v]
    return out


def _cov_range(dr, today, cov):
    try:
        a, b = _day(dr["startDate"], today), _day(dr["endDate"], today)
    except Exception:
        return None
    return (a, b) if a <= b and all(a + dt.timedelta(days=i) in cov for i in range((b - a).days + 1)) else None


def _order(rows, body):
    ob = body.get("orderBys") or []
    dims = [d["name"] for d in body.get("dimensions") or []]; mets = [m["name"] for m in body.get("metrics") or []]
    for o in reversed(ob or [{"metric": {"metricName": mets[0]}, "desc": True}] if mets else []):
        if "metric" in o:
            i = mets.index(o["metric"]["metricName"]); rows.sort(key=lambda r: r[1][i], reverse=bool(o.get("desc")))
        elif "dimension" in o:
            i = dims.index(o["dimension"]["dimensionName"]); num = o["dimension"].get("orderType") == "NUMERIC"
            rows.sort(key=lambda r: (float(r[0][i]) if num and re.fullmatch(r"-?\d+(\.\d+)?", r[0][i]) else r[0][i]), reverse=bool(o.get("desc")))
    off = int(body.get("offset", 0)); lim = int(body.get("limit", 10000))
    return rows[off:off + lim], len(rows)


def _piece(ask_ga4, q):
    """One GA4 piece of a split question -> rows. Dec 13: a piece whose days all ended 3+ days ago (Nov 1-18) has a final answer, so it is kept in
    cache/ga4-cache.json like the report's own final questions and not asked again (splitting had added ~1,200 GA4 questions a run)."""
    from . import ga4_game_lite as G
    key = None
    if G._fin(q):
        key = G._hk("p", q)
        if G._kept(key):
            return [(list(k), list(v)) for k, v in G._KEEP[key]]
    r = ask_ga4(q)
    if not r.ok:
        raise RuntimeError(f"GA4 {r.status_code}: {r.text[:200]}")
    rows = [([v["value"] for v in z.get("dimensionValues", [])], [float(m["value"]) for m in z["metricValues"]]) for z in r.json().get("rows", [])]
    if key and not getattr(r, "placeholder", False):
        G._KEEP_NEW[key] = rows
    return rows


def _split(body, today, ask_ga4):
    """A question whose days are partly old-clock days saved here: when every answer row belongs to one day (a "date" dimension) or the
    numbers simply add up (eventCount only), the saved days come from raw events and the rest from GA4, then the rows are put together."""
    dims = [d["name"] for d in body.get("dimensions") or []]; mets = [m["name"] for m in body.get("metrics") or []]
    drs = body.get("dateRanges") or []
    if len(drs) != 1 or not mets or not ("date" in dims or set(mets) == {"eventCount"}) or body.get("metricFilter"):
        return None
    try:
        a, b = _day(drs[0]["startDate"], today), _day(drs[0]["endDate"], today)
    except Exception:
        return None
    cov = covered(); days = [a + dt.timedelta(days=i) for i in range((b - a).days + 1)]
    mine = [d for d in days if d in cov]
    if not mine or len(mine) == len(days):
        return None
    # Guy, Dec 18 ("fix them": today's wins 74 on the page, 115 in the check): a week or month range is saved days, then 2-3 days not final
    # yet, then today (saved, streaming). That gap sent the whole question to GA4, whose today lags the stream by ~30 wins in the morning.
    # Each run of days now goes to its own source: saved runs from raw events, the days between from GA4, added up as before.
    runs_, cur = [], None
    for d in days:
        k = d in cov
        if cur and cur[0] == k:
            cur[2] = d
        else:
            cur = [k, d, d]; runs_.append(cur)
    rows = []
    for k, x, y in runs_:
        if k:
            rows += run(body, x, y)
        else:
            q = {**body, "dateRanges": [{"startDate": x.isoformat(), "endDate": y.isoformat()}], "limit": 100000}
            q.pop("offset", None); q.pop("orderBys", None)
            rows += _piece(ask_ga4, q)
    if "date" not in dims:   # eventCount only: add the two parts up per row
        t = {}
        for k, v in rows:
            t[tuple(k)] = [p + q for p, q in zip(t.get(tuple(k), [0] * len(v)), v)]
        rows = [(list(k), v) for k, v in t.items()]
    return rows


def report(body, today, ask_ga4=None):
    """One runReport body -> GA4-shaped JSON from raw events, or None when any of its days isn't an old-clock day saved here."""
    if not os.path.isdir(RAW):
        return None
    if "cohortSpec" in body:
        return None   # Dec 12: cohort counts didn't match GA4's on its own clock (26 vs 27 players); not used by the report, so GA4 answers them
    else:
        drs = body.get("dateRanges") or []
        if len(drs) > 1:
            rows = _multi(body, today, ask_ga4)
            if rows is None:
                return None
            ab = None
        elif len(drs) != 1:
            return None
        else:
            ab = _cov_range(drs[0], today, covered())
        if len(drs) > 1:
            pass
        elif ab:
            rows = run(body, *ab)
        else:
            rows = _split(body, today, ask_ga4) if ask_ga4 else None
            if rows is None:
                return None
    rows = [r for r in rows if any(float(m or 0) for m in r[1])]   # Dec 16: GA4 leaves out rows whose numbers are all 0 (versions/first days with 0 players)
    rows, total = _order(rows, body)
    return {"rows": [{"dimensionValues": [{"value": v} for v in r[0]], "metricValues": [{"value": str(int(m)) if float(m).is_integer() else str(m)} for m in r[1]]} for r in rows],
            "rowCount": total, "metadata": {"timeZone": TZ, "dataSource": "raw-eastern"}}


def _multi(body, today, ask_ga4):
    """Several date ranges in one question (GA4 adds a last "dateRange" dimension = the range's name). Dec 13: these went to GA4 whole, so a
    card (several periods per question) and its data check (one period) read different sources: GA4 shows custom fields like first_try only
    from the day each was registered, the raw events have them from the start (month wins 601 vs 1,339). Each range is answered here (or
    split), a range with no saved day is asked of GA4 alone; a range that touches saved days but can't be split sends the whole question to GA4."""
    cov = covered(); rows = []
    for i, dr in enumerate(body["dateRanges"]):
        nm = dr.get("name") or f"date_range_{i}"
        one = {**body, "dateRanges": [{"startDate": dr["startDate"], "endDate": dr["endDate"]}], "limit": 100000}
        one.pop("offset", None); one.pop("orderBys", None)
        try:
            a, b = _day(dr["startDate"], today), _day(dr["endDate"], today)
        except Exception:
            return None
        if not any(a + dt.timedelta(days=k) in cov for k in range((b - a).days + 1)):
            if not ask_ga4:
                return None
            got = _piece(ask_ga4, one)
        else:
            ab = _cov_range(one["dateRanges"][0], today, cov)
            got = run(one, *ab) if ab else (_split(one, today, ask_ga4) if ask_ga4 else None)
            if got is None:   # Guy, Dec 19 ("0 active players but there's a win rate"): a range that can't be split (players over the month) sent the
                if not ask_ga4:   # WHOLE question to GA4, so Today's players came from GA4 (0 until its count catches up) while the data check read raw (5).
                    return None   # Now only that range is asked of GA4; the other ranges (Today) stay on raw, same as each period's own check.
                got = _piece(ask_ga4, one)
        rows += [(k + [nm], v) for k, v in got]
    return rows


def funnel_report(body, today):
    drs = body.get("dateRanges") or []
    if not os.path.isdir(RAW) or len(drs) != 1 or not body.get("funnel") or body["funnel"].get("isOpenFunnel"):
        return None
    ab = _cov_range(drs[0], today, covered())
    if not ab:
        return None
    st = body["funnel"]["steps"]
    if any(x.get("isDirectlyFollowedBy") or x.get("withinDurationFromPriorStep") for x in st):
        return None
    n = funnel([x.get("filterExpression") for x in st], *ab)
    return {"funnelTable": {"rows": [{"dimensionValues": [{"value": f"{i + 1}. {x.get('name', '')}"}], "metricValues": [{"value": str(v)}]} for i, (x, v) in enumerate(zip(st, n))]},
            "metadata": {"timeZone": TZ, "dataSource": "raw-eastern"}}


class Answer:
    ok, status_code = True, 200

    def __init__(self, j):
        self._j = j; self.text = json.dumps(j)[:2000]

    def json(self):
        return self._j

    def raise_for_status(self):
        pass


ASKED = {"raw": 0}
FALLBACK = []   # Dec 13: questions that touch saved old-clock days but went to GA4 (their numbers are on the old clock): (reason, body)


def _miss(body, today, why):
    if handles(body):
        FALLBACK.append((why, body))


def _one(body, today, ask, note=True):
    try:
        j = report(body, today, ask)
    except NotImplementedError as e:
        if note:
            _miss(body, today, str(e))
        return None
    if j is None and note:
        _miss(body, today, "shape (cohort / range can't be split)")
    return j


def answer(url, body, post_rest):
    """GA4 Data API call -> the raw-event answer where every day asked is an old-clock day saved here, else None (ask GA4).
    batchRunReports: questions answered here are filled in and the rest are asked of GA4 in one batch (post_rest(body))."""
    if os.environ.get("RAW_EASTERN") == "off" or not isinstance(body, dict):
        return None
    today = dt.datetime.now(dt.timezone.utc).astimezone(__import__("zoneinfo").ZoneInfo(TZ)).date()
    try:
        if url.endswith(":runFunnelReport"):
            try:
                j = funnel_report(body, today)
                if j is None:
                    _miss(body, today, "funnel shape")
            except NotImplementedError as e:
                j = None; _miss(body, today, str(e))
            if j is not None:
                ASKED["raw"] += 1
                return Answer(j)
            return None
        if url.endswith(":runReport"):   # Dec 13: as a batch of one, so its GA4 pieces go together in one call
            burl = url[: -len(":runReport")] + ":batchRunReports"
            r = answer(burl, {"requests": [body]}, lambda b: post_rest(b, burl))
            if r is None or not r.ok:
                return r
            return Answer(r.json()["reports"][0])
        if url.endswith(":batchRunReports"):
            # Dec 13: GA4 pieces of split questions used to go one per call (~2.6x the calls). Pass 1 notes every piece GA4 must answer
            # (placeholder answers, nothing kept), then the pieces and the questions raw can't answer go to GA4 together, 5 per batch call,
            # then pass 2 puts the answers together (raw SQL answers are reused from pass 1).
            reqs = body.get("requests") or []
            need = {}
            def rec(q):
                need.setdefault(json.dumps(q, sort_keys=True), q); a = Answer({"rows": []}); a.placeholder = True; return a
            first = [_one(b, today, rec, note=False) for b in reqs]
            if not any(m is not None for m in first):
                return None
            rest = [b for b, m in zip(reqs, first) if m is None]
            for b in rest:
                _miss(b, today, "shape (cohort / range can't be split)")
            asks = list(need.values()) + rest; got = []
            for i in range(0, len(asks), 5):
                r = post_rest({**body, "requests": asks[i:i + 5]})
                if not r.ok:
                    return r
                got += list(r.json().get("reports", []))
            ans = {json.dumps(q, sort_keys=True): Answer(rep) for q, rep in zip(need.values(), got)}
            restrep = got[len(need):]
            mine = [_one(b, today, lambda q: ans[json.dumps(q, sort_keys=True)], note=False) if m is not None else None for b, m in zip(reqs, first)]
            ASKED["raw"] += sum(m is not None for m in mine)
            return Answer({"reports": [m if m is not None else restrep.pop(0) for m in mine], **({} if rest else {"metadata": {"dataSource": "raw-eastern"}})})
    except NotImplementedError:
        return None
    return None


def streamed(day):
    """True while this day is answered from its streaming table (see covered())."""
    return day in _LIVEDAYS and day in covered()


def sessions_day(flt, day):
    """Guy, Dec 22 ("sessions and time per session are missing. Fix it"): Google Analytics posts a day's sessions hours late, so the two
    Firebase session cards read "-" every morning. One streamed day from the raw events, the way Firebase counts them: a session = one
    ga_session_id of one player, time = engagement_time_msec, players = active players. Rows of (first day YYYYMMDD, sessions, seconds, players).
    Dec 19-21 raw vs GA4 (all devices): sessions 109/97/80 vs 114/110/78, seconds 35,668/23,451/23,085 vs 35,923/27,216/21,234. [] when the day isn't here."""
    try:
        con = _db()
        if day.strftime("%Y%m%d") not in _DB[1]:
            return []
        sid = _param("ep", "ga_session_id"); eng = _param("ep", "engagement_time_msec")
        sql = (f"SELECT strftime({_FT}, '%Y%m%d') d0, count(DISTINCT CASE WHEN {sid} <> '(not set)' THEN uid || '-' || {sid} END), "
               f"coalesce(sum(try_cast({eng} AS BIGINT)), 0) / 1000.0, count(DISTINCT CASE WHEN active THEN uid END) "
               f"FROM ev WHERE {_span(day, day)} AND {cond(flt)} GROUP BY 1")
        return [(str(r[0]), int(r[1] or 0), int(r[2] or 0), int(r[3] or 0)) for r in con.cursor().execute(sql).fetchall()]
    except Exception as x:
        print(f"raw sessions for {day} skipped: {type(x).__name__}: {str(x)[:160]}", flush=True)
        return []


def player_versions(flt, a, b):
    """Guy, Dec 31 2026 (players by the version they are on now): [(first day YYYYMMDD, [versions])] of every active player seen on two or more
    versions in Eastern days a..b, from the raw events. None when a day of a..b isn't here."""
    con = _db()
    if a < FIRST or any((a + dt.timedelta(days=i)).strftime("%Y%m%d") not in _DB[1] for i in range((b - a).days + 1)):
        return None
    sql = (f"SELECT min(c_firstday), list(DISTINCT c_ver) FROM ev WHERE active AND {_span(a, b)} AND {cond(flt)} GROUP BY uid HAVING count(DISTINCT c_ver) > 1")
    return [(str(r[0]), list(r[1])) for r in con.cursor().execute(sql).fetchall()]


def handles(body):
    """True when every date range of this question (or any question of a batch) is answered here: its saved GA4 answer can't be reused."""
    try:
        today = dt.datetime.now(dt.timezone.utc).astimezone(__import__("zoneinfo").ZoneInfo(TZ)).date(); cov = covered()
        bs = body.get("requests") or [body]
        def touches(d):   # any saved old-clock day in the range: its old saved GA4 answer can't be reused
            try:
                a, b = _day(d["startDate"], today), _day(d["endDate"], today)
            except Exception:
                return False
            return any(a + dt.timedelta(days=i) in cov for i in range((b - a).days + 1))
        return any(any(touches(d) for d in b.get("dateRanges") or []) for b in bs)
    except Exception:
        return False
