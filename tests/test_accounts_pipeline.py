from datetime import date

import pytest

from bdagent.accounts.pipeline import run_accounts
from bdagent.pipeline import StageError
from bdagent.settings import Config, Settings
from bdagent.sheet import ACCOUNT_COLUMNS, account_rows, publish_accounts_sheet

TODAY = date(2026, 12, 16)
FUNDING_Q = '"raises" "Series" GPU cloud'
SITE = ("Together AI is the AI acceleration cloud for inference and training of open models. " * 4 +
        "Vipul Ved Prakash, Co-Founder and CEO. Contact us at hello@together.ai.")
ARTICLE = "Together AI raised $305 million in a Series B to expand its GPU cloud for inference, the company said."


def _serper(url, body):
    q = body["q"]
    if url.endswith("/news"):
        if q == FUNDING_Q:
            return {"news": [{"title": "Together AI raises $305M Series B", "link": "https://news.example.com/t",
                              "snippet": "Together AI raised $305 million in a Series B", "date": "3 days ago"}]}
        return {"news": []}
    if q == '"Together AI" official site':
        return {"organic": [{"title": "Together AI", "link": "https://www.together.ai/", "snippet": ""}]}
    if "linkedin.com/in" in q and "CEO" in q:
        return {"organic": [{"title": "Vipul Ved Prakash - CEO - Together AI | LinkedIn",
                             "link": "https://www.linkedin.com/in/vipul", "snippet": "CEO at Together AI"}]}
    return {"organic": []}


class _Answers:
    def __init__(self, fake_llm):
        from bdagent.accounts.draft import Draft

        self.llm = fake_llm({
            "NamedCompanies": {"companies": ["Together AI"]},
            "AccountFacts": lambda p: {"facts": [
                {"field": "signal:funding", "value": "$305 million Series B", "source_url": "https://news.example.com/t",
                 "quote": "Together AI raised $305 million in a Series B", "date": "2026-12-13"},
                {"field": "person", "value": "Vipul Ved Prakash | Co-Founder and CEO", "source_url": "https://together.ai",
                 "quote": "Vipul Ved Prakash, Co-Founder and CEO"}],
                "lane_fit": "inference company",
                "lane_fit_quote": "the AI acceleration cloud for inference and training of open models"},
            "Draft": Draft(subject="Dedicated B300 capacity",
                           email_body="Hi Vipul, congrats on the $305 million Series B. Curiosity AI offers dedicated "
                                      "NVIDIA B300 clusters, with the first 2,304 GPUs live in Q1 2027. Open to a short "
                                      "call? Rishika",
                           linkedin_note="Hi Vipul, congrats on the Series B. Curiosity AI has dedicated B300 capacity "
                                         "from Q1 2027."),
            "FollowUps": {"bump": "Hi Vipul, a quick nudge on dedicated B300 capacity. Rishika",
                          "linkedin_dm": "Hi Vipul, thanks for connecting. Open to a short call?",
                          "final": "Hi Vipul, last note from me. Rishika"},
        })


def _cache(store):
    store.cache_page("https://together.ai", SITE)
    store.cache_page("links:https://together.ai", "[]")
    store.cache_page("https://news.example.com/t", ARTICLE)


def _settings():
    return Settings(_env_file=None, serper_api_key="k", sender_name="Rishika Thakur")


def test_runs_all_stages_and_ranks_without_network(store, fake_llm, fake_client, tmp_path):
    fake_client.payload = _serper
    _cache(store)
    run = run_accounts("buyers", 3, _settings(), Config(), today=TODAY, llm=_Answers(fake_llm).llm,
                       client=fake_client, store=store, out_dir=str(tmp_path), echo=lambda *a: None)
    stages = {k.split("_", 1)[1] for k in store.get_run(run.id).counters if k.startswith("seconds_")}
    assert {"discover", "read", "people", "check", "rank", "draft"} <= stages
    assert (tmp_path / run.id / "accounts.csv").exists()
    b = store.businesses(run.id)[0]
    assert b.status == "verified" and b.rank == 1 and b.priority == "High"
    assert run.industry == "gtm-buyers" and run.city == "United States"
    assert (tmp_path / run.id / "briefs" / "01-together-ai.md").exists()
    assert {m.channel for m in store.messages(run.id)} == {"email", "linkedin_invite", "linkedin_dm"}
    assert sorted({m.step for m in store.messages(run.id)}) == [0, 3, 6, 10]
    rows = account_rows(store.get_run(run.id), store)
    assert len(rows) == 1 and len(rows[0]) == len(ACCOUNT_COLUMNS) and rows[0][0] == "1"
    assert "Vipul Ved Prakash" in rows[0][6]


def test_resume_offline_reuses_the_run_date_and_does_no_new_work(store, fake_llm, fake_client, tmp_path):
    fake_client.payload = _serper
    _cache(store)
    run = run_accounts("buyers", 3, _settings(), Config(), today=TODAY, llm=_Answers(fake_llm).llm,
                       client=fake_client, store=store, out_dir=str(tmp_path), echo=lambda *a: None)
    calls = fake_client.calls
    again = run_accounts("buyers", 3, Settings(_env_file=None), Config(), resume=run.id, offline=True,
                         client=fake_client, store=store, out_dir=str(tmp_path), echo=lambda *a: None)
    assert again.id == run.id and fake_client.calls == calls
    assert store.get_run(run.id).counters["today"] == "2026-12-16"


def test_running_out_of_serper_credits_names_the_resume_command(store, fake_llm, fake_client, tmp_path):
    fake_client.payload = _serper
    seeds = tmp_path / "seeds.csv"
    seeds.write_text("name,domain\nCoreWeave,coreweave.com\n", encoding="utf-8")
    with pytest.raises(StageError) as e:
        run_accounts("buyers", 15, _settings(), Config(serper_max_calls=1), seeds_path=str(seeds), today=TODAY,
                     llm=_Answers(fake_llm).llm, client=fake_client, store=store, out_dir=str(tmp_path),
                     echo=lambda *a: None)
    run_id = e.value.retry_cmd.split()[-1]
    assert e.value.retry_cmd == f"bdagent accounts --resume {run_id}" and e.value.stage == "discover"
    assert "bdagent accounts --resume" in str(e.value)
    assert [b.name for b in store.businesses(run_id)] == ["CoreWeave"]


def test_bad_seed_rows_are_reported(store, fake_llm, fake_client, tmp_path):
    fake_client.payload = lambda url, body: {"organic": [], "news": []}
    seeds = tmp_path / "seeds.csv"
    seeds.write_text("name,domain\nNoDomain,\n", encoding="utf-8")
    said = []
    run_accounts("buyers", 15, _settings(), Config(), seeds_path=str(seeds), today=TODAY, llm=_Answers(fake_llm).llm,
                 client=fake_client, store=store, out_dir=str(tmp_path), echo=said.append)
    assert any("NoDomain" in s for s in said)


class _WS:
    def __init__(self, title):
        self.title, self.values = title, None

    def update_title(self, t):
        self.title = t

    def update(self, range_name=None, values=None):
        self.values = values

    def clear(self):
        self.values = None

    def freeze(self, rows=0):
        pass

    def format(self, *a, **k):
        pass


class _Sheet:
    def __init__(self):
        self.sheet1 = _WS("Sheet1")
        self.tabs = [self.sheet1]
        self.id, self.url = "sid", "https://docs.google.com/spreadsheets/d/sid"

    def worksheets(self):
        return list(self.tabs)

    def add_worksheet(self, title, rows, cols):
        ws = _WS(title)
        self.tabs.append(ws)
        return ws

    def share(self, *a, **k):
        pass


class _GC:
    def __init__(self):
        self.sheet = _Sheet()

    def create(self, title):
        return self.sheet

    @property
    def tabs(self):
        return [w.title for w in self.sheet.tabs]


def test_sheet_has_one_tab_per_lane(store):
    runs = [store.create_run(f"curiosity-{lane}", "X") for lane in ("buyers", "investors", "partners")]
    gc = _GC()
    url = publish_accounts_sheet(runs, store, Settings(_env_file=None), gc=gc)
    assert gc.tabs[:3] == ["Buyers", "Investors", "Partners"]
    assert gc.tabs[3:] == ["Funnel", "Evidence", "Needs review", "Rejected", "Drafts"]
    assert gc.sheet.tabs[0].values[0] == ACCOUNT_COLUMNS and url.endswith("sid")


def test_a_search_from_the_form_is_saved_and_resumed_with_its_own_settings(store, fake_llm, fake_client, tmp_path):
    from bdagent.search_form import SearchForm

    fake_client.payload = _serper
    _cache(store)
    form = SearchForm(lane="buyers", name="Labs", region="India", account_types=["neocloud", "ai lab"],
                      signals=["funding"], roles=["economic"], target=5, known_companies="Lambda, lambda.ai",
                      job="j9")
    run = run_accounts("buyers", 5, _settings(), Config(), search=form, today=TODAY, llm=_Answers(fake_llm).llm,
                       client=fake_client, store=store, out_dir=str(tmp_path), echo=lambda *a: None)
    saved = store.get_run(run.id)
    assert saved.city == "India" and saved.counters["search"]["job"] == "j9"
    assert saved.counters["stage"] == "done"
    assert any(b.name == "Lambda" for b in store.businesses(run.id))  # known companies are seeds
    seen = []
    import bdagent.accounts.pipeline as ap
    real = ap.read_all
    ap.read_all = lambda run, lane, *a, **k: seen.append(lane) or real(run, lane, *a, **k)
    try:
        run_accounts("buyers", 5, Settings(_env_file=None), Config(), resume=run.id, offline=True, store=store,
                     client=fake_client, llm=_Answers(fake_llm).llm, out_dir=str(tmp_path), echo=lambda *a: None)
    finally:
        ap.read_all = real
    assert seen and seen[0].gl == "in" and list(seen[0].roles) == ["economic"]
