from bdagent.accounts.people import find_people
from bdagent.lanes import load_lane
from bdagent.models import Business, Evidence
from bdagent.settings import Settings


def _li(name, role, org, slug):
    return {"title": f"{name} - {role} - {org} | LinkedIn", "link": f"https://www.linkedin.com/in/{slug}",
            "snippet": f"{role} at {org}"}


RESULTS = {
    "economic": [_li("Stephen Balaban", "CEO", "Lambda Labs", "sb")],
    "technical": [_li("Jane Doe", "CTO", "Lambda Legal", "jd"), _li("Ravi Rao", "CTO", "Lambda Labs", "rr"),
                  _li("Maya Lin", "VP Infrastructure", "Lambda Labs", "ml")],
    "finance": [_li("Ana Cruz", "CFO", "Lambda Labs", "ac")],
}


def _serper(url, body):
    q = body["q"]
    if "CEO" in q:
        return {"organic": RESULTS["economic"]}
    if "CTO" in q:
        return {"organic": RESULTS["technical"]}
    if "CFO" in q:
        return {"organic": RESULTS["finance"]}
    return {"organic": []}


def _setup(store):
    run = store.create_run("curiosity-buyers", "United States")
    b = Business(id="b1", run_id=run.id, name="Lambda Labs", website="https://lambda.ai", city="United States",
                 stage_done=["discover", "read"])
    store.upsert_business(b)
    return run, b


def test_one_contact_per_role_economic_buyer_first(store, fake_client):
    fake_client.payload = _serper
    run, b = _setup(store)
    find_people(run, load_lane("buyers"), store, Settings(_env_file=None, serper_api_key="k"), fake_client, workers=1)
    cs = store.contacts(b.id)
    assert [c.role_key for c in cs] == ["economic", "technical", "finance"]
    assert [c.name for c in cs] == ["Stephen Balaban", "Ravi Rao", "Ana Cruz"]
    assert cs[0].linkedin_url == "https://www.linkedin.com/in/sb"
    assert cs[0].role == "primary" and {c.role for c in cs[1:]} == {"backup"}
    assert "people" in store.business(b.id).stage_done
    assert fake_client.last_json["gl"] == "us"


def test_linkedin_result_for_another_company_is_ignored(store, fake_client):
    fake_client.payload = _serper
    run, b = _setup(store)
    find_people(run, load_lane("buyers"), store, Settings(_env_file=None, serper_api_key="k"), fake_client, workers=1)
    assert "Jane Doe" not in [c.name for c in store.contacts(b.id)]


def test_site_person_and_printed_email_are_used(store, fake_client):
    fake_client.payload = lambda url, body: {"organic": []}
    run, b = _setup(store)
    store.add_evidence(b.id, Evidence(field="person", value="Stephen Balaban | Co-Founder and CEO",
                                      source_url="https://lambda.ai/about", quote="Stephen Balaban, Co-Founder and CEO",
                                      verified=False))
    store.add_evidence(b.id, Evidence(field="email", value="stephen@lambda.ai", source_url="https://lambda.ai/about",
                                      quote="write to stephen@lambda.ai"))
    find_people(run, load_lane("buyers"), store, Settings(_env_file=None, serper_api_key="k"), fake_client, workers=1)
    cs = store.contacts(b.id)
    assert len(cs) == 1 and cs[0].role_key == "economic" and cs[0].email == "stephen@lambda.ai"
    assert cs[0].email_status == "found"
