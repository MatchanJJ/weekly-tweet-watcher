from datetime import datetime

import pytest

from src.window import (MNL, actor_bounds, format_range, is_open_week, judged_week,
                        open_weeks, week_start_of)


@pytest.mark.parametrize("now", [
    datetime(2026, 10, 19, 0, 5, tzinfo=MNL),     # scheduled run
    datetime(2026, 10, 19, 0, 0, tzinfo=MNL),     # exactly Monday midnight
    datetime(2026, 10, 25, 23, 59, tzinfo=MNL),   # delayed into Sunday night
])
def test_default_week_is_previous_mon_to_sun(now):
    start, end = judged_week(now=now)
    assert start == datetime(2026, 10, 12, tzinfo=MNL)
    assert end == datetime(2026, 10, 19, tzinfo=MNL)


def test_week_start_override():
    start, end = judged_week(week_start="2026-10-05")
    assert start == datetime(2026, 10, 5, tzinfo=MNL)
    assert (end - start).days == 7


def test_week_start_must_be_monday():
    with pytest.raises(ValueError, match="Monday"):
        judged_week(week_start="2026-10-14")


def test_actor_bounds_match_doc_example():
    start, end = judged_week(week_start="2026-10-12")
    assert actor_bounds(start, end) == ("2026-10-11T16:00:00Z", "2026-10-18T15:59:59Z")


def test_format_range():
    start, end = judged_week(week_start="2026-10-12")
    assert format_range(start, end) == "Oct 12 – Oct 18, 2026"


def test_week_start_of_boundaries():
    assert week_start_of(datetime(2026, 10, 19, 0, 0, 0, tzinfo=MNL)) == datetime(2026, 10, 19, tzinfo=MNL)
    assert week_start_of(datetime(2026, 10, 25, 23, 59, 59, tzinfo=MNL)) == datetime(2026, 10, 19, tzinfo=MNL)


def test_appeal_window():
    last = datetime(2026, 10, 19, tzinfo=MNL)
    assert is_open_week(last, datetime(2026, 10, 26, 23, 59, tzinfo=MNL))
    assert not is_open_week(last, datetime(2026, 10, 27, 0, 0, tzinfo=MNL))
    assert open_weeks(datetime(2026, 10, 26, 9, tzinfo=MNL)) == [last, datetime(2026, 10, 26, tzinfo=MNL)]
    assert open_weeks(datetime(2026, 10, 27, 9, tzinfo=MNL)) == [datetime(2026, 10, 26, tzinfo=MNL)]


def test_week_start_garbage_not_echoed():
    with pytest.raises(ValueError) as err:
        judged_week(week_start="apify_api_SECRET")
    assert "SECRET" not in str(err.value) and "2026-10-12" in str(err.value)
