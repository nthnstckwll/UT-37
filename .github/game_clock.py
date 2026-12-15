"""Game-day clock for the UT-37 tracker. GitHub Actions runs it every 30 min, Feb-Jun.

It only appends lines to .github/wake.log. The workflow pushes that file, and the push wakes the
Claude scheduled task (a GitHub push trigger on this file), which does the real update:
  - 7 AM ET (6 AM Central) on game day, if a game today still has no start time.
  - 2 h after a game's start, if it has no result yet; then about hourly, at most 3 times.
Times in data.json are ET ("6 PM ET"). Multi-day events (with "end") count as TBA each day.
Run with --selftest to check the timing rules.
"""
import datetime as dt
import json
import re
import sys

LOG = ".github/wake.log"
MAX_TRIES = 3


def start(day, t):
    m = re.match(r"\s*(\d{1,2})(?::(\d\d))?\s*([AP])M", t or "", re.I)
    if not m:
        return None
    hour = int(m[1]) % 12 + (12 if m[3].upper() == "P" else 0)
    return dt.datetime.combine(day, dt.time(hour, int(m[2] or 0)))


def wakes(games, log, now):
    """games: data.json games; log: wake.log lines; now: naive ET time. Returns new log lines."""
    today, new, tba = now.date(), [], False
    past = [line.split(" ", 2) for line in log if line.count(" ") >= 2]  # [time, kind, key]
    for g in games:
        first = dt.date.fromisoformat(g["d"])
        last = dt.date.fromisoformat(g["end"]) if g.get("end") else first
        if not first <= today <= last or g.get("res") or g.get("t") in ("Postponed", "Canceled"):
            continue
        st = None if g.get("end") else start(today, g.get("t"))
        if st is None:
            tba = True
            continue
        key = f"{g['d']}|{g['opp']}|{g['t']}"
        tries = [dt.datetime.fromisoformat(p[0]) for p in past if p[1] == "game" and p[2] == key]
        # 55 min, not 60: the 30-min cron often runs a few minutes late
        if (now >= st + dt.timedelta(hours=2) and len(tries) < MAX_TRIES
                and (not tries or now - tries[-1] >= dt.timedelta(minutes=55))):
            new.append(f"{now:%Y-%m-%dT%H:%M} game {key}")
    if tba and now.hour >= 7 and not any(p[1] == "tba" and p[2] == str(today) for p in past):
        new.append(f"{now:%Y-%m-%dT%H:%M} tba {today}")
    return new


def main():
    from zoneinfo import ZoneInfo  # here, not at the top: the self-test needs no time zone data
    now = dt.datetime.now(ZoneInfo("America/New_York")).replace(tzinfo=None, second=0, microsecond=0)
    with open("data.json", encoding="utf-8") as f:
        games = json.load(f)["games"]
    try:
        with open(LOG, encoding="utf-8") as f:
            log = f.read().splitlines()
    except FileNotFoundError:
        log = []
    new = wakes(games, log, now)
    if "--wake" in sys.argv:  # "Run workflow" with the wake box ticked: update now
        new.append(f"{now:%Y-%m-%dT%H:%M} manual {now:%Y-%m-%d}")
    if new:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("\n".join(new) + "\n")
    print("\n".join(new) or f"{now:%Y-%m-%d %H:%M} ET: nothing to do")


def selftest():
    D = dt.datetime
    games = [{"d": "2027-02-11", "end": None, "t": "6 PM ET", "opp": "Northwestern", "res": ""},
             {"d": "2027-02-12", "end": None, "t": "TBA", "opp": "X", "res": ""},
             {"d": "2027-02-25", "end": "2027-02-27", "t": "TBA", "opp": "Opponents TBA", "res": ""},
             {"d": "2027-03-02", "end": None, "t": "12:30 PM ET", "opp": "Y", "res": ""}]
    assert wakes(games, [], D(2027, 2, 11, 19, 59)) == []  # 6 PM start: too early at 7:59
    w = wakes(games, [], D(2027, 2, 11, 20, 0))
    assert w == ["2027-02-11T20:00 game 2027-02-11|Northwestern|6 PM ET"], w
    assert wakes(games, w, D(2027, 2, 11, 20, 30)) == []  # retry waits ~1 h
    w += wakes(games, w, D(2027, 2, 11, 21, 0))
    w += wakes(games, w, D(2027, 2, 11, 22, 0))
    assert len(w) == 3 and wakes(games, w, D(2027, 2, 11, 23, 30)) == []  # at most 3 tries
    assert wakes(games, [], D(2027, 3, 2, 14, 29)) == [] and wakes(games, [], D(2027, 3, 2, 14, 30))
    assert wakes(games, [], D(2027, 2, 12, 6, 59)) == []  # TBA: wait for 7 AM ET
    t = wakes(games, [], D(2027, 2, 12, 7, 0))
    assert t == ["2027-02-12T07:00 tba 2027-02-12"], t
    assert wakes(games, t, D(2027, 2, 12, 9, 0)) == []  # once per day
    assert wakes(games, [], D(2027, 2, 26, 7, 0)) == ["2027-02-26T07:00 tba 2027-02-26"]  # multi-day
    assert wakes(games, [], D(2027, 2, 13, 12, 0)) == []  # no game today
    games[0]["res"] = "W"
    assert wakes(games, [], D(2027, 2, 11, 21, 0)) == []  # result is in: stop
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
