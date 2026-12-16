from datetime import date

import pytest

from bdagent.dates import freshness, parse_date

TODAY = date(2026, 12, 16)


@pytest.mark.parametrize("raw,want", [("3 days ago", date(2026, 12, 13)), ("Mar 5, 2026", date(2026, 3, 5)),
    ("2026-03-05", date(2026, 3, 5)), ("1 month ago", date(2026, 11, 16)), ("", None), (None, None),
    ("sometime", None), ("Dec 20, 2026", None),  # a future date is not trusted
    ("5 Mar 2026", date(2026, 3, 5)), ("March 5, 2026", date(2026, 3, 5)), ("2 weeks ago", date(2026, 12, 2)),
    ("1 year ago", date(2025, 12, 16)), ("5 hours ago", TODAY), ("Feb 30, 2026", None)])
def test_parse_date(raw, want):
    assert parse_date(raw, TODAY) == want


def test_freshness_steps():
    assert freshness(date(2026, 1, 1), TODAY) == 1.0
    assert freshness(date(2025, 6, 1), TODAY) == 0.5
    assert freshness(date(2024, 6, 1), TODAY) == 0.0
    assert freshness(None, TODAY) == 0.5
