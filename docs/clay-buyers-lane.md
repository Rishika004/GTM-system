# Rebuilding the buyers lane in Clay

This guide rebuilds the bdagent buyers lane (whatever `profiles/buyers.yaml` says it is) as one Clay table, so the same workflow exists in both a code
pipeline and the GTM tool most teams use. Doing it once by hand takes about two hours on a free trial.
Clay sometimes renames its menus; if a name below differs, search for it in the "Add enrichment" panel.

Keep the comparison honest. Note how many Clay credits each step uses, and spot-check 10 rows against the
bdagent Evidence tab.

## 0. What you need

- A Clay account (free trial).
- `seeds/buyers.csv` from this repo (columns: name, domain, note).
- `profiles/client.yaml`: the only facts about the client any message may use.
- Optional: an Instantly account and campaign, for step 8.

## 1. Import the accounts

Create a workbook, then a table from **Import CSV**, and upload `seeds/buyers.csv`. You get one row per
account with `name` and `domain`.

| bdagent step | here |
|---|---|
| `accounts/discover.py` (seed list + news) | the CSV import; Clay's company search can add news-found accounts later |

## 2. Company basics

Add **Enrich company** from the domain: description, employee count, location, LinkedIn page.
Add a **Formula** column `is_us`, true when the location is in the United States.

| bdagent | here |
|---|---|
| `accounts/read.py` (home page + about page) | Enrich company |

## 3. Why now: signals with a source

Add an **AI web research (Claygent)** column with this prompt, and set its output fields to
`signal`, `date`, `source_url` and `quote`:

> Find the most recent news (last 12 months) that shows {{name}} ({{domain}}) needs {{what you sell}}:
> {{the signals in profiles/buyers.yaml, for example a funding round, a deal, a launch or hiring}}. Return the
> signal in under 12 words, its date (YYYY-MM-DD), the URL of the page, and one exact sentence copied
> from that page. If there is none, return "none".

Add a **Formula** column `signal_checked`, true only when `quote` is not empty and `source_url` is not empty.
This is weaker than bdagent: Clay does not re-fetch the page to confirm the quote is really there. Note
that difference.

| bdagent | here |
|---|---|
| `sources/search.py` news + `read.py` quotes | Claygent research |
| `check.py` (quote on the page, right company, date) | the `signal_checked` formula plus your spot-check |

## 4. People by role

Add **Find people at company** three times, each set to return one person whose current title matches:

- economic: CEO, Founder, President, Head of Infrastructure
- technical: CTO, VP Engineering, Head of ML Infrastructure
- finance: CFO, VP Finance, Head of Finance

Keep name, title, LinkedIn URL. Use **Only run if** `signal_checked` is true, to save credits.

| bdagent | here |
|---|---|
| `accounts/people.py` (one LinkedIn search per role) | Find people, once per role |

## 5. Emails (waterfall)

For each person add **Find work email**, using Clay's waterfall: several providers in turn until one returns
a verified address. Keep only results marked valid. bdagent only uses emails printed on the company's own
site, so expect Clay to find many more.

## 6. Score and rank

Add a **Formula** column `score` that follows the buyers weights in `profiles/buyers.yaml`
(demand 0.30, fit 0.25, timing 0.20, contact 0.15, reach 0.10). For example, give 1 point for each part
present (a checked signal, a US company, a signal under 1 year old, a named economic buyer, a found email)
and weight them. Sort by `score`, highest first.

| bdagent | here |
|---|---|
| `accounts/rank.py` | the score formula + sort |

## 7. Draft the sequence

Add a **Use AI** column per step (first email, day-3 bump, day-10 last email). Paste the rules from
`bdagent/accounts/draft.py` (`system_prompt`) and `bdagent/accounts/sequence.py` (`SYSTEM`), plus every fact from
`profiles/client.yaml`, into the prompt. Pass `{{signal}}`, `{{quote}}`, the person's name and title.

Clay has no claims check. Add a **Use AI** column `claims_check`:

> List every number, price, customer or company name in {{first_email}} that is not in these facts:
> {{facts}} {{quote}}. Return "ok" if there are none.

Only rows where `claims_check` is "ok" move on.

## 8. Send through Instantly (optional)

Add **Instantly: add lead to campaign** with **Only run if** `claims_check` is "ok" and you have ticked a
`checked_by_you` checkbox column. Map the three draft columns to custom variables `body_1`, `body_2`,
`body_3`, and build the campaign as in `instantly-sequence.txt` (written by `bdagent instantly`).
Do not start the campaign until you have read every lead.

## 9. What to write down afterwards

- Credits used per step, and in total, for 27 accounts.
- How many signals in Clay had a quote that is really on the page (check 10).
- How many people Clay found compared with bdagent, and how many emails.
- Which steps were faster in Clay, and which checks only the code version does: quote re-check, right
  company, date freshness, claims check with redraft.
