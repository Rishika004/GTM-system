from datetime import date

from bdagent.accounts.rank import rank_accounts, score_account
from bdagent.lanes import load_lane
from bdagent.models import Business, Contact, Evidence

TODAY = date(2026, 12, 16)
BUYERS, PARTNERS = load_lane("buyers"), load_lane("partners")


def _b(**kw):
    return Business(**{"id": "b1", "run_id": "r", "name": "Lambda Labs", "website": "https://lambda.ai",
                       "city": "United States", "sub_type": "neocloud", "status": "verified", **kw})


def _fund(url, value="$480M Series D", d="2026-10-01", verified=True):
    return Evidence(field="signal:funding", value=value, source_url=url, quote="q", date=d, verified=verified)


CEO = Contact(id="c", business_id="b1", role="primary", name="S B", confidence="verified", title_current=True,
              role_key="economic", linkedin_url="https://www.linkedin.com/in/sb")


def test_fresh_corroborated_funding_outranks_stale_single_source():
    fresh = [_fund("https://a.com/x"), _fund("https://b.com/y")]
    stale = [_fund("https://a.com/x", d="2025-03-01")]
    s_fresh, _ = score_account(_b(), fresh, [CEO], BUYERS, TODAY)
    s_stale, _ = score_account(_b(), stale, [CEO], BUYERS, TODAY)
    assert s_fresh > s_stale


def test_breakdown_has_every_component_and_weights_apply():
    total, br = score_account(_b(), [_fund("https://a.com/x")], [CEO], BUYERS, TODAY)
    assert set(br) == set(BUYERS.weights)
    assert total == round(sum(BUYERS.weights[k] * br[k] for k in br), 4)
    assert br["fit"] == 1.0 and br["contact"] == 1.0 and br["reach"] == 0.7 and br["timing"] == 1.0
    assert br["demand"] == 0.25  # one single-source fresh signal: 0.5 / cap 2.0


def test_unknown_fit_and_no_contact():
    _, br = score_account(_b(sub_type=None), [], [], BUYERS, TODAY)
    assert br["fit"] == 0.5 and br["contact"] == 0.0 and br["reach"] == 0.0 and br["demand"] == 0.0


def test_unverified_signal_counts_for_nothing():
    _, br = score_account(_b(), [_fund("https://a.com/x", verified=False)], [CEO], BUYERS, TODAY)
    assert br["demand"] == 0.0 and br["timing"] == 0.0


def test_single_source_primary_and_personal_email():
    c = CEO.model_copy(update={"confidence": "single_source", "email": "s@lambda.ai", "email_status": "found"})
    _, br = score_account(_b(), [], [c], BUYERS, TODAY)
    assert br["contact"] == 0.5 and br["reach"] == 1.0


def test_partner_in_chennai_scores_location_one():
    p = _b(name="Yotta", website="https://yotta.com", city="India", sub_type="data center operator")
    ev = Evidence(field="signal:site", value="40 MW campus in Chennai", source_url="https://n.com/a", quote="q",
                  verified=True)
    _, br = score_account(p, [ev], [], PARTNERS, TODAY)
    assert br["location"] == 1.0


def test_rank_sets_priority_and_why(store):
    run = store.create_run("curiosity-buyers", "United States")
    for i in range(12):
        b = _b(id=f"b{i}", run_id=run.id, name=f"Co {i}", website=f"https://co{i}.ai",
               sub_type="neocloud" if i < 6 else "other ai company",
               signals=[f"funding: round {i} (2026-10-01)", "launch: model (date not found) (1 source)"])
        store.upsert_business(b)
        store.add_evidence(b.id, _fund(f"https://a{i}.com/x", value=f"round {i}"))
        store.upsert_contact(CEO.model_copy(update={"id": f"c{i}", "business_id": b.id}))
    store.upsert_business(_b(id="r1", run_id=run.id, status="needs_review"))
    ranked = rank_accounts(run, BUYERS, store, today=TODAY, target=15)
    assert [b.rank for b in ranked] == list(range(1, 13))
    assert [b.priority for b in ranked[:5]] == ["High"] * 5
    assert ranked[7].priority == "Medium" and ranked[11].priority == "Low"
    assert ranked[0].why.startswith("funding:")
    assert store.business("r1").rank is None
