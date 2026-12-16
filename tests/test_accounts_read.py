from bdagent.accounts.read import AccountFacts, read_account, read_all
from bdagent.lanes import load_lane
from bdagent.models import Business, Evidence

HOME = "https://together.ai"
Q = "Together AI raised $50 million in a Series B to grow its GPU cloud for inference and training."
SITE = ("Together AI is the AI acceleration cloud. " + Q + " We run fast inference for open models. " * 5)


def _setup(store, home_text=SITE):
    run = store.create_run("curiosity-buyers", "United States")
    b = Business(id="b1", run_id=run.id, name="Together AI", website=HOME, city="United States")
    store.upsert_business(b)
    store.cache_page(HOME, home_text)
    store.cache_page("links:" + HOME, '["https://together.ai/careers", "https://together.ai/about", '
                     '"https://together.ai/blog", "https://together.ai/team", "https://together.ai/pricing"]')
    for u in ("https://together.ai/careers", "https://together.ai/about", "https://together.ai/blog",
              "https://together.ai/team"):
        store.cache_page(u, "page text " + u)
    return run, b


def test_facts_citing_unfetched_pages_or_unknown_fields_are_dropped(store, fake_llm):
    run, b = _setup(store)
    llm = fake_llm({"AccountFacts": AccountFacts(facts=[
        Evidence(field="signal:funding", value="$50M Series B", source_url=HOME, quote=Q, date="2026-05-01"),
        Evidence(field="signal:funding", value="x", source_url="https://elsewhere.com", quote=Q),
        Evidence(field="favourite_colour", value="blue", source_url=HOME, quote=Q),
        Evidence(field="signal:power", value="not a buyer kind", source_url=HOME, quote=Q)],
        lane_fit="inference company", lane_fit_quote="We run fast inference for open models.")})
    out = read_account(b, load_lane("buyers"), store, None, llm, offline=True)
    assert [f.field for f in out.facts] == ["signal:funding"] and out.facts[0].date == "2026-05-01"


def test_reads_home_plus_three_links_in_priority_order(store, fake_llm):
    run, b = _setup(store)
    llm = fake_llm({"AccountFacts": AccountFacts(facts=[])})
    read_account(b, load_lane("buyers"), store, None, llm, offline=True)
    prompt = llm.calls[0][1]
    order = [u for u in ("https://together.ai/about", "https://together.ai/blog", "https://together.ai/careers",
                         "https://together.ai/team") if f"PAGE {u} ===" in prompt]
    assert order == ["https://together.ai/about", "https://together.ai/blog", "https://together.ai/careers"]


def test_site_of_another_kind_is_rejected_with_its_quote(store, fake_llm):
    run, b = _setup(store, home_text="Acme Books. We sell accounting software for small firms. " * 10)
    llm = fake_llm({"AccountFacts": AccountFacts(facts=[], lane_fit="none",
                                                 lane_fit_quote="We sell accounting software for small firms.")})
    read_all(run, load_lane("buyers"), store, None, llm, offline=True, workers=1)
    b = store.business(b.id)
    assert b.status == "rejected" and "accounting software" in b.reject_reason and "buyers" in b.reject_reason


def test_fit_quote_not_on_the_pages_does_not_reject(store, fake_llm):
    run, b = _setup(store)
    llm = fake_llm({"AccountFacts": AccountFacts(facts=[], lane_fit="none", lane_fit_quote="We sell shoes.")})
    read_all(run, load_lane("buyers"), store, None, llm, offline=True, workers=1)
    assert store.business(b.id).status == "candidate"


def test_unreadable_site_needs_review_and_good_one_is_stored(store, fake_llm):
    run, b = _setup(store, home_text="Loading...")
    llm = fake_llm({"AccountFacts": AccountFacts(facts=[])})
    read_all(run, load_lane("buyers"), store, None, llm, offline=True, workers=1)
    got = store.business(b.id)
    assert got.status == "needs_review" and "no readable website" in got.reject_reason and "read" in got.stage_done


def test_lane_fit_and_facts_are_stored(store, fake_llm):
    run, b = _setup(store)
    llm = fake_llm({"AccountFacts": AccountFacts(facts=[
        Evidence(field="signal:funding", value="$50M Series B", source_url=HOME, quote=Q)],
        lane_fit="inference company", lane_fit_quote="We run fast inference for open models.")})
    read_all(run, load_lane("buyers"), store, None, llm, offline=True, workers=1)
    got = store.business(b.id)
    assert got.sub_type == "inference company" and "read" in got.stage_done
    assert any(e.field == "signal:funding" and e.source_url == HOME for e in store.evidence(b.id))
    read_all(run, load_lane("buyers"), store, None, llm, offline=True, workers=1)  # resume: skipped
    assert len(llm.calls) == 1


def test_buyers_get_hiring_signals_from_theirstack(store, fake_llm, fake_client_theirstack):
    from bdagent.settings import Settings

    run, b = _setup(store)
    llm = fake_llm({"AccountFacts": AccountFacts(facts=[])})
    read_all(run, load_lane("buyers"), store, fake_client_theirstack, llm, workers=1,
             settings=Settings(_env_file=None, theirstack_api_key="k"))
    assert any(e.field == "signal:gpu_hiring" and e.date == "2026-11-20" for e in store.evidence(b.id))
    assert fake_client_theirstack.last_json["company_domain_or"] == ["together.ai"]
