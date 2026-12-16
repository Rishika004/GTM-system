from datetime import date

from bdagent.accounts.discover import discover_accounts, load_seeds, registrable
from bdagent.lanes import load_lane
from bdagent.settings import Settings

TODAY = date(2026, 12, 16)
FUNDING_Q = '"raises" "Series" GPU cloud'


def _serper(url, body):
    q = body["q"]
    if url.endswith("/news"):
        if q != FUNDING_Q:
            return {"news": []}
        return {"news": [
            {"title": "Together AI raises $305M Series B", "link": "https://news.example.com/together-b",
             "snippet": "Together AI raised $305 million to expand its GPU cloud.", "date": "3 days ago"},
            {"title": "Together AI signs GPU capacity deal", "link": "https://wire.example.com/together-deal",
             "snippet": "Together AI agreed to lease more GPUs.", "date": "Mar 5, 2026"},
            {"title": "Ghostly Compute raises seed", "link": "https://news.example.com/ghost",
             "snippet": "Ghostly Compute raised a seed round.", "date": ""},
        ]}
    if q == '"Together AI" official site':
        return {"organic": [{"title": "Together AI", "link": "https://www.together.ai/about", "snippet": ""}]}
    if q == '"Ghostly Compute" official site':
        return {"organic": [{"title": "Ghostly Compute | LinkedIn", "link": "https://www.linkedin.com/company/x",
                             "snippet": ""}]}
    return {"organic": []}


def _llm(fake_llm):
    return fake_llm({"NamedCompanies": {"companies": ["Together AI", "Ghostly Compute"]}})


def test_seed_csv_is_cleaned_and_bad_rows_reported(tmp_path):
    p = tmp_path / "s.csv"
    p.write_text('\ufeffname,domain\nCoreWeave,https://www.coreweave.com/about\n"Lambda, Inc.",lambda.ai\n'
                 'CoreWeave,coreweave.com\nNoDomain,\n,\n', encoding="utf-8")
    pairs, bad = load_seeds(str(p))
    assert pairs == [("CoreWeave", "coreweave.com"), ("Lambda, Inc.", "lambda.ai")]
    assert len(bad) == 1 and "NoDomain" in bad[0]


def test_registrable_domain():
    assert registrable("https://blog.together.ai/post") == "together.ai"
    assert registrable("www.yotta.co.in") == "yotta.co.in"
    assert registrable("") is None


def test_one_account_per_domain_with_its_signals(store, fake_llm, fake_client):
    fake_client.payload = _serper
    run = store.create_run("curiosity-buyers", "United States")
    n = discover_accounts(run, load_lane("buyers"), store, Settings(_env_file=None, serper_api_key="k"),
                          fake_client, seeds=[], llm=_llm(fake_llm), today=TODAY)
    assert n == 1
    b = store.businesses(run.id)[0]
    assert b.website == "https://together.ai" and b.city == "United States" and b.name == "Together AI"
    sig = [e for e in store.evidence(b.id) if e.field.startswith("signal:")]
    assert len(sig) == 2 and all(e.field == "signal:funding" and not e.verified for e in sig)
    assert sorted(e.date for e in sig) == ["2026-03-05", "2026-12-13"]


def test_seed_accounts_are_added_and_not_doubled_by_search(store, fake_llm, fake_client):
    fake_client.payload = _serper
    run = store.create_run("curiosity-buyers", "United States")
    n = discover_accounts(run, load_lane("buyers"), store, Settings(_env_file=None, serper_api_key="k"),
                          fake_client, seeds=[("Together AI", "together.ai"), ("CoreWeave", "coreweave.com")],
                          llm=_llm(fake_llm), today=TODAY)
    assert n == 2 and sorted(b.name for b in store.businesses(run.id)) == ["CoreWeave", "Together AI"]
    assert all("seed" in b.stage_done for b in store.businesses(run.id))


def test_domain_found_in_an_earlier_run_is_not_added_again(store, fake_llm, fake_client):
    s = Settings(_env_file=None, serper_api_key="k")
    first = store.create_run("curiosity-buyers", "United States")
    discover_accounts(first, load_lane("buyers"), store, s, fake_client, seeds=[("CoreWeave", "coreweave.com")],
                      llm=_llm(fake_llm), today=TODAY)
    second = store.create_run("curiosity-buyers", "United States")
    n = discover_accounts(second, load_lane("buyers"), store, s, fake_client,
                          seeds=[("CoreWeave", "https://www.coreweave.com/")], llm=_llm(fake_llm), today=TODAY)
    assert n == 0
    other_lane = store.create_run("curiosity-investors", "United States")
    assert discover_accounts(other_lane, load_lane("investors"), store, s, fake_client,
                             seeds=[("CoreWeave", "coreweave.com")], llm=_llm(fake_llm), today=TODAY) == 1
