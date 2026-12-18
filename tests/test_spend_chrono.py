"""Real aggregation at clock boundaries, with no provider or transcript reads."""
import datetime as dt
from zoneinfo import ZoneInfo

import pytest

import glideslope
import pricing
import spend


@pytest.mark.parametrize("local, expected", [
    ("2026-11-01T05:00:00", "2026-10-31T13:00:00+00:00"),
    ("2026-03-08T05:00:00", "2026-03-07T14:00:00+00:00"),
    ("2026-11-01T06:00:00", "2026-11-01T14:00:00+00:00"),
])
def test_six_am_uses_local_calendar_across_dst(local, expected):
    zone = ZoneInfo("America/Los_Angeles")
    now = dt.datetime.fromisoformat(local).replace(tzinfo=zone)
    cutoffs = spend.period_cutoffs(now, zone)
    assert cutoffs["since6"] == int(dt.datetime.fromisoformat(expected).timestamp() * 1000)
    assert int(now.timestamp() * 1000) - cutoffs["h6"] == 6 * 3_600_000
    assert int(now.timestamp() * 1000) - cutoffs["d1"] == 24 * 3_600_000


def test_short_horizons_count_start_exclude_end_and_future(tmp_path, monkeypatch):
    now = dt.datetime(2026, 11, 2, 12, tzinfo=dt.timezone.utc)
    monkeypatch.setattr(glideslope, "LOCAL_TZ", dt.timezone.utc)
    monkeypatch.setattr(spend, "_fast_mode_armed", lambda: {})
    monkeypatch.setattr(spend, "_org_names", lambda: {})
    monkeypatch.setattr(pricing, "prices_age_h", lambda: 1)
    now_ms = int(now.timestamp() * 1000)
    ages = [6 * 3_600_000 + 1, 6 * 3_600_000, 3_600_000 + 1, 3_600_000, 1, 0, -1]
    records = [{"tool": "claude", "model": "claude-opus-5-5", "ts": now_ms - age,
                "key": str(age), "in": 1_000_000, "out": 0, "cr": 0, "cw5": 0, "cw1": 0}
               for age in ages]
    data = spend.build({"records": records}, now=now, db=tmp_path / "absent.db",
                       pricer=pricing.Pricer(lite={}))
    assert data["totals"]["h1"]["requests"] == 2
    assert data["totals"]["h6"]["requests"] == 4
    assert data["totals"]["since6"]["requests"] == 4
    assert data["totals"]["d1"]["requests"] == data["totals"]["all"]["requests"] == 5
    assert data["totals"]["h1"]["usd"] == 8.0
    assert data["totals"]["h6"]["tokens"] == 4_000_000
    account = next(a for a in data["accounts"] if a["name"] == "unattributed")
    assert account["h6"]["requests"] == 4
    assert data["providers"]["Anthropic"]["h1"]["requests"] == 2
    assert data["horizons"]["h1"]["start"] == "2026-11-02T11:00:00+00:00"
    assert data["horizons"]["h1"]["end"] == now.isoformat()
