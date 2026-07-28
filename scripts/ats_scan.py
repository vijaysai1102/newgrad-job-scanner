#!/usr/bin/env python3
"""Scan Ashby / Lever / Greenhouse public APIs for fresh early-career US roles.

Usage:
    python scripts/ats_scan.py --days 3 --out job-search/scan.json
    python scripts/ats_scan.py --days 7 --tsv
    python scripts/ats_scan.py --probe          # list unreachable boards

Dates come from each ATS's true publish field (Greenhouse first_published,
Ashby publishedAt, Lever createdAt), never a last-modified stamp.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

ASHBY = """confido Lightfield faros-ai netic openai perplexity cursor notion sierra
decagon baseten crusoe modal anyscale airbyte astronomer plaid statsig snowflake
cohere elevenlabs runway suno supabase warp weaviate pinecone linear ramp
together-ai mistral poolside reka prefect railway sentry stytch turbopuffer vapi
browserbase attio campfire commure docker lovable qualified sardine""".split()

LEVER = "palantir spotify plusai nuro voleon zoox applied-intuition".split()

GREENHOUSE = """thenuclearcompany tatari reolink gotion perpay figma xai databricks
affirm robinhood chime discord duolingo samsara instacart stripe anthropic
benchling verkada reddit roblox waymo scaleai lyft dropbox postman mongodb vercel
twilio glean cloudflare datadog justworks upstart sofi marqeta mercury gusto
lattice launchdarkly clickhouse cockroachlabs temporalio starburst materialize
imply cribl abnormalsecurity huntress wiz orcasecurity tailscale kodiak airtable
algolia amplitude andurilindustries carta checkr coursera elastic epicgames faire
fastly flexport gemini gitlab grafanalabs honeycomb intercom khanacademy lucid
mavenclinic melio mercari mixpanel newrelic okta opendoor oscarhealth pagerduty
peloton poshmark recursion remote riotgames ripple salesloft scopely singlestore
squarespace stockx sumologic sweetgreen tanium twitch webflow yugabyte zoominfo
harvey abridge openevidence ambience hippocraticai spacex""".split()

ROLE = re.compile(
    r"\b(data engineer|data scientist|machine learning|ml engineer|mlops|ai engineer|"
    r"genai|gen ai|software engineer|software developer|research engineer|"
    r"applied scientist|analytics engineer|ai/ml|deep learning|research scientist|"
    r"data analyst|forward deployed|platform engineer|backend engineer)\b",
    re.I,
)
TITLE_EARLY = re.compile(
    r"\b(new grad|new graduate|newgrad|university grad|entry.?level|early career|"
    r"early.in.career|junior|associate|graduate|campus|apprentice|rotational|"
    r"emerging talent|\bi\b|\bii\b|\b1\b|\b2\b|20(26|27))\b",
    re.I,
)
SENIOR = re.compile(
    r"\b(senior|sr\.?|staff|principal|distinguished|fellow|lead|manager|head of|"
    r"director|vp|vice president|chief|architect|\biii\b|\biv\b|\b3\b|\b4\b|"
    r"intern\b|internship|co-?op|working student)\b",
    re.I,
)
BODY_EARLY = re.compile(
    r"(0\s*[-–to]+\s*2\s+years|0\s*[-–to]+\s*3\s+years|1\s*[-–to]+\s*2\s+years|"
    r"1\s*[-–to]+\s*3\s+years|2\s*[-–to]+\s*3\s+years|up to 2 years|"
    r"new grad|new graduate|recent graduate|recently graduated|recent college grad|"
    r"entry.level|early.career|early in (your|their) career|graduating (in |by )?20(25|26|27)|"
    r"no professional experience|university graduate|campus hire)",
    re.I,
)
BLOCKER = re.compile(
    r"(must be a u\.?s\.? citizen|u\.?s\.? citizenship (is )?required|us citizens only|"
    r"citizenship is required|active (security )?clearance|ts/sci|top secret|"
    r"public trust|green card holder|no visa sponsorship|unable to sponsor|"
    r"opt/cpt not|no (immigration |visa )?sponsorship (is )?(available|provided|offered)|"
    r"unrestricted (u\.?s\.?|united states) work authorization|"
    r"sponsorship[^.]{0,80}exclusively for (principal|director|senior)|"
    r"do(es)? not (offer|provide|sponsor)[^.]{0,40}sponsorship|"
    r"without (the need for )?(employer )?sponsorship now or in the future|"
    r"itar|u\.?s\.? person(s)? (as defined|status)|export control)",
    re.I,
)
BODY_SENIOR = re.compile(
    r"\b([3-9]|1[0-9])\+\s*(or more)?\s*years|"
    r"\b([4-9]|1[0-9])\s*(or more)?\s*years of (relevant |professional |industry )?experience|"
    r"mentor(ing)? (less experienced|junior)",
    re.I,
)
US = re.compile(
    r"\b(united states|usa|u\.s\.|remote|alabama|alaska|arizona|arkansas|california|"
    r"colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|"
    r"iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|"
    r"missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|new york|"
    r"north carolina|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|"
    r"tennessee|texas|utah|vermont|virginia|washington|wisconsin|wyoming|nyc|sf|"
    r"san francisco|seattle|austin|boston|chicago|denver|atlanta|los angeles|san jose|"
    r"san mateo|palo alto|sunnyvale|mountain view|bellevue|dc|ny|ca|wa|tx|ma|il|co|ga|"
    r"fl|nc|va|md|pa|nj|az|or|mn|oh|mi|ut|wi|mo|dallas|houston|philadelphia|miami|"
    r"pittsburgh|redmond|hawthorne|bastrop)\b",
    re.I,
)
NON_US = re.compile(
    r"\b(canada|toronto|vancouver|montreal|ontario|london|uk|united kingdom|india|"
    r"bangalore|bengaluru|hyderabad|pune|gurgaon|mumbai|delhi|germany|berlin|munich|"
    r"hamburg|france|paris|netherlands|amsterdam|poland|warsaw|ireland|dublin|"
    r"singapore|japan|tokyo|china|shenzhen|israel|tel aviv|australia|sydney|brazil|"
    r"mexico|spain|madrid|portugal|lisbon|sweden|switzerland|zurich|korea|seoul|"
    r"taiwan|hong kong|philippines|vietnam|indonesia|dubai|uae|south africa|nigeria|"
    r"kenya|argentina|colombia|chile|peru|new zealand|emea|apac|latam)\b",
    re.I,
)
TAG = re.compile(r"<[^>]+>")
# "Toronto, ON, CA" must not read as California, so provinces are matched explicitly.
CA_PROVINCE = re.compile(r",\s*(ON|BC|QC|AB|MB|NS|SK|NL|NB|PE|YT|NT|NU)\b", re.I)
US_EXPLICIT = re.compile(r"\b(united states|usa|u\.s\.a?\.?)\b", re.I)
PHD = re.compile(r"\b(ph\.?d\.?|doctoral|doctorate)\b", re.I)
PHD_REQUIRED = re.compile(
    r"(ph\.?d\.?|doctorate)[^.]{0,40}(is )?(required|mandatory)|"
    r"(required|must have)[^.]{0,40}(ph\.?d\.?|doctorate)",
    re.I,
)
# Employers whose engineering work is overwhelmingly ITAR/clearance-gated. The posting body
# often stays silent about it, so company identity is the only reliable signal at scan time.
US_PERSON_EMPLOYER = re.compile(
    r"\b(l3harris|l3 harris|rtx|raytheon|collins aerospace|pratt & whitney|northrop|"
    r"lockheed|general dynamics|bae systems|boeing|leidos|saic\b|booz allen|caci\b|"
    r"peraton|mitre|draper|sandia|los alamos|lawrence livermore|ball aerospace|"
    r"sierra nevada corp|huntington ingalls|parsons corp|amentum|\bkbr\b|maxar|anduril|"
    r"spacex|space exploration technologies|blue origin|textron|aerovironment|kratos|"
    r"mercury systems|elbit|nightwing|two six technologies|shield ai|epirus|castelion|"
    r"firefly aerospace|stoke space|ursa major|applied signal|nuwc|naval|air force|"
    r"space force|defense intelligence|national security agency)\b",
    re.I,
)
UNREACHABLE: list[str] = []

# Feeds occasionally hand back mangled punctuation; keep titles printable and ASCII-safe.
_PUNCT = {
    "\u2013": "-", "\u2014": "-", "\u2012": "-", "\u2018": "'", "\u2019": "'",
    "\u201c": '"', "\u201d": '"', "\u2026": "...", "\u00a0": " ", "\ufffd": " ",
}


def fix_text(value):
    for bad, good in _PUNCT.items():
        value = (value or "").replace(bad, good)
    return re.sub(r"\s{2,}", " ", value).strip(" -")


def us_location(loc):
    """True when the location is in the U.S. NON_US wins over ambiguous abbreviations."""
    if not loc:
        return True  # unstated location on a U.S.-centric board; screen on the body instead
    if CA_PROVINCE.search(loc):
        return False
    if NON_US.search(loc):
        return bool(US_EXPLICIT.search(loc))
    return bool(US.search(loc))


def get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def clean(raw):
    """Unescape *before* stripping tags: Greenhouse double-encodes its HTML bodies, so
    stripping first would leave literal <p> markup behind after the unescape."""
    text = html.unescape(html.unescape(raw or ""))
    return re.sub(r"\s+", " ", TAG.sub(" ", text)).strip()


def enc(token):
    """Board tokens can arrive raw ('Flock Safety') or encoded ('Flock%20Safety')."""
    return urllib.parse.quote(urllib.parse.unquote(token), safe="")


def as_date(value):
    if not value:
        return ""
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, timezone.utc).date().isoformat()
    text = str(value)
    if "/" in text[:10]:  # Greenhouse first_published uses MM/DD/YYYY
        try:
            m, d, y = text[:10].split("/")
            return f"{y}-{int(m):02d}-{int(d):02d}"
        except ValueError:
            return ""
    return text[:10]


def smartrecruiters(company):
    out = []
    data = get(f"https://api.smartrecruiters.com/v1/companies/{enc(company)}/postings?limit=100")
    for j in data.get("content", []):
        loc = j.get("location") or {}
        city = ", ".join(x for x in (loc.get("city"), loc.get("region")) if x)
        out.append(
            {
                "company": (j.get("company") or {}).get("name") or company,
                "title": (j.get("name") or "").strip(),
                "location": city or loc.get("country", ""),
                "posted": as_date(j.get("releasedDate")),
                "modified": as_date(j.get("releasedDate")),
                "url": f"https://jobs.smartrecruiters.com/{company}/{j.get('id')}",
                "salary": "",
                # The list endpoint omits the description; the body screen runs on the title.
                "body": "",
                "source": "SmartRecruiters",
            }
        )
    return out


def discover_boards(cache=None, refresh_days=7):
    """Harvest ATS board tokens from the Simplify feed so coverage self-updates.

    The feed's URLs name roughly 1,200 boards that hire early-career engineers, which is far
    more than any hand-kept list. Tokens are cached because the feed is a ~12 MB download.
    """
    cache = Path(cache or Path(__file__).with_name("boards.json"))
    if cache.exists():
        age = datetime.now(timezone.utc).timestamp() - cache.stat().st_mtime
        if age < refresh_days * 86400:
            return json.loads(cache.read_text(encoding="utf-8"))

    patterns = {
        "greenhouse": re.compile(r"(?:job-boards|boards)\.greenhouse\.io/([^/?#]+)", re.I),
        "lever": re.compile(r"jobs\.lever\.co/([^/?#]+)", re.I),
        "ashby": re.compile(r"jobs\.ashbyhq\.com/([^/?#]+)", re.I),
        "smartrecruiters": re.compile(r"jobs\.smartrecruiters\.com/([^/?#]+)", re.I),
    }
    found = {k: set() for k in patterns}
    feed = get(
        "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions"
        "/dev/.github/scripts/listings.json",
        timeout=120,
    )
    for j in feed:
        url = urllib.parse.unquote(j.get("url") or "")
        for kind, pat in patterns.items():
            m = pat.search(url)
            if m and not m.group(1).lower().startswith("embed"):
                found[kind].add(m.group(1))
    boards = {k: sorted(v) for k, v in found.items()}
    cache.write_text(json.dumps(boards, indent=1), encoding="utf-8")
    return boards


def ashby(org):
    out = []
    data = get(
        f"https://api.ashbyhq.com/posting-api/job-board/{enc(org)}?includeCompensation=true"
    )
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [
            s.get("location", "") for s in (j.get("secondaryLocations") or [])
        ]
        out.append(
            {
                "company": org,
                "title": (j.get("title") or "").strip(),
                "location": " | ".join(x for x in locs if x),
                "posted": as_date(j.get("publishedAt")),
                "modified": as_date(j.get("updatedAt")),
                "url": j.get("jobUrl") or "",
                "salary": (j.get("compensation") or {}).get("compensationTierSummary") or "",
                "body": j.get("descriptionPlain") or clean(j.get("descriptionHtml")),
                "source": "Ashby",
            }
        )
    return out


def lever(org):
    out = []
    for j in get(f"https://api.lever.co/v0/postings/{enc(org)}?mode=json"):
        cats = j.get("categories") or {}
        body = (j.get("descriptionPlain") or "") + " " + " ".join(
            clean(l.get("content", "")) for l in (j.get("lists") or [])
        )
        rng = j.get("salaryRange") or {}
        out.append(
            {
                "company": org,
                "title": (j.get("text") or "").strip(),
                "location": cats.get("location") or "",
                "posted": as_date(j.get("createdAt")),
                "modified": as_date(j.get("updatedAt")),
                "url": j.get("hostedUrl", ""),
                "salary": f"${rng.get('min')}-{rng.get('max')}" if rng.get("min") else "",
                "body": body,
                "source": "Lever",
            }
        )
    return out


def greenhouse(board):
    out = []
    data = get(f"https://boards-api.greenhouse.io/v1/boards/{enc(board)}/jobs?content=true")
    for j in data.get("jobs", []):
        offices = ", ".join(o.get("name", "") for o in (j.get("offices") or []))
        out.append(
            {
                "company": board,
                "title": (j.get("title") or "").strip(),
                "location": (j.get("location") or {}).get("name", "") or offices,
                "posted": as_date(j.get("first_published")),
                "modified": as_date(j.get("updated_at")),
                "url": j.get("absolute_url", ""),
                "salary": "",
                "body": clean(j.get("content")),
                "source": "Greenhouse",
            }
        )
    return out


def collect(fn, orgs):
    rows = []
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = {pool.submit(fn, o): o for o in orgs}
        for fut, org in futures.items():
            try:
                rows.extend(fut.result())
            except Exception as exc:  # noqa: BLE001 - board renamed, gated, or retired
                UNREACHABLE.append(f"{fn.__name__}/{org} ({type(exc).__name__})")
    return rows


def screen(rows, days):
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=days)).isoformat()
    kept, blocked = [], 0
    for r in rows:
        title, loc, body = r["title"], r["location"], r["body"] or ""
        if not ROLE.search(title) or SENIOR.search(title):
            continue
        if PHD.search(title) or PHD_REQUIRED.search(body):
            continue
        if not us_location(loc):
            continue
        title_hit, body_hit = bool(TITLE_EARLY.search(title)), bool(BODY_EARLY.search(body))
        if not (title_hit or body_hit):
            continue
        if BLOCKER.search(body):
            blocked += 1
            continue
        if r["posted"] and r["posted"] < cutoff:
            continue
        r["signal"] = "title+body" if title_hit and body_hit else ("title" if title_hit else "body")
        r["seniorish"] = bool(BODY_SENIOR.search(body))
        r["evergreen"] = bool(
            r["posted"] and r["modified"] and r["modified"] > r["posted"]
            and (datetime.fromisoformat(r["modified"]) - datetime.fromisoformat(r["posted"])).days > 45
        )
        r.pop("body", None)
        kept.append(r)
    kept.sort(key=lambda r: r["posted"], reverse=True)
    return kept, blocked


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--days", type=int, default=3, help="max age in days (default 3)")
    ap.add_argument("--out", help="write kept jobs as JSON here")
    ap.add_argument("--tsv", action="store_true", help="print TSV to stdout")
    ap.add_argument("--probe", action="store_true", help="only report unreachable boards")
    args = ap.parse_args()

    rows = []
    for fn, orgs in ((ashby, ASHBY), (lever, LEVER), (greenhouse, GREENHOUSE)):
        rows.extend(collect(fn, orgs))

    if args.probe:
        print(f"{len(rows)} postings from reachable boards")
        print("unreachable:")
        for u in sorted(UNREACHABLE):
            print(f"  {u}")
        return 0

    kept, blocked = screen(rows, args.days)
    print(
        f"scanned {len(rows)} postings | {len(kept)} early-career US roles "
        f"posted in last {args.days} day(s) | {blocked} dropped on citizenship/"
        f"clearance/sponsorship | {len(UNREACHABLE)} boards unreachable",
        file=sys.stderr,
    )
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(kept, fh, indent=2, ensure_ascii=False)
        print(f"wrote {len(kept)} job(s) to {args.out}", file=sys.stderr)
    if args.tsv or not args.out:
        for r in kept:
            flags = ",".join(
                f for f in (r["signal"], "EVERGREEN" if r["evergreen"] else "",
                            "SENIORISH" if r["seniorish"] else "") if f
            )
            print("\t".join([r["posted"], r["company"], r["title"], r["location"],
                             r["salary"], flags, r["url"]]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
