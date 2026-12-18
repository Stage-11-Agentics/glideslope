"""Elapsed-time quota observations, independent of each quota's pacing clock.

Gauges are not request counters. These totals count only new high-water marks
between observations inside the selected interval. A fall does not manufacture
a reset or let a rebound count twice. A confirmed clock rollover starts another
baseline, without charging its first reading: burn before that reading and after
the old window's last reading is unknown. Rolling replenishment can hide usage,
so even complete observations describe observed increases, never exact work.

This module reads only the append-only sample store, through its quarantine
view. Current account metadata supplies names and missing rows, never readings.
"""

from __future__ import annotations

import datetime as dt
import math
import sqlite3
from pathlib import Path
from typing import Any

from quarantine import hide_quarantined

UTC = dt.timezone.utc
CLOCK_SLACK = dt.timedelta(minutes=5)
GAP = dt.timedelta(minutes=30)


def _time(value: Any) -> dt.datetime | None:
    try:
        parsed = value if isinstance(value, dt.datetime) else dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(UTC) if parsed.tzinfo is not None else None
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None


def _iso(value: dt.datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _ms(value: dt.datetime) -> int:
    return round(value.timestamp() * 1000)


def _meter_group(meter: str, minutes: Any) -> str:
    """Shared chart category; the original meter identity stays separate."""
    if meter == "weekly_fable":
        return meter
    if minutes == 300:
        return "session"
    if minutes == 10080:
        return "weekly_all"
    return meter


def _periods(now: dt.datetime, timezone: dt.tzinfo) -> dict:
    local = now.astimezone(timezone)
    day = local.date() if local.hour >= 6 else local.date() - dt.timedelta(days=1)
    morning = dt.datetime.combine(day, dt.time(6), tzinfo=timezone).astimezone(UTC)
    return {
        "h1": ("1 hour", now - dt.timedelta(hours=1)),
        "h6": ("6 hours", now - dt.timedelta(hours=6)),
        "since6": ("Since 6 a.m.", morning),
        "d1": ("24 hours", now - dt.timedelta(hours=24)),
        "d7": ("7 days", now - dt.timedelta(days=7)),
    }


def _read(db_path: Path, start: dt.datetime, now: dt.datetime) -> tuple[dict, str | None]:
    grouped: dict[tuple, list[dict]] = {}
    try:
        # as_uri escapes characters in paths before SQLite interprets its query.
        con = hide_quarantined(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5))
        try:
            columns = {row[1] for row in con.execute("PRAGMA table_info(samples)")}
            plan = "plan" if "plan" in columns else "NULL"
            rows = con.execute(
                "SELECT provider, account, display, meter, used_percent, window_minutes,"
                f" resets_at, observed_at, {plan} FROM samples"
                " WHERE used_percent IS NOT NULL AND meter NOT IN ('spend', 'extra_usage')"
                " AND julianday(observed_at) BETWEEN julianday(?) AND julianday(?)",
                (_iso(start), _iso(now)),
            )
            for provider, account, display, meter, used, minutes, reset, observed, tier in rows:
                at = _time(observed)
                if at is None or not start <= at <= now:
                    continue
                try:
                    used = float(used)
                except (ValueError, TypeError):
                    continue
                if not math.isfinite(used) or not 0 <= used <= 100:
                    continue
                grouped.setdefault((provider, account, meter), []).append({
                    "at": at, "used": used, "reset": _time(reset),
                    "minutes": minutes, "plan": tier, "display": display,
                })
        finally:
            con.close()
    except (OSError, sqlite3.Error):
        return {}, "Sample history unavailable"
    for key, points in grouped.items():
        # Conflicting spellings of one timestamp prove neither reading. Keep
        # the maximum only as a subsequent baseline, never as incoming growth.
        unique: dict[dt.datetime, dict] = {}
        for point in points:
            prior = unique.get(point["at"])
            if prior is None:
                unique[point["at"]] = point
            else:
                conflict = prior.get("conflict", False) or any(
                    prior[field] != point[field] for field in ("used", "reset", "minutes", "plan"))
                chosen = point if point["used"] > prior["used"] else prior
                chosen["conflict"] = conflict
                unique[point["at"]] = chosen
        grouped[key] = sorted(unique.values(), key=lambda p: p["at"])
    return grouped, None


def _row(meta: dict, points: list[dict], start: dt.datetime, now: dt.datetime, error: str | None) -> dict:
    base = {**meta, "points": [], "increase_pp": None, "first_at": None,
            "last_at": None, "partial": True, "note": error or "No observations in this period"}
    if not points:
        return base
    base.update(first_at=_iso(points[0]["at"]), last_at=_iso(points[-1]["at"]))
    if len(points) == 1:
        base["note"] = ("Conflicting observations at one timestamp; no measured increase yet"
                        if points[0].get("conflict") else "One observation; no measured increase yet")
        return base
    plans = {p["plan"] for p in points if p["plan"]}
    durations = {p["minutes"] for p in points if p["minutes"]}
    if len(plans) > 1 or len(durations) > 1:
        base["note"] = "Quota plan or window changed; percentages are not comparable"
        return base

    notes: list[str] = []
    if any(p.get("conflict") for p in points):
        notes.append("Conflicting observations; ambiguous growth omitted")
    if points[0]["at"] > start:
        notes.append("Starts at first observation")
    if points[-1]["at"] < now:
        notes.append("Ends at last observation")
    total = 0.0
    high = points[0]["used"]
    plot = [[_ms(points[0]["at"]), 0.0]]
    for previous, point in zip(points, points[1:]):
        if point["at"] - previous["at"] > GAP:
            notes.append("Sampling gap")
        old_reset, new_reset = previous["reset"], point["reset"]
        rolled = (not previous.get("conflict")
                  and old_reset is not None and new_reset is not None
                  and new_reset - old_reset > CLOCK_SLACK and point["at"] >= old_reset)
        if point.get("conflict"):
            high = max(high, point["used"])
        elif rolled:
            # No invented last-before-reset or first-after-reset expenditure.
            high = point["used"]
            notes.append("Reset boundary not measured")
        elif old_reset and new_reset and abs(new_reset - old_reset) > CLOCK_SLACK:
            # An early clock edit does not prove a cleared counter. Retaining
            # the high-water mark is conservative across corrections/rebounds.
            notes.append("Reset clock changed")
            high = max(high, point["used"])
        elif point["used"] < previous["used"]:
            notes.append("Gauge fell; replenishment or reset may hide usage")
        else:
            total += max(0.0, point["used"] - high)
            high = max(high, point["used"])
        plot.append([_ms(point["at"]), round(total, 6)])
    base.update(points=plot, increase_pp=round(total, 6), partial=bool(notes),
                note="; ".join(dict.fromkeys(notes)) or "Observed gauge increases")
    return base


def build_chrono(accounts: list[dict], db_path: Path, now: dt.datetime, timezone: dt.tzinfo) -> dict:
    """Build five elapsed-time snapshots without querying providers or credentials.

    ``increase_pp`` is percentage points of that row's quota, never a sum across
    rows. Null means the interval cannot establish an increase. ``partial`` and
    ``note`` expose boundary, sampling, reset and denominator limitations.
    """
    if now.tzinfo is None:
        raise ValueError("Chrono requires an aware current time")
    now = now.astimezone(UTC)
    periods = _periods(now, timezone)
    grouped, error = _read(Path(db_path), min(start for _, start in periods.values()), now)
    metadata: dict[tuple, dict] = {}
    current_names: dict[tuple, set] = {}
    for account in accounts:
        provider, alias = account.get("provider"), account.get("account")
        if not provider or not alias:
            continue
        display = account.get("display") or provider
        current_names.setdefault((provider, display), set()).add(alias)
        for limit in account.get("limits", []):
            meter = limit.get("meter_id")
            if not meter or meter in ("spend", "extra_usage"):
                continue
            metadata[(provider, alias, meter)] = {
                "display": display, "provider": provider,
                "meter": meter, "label": limit.get("label") or meter.replace("_", " "),
                "meter_group": _meter_group(meter, limit.get("window_minutes")),
            }
    # Current roster order remains first. Historical names are stable, and an
    # old alias cannot introduce a second row under a current display name.
    # This is suppression, not identity merging: its samples stay separate.
    historical = sorted(grouped.items(), key=lambda item: (
        item[0][0], item[1][-1]["display"], item[0][2], item[0][1]))
    for (provider, alias, meter), points in historical:
        aliases = current_names.get((provider, points[-1]["display"]))
        if aliases is not None and alias not in aliases:
            continue
        metadata.setdefault((provider, alias, meter), {
            "display": points[-1]["display"], "provider": provider, "meter": meter,
            "label": meter.replace("_", " "),
            "meter_group": _meter_group(meter, points[-1]["minutes"]),
        })
    return {
        "generated_at": _iso(now),
        "periods": {
            name: {"start": _iso(start), "end": _iso(now), "label": label,
                   "rows": [_row(meta, [p for p in grouped.get(key, []) if p["at"] >= start],
                                 start, now, error) for key, meta in metadata.items()]}
            for name, (label, start) in periods.items()
        },
    }
