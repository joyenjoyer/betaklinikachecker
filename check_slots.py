#!/usr/bin/env python3
"""Check Beta Klinika (Acuity Scheduling) for free first-consultation slots
with Dr Tamasi Bela that are earlier than your current booking.

Read-only: it only calls the public availability endpoints the booking
widget itself uses. It never books anything.

Config (environment variables):
  NTFY_TOPIC   required. Private topic name for ntfy.sh notifications.
  CUTOFF       optional. Only report slots before this time.
               Default: 2027-01-20T10:20 (Budapest time).
  STATE_FILE   optional. Where to remember slots already reported.
               Default: seen_slots.json next to this script.
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime
from zoneinfo import ZoneInfo

BASE = "https://betaklinika.as.me/api/scheduling/v1/availability"
PARAMS = {
    "owner": "b3360257",
    "appointmentTypeId": "12529114",  # Konzultacio & vizsgalat - elso (first consultation)
    "calendarId": "3513678",          # Dr. Tamasi Bela
    "timezone": "Europe/Budapest",
}
TZ = ZoneInfo("Europe/Budapest")
MONTHS_AHEAD = 4  # clinic only publishes about 3 months ahead

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.environ.get("STATE_FILE", os.path.join(HERE, "seen_slots.json"))
CUTOFF = datetime.fromisoformat(os.environ.get("CUTOFF", "2027-01-20T10:20")).replace(tzinfo=TZ)
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "")
NOTIFY_EMAIL = os.environ.get("NOTIFY_EMAIL", "")  # optional, also email the alert


def get(endpoint, **extra):
    query = urllib.parse.urlencode({**PARAMS, **extra})
    req = urllib.request.Request(f"{BASE}/{endpoint}?{query}", headers={"User-Agent": "slot-checker/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.load(resp)


def first_of_month(offset):
    today = date.today()
    idx = today.year * 12 + (today.month - 1) + offset
    return date(idx // 12, idx % 12 + 1, 1)


def find_open_days():
    days = set()
    for i in range(MONTHS_AHEAD):
        try:
            data = get("month", month=first_of_month(i).isoformat())
        except Exception as exc:  # a past/invalid month returns HTTP 422; skip it
            print(f"month {i}: {exc}", file=sys.stderr)
            continue
        days.update(d for d, free in data.items() if free is True)
    return sorted(days)


def find_slots():
    slots = []
    for day in find_open_days():
        if datetime.fromisoformat(day).replace(tzinfo=TZ).date() > CUTOFF.date():
            continue
        for item in get("times", startDate=day).get(day, []):
            when = datetime.strptime(item["time"], "%Y-%m-%dT%H:%M:%S%z").astimezone(TZ)
            if when < CUTOFF and item.get("slotsAvailable", 0) > 0:
                slots.append(when.strftime("%Y-%m-%d %H:%M"))
    return sorted(slots)


def load_seen():
    try:
        with open(STATE_FILE) as fh:
            return set(json.load(fh))
    except (FileNotFoundError, ValueError):
        return set()


def notify(message):
    if not NTFY_TOPIC:
        print("NTFY_TOPIC not set; would send:\n" + message)
        return
    headers = {
        "Title": "Beta Klinika: earlier slot with Dr Tamasi",
        "Priority": "high",
        "Tags": "calendar",
        "Click": "https://betaklinika.hu/idopontfoglalas",
    }
    if NOTIFY_EMAIL:
        headers["Email"] = NOTIFY_EMAIL  # ntfy.sh forwards the alert by email
    req = urllib.request.Request(
        f"https://ntfy.sh/{NTFY_TOPIC}",
        data=message.encode("utf-8"),
        headers=headers,
    )
    urllib.request.urlopen(req, timeout=20).read()


def main():
    slots = find_slots()
    seen = load_seen()
    new = [s for s in slots if s not in seen]
    print(f"{datetime.now(TZ):%F %T} earlier slots: {slots or 'none'}; new: {new or 'none'}")
    if new:
        notify("Free before your booking:\n" + "\n".join(new))
    # Keep only slots still open, so a slot that is freed again later alerts again.
    with open(STATE_FILE, "w") as fh:
        json.dump(slots, fh)


if __name__ == "__main__":
    main()
