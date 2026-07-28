---
name: daily-us-ai-job-search
description: Runs a daily United States job search for early-career data, ML, AI, and software engineering roles, using the candidate profile in profile.md to define a match. Screens out internships, senior-level titles, and postings blocked by work-authorization requirements, verifies that application links are live, deduplicates against jobs shared in previous daily reports, and returns up to 20 of the newest matches with company, title, location, posting date, experience, salary, and a direct apply link. Use when the user asks for a daily job search, new job postings, new-grad or entry-level AI/ML/data/software roles, or a job report.
disable-model-invocation: true
---

# Daily U.S. AI/Software Job Search

## Search conditions

These are the user's standing requirements. Treat them as the definition of a match.

search for **new job opportunities** in the **United States** for the following roles:

* Data Engineer
* Data Scientist
* Machine Learning Engineer
* AI Engineer
* GenAI Engineer
* MLOps Engineer
* Software Engineer
* AI Research Engineer

### Candidate Profile

**Read [profile.md](profile.md) before screening anything.** It holds the degree, work-authorization
status, seniority target, experience range, and location constraints that decide what counts as a
match, and its work-authorization section lists the hard drops. If `profile.md` does not exist, copy
`profile.example.md` to `profile.md` and ask the user to fill it in before continuing.

### Job Filters

Prefer jobs that:

* Fall inside the experience range in `profile.md`
* Are in a location the profile allows

Exclude:

* Internships
* Senior, Staff, Principal, Lead, Manager, Director, Architect, Executive, or equivalent senior-level roles

### Search Sources

Search across:

* Company career pages
* LinkedIn Jobs
* Indeed
* Greenhouse
* Lever
* Ashby
* Workday
* Wellfound
* SmartRecruiters
* iCIMS
* Oracle Careers
* SuccessFactors
* RippleMatch
* Handshake
* Other reputable job boards

### For Each Job Include

1. Company
2. Job title
3. Location
4. Posting date (if available)
5. Experience requirement (if stated)
6. Salary (if available)
7. A working **direct application link**
8. One sentence explaining why the role is a good fit

### Quality Guidelines

* Prioritize the **newest** postings available.
* If the posting does not clearly state the required experience but appears to be entry-level or new graduate friendly, it may be included.
* Verify that the application link is active and points directly to the application whenever possible.

### Freshness policy

Every run works from the **true first-published date**, never a last-modified stamp — see the ATS date-field table in [reference.md](reference.md).

Start at 24 hours and widen only as far as needed to reach 20 roles:

| Step | Window | When |
|---|---|---|
| 1 | last 24 hours | always tried first |
| 2 | last 48 hours | only if step 1 yields fewer than 20 |
| 3 | last 72 hours | only if step 2 yields fewer than 20 |

**72 hours is a hard ceiling.** `scripts/job_scan.py` performs this escalation itself and prints the per-window counts, so the window is chosen by measurement rather than by guessing.

If the 72-hour window still holds fewer than 20 unique roles, report every one that qualifies and state the shortfall plainly — "14 new roles; the 72-hour window did not contain 20." Never widen past 3 days, re-list a job from a previous run, or pad with senior, internship, or off-profile listings to hit the number. A short report of genuinely new roles is the correct outcome; the count is a ceiling, not a quota.

Within the chosen window, sort strictly by publish date so anything from the last 24 hours appears at the top. Label a posting whose last-modified date is more than 45 days after its first-published date as **long-open** and note how long it has been live; these are still worth applying to, but the label stops a months-old requisition from reading as today's news.

### Avoid Duplicates

* Keep track of jobs already shared in previous daily reports.
* Do not repeat the same job (same company + title + location or same application link).
* If only a few new jobs are found, return only those instead of reusing previous listings.

Return **up to 20** of the best matching jobs, sorted from newest to oldest.

---

## Workflow

Copy this checklist into a todo list and work through it:

```
- [ ] 1. Confirm today's date, read profile.md, and read the seen-jobs store stats
- [ ] 2. Run scripts/job_scan.py (24h -> 48h -> 72h escalation, dedupe included)
- [ ] 3. Search broadly only if the scan came up short of 20
- [ ] 4. Screen candidates against the filters
- [ ] 5. Run scripts/enrich.py, then WebFetch only what it could not reach
- [ ] 6. Dedupe additions with scripts/seen_jobs.py filter
- [ ] 7. Write the report, record reported jobs, and record rejects with --rejected
```

### 1. Set up

Use today's real date from the environment for all freshness math; never assume.

Read [profile.md](profile.md) now. It defines the degree, work-authorization status, seniority
target, experience range, and location constraints that make a posting a match, and its
work-authorization section lists the hard drops. Do not screen anything before reading it. If the
file is missing, copy `profile.example.md` to `profile.md` and ask the user to fill it in.

Then:

```bash
python "<skill-dir>/scripts/seen_jobs.py" stats
```

The store lives at `job-search/seen-jobs.jsonl` under the current working directory by default. Override with `--store <path>` or the `JOB_SEARCH_STORE` environment variable. It is created on first `record`.

### 2. Run the scanner

One command does the gathering, screening, window escalation, and dedupe:

```bash
python "<skill-dir>/scripts/job_scan.py" --out job-search/new.json
```

It pulls roughly 85–90k live postings from two source families in parallel — the Simplify new-grad feed and ~1,300 Ashby/Lever/Greenhouse/SmartRecruiters board APIs — then screens on title and body language, drops citizenship/clearance/sponsorship/PhD blockers, mid-level roles wearing early-career titles, ITAR-gated employers, and non-U.S. locations, removes anything already in the seen-jobs store, and escalates 24h → 48h → 72h until 20 roles are found. Expect it to take 80–100 seconds.

Read its stderr summary before going further. It reports the counts at each window, how many were dropped as already-reported, and which window it settled on. Flags on each row: `title`/`body` (where the early-career signal came from), `SENIORISH` (the body mentions 3+ years alongside an early-career signal — check the level before reporting), `VERIFY-LINK` (the URL is an aggregator mirror or a non-public internal posting, so confirm the date and find the employer's own link in step 5).

Board coverage is self-updating: the scanner harvests every Ashby, Lever, Greenhouse, and SmartRecruiters token it can find in the feed URLs and caches roughly 1,300 of them in `scripts/boards.json`, refreshing weekly. Delete that file to force a rebuild.

ITAR-gated defense employers (L3Harris, RTX, Northrop, Boeing, SpaceX, Anduril and similar) are dropped by default. Their postings dominate early-career search results but almost all require U.S. person status, so they are dead ends for anyone who needs sponsorship. Pass `--include-defense` to see them anyway.

Useful overrides: `--target 25` to gather more, `--steps 48,72,168` to permit a 7-day fallback when the user explicitly asks for one, `--hours 24 --steps ""` to see only the last day.

### 3. Search broadly only if short

If the scan returned 20, skip to step 4 — extra searching only adds unverified aggregator noise. If it came up short, fill the gap with web search, where recall matters more than precision.

The scanner covers only its configured boards and feeds, so web search is still where Workday, iCIMS, SuccessFactors, Oracle, SmartRecruiters, Wellfound, RippleMatch, and company career pages get covered. Constrain every query to the chosen window.

* Issue many `WebSearch` calls **in parallel** — batch 4–8 per message. Aim for 25+ distinct queries per run.
* Cover every role title in the conditions, and pair each with the early-career vocabulary companies actually use: `new grad`, `new graduate`, `university graduate`, `entry level`, `early career`, `associate`, `campus`, `I`, `2026 grad`, `recent graduate`.
* Cover the boards explicitly with `site:` queries, and include aggregators that index the ATS platforms.
* Include date words (`posted today`, `this week`) and use each board's native recency filter where one exists.

Query templates and board-specific URL parameters are in [reference.md](reference.md). Read it before searching.

Stop searching when you have roughly 40–60 plausible candidates, which leaves room for attrition in later steps.

### 3. Screen candidates

Keep a job when the title, level, and location fit. Judgment calls:

* **Ambiguous seniority** (no level in the title, no years stated) → keep it and mark the experience field `Not stated`. Do not discard for silence.
* **"3+ years"** → drop unless the posting also markets itself as new-grad/early-career.
* **`Engineer II` / `Associate`** → keep; these are commonly 1–3 year roles.
* **`Engineer III` and above** → drop.
* Drop internships, co-ops, part-time, contract-to-hire staffing listings, and unpaid roles.
* Drop anything that trips a blocker listed in `profile.md` — commonly U.S. citizenship, permanent residency, active security clearance, or an explicit refusal to sponsor or accept OPT/CPT. These are hard drops even when the level fits.

Exclusion and inclusion keyword lists are in [reference.md](reference.md).

### 4. Verify and enrich

**Start with the enrichment script, not a browser.** It asks each ATS's API for the same postings and prints only the deciding sentences:

```bash
python "<skill-dir>/scripts/enrich.py" job-search/new.json
```

For ~15 jobs this returns about 1.5k tokens in 10 seconds, versus roughly 40–60k tokens to fetch the same pages, most of which is EEO boilerplate and application-form fields. It also resolves Workday through the CXS API, marks any posting missing from its board as likely closed, re-runs the blocker check on the full text, and ends with the short list of platforms it could not reach (iCIMS, SuccessFactors, custom sites). **Only that short list needs `WebFetch`.**

This step is not optional cost-saving — it catches things the scan cannot. A Medtronic "Software Engineer I" passed every automated filter and was written into a report before enrichment revealed that sponsorship there is "offered exclusively for Principal-level roles and above."

For candidates the script could not reach, `WebFetch` the application URL. Fetches can be batched in parallel.

* Confirm the page still shows an open posting. Drop 404s, "no longer accepting applications", and expired listings.
* Prefer the employer's own ATS link (Greenhouse, Lever, Ashby, Workday, SmartRecruiters, iCIMS) over an aggregator mirror when both exist, since the ATS link is the actual application.
* Strip tracking parameters from the URL before reporting it.
* Pull posting date, stated experience, and salary range from the page. Never invent any of these — if the page does not state it, the field is `Not listed`.

Three checks catch most bad rows, and each has burned a real report:

* **Rows carrying a `VERIFY-LINK` flag are date-suspect, not just link-suspect.** An aggregator re-ingest shows as "posted today" for a months-old requisition — one MetLife listing scraped as same-day was actually dated 04-Jun on MetLife's own site. Confirm the date on the employer page, and drop the row if it falls outside the window.
* **Feed rows arrive with no description**, so the sponsorship screen never ran on them. Read the posting before reporting: one iCIMS listing that passed every automated filter stated outright that it does not support F-1 OPT.
* **An `Engineer II` with "3+ years" and mentoring duties is mid-level.** The scanner drops these, but web-search additions are unscreened, so apply the same rule by hand.

Workday pages render through JavaScript and often fetch as blank. Read them through the CXS API instead — `https://<tenant>.<wdN>.myworkdayjobs.com/wday/cxs/<tenant>/<site>/jobs` accepts a POST of `{"appliedFacets":{},"limit":20,"offset":0,"searchText":"<title>"}` and returns `postedOn` plus `startDate`, and appending the returned `externalPath` to the same base gives the full description.

### 5. Dedupe

Rows from `job_scan.py` are already deduped against the store. This step covers anything added by hand in step 3.

Write verified candidates to `job-search/candidates.json` as an array of objects:

```json
[
  {
    "company": "Acme",
    "title": "Data Engineer, New Grad",
    "location": "Austin, TX",
    "url": "https://boards.greenhouse.io/acme/jobs/123",
    "posted": "2026-07-26",
    "experience": "0-2 years",
    "salary": "$120k-$150k",
    "why": "New-grad data engineering role with no clearance requirement."
  }
]
```

Then filter:

```bash
python "<skill-dir>/scripts/seen_jobs.py" filter job-search/candidates.json --out job-search/new.json
```

The script matches on normalized application URL and on normalized company + title + location, and prints how many it dropped. Report only what survives.

### 6. Backfill within the ceiling

If fewer than 20 survive, run one more search round before settling: widen to adjacent titles (`Analytics Engineer`, `Data Analyst`, `Backend Engineer`, `Research Engineer`, `Applied Scientist`, `Platform Engineer`) and add company career pages — but stay inside 72 hours. Returning 6 strong new roles is a good outcome; padding with stale or off-profile listings is not.

### 7. Report and record

Write the report to `job-search/reports/<YYYY-MM-DD>.md` using the template below, and present the same content in the chat response.

One file per day is the norm. If that filename already exists because the skill was already run today, **never overwrite it** — the earlier report is the record of what was already sent. Write `<YYYY-MM-DD>-run2.md` instead, then `-run3.md`, and so on. Each such file holds only the roles new to that run, since the store has already suppressed everything the earlier run reported.

Then record:

```bash
python "<skill-dir>/scripts/seen_jobs.py" record job-search/new.json
```

Record only jobs that were actually reported, so a job merely crowded out by the 20-role ceiling can still surface tomorrow.

A job **rejected for cause** is different: if it was closed, refused OPT, or turned out to be mid-level, it will reappear in every future scan and cost another verification round. Suppress those permanently:

```bash
python "<skill-dir>/scripts/seen_jobs.py" record job-search/rejected.json --rejected "no OPT / closed / mid-level"
```

### Self-check before reporting

Do not write the report until all five are true. Each maps to a failure that has actually shipped:

1. **The window is stated**, taken from the scanner's own output, along with how many roles fell in each of 24h / 48h / 72h. Never assert freshness you did not measure.
2. **Every role was seen by `enrich.py` or a direct fetch.** No role goes in on the strength of a scan row alone — that is how a posting requiring unrestricted work authorization got reported.
3. **No aggregator URL appears as the apply link.** Indeed, LinkedIn, Glassdoor, Built In and Simplify links mean the direct posting was never found, and their dates are re-ingest dates, not publish dates.
4. **The report says what was thrown away and why.** A report with no screened-out section means verification did not really happen.
5. **The count is honest.** If fewer than 20 survived, say so and stop. Never restore a role that failed a check in order to reach a number.

## Report template

Sorted newest to oldest. Numbered, one block per job.

```markdown
# Daily U.S. AI/Software Job Search — <YYYY-MM-DD>

<N> new roles, all first published in the last <24/48/72> hours. <K> of them are from the last 24 hours. Scanned <count> postings across <sources>. <M> already-reported jobs suppressed.

## 1. <Company> — <Job title>
- **Location:** <City, ST | Remote (US) | Hybrid — City, ST>
- **Posted:** <YYYY-MM-DD or "2 days ago" as stated on the posting>
- **Experience:** <as stated | Not stated>
- **Salary:** <as stated | Not listed>
- **Apply:** <direct URL>
- **Why it fits:** <one sentence>
```

Close with a short "Also worth a look" list for borderline finds you chose not to count against the 20, if any.

## Additional resources

* Query templates, board URL parameters, and keyword lists: [reference.md](reference.md)
* Daily scanner: `scripts/job_scan.py` — feeds + ATS APIs, window escalation, dedupe
* Cheap verification: `scripts/enrich.py <new.json>` — experience/sponsorship/salary via APIs
* Board-only scanner: `scripts/ats_scan.py --days N` — ATS APIs alone; `--probe` lists retired boards
* Dedupe store CLI: `scripts/seen_jobs.py` — run these, do not read them
