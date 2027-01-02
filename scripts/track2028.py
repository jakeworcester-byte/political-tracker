#!/usr/bin/env python3
"""2028 tracker: the presidential race and every 2028 Senate race (stdlib only).

Reads config/2028.json and pulls:
  * prediction markets by candidate: Polymarket (Gamma API) and Kalshi (public API) for each party's
    nomination and the general election
  * Trump job approval: Silver Bulletin's published average (its chart data), falling back to a simple
    average of VoteHub approval polls (14 days, 30 if fewer than 3 polls)
  * national primary polling: Wikipedia's 2028 primary polling tables, averaged over recent polls
  * Senate: the seat list in config/2028.json, plus forecaster ratings from Wikipedia's
    2028 Senate page once any forecaster publishes them
  * news leads: Google News searches (national, each listed candidate, each Senate seat) and the
    standing RSS feeds filtered for 2028

Then compares today with the baseline saved at the last alert (docs/data/2028/alert_state.json) and
lists the automatic triggers that fired (thresholds in config/2028.json -> alerts; rules in
config/rubric.md "2028"). It never decides on its own that news is significant: it lists the
leads, and the routine applies the rubric.

Writes data/raw/<date>/2028/*.json, docs/data/2028/latest.json, docs/data/2028/history.json,
docs/data/2028/status.json and data/bundle/2028/<date>.md (the digest the routine reads).
Never exits non-zero for a source failure; failures are listed in the digest's coverage section.

Usage: python3 scripts/track2028.py [--date YYYY-MM-DD] [--skip news,feeds,polls,markets,approval,senate]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import statistics
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from collect import (CONFIG as SOURCES, Coverage, STATES, STATE_BY_ABBR, TableParser, fetch,  # noqa: E402
                     parse_feed, parse_ratings_table)
from results import chicago_now  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = json.load(open(os.path.join(ROOT, "config", "2028.json"), encoding="utf-8"))
DOCS = os.path.join(ROOT, "docs", "data", "2028")
PARTY_NAME = {"D": "Democratic", "R": "Republican"}


def dump(obj, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
        f.write("\n")


def load(path, default=None):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def norm_name(s):
    return re.sub(r"[^a-z]", "", (s or "").lower())


# --------------------------------------------------------------------------- markets

def polymarket_event(slug):
    """One Polymarket event -> [{name, pct}] for each candidate market with a price."""
    status, body = fetch(f"https://gamma-api.polymarket.com/events?slug={urllib.parse.quote(slug)}", accept="application/json")
    if status != 200:
        raise RuntimeError(f"HTTP {status}")
    arr = json.loads(body.decode("utf-8"))
    if not arr:
        raise RuntimeError("event not found")
    out = []
    for m in arr[0].get("markets", []):
        if m.get("closed") or m.get("active") is False:
            continue
        try:
            prices = [float(x) for x in json.loads(m.get("outcomePrices") or "[]")]
        except Exception:  # noqa: BLE001
            prices = []
        if not prices:
            continue
        # Illiquid contracts show a meaningless midpoint (no bid, ask near 1): use the last trade, or skip.
        bid, ask = float(m.get("bestBid") or 0), float(m.get("bestAsk") or 1)
        if bid <= 0 or ask - bid > 0.10:
            if m.get("lastTradePrice") in (None, "", 0, "0"):
                continue
            prices[0] = float(m["lastTradePrice"])
        name = m.get("groupItemTitle")
        if not name:
            q = re.match(r"Will (.+?) win", m.get("question") or "")
            name = q.group(1) if q else m.get("question")
        out.append({"name": name.strip(), "pct": round(100 * prices[0], 1), "volume": float(m.get("volume") or 0)})
    return out


def kalshi_event(event_ticker):
    """One Kalshi event -> [{name, pct}]. Prices come in cents (or dollars in newer fields)."""
    base = "https://api.elections.kalshi.com/trade-api/v2"
    time.sleep(5)  # Kalshi answers too_many_requests when calls come less than ~3 seconds apart
    status, body = fetch(f"{base}/markets?event_ticker={urllib.parse.quote(event_ticker)}&limit=200", accept="application/json")
    if status != 200:
        raise RuntimeError(f"HTTP {status}")
    out = []
    for m in json.loads(body.decode("utf-8")).get("markets", []):
        if m.get("status") not in (None, "active", "open", "initialized"):
            continue

        def cents(key):
            v = m.get(key)
            if v in (None, ""):
                v2 = m.get(key + "_dollars")
                return None if v2 in (None, "") else 100 * float(v2)
            return float(v)
        price = cents("last_price")
        bid, ask = cents("yes_bid"), cents("yes_ask")
        if (not price) and bid is not None and ask:
            price = (bid + ask) / 2
        if price is None:
            continue
        name = m.get("yes_sub_title") or m.get("subtitle") or m.get("title") or m.get("ticker")
        out.append({"name": name.strip(), "pct": round(price, 1), "volume": float(m.get("volume") or 0)})
    return out


STALE_DAYS = 7  # how long a source's last good read stands in for it after it fails


def fresh_enough(as_of, today, days=STALE_DAYS):
    try:
        return (dt.date.fromisoformat(today) - dt.date.fromisoformat((as_of or "")[:10])).days <= days
    except ValueError:
        return False


def carried(section, today, fallback=None):
    """A copy of yesterday's section marked stale, if its data is recent enough to show; else None.
    fallback: the date to assume when the section predates the 'fetched' field (the previous run date)."""
    fetched = section.get("fetched") or fallback if section else None
    if not section or not fresh_enough(fetched or "", today):
        return None
    return {**section, "fetched": fetched, "stale": True}  # keeps the original read date, so it ages out


def collect_markets(cov, raw_dir, today, prev=None):
    """Returns {market_id: {label, sources: [{source, url, as_of, rows:[{name,pct}], stale?}], board: [{name, pct, by_source}]}}.
    A source that fails today keeps its last good read (marked stale, with its own as_of) for up to STALE_DAYS, so one
    rate-limited request neither blanks the site nor swings the cross-source average and fakes a market move."""
    out = {}
    prev = prev or {}
    for mk in CFG["markets"]:
        entry = {"label": mk["label"], "sources": [], "board": []}
        for src in mk.get("sources", []):
            t0 = time.time()
            name = f"{src['source']}: {mk['label']}"
            try:
                rows = polymarket_event(src["slug"]) if src["source"] == "Polymarket" else kalshi_event(src["event"])
                rows = [r for r in rows if r["pct"] >= 0.5]
                rows.sort(key=lambda r: -r["pct"])
                if not rows:
                    raise RuntimeError("no candidates priced")
                entry["sources"].append({"source": src["source"], "url": src["url"], "rows": rows,
                                         "as_of": dt.datetime.now(dt.timezone.utc).isoformat()})
                cov.add(f"market_{mk['id']}_{src['source'].lower()}", name, True, f"{len(rows)} candidates priced",
                        count=len(rows), seconds=time.time() - t0)
            except Exception as e:  # noqa: BLE001
                old = next((s for s in (prev.get(mk["id"]) or {}).get("sources", []) if s["source"] == src["source"]), None)
                keep = old if old and fresh_enough(old.get("as_of"), today) else None
                if keep:
                    entry["sources"].append({**keep, "stale": True})
                cov.add(f"market_{mk['id']}_{src['source'].lower()}", name, False, f"{type(e).__name__}: {e}"
                        + (f"; showing last good read from {keep['as_of'][:10]}" if keep else ""), seconds=time.time() - t0)
        # Board: average across sources by candidate (names matched loosely), top 10.
        by = {}
        for s in entry["sources"]:
            for r in s["rows"]:
                k = norm_name(r["name"])
                b = by.setdefault(k, {"name": r["name"], "by_source": {}})
                b["by_source"][s["source"]] = r["pct"]
        for b in by.values():
            b["pct"] = round(statistics.mean(b["by_source"].values()), 1)
        entry["board"] = sorted(by.values(), key=lambda b: -b["pct"])[:10]
        out[mk["id"]] = entry
    dump(out, os.path.join(raw_dir, "markets.json"))
    return out


# --------------------------------------------------------------------------- approval

def silver_bulletin_approval():
    """Silver Bulletin's published approval average (Datawrapper chart data): the chart page redirects to its
    current version, whose dataset.csv holds the daily series (modeldate, approve, disapprove, ...)."""
    import csv
    import io
    cfg = CFG["approval"]
    status, body = fetch(cfg["chart_url"], accept="text/html")
    if status != 200:
        raise RuntimeError(f"chart page HTTP {status}")
    ver = re.search(re.escape(cfg["chart_id"]) + r"/(\d+)/", body.decode("utf-8", "replace"))
    if not ver:
        raise RuntimeError("chart version not found")
    status, body = fetch(f"https://datawrapper.dwcdn.net/{cfg['chart_id']}/{ver.group(1)}/dataset.csv")
    if status != 200:
        raise RuntimeError(f"dataset HTTP {status}")
    series = []
    for r in csv.DictReader(io.StringIO(body.decode("utf-8", "replace"))):
        try:
            d = dt.datetime.strptime(r["modeldate"], "%m/%d/%Y").date().isoformat()
            series.append({"date": d, "approve": round(float(r["approve"]), 1), "disapprove": round(float(r["disapprove"]), 1)})
        except (KeyError, ValueError):
            continue
    if not series:
        raise RuntimeError("no rows in dataset")
    series.sort(key=lambda x: x["date"])
    last = series[-1]
    return {"approve": last["approve"], "disapprove": last["disapprove"], "net": round(last["approve"] - last["disapprove"], 1),
            "as_of": last["date"], "source": "Silver Bulletin", "source_url": cfg["page_url"], "method": "Silver Bulletin's polling average",
            "series": [{"date": x["date"], "net": round(x["approve"] - x["disapprove"], 1)} for x in series[-400:]]}


def votehub_approval(today):
    src = next(s for s in SOURCES["structured"] if s["id"] == "votehub_polls")
    status, body = fetch(src["url"], accept="application/json", timeout=90)
    if status != 200:
        raise RuntimeError(f"HTTP {status}")
    polls = [p for p in json.loads(body.decode("utf-8"))
             if p.get("poll_type") == "approval" and (p.get("subject") or "").lower() == "donald trump"]

    def ad(p):
        a = d = None
        for x in p.get("answers") or []:
            c = (x.get("choice") or "").lower()
            if c.startswith("approve"):
                a = x.get("pct")
            elif c.startswith("disapprove"):
                d = x.get("pct")
        return (float(a), float(d)) if a is not None and d is not None else None

    for days in (14, 30):
        since = (dt.date.fromisoformat(today) - dt.timedelta(days=days)).isoformat()
        rows = [p for p in polls if (p.get("end_date") or "") >= since and ad(p) and not p.get("internal")]
        if len(rows) >= 3:
            break
    if not rows:
        raise RuntimeError("no recent approval polls")
    vals = [ad(p) for p in rows]
    a, d = round(statistics.mean(v[0] for v in vals), 1), round(statistics.mean(v[1] for v in vals), 1)
    return {"approve": a, "disapprove": d, "net": round(statistics.mean(v[0] - v[1] for v in vals), 1),
            "as_of": max(p["end_date"] for p in rows), "source": "VoteHub", "source_url": "https://votehub.com/polls/approval",
            "method": f"simple average of {len(rows)} polls over {days} days (fallback source)"}


def collect_approval(cov, raw_dir, today):
    """Silver Bulletin's average first; a simple VoteHub poll average only if that fails."""
    errors = []
    for name, fn in (("Silver Bulletin", silver_bulletin_approval), ("VoteHub", lambda: votehub_approval(today))):
        t0 = time.time()
        try:
            out = {**fn(), "fetched": today}
            dump(out, os.path.join(raw_dir, "approval.json"))
            cov.add("approval", f"Trump approval ({name})", True, f"{out['approve']}/{out['disapprove']} as of {out['as_of']}"
                    + (f"; primary source failed: {errors[0]}" if errors else ""), seconds=time.time() - t0)
            return out
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {type(e).__name__}: {e}")
    cov.add("approval", "Trump approval", False, "; ".join(errors))
    return None


# --------------------------------------------------------------------------- primary polls

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def poll_end_date(text, year_hint):
    """'Nov 20–23, 2026' / 'Nov 28 – Dec 2, 2026' / 'Dec 1, 2026' -> ISO end date."""
    t = text.replace("–", "-").replace("—", "-")
    ym = re.findall(r"(20\d\d)", t)
    year = int(ym[-1]) if ym else year_hint
    parts = re.findall(r"([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2})", t)
    if not parts:
        return None
    mon, day = parts[-1]
    tail = re.search(r"-\s*(\d{1,2})\s*,?\s*(?:20\d\d)?\s*$", t)
    if tail and len(parts) == 1:
        day = tail.group(1)
    m = MONTHS.get(mon.lower())
    if not m:
        return None
    try:
        return dt.date(year, m, int(day)).isoformat()
    except ValueError:
        return None


def parse_primary_table(html, today):
    """Find the national primary polling table: header with 'Poll source' then candidate columns with %."""
    p = TableParser()
    p.feed(html)
    year = int(today[:4])
    best = None
    for t in p.tables:
        if not t["rows"]:
            continue
        hdr_i = next((i for i, r in enumerate(t["rows"][:3]) if any("poll source" in c["text"].lower() for c in r)), None)
        if hdr_i is None:
            continue
        hdr = [c["text"] for c in t["rows"][hdr_i]]
        lower = [h.lower() for h in hdr]
        try:
            i_src = next(i for i, h in enumerate(lower) if "poll source" in h)
            i_date = next(i for i, h in enumerate(lower) if "date" in h)
        except StopIteration:
            continue
        skip = {"sample size", "margin of error", "margin", "other", "others", "undecided", "lead"}
        cand_cols = [(i, re.sub(r"\[.*?\]", "", h).strip()) for i, h in enumerate(hdr)
                     if i > i_date and h and not any(h.lower().startswith(s) for s in skip)]
        polls = []
        for r in t["rows"][hdr_i + 1:]:
            cells = [c["text"] for c in r]
            if len(cells) != len(hdr):
                continue  # rows with merged cells (notes, spanned "—") are skipped rather than misread
            end = poll_end_date(cells[i_date], year)
            if not end:
                continue
            vals = {}
            for i, name in cand_cols:
                m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*%", cells[i])
                if m:
                    vals[name] = float(m.group(1))
            if len(vals) >= 2:
                polls.append({"pollster": cells[i_src], "end_date": end, "pct": vals})
        if polls and (best is None or max(x["end_date"] for x in polls) > max(x["end_date"] for x in best)):
            best = polls
    return best or []


def collect_primary_polls(cov, raw_dir, today):
    out = {}
    cfg = CFG["primary_polls"]
    for party, url in cfg["wikipedia"].items():
        t0 = time.time()
        label = f"{PARTY_NAME[party]} primary polls (Wikipedia)"
        try:
            status, body = fetch(url, accept="text/html")
            if status != 200:
                raise RuntimeError(f"HTTP {status}")
            polls = parse_primary_table(body.decode("utf-8", "replace"), today)
            since = (dt.date.fromisoformat(today) - dt.timedelta(days=cfg["window_days"])).isoformat()
            recent = sorted([x for x in polls if x["end_date"] >= since], key=lambda x: x["end_date"], reverse=True)
            if len(recent) < cfg["min_polls"]:
                recent = sorted(polls, key=lambda x: x["end_date"], reverse=True)[:cfg["min_polls"]]
            names = {}
            for x in recent:
                for n, v in x["pct"].items():
                    names.setdefault(n, []).append(v)
            # A candidate not offered in a poll is not counted as 0; average only where offered, and require half the polls.
            avg = [{"name": n, "pct": round(statistics.mean(v), 1), "n_polls": len(v)} for n, v in names.items()
                   if len(v) >= max(1, len(recent) // 2)]
            avg.sort(key=lambda a: -a["pct"])
            out[party] = {"source_url": url, "n_polls": len(recent), "window_days": cfg["window_days"], "fetched": today,
                          "latest_poll": recent[0] if recent else None, "average": avg[:10], "polls": recent[:12]}
            cov.add(f"primary_{party}", label, bool(recent), f"{len(recent)} polls used of {len(polls)} parsed",
                    count=len(recent), seconds=time.time() - t0)
        except Exception as e:  # noqa: BLE001
            cov.add(f"primary_{party}", label, False, f"{type(e).__name__}: {e}", seconds=time.time() - t0)
    dump(out, os.path.join(raw_dir, "primary_polls.json"))
    return out


# --------------------------------------------------------------------------- Senate

def collect_senate(cov, raw_dir, today):
    seats = CFG["senate"]["seats"]
    t0 = time.time()
    url = CFG["senate"]["wikipedia"]
    ratings, forecasters, read_ok = {}, [], False
    try:
        status, body = fetch(url, accept="text/html")
        if status != 200:
            raise RuntimeError(f"HTTP {status}")
        try:
            data = parse_ratings_table(body.decode("utf-8", "replace"), "Senate")
            forecasters = data["forecasters"]
            for r in data["races"]:
                ratings[r["key"]] = {k: v["rating"] for k, v in r["ratings"].items()}
            detail = f"ratings table: {len(ratings)} races, {len(forecasters)} forecasters"
        except RuntimeError as e:
            detail = f"page read; no ratings table yet ({e})"
        read_ok = True
        cov.add("senate_wiki", "2028 Senate page (Wikipedia)", True, detail, count=len(ratings), seconds=time.time() - t0)
    except Exception as e:  # noqa: BLE001
        cov.add("senate_wiki", "2028 Senate page (Wikipedia)", False, f"{type(e).__name__}: {e}", seconds=time.time() - t0)
    order = ["Solid D", "Likely D", "Lean D", "Tilt D", "Tossup", "Tilt R", "Lean R", "Likely R", "Solid R"]
    out_seats = []
    for s in seats:
        r = ratings.get(s["key"], {})
        scores = sorted(order.index(v) - 4 for v in r.values() if v in order)
        consensus = None
        if scores:
            consensus = order[int(statistics.median(scores)) + 4]  # int() truncates toward 0: ties go toward Tossup
        out_seats.append({**s, "ratings": r, "consensus": consensus})
    out = {"source_url": url, "forecasters": forecasters, "seats": out_seats, "fetched": today if read_ok else None,
           "composition": CFG["senate"].get("composition"), "has_ratings": bool(ratings)}
    dump(out, os.path.join(raw_dir, "senate.json"))
    return out


# --------------------------------------------------------------------------- news

def gnews(q, cutoff, limit):
    gn = SOURCES["google_news"]
    status, body = fetch(gn["template"].format(query=urllib.parse.quote(q)), accept="application/rss+xml, application/xml, text/xml", timeout=30)
    if status != 200:
        raise RuntimeError(f"HTTP {status}")
    _, items = parse_feed(body)
    kept = []
    excluded = [x.lower() for x in CFG["news"].get("excluded_outlets", [])]
    for it in items:
        if it["published"] and it["published"] < cutoff:
            continue
        m = re.match(r"^(.*)\s-\s([^-]+)$", it["title"])
        outlet = it["source_title"] or (m.group(2).strip() if m else "")
        if outlet.lower() in excluded:
            continue
        kept.append({"title": m.group(1).strip() if m else it["title"], "outlet": outlet, "link": it["link"], "published": it["published"]})
        if len(kept) >= limit:
            break
    return kept


def collect_news(cov, raw_dir, now, senate):
    cfg = CFG["news"]
    cutoff = (now - dt.timedelta(days=cfg["lookback_days"])).isoformat()
    t0 = time.time()
    out = {"national": {}, "candidates": {}, "senate": {}, "errors": []}
    jobs = [("national", q, q) for q in cfg["national_queries"]]
    for c in CFG["president"]["candidates"]:
        if c.get("major", True):  # everyone notable, including those who ruled it out: a reversal is news
            jobs.append(("candidates", c["name"], cfg["candidate_query"].format(name=c["name"])))
    for s in senate["seats"]:
        jobs.append(("senate", s["key"], cfg["senate_query"].format(state=s["state"])))
    for bucket, key, q in jobs:
        try:
            out[bucket][key] = {"query": q, "items": gnews(q, cutoff, cfg["max_items"])}
            time.sleep(0.4)
        except Exception as e:  # noqa: BLE001
            out["errors"].append(f"{key}: {type(e).__name__}: {e}")
    n = sum(len(v["items"]) for b in ("national", "candidates", "senate") for v in out[b].values())
    cov.add("google_news_2028", "Google News 2028 searches", len(out["errors"]) < len(jobs),
            f"{len(jobs)} queries, {n} items" + (f"; {len(out['errors'])} errors" if out["errors"] else ""), count=n, seconds=time.time() - t0)
    # Standing RSS feeds, filtered to items that mention 2028.
    t0 = time.time()
    feeds, ok, fail = [], 0, 0
    fcut = (now - dt.timedelta(days=3)).isoformat()
    for f in SOURCES["feeds"] + CFG["news"].get("extra_feeds", []):
        if not f.get("enabled", True):
            continue
        try:
            status, body = fetch(f["url"], accept="application/rss+xml, application/atom+xml, application/xml, text/xml", timeout=30)
            if status != 200:
                fail += 1
                continue
            _, items = parse_feed(body)
            ok += 1
            hits = [it for it in items if (it["published"] or "") >= fcut and "2028" in (it["title"] + " " + it["summary"])]
            if hits:
                feeds.append({"name": f["name"], "lean": f.get("lean"), "items": [{"title": h["title"], "link": h["link"], "published": h["published"]} for h in hits[:5]]})
        except Exception:  # noqa: BLE001
            fail += 1
    out["feeds"] = feeds
    cov.add("feeds_2028", "RSS feeds (2028 mentions)", ok > 0, f"{ok} read, {fail} failed, {sum(len(f['items']) for f in feeds)} items mention 2028",
            seconds=time.time() - t0)
    dump(out, os.path.join(raw_dir, "news.json"))
    return out


# --------------------------------------------------------------------------- triggers

def snapshot(markets, approval, primary, senate):
    return {
        "markets": {k: {b["name"]: b["pct"] for b in v["board"]} for k, v in (markets or {}).items()},
        "approval_net": (approval or {}).get("net"),
        "primary": {p: {a["name"]: a["pct"] for a in v.get("average", [])} for p, v in (primary or {}).items()},
        # Share of the window's polls that offered each name: an average over a shrinking subset is not a move.
        "primary_share": {p: {a["name"]: round(a["n_polls"] / max(1, v.get("n_polls") or 1), 2) for a in v.get("average", [])}
                          for p, v in (primary or {}).items()},
        "senate_ratings": {s["key"]: s["ratings"] for s in (senate or {}).get("seats", []) if s["ratings"]},
    }


def leader(d):
    return max(d, key=d.get) if d else None


def clear_lead(d, th):
    """A new leader counts only with a margin, so two names a point apart don't flip-flop alerts."""
    top = sorted(d.values(), reverse=True)
    return len(top) < 2 or top[0] - top[1] >= th.get("leader_margin_pts", 2)


def detect(base, cur, th):
    """Automatic triggers: list of {type, text}. base is the snapshot at the last alert."""
    fired = []
    for mid, now_m in cur["markets"].items():
        if not now_m:
            continue  # a failed source is a coverage problem, not a market move
        was = base.get("markets", {}).get(mid, {})
        label = next((m["label"] for m in CFG["markets"] if m["id"] == mid), mid)
        if was and leader(now_m) != leader(was) and clear_lead(now_m, th):
            fired.append({"type": "market leader", "text": f"{label}: new market leader {leader(now_m)} ({now_m[leader(now_m)]}%), previously {leader(was)} ({was.get(leader(was))}%)"})
        for name, pct in now_m.items():
            prev = was.get(name)
            if prev is None:
                if pct >= th["market_floor_pct"] and was:
                    fired.append({"type": "market move", "text": f"{label}: {name} enters the market board at {pct}%"})
                continue
            if max(pct, prev) >= th["market_floor_pct"] and abs(pct - prev) >= th["market_move_pts"]:
                fired.append({"type": "market move", "text": f"{label}: {name} {prev}% -> {pct}% ({pct - prev:+.1f} pts)"})
    a0, a1 = base.get("approval_net"), cur["approval_net"]
    if a0 is not None and a1 is not None and abs(a1 - a0) >= th["approval_move_pts"]:
        fired.append({"type": "approval", "text": f"Trump net approval {a0:+.1f} -> {a1:+.1f} ({a1 - a0:+.1f} pts)"})
    for party, now_p in cur["primary"].items():
        was = base.get("primary", {}).get(party, {})
        if not now_p or not was:
            continue
        if leader(now_p) != leader(was) and clear_lead(now_p, th):
            fired.append({"type": "primary leader", "text": f"{PARTY_NAME[party]} primary polling: new leader {leader(now_p)} ({now_p[leader(now_p)]}%), previously {leader(was)}"})
        share_now = cur.get("primary_share", {}).get(party, {})
        share_was = base.get("primary_share", {}).get(party, {})
        min_share = th.get("primary_min_share", 0.75)
        for name, pct in now_p.items():
            prev = was.get(name)
            # Only names most polls still offer, now and at the baseline (when known): otherwise a swing in the average
            # comes from which polls include the name (old ones aging out), not from voters moving.
            if share_now.get(name, 1) < min_share or share_was.get(name, 1) < min_share:
                continue
            if prev is not None and abs(pct - prev) >= th["primary_move_pts"]:
                fired.append({"type": "primary move", "text": f"{PARTY_NAME[party]} primary polling: {name} {prev}% -> {pct}% ({pct - prev:+.1f} pts)"})
    b_r = base.get("senate_ratings", {})
    for key, r in cur["senate_ratings"].items():
        for fc, rating in r.items():
            prev = b_r.get(key, {}).get(fc)
            if prev != rating:
                fired.append({"type": "senate rating", "text": f"{key}: {fc} {'rates' if prev is None else 'moves'} {'' if prev is None else prev + ' -> '}{rating}"})
    return fired


# --------------------------------------------------------------------------- digest

def fmt_board(entry, n=6):
    return ", ".join(f"{b['name']} {b['pct']}%" for b in entry["board"][:n]) or "no prices"


def write_digest(today, latest, fired, news, first_run, cov):
    L = []
    w = L.append
    w(f"# 2028 digest: {today}")
    w("")
    w("Read config/rubric.md section \"2028\" before deciding anything. Silence is the default: write an alert only if a trigger below fired or a news lead meets a news trigger.")
    w("")
    fr = CFG.get("field_review") or {}
    try:
        from field2028 import review_due
        due, why = review_due(CFG, dt.date.fromisoformat(today))
    except Exception as e:  # noqa: BLE001
        due, why = True, f"could not compute ({e})"
    w("## Weekly field refresh")
    w(f"- {'**Due today**' if due else 'Not due'} ({why}). Last complete review: candidates {fr.get('candidates') or 'never'}, "
      f"Senate seats {fr.get('senate') or 'never'}." + (" Follow ROUTINE_PROMPT.md step Y1b." if due else ""))
    w("")
    w("## Automatic triggers fired")
    if first_run:
        w("- None: first run, baseline set. No alert on a first run unless news meets a news trigger.")
    elif fired:
        for f in fired:
            w(f"- **{f['type']}**: {f['text']}")
    else:
        w("- None.")
    w("")
    w("## The board")
    for mid, m in latest["markets"].items():
        srcs = "; ".join(f"[{s['source']}]({s['url']})" + (f" (failed today; last good read {s['as_of'][:10]})" if s.get("stale") else "")
                         for s in m["sources"]) or "no source returned prices"
        w(f"- {m['label']}: {fmt_board(m)} ({srcs}; average of sources where both price a candidate)")
    ap = latest["approval"]
    if ap and ap.get("net") is not None:
        w(f"- Trump approval: {ap['approve']}% approve / {ap['disapprove']}% disapprove, net {ap['net']:+.1f}, as of {ap['as_of']} ([{ap['source']}]({ap['source_url']}), {ap['method']})"
          + (" (source failed today; last good read)" if ap.get("stale") else ""))
    else:
        w("- Trump approval: no average today")
    for party, p in (latest["primary"] or {}).items():
        avg = ", ".join(f"{a['name']} {a['pct']}%" for a in p["average"][:6])
        lp = p.get("latest_poll")
        w(f"- {PARTY_NAME[party]} primary polling average ({p['n_polls']} polls, [Wikipedia]({p['source_url']})): {avg or 'none'}"
          + (f". Latest: {lp['pollster']}, ending {lp['end_date']}" if lp else "")
          + (f" (source failed today; last good read {p.get('fetched') or 'earlier'})" if p.get("stale") else ""))
    se = latest["senate"]
    w(f"- Senate: {len(se['seats'])} races in 2028; " + ("forecaster ratings published (see the Senate section)." if se["has_ratings"] else "no forecaster has published 2028 ratings yet."))
    w("")
    w("## Candidates on file (config/2028.json)")
    for c in CFG["president"]["candidates"]:
        w(f"- {c['name']} ({c['party']}): {c['status']}" + (f", {c['date']}" if c.get("date") else "") + (f" ([source]({c['url']}))" if c.get("url") else ""))
    w("")
    w("## News leads (Google News, last %d days)" % CFG["news"]["lookback_days"])
    w("Each lead is a headline, not a fact: confirm with the outlet's article before using it.")
    for bucket, title in (("national", "National"), ("candidates", "By candidate"), ("senate", "By Senate race")):
        rows = [(k, v) for k, v in news.get(bucket, {}).items() if v["items"]] if news else []
        if not rows:
            continue
        w(f"### {title}")
        for k, v in rows:
            w(f"- **{k}**")
            for it in v["items"]:
                w(f"  - {it['title']} ({it['outlet']}, {(it['published'] or '')[:10]}) {it['link']}")
    if news and news.get("feeds"):
        w("### Feeds mentioning 2028")
        for f in news["feeds"]:
            for it in f["items"]:
                w(f"- [{f['lean']}] {f['name']}: {it['title']} {it['link']}")
    w("")
    w("## Coverage")
    s = cov.summary()
    w(f"- {s['succeeded']}/{s['attempted']} sources OK" + (f"; failed: {', '.join(s['failed_sources'])}" if s["failed_sources"] else ""))
    for i in s["items"]:
        w(f"  - {'ok' if i['ok'] else 'FAIL'} {i['name']}: {i['detail']}")
    path = os.path.join(ROOT, "data", "bundle", "2028", f"{today}.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")
    return path


# --------------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    ap.add_argument("--skip", default="")
    args = ap.parse_args()
    skip = set(filter(None, args.skip.split(",")))
    now = dt.datetime.now(dt.timezone.utc)
    today = args.date or chicago_now().date().isoformat()
    raw_dir = os.path.join(ROOT, "data", "raw", today, "2028")
    os.makedirs(raw_dir, exist_ok=True)
    cov = Coverage()

    prev = load(os.path.join(DOCS, "latest.json"), {}) or {}
    markets = collect_markets(cov, raw_dir, today, prev.get("markets")) if "markets" not in skip else {}
    approval = collect_approval(cov, raw_dir, today) if "approval" not in skip else None
    primary = collect_primary_polls(cov, raw_dir, today) if "polls" not in skip else {}
    senate = collect_senate(cov, raw_dir, today) if "senate" not in skip else None

    # A source that failed (or was skipped) keeps its last good read, marked stale, instead of blanking the site.
    for mid, old in (prev.get("markets") or {}).items():
        if mid not in markets or not markets[mid]["sources"]:
            srcs = [{**s, "stale": True} for s in old.get("sources", []) if fresh_enough(s.get("as_of"), today)]
            if srcs:
                markets[mid] = {**old, "sources": srcs}
    if approval is None:
        approval = carried(prev.get("approval"), today, prev.get("run_date"))
    for party, old in (prev.get("primary") or {}).items():
        if party not in primary:
            c = carried(old, today, prev.get("run_date"))
            if c:
                primary[party] = c
    if senate is None or (not senate.get("fetched") and (prev.get("senate") or {}).get("has_ratings")):
        c = carried(prev.get("senate"), today, prev.get("run_date"))
        if c:
            c["seats"] = [{**s, "ratings": next((o["ratings"] for o in c["seats"] if o["key"] == s["key"]), {}),
                           "consensus": next((o["consensus"] for o in c["seats"] if o["key"] == s["key"]), None)}
                          for s in CFG["senate"]["seats"]]  # seat facts come from today's config, ratings from the last read
            senate = c
        elif senate is None:
            senate = collect_senate(Coverage(), raw_dir, today)  # seat list only, from config
    if "news" in skip:
        news = load(os.path.join(raw_dir, "news.json"))  # a rerun the same day keeps the morning's leads
    else:
        news = collect_news(cov, raw_dir, now, senate)

    cur = snapshot(markets, approval, primary, senate)
    state_path = os.path.join(DOCS, "alert_state.json")
    state = load(state_path)
    first_run = state is None
    if first_run:
        state = {"baseline_date": today, "baseline": cur, "last_alert": None}
        dump(state, state_path)
    else:
        # Fill gaps: a source that failed when the baseline was set gets today's values as its baseline.
        for k in ("markets", "primary"):
            for sub, v in cur[k].items():
                if v and not state["baseline"].get(k, {}).get(sub):
                    state["baseline"].setdefault(k, {})[sub] = v
        if state["baseline"].get("approval_net") is None:
            state["baseline"]["approval_net"] = cur["approval_net"]
        dump(state, state_path)
    fired = [] if first_run else detect(state["baseline"], cur, CFG["alerts"])

    latest = {
        "generated_at": now.isoformat(), "run_date": today,
        "markets": markets, "approval": approval, "primary": primary, "senate": senate,
        "candidates": CFG["president"]["candidates"], "calendar": CFG["president"].get("calendar", []),
        "context": CFG["president"].get("context", []), "field_review": CFG.get("field_review"),
        "triggers": fired, "baseline_date": state["baseline_date"], "last_alert": state.get("last_alert"),
        "coverage": cov.summary(),
    }
    dump(latest, os.path.join(DOCS, "latest.json"))

    hist = load(os.path.join(DOCS, "history.json"), [])
    hist = [h for h in hist if h["date"] != today]
    hist.append({"date": today, **{k: v for k, v in cur.items() if k != "senate_ratings"}})
    dump(hist[-800:], os.path.join(DOCS, "history.json"))
    status = load(os.path.join(DOCS, "status.json"), {}) or {}
    status.update({"last_run": today, "generated_at": now.isoformat(), "triggers": len(fired)})  # keeps alert/weekly dates
    dump(status, os.path.join(DOCS, "status.json"))

    path = write_digest(today, latest, fired, news, first_run, cov)
    s = cov.summary()
    print(f"2028: {s['succeeded']}/{s['attempted']} sources OK; {len(fired)} automatic triggers; digest {os.path.relpath(path, ROOT)}")


if __name__ == "__main__":
    main()
