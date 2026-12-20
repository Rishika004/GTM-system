"""The system is "GTM System"; the client it works for lives only in profiles/client.yaml."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_client_comes_from_the_client_profile():
    from bdagent.lanes import load_allowed_facts, load_client

    c = load_client()
    assert c.name == "Curiosity AI" and c.short_name == "Curiosity"
    assert c.facts == load_allowed_facts() and len(c.facts) >= 10


def test_profiles_are_named_by_lane_not_by_client():
    assert sorted(p.name for p in (ROOT / "profiles").glob("*.yaml")) == \
        ["buyers.yaml", "client.yaml", "investors.yaml", "partners.yaml"]


def test_new_runs_use_the_gtm_prefix_and_old_ones_still_read():
    from bdagent.lanes import RUN_PREFIX, lane_of

    assert RUN_PREFIX == "gtm-"
    assert lane_of("gtm-buyers") == "buyers" and lane_of("curiosity-partners") == "partners"
    assert lane_of("curiosity-investors-v1-superseded") is None and lane_of("Repair") is None


def test_prompts_name_whichever_client_is_configured():
    from bdagent.accounts.draft import speaks_as_staff, system_prompt
    from bdagent.accounts.sequence import system_prompt as seq_prompt
    from bdagent.replies import answer_prompt

    for text in (system_prompt("Rishika", "Acme Cloud", "Acme"), seq_prompt("Rishika", "Acme Cloud", "Acme"),
                 answer_prompt("Rishika", "Acme Cloud", "Acme")):
        assert "Acme Cloud" in text and "Curiosity" not in text
    assert speaks_as_staff("I work at Acme and we can help", "Acme")
    assert not speaks_as_staff("Acme Cloud offers capacity", "Acme")


def test_no_client_name_in_the_product_surface():
    for path in ("bdagent/web/static/index.html", "bdagent/web/static/app.js", "README.md", "pyproject.toml",
                 "bdagent/cli.py", "bdagent/sheet.py", "bdagent/web/app.py"):
        text = (ROOT / path).read_text(encoding="utf-8")
        assert "curiosity" not in text.lower(), path
    assert "GTM System" in (ROOT / "bdagent/web/static/index.html").read_text(encoding="utf-8")
