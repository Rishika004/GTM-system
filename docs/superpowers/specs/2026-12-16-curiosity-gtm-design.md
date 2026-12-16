# Account mode for Curiosity AI: design

Date: 16 Dec 2026. Status: draft for Rishika's approval.

## Why

Rishika is presenting a GTM system to Curiosity AI this week (curiosityai.co). She wants two outcomes: Curiosity
hires her, and Curiosity pays for the system. A diagram will not do that; they need to see it find and research
real accounts in their own market. So the deliverable is the existing BD agent, adapted into an "account mode",
run on real accounts, plus a short design plan for the next phase.

What Curiosity sells (from their site, 16 Dec 2026): dedicated NVIDIA Blackwell (B300/GB300) clusters built in
partner AI factories in India (Chennai, Mumbai, Noida), sold to U.S. customers through Curiosity Cloud Inc. (San
Francisco) under one contract and one SLA. 3 to 5 year dedicated offtake. First 5 MW (2,304 B300 GPUs) in Q1 2027,
20 MW+ in 2027, 50 MW+ in 2028, 275 MW by 2032. Each phase is built against contracted offtake and project capital.
Today their only inbound path is a "Reserve capacity" form and the founder's email.

That gives three lanes the system serves:

| Lane | Who | What we want from them |
| --- | --- | --- |
| Buyers | U.S. neoclouds, AI labs, inference companies | a 3 to 5 year capacity contract |
| Investors | infrastructure funds, private credit / GPU-backed lenders, data-centre investors | project capital against offtake |
| Partners | Indian data-centre operators and developers, renewable power providers | AI factory capacity (power, land, cooling) |

This is an enterprise, account-based sale: a few hundred possible accounts worldwide, millions per deal, several
people per account. It is the opposite of the Repair and Servicing run (988 local shops, 30 emails a day).

## Goals

- `bdagent accounts --lane buyers|investors|partners` finds, researches, checks and ranks accounts for one lane.
- For each ranked account: the signals that say "why now" (each with a quote and a link), two or three people by
  role, a one-page brief, and a draft message per person.
- A demo run of about 15 accounts per lane (45 total), published as one Google Sheet plus the briefs.
- A short design plan for Curiosity (what it does, how it was checked, the demo numbers, phase 2).

## Non-goals (this week)

- No message is sent to a real person. Drafts only; the existing safe mode stays as it is.
- No Claude plugin / MCP for Curiosity's team (the "Workflows plugin" idea). It goes in the plan as phase 2.
- No CRM sync, meeting booking or paid data tools (Clay, Apollo, TheirStack). Phase 2.
- No push to GitHub. All work stays on a local branch.

## Anti-goals (a failure even if it runs)

- A wrong fact in front of a CTO or a fund partner: a funding round that did not happen, a stale job title, a
  person who left. One of these loses the account and Rishika's credibility.
- Any claim about Curiosity that is not on curiosityai.co (no invented prices, dates, customers or MW).
- Losing the Human Archive results. The old code is safe on GitHub (`main`, identical to the local code), but the
  run outputs and the database were never pushed; they are moved out of the repo, not deleted.

## Approaches considered

1. Plan and slides only. Fastest, but nothing works in front of them; weak for being hired and paid.
2. **Adapt the BD agent into an account mode and run it on real accounts (chosen).** Reuses the checked-facts
   core; 2 to 3 days of work; the demo is real.
3. Option 2 plus Claude commands for their team (/account-brief, /signal-scan, /draft-for-role, logged and
   given by role). Strongest, but too big for this week; shown in the plan as phase 2.

## What carries over unchanged

The run/resume/stage machinery (`pipeline.py`), the page cache and offline replay, the LLM wrappers, the quote
check (`verify.quote_supported`, `value_in_quote`), the two-kinds-of-source rule for people, review/approve,
send caps, follow-ups and the suppression list, CSV and Sheet output.

## Design

### Shape in code

**The old shop mode is removed from this copy** (decided by Rishika; it stays on GitHub `main`, identical to the
local code, for anyone who needs it). Account mode becomes the agent's only mode, built on the shared core.

Removed: Google Places discovery (`discover.py`, `sources/places.py`), the shop profiles
(`profiles/repair-and-servicing.yaml`, `diagnostic-labs.yaml`), the shop-only parts of `enrich.py` (worker
estimates, task mapping, brand-dealer rules), the shop score in `rank.py`, the shop prompts in `draft.py`, the
WhatsApp voice note and CallFlow call hand-off (`extras/`), the Streamlit UI (`ui/`, built around shop runs; the CLI
and the sheet carry the demo, and a new screen is phase 2; my call), and the tests and README sections for all of
these. `samples/` and `notebooks/` go too if they only serve the shop mode.

Kept and reused: the run/resume/stage machinery, store and cache, LLM wrappers, `verify.py`, the people logic in
`contacts.py` (generalised from "owner of a shop" to roles), `sources/search.py`, `web.py`, `hunter.py`,
`email_finder.py`, `mca.py` (Indian partners), sending (`send/`), `safety.py`, `review.py`, `followup.py`,
`sheet.py`, `stats.py`, `settings.py`, `doctor.py`, `cli.py`, and their tests.

Moved out of the repo, not deleted: `output/` and `bdagent.db` from the Human Archive runs go to
`CALLFLOW/human-archive-results/`, because they were never on GitHub. `.env`, `credentials.json` and `token.json`
stay where they are.

The account-mode code:

- `bdagent accounts --lane <lane> --target 15 [--seed file.csv] [--resume id] [--offline]`.
- `bdagent/accounts/` package: `discover.py` (signal search and seeds), `read.py` (extract facts from company
  pages and signal articles), `people.py` (people by role), `rank.py` (lane scoring), `brief.py`, `draft.py`.
  The pipeline function reuses `stage()`, `StageError`, caching and the store.
- Storage reuses the existing tables. An account is a `Business` row with `city` set to the lane's region
  ("United States" or "India"), no `place_id`, `website` set to its domain, and a new `lane` value stored in the
  run's `industry` field as `curiosity-<lane>`. Signals are `Evidence` rows with `field="signal:<kind>"`.
  The builder may change the tables freely; the old mode no longer needs them.
- One profile file per lane: `profiles/curiosity-buyers.yaml`, `curiosity-investors.yaml`,
  `curiosity-partners.yaml`. Written by hand (not generated) and reviewed by Rishika. Each holds the search
  phrases, the signal kinds and their queries, the decision titles per role, the lane's score weights, the
  negative keywords, and the angle.
- Serper's country (`gl`) becomes a parameter: "us" for buyers and investors, "in" for partners. Today it is fixed
  to "in" in `sources/search.py`.

### Find

Two inputs, merged and de-duplicated by domain:

- **Seed list (CSV: name, domain).** The market is small and well known (CoreWeave, Lambda, Crusoe, Together AI
  and so on). The builder drafts a seed list of about 25 per lane from public lists and search; Rishika reviews it
  before the run (my call). Seeds still go through every check below. Signal search adds names the list misses,
  and Serper use is capped per run so the free credits left are not exhausted.
- **Signal search** through Serper web and news search, per the lane profile. Examples:
  - Buyers: "raises Series" + "GPU" / "inference"; "signs compute deal" / "GPU capacity agreement"; job ads for
    "GPU infrastructure engineer", "HPC", "capacity planning" on Greenhouse/Ashby/Lever; model launches.
    Hugging Face's public API (organisations with recently updated or large models; no key needed) adds AI labs
    and inference companies.
  - Investors: "GPU-backed financing", "data center fund closes", "AI infrastructure fund", "private credit GPU".
  - Partners: "data center India MW", "AI-ready data centre Chennai/Mumbai/Noida/Hyderabad", "open access
    renewable power data centre".

A candidate is kept only if it has its own website and at least one signal or a seed entry.

**Tools from the Workflows.io "new school" list** (added at Rishika's request; free plans checked 16 Dec 2026):

- **Exa** (Find; free monthly credits): semantic search for companies and news with publish dates. Used beside
  Serper for discovery ("GPU cloud providers that raised money in 2026", "funds financing data centres") and as the
  main source of dated news signals. Its results go through the same quote check: the article text is fetched and
  cached, and the quote must be on it.
- **TheirStack** (Prioritize; free plan about 200 API credits a month): job postings by title and company domain.
  Used for the hiring signal (GPU infrastructure, HPC, capacity, data-centre roles). Each posting gives a date, a
  URL and the description, which is cached and quote-checked like any page.
- Hunter stays for emails (already built). Findymail (10 trial credits) and Apollo (people search needs a paid plan)
  are left for phase 2. HubSpot is phase 2 too: new private apps can no longer be created since Oct 2026, so the
  API route needs checking first.
- Each tool is optional: without its key the run uses Serper alone, and `bdagent doctor` says what is missing.
  Calls per run are capped per tool, like Serper.

### Read and check

- Read the account's own site (up to 4 pages: home, about, news/press, careers) and every signal article found.
- The LLM extracts facts with exact quotes: what the company does (to confirm it is in the lane), funding (amount,
  date), compute deals or GPU fleet, hiring for GPU/infra roles, model launches; for investors, past AI/data-centre
  deals and fund size; for partners, sites, MW, power and readiness.
- Every fact goes through the existing quote check. A failed quote drops the fact, never a guess.
- **Dates matter here.** A signal needs a date (from the article or its search result). Under 12 months counts in
  full, 12 to 24 months counts half, older is dropped. A signal with no date counts half. (My call; tunable.)
- **Why-now facts need more than one article** (my call, after the builder check). A funding round, compute deal,
  GPU fleet or MW figure counts in full only when the company's own site or a second, independent source also
  states it. With one article it is shown as "(1 source)" and counts half. This guards against an article about a
  similarly named company, or a round that was only rumoured. The article must also name the company by its own
  name and domain-matching name, not a near match.
- **Undated signals** (my call) count half in the score and appear in the brief labelled "date not found", never as
  the lead reason. Dates come from Serper's news search where web results carry none.
- An account is real when its own site names it and confirms the lane (for example, a buyer's site says it offers
  GPU cloud, trains models or serves inference). Otherwise it is rejected with the reason, like the old mode's
  "site shows another trade".

### People (two or three per account, by role)

| Lane | Roles |
| --- | --- |
| Buyers | economic buyer (CEO/founder/COO), technical buyer (CTO, VP/Head of Infrastructure or Compute), finance (CFO, VP Finance) |
| Investors | partner or managing director in infrastructure / digital infra / private credit; a principal as backup |
| Partners | founder/CEO, head of business development or partnerships |

Sources: the company's team or leadership page, LinkedIn via Serper, press releases and news quotes ("said
Jane Doe, CTO of ..."). Same rule as today: verified only when two different kinds of source name them; one
source is marked "(1 source)"; none means the account goes to Needs review. Emails only if printed on a page or
found by Hunter and seen on a page; never guessed. The MCA director lookup stays available for Indian partners.

**Current titles** (my call, after the builder check): at least one of the person's sources must be current, meaning
the company's live team page or a LinkedIn result whose title names this company now, or a dated source from the
last 12 months. A person backed only by older sources is marked "check title" and cannot be the primary contact.
Rishika's hand check is the last safeguard, not the only one.

**What counts as one account** (my call): the unit that would sign. For a large group, that is the data-centre or
infrastructure arm, using its own domain when it has one; otherwise the parent's domain with the unit's name, and the
lane check and the people search look for that unit's name. Investors can be anywhere; "United States" is only the
default search country for that lane, and the region column holds the real country.

### Rank (fixed formula per lane; weights in the profile; my call, tunable)

- Buyers: demand signal 30% (funding, compute deals, GPU hiring, launches, weighted by freshness), fit 25%
  (neocloud / lab / inference, and size), timing 20% (most recent signal), contact confirmed 15%, reachable 10%.
- Investors: AI-infra or data-centre deal history 35%, recent fund raise or size 25%, India or emerging-market
  exposure 15%, contact confirmed 15%, reachable 10%.
- Partners: capacity (MW, power) 35%, readiness (powered, in development) 25%, location 15% (Chennai, Mumbai,
  Noida score highest as Curiosity's current cities), contact confirmed 15%, reachable 10%.

Each row keeps its score breakdown, as today. Priority High/Medium/Low as today.

### Brief (one page per account)

Markdown files in `output/<run>/briefs/<account>.md`, also linked from the sheet:

1. Who they are (one or two checked facts).
2. Why now: each signal with its date, quote and link.
3. What to offer: one line chosen from Curiosity's own site facts (dedicated B300 capacity from Q1 2027, one
   contract and one SLA, 12 to 18 months to capacity, 3 to 5 year terms, or for investors and partners the
   offtake-backed build plan). The list of allowed Curiosity facts lives in a file and nothing else may be claimed.
4. People and the angle for each role (the CTO hears capacity and SLA; the CFO hears cost and term; the fund
   partner hears contracted offtake).

### Draft

One email and one LinkedIn note per person, from checked facts and the allowed Curiosity facts only, written for
the person's role, short, plain text, with the existing opt-out line. **The sender is Rishika as herself**
(decided by Rishika): the drafts are samples that show what the system would send, and they introduce Curiosity in
the third person using only the allowed facts. They never claim Rishika works at Curiosity. Sender name and company
remain settings, so Curiosity can switch them to their own team later. Drafts are never sent in the demo.

### Output

One Google Sheet (and CSVs): tabs Buyers, Investors, Partners (ranked, with score breakdown, signals, people,
first message), Evidence (every fact with its quote and link), Needs review, Rejected. Plus the briefs folder.

### Demo run

About 15 accounts per lane. Rishika spot-checks every row by hand before the presentation, as she did for the 50
shops, and records the result (right first time / fixed / removed). Cost is mostly Serper searches and Gemini
tokens; expected to stay within free tiers or a few dollars (to be measured on the run).

### Design plan for Curiosity (presentation document)

Two to three pages, written after the run, in the style of the Human Archive write-up: the three lanes, how it
works, how facts are checked, the demo numbers and examples, and phase 2:

- Claude commands for their team (/account-brief, /signal-scan, /draft-for-role) with role-based access and usage
  logged, changes reviewed before they reach everyone.
- Paid signal and contact tools where they pay off (website-visitor and intent tools, job-change alerts, email
  finders), CRM sync (HubSpot), meeting booking, and a weekly "new signals" digest.
- A form-to-brief step: every "Reserve capacity" enquiry gets an automatic brief within minutes.

## Constraints

- This week; the exact day is not fixed yet. Build order favours a working demo early: buyers lane end to end
  first, then investors, then partners. If time runs short, cut in this order: partner briefs, then LinkedIn drafts,
  then the partners lane run (described in the plan instead). Rishika's hand check of every demo row is never cut.
- Keys stay in the git-ignored `.env`. Nothing pushed to GitHub. Work on a new local branch.
- The tests for the kept core keep passing; tests for removed code are removed with it. New code gets its own tests.
- No real person is messaged. Personal data in the outputs is limited to work names, titles and work contact details
  found on public pages.

## Left to the builder

Module boundaries inside `bdagent/accounts/`, whether accounts need new columns or fit the existing tables, the
exact search phrases (Rishika reviews the profiles), the brief's markdown layout, how the UI shows account mode
(a later step; the CLI and the sheet are enough for the demo).
