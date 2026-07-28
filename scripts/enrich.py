#!/usr/bin/env python3
"""Pull experience / sponsorship / salary facts for scanned jobs, compactly.

    python scripts/enrich.py job-search/new.json

Fetching 20 job pages with a browser tool costs tens of thousands of tokens, most of
it EEO boilerplate and application-form fields. This asks each ATS's API for the same
posting and prints only the sentences that decide the call, plus a live/dead verdict.

Reads the JSON written by job_scan.py --out. For any posting whose platform has no
public API (iCIMS, SuccessFactors, custom career sites) it says so, so only that
short list needs a manual fetch.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from ats_scan import BLOCKER, PHD_REQUIRED, as_date, ashby, clean, get, lever

EXPERIENCE = re.compile(
    r"[^.!?]{0,110}\b(\d+\s*[-+to]{1,3}\s*\d*\s*years?|years? of experience|new grad(uate)?|"
    r"recent (college )?grad(uate)?|upcoming graduate|entry.level|early.career|"
    r"bachelor|master|b\.?s\.?/m\.?s\.?)\b[^.!?]{0,130}[.!?]",
    re.I,
)
SPONSORSHIP = re.compile(
    r"[^.!?]{0,120}\b(sponsor\w*|visa|work authorization|citizen\w*|clearance|itar|"
    r"export control|opt\b|cpt\b|permanent resident)\b[^.!?]{0,140}[.!?]",
    re.I,
)
# EEO paragraphs match "citizenship status" constantly and say nothing about eligibility.
EEO_NOISE = re.compile(
    r"equal (employment )?opportunit|without regard to|protected veteran|"
    r"genetic information|sexual orientation|reasonable accommodation|marital status",
    re.I,
)
SALARY = re.compile(r"\$\s?\d[\d,]*(\s?[kK])?(\s*(-|–|to)\s*\$?\s?\d[\d,]*(\s?[kK])?)?")
TAG = re.compile(r"<[^>]+>")
LOCALES = {"en-us", "en-gb", "fr-ca", "fr-fr", "es-es", "de-de", "zh-cn", "ja-jp"}


def post_json(url, payload, timeout=40):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def from_ashby(url):
    org = url.split("ashbyhq.com/")[1].split("/")[0]
    jid = urllib.parse.urlparse(url).path.rstrip("/").split("/")[-1]
    for row in ashby(org):
        if jid and jid in row["url"]:
            return row["body"], row["salary"], "live"
    return "", "", "NOT FOUND on board (likely closed)"


def from_greenhouse(url):
    board = url.split("greenhouse.io/")[1].split("/")[0]
    jid = urllib.parse.urlparse(url).path.rstrip("/").split("/")[-1]
    try:
        d = get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{jid}")
    except Exception:  # noqa: BLE001
        return "", "", "NOT FOUND on board (likely closed)"
    return clean(d.get("content")), "", "live"


def from_lever(url):
    org = url.split("lever.co/")[1].split("/")[0]
    jid = urllib.parse.urlparse(url).path.rstrip("/").split("/")[-1]
    for row in lever(org):
        if jid and jid in row["url"]:
            return row["body"], row["salary"], "live"
    return "", "", "NOT FOUND on board (likely closed)"


def from_smartrecruiters(url):
    parts = url.split("smartrecruiters.com/")[1].split("/")
    co, jid = parts[0], parts[1]
    d = get(f"https://api.smartrecruiters.com/v1/companies/{co}/postings/{jid}")
    ad = d.get("jobAd", {}) or {}
    sections = json.dumps(ad.get("sections", {}))
    return clean(TAG.sub(" ", sections)), "", "live"


def from_workday(url):
    """Workday pages render via JS; the CXS API returns the same posting as JSON."""
    u = urllib.parse.urlparse(url)
    tenant = u.netloc.split(".")[0]
    parts = [p for p in u.path.split("/") if p]
    if parts and parts[0].lower() in LOCALES:
        parts = parts[1:]
    site, rest = parts[0], parts[1:]
    detail = f"https://{u.netloc}/wday/cxs/{tenant}/{site}/{'/'.join(rest)}"
    d = get(detail)
    info = d.get("jobPostingInfo", {}) or {}
    body = TAG.sub(" ", info.get("jobDescription", "") or "")
    status = "live" if not info.get("jobRequisitionLocation", None) is None else "live"
    if info.get("includeResidencyRequirement"):
        status += " (residency requirement flagged)"
    posted = info.get("startDate") or as_date(info.get("postedOn"))
    return clean(body), "", f"{status}; posted {posted or info.get('postedOn', '?')}"


ROUTES = (
    ("ashbyhq.com", from_ashby),
    ("greenhouse.io", from_greenhouse),
    ("lever.co", from_lever),
    ("smartrecruiters.com", from_smartrecruiters),
    ("myworkdayjobs.com", from_workday),
)


def facts(job):
    url = job.get("url", "")
    for host, fn in ROUTES:
        if host in url:
            try:
                return fn(url)
            except Exception as exc:  # noqa: BLE001
                return "", "", f"lookup failed ({type(exc).__name__}) - fetch page manually"
    return "", "", "no public API for this platform - fetch page manually"


def pick(pattern, body, limit, drop_noise=False):
    out, seen = [], set()
    for m in pattern.finditer(body):
        s = re.sub(r"\s+", " ", m.group(0)).strip()
        if drop_noise and EEO_NOISE.search(s):
            continue
        key = s[:60].lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(s[:230])
        if len(out) >= limit:
            break
    return out


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    jobs = json.load(open(sys.argv[1], encoding="utf-8"))
    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(facts, jobs))

    needs_manual = []
    for job, (body, salary, status) in zip(jobs, results):
        print("-" * 88)
        print(f"{job.get('posted','?')} | {job.get('company','')} | {job.get('title','')}")
        print(f"  where: {job.get('location','')}")
        print(f"  status: {status}")
        if salary or job.get("salary"):
            print(f"  salary: {salary or job.get('salary')}")
        if not body:
            needs_manual.append(f"{job.get('company','')} - {job.get('title','')}")
            print(f"  APPLY: {job.get('url','')}")
            continue
        if BLOCKER.search(body):
            print(f"  ** BLOCKER: {re.sub(r'\\s+', ' ', BLOCKER.search(body).group(0))}")
        if PHD_REQUIRED.search(body):
            print("  ** PhD appears to be required")
        for line in pick(EXPERIENCE, body, 3):
            print(f"  exp: {line}")
        for line in pick(SPONSORSHIP, body, 2, drop_noise=True):
            print(f"  spon: {line}")
        if not salary and not job.get("salary"):
            hits = pick(SALARY, body, 2)
            if hits:
                print(f"  salary?: {' | '.join(hits)}")
        print(f"  APPLY: {job.get('url','')}")

    print("-" * 88)
    print(f"{len(jobs)} job(s); {len(needs_manual)} need a manual page fetch", file=sys.stderr)
    for n in needs_manual:
        print(f"  manual: {n}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
