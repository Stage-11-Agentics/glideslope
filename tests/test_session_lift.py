import datetime as dt
import unittest
from unittest import mock

import glideslope


NOW = dt.datetime(2026, 10, 31, 1, 0, tzinfo=dt.timezone.utc)
RESET = "2026-11-03T08:00:00+00:00"


def snapshot(*, session: bool, stale: bool = False) -> dict:
    limits = [{"label": "weekly (all models)", "percent": 7, "resets_at": RESET},
              {"label": "weekly (Fable)", "percent": 8, "resets_at": RESET}]
    if session:
        limits.append({"label": "session (5h)", "percent": 1, "resets_at": "2026-10-31T06:10:00+00:00"})
    return {"delta": {"email": "d@example.com", "limits": limits, "stale": stale}}


class SessionLiftTests(unittest.TestCase):
    def setUp(self):
        # call_sign() assigns names into this module-level map; keep them out of later tests
        patcher = mock.patch.dict(glideslope.CLAUDE_CALL_SIGNS, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def lifted(self, raw: dict) -> list:
        accounts = glideslope.mark_lifted_session(glideslope.normalize_claude(raw, NOW))
        return accounts[0].get("lifted")

    def test_live_read_without_session_is_lifted(self):
        self.assertEqual(self.lifted(snapshot(session=False)), ["session"])

    def test_live_read_with_session_is_not_lifted(self):
        self.assertIsNone(self.lifted(snapshot(session=True)))

    def test_stale_read_proves_nothing(self):
        self.assertIsNone(self.lifted(snapshot(session=False, stale=True)))

    def test_read_without_weekly_proves_nothing(self):
        raw = {"delta": {"email": "d@example.com", "limits": []}}
        self.assertIsNone(self.lifted(raw))

    def test_report_names_the_lifted_account(self):
        accounts = glideslope.mark_lifted_session(
            glideslope.normalize_claude(snapshot(session=False), NOW))
        text = glideslope.render_markdown(accounts, NOW, [])
        self.assertIn("5h session not reported, read as lifted:", text)
        self.assertNotIn("5h session |", text)


if __name__ == "__main__":
    unittest.main()
