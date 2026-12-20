#!/usr/bin/env python3
"""Read-only watcher for The Daily Show audience-ticket dates on 1iota.

Every run reads the public 1iota event feed (one GET, never writes to 1iota),
derives a status per Daily Show date and compares it with the previous run
(state.json, carried between runs in the Actions cache).

* Every status change of every date is appended to data/transitions.csv with
  the window it happened in (previous check -> this check), to learn at what
  time dates come back online.
* For the target date only (Mon 25 Jan 2027, event 98197) a change to open or
  waitlist_open (or a cancellation) triggers an alert. A daily heartbeat goes to Signal after 11:00 Amsterdam.
  Alert: a GitHub issue plus a
  Signal and/or WhatsApp message via CallMeBot, if the secrets are set.

Usage: python3 checker.py [--test-alert]
"""
import csv
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

FEED = "https://prod-tickets.1iota.com/api/event/list"
SHOW_URL = "https://1iota.com/show/1248/the-daily-show"
PROJECT_ID = 1248
TARGET_ID = 98197
TARGET_LABEL = "Mon 25 Jan"
STATE = os.environ.get("STATE_FILE", "state.json")
LOG = "data/transitions.csv"
LATEST = "data/latest.json"
NY = ZoneInfo("America/New_York")
AMS = ZoneInfo("Europe/Amsterdam")
ALERT_STATUSES = {"open", "waitlist_open", "not_listed"}


def derive(ev):
    if ev is None:
        return "not_listed"
    if ev.get("isComingSoon"):
        return "coming_soon"
    if ev.get("isSoldOut"):
        return "sold_out"
    if ev.get("isMaxRequestMet"):
        return "registration_closed"
    if "waitlist" in (ev.get("buttonLabel") or "").lower():
        return "waitlist_open"
    return "open"


def fmt(ts, tz):
    return datetime.fromisoformat(ts).astimezone(tz).strftime("%a %d %b %H:%M")


def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save(path, obj):
    with open(path, "w") as f:
        json.dump(obj, f, indent=2, sort_keys=True)
        f.write("\n")


def whatsapp(text):
    phone, key = os.environ.get("CALLMEBOT_PHONE"), os.environ.get("CALLMEBOT_APIKEY")
    if not phone or not key:
        print("WhatsApp skipped: CALLMEBOT_PHONE / CALLMEBOT_APIKEY not set")
        return False
    url = "https://api.callmebot.com/whatsapp.php?" + urllib.parse.urlencode(
        {"phone": phone, "text": text, "apikey": key})
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                body = r.read(300).decode("utf-8", "replace")
            ok = r.status == 200 and "error" not in body.lower()
            print(f"WhatsApp attempt {attempt}: HTTP {r.status} ok={ok}")
            if ok:
                return True
        except Exception as e:  # noqa: BLE001
            print(f"WhatsApp attempt {attempt} failed: {type(e).__name__}")
    return False


def signal(text):
    rid, key = os.environ.get("SIGNAL_ID"), os.environ.get("SIGNAL_APIKEY")
    if not rid or not key:
        print("Signal skipped: SIGNAL_ID / SIGNAL_APIKEY not set")
        return False
    url = "https://signal.callmebot.com/signal/send.php?" + urllib.parse.urlencode(
        {"phone": rid, "apikey": key, "text": text})
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                body = r.read(20000).decode("utf-8", "replace")
            ok = r.status == 200 and "message sent" in body.lower()
            print(f"Signal attempt {attempt}: HTTP {r.status} ok={ok}")
            if ok:
                return True
        except Exception as e:  # noqa: BLE001
            print(f"Signal attempt {attempt} failed: {type(e).__name__}")
    return False


def issue(title, body):
    if not os.environ.get("GITHUB_ACTIONS"):
        print("Issue skipped (not in Actions):", title)
        return
    subprocess.run(["gh", "issue", "create", "--title", title, "--body", body], check=False)


def alert(line, details):
    issue(line[:120], details)
    signal(line)
    whatsapp(line)


def main():
    now = datetime.now(timezone.utc).replace(microsecond=0)
    now_s = now.isoformat()

    if "--test-alert" in sys.argv:
        msg = f"Daily Show checker test {fmt(now_s, AMS)} Amsterdam: alerts work. {SHOW_URL}"
        ok = [signal(msg), whatsapp(msg)]
        sys.exit(0 if any(ok) else 1)

    req = urllib.request.Request(FEED, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    events = data if isinstance(data, list) else data.get("events", [])
    shows = {e["eventId"]: e for e in events if e.get("projectId") == PROJECT_ID}

    state = load(STATE, {"dates": {}, "alerted": []})
    dates = state.setdefault("dates", {})
    alerted = state.setdefault("alerted", [])
    first_run = not dates

    ids = set(map(int, dates)) | set(shows) | {TARGET_ID}
    rows = []
    for eid in sorted(ids):
        ev = shows.get(eid)
        old = dates.get(str(eid))
        if ev is None and eid != TARGET_ID:
            # date dropped out of the feed (usually because it is in the past)
            if old and old["status"] != "gone":
                rows.append((eid, old["day"], old["status"], "gone", old["checked_utc"], now_s))
                dates[str(eid)] = {**old, "status": "gone", "checked_utc": now_s}
            continue
        st = derive(ev)
        day = ev.get("localStartDay") if ev else TARGET_LABEL
        if old and old["status"] != st:
            rows.append((eid, day, old["status"], st, old["checked_utc"], now_s))
            if eid == TARGET_ID and st in ALERT_STATUSES and f"{st}@{now_s[:13]}" not in alerted:
                alerted.append(f"{st}@{now_s[:13]}")
                if st == "not_listed":
                    line = f"Daily Show 25 Jan: date gone from 1iota feed (was {old['status']}) - check {SHOW_URL}"
                else:
                    line = f"Daily Show 25 Jan registration {st.replace('_', ' ')} - request now: {SHOW_URL}"
                alert(line, f"{line}\n\nChanged between {fmt(old['checked_utc'], AMS)} and {fmt(now_s, AMS)} Amsterdam "
                            f"({fmt(old['checked_utc'], NY)} - {fmt(now_s, NY)} New York).")
        dates[str(eid)] = {"day": day, "status": st, "checked_utc": now_s}

    # Daily heartbeat: one Signal message after 11:00 Amsterdam time, so Bas knows the checker runs.
    local = now.astimezone(AMS)
    today = local.date().isoformat()
    if local.hour >= 11 and state.get("heartbeat_date") != today:
        st = dates[str(TARGET_ID)]["status"].replace("_", " ")
        n_open = sum(1 for k, v in dates.items() if v["status"] == "open" and k != str(TARGET_ID))
        if local.hour >= 12 or signal(f"Daily Show checker OK {local:%a %d %b %H:%M}: 25 Jan {st}; "
                                      f"{n_open} other dates open. Checking every minute."):
            state["heartbeat_date"] = today

    state["last_run_utc"] = now_s
    save(STATE, state)

    os.makedirs("data", exist_ok=True)
    if rows:
        new = not os.path.exists(LOG)
        with open(LOG, "a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["event_id", "day", "from", "to", "window_start_utc", "window_end_utc",
                            "window_new_york", "window_amsterdam"])
            for eid, day, a, b, s, e in rows:
                w.writerow([eid, day, a, b, s, e, f"{fmt(s, NY)} - {fmt(e, NY)}", f"{fmt(s, AMS)} - {fmt(e, AMS)}"])
    # latest.json only changes when a status changes, so it does not cause a commit every run
    save(LATEST, {k: {"day": v["day"], "status": v["status"]} for k, v in sorted(dates.items())})
    print(json.dumps({"checked_utc": now_s, "first_run": first_run, "changes": len(rows),
                      "target": dates[str(TARGET_ID)]["status"]}))


if __name__ == "__main__":
    main()
