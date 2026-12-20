"""The New search form: its choices become a lane profile, saved with the run so a resume uses the same one."""
import json

import pytest

from bdagent.lanes import load_lane
from bdagent.search_form import (SearchForm, build_lane, estimate_searches, form_options, lane_for_run,
                                 parse_known, save_search)


def form(**kw):
    data = {"lane": "buyers", "region": "United States", "account_types": ["neocloud", "ai lab"],
            "signals": ["funding", "gpu_hiring"], "roles": ["economic", "technical"], "target": 10}
    data.update(kw)
    return SearchForm(**data)


def test_options_and_defaults_come_from_the_lane_profile():
    o = form_options("investors")
    lane = load_lane("investors")
    assert o["account_types"] == list(lane.fit_tiers) and o["signals"] == list(lane.signal_queries)
    assert o["roles"] == list(lane.roles) and o["regions"] == ["United States", "India"]
    assert o["targets"] == [5, 10, 15, 25] and o["region"] == lane.region


def test_form_narrows_the_profile():
    lane = build_lane(form(extra_words="robotics"))
    assert set(lane.fit_tiers) == {"neocloud", "ai lab"}
    assert set(lane.signal_queries) == {"funding", "gpu_hiring"}
    assert all(q.endswith(" robotics") for qs in lane.signal_queries.values() for q in qs)
    assert "robotics" in lane.lane_words
    assert list(lane.roles) == ["economic", "technical"] and set(lane.angle) == {"economic", "technical"}
    assert lane.components["demand"].signals == ["funding", "gpu_hiring"]
    assert lane.name == "buyers" and lane.region == "United States" and lane.gl == "us"


def test_india_sets_the_search_country():
    lane = build_lane(form(region="India"))
    assert lane.region == "India" and lane.gl == "in"


@pytest.mark.parametrize("bad", [{"account_types": []}, {"signals": []}, {"roles": []},
                                 {"account_types": ["bakery"]}, {"signals": ["weather"]}, {"roles": ["intern"]},
                                 {"target": 7}, {"region": "Mars"}, {"lane": "friends"}])
def test_bad_choices_are_refused_with_a_reason(bad):
    with pytest.raises(ValueError):
        build_lane(form(**bad))


def test_known_companies_are_parsed_and_bad_lines_named():
    seeds, bad = parse_known("Gimlet Labs, gimletlabs.ai\n\nLambda,https://lambda.ai/\nno domain here\n")
    assert seeds == [("Gimlet Labs", "gimletlabs.ai"), ("Lambda", "lambda.ai")]
    assert bad == ["line 4: write it as 'name, domain'"]


def test_estimate_grows_with_target_and_signals():
    small = estimate_searches(build_lane(form(target=5)), 5)
    big = estimate_searches(build_lane(form(target=25, signals=["funding", "gpu_hiring", "fleet"])), 25)
    assert 0 < small < big


def test_saved_search_is_what_a_resume_loads(tmp_path):
    from bdagent.db import Store

    st = Store(str(tmp_path / "t.db"))
    run = st.create_run("gtm-buyers", "India")
    f = form(region="India", name="Indian AI labs", job="j1")
    save_search(run, st, f, build_lane(f), tmp_path / "out")
    saved = st.get_run(run.id).counters["search"]
    assert saved["name"] == "Indian AI labs" and saved["job"] == "j1"
    lane = lane_for_run(st.get_run(run.id), tmp_path / "out")
    assert lane.gl == "in" and set(lane.fit_tiers) == {"neocloud", "ai lab"}
    plain = st.create_run("gtm-partners", "US")
    assert lane_for_run(plain, tmp_path / "out") is None
    assert json.loads((tmp_path / "out" / run.id / "search.json").read_text())["lane"] == "buyers"
