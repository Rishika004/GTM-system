from bdagent.accounts.brief import write_brief
from bdagent.lanes import load_allowed_facts, load_lane
from bdagent.models import Business, Contact, Evidence


def test_brief_lists_undated_signals_last_and_labelled(tmp_path):
    b = Business(id="b1", run_id="r", name="Together AI", website="https://together.ai", city="United States",
                 rank=3, sub_type="inference company")
    facts = [
        Evidence(field="signal:launch", value="New model", source_url="https://n.com/u", quote="launched a model",
                 verified=True),
        Evidence(field="signal:funding", value="$305M Series B", source_url="https://n.com/a",
                 quote="raised $305 million", date="2026-12-13", verified=True),
        Evidence(field="signal:funding", value="old", source_url="https://n.com/o", quote="x", date="2026-01-02",
                 verified=True),
        Evidence(field="signal:fleet", value="not checked", source_url="https://n.com/z", quote="x", verified=False),
        Evidence(field="about", value="Together AI is the AI acceleration cloud.", source_url="https://together.ai",
                 quote="the AI acceleration cloud", verified=True),
    ]
    contacts = [Contact(id="c", business_id="b1", role="backup", name="Old Exec", title="CFO", role_key="finance",
                        title_current=False)]
    p = write_brief(b, facts, contacts, load_lane("buyers"), load_allowed_facts(), tmp_path)
    text = p.read_text(encoding="utf-8")
    assert p.name == "03-together-ai.md" and p.parent.name == "briefs"
    heads = [text.index(h) for h in ("## Who they are", "## Why now", "## What to offer", "## People")]
    assert heads == sorted(heads)
    assert text.index("2026-12-13") < text.index("2026-01-02") < text.index("date not found")
    assert "not checked" not in text and "AI acceleration cloud" in text
    assert "check title" in text and "Old Exec" in text
    assert "3 to 5 year" in text or "dedicated" in text.lower()
