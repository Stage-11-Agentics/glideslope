"""Elapsed quota proof: boundary attribution, resets, corrections and missing reads."""

import datetime as dt
import sqlite3
from zoneinfo import ZoneInfo

import pytest

from chrono import build_chrono

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 11, 2, 20, tzinfo=UTC)
ACCOUNT = {"provider": "Claude", "account": "private-alias", "display": "Alpha",
           "limits": [{"meter_id": "weekly_all", "label": "Weekly · all models",
                       "used_percent": 99}]}


def iso(at):
    return at.isoformat().replace("+00:00", "Z")


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "samples #1.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE samples (provider TEXT, account TEXT, display TEXT, meter TEXT,"
                " used_percent REAL, window_minutes INTEGER, resets_at TEXT, observed_at TEXT, plan TEXT)")
    con.commit()
    con.close()
    return path


def add(database, minutes_ago, used, *, reset=None, plan="Max", stamp=None):
    reset = reset or NOW + dt.timedelta(days=2)
    stamp = stamp or NOW - dt.timedelta(minutes=minutes_ago)
    with sqlite3.connect(database) as con:
        con.execute("INSERT INTO samples VALUES (?,?,?,?,?,?,?,?,?)",
                    ("Claude", "private-alias", "Alpha", "weekly_all", used, 10080,
                     iso(reset), iso(stamp), plan))


def result(database, period="h1", **kwargs):
    return build_chrono([ACCOUNT], database, kwargs.get("now", NOW),
                        kwargs.get("timezone", ZoneInfo("America/Los_Angeles")))["periods"][period]


def row(database, **kwargs):
    return result(database, **kwargs)["rows"][0]


def test_only_in_period_baseline_never_attributes_earlier_work(database):
    add(database, 61, 10)
    add(database, 59, 30)
    add(database, 0, 35)
    data = row(database)
    assert data["increase_pp"] == 5
    assert data["partial"]
    assert data["first_at"] == iso(NOW - dt.timedelta(minutes=59))
    assert data["points"][0][1] == 0
    assert "private-alias" not in str(data)


def test_observed_whole_interval_and_constant_zero_are_real_readings(database):
    for minutes in (60, 30, 0):
        add(database, minutes, 0)
    data = row(database)
    assert data["increase_pp"] == 0
    assert data["partial"] is False
    assert data["note"] == "Observed gauge increases"


def test_corrections_and_rolling_sags_do_not_double_count_rebounds(database):
    for minutes, used in [(60, 40), (50, 50), (40, 45), (30, 49), (20, 52), (0, 55)]:
        add(database, minutes, used)
    data = row(database)
    assert data["increase_pp"] == 15
    assert data["partial"]
    assert "Gauge fell" in data["note"]


def test_large_drop_with_same_clock_is_not_assumed_to_be_a_reset(database):
    for minutes, used in [(60, 60), (45, 80), (30, 2), (0, 10)]:
        add(database, minutes, used)
    data = row(database)
    assert data["increase_pp"] == 20
    assert data["points"][-1][1] == 20
    assert data["partial"]


def test_scheduled_rollover_counts_only_observed_post_roll_growth(database):
    reset = NOW - dt.timedelta(minutes=30)
    add(database, 60, 80, reset=reset)
    add(database, 40, 90, reset=reset)
    add(database, 20, 8, reset=reset + dt.timedelta(days=7))
    add(database, 0, 12, reset=reset + dt.timedelta(days=7))
    data = row(database)
    assert data["increase_pp"] == 14  # Not 22: the initial 8 is not attributed.
    assert "Reset boundary not measured" in data["note"]


def test_reset_jitter_does_not_drop_real_increases(database):
    reset = NOW + dt.timedelta(days=2)
    add(database, 60, 10, reset=reset)
    add(database, 30, 20, reset=reset + dt.timedelta(seconds=2))
    add(database, 0, 30, reset=reset - dt.timedelta(seconds=2))
    assert row(database)["increase_pp"] == 20


def test_plan_change_makes_percentages_incomparable(database):
    add(database, 60, 20, plan="Pro")
    add(database, 30, 2, plan="Max")
    add(database, 0, 10, plan="Max")
    data = row(database)
    assert data["increase_pp"] is None
    assert "not comparable" in data["note"]


def test_missing_single_and_future_observations_are_not_zero(database):
    assert row(database)["increase_pp"] is None
    add(database, 30, 10)
    add(database, -1, 90)
    data = row(database)
    assert data["increase_pp"] is None
    assert data["note"].startswith("One observation")
    # Account's current 99% is metadata, not a trusted historical observation.
    assert data["points"] == []


def test_quarantine_excludes_bad_read_and_store_is_unchanged(database):
    add(database, 60, 10)
    add(database, 30, 90)
    add(database, 0, 20)
    with sqlite3.connect(database) as con:
        con.execute("CREATE TABLE quarantine (provider TEXT, account TEXT, observed_at TEXT)")
        con.execute("INSERT INTO quarantine VALUES (?,?,?)",
                    ("Claude", "private-alias", iso(NOW - dt.timedelta(minutes=30))))
    original = database.read_bytes()
    data = row(database)
    assert data["increase_pp"] == 10
    assert database.read_bytes() == original


def test_missing_store_is_not_created_and_retains_current_account(tmp_path):
    path = tmp_path / "missing.db"
    data = row(path)
    assert data["display"] == "Alpha"
    assert data["increase_pp"] is None
    assert data["note"] == "Sample history unavailable"
    assert not path.exists()


@pytest.mark.parametrize("now,expected", [
    # Before 6 a.m. the most recent local morning is yesterday, across fall DST.
    (dt.datetime(2026, 11, 1, 13, tzinfo=UTC), "2026-10-31T13:00:00Z"),
    (dt.datetime(2026, 11, 1, 14, tzinfo=UTC), "2026-11-01T14:00:00Z"),
    # Same convention across the spring-forward day.
    (dt.datetime(2026, 3, 8, 12, tzinfo=UTC), "2026-03-07T14:00:00Z"),
    (dt.datetime(2026, 3, 8, 13, tzinfo=UTC), "2026-03-08T13:00:00Z"),
])
def test_since_six_uses_local_calendar_not_fixed_24_hour_subtraction(database, now, expected):
    data = build_chrono([], database, now, ZoneInfo("America/Los_Angeles"))
    assert data["periods"]["since6"]["start"] == expected
    for key, hours in [("h1", 1), ("h6", 6), ("d1", 24), ("d7", 168)]:
        assert data["periods"][key]["start"] == iso(now - dt.timedelta(hours=hours))


def test_nan_and_invalid_or_naive_timestamps_are_ignored(database):
    add(database, 60, 10)
    add(database, 30, float("inf"))
    add(database, 0, 20)
    with sqlite3.connect(database) as con:
        con.execute("INSERT INTO samples VALUES (?,?,?,?,?,?,?,?,?)",
                    ("Claude", "private-alias", "Alpha", "weekly_all", 99, 10080,
                     None, "2026-11-02T19:59:00", "Max"))
    assert row(database)["increase_pp"] == 10


def test_naive_now_is_rejected(database):
    with pytest.raises(ValueError, match="aware"):
        build_chrono([], database, NOW.replace(tzinfo=None), UTC)


def test_normalized_meter_groups_preserve_provider_meter_identity(database):
    accounts = [{"provider": "Codex", "account": "codex", "display": "Codex", "limits": [
        {"meter_id": "codex", "window_minutes": 10080},
        {"meter_id": "burst", "window_minutes": 300},
        {"meter_id": "weekly_fable", "window_minutes": 10080},
    ]}]
    rows = build_chrono(accounts, database, NOW, UTC)["periods"]["h1"]["rows"]
    assert [(r["meter"], r["meter_group"]) for r in rows] == [
        ("codex", "weekly_all"), ("burst", "session"), ("weekly_fable", "weekly_fable")]


def test_historical_alias_collision_is_suppressed_without_identity_merge(database):
    add(database, 60, 10)
    add(database, 0, 40)
    with sqlite3.connect(database) as con:
        con.execute("UPDATE samples SET account='ant-echo', display='Echo'")
        # Distinct historic display remains, even when no longer in roster.
        con.execute("INSERT INTO samples SELECT provider, 'retired', 'Retired', meter,"
                    " used_percent, window_minutes, resets_at, observed_at, plan FROM samples")
    accounts = [{"provider": "Claude", "account": "echo", "display": "Echo", "limits": [
        {"meter_id": "weekly_all", "window_minutes": 10080}]}]
    rows = build_chrono(accounts, database, NOW, UTC)["periods"]["h1"]["rows"]
    assert [r["display"] for r in rows] == ["Echo", "Retired"]
    assert rows[0]["increase_pp"] is None  # Old alias observations were not merged.
    assert rows[1]["increase_pp"] == 30
    assert rows[1]["meter_group"] == "weekly_all"


@pytest.mark.parametrize("conflicting", [(20, 80), (80, 20)])
def test_conflicting_timestamp_is_only_a_future_baseline(database, conflicting):
    add(database, 60, 10)
    for value in conflicting:
        add(database, 30, value)
    add(database, 0, 85)
    data = row(database)
    assert data["increase_pp"] == 5  # Do not charge the ambiguous rise to 80.
    assert data["points"][1][1] == 0
    assert "Conflicting observations" in data["note"]
    assert data["partial"]


def test_equal_duplicate_observations_do_not_suppress_proven_growth(database):
    add(database, 60, 10)
    add(database, 30, 20)
    add(database, 30, 20)
    add(database, 0, 25)
    data = row(database)
    assert data["increase_pp"] == 15
    assert "Conflicting" not in data["note"]


@pytest.mark.parametrize("reverse", [False, True])
def test_conflicting_reset_cannot_prove_a_rollover_at_next_observation(database, reverse):
    future = NOW + dt.timedelta(days=3)
    ambiguous = [NOW - dt.timedelta(minutes=20), future]
    if reverse:
        ambiguous.reverse()
    add(database, 60, 90, reset=future)
    for reset in ambiguous:
        add(database, 30, 80, reset=reset)
    add(database, 15, 10, reset=future)
    add(database, 0, 20, reset=future)
    data = row(database)
    assert data["increase_pp"] == 0
    assert all(point[1] == 0 for point in data["points"])
    assert "Conflicting observations" in data["note"]
