#!/usr/bin/env python3
"""Track jobs already shared in daily reports so they are never repeated.

A job is considered seen when either its normalized application URL or its
normalized company+title+location matches a stored entry.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

DEFAULT_STORE = Path("job-search") / "seen-jobs.jsonl"

# Query parameters that identify the posting itself and must survive normalization.
ID_PARAMS = {
    "jk",
    "gh_jid",
    "currentjobid",
    "jobid",
    "job_id",
    "id",
    "requisitionid",
    "jobpostingid",
    "posting_id",
    "postingid",
    "jobreqid",
    "reqid",
    "vacancyid",
    "jobofferid",
    "job",
    "pid",
}

STATES = {
    "alabama": "al", "alaska": "ak", "arizona": "az", "arkansas": "ar",
    "california": "ca", "colorado": "co", "connecticut": "ct", "delaware": "de",
    "florida": "fl", "georgia": "ga", "hawaii": "hi", "idaho": "id",
    "illinois": "il", "indiana": "in", "iowa": "ia", "kansas": "ks",
    "kentucky": "ky", "louisiana": "la", "maine": "me", "maryland": "md",
    "massachusetts": "ma", "michigan": "mi", "minnesota": "mn",
    "mississippi": "ms", "missouri": "mo", "montana": "mt", "nebraska": "ne",
    "nevada": "nv", "new hampshire": "nh", "new jersey": "nj",
    "new mexico": "nm", "new york": "ny", "north carolina": "nc",
    "north dakota": "nd", "ohio": "oh", "oklahoma": "ok", "oregon": "or",
    "pennsylvania": "pa", "rhode island": "ri", "south carolina": "sc",
    "south dakota": "sd", "tennessee": "tn", "texas": "tx", "utah": "ut",
    "vermont": "vt", "virginia": "va", "washington": "wa",
    "west virginia": "wv", "wisconsin": "wi", "wyoming": "wy",
    "district of columbia": "dc", "washington dc": "dc",
}

COUNTRY_NOISE = re.compile(
    r"\b(united states of america|united states|u\.?s\.?a\.?|u\.?s\.?)\b"
)
LOCATION_NOISE = re.compile(
    r"\b(onsite|on-site|in office|in-office|based|area|metro|greater|"
    r"multiple locations|various locations|flexible|anywhere)\b"
)
TITLE_NOISE = re.compile(
    r"\b(f/m/d|m/f/d|full[- ]time|fulltime|permanent|us|usa|remote|hybrid|onsite)\b"
)
COMPANY_SUFFIX = re.compile(
    r"\b(inc|inc\.|llc|l\.l\.c|ltd|ltd\.|limited|corp|corp\.|corporation|"
    r"co|co\.|company|plc|gmbh|holdings|group|technologies|technology|labs|ai)\b"
)


def squash(text: str) -> str:
    text = text.lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def norm_company(value: str) -> str:
    value = squash(value)
    value = COMPANY_SUFFIX.sub(" ", value)
    return " ".join(value.split())


def norm_title(value: str) -> str:
    value = value.lower()
    # Roman numerals and digits mean the same level: "Engineer II" == "Engineer 2".
    value = re.sub(r"\biii\b", " 3 ", value)
    value = re.sub(r"\bii\b", " 2 ", value)
    value = re.sub(r"\bi\b", " 1 ", value)
    value = squash(value)
    value = TITLE_NOISE.sub(" ", value)
    return " ".join(value.split())


def norm_location(value: str) -> str:
    value = value.lower()
    value = COUNTRY_NOISE.sub(" ", value)
    for name, abbr in STATES.items():
        value = re.sub(rf"\b{re.escape(name)}\b", abbr, value)
    value = squash(value)
    value = LOCATION_NOISE.sub(" ", value)
    words = value.split()
    if "remote" in words:
        # Any flavour of US remote collapses to one bucket.
        return "remote"
    return " ".join(words)


def norm_url(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    if "//" not in value:
        value = "https://" + value
    parts = urlsplit(value)
    host = parts.netloc.lower().split("@")[-1]
    host = re.sub(r":(80|443)$", "", host)
    if host.startswith("www."):
        host = host[4:]
    path = re.sub(r"/+", "/", parts.path).rstrip("/").lower()
    kept = sorted(
        (k.lower(), v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if k.lower() in ID_PARAMS and v
    )
    return urlunsplit(("", host, path, urlencode(kept), ""))


def job_keys(job: dict) -> tuple[str, str]:
    url_key = norm_url(job.get("url") or job.get("link") or "")
    cst = "|".join(
        (
            norm_company(job.get("company", "")),
            norm_title(job.get("title", "")),
            norm_location(job.get("location", "")),
        )
    )
    cst_key = "" if cst.strip("|") == "" else cst
    return url_key, cst_key


def store_path(arg: str | None) -> Path:
    return Path(arg or os.environ.get("JOB_SEARCH_STORE") or DEFAULT_STORE)


def load_store(path: Path) -> tuple[set[str], set[str], int]:
    urls: set[str] = set()
    csts: set[str] = set()
    total = 0
    if not path.exists():
        return urls, csts, total
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            print(f"warning: skipping malformed line {lineno}", file=sys.stderr)
            continue
        total += 1
        url_key, cst_key = job_keys(entry)
        if url_key:
            urls.add(url_key)
        if cst_key:
            csts.add(cst_key)
    return urls, csts, total


def read_jobs(source: str) -> list[dict]:
    raw = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
    data = json.loads(raw)
    if isinstance(data, dict):
        data = data.get("jobs", [data])
    if not isinstance(data, list):
        raise SystemExit("error: expected a JSON array of job objects")
    jobs = []
    for item in data:
        if not isinstance(item, dict):
            raise SystemExit("error: every job must be a JSON object")
        if not (item.get("company") and item.get("title")):
            raise SystemExit(f"error: job missing company or title: {item!r}")
        jobs.append(item)
    return jobs


def cmd_filter(args: argparse.Namespace) -> int:
    path = store_path(args.store)
    seen_urls, seen_csts, _ = load_store(path)
    kept: list[dict] = []
    dropped: list[tuple[dict, str]] = []
    batch_urls: set[str] = set()
    batch_csts: set[str] = set()

    for job in read_jobs(args.input):
        url_key, cst_key = job_keys(job)
        if url_key and url_key in seen_urls:
            dropped.append((job, "url already reported"))
        elif cst_key and cst_key in seen_csts:
            dropped.append((job, "company+title+location already reported"))
        elif (url_key and url_key in batch_urls) or (cst_key and cst_key in batch_csts):
            dropped.append((job, "duplicate within this batch"))
        else:
            kept.append(job)
            if url_key:
                batch_urls.add(url_key)
            if cst_key:
                batch_csts.add(cst_key)

    payload = json.dumps(kept, indent=2, ensure_ascii=False)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload + "\n", encoding="utf-8")
        print(f"wrote {len(kept)} new job(s) to {out}", file=sys.stderr)
    else:
        print(payload)

    print(f"kept {len(kept)}, dropped {len(dropped)} duplicate(s)", file=sys.stderr)
    for job, reason in dropped:
        print(
            f"  dup: {job.get('company')} - {job.get('title')} "
            f"({job.get('location', 'n/a')}): {reason}",
            file=sys.stderr,
        )
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    path = store_path(args.store)
    seen_urls, seen_csts, _ = load_store(path)
    today = args.date or date.today().isoformat()
    path.parent.mkdir(parents=True, exist_ok=True)

    added = 0
    skipped = 0
    with path.open("a", encoding="utf-8") as fh:
        for job in read_jobs(args.input):
            url_key, cst_key = job_keys(job)
            if (url_key and url_key in seen_urls) or (cst_key and cst_key in seen_csts):
                skipped += 1
                continue
            entry = {
                "reported_on": today,
                "company": job.get("company", ""),
                "title": job.get("title", ""),
                "location": job.get("location", ""),
                "url": job.get("url") or job.get("link") or "",
                "posted": job.get("posted", ""),
            }
            # A job rejected for cause (closed, no OPT, wrong level) must stay suppressed;
            # otherwise it resurfaces and gets re-verified every single run.
            if args.rejected:
                entry["rejected"] = args.rejected
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            if url_key:
                seen_urls.add(url_key)
            if cst_key:
                seen_csts.add(cst_key)
            added += 1

    print(f"recorded {added} job(s) in {path} ({skipped} already present)", file=sys.stderr)
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    path = store_path(args.store)
    seen_urls, seen_csts, _ = load_store(path)
    url_key, cst_key = job_keys(
        {
            "company": args.company or "",
            "title": args.title or "",
            "location": args.location or "",
            "url": args.url or "",
        }
    )
    if url_key and url_key in seen_urls:
        print("SEEN (url)")
        return 1
    if cst_key and cst_key in seen_csts:
        print("SEEN (company+title+location)")
        return 1
    print("NEW")
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    path = store_path(args.store)
    if not path.exists():
        print(f"store {path} does not exist yet - every job counts as new")
        return 0
    urls, csts, total = load_store(path)
    dates = sorted(
        {
            json.loads(line).get("reported_on", "")
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
        - {""}
    )
    print(f"store: {path}")
    print(f"entries: {total} ({len(urls)} unique urls, {len(csts)} unique company+title+location)")
    if dates:
        print(f"reports: {len(dates)} day(s), {dates[0]} .. {dates[-1]}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", help="path to seen-jobs.jsonl")
    sub = parser.add_subparsers(dest="command", required=True)

    p_filter = sub.add_parser("filter", help="drop jobs already reported")
    p_filter.add_argument("input", help="JSON file of candidate jobs, or - for stdin")
    p_filter.add_argument("--out", help="write kept jobs here instead of stdout")
    p_filter.set_defaults(func=cmd_filter)

    p_record = sub.add_parser("record", help="append reported jobs to the store")
    p_record.add_argument("input", help="JSON file of reported jobs, or - for stdin")
    p_record.add_argument("--date", help="report date (default: today)")
    p_record.add_argument(
        "--rejected",
        metavar="REASON",
        help="mark these as rejected for cause (e.g. 'no OPT') so they never resurface",
    )
    p_record.set_defaults(func=cmd_record)

    p_check = sub.add_parser("check", help="test a single job against the store")
    p_check.add_argument("--company")
    p_check.add_argument("--title")
    p_check.add_argument("--location")
    p_check.add_argument("--url")
    p_check.set_defaults(func=cmd_check)

    p_stats = sub.add_parser("stats", help="summarize the store")
    p_stats.set_defaults(func=cmd_stats)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
