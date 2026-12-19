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


def test_login_without_usage_reads_zero_while_login_is_live():
    payload = {"reports": [], "accountsWithoutUsage": [{"provider": "google-ai-ultra", "type": "oauth"}]}
    account = glideslope.normalize_google(payload, NOW)
    (limit,) = account["limits"]
    assert limit["used_percent"] == 0.0
    assert limit["window_minutes"] == glideslope.GOOGLE_ALLOWANCE_MINUTES


def _store(path, disabled_cause):
    import sqlite3
    with sqlite3.connect(path) as con:
        con.execute("CREATE TABLE auth_credentials (provider TEXT, disabled_cause TEXT, data TEXT,"
                    " identity_key TEXT, salt TEXT, updated_at INTEGER)")
        con.execute("INSERT INTO auth_credentials VALUES ('google-ai-ultra', ?, '{}', NULL, NULL, 1)",
                    (disabled_cause,))
    return path


def test_login_liveness_reads_status_only(tmp_path):
    assert glideslope.google_login_live(_store(tmp_path / "live.db", None)) is True
    assert glideslope.google_login_live(_store(tmp_path / "dead.db", "refresh failed")) is False
    assert glideslope.google_login_live(tmp_path / "absent.db") is False


def test_empty_read_without_live_login_is_unread_and_warns():
    payload = {"reports": [], "accountsWithoutUsage": [{"provider": "google-ai-ultra", "type": "oauth"}]}
    accounts = glideslope.google_accounts(glideslope.normalize_google(payload, NOW))
    warnings: list[str] = []
    glideslope.google_unread_without_login(accounts, False, warnings)
    assert accounts[0]["limits"][0]["used_percent"] is None
    assert warnings and "sign in again" in warnings[0]


def test_real_reading_is_kept_whatever_the_login_says():
    payload = _payload(_limit(0.14, resets_at=1799625600000))
    accounts = glideslope.google_accounts(glideslope.normalize_google(payload, NOW))
    warnings: list[str] = []
    glideslope.google_unread_without_login(accounts, False, warnings)
    assert accounts[0]["limits"][0]["used_percent"] == 14.0
    assert warnings == []


def test_google_session_roots_add_configured_dirs(tmp_path, monkeypatch):
    import spend_collect
    monkeypatch.setitem(glideslope.CONFIG, "google", {"session_dirs": [str(tmp_path / "work")]})
    roots = spend_collect.google_session_roots(tmp_path)
    assert roots == [tmp_path / ".omp" / "agent" / "sessions", tmp_path / "work"]
