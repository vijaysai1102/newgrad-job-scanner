# newgrad-job-scanner

An agent skill that runs a daily United States job search for early-career data, ML, AI, and
software engineering roles, and reports only postings that are genuinely new and genuinely
open.

It exists because generic job-board searches are dominated by three failure modes: months-old
requisitions that aggregators re-date as "posted today", roles titled `Engineer I` that ask for
five years of experience, and postings that look perfect until a line near the bottom rules out
your work authorization. This skill measures freshness from each ATS's own first-published
field, screens level from the body text rather than the title, and reads every posting before
reporting it.

## What it does

A run takes about two minutes and proceeds in four stages.

**Gather.** `scripts/job_scan.py` pulls from two source families in parallel: the Simplify
new-grad feed, and roughly 1,300 Ashby, Lever, Greenhouse, and SmartRecruiters board APIs. A
typical run sees 85–90k live postings. Board coverage is self-updating — the scanner harvests
ATS tokens out of the feed's own URLs and caches them in `scripts/boards.json`, refreshing
weekly, so the list does not rot the way a hand-kept one would.

**Screen.** Titles and body text are checked for early-career signals, then filtered against
senior titles, internships, non-U.S. locations, citizenship and clearance requirements, and
mid-level roles wearing early-career titles. ITAR-gated defense employers are dropped by
default, since they dominate early-career results and almost all require U.S. person status.

**Window.** Freshness escalates 24h → 48h → 72h, stopping as soon as 20 roles are found, and
never widening past 72 hours. The window is chosen by measurement, not by guessing, and each
window's count is printed so the report can state it honestly. Dates come from the ATS field
that means *first published* — `first_published` on Greenhouse, `publishedAt` on Ashby,
`createdAt` on Lever, `postedOn` on Workday — never a last-modified stamp.

**Verify.** `scripts/enrich.py` re-queries each ATS's API for the postings that survived and
prints only the deciding sentences: stated experience, sponsorship language, salary, and whether
the posting still exists on its board. For ~15 jobs that is roughly 1.5k tokens in 10 seconds,
against 40–60k tokens to fetch the same pages as HTML, most of which is EEO boilerplate and
application-form fields. Anything the API cannot reach — iCIMS, SuccessFactors, custom sites —
is listed for manual fetch.

Results are deduplicated against a local store of everything previously reported, so a role
never appears in two reports. Roles rejected for cause — closed, mid-level, or refusing
sponsorship — are suppressed permanently so they stop costing verification time.

## Why the verification stage is not optional

The screening heuristics are good but not sufficient, and the failure is always the same shape:
a posting passes every automated filter and is disqualified by one sentence in its body.

A `Software Engineer I` at a large employer cleared the title screen, the level screen, and the
location screen, then turned out to state that sponsorship is offered exclusively for
Principal-level roles and above. A listing scraped as "posted today" was dated seven weeks
earlier on the employer's own site, because the aggregator had re-ingested it. Both would have
shipped in a report without the enrichment pass.

Three checks catch most of it, and each is in the skill because it failed at least once:

* Rows flagged `VERIFY-LINK` are **date**-suspect, not just link-suspect. Confirm the date on
  the employer's page and drop the row if it falls outside the window.
* Feed rows arrive with no description, so the sponsorship screen never ran on them.
* An `Engineer II` asking for 3+ years with mentoring duties is mid-level regardless of title.

## Install

Clone into your skills directory:

```bash
git clone https://github.com/<you>/newgrad-job-scanner ~/.cursor/skills/newgrad-job-scanner
```

Then create your profile:

```bash
cd ~/.cursor/skills/newgrad-job-scanner
cp profile.example.md profile.md
```

Edit `profile.md` with your degree, work-authorization status, experience range, and location
constraints. It is gitignored, so it stays local. The skill reads it to decide what counts as a
match, and its work-authorization section defines the hard drops — if you need no sponsorship,
say so there and the scan stops discarding those postings.

Python 3.11+ with the standard library is the only requirement. There are no dependencies to
install and no API keys to configure; every source is a public endpoint.

## Usage

Invoke the skill from your agent, or run the pieces directly:

```bash
# Full daily run: gather, screen, escalate the window, dedupe
python scripts/job_scan.py --out job-search/new.json

# Cheap verification: experience, sponsorship, salary, still-open status
python scripts/enrich.py job-search/new.json

# Boards only, no feed
python scripts/ats_scan.py --days 2

# Dedupe store
python scripts/seen_jobs.py stats
python scripts/seen_jobs.py record job-search/new.json
```

Useful overrides: `--target 25` to gather more, `--hours 24 --steps ""` to see only the last
day, `--steps 48,72,168` to allow a 7-day fallback, `--include-defense` to keep ITAR-gated
employers.

## Output

Reports are written to `job-search/reports/<YYYY-MM-DD>.md`, one block per role with location,
posting date, stated experience, salary, a direct apply link, and one line on fit. Every report
also states the window it used, the count at each window, and what was screened out and why — a
report with no screened-out section is a report where verification did not really happen.

See [`examples/sample-report.md`](examples/sample-report.md) for a real run.

The count is a ceiling, not a quota. When the 72-hour window holds fewer than 20 qualifying
roles, the report says so and stops rather than padding with stale or off-profile listings.

## Layout

```
SKILL.md              Agent instructions and the run workflow
reference.md          Query templates, board URL parameters, keyword lists
profile.example.md    Template for your personal profile
scripts/job_scan.py   Daily scanner: feeds + ATS APIs, window escalation, dedupe
scripts/enrich.py     Cheap verification via ATS APIs
scripts/ats_scan.py   Board-only scanner
scripts/seen_jobs.py  Dedupe store CLI
scripts/boards.json   Cached ATS board tokens, self-refreshing
examples/             Sample output
```

## License

MIT
