#!/usr/bin/env python3
"""2028 week in review (stdlib only).

Jake asked for a regular picture of the race, not only alerts (Jan 2, 2027). Every Monday, after the
weekly field refresh, the routine writes a short sourced review of the past week and it goes to his phone.

  plan    [--date D] [--since D]  gathers the week's facts into data/bundle/2028/weekly-<date>.md:
          market and polling moves over the week (from docs/data/2028/history.json), Trump approval,
          every change to the field and the Senate map (config/2028.json now vs. its last commit before
          the week began), alerts sent, upcoming dates, and the week's most-covered news leads (from the
          daily digests). Claude reads it, confirms what it uses at the source, and writes
          data/weekly/2028/<date>.md in the shape in config/rubric.md ("Weekly review shape").
  publish [--date D]              validates that file, copies it to docs/data/2028/weekly/<date>.md,
          updates docs/data/2028/weekly/index.json and sets "weekly" in docs/data/2028/status.json,
          which the phone routine reads.

--since defaults to the previous review's date (or 7 days back).
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from results import chicago_now  # noqa: E402
from track2028 import CFG, DOCS, PARTY_NAME, ROOT, dump, load  # noqa: E402

SECTIONS = ["The big picture", "Who moved", "Coming up", "The numbers", "Senate", "Coverage note"]
BANNED = re.compile(r"\b(I predict|I expect|we predict|we expect|will win|on track to win|is likely to win)\b", re.I)
SITE = "https://jakeworcester-byte.github.io/political-tracker/#2028"
WEEKLY_DIR = os.path.join(DOCS, "weekly")


def git_config_at(date_iso):
    """config/2028.json as committed at the end of date_iso (Chicago dates are close enough to UTC here)."""
    try:
        rev = subprocess.run(["git", "log", "-1", "--format=%H", f"--until={date_iso} 23:59", "--", "config/2028.json"],
                             cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
        if not rev:
            return None
        out = subprocess.run(["git", "show", f"{rev}:config/2028.json"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        return json.loads(out)
    except (subprocess.CalledProcessError, json.JSONDecodeError):
        return None


def field_changes(old, new):
    out = []
    if not old:
        return ["(no earlier config found; field changes unavailable)"]
    oc = {c["name"]: c for c in old["president"]["candidates"]}
    for c in new["president"]["candidates"]:
        o = oc.get(c["name"])
        if not o:
            out.append(f"NEW: {c['name']} ({c['party']}) added as {c['status']}, {c.get('date')} ({c.get('url')})")
        elif o.get("status") != c.get("status"):
            out.append(f"{c['name']} ({c['party']}): {o.get('status')} -> {c['status']}, {c.get('date')} ({c.get('url')})")
    os_ = {s["key"]: s for s in old["senate"]["seats"]}
    for s in new["senate"]["seats"]:
        o = os_.get(s["key"], {})
        if o.get("status") != s.get("status"):
            out.append(f"{s['key']} ({s['incumbent']}): {o.get('status')} -> {s.get('status')}, {s.get('status_date')} ({s.get('status_url')})")
        och = {c["name"]: c for c in o.get("challengers", [])}
        for c in s.get("challengers", []):
            p = och.get(c["name"])
            if not p:
                out.append(f"{s['key']} challenger added: {c['name']} ({c['party']}, {c['status']}) ({c.get('url')})")
            elif p.get("status") != c.get("status"):
                out.append(f"{s['key']} challenger {c['name']}: {p.get('status')} -> {c['status']} ({c.get('url')})")
    return out


def hist_at(hist, date_iso, before=True):
    """The history entry on date_iso, else the nearest one before (or after) it."""
    rows = [h for h in hist if (h["date"] <= date_iso if before else h["date"] >= date_iso)]
    return (rows[-1] if before else rows[0]) if rows else None


def moves(a, b, n=8):
    """Top names in b with their change since a."""
    out = []
    for name, pct in sorted(b.items(), key=lambda kv: -kv[1])[:n]:
        p = a.get(name) if a else None
        out.append(f"{name} {pct}%" + (f" ({pct - p:+.1f})" if p is not None else " (new)"))
    return ", ".join(out) or "no data"


def top_leads(since, today):
    """The week's most-covered leads: headlines seen across the daily digests, grouped by search key."""
    by_key = collections.defaultdict(collections.Counter)
    days = collections.defaultdict(set)
    d = dt.date.fromisoformat(since)
    while d <= dt.date.fromisoformat(today):
        path = os.path.join(ROOT, "data", "bundle", "2028", f"{d.isoformat()}.md")
        if os.path.exists(path):
            key = None
            for line in open(path, encoding="utf-8"):
                m = re.match(r"^- \*\*(.+?)\*\*\s*$", line)
                if m:
                    key = m.group(1)
                    continue
                m = re.match(r"^\s+- (.+?) \(([^,()]+), [0-9-]*\) ", line)
                if m and key:
                    title = m.group(1).strip()
                    if re.search(r"(Howl\.link|Howl\.Link|CryptoRank|Coinbase|Hoodline)", m.group(2)):
                        continue
                    by_key[key][title] += 1
                    days[key].add(d.isoformat())
        d += dt.timedelta(days=1)
    ranked = sorted(by_key, key=lambda k: -len(days[k]))
    return [(k, len(days[k]), [t for t, _ in by_key[k].most_common(4)]) for k in ranked]


def plan(today, since):
    hist = load(os.path.join(DOCS, "history.json"), [])
    latest = load(os.path.join(DOCS, "latest.json"), {}) or {}
    h0, h1 = hist_at(hist, since), hist_at(hist, today)
    if h0 is None:
        h0 = hist_at(hist, since, before=False)
    L = []
    w = L.append
    w(f"# 2028 weekly facts: {since} to {today}")
    w("")
    w("Raw material for the week in review. Write data/weekly/2028/%s.md in the shape in config/rubric.md "
      "(\"Weekly review shape\"), then run `python3 scripts/weekly2028.py publish`. Every claim you use needs a source "
      "link you have confirmed; headlines below are leads, not facts. Never predict." % today)
    w("")
    w("## Markets over the week (cross-source average, change in points since %s)" % (h0 or {}).get("date", "?"))
    for mid, m in (latest.get("markets") or {}).items():
        a = (h0 or {}).get("markets", {}).get(mid, {})
        b = (h1 or {}).get("markets", {}).get(mid, {})
        srcs = "; ".join(f"{s['source']} {s['url']}" + (" (stale)" if s.get("stale") else "") for s in m.get("sources", []))
        w(f"- {m['label']}: {moves(a, b)} [{srcs}]")
    w("")
    w("## Trump approval (Silver Bulletin average)")
    a0, a1 = (h0 or {}).get("approval_net"), (h1 or {}).get("approval_net")
    ap = latest.get("approval") or {}
    w(f"- Net {a1:+.1f} on {h1['date']}" + (f", {a1 - a0:+.1f} since {h0['date']}" if a0 is not None else "") + f" ({ap.get('source_url')})"
      if a1 is not None else "- no approval data")
    w("")
    w("## Primary polling averages (change since %s)" % (h0 or {}).get("date", "?"))
    for party, p in (latest.get("primary") or {}).items():
        a = (h0 or {}).get("primary", {}).get(party, {})
        b = (h1 or {}).get("primary", {}).get(party, {})
        share = {x["name"]: f"{x['n_polls']}/{p.get('n_polls')}" for x in p.get("average", [])}
        w(f"- {PARTY_NAME[party]}: {moves(a, b, 6)}. Polls offering each name: "
          + ", ".join(f"{k} {v}" for k, v in list(share.items())[:6]) + f" [{p.get('source_url')}]")
    w("- A name offered in only some polls can swing on which polls are in the window; say so or leave it out.")
    w("")
    w("## Changes to the field and the Senate map this week (config/2028.json)")
    old = git_config_at((dt.date.fromisoformat(since) - dt.timedelta(days=1)).isoformat())
    for line in field_changes(old, CFG) or ["(none)"]:
        w(f"- {line}")
    w("")
    w("## Alerts sent this week")
    idx = load(os.path.join(DOCS, "alerts", "index.json"), {"dates": []})
    sent = [d for d in idx.get("dates", []) if since <= d["date"] <= today]
    for d in sent:
        w(f"- {d['date']}: {d['title']} ({d['lead']})")
    if not sent:
        w("- None.")
    w("")
    w("## Calendar (config/2028.json; add dated events from reporting, e.g. announced launch dates)")
    for c in CFG["president"].get("calendar", []):
        w(f"- {c.get('date') or ''} {c['title']}: {c.get('detail', '')} ({c.get('url') or 'no url'})")
    w("")
    w("## Most-covered leads this week (search key, days with coverage, sample headlines)")
    for key, n, titles in top_leads(since, today)[:25]:
        w(f"- **{key}** ({n} days): " + " | ".join(titles))
    w("")
    w(f"## Field refresh")
    fr = CFG.get("field_review") or {}
    w(f"- Last full check: candidates {fr.get('candidates')}, Senate {fr.get('senate')}. Changes on the last run: "
      + ("; ".join(fr.get("last_changes") or []) or "none"))
    path = os.path.join(ROOT, "data", "bundle", "2028", f"weekly-{today}.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print(f"weekly plan: {since} to {today}; {os.path.relpath(path, ROOT)}")


def validate(text):
    problems = []
    if not re.match(r"^# 2028 week in review: ", text):
        problems.append("title must start with '# 2028 week in review: '")
    found = re.findall(r"^## (.+?)\s*$", text, re.M)
    if found != SECTIONS:
        problems.append(f"sections must be {SECTIONS}, found {found}")
    words = len(re.sub(r"https?://\S+", "", text).split())
    if words > 560:
        problems.append(f"{words} words; keep it under 500")
    if BANNED.search(text):
        problems.append(f"prediction language: {BANNED.search(text).group(0)!r}")
    if "news.google.com" in text:
        problems.append("Google News links are not sources; link the outlet's article")
    if SITE not in text:
        problems.append(f"end with the site link {SITE}")
    parts = dict(re.findall(r"^## (.+?)\s*\n(.*?)(?=^## |\Z)", text, re.M | re.S))
    for sec in ("The big picture", "Who moved", "Senate"):
        if sec in parts and "http" not in parts[sec]:
            problems.append(f"'{sec}' has no source link")
    for sec in ("Who moved", "Coming up", "Senate"):
        for b in re.findall(r"^\s*-\s+(.+)$", parts.get(sec, ""), re.M):
            if "http" not in b and not re.search(r"\bnothing\b|\bno (?:change|new)", b, re.I):
                problems.append(f"'{sec}' bullet without a source: {b[:70]}")
    return problems, words


def publish(today):
    src = os.path.join(ROOT, "data", "weekly", "2028", f"{today}.md")
    if not os.path.exists(src):
        sys.exit(f"no review at {os.path.relpath(src, ROOT)}")
    text = open(src, encoding="utf-8").read()
    problems, words = validate(text)
    if problems:
        sys.exit("weekly review not published:\n- " + "\n- ".join(problems))
    os.makedirs(WEEKLY_DIR, exist_ok=True)
    open(os.path.join(WEEKLY_DIR, f"{today}.md"), "w", encoding="utf-8").write(text)
    idx = load(os.path.join(WEEKLY_DIR, "index.json"), {"dates": []})
    big = re.search(r"^## The big picture\s*\n(.*?)(?=^## )", text, re.M | re.S)
    lead = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", big.group(1)).strip() if big else ""
    entry = {"date": today, "title": text.splitlines()[0][2:].strip(), "lead": lead[:600]}
    idx["dates"] = sorted([d for d in idx.get("dates", []) if d["date"] != today] + [entry], key=lambda d: d["date"], reverse=True)
    dump(idx, os.path.join(WEEKLY_DIR, "index.json"))
    status = load(os.path.join(DOCS, "status.json"), {}) or {}
    status["weekly"] = today
    dump(status, os.path.join(DOCS, "status.json"))
    print(f"published 2028 weekly review {today} ({words} words)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["plan", "publish"])
    ap.add_argument("--date")
    ap.add_argument("--since")
    args = ap.parse_args()
    today = args.date or chicago_now().date().isoformat()
    if args.cmd == "plan":
        idx = load(os.path.join(WEEKLY_DIR, "index.json"), {"dates": []})
        prev = [d["date"] for d in idx.get("dates", []) if d["date"] < today]
        since = args.since or (max(prev) if prev else (dt.date.fromisoformat(today) - dt.timedelta(days=7)).isoformat())
        plan(today, since)
    else:
        publish(today)


if __name__ == "__main__":
    main()
