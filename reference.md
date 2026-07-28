# Search reference

## Query templates

Substitute `<ROLE>` with each role from the conditions and `<LEVEL>` with each of
`new grad`, `new graduate`, `entry level`, `early career`, `associate`, `university graduate`, `recent graduate`.

**General web search**

```
<ROLE> <LEVEL> jobs United States posted today
<ROLE> <LEVEL> 2026 hiring now apply
"<ROLE> I" OR "<ROLE> II" entry level United States
<ROLE> "0-2 years" OR "1-2 years" United States remote
"new grad" <ROLE> "visa sponsorship" OR "OPT" United States
```

**ATS-targeted search** — these surface the actual application page, not a mirror:

```
site:job-boards.greenhouse.io <ROLE> <LEVEL>
site:boards.greenhouse.io <ROLE> <LEVEL>
site:jobs.lever.co <ROLE> <LEVEL>
site:jobs.ashbyhq.com <ROLE> <LEVEL>
site:myworkdayjobs.com <ROLE> new grad United States
site:jobs.smartrecruiters.com <ROLE> entry level
site:icims.com <ROLE> "new graduate"
site:oraclecloud.com <ROLE> entry level United States
site:successfactors.com <ROLE> early career
site:wellfound.com <ROLE> entry level
site:app.ripplematch.com <ROLE>
site:joinhandshake.com <ROLE> new grad
```

**Board and aggregator search**

```
site:linkedin.com/jobs/view <ROLE> new grad United States
site:indeed.com <ROLE> entry level United States
site:builtin.com <ROLE> entry level
site:dice.com <ROLE> junior
site:simplify.jobs <ROLE> new grad
site:hiring.cafe <ROLE> entry level
site:trueup.io <ROLE> new grad
```

## Board recency and level filters

Fetch these URLs directly to get date-sorted results. URL-encode the keyword and swap in each role.

| Board | URL pattern | Notes |
|---|---|---|
| LinkedIn | `https://www.linkedin.com/jobs/search/?keywords=<ROLE>&location=United%20States&f_TPR=r86400&f_E=2%2C3&sortBy=DD` | `f_TPR=r86400` past 24h (`r604800` = week), `f_E=2` entry level, `3` associate, `f_WT=2` remote-only, `sortBy=DD` newest first |
| Indeed | `https://www.indeed.com/jobs?q=<ROLE>&l=United+States&fromage=1&sort=date` | `fromage` = days back (1, 3, 7) |
| Wellfound | `https://wellfound.com/role/r/<role-slug>` | `/r/` variant is the remote view |
| Built In | `https://builtin.com/jobs/dev-engineering?search=<ROLE>&experience=entry_level` | |
| Dice | `https://www.dice.com/jobs?q=<ROLE>&filters.postedDate=ONE&filters.easyApply=true` | `postedDate=ONE` = last day |
| Greenhouse company board | `https://job-boards.greenhouse.io/<company>` | older boards live at `boards.greenhouse.io/<company>` |
| Lever company board | `https://jobs.lever.co/<company>` | |
| Ashby company board | `https://jobs.ashbyhq.com/<company>` | |
| Workday company board | `https://<company>.wd1.myworkdayjobs.com/<site>` | tenant number varies (`wd1`, `wd3`, `wd5`) |

Curated new-grad feeds worth fetching every run, since they update daily and skew heavily toward the last 24 hours:

```
https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/README.md
https://www.ripplematch.com/jobs/
```

If LinkedIn or Indeed blocks a fetch, fall back to `WebSearch` with the same keywords plus a recency word, then verify the posting on the employer's own ATS page.

## Title keywords

**Include** — treat as early-career signals:

```
new grad, new graduate, university grad, campus, entry level, early career,
early in career, junior, associate, I, II, level 1, L1, E2, rotational,
graduate program, emerging talent, apprentice (paid, full-time only), 2026 start
```

**Exclude** — drop on sight when these appear in the title:

```
senior, sr., staff, principal, distinguished, fellow, lead, tech lead,
manager, head of, director, vp, vice president, chief, cto, architect,
III, IV, 3, 4, intern, internship, co-op, summer, working student, contractor,
part-time, apprenticeship (unpaid), phd required
```

`Software Engineer II`, `Data Engineer 2`, and `Associate ML Engineer` are keeps. `Senior Associate` is not.

## Body-text blockers

Scan the fetched posting for these before including it. Any hit is a drop, regardless of how good the title looks:

```
must be a U.S. citizen, U.S. citizenship required, USC only,
requires active security clearance, TS/SCI, Public Trust required,
green card holder only, no visa sponsorship, we do not sponsor,
unable to sponsor, no OPT/CPT, W2 only through our agency,
must be authorized to work without sponsorship now or in the future
```

"Must be authorized to work in the U.S." alone is **not** a blocker — F-1 OPT is work authorization. Only the explicit "without sponsorship now or in the future" phrasing is disqualifying.

Defense contractors, federal-facing consultancies, and roles tagged ITAR are frequent citizenship-only postings; check the body text before spending a verification fetch on more of them.

## Posting date

Prefer an absolute date from the posting page or its structured data (`datePosted` in the JSON-LD block on most ATS pages). If only relative text exists ("Posted 2 days ago"), convert it against today's date and note it as approximate. When a board shows a reposted date that conflicts with the ATS page, trust the ATS page.

**Never report a last-modified stamp as the posting date.** Each ATS exposes both, and they can differ by months:

| ATS | Use this | Do not use |
|---|---|---|
| Greenhouse | `first_published` (only returned with `?content=true`) | `updated_at` |
| Ashby | `publishedAt` | — |
| Lever | `createdAt` | — |
| Workday | `postedOn` ("Posted 7 Days Ago") | — |

Aggregators reset the date on re-ingest, so a listing shown as "posted 7 hours ago" on Dice, Built In or LinkedIn is frequently an evergreen requisition that has been open for months. Confirm against the ATS field above before claiming a posting is fresh, and treat a large gap between first-published and last-modified as a sign the role is a long-running or repeatedly refreshed opening.

## Store CLI

```bash
python scripts/seen_jobs.py stats
python scripts/seen_jobs.py filter job-search/candidates.json --out job-search/new.json
python scripts/seen_jobs.py record job-search/new.json
python scripts/seen_jobs.py check --company Acme --title "Data Engineer" --location "Austin, TX"
```

`filter` and `record` accept `-` to read JSON from stdin. Both accept `--store <path>`; the default is `job-search/seen-jobs.jsonl` relative to the current working directory, overridable with the `JOB_SEARCH_STORE` environment variable.
