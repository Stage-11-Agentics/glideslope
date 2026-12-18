"""A slow provider is read live at most once per `fresh_seconds` (Google's `omp usage`)."""

import datetime as dt
import tempfile
import unittest
from pathlib import Path

import glideslope


class FreshCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        original = glideslope.PROVIDER_CACHE_DIR
        glideslope.PROVIDER_CACHE_DIR = Path(self.tmp.name) / "provider-cache"
        self.addCleanup(setattr, glideslope, "PROVIDER_CACHE_DIR", original)
        self.now = dt.datetime(2026, 12, 17, 12, 0, tzinfo=dt.timezone.utc)
        self.calls = 0

    def query(self):
        self.calls += 1
        return {"value": "live"}

    def read(self, fresh_seconds):
        warnings: list[str] = []
        accounts = glideslope.read_provider(
            "slow", self.query,
            lambda raw, observed_at: [{"value": raw["value"], "observed_at": observed_at}],
            lambda accounts: accounts,
            saved=None, now=self.now, warnings=warnings, fresh_seconds=fresh_seconds,
        )
        return accounts, warnings

    def test_recent_cache_is_served_without_a_live_read_and_is_not_stale(self):
        glideslope.cache_provider_read("slow", {"value": "cached"},
                                       self.now - dt.timedelta(seconds=60))
        accounts, warnings = self.read(fresh_seconds=120)
        self.assertEqual(self.calls, 0)
        self.assertEqual(accounts[0]["value"], "cached")
        self.assertNotIn("stale", accounts[0])
        self.assertEqual(warnings, [])

    def test_cache_older_than_fresh_seconds_triggers_a_live_read(self):
        glideslope.cache_provider_read("slow", {"value": "cached"},
                                       self.now - dt.timedelta(seconds=300))
        accounts, _ = self.read(fresh_seconds=120)
        self.assertEqual(self.calls, 1)
        self.assertEqual(accounts[0]["value"], "live")

    def test_without_fresh_seconds_every_call_reads_live(self):
        glideslope.cache_provider_read("slow", {"value": "cached"},
                                       self.now - dt.timedelta(seconds=5))
        self.read(fresh_seconds=0)
        self.assertEqual(self.calls, 1)


if __name__ == "__main__":
    unittest.main()
