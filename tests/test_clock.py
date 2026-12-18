from datetime import UTC, datetime

import pytest

from pr_behavior_diff.clock import DEFAULT_START, VirtualClock, parse_start


def test_starts_at_the_given_time():
    clock = VirtualClock("2026-03-04T05:06:07Z")
    assert clock.stamp() == "2026-03-04T05:06:07.000Z"


def test_default_start_is_fixed():
    assert VirtualClock().stamp() == "2026-01-01T00:00:00.000Z"
    assert DEFAULT_START == "2026-01-01T00:00:00Z"


def test_advance_uses_default_step():
    clock = VirtualClock(default_step=2.0)
    clock.advance()
    assert clock.stamp() == "2026-01-01T00:00:02.000Z"


def test_advance_with_explicit_seconds():
    clock = VirtualClock()
    clock.advance(90)
    assert clock.stamp() == "2026-01-01T00:01:30.000Z"


def test_advance_by_zero_keeps_time():
    clock = VirtualClock()
    clock.advance(0)
    assert clock.stamp() == "2026-01-01T00:00:00.000Z"


def test_fractions_show_as_milliseconds():
    clock = VirtualClock()
    clock.advance(0.25)
    assert clock.stamp() == "2026-01-01T00:00:00.250Z"


def test_negative_step_is_rejected():
    clock = VirtualClock()
    with pytest.raises(ValueError):
        clock.advance(-1)


def test_start_without_time_zone_is_rejected():
    with pytest.raises(ValueError):
        VirtualClock("2026-01-01T00:00:00")


def test_other_time_zone_is_converted_to_utc():
    clock = VirtualClock("2026-01-01T05:00:00+05:00")
    assert clock.stamp() == "2026-01-01T00:00:00.000Z"


def test_datetime_start_is_accepted():
    value = datetime(2026, 5, 6, tzinfo=UTC)
    assert parse_start(value) == value


def test_two_clocks_give_the_same_times():
    first = VirtualClock()
    second = VirtualClock()
    for step in (1, 5, 60):
        first.advance(step)
        second.advance(step)
        assert first.stamp() == second.stamp()
