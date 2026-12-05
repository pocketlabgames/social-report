"""Guy, Dec 5 ("How often could social report refresh ... without an issue?" / "Yes"): measure Google Analytics token use.
Every GA4 question asks Google to return its quota with the answer (returnPropertyQuota). This adds up the tokens each step used
and keeps the latest "left this hour / left today" figures, then prints one line per step. Questions and answers are unchanged."""
import threading

_LOCK = threading.Lock()
USED = {"tokens": 0, "asked": 0, "hour_left": None, "day_left": None, "proj_hour_left": None, "day_start": None}


def _note(q):
    if not q:
        return
    with _LOCK:
        USED["tokens"] += (q.get("tokensPerProjectPerHour") or q.get("tokensPerDay") or {}).get("consumed", 0) or 0
        for k, f in (("hour_left", "tokensPerHour"), ("day_left", "tokensPerDay"), ("proj_hour_left", "tokensPerProjectPerHour")):
            v = (q.get(f) or {}).get("remaining")
            if v is not None:
                USED[k] = v if USED[k] is None else min(USED[k], v)   # several at once: keep the lowest
                if k == "day_left" and USED["day_start"] is None:
                    USED["day_start"] = v + ((q.get(f) or {}).get("consumed") or 0)


def post(s, url, json=None, **k):
    """Same as s.post(url, json=...) for a GA4 Data API call, plus the token count."""
    if isinstance(json, dict):
        if "requests" in json:
            json = {**json, "requests": [{**b, "returnPropertyQuota": True} for b in json["requests"]]}
        else:
            json = {**json, "returnPropertyQuota": True}
    r = s.post(url, json=json, **k)
    try:
        if r.ok:
            j = r.json()
            with _LOCK:
                USED["asked"] += 1
            if "reports" in j:
                for rep in j.get("reports", []):
                    _note(rep.get("propertyQuota"))
            else:
                _note(j.get("propertyQuota"))
    except Exception:
        pass
    return r


def line(step):
    u = USED
    return (f"GA4 TOKENS {step}: used {u['tokens']} in {u['asked']} calls; left this hour: project {u['proj_hour_left']} of 14,000, "
            f"property {u['hour_left']} of 40,000; left today {u['day_left']} of 200,000"
            + (f" (today's count fell {u['day_start'] - u['day_left']} during this step)" if u['day_start'] is not None and u['day_left'] is not None else ""))
