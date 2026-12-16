import pytest

from bdagent.lanes import load_allowed_facts, load_lane


def test_each_lane_loads_and_weights_sum_to_one():
    for name in ("buyers", "investors", "partners"):
        lane = load_lane(name)
        assert lane.name == name
        assert abs(sum(lane.weights.values()) - 1.0) < 1e-9
        assert set(lane.weights) == set(lane.components)


def test_buyers_and_investors_search_the_us_partners_india():
    assert load_lane("buyers").gl == "us" and load_lane("investors").gl == "us"
    assert load_lane("partners").gl == "in"


def test_bad_profile_names_its_file(tmp_path):
    (tmp_path / "curiosity-buyers.yaml").write_text("name: buyers\nweights: {a: 2}\n")
    with pytest.raises(ValueError, match="curiosity-buyers.yaml"):
        load_lane("buyers", str(tmp_path))


def test_allowed_facts_include_the_first_phase():
    assert any("2,304" in f and "Q1 2027" in f for f in load_allowed_facts())


def test_buyer_roles_start_with_the_economic_buyer():
    assert list(load_lane("buyers").roles)[:3] == ["economic", "technical", "finance"]
