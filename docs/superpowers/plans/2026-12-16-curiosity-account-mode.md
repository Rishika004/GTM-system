# Account Mode for Curiosity AI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn bdagent into an account-based GTM agent for Curiosity AI that finds, checks, ranks and briefs buyers, investors and data-centre partners, with drafts a person approves.

**Architecture:** The shop mode is removed; its shared core (store, cache, LLM, quote check, people logic, sending, sheet) stays. A new `bdagent/accounts/` package adds the account stages (discover, read, people, check, rank, brief, draft), driven by one lane profile per lane, and a rewritten `pipeline.py` runs them with the existing resume and stage machinery.

**Tech Stack:** Python 3.12, pydantic, httpx, rapidfuzz, typer, SQLite, Serper (web + news), Gemini/Claude via `bdagent/llm.py`, gspread for the sheet, pytest.

**Spec:** `docs/superpowers/specs/2026-12-16-curiosity-gtm-design.md`

## Global Constraints

- Work only on local branch `feat/curiosity-gtm`. **Never `git push`.**
- Keys stay in the git-ignored `.env`; never print or commit them. `credentials.json`, `token.json` and `.env` are not moved or deleted.
- No message is sent to a real person. Drafts only; `send` stays in safe mode.
- No claim about Curiosity that is not in `profiles/curiosity-facts.yaml` (copied from curiosityai.co, 16 Dec 2026).
- Drafts are from Rishika as herself (`SENDER_NAME`, `SENDER_ORG` settings); they describe Curiosity in the third person and never say she works there.
- Signal age: under 12 months weight 1.0; 12–24 months 0.5; older dropped; undated 0.5 and never the lead reason.
- A funding, compute-deal, fleet, fund-raise or MW fact counts in full only when the company's own site or a second source on a different domain also states it; otherwise it is marked "(1 source)" and weighs half.
- People: verified only with two kinds of source; at least one source must be current (live company page, a LinkedIn result naming this company, or a source dated within 12 months), else "check title" and never primary. Emails only if printed on a page or found by Hunter and seen on a page.
- Serper calls per run are capped (`config.yaml: serper_max_calls`, default 300).
- The tests for the kept core keep passing; tests for removed code are removed with it. Run the full suite in the background (`.venv/Scripts/python.exe -m pytest -q`, about 3 minutes).
- `README.md` uses CRLF line endings; check `git diff --ignore-cr-at-eol` before committing it.

## Review Focus

1. A news article about a similarly named company ("Lambda" the AWS service, not Lambda Labs) must not become a signal for the account: the article has to name the account by its full name or its domain. Test in Task 6.
2. A messy seed CSV (BOM, blank domain, `https://www.x.com/path`, duplicate rows, a name with a comma in quotes) loads as clean, de-duplicated (name, domain) pairs, and bad rows are reported, not silently dropped. Test in Task 4.
3. A draft that states a number or claim not in the checked facts or `curiosity-facts.yaml` ("$2 per GPU-hour", "we already serve OpenAI") is rejected and redrafted once, then dropped with a reason. Test in Task 9.
4. Serper credits running out mid-run stops with a `StageError` that names `bdagent accounts --resume <id>`, and everything found so far is kept. Test in Task 10.
5. Dates arrive as "3 days ago", "Mar 5, 2026", "2026-03-05" or not at all; they are parsed against the run's date, and anything unparseable is undated (weight 0.5), never today. Test in Task 3.

---

### Task 1: Remove the shop mode, keep the core

**Files:**
- Move: `output/`, `bdagent.db`, `bdagent.db.bak-before-merge` → `../human-archive-results/` (outside the repo)
- Delete: `bdagent/discover.py`, `bdagent/sources/places.py`, `bdagent/enrich.py`, `bdagent/rank.py`, `bdagent/draft.py`, `bdagent/profile.py`, `bdagent/emails.py` (if only shop use), `bdagent/extras/`, `bdagent/ui/`, `profiles/repair-and-servicing.yaml`, `profiles/diagnostic-labs.yaml`, `samples/`, `notebooks/`, and the tests that only cover them (`test_discover.py`, `test_enrich.py`, `test_rank.py`, `test_draft.py`, `test_profile.py`, `test_callflow.py`, `test_voice_note.py`, `test_ui_*.py`, `test_quality.py`, `test_speed.py`, `test_docs.py` and any other test that imports a deleted module)
- Create: `bdagent/domains.py` (`domain_of`, `normalise_name` moved from `discover.py`)
- Modify: `bdagent/sources/search.py` (owns `QuotaError`), `bdagent/cache.py` (drop `cached_search` / Places), `bdagent/contacts.py`, `bdagent/review.py` (opt-out line moves to `bdagent/outreach_text.py` as `OPT_OUT`), `bdagent/verify.py` (drop the shop-only business-status and worker parts), `bdagent/followup.py` (drop `_callflow`), `bdagent/settings.py` (drop `google_places_api_key`, `wasender_api_key`, `callflow_*`), `bdagent/doctor.py`, `bdagent/cli.py` (drop `run`, `profile`, `export`, `ui`; keep `doctor`, `followup`, `stats`, `suppress`), `bdagent/pipeline.py` (reduced to `StageError` and the stage helpers; Task 10 rewrites the rest), `config.yaml` (followup comment without CallFlow), `pyproject.toml` (drop the `ui` and `voice` extras), `README.md` (shop sections out; a stub "Account mode" section, filled in Task 10)

**Interfaces:**
- Produces: `bdagent.domains.domain_of(url: str | None) -> str | None`, `bdagent.domains.normalise_name(name: str) -> str`, `bdagent.sources.search.QuotaError`, `bdagent.outreach_text.OPT_OUT: str` (same text as today).

- [ ] **Step 1:** Move the Human Archive results out of the repo and confirm with `ls ../human-archive-results` that `output/9188041cd970/top_50.csv` and `bdagent.db` are there.
- [ ] **Step 2:** Delete the files listed, move the helpers, fix imports until `python -c "import bdagent.cli"` succeeds.
- [ ] **Step 3:** Add `tests/test_core_imports.py`:

```python
def test_kept_modules_import_without_shop_code():
    import importlib
    for m in ["bdagent.cli", "bdagent.verify", "bdagent.contacts", "bdagent.send", "bdagent.followup",
              "bdagent.sheet", "bdagent.review", "bdagent.domains", "bdagent.sources.search"]:
        importlib.import_module(m)

def test_shop_modules_are_gone():
    import importlib, pytest
    for m in ["bdagent.discover", "bdagent.sources.places", "bdagent.extras", "bdagent.ui"]:
        with pytest.raises(ModuleNotFoundError):
            importlib.import_module(m)
```

- [ ] **Step 4:** Run the full suite in the background. Expected: all remaining tests pass.
- [ ] **Step 5:** Commit: `git commit -m "Remove the shop mode; keep the shared core"`.

### Task 2: Lane profiles and Curiosity's allowed facts

**Files:**
- Create: `bdagent/lanes.py`, `profiles/curiosity-buyers.yaml`, `profiles/curiosity-investors.yaml`, `profiles/curiosity-partners.yaml`, `profiles/curiosity-facts.yaml`
- Test: `tests/test_lanes.py`

**Interfaces:**
- Produces:
  - `class Component(BaseModel)`: `kind: Literal["signals", "keywords", "fit", "timing", "contact", "reach"]`, `signals: list[str] = []`, `keywords: list[str] = []`, `cap: float = 1.0` (signal weight that scores 1.0).
  - `class Lane(BaseModel)`: `name: str` ("buyers" | "investors" | "partners"), `region: str`, `gl: str` ("us" | "in"), `lane_words: list[str]` (site words that confirm the lane), `fit_tiers: dict[str, float]` (account type → fit score), `negative_keywords: list[str]`, `signal_queries: dict[str, list[str]]` (signal kind → Serper news/web queries), `roles: dict[str, list[str]]` (role key → titles, first key is the economic buyer), `components: dict[str, Component]`, `weights: dict[str, float]` (component → weight, sums to 1.0), `angle: dict[str, str]` (role key → what that person hears).
  - `load_lane(name: str, profiles_dir: str = "profiles") -> Lane` (reads `curiosity-<name>.yaml`; raises `ValueError` naming the file on a bad profile).
  - `load_allowed_facts(profiles_dir: str = "profiles") -> list[str]`.

The YAML values come from the spec: buyers weights `demand 0.30, fit 0.25, timing 0.20, contact 0.15, reach 0.10`; investors `deal_history 0.35, fund 0.25, exposure 0.15, contact 0.15, reach 0.10`; partners `capacity 0.35, readiness 0.25, location 0.15, contact 0.15, reach 0.10` (location keywords Chennai, Mumbai, Noida highest). Signal kinds: buyers `funding, compute_deal, gpu_hiring, launch, fleet`; investors `infra_deal, fund_raise, india_exposure`; partners `capacity_mw, power, site, expansion`. Roles per the spec's people table. `curiosity-facts.yaml` holds one line per fact from curiosityai.co (B300/GB300, Q1 2027 first 5 MW / 2,304 GPUs, 20 MW+ in 2027, 50 MW+ in 2028, 275 MW by 2032, one contract one SLA, 3–5 year dedicated offtake, 12–18 months to AI-ready capacity, Chennai/Mumbai/Noida partner sites, Curiosity Cloud Inc. in San Francisco, workloads accepted before billing).

- [ ] **Step 1: Write the failing tests**

```python
def test_each_lane_loads_and_weights_sum_to_one():
    for name in ("buyers", "investors", "partners"):
        lane = load_lane(name)
        assert lane.name == name
        assert abs(sum(lane.weights.values()) - 1.0) < 1e-9
        assert set(lane.weights) == set(lane.components)

def test_buyers_and_investors_search_the_us_partners_india():
    assert load_lane("buyers").gl == "us" and load_lane("investors").gl == "us"
    assert load_lane("partners").gl == "in"

def test_bad_profile_names_its_file(tmp_path):
    (tmp_path / "curiosity-buyers.yaml").write_text("name: buyers\nweights: {a: 2}\n")
    with pytest.raises(ValueError, match="curiosity-buyers.yaml"):
        load_lane("buyers", str(tmp_path))

def test_allowed_facts_include_the_first_phase():
    assert any("2,304" in f and "Q1 2027" in f for f in load_allowed_facts())
```

- [ ] **Step 2:** Run `pytest tests/test_lanes.py -v`. Expected: FAIL, `bdagent.lanes` not found.
- [ ] **Step 3:** Implement `bdagent/lanes.py` and write the four YAML files.
- [ ] **Step 4:** Run `pytest tests/test_lanes.py -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `git commit -m "Add lane profiles and Curiosity's allowed facts"`.

### Task 3: Search by country, news search, dates

**Files:**
- Modify: `bdagent/sources/search.py`
- Create: `bdagent/dates.py`
- Test: `tests/test_search.py`, `tests/test_dates.py`

**Interfaces:**
- Produces:
  - `serper(query, api_key, client, num=10, *, gl="us", kind="search") -> list[dict]`; `kind="news"` posts to `https://google.serper.dev/news` and each result also carries `date` (Serper's raw date string, "" if none).
  - `cached_serper(query, api_key, client, store, *, offline=False, run_id=None, gl="us", kind="search") -> list[dict]`; cache key `f"serper:{kind}:{gl}:{query}"`. Raises `QuotaError` when the run's `serper_calls` counter reaches `max_calls` (new keyword, default `None` = no cap).
  - `bdagent.dates.parse_date(raw: str | None, today: date) -> date | None`.
  - `bdagent.dates.freshness(when: date | None, today: date) -> float` returns 1.0 (< 365 days), 0.5 (365–730 days), 0.0 (older), 0.5 (None).

- [ ] **Step 1: Write the failing tests**

```python
TODAY = date(2026, 12, 16)

@pytest.mark.parametrize("raw,want", [("3 days ago", date(2026, 12, 13)), ("Mar 5, 2026", date(2026, 3, 5)),
    ("2026-03-05", date(2026, 3, 5)), ("1 month ago", date(2026, 11, 16)), ("", None), (None, None),
    ("sometime", None), ("Dec 20, 2026", None)])  # a future date is not trusted
def test_parse_date(raw, want):
    assert parse_date(raw, TODAY) == want

def test_freshness_steps():
    assert freshness(date(2026, 1, 1), TODAY) == 1.0
    assert freshness(date(2025, 6, 1), TODAY) == 0.5
    assert freshness(date(2024, 6, 1), TODAY) == 0.0
    assert freshness(None, TODAY) == 0.5

def test_news_search_posts_to_news_with_country(fake_client):
    serper("GPU deal", "k", fake_client, gl="us", kind="news")
    assert fake_client.last_url.endswith("/news") and fake_client.last_json["gl"] == "us"

def test_cache_key_separates_country_and_kind(store, fake_client):
    cached_serper("q", "k", fake_client, store, gl="us"); cached_serper("q", "k", fake_client, store, gl="in")
    assert fake_client.calls == 2

def test_cap_raises_quota_error(store, fake_client):
    run = store.create_run("curiosity-buyers", "United States")
    store.set_counter(run.id, "serper_calls", 300)
    with pytest.raises(QuotaError):
        cached_serper("new q", "k", fake_client, store, run_id=run.id, max_calls=300)
```

- [ ] **Step 2:** Run the two test files. Expected: FAIL.
- [ ] **Step 3:** Implement. `fake_client` and `store` go in `tests/conftest.py` if they are not there already.
- [ ] **Step 4:** Run the two test files. Expected: PASS.
- [ ] **Step 5:** Commit: `git commit -m "Search by country, news search, and date freshness"`.

### Task 3b: Exa and TheirStack sources

**Files:**
- Create: `bdagent/sources/exa.py`, `bdagent/sources/theirstack.py`
- Modify: `bdagent/settings.py` (`exa_api_key`, `theirstack_api_key`, both optional), `bdagent/doctor.py` (one row each: optional, with the sign-up link), `config.yaml` (`exa_max_calls: 100`, `theirstack_max_credits: 150`)
- Test: `tests/test_exa.py`, `tests/test_theirstack.py`

**Interfaces:**
- Produces:
  - `exa_search(query: str, api_key: str | None, client, store, *, category: str | None = None, start_published: str | None = None, num: int = 10, offline=False, run_id=None, max_calls=None) -> list[dict]`: POST `https://api.exa.ai/search` with header `x-api-key`; returns `{title, link, snippet, date}` like Serper (date = `publishedDate`, ISO, "" if none); cached under `f"exa:{category}:{start_published}:{query}"`; counter `exa_calls`; `QuotaError` on 401/402/429 or at the cap; `[]` when no key.
  - `job_signals(domain: str, titles: list[str], api_key: str | None, client, store, *, since_days: int = 365, offline=False, run_id=None, max_credits=None) -> list[Evidence]`: POST `https://api.theirstack.com/v1/jobs/search` (Bearer key) filtered by `company_domain_or: [domain]`, `job_title_or: titles`, `posted_at_max_age_days: since_days`, `limit: 10`; each job becomes `Evidence(field="signal:gpu_hiring", value=<job title>, source_url=<job url>, quote=<first 30 words of the description that contain a title word>, date=<date_posted>)` with the description cached as that URL's page; counter `theirstack_credits` += jobs returned; `[]` when no key.
- Consumed by: Task 4 (`exa_search` for discovery queries and dated news, beside `cached_serper`) and Task 5 (`job_signals` for buyers, titles from `lane.signal_queries["gpu_hiring"]`).

- [ ] **Step 1: Write the failing tests**

```python
def test_exa_result_has_link_and_iso_date(store, fake_client_exa):
    hits = exa_search("GPU cloud raised", "k", fake_client_exa, store, category="news")
    assert hits[0]["link"].startswith("https://") and hits[0]["date"] == "2026-11-02"

def test_exa_without_key_returns_nothing(store, fake_client):
    assert exa_search("q", None, fake_client, store) == [] and fake_client.calls == 0

def test_job_posting_becomes_a_quote_checkable_signal(store, fake_client_theirstack):
    ev = job_signals("together.ai", ["GPU Infrastructure Engineer"], "k", fake_client_theirstack, store)
    assert ev[0].field == "signal:gpu_hiring" and ev[0].date == "2026-11-20"
    assert ev[0].quote in store.page(ev[0].source_url)

def test_theirstack_cap_raises_quota_error(store, fake_client_theirstack):
    run = store.create_run("curiosity-buyers", "United States"); store.set_counter(run.id, "theirstack_credits", 150)
    with pytest.raises(QuotaError):
        job_signals("x.ai", ["HPC"], "k", fake_client_theirstack, store, run_id=run.id, max_credits=150)
```

- [ ] **Step 2–4:** Run (FAIL), implement, run (PASS).
- [ ] **Step 5:** Commit: `git commit -m "Add Exa and TheirStack as optional signal sources"`.

### Task 4: Discover accounts (seeds, signal search, Hugging Face)

**Files:**
- Create: `bdagent/accounts/__init__.py`, `bdagent/accounts/discover.py`
- Modify: `bdagent/models.py` (`Evidence.date: str | None = None`, ISO date; `Contact.role_key: str | None = None`; `Contact.title_current: bool = True`)
- Test: `tests/test_accounts_discover.py`

**Interfaces:**
- Consumes: `Lane`, `cached_serper`, `exa_search`, `parse_date`, `domain_of`, `normalise_name`.
- Produces:
  - `load_seeds(path: str) -> tuple[list[tuple[str, str]], list[str]]`: (clean (name, domain) pairs, one message per bad row).
  - `discover_accounts(run: Run, lane: Lane, store, settings, client, *, seeds: list[tuple[str, str]], llm, today: date, offline: bool = False, max_calls: int | None = None) -> int`: creates one `Business` per new domain (`city=lane.region`, `website=https://<domain>`, `status="candidate"`) and stores each search hit as unverified `Evidence(field="signal:<kind>", value=<headline>, source_url=<article>, quote=<snippet>, date=<iso or None>)`; returns accounts created.
  - Company names in news hits are picked by `llm.json(...)` into `class NamedCompanies(BaseModel): companies: list[str]`; each name's domain comes from one Serper search `"<name>" official site` (first result whose domain stem matches the name, else skipped). For buyers, `hf_candidates(client, store, limit=50) -> list[str]` adds organisation names from `https://huggingface.co/api/models?sort=lastModified&direction=-1&limit=100` (authors that are organisations, deduplicated), looked up the same way.
  - De-duplication is by registrable domain (`www.` and paths stripped); a domain already in any earlier run of the same lane is skipped (no account is re-found twice).

- [ ] **Step 1: Write the failing tests**

```python
def test_seed_csv_is_cleaned_and_bad_rows_reported(tmp_path):
    p = tmp_path / "s.csv"
    p.write_text('﻿name,domain\nCoreWeave,https://www.coreweave.com/about\n"Lambda, Inc.",lambda.ai\n'
                 'CoreWeave,coreweave.com\nNoDomain,\n', encoding="utf-8")
    pairs, bad = load_seeds(str(p))
    assert pairs == [("CoreWeave", "coreweave.com"), ("Lambda, Inc.", "lambda.ai")]
    assert len(bad) == 1 and "NoDomain" in bad[0]

def test_one_account_per_domain_with_its_signals(store, fake_llm, fake_serper):
    # fake_serper: two news hits about Together AI (same domain), one about a company whose domain lookup fails
    n = discover_accounts(run, load_lane("buyers"), store, settings, client, seeds=[], llm=fake_llm, today=TODAY)
    assert n == 1
    b = store.businesses(run.id)[0]
    assert b.website == "https://together.ai" and b.city == "United States"
    assert len([e for e in store.evidence(b.id) if e.field.startswith("signal:")]) == 2

def test_domain_found_in_an_earlier_run_is_not_added_again(store, ...):
    ...  # second run of the same lane with the same seed: n == 0
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit: `git commit -m "Discover accounts from seeds, signal search and Hugging Face"`.

### Task 5: Read each account's site and articles

**Files:**
- Create: `bdagent/accounts/read.py`
- Test: `tests/test_accounts_read.py`

**Interfaces:**
- Consumes: `fetch_page`, `cached_links`, `Lane`, `Evidence`.
- Produces:
  - `class AccountFacts(BaseModel)`: `facts: list[Evidence]`, `lane_fit: str` (an account type from `lane.fit_tiers`, or "none", or ""), `lane_fit_quote: str`.
  - `read_account(b: Business, lane: Lane, store, client, llm, *, offline=False, run_id=None) -> AccountFacts`: fetches the home page plus up to 3 of its links ranked about > news/press/blog > careers/jobs > team/leadership, plus every signal article already stored for the account; asks the LLM for facts with exact quotes and an ISO `date` where the page states one. Allowed fields: `about`, `person` ("Name | Title"), `email`, `legal_name`, and `signal:<kind>` for the lane's kinds. Facts citing a page that was not fetched, or a field not allowed, are dropped (as `enrich.extract` did).
  - `read_all(run, lane, store, client, llm, *, offline=False, workers=8, only=None) -> None`: stores facts, sets `b.sub_type = lane_fit`, rejects the account with reason `site shows it is not a <lane> account: "<quote>"` when `lane_fit == "none"`, `needs_review` with "no readable website" when the home page is under 200 characters; marks `stage_done "read"`.

- [ ] **Step 1: Write the failing tests**

```python
def test_facts_citing_unfetched_pages_or_unknown_fields_are_dropped(...):
    out = read_account(b, lane, store, client, fake_llm_returning([
        Evidence(field="signal:funding", value="$50M Series B", source_url=HOME, quote=Q, date="2026-05-01"),
        Evidence(field="signal:funding", value="x", source_url="https://elsewhere.com", quote=Q),
        Evidence(field="favourite_colour", value="blue", source_url=HOME, quote=Q)]))
    assert [f.field for f in out.facts] == ["signal:funding"]

def test_site_of_another_kind_is_rejected_with_its_quote(...):
    read_all(...)  # fake LLM answers lane_fit="none", quote "We sell accounting software"
    b = store.business(b.id)
    assert b.status == "rejected" and "accounting software" in b.reject_reason
```

- [ ] **Step 2–4:** Run (FAIL), implement, run (PASS).
- [ ] **Step 5:** Commit: `git commit -m "Read account sites and signal articles into quoted facts"`.

### Task 6: Check facts and signals

**Files:**
- Create: `bdagent/accounts/check.py`
- Test: `tests/test_accounts_check.py`

**Interfaces:**
- Consumes: `verify.quote_supported`, `verify.value_in_quote`, `verify.person_confidence`, `verify.source_type`, `freshness`, `parse_date`.
- Produces:
  - `about_this_company(b: Business, page_text: str) -> bool`: the page names the account by its full normalised name or its domain (fuzzy partial ratio ≥ 90 on the full name; a shared first word alone is not enough).
  - `signal_weight(e: Evidence, corroborated: bool, today: date) -> float`: `freshness(e.date) * (1.0 if corroborated else 0.5)`; `e.verified` False gives 0.0.
  - `corroborated(e: Evidence, all_facts: list[Evidence], b: Business) -> bool`: True when another verified fact of the same field, from the account's own domain or from a different domain than `e.source_url`, has a value that fuzzily matches (token-set ratio ≥ 80) or shares the same number.
  - `check_accounts(run, lane, store, settings, client, *, today: date, threshold=90, offline=False, only=None) -> dict[str, int]`: verifies each fact's quote on its cached page (`quote_supported` and `value_in_quote`); a signal from an article that fails `about_this_company` is marked unverified; stores `b.signals` as human-readable lines `"<kind>: <value> (<date or 'date not found'>)<' (1 source)' if not corroborated>"`; applies the people rules (below); sets status `verified` (has a verified primary person and ≥1 verified signal or a seed entry), `needs_review` ("no named decision-maker found" / "no current signal") or keeps `rejected`. Returns counts like `verify.verify` did.
  - People rule: a contact's `title_current` is True when one source is the account's own live page, a LinkedIn result whose cached title names this company, or a fact dated within 365 days; a contact with `title_current` False is never `role="primary"`.

- [ ] **Step 1: Write the failing tests**

```python
def test_article_about_a_similarly_named_company_is_not_a_signal():
    b = Business(id="1", run_id="r", name="Lambda Labs", website="https://lambda.ai", city="United States")
    assert not about_this_company(b, "AWS Lambda now supports larger functions ...")
    assert about_this_company(b, "Lambda Labs raised $480 million ...")
    assert about_this_company(b, "... according to lambda.ai ...")

def test_single_source_signal_weighs_half_and_is_labelled():
    e = Evidence(field="signal:funding", value="$480M", source_url=A, quote=Q, date="2026-02-19", verified=True)
    assert signal_weight(e, corroborated=False, today=TODAY) == 0.5
    assert signal_weight(e, corroborated=True, today=TODAY) == 1.0

def test_second_source_on_another_domain_corroborates():
    a = Evidence(field="signal:funding", value="raised $480 million", source_url="https://news1.com/x", quote=Q, verified=True)
    c = Evidence(field="signal:funding", value="$480M Series D", source_url="https://news2.com/y", quote=Q, verified=True)
    assert corroborated(a, [a, c], b)

def test_person_with_only_old_sources_is_never_primary(...):
    ...  # two sources, both dated 2023 and not the live site: contact.title_current is False and role != "primary"
```

- [ ] **Step 2–4:** Run (FAIL), implement, run (PASS).
- [ ] **Step 5:** Commit: `git commit -m "Check account facts: quotes, same company, second source, freshness"`.

### Task 7: People by role

**Files:**
- Create: `bdagent/accounts/people.py`
- Modify: `bdagent/contacts.py` (make `linkedin_people` take `gl` and a `titles` list; the city check is skipped when `city` is empty and the exact-org rule applies)
- Test: `tests/test_accounts_people.py`

**Interfaces:**
- Consumes: `contacts.pick_contacts`, `contacts.linkedin_people`, `mca.mca_directors` (partners lane only), `email_finder.is_generic`, `Lane.roles`.
- Produces: `find_people(run, lane, store, settings, client, *, offline=False, workers=8, only=None) -> None`: for each account and each role key in `lane.roles`, one LinkedIn search `site:linkedin.com/in "<company>" (<title1> OR <title2> ...)` with `gl=lane.gl`; combines with `person` facts from the site; keeps at most one contact per role (best by `pick_contacts`), up to three; sets `Contact.role_key`; the first role key's contact is `role="primary"`, the others `"backup"`. Emails follow the existing rule (site-printed only). Marks `stage_done "people"`.

- [ ] **Step 1: Write the failing tests**

```python
def test_one_contact_per_role_economic_buyer_first(...):
    find_people(...)  # fake search returns a CEO, two CTOs and a CFO for the account
    cs = store.contacts(b.id)
    assert [c.role_key for c in cs] == ["economic", "technical", "finance"]
    assert cs[0].role == "primary" and {c.role for c in cs[1:]} == {"backup"}

def test_linkedin_result_for_another_company_is_ignored(...):
    ...  # "Jane Doe - CTO - Lambda Legal" is not a person for Lambda Labs
```

- [ ] **Step 2–4:** Run (FAIL), implement, run (PASS).
- [ ] **Step 5:** Commit: `git commit -m "Find two or three people per account by role"`.

### Task 8: Rank by lane

**Files:**
- Create: `bdagent/accounts/rank.py`
- Test: `tests/test_accounts_rank.py`

**Interfaces:**
- Consumes: `Lane.components`, `Lane.weights`, `signal_weight`, `corroborated`.
- Produces:
  - `score_account(b: Business, facts: list[Evidence], contacts: list[Contact], lane: Lane, today: date) -> tuple[float, dict[str, float]]`. Component values, each 0–1: `signals` = min(1, sum of `signal_weight` over its kinds / `cap`); `keywords` = 1 if any keyword appears in the account's verified facts, else 0; `fit` = `lane.fit_tiers[b.sub_type]` (0.5 if unknown); `timing` = `freshness` of the newest verified signal; `contact` = 1.0 verified primary with `title_current`, 0.5 single-source, 0 none; `reach` = 1.0 personal email found, 0.7 LinkedIn URL, 0.2 generic email, 0 none. Total = Σ weight × value, rounded to 4 places; breakdown keeps every component.
  - `rank_accounts(run, lane, store, *, today: date, target: int) -> list[Business]`: scores all, ranks `verified` accounts, sets `rank`, priority High (top 5 and verified contact), Medium (rank ≤ 10), Low otherwise, and `why` = the two strongest signal lines.

- [ ] **Step 1: Write the failing tests**

```python
def test_fresh_corroborated_funding_outranks_stale_single_source():
    s_fresh, _ = score_account(b, [fresh_corroborated_funding], [verified_ceo], buyers, TODAY)
    s_stale, _ = score_account(b, [stale_single_funding], [verified_ceo], buyers, TODAY)
    assert s_fresh > s_stale

def test_breakdown_has_every_component_and_weights_apply():
    total, br = score_account(b, facts, contacts, buyers, TODAY)
    assert set(br) == set(buyers.weights)
    assert total == round(sum(buyers.weights[k] * br[k] for k in br), 4)

def test_partner_in_chennai_scores_location_one():
    _, br = score_account(p, [Evidence(field="signal:site", value="40 MW campus in Chennai", ..., verified=True)], [], partners, TODAY)
    assert br["location"] == 1.0
```

- [ ] **Step 2–4:** Run (FAIL), implement, run (PASS).
- [ ] **Step 5:** Commit: `git commit -m "Score and rank accounts per lane"`.

### Task 9: Brief and drafts

**Files:**
- Create: `bdagent/accounts/brief.py`, `bdagent/accounts/draft.py`
- Test: `tests/test_accounts_brief.py`, `tests/test_accounts_draft.py`

**Interfaces:**
- Consumes: `OPT_OUT`, `load_allowed_facts`, `Lane.angle`, `Message`.
- Produces:
  - `write_brief(b, facts, contacts, lane, allowed: list[str], out_dir: Path) -> Path`: writes `<out_dir>/briefs/<rank:02d>-<slug>.md` with four sections in order: "Who they are", "Why now" (verified signals newest first, each `- <date or 'date not found'>: <value> — "<quote>" (<link>)`, undated ones last, "(1 source)" labels kept), "What to offer" (one allowed fact chosen by the lane's first angle keyword match, else the first allowed fact), "People" (name, title, role key, the angle line, "check title" when `title_current` is False).
  - `unsupported_claims(text: str, facts: list[Evidence], allowed: list[str]) -> list[str]`: every number (digits, with `$ % M B MW GPUs` suffixes) and every capitalised organisation name that is neither in a verified fact value, the account's own name, nor an allowed fact. Returns the offending pieces.
  - `draft_account(b, facts, contacts, lane, allowed, settings, llm) -> list[Message]`: per contact, one `email` (subject + body ≤ 120 words, plain text, no links, ends with `OPT_OUT`) and one `linkedin_invite` note (≤ 280 characters), written from `settings.sender_name` as herself, Curiosity in the third person. A draft with `unsupported_claims` is redrafted once with the offending pieces named; if still unsupported it is not stored and an `Event(type="draft_dropped", payload={"claims": [...]})` is added.
  - `draft_all_accounts(run, lane, store, settings, llm, out_dir: Path, *, workers=8) -> None`: briefs and drafts for every ranked account; `stage_done "draft"`.

- [ ] **Step 1: Write the failing tests**

```python
def test_claim_not_in_facts_is_flagged():
    bad = "We can offer $2 per GPU-hour and already serve OpenAI."
    assert set(unsupported_claims(bad, facts, allowed)) >= {"$2", "OpenAI"}
    assert unsupported_claims("2,304 B300 GPUs come online in Q1 2027.", facts, allowed) == []

def test_unsupported_draft_is_redrafted_then_dropped(...):
    msgs = draft_account(b, facts, contacts, buyers, allowed, settings, llm_always_saying_openai)
    assert msgs == [] and store_events_have("draft_dropped")

def test_draft_never_claims_to_work_at_curiosity(...):
    msgs = draft_account(..., llm_ok)
    assert all("I work at Curiosity" not in m.body and "our clusters" not in m.body.lower() for m in msgs)
    assert all(m.body.endswith(OPT_OUT) for m in msgs if m.channel == "email")

def test_brief_lists_undated_signals_last_and_labelled(tmp_path):
    p = write_brief(b, facts_with_one_undated, contacts, buyers, allowed, tmp_path)
    text = p.read_text()
    assert text.index("date not found") > text.index("2026-")
```

- [ ] **Step 2–4:** Run (FAIL), implement, run (PASS). The "never claims to work at Curiosity" check also goes into `draft_account` as a refusal rule.
- [ ] **Step 5:** Commit: `git commit -m "Write account briefs and role-based drafts with a claims check"`.

### Task 10: Pipeline, command, sheet and README

**Files:**
- Modify: `bdagent/pipeline.py`, `bdagent/cli.py`, `bdagent/sheet.py`, `bdagent/doctor.py`, `config.yaml` (`serper_max_calls: 300`), `README.md`
- Test: `tests/test_accounts_pipeline.py`, `tests/test_sheet.py` (update)

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `run_accounts(lane_name: str, target: int, settings, config, *, seeds_path: str | None = None, resume: str | None = None, offline: bool = False, today: date | None = None, llm=None, client=None, store=None, out_dir="output", echo=print) -> Run`: stages `discover → read → people → check → rank → draft` through the existing `stage()` wrapper (same `RECOVERABLE` list plus `QuotaError`), run `industry=f"curiosity-{lane}"`, `city=lane.region`, `today` stored in the run's counters at creation and reused on resume, CSV written after rank and after draft.
  - CLI: `bdagent accounts --lane buyers|investors|partners [--target 15] [--seeds seeds/buyers.csv] [--resume ID] [--offline]` and `bdagent sheet --runs ID1,ID2,ID3`.
  - `account_rows(run, store) -> list[list[str]]` with columns `Rank, Account + website, Type, Region, Why now (signals), Score breakdown, Person 1 (role), Person 2 (role), Person 3 (role), First email, Brief file, Priority, Checked by you, Edited by hand`; `publish_accounts_sheet(runs, store, settings) -> str` makes tabs Buyers, Investors, Partners (one per run's lane), Evidence, Needs review, Rejected, Drafts.
  - `doctor`: Places row removed; Serper becomes required (account discovery depends on it).
  - README: "Account mode" section with setup, the three commands for the demo, where outputs go, and the safety rules (drafts only, no push).

- [ ] **Step 1: Write the failing tests**

```python
def test_offline_replay_runs_all_stages_and_ranks(tmp_path, recorded_cache):
    run = run_accounts("buyers", 3, settings, config, offline=True, today=TODAY, store=recorded_cache, out_dir=tmp_path)
    assert {"discover", "read", "people", "check", "rank", "draft"} <= {k.split("_", 1)[1] for k in run.counters if k.startswith("seconds_")}
    assert (tmp_path / run.id / "accounts.csv").exists()

def test_running_out_of_serper_credits_names_the_resume_command(...):
    with pytest.raises(StageError) as e:
        run_accounts("buyers", 15, settings, config_with_cap_1, ...)
    assert f"bdagent accounts --resume {e.value.retry_cmd.split()[-1]}" in str(e.value)
    assert store.businesses(run_id)  # what was found is kept

def test_sheet_has_one_tab_per_lane(fake_gc):
    publish_accounts_sheet([buyers_run, investors_run, partners_run], store, settings, gc=fake_gc)
    assert fake_gc.tabs[:3] == ["Buyers", "Investors", "Partners"]
```

`recorded_cache` is built in `tests/fixtures/` from small hand-written pages and search results (no network in tests).

- [ ] **Step 2–4:** Run (FAIL), implement, run (PASS). Then run the full suite in the background. Expected: all pass.
- [ ] **Step 5:** Commit: `git commit -m "Run account mode end to end: command, sheet, README"` (check CRLF on README first).

### Task 11: Seed lists, demo runs and the hand check

**Files:**
- Create: `seeds/buyers.csv`, `seeds/investors.csv`, `seeds/partners.csv` (about 25 each: name, domain)

- [ ] **Step 1:** Draft the three seed lists from public sources (for buyers: GPU cloud providers, AI labs and inference companies; investors: infrastructure and private-credit funds active in GPU or data-centre finance; partners: Indian data-centre operators and developers). Show them to Rishika and wait for her edits before any run.
- [ ] **Step 2:** `bdagent doctor`, then `bdagent accounts --lane buyers --target 15 --seeds seeds/buyers.csv`. Check the CSV and three briefs by reading them; fix and rerun with `--resume` if a stage misbehaves.
- [ ] **Step 3:** Same for investors and partners (or, if time is short, follow the spec's cut order: partner briefs, then LinkedIn drafts, then the partners run).
- [ ] **Step 4:** `bdagent sheet --runs <b>,<i>,<p>`; share the link with Rishika for her hand check of every row (Checked by you / Edited by hand), and record the counts.
- [ ] **Step 5:** Commit the seed lists: `git commit -m "Seed lists for the Curiosity demo"`. Do not push.
- [ ] **Step 6:** Write the 2–3 page design plan for Curiosity from the checked demo numbers (spec: "Design plan for Curiosity"), as a doc Rishika can export to Word or PDF.
