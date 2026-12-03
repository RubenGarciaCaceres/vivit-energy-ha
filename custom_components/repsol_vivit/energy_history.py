"""Pure parsing and cumulative statistics for dated Vivit readings.

No readings are interpolated, rescaled to daily summaries or assigned to arrival
time. Local dates are interpreted in Europe/Madrid, including 23/25-hour days.
"""
import re
from collections import defaultdict
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Europe/Madrid")


def provider_date(value):
    """Parse the provider's YYYYMMDD date, never guess a relative date."""
    if not isinstance(value, str) or not re.fullmatch(r"\d{8}", value):
        raise ValueError("Missing or invalid provider date")
    return datetime.strptime(value, "%Y%m%d").date()


def number(value, *, nonnegative=False):
    if value is None or isinstance(value, bool):
        raise ValueError("Missing numeric reading")
    try:
        result = Decimal(str(value))
    except InvalidOperation as err:
        raise ValueError("Invalid numeric reading") from err
    if not result.is_finite() or (nonnegative and result < 0):
        raise ValueError("Invalid numeric reading")
    return result


def parse_hours(day, payload):
    """Require a complete day and map repeated autumn hours in source order."""
    if not isinstance(payload, list):
        raise TypeError("Hourly response is not a list")
    start = datetime.combine(day, time(), ZONE).astimezone(UTC)
    end = datetime.combine(day + timedelta(days=1), time(), ZONE).astimezone(UTC)
    slots = defaultdict(list)
    cursor = start
    while cursor < end:
        slots[cursor.astimezone(ZONE).hour].append(cursor)
        cursor += timedelta(hours=1)
    if len(payload) != int((end - start).total_seconds() / 3600):
        raise ValueError("Incomplete hourly day (including daylight-saving hours)")
    result = {}
    used = defaultdict(int)
    for row in payload:
        if not isinstance(row, dict):
            raise TypeError("Invalid hourly reading")
        match = re.fullmatch(r"(\d{2})h-(\d{2})h", str(row.get("hour", "")))
        if not match:
            raise ValueError("Unknown hourly label")
        hour, stop = map(int, match.groups())
        position = used[hour]
        if hour not in slots or position >= len(slots[hour]):
            raise ValueError("Duplicate or nonexistent local hour")
        stamp = slots[hour][position]
        actual_stop = (stamp + timedelta(hours=1)).astimezone(ZONE).hour
        if stop not in {hour + 1, actual_stop if actual_stop else 24}:
            raise ValueError("Unknown hourly interval")
        used[hour] += 1
        result[stamp.isoformat()] = {
            "energy": str(number(row.get("consumption"), nonnegative=True)),
            "cost": str(number(row.get("amountVariable"))),
        }
    return dict(sorted(result.items()))


def cumulative_statistics(hours):
    """Rebuild stable sums from a persistent, fixed-origin series.

    Replacing a corrected hour also adjusts every subsequent sum. Repeated
    imports are idempotent; billing-period resets have no effect on this series.
    """
    if not hours:
        return [], []
    energy, cost = Decimal(0), Decimal(0)
    first = datetime.fromisoformat(min(hours))
    baseline = first - timedelta(hours=1)
    energy_stats = [{"start": baseline, "state": 0.0, "sum": 0.0}]
    cost_stats = [{"start": baseline, "state": 0.0, "sum": 0.0}]
    for stamp, reading in sorted(hours.items()):
        start = datetime.fromisoformat(stamp)
        if start.utcoffset() != timedelta(0) or start.minute or start.second or start.microsecond:
            raise ValueError("Statistics require UTC hour boundaries")
        energy += number(reading["energy"], nonnegative=True)
        cost += number(reading["cost"])
        energy_stats.append({"start": start, "state": float(energy), "sum": float(energy)})
        cost_stats.append({"start": start, "state": float(cost), "sum": float(cost)})
    return energy_stats, cost_stats
