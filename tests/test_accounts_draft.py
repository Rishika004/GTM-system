from bdagent.accounts.draft import Draft, draft_account, draft_all_accounts, unsupported_claims
from bdagent.lanes import load_allowed_facts, load_lane
from bdagent.models import Business, Contact, Evidence
from bdagent.outreach_text import OPT_OUT
from bdagent.settings import Settings

BUYERS = load_lane("buyers")
ALLOWED = load_allowed_facts()
FACTS = [Evidence(field="signal:funding", value="$305M Series B", source_url="https://n.com/a",
                  quote="Together AI raised $305 million", date="2026-12-13", verified=True)]
B = Business(id="b1", run_id="r", name="Together AI", website="https://together.ai", city="United States", rank=1)
CEO = Contact(id="c1", business_id="b1", role="primary", name="Vipul Ved Prakash", title="CEO", role_key="economic",
              linkedin_url="https://www.linkedin.com/in/vipul")
S = Settings(_env_file=None, sender_name="Rishika Thakur")

GOOD = Draft(subject="Dedicated B300 capacity for Together AI",
             email_body="Hi Vipul, congrats on the $305M Series B. Curiosity AI offers dedicated NVIDIA B300 "
                        "clusters on 3 to 5 year terms, with the first 2,304 GPUs live in Q1 2027. Would a short "
                        "call help? Rishika",
             linkedin_note="Hi Vipul, saw the $305M Series B. Curiosity AI has dedicated B300 capacity from Q1 2027. "
                           "Happy to share details.")
BAD = Draft(subject="GPUs", email_body="We can offer $2 per GPU-hour and already serve OpenAI.",
            linkedin_note="We serve OpenAI.")


def test_claim_not_in_facts_is_flagged():
    bad = "We can offer $2 per GPU-hour and already serve OpenAI."
    assert {"$2", "OpenAI"} <= set(unsupported_claims(bad, FACTS, ALLOWED))
    assert unsupported_claims("2,304 B300 GPUs come online in Q1 2027.", FACTS, ALLOWED) == []
    assert unsupported_claims("Congrats on the $305M Series B.", FACTS, ALLOWED) == []
    assert "$9M" in unsupported_claims("Build cost is $9M per MW.", FACTS, ALLOWED)


def test_good_draft_gives_an_email_and_an_invite_per_contact(store, fake_llm):
    msgs = draft_account(B, FACTS, [CEO], BUYERS, ALLOWED, S, fake_llm({"Draft": GOOD}), store=store)
    assert [m.channel for m in msgs] == ["email", "linkedin_invite"]
    email = msgs[0]
    assert email.body.endswith(OPT_OUT) and email.subject and email.contact_id == "c1" and not email.approved
    assert len(msgs[1].body) <= 280


def test_unsupported_draft_is_redrafted_then_dropped(store, fake_llm):
    llm = fake_llm({"Draft": BAD})
    msgs = draft_account(B, FACTS, [CEO], BUYERS, ALLOWED, S, llm, store=store)
    assert msgs == [] and len(llm.calls) == 2
    ev = [e for e in store.events("b1") if e.type == "draft_dropped"]
    assert ev and "OpenAI" in ev[0].payload["claims"]
    assert "OpenAI" in llm.calls[1][1]  # the redraft names what to remove


def test_redraft_that_fixes_the_claim_is_kept(store, fake_llm):
    answers = iter([BAD, GOOD])
    msgs = draft_account(B, FACTS, [CEO], BUYERS, ALLOWED, S, fake_llm({"Draft": lambda p: next(answers)}),
                         store=store)
    assert len(msgs) == 2


def test_draft_never_claims_to_work_at_curiosity(store, fake_llm):
    insider = GOOD.model_copy(update={"email_body": "Hi Vipul, I work at Curiosity AI and our clusters are ready."})
    msgs = draft_account(B, FACTS, [CEO], BUYERS, ALLOWED, S, fake_llm({"Draft": insider}), store=store)
    assert msgs == []


def test_overlong_note_is_not_kept(store, fake_llm):
    long = GOOD.model_copy(update={"linkedin_note": "Hi Vipul. " + "Curiosity AI " * 40})
    assert draft_account(B, FACTS, [CEO], BUYERS, ALLOWED, S, fake_llm({"Draft": long}), store=store) == []


def test_draft_all_writes_briefs_and_messages(store, fake_llm, tmp_path):
    run = store.create_run("curiosity-buyers", "United States")
    b = B.model_copy(update={"run_id": run.id, "status": "verified"})
    store.upsert_business(b)
    store.add_evidence(b.id, FACTS[0])
    store.upsert_contact(CEO)
    draft_all_accounts(run, BUYERS, store, S, fake_llm({"Draft": GOOD}), tmp_path, workers=1)
    assert (tmp_path / "briefs" / "01-together-ai.md").exists()
    assert len(store.messages(run.id)) == 2 and "draft" in store.business("b1").stage_done


def test_ordinary_words_starting_a_sentence_are_not_claims():
    assert unsupported_claims("Great timing on the raise. Curious whether capacity matters. Open to a call?",
                              FACTS, ALLOWED) == []
    assert unsupported_claims("Great news. OpenAI uses them.", FACTS, ALLOWED) == ["OpenAI"]


def test_prompt_gives_the_angle_as_what_to_offer_not_as_their_goal(store, fake_llm):
    llm = fake_llm({"Draft": GOOD})
    draft_account(B, FACTS, [CEO], BUYERS, ALLOWED, S, llm, store=store)
    prompt = llm.calls[0][1]
    assert "cares about" not in prompt and "What to offer this person" in prompt
    assert "Rishika Thakur" in prompt
