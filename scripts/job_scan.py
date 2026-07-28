#!/usr/bin/env python3
"""One-command daily scan: newest early-career US AI/data/software roles.

Merges two source types, screens them, escalates the time window until the
target count is met, and drops anything already recorded in the seen-jobs store.

    python scripts/job_scan.py --out job-search/new.json

Sources
  1. Simplify new-grad listings feed (~17k rows, real date_posted + sponsorship)
  2. Live Ashby / Lever / Greenhouse / SmartRecruiters board APIs, ~1.3k boards
     discovered from the feed itself (authoritative dates and direct apply links)

Window escalation: starts at --hours (24) and steps through --steps
(48, 72) only while fewer than --target roles have been found. Never
exceeds the last step, so results are always at most 3 days old by default.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from ats_scan import (
    ASHBY,
    BLOCKER,
    BODY_EARLY,
    BODY_SENIOR,
    GREENHOUSE,
    LEVER,
    PHD,
    PHD_REQUIRED,
    ROLE,
    SENIOR,
    TITLE_EARLY,
    US_PERSON_EMPLOYER,
    ashby,
    discover_boards,
    fix_text,
    greenhouse,
    lever,
    smartrecruiters,
    us_location,
)
from seen_jobs import (
    job_keys,
    load_store,
    norm_company,
    norm_location,
    norm_title,
    store_path,
)

SIMPLIFY_FEED = (
    "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions"
    "/dev/.github/scripts/listings.json"
)
# Simplify encodes sponsorship as free text; anything matching these is a hard no.
SPONSOR_NO = ("does not offer sponsorship", "u.s. citizenship is required", "citizenship")

# Aggregator links get re-ingested and lose the real posting; they lose to a direct link.
AGGREGATOR = (
    "indeed.com", "linkedin.com", "ziprecruiter", "glassdoor", "simplify.jobs",
    "builtin.com", "dice.com", "monster.com", "talent.com", "jobright",
)


def is_aggregator(url):
    return any(host in (url or "").lower() for host in AGGREGATOR)


REQ_ID = re.compile(r"(?:gh_jid=|[_/-])((?:JR|R|REQ)?\d{5,})(?:-\d+)?/?$", re.I)


def req_key(row):
    """Same requisition reached by two URL shapes (…_R72435 vs …_R72435-1) is one job."""
    m = REQ_ID.search((row["url"] or "").split("?")[0])
    return f"{norm_company(row['company'])}|{m.group(1).lower()}" if m else ""


# Internal redeployment / non-public Workday sites are dead ends for an outside applicant.
INTERNAL_URL = re.compile(r"redeployment|/internal|private_posting|no_tmp", re.I)


def source_rank(row):
    """Direct ATS links first, then feed rows carrying direct links, aggregators last."""
    penalty = 3 if INTERNAL_URL.search(row["url"] or "") else 0
    if is_aggregator(row["url"]):
        return 2 + penalty
    return (0 if row["source"] in ("Ashby", "Lever", "Greenhouse") else 1) + penalty


def tidy_url(url):
    """Normalize Workday locale segments so links open in English for a U.S. applicant."""
    return re.sub(r"/(?:fr-CA|fr-FR|es-ES|de-DE|zh-CN|ja-JP)/", "/en-US/", url or "")


def fetch_json(url, timeout=90):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def simplify_feed():
    rows = []
    for j in fetch_json(SIMPLIFY_FEED):
        if not j.get("active") or not j.get("is_visible", True):
            continue
        sponsorship = (j.get("sponsorship") or "").lower()
        if any(s in sponsorship for s in SPONSOR_NO):
            continue
        stamp = j.get("date_posted") or j.get("date_updated")
        if not stamp:
            continue
        rows.append(
            {
                "company": j.get("company_name", ""),
                "title": j.get("title", ""),
                "location": ", ".join(j.get("locations") or []),
                "posted": datetime.fromtimestamp(stamp, timezone.utc).date().isoformat(),
                "url": j.get("url", ""),
                "salary": "",
                "body": " ".join(j.get("degrees") or []),
                "source": "Simplify feed",
            }
        )
    return rows


def ats_rows():
    """Query every known board: the curated lists plus everything discovered from the feed."""
    boards = discover_boards()
    plan = (
        (ashby, sorted({*ASHBY, *boards.get("ashby", [])})),
        (lever, sorted({*LEVER, *boards.get("lever", [])})),
        (greenhouse, sorted({*GREENHOUSE, *boards.get("greenhouse", [])})),
        (smartrecruiters, sorted(boards.get("smartrecruiters", []))),
    )
    total = sum(len(orgs) for _, orgs in plan)
    print(f"  querying {total} ATS boards", file=sys.stderr)

    rows, dead = [], 0
    # 64 workers finished ~10% faster but timed out ~15 extra boards; coverage wins.
    with ThreadPoolExecutor(max_workers=32) as pool:
        futures = [pool.submit(fn, o) for fn, orgs in plan for o in orgs]
        for fut in futures:
            try:
                rows.extend(fut.result())
            except Exception:  # noqa: BLE001 - board renamed, gated, or retired
                dead += 1
    print(f"  {dead} boards unreachable", file=sys.stderr)
    return rows


def gather():
    out, errors = [], []
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = {
            pool.submit(simplify_feed): "Simplify feed",
            pool.submit(ats_rows): "ATS APIs",
        }
        for fut, name in jobs.items():
            try:
                rows = fut.result()
                out.extend(rows)
                print(f"  {name}: {len(rows)} postings", file=sys.stderr)
            except Exception as exc:  # noqa: BLE001 - a feed may be down
                errors.append(f"{name}: {type(exc).__name__}")
    for e in errors:
        print(f"  source unavailable - {e}", file=sys.stderr)
    return out


def eligible(row):
    """Role/level/location/sponsorship screen, independent of the date window."""
    row["title"] = title = fix_text(row["title"])
    row["company"] = fix_text(row["company"])
    row["location"] = loc = fix_text(row["location"])
    body = row.get("body") or ""
    if not ROLE.search(title) or SENIOR.search(title):
        return None
    if PHD.search(title) or PHD_REQUIRED.search(body):
        return None
    if not us_location(loc):
        return None
    title_hit, body_hit = bool(TITLE_EARLY.search(title)), bool(BODY_EARLY.search(body))
    if not (title_hit or body_hit):
        return None
    if BLOCKER.search(body):
        return "blocked"
    # An "Engineer II" asking for 3+ years is a mid-level role wearing an early-career title.
    # Keep it only when the body itself also speaks to new grads.
    row["seniorish"] = bool(BODY_SENIOR.search(body))
    if row["seniorish"] and not body_hit:
        return None
    row["signal"] = "title+body" if title_hit and body_hit else ("title" if title_hit else "body")
    return "ok"


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--hours", type=int, default=24, help="starting window (default 24)")
    ap.add_argument("--steps", default="48,72", help="escalation steps in hours")
    ap.add_argument("--target", type=int, default=20, help="stop escalating at this many")
    ap.add_argument("--store", help="seen-jobs store to exclude (default job-search/seen-jobs.jsonl)")
    ap.add_argument("--out", help="write results as JSON here")
    ap.add_argument(
        "--include-defense",
        action="store_true",
        help="keep ITAR/clearance-gated primes (dropped by default as F-1 OPT dead ends)",
    )
    args = ap.parse_args()

    print("gathering sources...", file=sys.stderr)
    rows = gather()

    pool, blocked, itar = [], 0, 0
    for r in rows:
        verdict = eligible(r)
        if verdict == "blocked":
            blocked += 1
        elif verdict == "ok":
            if not args.include_defense and US_PERSON_EMPLOYER.search(r["company"]):
                itar += 1
                continue
            pool.append(r)

    seen_urls, seen_cst, store_total = load_store(store_path(args.store))

    # Company names differ across feeds ("Flock" vs "Flock Safety"), so an aggregator row
    # is also suppressed when a direct link exists for the same title and city.
    def title_city(row):
        return norm_title(row["title"]), norm_location(row["location"]).split(",")[0].strip()

    direct = {title_city(r) for r in pool if not is_aggregator(r["url"])}

    batch_urls, batch_cst, batch_req = set(), set(), set()
    fresh, repeats = [], 0
    for r in sorted(pool, key=lambda x: (x["posted"] or "", -source_rank(x)), reverse=True):
        url_key, cst_key = job_keys(r)
        rq = req_key(r)
        if (url_key and url_key in seen_urls) or (cst_key and cst_key in seen_cst):
            repeats += 1
            continue
        if (url_key and url_key in batch_urls) or (cst_key and cst_key in batch_cst):
            continue
        if rq and rq in batch_req:
            continue
        if is_aggregator(r["url"]) and title_city(r) in direct:
            continue
        batch_urls.add(url_key)
        batch_cst.add(cst_key)
        if rq:
            batch_req.add(rq)
        r["url"] = tidy_url(r["url"])
        r["aggregator_link"] = is_aggregator(r["url"])
        r["internal_link"] = bool(INTERNAL_URL.search(r["url"]))
        r.pop("body", None)
        fresh.append(r)

    windows = [args.hours] + [int(s) for s in args.steps.split(",") if s.strip()]
    today = datetime.now(timezone.utc).date()
    chosen, kept = windows[-1], []
    for hours in windows:
        cutoff = (today - timedelta(days=max(1, round(hours / 24)))).isoformat()
        kept = [r for r in fresh if r["posted"] and r["posted"] >= cutoff]
        chosen = hours
        if len(kept) >= args.target:
            break

    print(
        f"\n{len(rows)} postings gathered | {len(pool)} pass the role/level/US screen | "
        f"{blocked} dropped on citizenship/clearance/sponsorship | "
        f"{itar} dropped as ITAR/clearance-gated employers | "
        f"{repeats} already reported ({store_total} in store)",
        file=sys.stderr,
    )
    print(
        f"window used: last {chosen}h -> {len(kept)} new role(s)"
        + ("" if len(kept) >= args.target else f" (below target of {args.target})"),
        file=sys.stderr,
    )
    for hours in windows:
        cutoff = (today - timedelta(days=max(1, round(hours / 24)))).isoformat()
        print(f"  {hours}h: {len([r for r in fresh if r['posted'] >= cutoff])}", file=sys.stderr)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(kept, fh, indent=2, ensure_ascii=False)
        print(f"wrote {len(kept)} job(s) to {args.out}", file=sys.stderr)
    for r in kept:
        flags = ",".join(
            f
            for f in (
                r["signal"],
                "SENIORISH" if r["seniorish"] else "",
                "VERIFY-LINK" if r["aggregator_link"] or r["internal_link"] else "",
            )
            if f
        )
        print("\t".join([r["posted"], r["company"], r["title"], r["location"],
                         r["salary"], flags, r["source"], r["url"]]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
