"""Google AI Ultra: one window per reading, monthly labels, and spend credited to Google."""
import datetime as dt

import glideslope
import pricing
import spend

NOW = dt.datetime(2026, 12, 17, 12, tzinfo=dt.timezone.utc)


def _limit(fraction, *, duration_ms=None, resets_at=None):
    window = {}
    if duration_ms is not None:
        window["durationMs"] = duration_ms
    if resets_at is not None:
        window["resetsAt"] = resets_at
    return {"amount": {"usedFraction": fraction}, "window": window}


def _payload(*limits):
    return {"reports": [{"provider": "google-ai-ultra", "limits": list(limits)}]}


def test_binding_row_supplies_percent_reset_and_window_together():
    month = 30 * 24 * 3_600_000
    day = 24 * 3_600_000
    account = glideslope.normalize_google(_payload(
        _limit(0.4, duration_ms=month),
        _limit(0.1, duration_ms=day, resets_at="2026-12-18T00:00:00Z"),
    ), NOW)
    (limit,) = account["limits"]
    assert limit["used_percent"] == 40.0
    assert limit["window_minutes"] == 43_200
    assert limit["resets_at"] is None


def test_monthly_allowance_is_not_called_weekly():
    account = glideslope.normalize_google(_payload(_limit(0.25)), NOW)
    (limit,) = account["limits"]
    assert limit["window_minutes"] == glideslope.GOOGLE_ALLOWANCE_MINUTES
    assert limit["label"] == "30-day · all models"


def test_google_requests_are_credited_to_google(tmp_path, monkeypatch):
    monkeypatch.setattr(glideslope, "LOCAL_TZ", dt.timezone.utc)
    monkeypatch.setattr(spend, "_fast_mode_armed", lambda: {})
    monkeypatch.setattr(spend, "_org_names", lambda: {})
    monkeypatch.setattr(pricing, "prices_age_h", lambda: 1)
    now_ms = int(NOW.timestamp() * 1000)
    records = [{"tool": "google", "model": "gemini-4-carbon", "ts": now_ms - 60_000, "key": "g1",
                "in": 1_000_000, "out": 0, "cr": 0, "cw5": 0, "cw1": 0}]
    data = spend.build({"records": records}, now=NOW, db=tmp_path / "absent.db",
                       pricer=pricing.Pricer(lite={}))
    google = next(a for a in data["accounts"] if a["name"] == "Google")
    assert google["provider"] == "Google"
    assert google["all"]["requests"] == 1
    assert google["models"]["gemini"]["requests"] == 1
    assert data["providers"]["Google"]["all"]["requests"] == 1
    assert data["totals"]["all"]["usd"] == 4.0
