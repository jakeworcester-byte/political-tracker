#!/usr/bin/env python3
"""Publish a 2028 alert (stdlib only).

Validates data/alerts/2028/<date>.md against the alert shape in config/rubric.md ("2028"), copies it
to docs/data/2028/alerts/<date>.md, updates docs/data/2028/alerts/index.json, records the alert in
docs/data/2028/latest.json and status.json, and resets the trigger baseline
(docs/data/2028/alert_state.json) to today's values so the same move never alerts twice.

Run only on days an alert was written; on silent days run nothing after track2028.py.
Usage: python3 scripts/publish2028.py [--date YYYY-MM-DD]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from results import chicago_now  # noqa: E402
from track2028 import DOCS, ROOT, dump, load, snapshot  # noqa: E402

SECTIONS = ["What happened", "Why it matters", "The board", "Coverage note"]
BANNED = re.compile(r"\b(I predict|I expect|we predict|we expect|will win|on track to win)\b", re.I)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    args = ap.parse_args()
    today = args.date or chicago_now().date().isoformat()
    src = os.path.join(ROOT, "data", "alerts", "2028", f"{today}.md")
    if not os.path.exists(src):
        sys.exit(f"no alert at {os.path.relpath(src, ROOT)}; on a silent day, do not run publish2028.py")
    text = open(src, encoding="utf-8").read()
    problems = []
    if not re.match(r"^# 2028 alert: ", text):
        problems.append("title must start with '# 2028 alert: '")
    found = re.findall(r"^## (.+?)\s*$", text, re.M)
    if found != SECTIONS:
        problems.append(f"sections must be {SECTIONS}, found {found}")
    words = len(re.sub(r"https?://\S+", "", text).split())
    if words > 420:
        problems.append(f"{words} words; keep it under 350")
    if BANNED.search(text):
        problems.append(f"prediction language: {BANNED.search(text).group(0)!r}")
    happened = text.split("## What happened", 1)[-1].split("## ", 1)[0]
    if "http" not in happened:
        problems.append("'What happened' has no source link")
    if problems:
        sys.exit("alert not published:\n- " + "\n- ".join(problems))

    out_dir = os.path.join(DOCS, "alerts")
    os.makedirs(out_dir, exist_ok=True)
    open(os.path.join(out_dir, f"{today}.md"), "w", encoding="utf-8").write(text)
    idx = load(os.path.join(out_dir, "index.json"), {"dates": []})
    title = text.splitlines()[0][2:].strip()
    first = re.search(r"## What happened\s*\n\s*-\s*(.+)", text)
    entry = {"date": today, "title": title, "lead": re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", first.group(1))[:220] if first else ""}
    idx["dates"] = [d for d in idx.get("dates", []) if d["date"] != today] + [entry]
    idx["dates"].sort(key=lambda d: d["date"], reverse=True)
    dump(idx, os.path.join(out_dir, "index.json"))

    latest = load(os.path.join(DOCS, "latest.json"))
    if not latest or latest.get("run_date") != today:
        sys.exit("docs/data/2028/latest.json is not from today; run track2028.py first")
    latest["last_alert"] = today
    latest["alert"] = {"date": today, "markdown": text, "published_at": dt.datetime.now(dt.timezone.utc).isoformat()}
    dump(latest, os.path.join(DOCS, "latest.json"))
    state = load(os.path.join(DOCS, "alert_state.json"), {})
    state.update({"baseline_date": today, "last_alert": today,
                  "baseline": snapshot(latest["markets"], latest["approval"], latest["primary"], latest["senate"])})
    dump(state, os.path.join(DOCS, "alert_state.json"))
    status = load(os.path.join(DOCS, "status.json"), {})
    status.update({"alert": today})
    dump(status, os.path.join(DOCS, "status.json"))
    print(f"published 2028 alert {today} ({words} words); baseline reset")


if __name__ == "__main__":
    main()
