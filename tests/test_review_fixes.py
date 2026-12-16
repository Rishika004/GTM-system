"""Tests for the final-review findings (each failed before its fix)."""
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx

from bdagent.contacts import linkedin_people
from bdagent.models import Business, Contact, Evidence, Message
from bdagent.settings import Config, Settings
from bdagent.verify import _same_person, normalise_text

NOW = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
SITE = "https://fixit.in/"


@respx.mock
def test_linkedin_needs_city_or_domain_and_strong_name_match(store):
    respx.post("https://google.serper.dev/search").mock(return_value=httpx.Response(200, json={"organic": [
        {"title": "Asha Rao - Founder - Fix It Solutions | LinkedIn", "link": "https://in.linkedin.com/in/asha",
         "snippet": "Pune, Maharashtra"},
        {"title": "Ravi Kumar - Owner - Fix It | LinkedIn", "link": "https://in.linkedin.com/in/ravi",
         "snippet": "Hyderabad, Telangana"},
    ]}))
    with httpx.Client() as c:
        people = linkedin_people("Fix It", "Hyderabad", "k", c, store, website=SITE)
    assert [p.value for p in people] == ["Ravi Kumar | Owner"]


def test_zauba_page_must_name_the_company(store):
    from bdagent.sources.mca import directors_if_match

    text = "BIG OTHER COMPANY PRIVATE LIMITED\n01234567 RAJESH KUMAR Director 12 March 2015"
    assert directors_if_match("Fixit Mobile Private Limited", text, "https://www.zaubacorp.com/company/X") == []


# --- Critical 2: evidence value must be in its quote -----------------------------------
def test_devanagari_names_keep_vowel_signs_and_drop_native_honorifics():
    assert normalise_text("श्री रमेश कुमार जी") == "रमेश कुमार"
    assert _same_person("श्री रमेश कुमार जी", "रमेश कुमार")
    assert normalise_text("శ్రీ రమేష్ గారు") == "రమేష్"


# --- Important 10: brand domains don't merge franchisees --------------------------------
def test_live_followup_never_continues_a_safe_mode_sequence(store, settings_with_tests):
    from bdagent.send import send_due

    run = store.create_run("r", "Hyderabad")
    store.upsert_business(Business(id="b", run_id=run.id, name="F", city="Hyderabad", rank=1))
    store.upsert_contact(Contact(id="c", business_id="b", role="primary", name="R", email="r@f.in", email_status="found"))
    store.add_message(Message(id="e0", contact_id="c", business_id="b", channel="email", step=0, body="x",
                              approved=True, sent_at=NOW, live=False, thread_id="t"))
    store.add_message(Message(id="e3", contact_id="c", business_id="b", channel="email", step=3, body="y", approved=True))

    class Em:
        sent = []

        def send(self, *a):
            self.sent.append(a)
            return "m", "t"
    em = Em()
    send_due(run, store, settings_with_tests, Config(), live=True, now=NOW + timedelta(days=4),
             senders={"email": em}, sleep=lambda s: None)
    assert em.sent == []
    assert any(e.type == "mode_mismatch" for e in store.events("b"))


def test_followup_refuses_simulate_days_with_live(store, settings_with_tests):
    from bdagent.followup import run_followup
    from bdagent.safety import LiveSendRefused

    store.create_run("r", "Hyderabad")
    with pytest.raises(LiveSendRefused):
        run_followup(store, settings_with_tests, Config(), live=True, simulate_days=3, senders={})


# --- Important 4: CallFlow always TEST_PHONE, suppression, poll errors -------------------
@respx.mock
def test_failed_fetch_is_not_cached(store):
    from bdagent.sources.web import fetch_page

    respx.get("https://down.in/").mock(side_effect=httpx.ConnectTimeout("t"))
    with httpx.Client() as c:
        assert fetch_page("https://down.in/", store, c) == ""
    assert store.page("https://down.in/") is None


@respx.mock
def test_serper_quota_raises(store, monkeypatch):
    from bdagent.sources import search
    from bdagent.sources.search import QuotaError
    from bdagent.sources.search import cached_serper

    monkeypatch.setattr(search, "_sleep", lambda s: None)
    route = respx.post("https://google.serper.dev/search").mock(return_value=httpx.Response(429, json={}))
    with httpx.Client() as c, pytest.raises(QuotaError):
        cached_serper("q", "k", c, store)
    assert route.call_count == 1 + len(search.RATE_LIMIT_WAITS)  # retried before giving up


@respx.mock
def test_serper_rate_limit_is_retried_not_treated_as_out_of_credits(store, monkeypatch):
    from bdagent.sources import search

    waits = []
    monkeypatch.setattr(search, "_sleep", waits.append)
    respx.post("https://google.serper.dev/search").mock(side_effect=[
        httpx.Response(429, json={"message": "Too many requests"}),
        httpx.Response(200, json={"organic": [{"title": "T", "link": "https://x.in", "snippet": "s"}]})])
    with httpx.Client() as c:
        assert search.cached_serper("q2", "k", c, store) == [{"title": "T", "link": "https://x.in", "snippet": "s"}]
    assert waits and waits[0] >= 1


def test_serper_calls_are_spaced_to_stay_under_five_a_second():
    from bdagent.sources.search import Pacer

    now, slept = [0.0], []
    pacer = Pacer(per_second=4, clock=lambda: now[0], sleep=lambda s: (slept.append(s), now.__setitem__(0, now[0] + s)))
    for _ in range(5):
        pacer.wait()
    assert now[0] >= 1.0 - 1e-9  # 5 calls at 4 a second take at least a second


def test_validation_and_gemini_errors_are_recoverable():
    import pydantic
    from bdagent.pipeline import RECOVERABLE

    assert issubclass(pydantic.ValidationError, RECOVERABLE)
    from google.genai import errors
    assert issubclass(errors.APIError, RECOVERABLE)


# --- Important 9: runs know about each other --------------------------------------------
def test_new_run_skips_business_contacted_in_earlier_run(store, settings_with_tests):
    from bdagent.send import send_due

    old = store.create_run("r", "Hyderabad")
    store.upsert_business(Business(id="o", run_id=old.id, name="F", city="Hyderabad", place_id="P1", rank=1))
    store.add_message(Message(id="oe", contact_id=None, business_id="o", channel="email", step=0, body="x",
                              approved=True, sent_at=NOW - timedelta(days=5)))
    new = store.create_run("r", "Hyderabad")
    store.upsert_business(Business(id="n", run_id=new.id, name="F", city="Hyderabad", place_id="P1", rank=1))
    store.upsert_contact(Contact(id="c", business_id="n", role="primary", name="R", email="r@f.in", email_status="found"))
    store.add_message(Message(id="ne", contact_id="c", business_id="n", channel="email", step=0, body="x", approved=True))

    class Em:
        sent = []

        def send(self, *a):
            self.sent.append(a)
            return "m", "t"
    em = Em()
    send_due(new, store, settings_with_tests, Config(), live=False, now=NOW, senders={"email": em}, sleep=lambda s: None)
    assert em.sent == [] and any(e.type == "already_contacted" for e in store.events("n"))


def test_followup_processes_every_active_run(store, settings_with_tests):
    from bdagent.followup import run_followup

    a = store.create_run("A", "Hyderabad")
    store.upsert_business(Business(id="a1", run_id=a.id, name="A", city="Hyderabad", rank=1))
    store.upsert_contact(Contact(id="ca", business_id="a1", role="primary", name="R", email="r@a.in", email_status="found"))
    store.add_message(Message(id="a0", contact_id="ca", business_id="a1", channel="email", step=0, body="x",
                              approved=True))
    store.create_run("B", "Hyderabad")  # newer run with nothing to send

    class Em:
        sent = []

        def send(self, *a):
            self.sent.append(a)
            return "m", "t"
    em = Em()
    run_followup(store, settings_with_tests, Config(), live=False, now=NOW, senders={"email": em}, sleep=lambda s: None)
    assert len(em.sent) == 1


@respx.mock
def test_linkedin_org_must_match_business_name_not_just_contain_its_words(store):
    respx.post("https://google.serper.dev/search").mock(return_value=httpx.Response(200, json={"organic": [
        {"title": "Saidulu Peruvala - District hospital king koti hyderabad", "link": "https://in.linkedin.com/in/s",
         "snippet": "Private at District hospital king koti hyderabad"},
    ]}))
    with httpx.Client() as c:
        assert linkedin_people("Koti,Hyderabad", "Hyderabad", "k", c, store) == []


@respx.mock
def test_linkedin_comma_title_format_parsed(store):
    respx.post("https://google.serper.dev/search").mock(return_value=httpx.Response(200, json={"organic": [
        {"title": "SHRAVAN KUMAR - Owner, SRI SAI MOBILES", "link": "https://in.linkedin.com/in/sk",
         "snippet": "Owner, SRI SAI MOBILES · Location: Hyderabad."},
        {"title": "Praveen Kovuri - Sri Balaji mobiles and Electronics", "link": "https://in.linkedin.com/in/pk",
         "snippet": "Business Owner at Sri Balaji mobiles and Electronics · Location: Hyderabad."},
    ]}))
    with httpx.Client() as c:
        a = linkedin_people("Sri Sai Mobiles", "Hyderabad", "k", c, store)
        b = linkedin_people("Sri Balaji Mobiles", "Hyderabad", "k", c, store)
    assert [p.value for p in a] == ["SHRAVAN KUMAR | Owner"]
    assert [p.value for p in b] == ["Praveen Kovuri | Business Owner"]


