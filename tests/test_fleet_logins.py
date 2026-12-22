"""Logins no beacon reports: a machine that runs on a token, the operator's phone, a machine gone quiet."""
import datetime as dt
import json
import subprocess
from unittest import mock

import pytest

import glideslope

NOW = dt.datetime(2026, 12, 21, 12, 0, tzinfo=dt.timezone.utc)
ROSTER = {"work": {"email": "a@example.com", "org_uuid": "org-a"},
          "personal": {"email": "b@example.com", "org_uuid": "org-b"}}
BOX = {"name": "box", "host": "box", "token_env": "/run/user/1000/agents/claude.env"}


def accounts():
    return [{"provider": "Claude", "display": name, "login": login, "email": login.split("#")[0],
             "active": False, "limits": [{"meter_id": "weekly_all", "label": "Weekly", "used_percent": 40.0,
                                          "window_minutes": 10_080, "resets_at": NOW - dt.timedelta(hours=1)}]}
            for name, login in (("Alpha", "a@example.com#org-a"), ("Bravo", "b@example.com#org-b"))]


def token_box(fingerprint="0123456789", **extra):
    return {"name": "box", "host": "box", "token_fp": fingerprint, "token_orgs": {}, "login_email": None,
            "login_emails": [], "snapshot": {}, "holds": {}, "observed_at": NOW, "age_seconds": 0.0, **extra}


def test_a_token_machine_is_logged_in_to_the_account_its_token_bills():
    rows, box, warnings = accounts(), token_box(), []
    glideslope.resolve_token_logins(rows, [box], warnings, {"0123456789": "org-b"})
    glideslope.reconcile_satellite_logins(rows, [], [box])
    assert [a["logins"] for a in rows] == [[], ["box"]] and warnings == []
    glideslope.roll_forward_windows(rows, NOW)
    # it can spend Bravo, so Bravo's rolled week is unread; Alpha's is presumed
    assert [a["limits"][0]["used_percent"] for a in rows] == [0.0, None]


def test_an_unnamed_token_says_so_and_claims_no_account():
    rows, box, warnings = accounts(), token_box(), []
    glideslope.resolve_token_logins(rows, [box], warnings, {})
    glideslope.reconcile_satellite_logins(rows, [], [box])
    assert [a["logins"] for a in rows] == [[], []]
    assert "0123456789" in warnings[0] and "claude-account whose" in warnings[0]


def test_two_accounts_in_the_tokens_organization_are_both_held():
    rows, box, warnings = accounts(), token_box(), []
    rows[0]["login"] = "a@example.com#org-b"
    glideslope.resolve_token_logins(rows, [box], warnings, {"0123456789": "org-b"})
    glideslope.reconcile_satellite_logins(rows, [], [box])
    assert [(a["logins"], a["held_on"]) for a in rows] == [([], ["box"])] * 2 and warnings
    glideslope.roll_forward_windows(rows, NOW)
    assert [a["limits"][0]["used_percent"] for a in rows] == [None, None]


def test_a_last_word_never_revives_a_dormant_account_or_marks_a_shared_one():
    rows = accounts()
    rows[0].update(account="work", logins=["quiet"], login_notes={"quiet": "last seen 9d 0h ago"})
    warnings = []
    glideslope.reconcile_dormant(rows[:1], {"work": {"email": "a@example.com", "dormant": True}}, warnings)
    assert rows[0]["dormant"] and warnings == []
    codex = [{"provider": "Codex", "display": "Codex", "active": True}]
    quiet = {"name": "quiet", "stale": True, "holds": {"Codex": "other@example.com"}}
    glideslope.reconcile_shared_logins(codex, "Codex", "mine@example.com", [quiet], warnings)
    assert codex[0]["logins"] == [glideslope.LOCAL_SATELLITE] and warnings == []


def test_another_satellites_beacon_can_name_the_token(tmp_path):
    keeper = {"name": "studio", "token_orgs": {"0123456789": "org-a"}}
    known = glideslope.token_orgs([keeper, token_box()], tmp_path / "absent.json")
    assert known == {"0123456789": "org-a"}


@pytest.mark.parametrize("path", ["/tmp/x; rm -rf ~", "$(id)", "relative.env", "/tmp/a b", "/tmp/`id`", ""])
def test_a_token_path_that_is_not_a_plain_path_never_reaches_a_shell(path):
    with mock.patch.object(glideslope.subprocess, "run") as run, pytest.raises(glideslope.PositionError):
        glideslope.query_token_satellite("box", path)
    run.assert_not_called()


def test_the_remote_line_prints_a_fingerprint_and_never_the_token(tmp_path):
    """The real shell line, run by a local sh in place of ssh."""
    import hashlib
    token = "test-token-value"
    env = tmp_path / "claude.env"
    env.write_text(f"OTHER=1\nCLAUDE_CODE_OAUTH_TOKEN={token}\n")
    real = subprocess.run

    def local(argv, **kwargs):
        assert token not in " ".join(argv)
        return real(["/bin/sh", "-c", argv[-1]], **kwargs)

    with mock.patch.object(glideslope.subprocess, "run", side_effect=local):
        beacon = glideslope.query_token_satellite("box", str(env))
        assert beacon["token_fp"] == hashlib.sha256(token.encode()).hexdigest()[:10]
        assert token not in json.dumps(beacon)
        # an env file loads top to bottom: the last line wins, quotes and CRLF aside
        env.write_bytes(f"CLAUDE_CODE_OAUTH_TOKEN=old\nCLAUDE_CODE_OAUTH_TOKEN='{token}' \r\n".encode())
        assert glideslope.query_token_satellite("box", str(env))["token_fp"] == beacon["token_fp"]
        env.write_text("OTHER=1\n")
        with pytest.raises(glideslope.PositionError, match="no Claude token"):
            glideslope.query_token_satellite("box", str(env))


def test_an_unreachable_machine_keeps_its_last_login_and_loses_its_numbers():
    """Dropping it let the account it was on be presumed unspent, after an hour or after a week."""
    with mock.patch.object(glideslope, "query_satellite", side_effect=glideslope.PositionError("down")):
        glideslope.cache_provider_read("satellite-away", {"login_id": "b@example.com#org-b"}, NOW - dt.timedelta(days=30))
        assert glideslope.read_satellites(NOW, [], satellites=({"name": "away", "host": "away"},))[0]["stale"]
    beacon = {"observed_at": glideslope.iso_utc(NOW - dt.timedelta(hours=5)), "login_id": "b@example.com#org-b",
              "login_ids": ["b@example.com#org-b"], "snapshot": {"home": {
                  "email": "b@example.com", "org_uuid": "org-b", "active": True,
                  "limits": [{"label": "weekly (all models)", "percent": 9.0}]}}}
    warnings = []
    with mock.patch.object(glideslope, "query_satellite", side_effect=glideslope.PositionError("down")):
        glideslope.cache_provider_read("satellite-quiet", beacon, NOW - dt.timedelta(hours=5))
        [quiet] = glideslope.read_satellites(NOW, warnings, satellites=({"name": "quiet", "host": "quiet"},))
    assert quiet["stale"] and any("last beacon" in w for w in warnings)
    snapshot = {"personal": {"email": "b@example.com", "org_uuid": "org-b", "stale": True,
                             "limits": [{"label": "weekly (all models)", "percent": 40.0}]}}
    glideslope.merge_satellite_claude(snapshot, [quiet], NOW)
    assert snapshot["personal"]["limits"][0]["percent"] == 40.0
    rows = glideslope.reconcile_satellite_logins(accounts(), [], [quiet])
    assert rows[1]["logins"] == ["quiet"]
    assert "quiet: Claude · Bravo (last seen 5h 0m ago)" in glideslope.render_login_banner(rows)
    glideslope.roll_forward_windows(rows, NOW)
    assert rows[1]["limits"][0]["used_percent"] is None


def test_the_phone_is_declared_dated_and_forgotten(tmp_path):
    path = tmp_path / "mobile.json"
    with mock.patch.dict(glideslope.CLAUDE_CALL_SIGNS, {"work": "Alpha", "personal": "Bravo"}):
        assert glideslope.declare_mobile("bravo", NOW, ROSTER, path) == "mobile: Bravo"
        with pytest.raises(glideslope.PositionError, match="Alpha, Bravo"):
            glideslope.declare_mobile("zulu", NOW, ROSTER, path)
    assert path.stat().st_mode & 0o777 == 0o600
    phone = glideslope.read_mobile(NOW + dt.timedelta(days=2), path)
    rows = glideslope.reconcile_satellite_logins(accounts(), ["a@example.com#org-a"], [phone], "a@example.com#org-a")
    assert [a["logins"] for a in rows] == [[glideslope.LOCAL_SATELLITE], ["Mobile"]]
    assert "Mobile: Claude · Bravo (declared)" in glideslope.render_login_banner(rows)
    glideslope.declare_mobile("none", NOW, ROSTER, path)
    assert glideslope.read_mobile(NOW, path) is None


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"login": 3, "declared_at": "x"}', '{"login": "a@example.com"}'])
def test_a_bad_phone_record_is_no_phone(tmp_path, text):
    path = tmp_path / "mobile.json"
    path.write_text(text)
    assert glideslope.read_mobile(NOW, path) is None
