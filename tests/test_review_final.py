"""Final whole-branch review findings, one test each."""
from datetime import date

import pytest

from bdagent.accounts.check import about_this_company
from bdagent.accounts.discover import discover_accounts, load_seeds
from bdagent.accounts.draft import Draft, draft_account, draft_all_accounts, unsupported_claims
from bdagent.accounts.read import AccountFacts, read_all
from bdagent.lanes import load_allowed_facts, load_lane
from bdagent.models import Business, Contact, Evidence
from bdagent.settings import Settings
from bdagent.sources.search import QuotaError

TODAY = date(2026, 12, 16)
ALLOWED = load_allowed_facts()
FACTS = [Evidence(field="signal:funding", value="$305M Series B", source_url="https://n.com/a",
                  quote="Together AI raised $305 million", verified=True)]


def test_1_near_matches_do_not_name_the_company():
    t = Business(id="1", run_id="r", name="Together AI", website="https://together.ai", city="US")
    assert not about_this_company(t, "The team came together again after the launch.")
    fw = Business(id="2", run_id="r", name="Fireworks AI", website="https://fireworks.ai", city="US")
    assert not about_this_company(fw, "We watched fireworks at the park.")
    ll = Business(id="3", run_id="r", name="Lambda Labs", website="https://lambda.ai", city="US")
    assert not about_this_company(ll, "Students in the lambda lab ran tests.")
    one = Business(id="4", run_id="r", name="Lambda", website="https://lambda.ai", city="US")
    assert not about_this_company(one, "AWS Lambda now supports longer functions.")
    assert about_this_company(one, "Lambda, Inc. raised a new round.")
    assert about_this_company(one, "Lambda Labs raised a new round.")
    assert about_this_company(t, "Together AI raised $305 million.")


def test_2_invented_prices_and_we_claims_are_flagged():
    assert unsupported_claims("Capacity is $4 per GPU-hour.", FACTS, ALLOWED)
    assert unsupported_claims("Pricing starts at $0.06 per GPU-hour.", FACTS, ALLOWED)
    assert unsupported_claims("Hi Priya, we already run 2,304 B300 GPUs.", FACTS, ALLOWED)
    assert unsupported_claims("Happy to show you our roadmap.", FACTS, ALLOWED)
    assert unsupported_claims("2,304 B300 GPUs come online in Q1 2027.", FACTS, ALLOWED) == []
    assert unsupported_claims("The first 2,304 GPUs go live in Q1 2027.", FACTS, ALLOWED) == []


def test_3_recipient_title_and_weekend_are_not_claims(store, fake_llm):
    b = Business(id="b1", run_id="r", name="Acme AI", website="https://acme.ai", city="US", rank=1)
    c = Contact(id="c1", business_id="b1", role="primary", name="Priya Shah", title="VP of Machine Learning Platform",
                role_key="technical")
    d = Draft(subject="Dedicated B300 capacity",
              email_body="Hi Priya, as VP of Machine Learning Platform at Acme AI you may want dedicated B300 "
                         "clusters from Q1 2027. Free for a call on Saturday or Sunday? Rishika",
              linkedin_note="Hi Priya, Curiosity AI has dedicated B300 capacity from Q1 2027.")
    msgs = draft_account(b, [], [c], load_lane("buyers"), ALLOWED, Settings(_env_file=None, sender_name="Rishika"),
                         fake_llm({"Draft": d}), store=store)
    assert len(msgs) == 2


def _read_setup(store):
    run = store.create_run("curiosity-buyers", "United States")
    b = Business(id="b1", run_id=run.id, name="Together AI", website="https://together.ai", city="United States")
    store.upsert_business(b)
    store.cache_page("https://together.ai", "Together AI is the AI acceleration cloud. " * 10)
    store.cache_page("links:https://together.ai", "[]")
    return run, b


def test_4_theirstack_credit_cap_is_applied(store, fake_llm, fake_client_theirstack):
    run, b = _read_setup(store)
    store.set_counter(run.id, "theirstack_credits", 150)
    with pytest.raises(QuotaError):
        read_all(run, load_lane("buyers"), store, fake_client_theirstack, fake_llm({"AccountFacts": AccountFacts(facts=[])}),
                 workers=1, settings=Settings(_env_file=None, theirstack_api_key="k"), theirstack_max_credits=150)


def test_5_job_board_fallback_signals_can_be_checked(store, fake_llm, fake_client):
    from bdagent.accounts.check import _check_fact

    run, b = _read_setup(store)
    fake_client.payload = lambda url, body: {"organic": [
        {"title": "GPU Infrastructure Engineer - Together AI", "link": "https://boards.greenhouse.io/together/1",
         "snippet": "Together AI is hiring a GPU Infrastructure Engineer to run large clusters."}]}
    read_all(run, load_lane("buyers"), store, fake_client, fake_llm({"AccountFacts": AccountFacts(facts=[])}),
             workers=1, settings=Settings(_env_file=None, serper_api_key="k"))
    hiring = [e for e in store.evidence(b.id) if e.field == "signal:gpu_hiring"]
    assert hiring and _check_fact(hiring[0], store.business(b.id), store, 90)


def test_6_messy_seed_files(tmp_path):
    extra = tmp_path / "e.csv"
    extra.write_text("name,domain\nCrusoe,crusoe.ai,extra\n", encoding="utf-8")
    assert load_seeds(str(extra))[0] == [("Crusoe", "crusoe.ai")]
    wrong = tmp_path / "w.csv"
    wrong.write_text("Company,Website\nCrusoe,crusoe.ai\n", encoding="utf-8")
    with pytest.raises(ValueError, match="name,domain"):
        load_seeds(str(wrong))
    shared = tmp_path / "s.csv"
    shared.write_text("name,domain\nX,https://www.linkedin.com/company/x\nY,y.github.io\n", encoding="utf-8")
    pairs, bad = load_seeds(str(shared))
    assert pairs == [] and len(bad) == 2


def test_7_seed_already_found_earlier_is_reported(store, fake_llm, fake_client):
    s = Settings(_env_file=None, serper_api_key="k")
    llm = fake_llm({"NamedCompanies": {"companies": []}})
    first = store.create_run("curiosity-buyers", "United States")
    discover_accounts(first, load_lane("buyers"), store, s, fake_client, seeds=[("CoreWeave", "coreweave.com")],
                      llm=llm, today=TODAY)
    said = []
    second = store.create_run("curiosity-buyers", "United States")
    discover_accounts(second, load_lane("buyers"), store, s, fake_client, seeds=[("CoreWeave", "coreweave.com")],
                      llm=llm, today=TODAY, echo=said.append)
    assert any("CoreWeave" in m and first.id in m for m in said)


def test_8_only_top_target_accounts_are_drafted(store, fake_llm, tmp_path):
    run = store.create_run("curiosity-buyers", "United States")
    for i in (1, 2, 3):
        store.upsert_business(Business(id=f"b{i}", run_id=run.id, name=f"Co {i}", website=f"https://co{i}.ai",
                                       city="US", rank=i, status="verified"))
    draft_all_accounts(run, load_lane("buyers"), store, Settings(_env_file=None), fake_llm({}), tmp_path,
                       workers=1, target=2)
    assert sorted(p.name for p in (tmp_path / "briefs").iterdir()) == ["01-co-1.md", "02-co-2.md"]
