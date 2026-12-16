from datetime import date

from bdagent.accounts.check import about_this_company, check_accounts, corroborated, signal_weight
from bdagent.lanes import load_lane
from bdagent.models import Business, Contact, Evidence
from bdagent.settings import Settings

TODAY = date(2026, 12, 16)
A, C = "https://news1.com/x", "https://news2.com/y"
Q = "Lambda Labs raised $480 million in a Series D round"


def _b(**kw):
    return Business(**{"id": "1", "run_id": "r", "name": "Lambda Labs", "website": "https://lambda.ai",
                       "city": "United States", **kw})


def test_article_about_a_similarly_named_company_is_not_a_signal():
    b = _b()
    assert not about_this_company(b, "AWS Lambda now supports larger functions and longer timeouts.")
    assert about_this_company(b, "Lambda Labs raised $480 million to build more GPU clouds.")
    assert about_this_company(b, "... according to lambda.ai, the company plans ...")
    assert not about_this_company(b, "Lambda calculus is a formal system. Labs everywhere teach it.")


def test_single_source_signal_weighs_half_and_unverified_weighs_nothing():
    e = Evidence(field="signal:funding", value="$480M", source_url=A, quote=Q, date="2026-02-19", verified=True)
    assert signal_weight(e, corroborated=False, today=TODAY) == 0.5
    assert signal_weight(e, corroborated=True, today=TODAY) == 1.0
    assert signal_weight(e.model_copy(update={"verified": False}), corroborated=True, today=TODAY) == 0.0
    old = e.model_copy(update={"date": "2023-01-01"})
    assert signal_weight(old, corroborated=True, today=TODAY) == 0.0


def test_second_source_on_another_domain_corroborates():
    b = _b()
    a = Evidence(field="signal:funding", value="raised $480 million", source_url=A, quote=Q, verified=True)
    c = Evidence(field="signal:funding", value="$480M Series D", source_url=C, quote=Q, verified=True)
    same_site = Evidence(field="signal:funding", value="$480M Series D", source_url="https://news1.com/z", quote=Q,
                         verified=True)
    own = Evidence(field="signal:funding", value="Series D of $480 million", source_url="https://lambda.ai/blog",
                   quote=Q, verified=True)
    other = Evidence(field="signal:funding", value="$12M seed", source_url=C, quote=Q, verified=True)
    assert corroborated(a, [a, c], b)
    assert not corroborated(a, [a, same_site], b)
    assert corroborated(a, [a, own], b)
    assert not corroborated(a, [a, other], b)
    assert not corroborated(a, [a, c.model_copy(update={"verified": False})], b)


def _setup(store, *, person_dates=("2023-03-01", "2023-05-01"), own_page_names_ceo=False, signal=True):
    run = store.create_run("curiosity-buyers", "United States")
    b = _b(run_id=run.id, stage_done=["discover", "read", "people"])
    store.upsert_business(b)
    home = "Lambda is the GPU cloud for AI developers. " * 8
    if own_page_names_ceo:
        home += " Stephen Balaban, CEO and co-founder."
    store.cache_page("https://lambda.ai", home)
    store.cache_page(A, "Lambda Labs raised $480 million in a Series D round led by investors on Feb 19, 2026.")
    store.cache_page(C, "Old profile: Stephen Balaban, CEO of Lambda Labs, spoke in 2023.")
    store.cache_page("https://other.com/p", "Stephen Balaban, CEO at Lambda Labs, keynote 2023.")
    ev = []
    if signal:
        ev.append(Evidence(field="signal:funding", value="$480 million Series D", source_url=A, quote=Q,
                           date="2026-02-19"))
    ev += [Evidence(field="person", value="Stephen Balaban | CEO", source_url=C,
                    quote="Stephen Balaban, CEO of Lambda Labs", date=person_dates[0]),
           Evidence(field="person", value="Stephen Balaban | CEO", source_url="https://other.com/p",
                    quote="Stephen Balaban, CEO at Lambda Labs", date=person_dates[1])]
    for e in ev:
        store.add_evidence(b.id, e)
    sources = [C, "https://other.com/p"] + (["https://lambda.ai"] if own_page_names_ceo else [])
    store.upsert_contact(Contact(id="c1", business_id=b.id, role="primary", name="Stephen Balaban", title="CEO",
                                 role_key="economic", sources=sources))
    return run, b


def _check(store, run):
    return check_accounts(run, load_lane("buyers"), store, Settings(_env_file=None), None, today=TODAY, offline=True)


def test_person_with_only_old_sources_is_never_primary(store):
    run, b = _setup(store)
    _check(store, run)
    c = store.contacts(b.id)[0]
    assert c.title_current is False and c.role != "primary"
    got = store.business(b.id)
    assert got.status == "needs_review" and "decision-maker" in got.reject_reason


def test_current_person_and_fresh_signal_verify_the_account(store):
    run, b = _setup(store, own_page_names_ceo=True)
    counts = _check(store, run)
    got = store.business(b.id)
    assert got.status == "verified" and counts["verified"] == 1
    assert got.signals == ["funding: $480 million Series D (2026-02-19) (1 source)"]
    c = store.contacts(b.id)[0]
    assert c.role == "primary" and c.title_current


def test_no_signal_and_not_a_seed_needs_review(store):
    run, b = _setup(store, own_page_names_ceo=True, signal=False)
    _check(store, run)
    got = store.business(b.id)
    assert got.status == "needs_review" and "no current signal" in got.reject_reason


def test_seed_account_without_signal_can_verify(store):
    run, b = _setup(store, own_page_names_ceo=True, signal=False)
    b = store.business(b.id)
    b.stage_done = ["seed", *b.stage_done]
    store.upsert_business(b)
    _check(store, run)
    assert store.business(b.id).status == "verified"


def test_signal_from_article_about_another_company_is_dropped(store):
    run, b = _setup(store, own_page_names_ceo=True)
    store.cache_page(A, "AWS Lambda raised limits. $480 million Series D for someone else entirely.")
    store.replace_evidence(b.id, [Evidence(field="signal:funding", value="$480 million Series D", source_url=A,
                                           quote="$480 million Series D for someone else entirely")])
    _check(store, run)
    got = store.business(b.id)
    assert got.signals == [] and got.status == "needs_review"
