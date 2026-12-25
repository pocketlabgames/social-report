"""Guy, Dec 25 ("We don't have 77 players less than an hour into the day"): after midnight the page still reads the game stats saved the evening
before, whose "today" is yesterday. roll() moves every saved Today / Yesterday to the date it was really pulled for, so a new day starts empty."""
import datetime as dt


def roll(game, today):
    """Relabels the saved game stats in place for `today`. Returns True when they were from an earlier day."""
    P = game.get("periods") or {}
    was = (P.get("today") or [""])[0]
    if not was or was == today.isoformat():
        return False
    day, prev = today.isoformat(), (today - dt.timedelta(days=1)).isoformat()
    src = {(P.get(k) or [""])[0]: k for k in ("yest", "today")}   # real date -> the saved period that covers it
    for view in (game.get("tiles") or {}).values():
        for who in ("all", "new"):
            old = {k: view.pop(f"{k}|{who}", None) for k in ("today", "yest")}
            view[f"today|{who}"], view[f"yest|{who}"] = {}, (old.get(src.get(prev)) or {})
    P["today"], P["yest"] = [day, day], [prev, prev]
    game["_dayold"] = 1
    return True
