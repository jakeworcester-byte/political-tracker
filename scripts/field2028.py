#!/usr/bin/env python3
"""Weekly 2028 field refresh: re-verify every candidate's and every Senate seat's status (stdlib only).

The daily check only changes a status when a fresh headline confirms it, so entries that were thin or
stale from the start drift. Once a week the routine re-checks the whole field against current
reporting. This script does the bookkeeping around that research; the research itself is done by the
routine (Claude), split into parallel batches.

  plan   python3 scripts/field2028.py plan [--date YYYY-MM-DD]
         Writes data/bundle/2028/field-<date>.md: the research batches (people and seats, with their
         current status, date, source and flags), the status definitions, the sourcing rules and the
         exact line format to return. Prints the batch count.

  apply  python3 scripts/field2028.py apply <results.txt> [--date YYYY-MM-DD] [--dry-run]
         Reads the research results (one pipe-separated line per entry, format below), validates every
         line, and only if all lines are valid updates config/2028.json and records the review in
         config/2028.json -> field_review. Prints the changes and flags any change that is a news
         trigger under config/rubric.md "2028" (a declaration, an exploratory committee, a ruling-out,
         a withdrawal, a retirement or a run for other office), so the routine can decide on an alert.
         Exit 1 and nothing written if any line is invalid.

Result line formats (fields separated by " | "):
  CAND | <name exactly as listed> | <status> | <YYYY-MM-DD> | <url> | <note>
  NEW  | <name> | <party D/R/I> | <role> | <status> | <YYYY-MM-DD> | <url> | <note>
  SEAT | <key, e.g. SEN-WI> | <seat status> | <YYYY-MM-DD> | <url> | <note>
  CHAL | <key> | <name> | <party> | <status words, e.g. declared, exploring, mentioned> | <url>
Lines starting with # and blank lines are ignored.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG_PATH = os.path.join(ROOT, "config", "2028.json")

CAND_STATUS = ["declared", "exploring", "considering", "mentioned", "signaled_no", "declined", "withdrew"]
SEAT_STATUS = ["running", "retiring", "other office", "undecided", "appointee"]
# Changes that are news triggers under the rubric (the routine still confirms at the source before alerting).
CAND_TRIGGER_TO = {"declared", "exploring", "declined", "withdrew"}
SEAT_TRIGGER_TO = {"retiring", "other office"}
BAD_HOSTS = ("wikipedia.org", "news.google.com", "hoodline.com", "howl.link", "democracydocket.com")
STALE_DAYS = 45
BATCH_SIZE = 11

DEFINITIONS = """Candidate status (pick exactly one):
- declared: formally announced a campaign or filed with the FEC.
- exploring: formed an exploratory committee.
- considering: on the record saying they are weighing a run, or concrete reported steps (campaign staff hired, a campaign chair named, a federal PAC built for a run, early-state travel framed as testing a run).
- mentioned: only others speculate; the person has not said they are weighing it.
- signaled_no: said they don't plan or intend to run, "zero/no interest", "probably not", a full-term pledge, or chose another race; anything short of an unequivocal ruling-out.
- declined: an unequivocal, definitive statement that they will not run in 2028 (e.g. "I am not running for president in 2028 and I'm not going to change my mind").
- withdrew: was declared and dropped out.
Be strict on declined. When in doubt between signaled_no and declined, choose signaled_no.

Senate seat status (the incumbent's plans):
- running: the incumbent has said they will seek re-election (or has filed).
- retiring: the incumbent has announced they will not run again.
- other office: the incumbent is running for another office in 2028 (president, governor).
- undecided: the incumbent has said they have not decided.
- appointee: an appointed senator; the seat is filled by special election.
Use undecided only when the incumbent has said so; if nothing on the record can be found, keep the current status and say so in the note."""

SOURCING = """Sourcing rules: use WebSearch and read the article (WebFetch) before relying on it. Cite the original article from a reputable outlet (AP, Reuters, NYT, WaPo, Politico, The Hill, Axios, NBC/CBS/ABC/CNN/Fox, NPR, or the leading local outlet), or a syndicated copy when the original blocks fetches (say so in the note). Never cite Wikipedia, Google News links, partisan or campaign sites, or content farms (Hoodline, Howl.Link). The date is the date of the statement or event that sets the status, not the article's date if they differ. Notes are one plain sentence, paraphrased, under 200 characters. Every entry gets a line, including unchanged ones (refresh the date and source to the most recent confirming report)."""


def load_cfg():
    return json.load(open(CFG_PATH, encoding="utf-8"))


def save_cfg(cfg):
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
        f.write("\n")


def chicago_today():
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("America/Chicago")).date()
    except Exception:  # noqa: BLE001
        return (dt.datetime.utcnow() - dt.timedelta(hours=6)).date()


def flags_for(date, url, status, today):
    out = []
    if not status:
        out.append("NO STATUS")
    if not date:
        out.append("no date")
    else:
        try:
            age = (today - dt.date.fromisoformat(date)).days
            if age > STALE_DAYS:
                out.append(f"{age} days old")
        except ValueError:
            out.append("bad date")
    if not url:
        out.append("no source")
    elif any(h in urllib.parse.urlparse(url).netloc for h in BAD_HOSTS):
        out.append("weak source")
    return out


def review_due(cfg, today):
    """The refresh is due on Mondays, or when the last review is more than 7 days old or missing."""
    fr = cfg.get("field_review") or {}
    last = [fr.get("candidates"), fr.get("senate")]
    if any(not x for x in last):
        return True, "a part of the field has never been fully reviewed"
    oldest = min(dt.date.fromisoformat(x) for x in last)
    if (today - oldest).days > 7:
        return True, f"last full review {oldest.isoformat()}"
    if today.weekday() == 0 and oldest < today:
        return True, "Monday"
    return False, f"last full review {oldest.isoformat()}"


def plan(args):
    cfg = load_cfg()
    today = dt.date.fromisoformat(args.date) if args.date else chicago_today()
    cands = cfg["president"]["candidates"]
    seats = cfg["senate"]["seats"]
    batches = []
    for party, label in (("D", "Democrats"), ("R", "Republicans"), ("I", "Independents")):
        group = [c for c in cands if c["party"] == party]
        n = max(1, -(-len(group) // BATCH_SIZE)) if group else 0
        for i in range(n):
            part = group[i::n]
            batches.append((f"{label} {i + 1} of {n}" if n > 1 else label, "CAND", part))
    n = max(1, -(-len(seats) // (BATCH_SIZE + 7)))
    for i in range(n):
        batches.append((f"Senate seats {i + 1} of {n}", "SEAT", seats[i::n]))

    lines = [f"# 2028 field refresh: {today.isoformat()}", "",
             "Run one research subagent per batch, in parallel, with the brief below. Collect every agent's lines into one "
             f"results file (for example data/bundle/2028/field-{today.isoformat()}-results.txt) and apply it with "
             "`python3 scripts/field2028.py apply <file>`.", "", "## Brief for every batch", "",
             f"Today is {today.isoformat()}. Verify each entry's CURRENT status against the most recent reputable reporting, "
             "and look for anyone significant missing from the list (a new declaration, exploratory committee, or definitive "
             "ruling-out in the last month; for Senate seats, a major declared challenger).", "", DEFINITIONS, "", SOURCING, "",
             "Return only result lines in this format, no other commentary (fields separated by ' | '):",
             "  CAND | <name exactly as listed> | <status> | <YYYY-MM-DD> | <url> | <note>",
             "  NEW  | <name> | <party D/R/I> | <role> | <status> | <YYYY-MM-DD> | <url> | <note>",
             "  SEAT | <key> | <seat status> | <YYYY-MM-DD> | <url> | <note>",
             "  CHAL | <key> | <name> | <party> | <declared/exploring/considering/mentioned> | <url>", ""]
    for title, kind, items in batches:
        lines += [f"## Batch: {title} ({len(items)})", ""]
        for it in items:
            if kind == "CAND":
                fl = flags_for(it.get("date"), it.get("url"), it.get("status"), today)
                lines.append(f"- CAND | {it['name']} | {it.get('status')} | {it.get('date') or '-'} | {it.get('url') or '-'} | "
                             f"{it.get('role') or ''}; {it.get('note') or ''}" + (f"  [{', '.join(fl)}]" if fl else ""))
            else:
                fl = flags_for(it.get("status_date"), it.get("status_url"), it.get("status"), today)
                ch = "; ".join(f"{c['name']} ({c['party']}, {c['status']})" for c in it.get("challengers", []))
                lines.append(f"- SEAT | {it['key']} | {it.get('status') or '-'} | {it.get('status_date') or '-'} | "
                             f"{it.get('status_url') or '-'} | {it['incumbent']} ({it['party']}); {it.get('status_note') or ''}"
                             + (f"; field: {ch}" if ch else "") + (f"  [{', '.join(fl)}]" if fl else ""))
        lines.append("")
    path = os.path.join(ROOT, "data", "bundle", "2028", f"field-{today.isoformat()}.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w", encoding="utf-8").write("\n".join(lines))
    due, why = review_due(cfg, today)
    print(f"field plan: {len(batches)} batches ({len(cands)} people, {len(seats)} seats); {'due' if due else 'not due'} ({why}); "
          f"{os.path.relpath(path, ROOT)}")


def valid_url(u):
    p = urllib.parse.urlparse(u)
    return p.scheme in ("http", "https") and p.netloc and not any(h in p.netloc for h in BAD_HOSTS)


def valid_date(s, today):
    try:
        d = dt.date.fromisoformat(s)
    except ValueError:
        return False
    return d <= today + dt.timedelta(days=1)


def apply(args):
    cfg = load_cfg()
    today = dt.date.fromisoformat(args.date) if args.date else chicago_today()
    cands = {c["name"]: c for c in cfg["president"]["candidates"]}
    seats = {s["key"]: s for s in cfg["senate"]["seats"]}
    errors, ops = [], []
    for n, raw in enumerate(open(args.results, encoding="utf-8"), 1):
        line = raw.strip().lstrip("-").strip()
        if not line or line.startswith("#"):
            continue
        f = [x.strip() for x in line.split(" | ")]
        kind = f[0].upper()
        where = f"line {n}"
        if kind == "CAND" and len(f) == 6:
            _, name, st, date, url, note = f
            if name not in cands:
                errors.append(f"{where}: unknown candidate {name!r} (use NEW to add)")
            elif st not in CAND_STATUS:
                errors.append(f"{where}: bad status {st!r}")
            elif not valid_date(date, today):
                errors.append(f"{where}: bad date {date!r}")
            elif not valid_url(url):
                errors.append(f"{where}: unusable source {url!r}")
            elif not note or len(note) > 240:
                errors.append(f"{where}: note missing or too long")
            else:
                ops.append(("CAND", name, st, date, url, note))
        elif kind == "NEW" and len(f) == 8:
            _, name, party, role, st, date, url, note = f
            if name in cands:
                errors.append(f"{where}: {name!r} already listed (use CAND)")
            elif party not in ("D", "R", "I") or st not in CAND_STATUS or not valid_date(date, today) or not valid_url(url) or not note:
                errors.append(f"{where}: invalid NEW line")
            else:
                ops.append(("NEW", name, party, role, st, date, url, note))
        elif kind == "SEAT" and len(f) == 6:
            _, key, st, date, url, note = f
            if key not in seats:
                errors.append(f"{where}: unknown seat {key!r}")
            elif st not in SEAT_STATUS:
                errors.append(f"{where}: bad seat status {st!r}")
            elif not valid_date(date, today) or not valid_url(url) or not note or len(note) > 240:
                errors.append(f"{where}: invalid SEAT line")
            else:
                ops.append(("SEAT", key, st, date, url, note))
        elif kind == "CHAL" and len(f) == 6:
            _, key, name, party, st, url = f
            if key not in seats or not valid_url(url) or not name or not st:
                errors.append(f"{where}: invalid CHAL line")
            else:
                ops.append(("CHAL", key, name, party, st, url))
        else:
            errors.append(f"{where}: unrecognized line: {line[:80]}")
    if errors:
        print("field apply: nothing written; fix these lines:")
        print("\n".join("  " + e for e in errors))
        sys.exit(1)

    changes, triggers, seen_c, seen_s = [], [], set(), set()
    for op in ops:
        if op[0] == "CAND":
            _, name, st, date, url, note = op
            c = cands[name]
            seen_c.add(name)
            if c.get("status") != st:
                changes.append(f"{name}: {c.get('status')} -> {st}")
                if st in CAND_TRIGGER_TO:
                    triggers.append(f"{name} is now '{st}' ({date}, {url})")
            c.update(status=st, date=date, url=url, note=note)
        elif op[0] == "NEW":
            _, name, party, role, st, date, url, note = op
            c = {"name": name, "party": party, "role": role, "status": st, "date": date, "url": url, "note": note}
            cfg["president"]["candidates"].append(c)
            cands[name] = c
            seen_c.add(name)
            changes.append(f"{name}: added as {st}")
            if st in CAND_TRIGGER_TO:
                triggers.append(f"{name} added as '{st}' ({date}, {url})")
        elif op[0] == "SEAT":
            _, key, st, date, url, note = op
            s = seats[key]
            seen_s.add(key)
            if s.get("status") != st:
                changes.append(f"{key} ({s['incumbent']}): {s.get('status')} -> {st}")
                if st in SEAT_TRIGGER_TO:
                    triggers.append(f"{key}: {s['incumbent']} is now '{st}' ({date}, {url})")
            s.update(status=st, status_date=date, status_url=url, status_note=note)
        elif op[0] == "CHAL":
            _, key, name, party, st, url = op
            chal = seats[key].setdefault("challengers", [])
            ex = next((c for c in chal if re.sub(r"[^a-z]", "", c["name"].lower()).endswith(re.sub(r"[^a-z]", "", name.lower()))), None)
            if ex:
                if ex.get("status") != st:
                    changes.append(f"{key} challenger {name}: {ex.get('status')} -> {st}")
                ex.update(status=st, url=url)
            else:
                chal.append({"name": name, "party": party, "status": st, "url": url})
                changes.append(f"{key} challenger added: {name} ({party}, {st})")
                if st == "declared":
                    triggers.append(f"{key}: challenger {name} ({party}) declared ({url}); a trigger only if a major candidate")

    missing_c = sorted(set(cands) - seen_c)
    missing_s = sorted(set(seats) - seen_s)
    fr = cfg.setdefault("field_review", {})
    if seen_c and not missing_c:
        fr["candidates"] = today.isoformat()
    if seen_s and not missing_s:
        fr["senate"] = today.isoformat()
    fr["last_run"] = today.isoformat()
    fr["last_changes"] = changes
    fr.setdefault("_comment", "Weekly re-verification of every candidate and Senate seat status (scripts/field2028.py; "
                  "ROUTINE_PROMPT.md 2028 mode, step Y1b). candidates/senate are the dates of the last complete review of each.")
    if not args.dry_run:
        cfg["as_of"] = today.isoformat()
        save_cfg(cfg)
    print(f"field apply{' (dry run)' if args.dry_run else ''}: {len(ops)} lines, {len(changes)} changes")
    for c in changes:
        print("  change: " + c)
    for t in triggers:
        print("  POSSIBLE TRIGGER: " + t)
    if missing_c:
        print(f"  not reviewed (candidates): {', '.join(missing_c)}")
    if missing_s:
        print(f"  not reviewed (seats): {', '.join(missing_s)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--date")
    a = sub.add_parser("apply")
    a.add_argument("results")
    a.add_argument("--date")
    a.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    plan(args) if args.cmd == "plan" else apply(args)


if __name__ == "__main__":
    main()
