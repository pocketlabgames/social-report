"""Game stats cards and pop-ups, Dec 31 2026 (Guy: "make all suggested updates and changes").
social_report.game_section() still counts every number (the tuples value, name, facts, full table, table title); this file draws them: shorter card
text, the change from the days before, one plain sentence + a chart in the pop-up, the full table behind "Show the numbers", four groups of cards.
Charts travel as small JSON (<i class='gc' data-c>) and are drawn in the browser when a pop-up opens, so 200+ card sets stay light.
Before this: git tag backup-dec31-game-stats-before-review."""
import datetime as dt, html, json, os

e = html.escape
TL, PU, GO, GY = 0, 1, 2, 3   # series colors, see JS
GROUPS = [("Players", ["Active players", "New players", "Returning players", "US players", "Deletions"]),
          ("Coming back", ["Day-1 return", "Day-7 return", "Full reminders", "Opens per player per day"]),
          ("Playing", ["Win rate", "Typical furthest level", "Reached level 10 on day one", "Avg session", "Super Stir / Solve uses", "Turned free color pack off"]),
          ("Money", ["Ad views per player", "Reward videos watched", "Purchases", "Shares"])]
MAXOPEN = 3600   # Apple rows averaging over an hour per open are left out (Dec 25: one device, 3 opens, 22 hours, read 4.1 min instead of 2.0)
ok_open = lambda opens, secs: not opens or secs / opens <= MAXOPEN
D = lambda s: dt.date.fromisoformat(s if "-" in s else f"{s[:4]}-{s[4:6]}-{s[6:]}")
span = lambda a, b: [(D(a) + dt.timedelta(days=i)).isoformat() for i in range((D(b) - D(a)).days + 1)] if a and b else []
back = lambda s, n: (D(s) - dt.timedelta(days=n)).isoformat()
PH = {"today": "today", "yest": "yesterday", "d3": "in the last 3 days", "d7": "in the last 7 days", "month": "this month", "last": "last month"}
PV = {"yest": "the day before", "d3": "the 3 days before", "d7": "the 7 days before", "month": "last month"}
pc = lambda a, b, n=0: f"{a / b * 100:.{n}f}%" if b else "—"
pl = lambda n, w="player": f"{n:,} {w}{'' if n == 1 else 's'}"
RW = {"out_of_moves": "Out of moves", "double_coins": "Double Bucks after a win", "login_double": "Daily Lab Supplies ×2", "spin": "Daily Spin", "restart": "Restart",
      "double_coins_bonus": "Double Bucks after a bonus round", "quiet_moves": "+Moves button on the board", "coin_video": "Bucks for a video", "dead_end": "Dead end", "": "Offer not sent", "(not set)": "Offer not sent"}


def ch(**k):
    return "<i class='gc' data-c='" + json.dumps(k, separators=(",", ":"), ensure_ascii=False).replace("&", "&amp;").replace("<", "&lt;").replace("'", "&#39;") + "'></i>"
say = lambda s: f"<p class='gsay'>{s}</p>"
sec = lambda s: f"<p class='cmsec'>{s}</p>"
note = lambda s: f"<p class='cmne'>{s}</p>"
hb = lambda rows, mx=None: ch(t="h", r=rows, **({"m": mx} if mx else {}))
stk = lambda rows: ch(t="s", r=rows)


def moved(now, was, when, fmt):
    """', up from 72 the 7 days before' + (card line, direction)"""
    a, b = fmt(now), fmt(was)
    d = 0 if a == b else 1 if now > was else -1
    return (f", the same as {when}" if not d else f", {'up' if d > 0 else 'down'} from {b} {when}"), d


class Cards:
    """One per page. c: the numbers game_section already has."""
    def __init__(self, G, money, installs, usage, inview, purch, today, late=0, us_first=None, rcdays=()):
        self.G, self.M, self.I, self.AU, self.inview, self.purch, self.today, self.us_first = G, money, installs, usage, inview, purch, today.isoformat(), us_first
        self.T, self.R = G.get("tiles") or {}, G.get("periods") or {}
        dy = {d: [v.get("players", 0), v.get("fresh", 0)] for d, v in (G.get("daily") or {}).items() if v.get("players")}
        for p in ("today", "yest"):   # the same number as the card (one metric, one number)
            n = self.b("all", p).get("players")
            d = (self.R.get(p) or [None])[0]
            if d and n:
                x = dy.setdefault(d, [0, 0]); x[0] = max(n, x[1])
                if p == "today":
                    x[0] += late; x[1] += late
        self.dd = {"all": dy, **{k: v for k, v in (G.get("vdaily") or {}).items()}}
        self._rows = {}

    def b(self, view, per, who="all"):
        return (self.T.get(view) or {}).get(per + "|" + who) or {}

    def days(self, per):
        return span(*(self.R.get(per) or [None, None]))

    def full(self, per):   # complete days only, so a half-finished today never looks like a drop
        q = self.days(per)
        return [d for d in q if d != self.today] or q

    def prev(self, per):
        if per == "month":
            return self.days("last")
        if per not in PV:
            return []
        q = self.days(per)
        return span(back(q[0], len(q)), back(q[0], 1)) if q else []

    def rows(self, view, k):   # {start day: [new players, did it]} from every period's rows
        if (view, k) not in self._rows:
            o = {}
            for p in ("last", "month", "d7", "d3", "yest", "today"):
                for x in self.b(view, p).get(k) or []:
                    o[D(x[0]).isoformat()] = x[1:]
            self._rows[(view, k)] = o
        return self._rows[(view, k)]

    def share(self, view, per):
        """Returning players on an average day, % (None until the daily counts are there)."""
        d = self.dd.get(view) or {}
        a = [d[x] for x in self.days(per) if x in d and d[x][0]]
        n = sum(x[0] for x in a)
        return (n - sum(x[1] for x in a)) / n * 100 if n else None

    def share_of(self, view, ds):
        d = self.dd.get(view) or {}; a = [d[x] for x in ds if x in d]; n = sum(x[0] for x in a)
        return (n - sum(x[1] for x in a)) / n * 100 if n else None

    def window(self, per, have):   # days to draw: the chosen ones; a 1- or 3-day choice gets the 7 days up to it
        q = self.days(per)
        if 0 < len(q) < 7:
            q = span(back(q[-1], 6), q[-1])
        return [d for d in q if have(d)]

    def lab(self, d, n):
        x = D(d)
        return x.strftime("%a %-d") if n <= 7 else f"{x.month}/{x.day}"

    # ---- cards
    def active(self, view, per, who, x, B):
        new = who == "new"; nd = {d: [v[0], 0] for d, v in self.rows(view, "nd").items()} if new else None
        dd = nd if new else self.dd.get(view) or {}
        get = lambda ds: [dd[d][0] for d in ds if d in dd]
        f, pv = get(self.full(per)), get(self.prev(per)); w = "new players" if new else "players"
        o, cmp_ = "", None
        if f and per != "today":
            a = sum(f) / len(f); one = len(self.days(per)) == 1
            t, d = moved(a, sum(pv) / len(pv), PV.get(per), lambda v: f"{v:,.0f}") if pv and len(pv) >= len(f) else ("", None)
            o = say(f"<b>{a:,.0f} {w}{'' if one else ' a day'}</b>{' ' + PH[per] if one else ''}{t}.")
            if t or not one:
                cmp_ = ((f"was {sum(pv) / len(pv):,.0f} {PV[per]}" if one else f"{a:,.0f} a day" + (f", was {sum(pv) / len(pv):,.0f}" if t else "")), d or 0)
        elif per == "today":
            o = say(f"<b>{x[0]} {w} today</b> so far.")
        q = self.window(per, lambda d: d in dd)
        if q:
            sel = set(self.days(per))
            o += ch(t="b", r=[[self.lab(d, len(q)), dd[d][0] if new else [dd[d][0] - dd[d][1], dd[d][1]], "", int(d in sel)] for d in q], f="n", **({} if new else {"s": ["Returning that day", "First day"]}))
        by = B.get("curver") or B.get("byver") or {}
        vt = lambda s: tuple(int(p) if p.isdigit() else 0 for p in s.split("."))
        if view == "all":
            g, used = [], set()
            for v in reversed(list((self.G.get("vx") or {}).values())):
                c = sum(by.get(k, 0) for k in v.get("vers", [])); used |= set(v.get("vers", []))
                if c: g.append([v["label"], c])
            rest = sum(c for k, c in by.items() if k not in used)
        else:
            g, rest = [[k, c] for k, c in sorted(by.items(), key=lambda z: vt(z[0]), reverse=True) if c], 0
        rest += sum(c for _, c in g[5:])
        if g:
            o += sec("Players by version") + hb([[k, c, f"{c:,}"] for k, c in g[:5]] + ([["Older", rest, f"{rest:,}", "", GY]] if rest else []))
            if view == "all" and not B.get("curver"):
                o += note("Someone who updated during these days is in both groups.")
        ret = B.get("back"); sm = x[2] if new or ret is None else x[2].replace(" new", f" new · {ret:,} returning", 1)
        return x[0], sm, cmp_, ("New players" if new else "Active players"), o

    def weeks(self, r, end, n=6):   # full 7-day blocks ending with the last complete start day
        ks = [d for d in sorted(r) if d <= end]; o = []
        for j in range(n, 0, -1):
            q = ks[len(ks) - 7 * j:len(ks) - 7 * (j - 1)] if len(ks) >= 7 * j else []
            a, b = sum(r[k][0] for k in q), sum(r[k][1] for k in q)
            if q and a:
                o.append([f"{D(q[0]).month}/{D(q[0]).day}–{D(q[-1]).month}/{D(q[-1]).day}", round(b / a * 100, 1), f"{b} of {a}"])
        return o

    def rate(self, view, per, x, B, k, title, did, mark=None, daily=True, dec=1):
        """Day-1 return, Day-7 return, level 10 on day one"""
        r = self.rows(view, k + "d"); sel = [D(z[0]).isoformat() for z in B.get(k + "d") or []]
        nw, it = sum(r[d][0] for d in sel if d in r), sum(r[d][1] for d in sel if d in r)
        small = x[2].rsplit(" · ", 1)[0] if k in ("d1", "d7") and x[2].count(" · ") == 2 else x[2]
        if not nw:
            return x[0], small, None, title, say("No new players to count yet.")
        v = it / nw * 100; fm = lambda z: f"{z:.{dec}f}%"
        q = span(back(min(sel), len(sel)), back(min(sel), 1)); pn = sum(r[d][0] for d in q if d in r); pi = sum(r[d][1] for d in q if d in r)
        t, cmp_ = "", None
        if per != "today" and pn >= 15 and all(d in r for d in q):
            t, d = moved(v, pi / pn * 100, "the day before" if len(sel) == 1 else f"the {len(sel)} days before", fm); cmp_ = (f"was {fm(pi / pn * 100)}", d)
        o = say(f"<b>{fm(v)} {did}</b>{t}." + (" Still counting." if per == "today" else ""))
        end = max((D(z[0]).isoformat() for z in self.b(view, "d7").get(k + "d") or []), default=self.today)
        wk = self.weeks(r, end, 7 if not daily else 6)
        bar = lambda d, n: [self.lab(d, n), round(r[d][1] / r[d][0] * 100, 1), f"{r[d][1]} of {r[d][0]}", int(r[d][1] / r[d][0] * 100 >= mark if mark else d in sel)]
        ref = {"ref": [mark, f"{mark}% = good"]} if mark else {}
        if daily or len(wk) < 2:
            q = sorted(sel) if len(sel) >= 7 else [d for d in span(back(max(sel), 6), max(sel)) if d in r]
            q = [d for d in q if r.get(d, [0])[0]]
            o += ch(t="b", r=[bar(d, len(q)) for d in q], f="p0", **ref)
        if len(wk) >= 2:
            o += (sec("Week by week") if daily else "") + ch(t="b", r=[z + [int(z[1] >= mark) if mark else 1] for z in wk], f="p0" if daily else "p1", h=110 if daily else 150, **ref)
        o += note(("Solid bars reached your 25% marker. " if mark else "") + "Dates = the day they first played." + (" Likely range for these players: " + x[2].rsplit(" · ", 1)[1].replace("likely ", "") + "." if small != x[2] else ""))
        return x[0], small, cmp_, title, o

    def returning(self, view, per, x):
        A = self.b(view, per); k, w = A.get("back"), A.get("other", 0); s = self.share(view, per)
        if k is None or s is None:
            return x[0], x[2], None, "Returning players", ""
        pv = self.share_of(view, self.prev(per)) if view == "all" or min(self.dd[view]) <= (self.prev(per) or [""])[0] else None; one = len(self.days(per)) == 1
        cur = self.share_of(view, self.full(per))
        t, d = moved(cur, pv, PV.get(per), lambda z: f"{z:.0f}%") if pv is not None and cur is not None else ("", 0)
        dd = self.dd[view]; end = self.days(per)[-1]; n = max(14, len(self.days(per))); q = [z for z in span(back(end, n - 1), end) if z in dd and dd[z][0]]; sel = set(self.days(per))
        o = say(f"<b>{s:.0f}% of players {'were' if one else 'on an average day are'} returning</b>{t}.")
        o += ch(t="b", r=[[self.lab(z, 14), round(self.share_of(view, [z])), f"{dd[z][0] - dd[z][1]} of {dd[z][0]}", int(z in sel)] for z in q], f="p0", ns=1)
        o += (note("Solid bars = the days you picked.") if any(z not in sel for z in q) else "") + sec("Different players, " + PH[per].replace("in the ", "")) + stk([["returning", k, TL], ["new", w, PU], ["opened it, never started level 1", max(0, A.get("players", 0) - k - w), GY]])
        return x[0], f"{pl(k)} came back" + ("" if one else " at least once"), (f"was {pv:.0f}%", d) if t else None, "Returning players", o

    def us(self, view, per, x):
        A = self.b(view, per); u = A.get("us")
        if not u:
            return x[0], x[2], None, "US players", ""
        if not A.get("players"):
            return x[0], x[2], None, "US players", say("No players yet.")
        o = say(f"<b>{pl(u[0], 'US player')}</b> {PH[per]}, {pc(u[0], A.get('players', 0), 1)} of everyone. {u[1]:,} had played before.") + sec("US share of all players")
        r = []
        for p, n in (("last", None), ("month", None), (per, "These days")):
            if p in ("last", "month") and n: continue
            z = self.b(view, p); v, a = (z.get("us") or [0, 0])[0], z.get("players", 0)
            if a and z.get("us") is not None: r.append([n or D(self.R[p][0]).strftime("%B"), round(v / a * 100, 1), pc(v, a, 1), f"{v:,} of {a:,}"])
        o += hb(r)
        if self.us_first:
            o += sec(f"By state, all players since {D(self.us_first).strftime('%b %-d')}") + "<i class='gus'></i>"
        return x[0], x[2], None, "US players", o

    def win(self, x, B, M=None):
        L, KN, TN = {}, {"easy": "Easy", "normal": "Normal", "hard": "Hard", "super": "Super Hard"}, {"ice": "Ice", "mystery": "Mystery", "recipe": "Recipe", "lock": "Lock"}
        bad = ("skip", "", "(not set)")
        def tally(src, names):
            o = {v: [0, 0] for v in names.values()}
            for k, c in (src or {}).items():
                a, oc = k.split("|")[0], k.rsplit("|", 1)[-1]
                if a in names and oc not in bad: z = o[names[a]]; z[1] += c; z[0] += c * (oc == "win")
            return o
        for k, c in (B.get("winlv") or {}).items():
            l, oc = k.rsplit("|", 1)
            if l.isdigit() and int(l) > 0 and oc not in bad: z = L.setdefault(int(l), [0, 0]); z[1] += c; z[0] += c * (oc == "win")
        if not L:
            return x[0], x[2], None, "Win rate", say("No tries yet.")
        oc = B.get("outcome") or {}; tw, tt = oc.get("win", 0), sum(c for k, c in oc.items() if k not in bad)
        row = lambda n, z, w="tries": [n, round(z[0] / z[1] * 100, 1), pc(*z), f"{z[0]:,} of {z[1]:,} {w}"]
        big = [z for z in L.items() if z[1][1] >= 20]; hard = [z for z in sorted(big, key=lambda z: z[1][0] / z[1][1]) if z[1][0] / z[1][1] < .9][:5]
        o = "<section class='gtb' data-n='By level'>"
        o += say(f"<b>Level {hard[0][0]} is the hardest</b>: {pl(hard[0][1][0], 'win')} in {hard[0][1][1]:,} tries." if hard else f"<b>{pc(tw, tt)} of tries were won.</b>")
        lv = sorted(L)[:25]
        o += ch(t="b", r=[[str(l), round(L[l][0] / L[l][1] * 100), f"{L[l][0]} of {L[l][1]} tries", int(L[l][0] / L[l][1] < .6)] for l in lv], f="p0", nl=1, ns=1) + note(f"Share of tries won, levels {lv[0]} to {lv[-1]}. Solid = under 60%.")
        if hard: o += sec("Hardest levels") + hb([row(f"Level {l}", z) for l, z in hard], 100) + note("Levels with 20 or more tries.")
        o += "</section><section class='gtb' data-n='By type'>"
        k1, k2 = [row(n, z) for n, z in tally(B.get("winkd"), KN).items() if z[1]], [row(n, z) for n, z in tally(B.get("winty"), TN).items() if z[1]]
        o += (sec("Difficulty") + hb(k1, 100) if k1 else "") + (sec("Special levels") + hb(k2, 100) if k2 else "") + ("" if k1 or k2 else note("Nothing yet."))
        o += "</section><section class='gtb' data-n='Bonus rounds'>"
        bn = tally(B.get("bonus"), {"cork_frenzy": "Cork Frenzy", "bubble_burst": "Bubble Burst", "speed_round": "Beaker Blitz", "slide_round": "Slide & Solve", "scratch_ticket": "Scratch-Off"})
        o += hb([row(n, z, "rounds") if z[1] else [n, 0, "—", "not played yet"] for n, z in sorted(bn.items(), key=lambda z: (not z[1][1], -(z[1][0] / z[1][1] if z[1][1] else 0)))], 100) + note("Bonus rounds don't count in the win rate.") + "</section>"
        sm = x[2].split(" · ")[0]
        return x[0], (sm + " in the end" if "levels won" in sm and "first" not in sm else sm) + (f" · {pc(tw, tt)} of single tries" if "levels won" in sm else ""), None, "Win rate", o

    def far(self, x, B):
        g = B.get("grp") or []
        if not g or not g[0]:
            return x[0], x[2], None, "How far players get", say("No players yet.")
        GB = [1, 6, 11, 16, 21, 31, 51, 101]; g = (g + [0] * 8)[:8]
        dr = [(1 - g[k + 1] / g[k]) if g[k] >= 20 else -1 for k in range(7)]; w = max(range(7), key=lambda k: dr[k])
        o = say(f"<b>{pc(g[1], g[0])} reached level 6 and {pc(g[2], g[0])} reached level 11.</b>" + (f" The biggest drop is between levels {GB[w]} and {GB[w + 1]}." if dr[w] > 0 else ""))
        return x[0], x[2], None, "How far players get", o + hb([[f"Reached level {a}", g[k], pc(g[k], g[0]), pl(g[k])] for k, a in enumerate(GB) if g[k] or k < 3], g[0])

    def adf(self, ds):
        o = {}
        for d in ds:
            for f, (u, c) in ((self.M.get(d) or {}).get("adf") or {}).items():
                z = o.setdefault("r" if f == "rewarded" else "i", [0.0, 0]); z[0] += u; z[1] += c
        return o.get("r") or [0.0, 0], o.get("i") or [0.0, 0]

    def ads(self, view, per, who, x, B, inc):
        whole = view == "all" and who != "new"; kd = B.get("kind") or {}
        if whole: (ru, rc), (iu, ic) = self.adf(self.days(per))
        else: ru, iu, rc, ic = inc.get("rewarded", 0), sum(v for k, v in inc.items() if k != "rewarded"), kd.get("rewarded", 0), sum(v for k, v in kd.items() if k != "rewarded")
        rc, ic, tot = int(rc), int(ic), ru + iu
        if not rc + ic:
            return x[0], x[2], None, "Ad views", say("No ads shown yet.")
        cmp_, t = None, ""
        if whole and per != "today":
            f, p = self.full(per), self.prev(per); a = sum(z[0] for z in self.adf(f)) / len(f); b = sum(z[0] for z in self.adf(p)) / len(p) if p else 0
            if b:
                one = len(f) == 1; t, d = moved(a, b, PV[per], lambda v: f"${v:,.2f}"); cmp_ = (("" if one else f"${a:,.2f} a day, ") + f"was ${b:,.2f}", d)
                t = f" {'That is' if one else 'Income per day:'} ${a:,.2f}{t}."
        o = say((f"<b>{'Reward videos' if ru >= iu else 'Ads between levels'} bring in {pc(max(ru, iu), tot)} of the income</b>: ${max(ru, iu):,.2f} of ${tot:,.2f}." if tot else "<b>No income yet.</b>") + t)
        if whole:
            q = self.window(per, lambda d: (self.M.get(d) or {}).get("adf")); sel = set(self.days(per))
            if q: o += sec("Ads shown per day") + ch(t="b", r=[[self.lab(d, len(q)), [int(z[1]) for z in self.adf([d])], "", int(d in sel)] for d in q], f="n", s=["Reward videos", "Between levels"])
        o += sec("Income by type") + hb([["Reward videos", round(ru, 4), f"${ru:,.2f}", f"{rc:,} shown" + (f" · ${ru / rc * 1000:,.2f} per 1,000" if rc else "")], ["Between levels", round(iu, 4), f"${iu:,.2f}", f"{ic:,} shown" + (f" · ${iu / ic * 1000:,.2f} per 1,000" if ic else ""), PU]])
        return x[0], x[2] + f" · ${tot:,.2f}", cmp_, "Ad views", o + note("From AdMob." if whole else "Views from the game; income = this group's share of AdMob's.")

    def rewards(self, view, per, who, x, B, usd):
        whole = "AdMob count" in x[2]; rt = {}
        for k, v in (B.get("rwtype") or {}).items():
            z = rt.setdefault(RW.get(k) or k.replace("_", " ").capitalize(), [0, 0, 0, 0])
            for i in range(4): z[i] += v[i] if i < len(v) else 0
        n, wu = B.get("players", 0), B.get("watchu", 0); ix = 2 if sum(v[2] for v in rt.values()) else 0; s = sorted((z for z in rt.items() if z[1][ix] or z[1][1]), key=lambda z: (-z[1][ix], -z[1][1])); tot = sum(z[1][ix] for z in s)
        cmp_ = None
        if whole and per != "today":
            f, p = self.full(per), self.prev(per); a = self.adf(f)[0][1] / len(f); b = self.adf(p)[0][1] / len(p) if p else 0
            if b: cmp_ = (("" if len(f) == 1 else f"{a:.0f} a day, ") + f"was {b:.0f}", moved(a, b, "", lambda v: f"{v:.0f}")[1])
        sm = (f"at least {wu:,} of {pl(n)} watched" if wu else "no finished video sent yet") + (f" · ${usd:,.2f}" if usd else "")
        if not tot:
            return x[0], sm, cmp_, "Reward videos", say("No reward videos matched to an offer yet.")
        taken = lambda v: (f"taken {min(100, v[ix] / v[1] * 100):.0f}% of {v[1]:,} offers" if v[1] else "")
        o = say(f"<b>{e(s[0][0])} is the strongest offer</b>: {s[0][1][ix]:,} of the {tot:,} videos matched to an offer.")
        rest = [sum(z[1][i] for z in s[7:]) for i in range(4)]
        o += hb([[k, v[ix], f"{v[ix]:,}", taken(v)] for k, v in s[:7]] + ([["Everything else", rest[ix], f"{rest[ix]:,}", taken(rest), GY]] if rest[ix] or rest[1] else []))
        ms = sorted(((k, v[3]) for k, v in rt.items() if v[3]), key=lambda z: -z[1]); m = sum(c for _, c in ms)
        if m: o += sec("Missed videos") + say(f"<b>{pl(m, 'tap')} got no video.</b> Most: " + ", ".join(f"{e(k)} ({c:,})" for k, c in ms[:2]) + ".")
        return x[0], sm, cmp_, "Reward videos", o

    def supers(self, x, B):
        K = B.get("supk") or {}; g = lambda a: K.get(a, 0); mg = g("super_stir|magic") + g("super_solve|magic")
        st, so = B.get("stir", 0) - g("super_stir|magic"), B.get("solve", 0) - g("super_solve|magic")
        o = say(f"<b>Players used {st + so:,} themselves.</b>" + (f" The game gave {mg:,} more as Magic Super Stirs." if mg else ""))
        C = {"magic": GY, "free": TL, "paid": PU, "video": GO}
        for t, n in (("super_stir", "Super Stir"), ("super_solve", "Super Solve")):
            r = sorted(((k.split("|", 1)[1], c) for k, c in K.items() if k.startswith(t + "|") and c), key=lambda z: -z[1])
            if r:
                kn = {"magic": "given by the game", "pack": "from a pack", "video": "for a video", "daily": "from a daily gift", "": "not sent", "(not set)": "not sent"}
                o += sec(f"{n} · {sum(c for _, c in r):,}") + stk([[kn.get(k, k), c, C.get(k, 4)] for k, c in r])
        return x[0], f"{st:,} Stir · {so:,} Solve" + (f" · {mg:,} more given by the game" if mg else ""), None, "Super Stir and Super Solve", o

    def buys(self, per, x):
        al = sorted(((d, t, u, v) for d, m in self.M.items() for t, (u, v) in ((m or {}).get("prod") or {}).items() if u), reverse=True)
        n = int(str(x[0]).replace(",", "")) if str(x[0]).replace(",", "").isdigit() else 0
        o = say(f"<b>{pl(n, 'purchase') if n else 'No purchases'} {PH[per]}.</b>" + (f" {sum(z[2] for z in al):,} so far, ${sum(z[3] for z in al):,.2f} after Apple's cut." if al else ""))
        sm = x[2]
        if al:
            mo = {}
            for d, t, u, v in al: z = mo.setdefault(d[:7], [0, 0.0]); z[0] += u; z[1] += v
            a, r = D(al[-1][0]).replace(day=1), []
            while a.isoformat()[:7] <= self.today[:7]:
                z = mo.get(a.isoformat()[:7], [0, 0.0]); r.append([a.strftime("%B"), z[0], str(z[0]), f"${z[1]:,.2f}"]); a = (a + dt.timedelta(days=32)).replace(day=1)
            o += hb(r[-6:]) + sec("Latest purchases") + "<table class='cmnt rwtab'><tr class='rwh'><td class='cmnm'>Date</td><td class='cmnm'>Product</td><td class='cmnn'>Proceeds</td></tr>" + "".join(f"<tr><td class='cmnm'>{D(d).strftime('%b %-d')}</td><td class='cmnm'>{e(t)}{f' ×{u}' if u > 1 else ''}</td><td class='cmnn'>${v:,.2f}</td></tr>" for d, t, u, v in al[:8]) + "</table>" + note("Apple's sales report, a day late.")
            sm = f"last one: {al[0][1]}, {D(al[0][0]).strftime('%b %-d')}"
        return x[0], sm, None, "Purchases", o

    def pack(self, view, per, who, x, B):
        P = B.get("pack") or {}; u = P.get("users") or {}; g = lambda p, k: (p.get("users") or {}).get(k, 0)
        Mo = (self.b(view, "month", who).get("pack") or {}); tp = Mo.get("tp") or {}; on, off = tp.get("1|win", 0), tp.get("0|win", 0)
        o = say(f"<b>This month {on:,} of {on + off:,} free-pack wins kept the pack on.</b> {pl(g(Mo, 'off'))} turned it off and {g(Mo, 'shop'):,} opened the shop from it." if on + off else f"<b>{pl(u.get('off', 0))} turned the free pack off</b> {PH[per]}.")
        N = (("off", "Turned it off"), ("on", "Turned it back on"), ("shop", "Opened the shop from it")); mx = max([g(Mo, k) for k, _ in N] + [u.get(k, 0) for k, _ in N] + [1])
        if per != "month": o += sec("Players, " + PH[per].replace("in the ", "")) + hb([[n, u.get(k, 0), f"{u.get(k, 0):,}"] for k, n in N], mx)
        o += sec("Players, this month") + hb([[n, g(Mo, k), f"{g(Mo, k):,}"] for k, n in N], mx)
        return f"{u.get('off', 0):,}", f"{'player' if u.get('off') == 1 else 'players'} · {u.get('on', 0):,} turned it back on · {u.get('shop', 0):,} opened the shop from it", None, "Free color pack", o

    def remind(self, view, per, x, B):
        def q(z):
            rm = z.get("remind") or [0, 0, 0]; return min(z.get("rfull", 0), rm[0]), rm[1], rm[0], (rm + [0, 0])[2]
        f, n, on, off = q(B)
        if not n:
            return x[0], x[2], None, "Reminders", say("No new players yet.")
        o = say(f"<b>{pc(f, n)} of new players turned on full reminders.</b> Quiet ones make no sound or banner.") + stk([["full", f, TL], ["quiet only", on - f, PU], ["turned off", off, GO], ["no answer yet", max(0, n - on - off), GY]])
        r = []
        for p, nm in (("last", None), ("month", None), (per, "These days")):
            a, b = q(self.b(view, p))[:2]
            if b and not (nm and p in ("last", "month")): r.append([nm or D(self.R[p][0]).strftime("%B"), round(a / b * 100, 1), pc(a, b), f"{a:,} of {pl(b, 'new player')}"])
        if len(r) > 1: o += sec("Full reminders over time") + hb(r)
        ref = "last" if per == "month" else "month" if per in ("yest", "d3", "d7") else None; cmp_ = None
        if ref:
            a, b = q(self.b(view, ref))[:2]
            if b and (a, b) != (f, n): cmp_ = (f"{pc(a, b)} {'last month' if ref == 'last' else 'for the whole month'}", moved(f / n * 100, a / b * 100, "", lambda v: f"{v:.0f}")[1])
        return x[0], x[2].rsplit(" · ", 1)[0], cmp_, "Reminders", o

    def apple(self, view, per, who, x, k):
        r = self.R.get(per)
        def one(d, new=who == "new"):
            s = t = u = c = 0
            for z, (a, b, q) in ((self.AU.get(d) or {}).get("s") or {}).items():
                v, dl = z.split("|", 1)
                if self.inview(view, v) and ok_open(a, b) and (not new or (dl and r[0] <= dl <= r[1])): s += a; t += b; u += q
            for z, n in ((self.AU.get(d) or {}).get("d") or {}).items():
                v, dl = z.split("|", 1)
                if self.inview(view, v) and (not new or (dl and r[0] <= dl <= r[1])): c += n
            return s, t, u, c
        add = lambda ds: [sum(z) for z in zip(*[one(d) for d in ds])] or [0, 0, 0, 0]
        have = lambda d: any(one(d))
        q = [d for d in self.days(per) if have(d)]
        if not q:   # Apple hasn't posted these days: the newest two weeks it has
            p = [d for d in sorted(self.AU) if d <= (self.days(per) or [""])[-1] and have(d)][-14:] if who != "new" else []
            if not p:
                return x[0], x[2], None, x[1], say("Nothing to show for these days yet.")
            f = {"o": lambda z: z[0] / z[2] if z[2] else 0, "a": lambda z: z[1] / z[0] / 60 if z[0] else 0, "d": lambda z: z[3]}[k]
            what = {"o": f"{x[0]} sessions per player, from Firebase", "a": f"{x[0]} on screen per session, from Firebase", "d": ""}[k]
            return x[0], x[2], None, {"o": x[1], "a": "Average session", "d": "Deletions"}[k], (say(f"<b>{what}.</b>") if what and x[0] != "—" else "") + sec("Apple's newest days: " + {"o": "opens per player per day", "a": "minutes per open", "d": "deletions"}[k]) + \
                ch(t="b", r=[[self.lab(d, 14), round(f(one(d)), 2)] for d in p], f="n" if k == "d" else "d1", c=PU if k == "d" else TL) + note("Apple posts 2 to 3 days late.")
        p = [d for d in self.prev(per) if have(d)] if who != "new" else []
        val = {"o": lambda z: z[0] / z[2] if z[2] else 0, "a": lambda z: z[1] / z[0] / 60 if z[0] else 0, "d": lambda z: z[3]}[k]
        A, Z = add(q), add(p) if p else None; sel = set(q); dr = ([d for d in span(back(q[0], 7), back(q[0], 1)) if have(d)] if len(q) <= 7 and who != "new" else []) + q
        dsp = D(q[0]).strftime("%b %-d") + ("" if len(q) == 1 else "–" + D(q[-1]).strftime("%-d" if q[0][:7] == q[-1][:7] else "%b %-d"))
        bars = lambda f, fm, **kw: ch(t="b", r=[[self.lab(d, 14), round(f(d), 2), "", int(d in sel)] for d in dr], f=fm, **kw)
        late = note(("Solid bars = the days you picked. " if any(d not in sel for d in dr) else "") + "Apple posts 2 to 3 days late.")
        if k == "d":
            a = A[3] / len(q); b = Z[3] / len(p) if p else None; dl = sum(self.I.get(d) or 0 for d in q) if view == "all" and who != "new" else None
            o = say(f"<b>{a:.0f} deletion{'' if f'{a:.0f}' == '1' else 's'} a day</b>{moved(a, b, PV[per], lambda v: f'{v:.0f}')[0] if p else ''}." + (f" Downloads: {dl / len(q):.0f} a day." if dl else "")) + sec("Deletions per day") + bars(lambda d: one(d)[3], "n", c=PU, h=100)
            if dl: o += sec("Downloads per day") + bars(lambda d: self.I.get(d) or 0, "n", h=100)
            return x[0], (f"{dl:,} downloads in the same days · Apple, {dsp}" if dl else x[2]), (f"{a:.0f} a day, was {b:.0f}", 0) if p else None, "Downloads and deletions" if dl else "Deletions", o + late + note("Apple only counts devices that share data, so real deletions are higher.")
        if not A[0]:
            return x[0], x[2], None, x[1], ""
        v = val(A); w = val(Z) if p and Z[0] else None; t, d = moved(v, w, PV[per], lambda z: f"{z:.1f}") if w else ("", 0); nw = " · new players" if who == "new" else ""
        if k == "o":
            return x[0], f"Apple, {dsp}{nw}", (f"was {w:.1f}", d) if w else None, x[1], say(f"<b>Players open the game {v:.1f} times on a day they play</b>{t}.") + bars(lambda z: val(one(z)), "d1") + late
        cut = [(z, a, b) for z in q for m, (a, b, c) in ((self.AU.get(z) or {}).get("s") or {}).items() if self.inview(view, m.split("|")[0]) and not ok_open(a, b)]
        o = say(f"<b>{v:.1f} minutes per open</b>{t}.") + bars(lambda z: val(one(z)), "d1") + late
        if cut: o += note("Left out, over an hour per open: " + "; ".join(f"{D(z).strftime('%b %-d')}, {pl(a, 'open')}, {b / 3600:.0f} hours" for z, a, b in cut[:3]) + ".")
        return x[0], f"time per open · Apple, {dsp}{nw}", (f"was {w:.1f} min", d) if w else None, "Average session", o

    # ---- one set of cards
    def draw(self, view, per, who, T, inc):
        B = self.b(view, per, who); out = {}
        for x in T:
            ab = ""
            if len(x) > 3 and str(x[3]).startswith("<i class='gab'>"):
                ab, x = x[3], tuple(x[:3]) + tuple(x[4:])
            x = tuple(x); n = x[1]; pop = x[3] if len(x) > 3 else None; r = None
            if pop is not None and B and x[2] != "today's count is still loading":
                try:
                    if n in ("Active players", "New players"): r = self.active(view, per, who, x, B)
                    elif n == "Day-1 return": r = self.rate(view, per, x, B, "d1", "Day-1 return", "came back the next day", 25)
                    elif n == "Day-7 return": r = self.rate(view, per, x, B, "d7", "Day-7 return", "came back a week later", daily=False)
                    elif n == "Reached level 10 on day one": r = self.rate(view, per, x, B, "l10", "Level 10 on day one", "reached level 10 on their first day", dec=0)
                    elif n == "Returning players": r = self.returning(view, per, x)
                    elif n == "US players": r = self.us(view, per, x)
                    elif n == "Win rate": r = self.win(x, B)
                    elif n == "Typical furthest level": r = self.far(x, B)
                    elif n == "Ad views per player": r = self.ads(view, per, who, x, B, inc)
                    elif n == "Reward videos watched": r = self.rewards(view, per, who, x, B, inc.get("rewarded", 0))
                    elif n == "Super Stir / Solve uses": r = self.supers(x, B)
                    elif n == "Purchases": r = self.buys(per, x)
                    elif n == "Turned free color pack off": r = self.pack(view, per, who, x, B)
                    elif n == "Full reminders": r = self.remind(view, per, x, B)
                    elif n in ("Opens per player per day", "Avg session", "Deletions"): r = self.apple(view, per, who, x, {"O": "o", "A": "a", "D": "d"}[n[0]])
                except Exception as ex:   # one card that can't be drawn keeps its plain card and table; the report goes on
                    if os.environ.get("GC_STRICT"): raise
                    print(f"GAME CARD PLAIN {view}/{per}/{who} {n}: {type(ex).__name__}: {str(ex)[:120]}", flush=True)
            if n == "Shares" and x[0] in ("0", "—"):   # nothing to tell: the card comes back with the first share
                continue
            v, sm, cm, title, top = r or (x[0], x[2], None, None, "")
            c = f"<em class='gcmp {'up' if cm[1] > 0 else 'down' if cm[1] < 0 else 'same'}'>{'▲ ' if cm[1] > 0 else '▼ ' if cm[1] < 0 else ''}{e(cm[0])}</em>" if cm else ""
            o = f"<div class='gt'><b>{e(v)}</b><span>{e(n)}</span><small>{e(sm)}</small>{c}{ab}</div>"
            if pop is not None:
                h = f"<b class='gh' data-f='{e(x[2])}'>{e(title or (x[4] if len(x) > 4 else 'Reward videos'))}</b>"
                tab = ""
                if "<!--ab-->" in pop: tab, pop = pop.split("<!--ab-->", 1)
                body = h + tab + (top + f"<details class='gnum'><summary>Show the numbers</summary>{pop}</details>" if top else pop)
                o += ("<template class='lvt' data-t='" + e(x[4]) + "'>" if len(x) > 4 else "<template class='rwt'>") + body + "</template>"
            out[n] = o
        known = {n for _, ns in GROUPS for n in ns}
        return "".join(f"<p class='gsh'>{g}</p>" + "".join(out[n] for n in ns if n in out) for g, ns in GROUPS if any(n in out for n in ns)) + "".join(o for n, o in out.items() if n not in known)


CSS = """.gsh{grid-column:1/-1;margin:8px 0 -2px;font-size:13px;font-weight:600;color:var(--ink2)} .gsh:first-child{margin-top:0} .gh{display:none} .abtab td{white-space:normal!important} .gc{display:block;font-style:normal;position:relative}
.gsay{font-size:16px;line-height:1.4;margin:12px 0 10px} .gc svg{width:100%;display:block;margin:2px 0 6px;overflow:visible} .gc .ax{stroke:var(--line)} .gc .rf{stroke:var(--ink2);stroke-width:1.5;stroke-dasharray:5 4} .gc text{text-anchor:middle;fill:var(--ink2);font-size:12px} .gc .vl{paint-order:stroke;stroke:var(--card);stroke-width:4px;font-weight:600;fill:var(--ink)} .gc .xs{fill:var(--muted);font-size:11px}
.glg{display:flex;flex-wrap:wrap;gap:4px 16px;font-size:13px;color:var(--ink2);margin:4px 0} .glg span{display:flex;gap:6px;align-items:center} .glg i{width:11px;height:11px;border-radius:3px} .glg i.dash{width:18px;height:0;border-top:2px dashed var(--ink2);border-radius:0}
.ghb{display:grid;grid-template-columns:minmax(110px,200px) 1fr auto;gap:9px 12px;align-items:center;margin:8px 0 14px} .ghn{font-size:14px;line-height:1.25} .ghn small{display:block;color:var(--muted);font-size:12px} .ght{height:14px} .ght i{display:block;height:100%;border-radius:0 4px 4px 0} .ghv{font-weight:600;font-size:15px;text-align:right;font-variant-numeric:tabular-nums}
.gst2{display:flex;gap:2px;height:22px;margin:8px 0} .gst2 i{border-radius:3px;min-width:3px} .gsk{display:grid;gap:4px;margin-bottom:14px;font-size:14px} .gsk i{display:inline-block;width:11px;height:11px;border-radius:3px;margin-right:8px} .gsk small{color:var(--muted)}
.gnum{margin:10px 0} .gnum>summary{cursor:pointer;color:var(--ink2);font-size:14px;font-weight:600;padding:4px 0} .gtabs{display:flex;gap:6px;margin:12px 0 4px;flex-wrap:wrap} .gtabs button{font:inherit;font-size:14px;padding:5px 12px;border-radius:99px;border:1px solid var(--line);background:none;color:var(--ink2);cursor:pointer} .gtabs .on{background:var(--ink);color:var(--card);border-color:var(--ink)}
.gtip{position:absolute;pointer-events:none;background:var(--ink);color:var(--card);font-size:12.5px;padding:4px 8px;border-radius:6px;white-space:nowrap;transform:translate(-50%,-100%);z-index:2} .gtb[hidden]{display:none}
@media (prefers-color-scheme:dark){.gcmp.up{color:#5fce8a!important} .gcmp.down{color:#ff8a75!important}}"""

JS = r"""window.GCDRAW = root => { const C = ['#12A4A4','#8E6FD8','#C98A1B','#898781','#6C7BD9'], E = s => String(s).replace(/[&<>"]/g, c => '&#' + c.charCodeAt(0) + ';');
  const F = {n: v => v.toLocaleString(), p0: v => Math.round(v) + '%', p1: v => v.toFixed(1) + '%', d1: v => v.toFixed(1)};
  const bars = (X, el) => { const f = F[X.f], W = Math.max(280, el.clientWidth || 520), R = X.r, n = R.length, H = X.h || 170, top = 24, L = 4, st = (W - 2 * L) / n, bw = Math.min(46, st * .68), S = r => Array.isArray(r[1]) ? r[1].reduce((a, b) => a + b, 0) : r[1];
    const mx = Math.max(...R.map(S), X.ref ? X.ref[0] : 0) || 1, y = v => top + H * (1 - v / mx), fit = (a, w) => Math.max(1, Math.ceil((Math.max(...a.map(s => String(s).length)) * w + 6) / st));
    const ve = fit(R.map(r => f(S(r))), 7.4), xe = fit(R.map(r => r[0]), 6.6), sm = !X.ns && R.some(r => r[2]) && fit(R.map(r => r[2] || ''), 6) === 1; let o = `<line x1="${L}" x2="${W - L}" y1="${top + H}" y2="${top + H}" class="ax"/>`;
    if (X.ref) o += `<line x1="${L}" x2="${W - L}" y1="${y(X.ref[0])}" y2="${y(X.ref[0])}" class="rf"/>`;
    const best = R.map(S).indexOf(Math.max(...R.map(S)));   // a month of bars: only the highest and the newest carry a number, the rest on hover or tap
    R.forEach((r, k) => { const x = L + st * k + (st - bw) / 2, m = x + bw / 2, V = Array.isArray(r[1]) ? r[1] : [r[1]]; let b = top + H;
      const tip = r[0] + ': ' + (V.length > 1 && X.s ? X.s.map((s, i) => s.toLowerCase() + ' ' + V[i].toLocaleString()).join(', ') : f(V[0])) + (r[2] ? ' · ' + r[2] : '');
      o += `<g data-x="${m}" data-y="${y(S(r))}" data-tip="${E(tip)}"${r[3] === 0 ? ' class="lo"' : ''}><rect x="${L + st * k}" y="0" width="${st}" height="${top + H + 34}" fill="transparent"/>`;
      V.forEach((v, q) => { if (!v) return; const h = Math.max(2, H * v / mx), last = V.slice(q + 1).every(z => !z), t = b - h, g = q && b < top + H ? 2 : 0, c = last ? Math.min(4, h / 2) : 0;
        o += `<path d="M${x},${b - g} V${t + c} Q${x},${t} ${x + c},${t} H${x + bw - c} Q${x + bw},${t} ${x + bw},${t + c} V${b - g} Z" fill="${V.length > 1 ? C[q] : C[X.c || 0]}"${r[3] === 0 ? ' opacity=".38"' : ''}/>`; b = t; });
      if (!X.nl && (n > 16 ? k === n - 1 || k === best : (n - 1 - k) % ve === 0)) o += `<text x="${m}" y="${y(S(r)) - 6}" class="vl">${f(S(r))}</text>`;
      if ((n - 1 - k) % xe === 0) { const hw = String(r[0]).length * 3.1; o += `<text x="${Math.max(hw, Math.min(W - hw, m))}" y="${top + H + 16}">${E(r[0])}</text>`; }
      if (sm && r[2]) o += `<text x="${m}" y="${top + H + 31}" class="xs">${E(r[2])}</text>`; o += '</g>'; });
    const lg = (X.s ? X.s.map((s, i) => `<span><i style="background:${C[i]}"></i>${E(s)}</span>`).join('') : '') + (X.ref ? `<span><i class="dash"></i>${E(X.ref[1])}</span>` : ''), h = top + H + (sm ? 36 : 20);
    el.innerHTML = (lg ? `<div class="glg">${lg}</div>` : '') + `<svg viewBox="0 0 ${W} ${h}" height="${h}" role="img">${o}</svg>`;
    const sv = el.querySelector('svg'), tp = document.createElement('div'); tp.className = 'gtip'; tp.hidden = true; el.appendChild(tp);
    const on = ev => { const g = ev.target.closest('g'); if (!g) { tp.hidden = true; return; } tp.textContent = g.dataset.tip; tp.hidden = false; const w = tp.offsetWidth / 2; tp.style.left = Math.max(w, Math.min(el.clientWidth - w, +g.dataset.x)) + 'px'; tp.style.top = (sv.getBoundingClientRect().top - el.getBoundingClientRect().top + +g.dataset.y - 24) + 'px'; };
    sv.addEventListener('mousemove', on); sv.addEventListener('click', on); sv.addEventListener('mouseleave', () => { tp.hidden = true; }); };
  const hb = (X, el) => { const mx = X.m || Math.max(...X.r.map(r => r[1])) || 1; el.innerHTML = '<div class="ghb">' + X.r.map(r => `<div class="ghn">${E(r[0])}${r[3] ? `<small>${E(r[3])}</small>` : ''}</div><div class="ght"><i style="width:${r[1] ? Math.max(.8, r[1] / mx * 100) : 0}%;background:${C[r[4] || 0]}"></i></div><div class="ghv">${E(r[2])}</div>`).join('') + '</div>'; };
  const stk = (X, el) => { const t = X.r.reduce((a, r) => a + r[1], 0) || 1; el.innerHTML = '<div class="gst2">' + X.r.filter(r => r[1]).map(r => `<i style="flex:${r[1]};background:${C[r[2]]}"></i>`).join('') + '</div><div class="gsk">' + X.r.map(r => `<div><i style="background:${C[r[2]]}"></i><b>${r[1].toLocaleString()}</b> ${E(r[0])} <small>${Math.round(r[1] / t * 100)}%</small></div>`).join('') + '</div>'; };
  const draw = b => b.querySelectorAll('.gc').forEach(el => { if (el.firstChild || !el.offsetParent) return; const X = JSON.parse(el.dataset.c); ({b: bars, h: hb, s: stk})[X.t](X, el); });
  const tb = [...root.querySelectorAll('.gtb')];
  if (tb.length) { const nav = document.createElement('div'); nav.className = 'gtabs'; tb[0].before(nav); const go = i => { tb.forEach((t, k) => t.hidden = k !== i); [...nav.children].forEach((b, k) => b.classList.toggle('on', k === i)); draw(tb[i]); };
    tb.forEach((t, i) => { const b = document.createElement('button'); b.type = 'button'; b.textContent = t.dataset.n; b.onclick = () => go(i); nav.appendChild(b); }); go(0); }
  draw(root);
  const u = root.querySelector('.gus'); if (u && window.USMAP && !u.firstChild) { u.innerHTML = '<svg class="usm" viewBox="0 0 900 560" role="img" aria-label="US map of players by state"></svg>'; USMAP(u.firstChild); } };"""
