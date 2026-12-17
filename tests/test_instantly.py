"""Gap 4: approved sequences leave as an Instantly import file, or (guarded) through Instantly's API."""
import csv

import httpx
import pytest
import respx

from bdagent.export.instantly import (INSTANTLY_COLUMNS, UPLOAD_CONFIRMATION, InstantlyRefused, instantly_rows,
                                      push_leads, write_instantly)
from bdagent.models import Business, Contact, Message
from bdagent.settings import Settings

S = Settings(_env_file=None, test_email="me@test.com", instantly_api_key="k", instantly_campaign_id="camp-1")


def _run(store, approved=True):
    run = store.create_run("curiosity-buyers", "US")
    store.upsert_business(Business(id="b", run_id=run.id, name="Gimlet Labs", website="https://gimletlabs.ai",
                                   city="US", rank=1))
    store.upsert_contact(Contact(id="c", business_id="b", role="primary", name="Zain Asgar", title="CEO",
                                 email="zain@gimletlabs.ai", email_status="found",
                                 linkedin_url="https://www.linkedin.com/in/zain"))
    store.upsert_contact(Contact(id="d", business_id="b", role="backup", name="No Email", title="CFO"))
    for cid in ("c", "d"):
        for step, body in ((0, "first"), (3, "bump"), (10, "last")):
            store.add_message(Message(id=f"{cid}{step}", contact_id=cid, business_id="b", channel="email", step=step,
                                      subject="Capacity" if step == 0 else "Re: Capacity", body=f"{body} {cid}",
                                      approved=approved))
    return run


def test_rows_only_for_approved_people_with_an_email(store):
    rows = instantly_rows(_run(store), store)
    assert len(rows) == 1
    r = rows[0]
    assert (r["email"], r["first_name"], r["last_name"], r["company_name"]) == \
        ("zain@gimletlabs.ai", "Zain", "Asgar", "Gimlet Labs")
    assert (r["subject_1"], r["body_1"], r["body_2"], r["body_3"]) == ("Capacity", "first c", "bump c", "last c")
    assert instantly_rows(_run(store, approved=False), store) == []


def test_write_instantly_makes_the_csv_and_a_sequence_guide(store, tmp_path):
    csv_path = write_instantly(_run(store), store, tmp_path)
    with open(csv_path, encoding="utf-8-sig") as f:
        got = list(csv.DictReader(f))
    assert list(got[0]) == INSTANTLY_COLUMNS and got[0]["body_2"] == "bump c"
    guide = (tmp_path / "instantly-sequence.txt").read_text(encoding="utf-8")
    assert "{{body_1}}" in guide and "3 days" in guide and "7 days" in guide


@respx.mock
def test_test_push_uploads_one_lead_to_your_own_address(store):
    route = respx.post("https://api.instantly.ai/api/v2/leads").mock(return_value=httpx.Response(200, json={"id": "l"}))
    with httpx.Client() as client:
        n = push_leads(instantly_rows(_run(store), store), S, client, live=False)
    assert n == 1 and route.call_count == 1
    body = route.calls[0].request.read().decode()
    assert '"email":"me@test.com"' in body.replace(" ", "") and "zain@gimletlabs.ai" not in body
    assert route.calls[0].request.headers["Authorization"] == "Bearer k"


def test_live_push_needs_the_typed_confirmation_and_keys(store):
    rows = instantly_rows(_run(store), store)
    with pytest.raises(InstantlyRefused):
        push_leads(rows, S, None, live=True, confirmation="yes")
    with pytest.raises(InstantlyRefused):
        push_leads(rows, Settings(_env_file=None), None, live=False)
    assert UPLOAD_CONFIRMATION == "UPLOAD REAL LEADS TO INSTANTLY"
