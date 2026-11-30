---
name: hunt
description: Find internship postings from Direct Consideration and the Simplify Summer 2027 list, verify each on the employer's site, save them to Kyra's Notion Applications tracker, and return handoffs for roles that meet her criteria. Never applies.
---

# Hunt for internships

Search request: $ARGUMENTS

/hunt finds roles, checks them on the employer's own site, saves them to the Notion Applications tracker, and reports. It never submits an application, never starts /apply, and never fills in a form. Creating a Notion row is only a record: nothing is triggered by it.

## Setup

- Repo root: three folders above this file (`<base directory>/../../..`). Call the helper as `python3 <root>/scripts/hunt/hunt.py`; below it is `H`. It is stdlib only and prints JSON.
- Config: `<root>/.private/hunt/config.json` (gitignored), with `scripts/hunt/config.example.json` as the template. It holds the default search (Summer 2027; NY, CA, or US remote; software, data, health tech), Kyra's graduation (May 2029, bachelor's, Columbia), and the Notion data source and template IDs. If it is missing, stop and say so.
- Ledger: `<root>/.private/hunt/ledger.json`. It records every row /hunt creates, which is how reruns avoid duplicates and how manual rows are told apart. Never edit it by hand; use `H ledger`.
- Run folder: `<root>/.private/hunt/runs/<run_id>/`, where run_id is the UTC time, `YYYYMMDDTHHMMSSZ`. Put every intermediate file there.

## Read the request

- `save-only` at the start: save qualifying and review rows as usual, but return zero handoffs. Rows saved this way are never handed off later either.
- Anything else narrows the default search. Map it to `--locations` (codes `NY`, `CA`, `remote-us`, or a place name) and `--focus` (`swe`, `data`, `health`, or a keyword such as `robotics`), and keep it for the run. A different term or year in the request replaces the config's term for this run only. Never widen eligibility rules from the request.

Examples: `/hunt summer 2027 health tech and software internships in NYC` → `--locations NY --focus health,swe`. `/hunt save-only summer 2027 data internships in California` → save-only, `--locations CA --focus data`.

## Steps

1. **Tracker snapshot.** Query the data source (read-only SQL) for every row: `SELECT url, Name, Link, Status, Stage, "date:Applied:start" AS applied FROM "<data source>"`. Save the rows as `tracker.json` in the run folder. Do this at the start, and again right before step 8.
2. **Fetch.** `H fetch --run <run folder>`. It downloads the Simplify README and the Direct Consideration sitemap, and lists the newsletter issues changed in the last `dc_lookback_days` that the ledger has not finished.
3. **Direct Consideration issues.** The site blocks plain HTTP, so open each listed issue in the built-in browser and run `scripts/hunt/dc_extract.js` with the JavaScript tool (pass the file's contents). Save each returned JSON string to `dc-<n>.json`. Do not read the issue text yourself. If a page shows a CAPTCHA or interactive check, stop using that source for this run and say so; never try to get around it.
4. **Extract, filter, merge.**
   - `H extract simplify <run>/simplify.md > simplify.json`
   - `H extract dc <run>/dc-*.json > dc.json`
   - `H prefilter simplify.json dc.json [--locations ..] [--focus ..] > filtered.json`
   - `H dedupe filtered.json --tracker tracker.json > candidates.json`

   Dedupe merges the two feeds by employer plus requisition ID, falling back to the canonical employer URL. It keeps distinct requisitions with the same title apart, and matches each candidate to the tracker and the ledger. `match.origin` is `manual` for rows Kyra saved herself and `hunt` for rows /hunt created.
5. **Verify on the employer's site.** For each candidate whose `match.kind` is `none` or `ledger-pending`, in order, up to 25 per run (leave the rest for the next run and say how many):
   - Follow `apply_url` to the employer's posting. Where a public job-board API exists, use it first: it is cheaper and includes the form. Greenhouse: `https://boards-api.greenhouse.io/v1/boards/<org>/jobs/<id>?questions=true` returns the posting plus every form field with its required flag and choices. Lever: `https://api.lever.co/v0/postings/<org>/<id>`. Otherwise use curl for plain pages and the built-in browser when the page needs JavaScript (Workday, many Ashby and iCIMS pages). Record the posting URL, and the stable employer application URL with tracking parameters removed (`H canon <url>`). Never use a Simplify or newsletter redirect as the stable URL.
   - Use the employer's exact role title and requisition ID.
   - Save the posting text to `posting-<n>.txt` and run `H eligibility posting-<n>.txt`. Then read the quoted evidence yourself and correct it if the pattern misread the sentence. Record:
     - `term`: the employer's wording (match, mismatch, or missing).
     - `location`: match, mismatch, or missing, plus any remote restriction (such as "remote within California only").
     - `eligibility`: `restricted` when the employer states a graduation window, class standing, or degree level (with `kyra_ok` true or false for a May 2029 bachelor's graduate); `open` when it states undergraduates are eligible and adds no restriction; `missing` when it says neither. Quote the employer's sentence in every case.
     - `open`: open, closed, or unknown, with the evidence (a working Apply button counts as open; a "no longer accepting" notice counts as closed).
     - `citizenship_required`: true only when the employer says so.
     - `deadline`: only a date the employer publishes.
   - **Application questions.** Open the application form far enough to read it, without filling in or submitting anything. Record each custom question exactly: its type, answer choices, whether it is required, and any visible word or character limit. Skip routine contact fields (name, email, phone, address, links, résumé upload). If the form needs a login or account, a résumé upload, or an earlier answer before more questions appear, stop there and record where and why. Never create an account or sign in. Never say a form has no questions unless the whole form was visible; otherwise write "no custom questions visible before <where inspection stopped>". Questions can carry eligibility too, such as "available to begin a full-time role in 2028" or a graduation-date dropdown. Record them exactly. The plan turns any question implying graduation before May 2029 into `review`.
   - Write one record per role to `verified.json` with `"verified": true`. Keep the candidate's fields (`company`, `sources`, `focus`, `keys`) and add `title`, `apply_url` (stable), `posting_url`, `req_id`, `term`, `location`, `eligibility`, `open`, `citizenship_required`, `deadline`, `questions`, `inspection_stopped`, and a one-line `summary`. Also include candidates matched to existing rows, unchanged and without `verified`, so the plan can report them.
6. **Plan.** `H plan --verified verified.json --tracker tracker.json --run-id <id> --out plan.json [--save-only] [--locations ..] [--focus ..]`.
   - **Decisions:** `qualified` when term, location, open application, and eligibility all clearly fit. `review` when the role is plausible but something is unresolved, such as eligibility not stated or citizenship required while the config doesn't set it. `skip` when the employer's wording rules it out.
   - **Actions:** `create` (new row), `reuse` (row /hunt saved before), `none` (manual row, skipped, or not verified).
7. **Save to Notion.** Do these in order, one row at a time, for each `create` entry:
   1. `H ledger creating <job_key> --plan plan.json`.
   2. Check the tracker once more for a row whose Link matches the stable URL. If one exists, treat it as found and skip the create.
   3. Create the page in the data source with the config's `template_id` and these properties:
      - Name: company plus exact role title.
      - Link: the stable employer application URL.
      - Type: Employment. Status: Inbox.
      - Description: one concise line covering term, location, eligibility, and source.
      - Deadline: only an employer-published date.
      - Leave Stage, Applied, and every other property unset.
   4. `H ledger created <job_key> <page id or URL> --plan plan.json`, immediately after the create returns.
   5. Fetch the page until the template's content ("## Application") has appeared (a few tries), then add the hunt record **after** the template content with `insert_content` at the end. Never replace or rewrite the page body, and never touch anything Kyra has written there. The hunt record uses this format:

   ```
   ## Hunt record
   - Hunt key: <job_key>
   - Decision: <qualified or needs review> (<reasons>)
   - Employer posting: <posting URL>
   - Application: <stable application URL>
   - Requisition ID: <id or "not shown">
   - Found via: <each source name and URL>
   ### Eligibility evidence
   - Term: <employer's words or "not stated">
   - Location: <employer's words; remote restriction if any>
   - Graduation and degree: <restriction, open statement, or "not stated">, quoted
   - Application open: <evidence>
   ### Application questions
   - <exact question> (<type>; choices: ...; required: yes or no; limit: ...)
   - Inspection stopped at: <where and why>, or "full form visible"
   ```
8. **Report.** Refresh the tracker snapshot, then `H report --plan plan.json --tracker tracker.json --out results.json [--save-only]`. Then mark each Direct Consideration issue as done with `H ledger seen <url>@<lastmod> ...`, but only for issues none of whose candidates were deferred.

## Output

1. A short summary for Kyra: the counts, each saved row (marked `review` where it needs her attention, with the one unresolved point), how many candidates were deferred, and any source that couldn't be read.
2. The structured results for an agent: the path to `results.json`, then a ```json block containing `run_id`, `mode`, and `handoffs`. Each handoff has `notion_page_id`, `employer_url`, `job_id` (employer:requisition, or the stable URL when there is no requisition), `company`, `role`, and `reason`.

A handoff appears only when:
- the role is `qualified`;
- /hunt created its row in a run that was not save-only;
- the row is still untouched (Status Inbox, Stage and Applied empty).

Manual rows, save-only rows, review rows, and rows Kyra has started never appear. A rerun after an interruption re-emits the same handoffs with the same page IDs and creates no duplicate rows, so a consumer should key on `notion_page_id`.

## Tests

`python3 -m unittest discover -s scripts/hunt/tests` runs the helper against fake fixtures and never touches Notion. For a dry run on live sources, do steps 1 to 6 and stop before step 7.
