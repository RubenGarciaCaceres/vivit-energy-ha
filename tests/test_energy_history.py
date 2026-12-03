"""Run with python -m unittest discover -s tests -v (no provider credentials)."""
import copy
import logging
import sys
import types
import unittest
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).parents[1] / "custom_components/repsol_vivit"
package = types.ModuleType("vivit_under_test")
package.__path__ = [str(ROOT)]
sys.modules[package.__name__] = package
from vivit_under_test.energy_history import (
    ZONE,
    cumulative_statistics,
    number,
    parse_hours,
    provider_date,
)


def readings(day, energy="0.16", cost="0.05"):
    start = datetime.combine(day, datetime.min.time(), ZONE).astimezone(UTC)
    end = datetime.combine(day + timedelta(days=1), datetime.min.time(), ZONE).astimezone(UTC)
    result = []
    while start < end:
        hour = start.astimezone(ZONE).hour
        result.append({"hour": f"{hour:02}h-{hour + 1:02}h", "consumption": energy, "amountVariable": cost})
        start += timedelta(hours=1)
    return result


class ParsingTests(unittest.TestCase):
    def test_provider_date(self):
        self.assertEqual(provider_date("20261129"), date(2026, 11, 29))
        for value in [None, "20260230", "2026-11-29", "yesterday", 20261129]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                provider_date(value)

    def test_missing_is_not_zero(self):
        for value in [None, "unknown", "NaN", "Infinity", True, ""]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                number(value)
        self.assertEqual(number(0), Decimal(0))

    def test_nonnegative_energy(self):
        with self.assertRaises(ValueError):
            number(-1, nonnegative=True)
        self.assertEqual(number(-1), Decimal(-1))

    def test_madrid_dates_and_complete_normal_day(self):
        day = date(2026, 11, 29)
        rows = parse_hours(day, readings(day))
        self.assertEqual(len(rows), 24)
        self.assertEqual(min(rows), "2026-11-28T23:00:00+00:00")
        self.assertEqual(max(rows), "2026-11-29T22:00:00+00:00")
        self.assertEqual(sum(number(r["energy"]) for r in rows.values()), Decimal("3.84"))

    def test_spring_23_hour_day(self):
        day = date(2026, 3, 29)
        self.assertEqual(len(parse_hours(day, readings(day))), 23)

    def test_autumn_25_hour_day(self):
        day = date(2026, 10, 25)
        rows = parse_hours(day, readings(day))
        self.assertEqual(len(rows), 25)
        self.assertIn("2026-10-25T00:00:00+00:00", rows)
        self.assertIn("2026-10-25T01:00:00+00:00", rows)

    def test_incomplete_or_duplicate_day_rejected(self):
        day = date(2026, 11, 29)
        rows = readings(day)
        for broken in [rows[:-1], [], rows + [rows[-1]], rows[:-1] + [rows[0]]]:
            with self.subTest(), self.assertRaises(ValueError):
                parse_hours(day, broken)
        with self.assertRaises(TypeError):
            parse_hours(day, {})
        rows[0] = None
        with self.assertRaises(TypeError):
            parse_hours(day, rows)

    def test_missing_hourly_values_rejected(self):
        day = date(2026, 11, 29)
        for key in ["consumption", "amountVariable", "hour"]:
            rows = readings(day)
            del rows[4][key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                parse_hours(day, rows)

    def test_first_hour_is_included_and_idempotent(self):
        day = date(2026, 11, 29)
        rows = parse_hours(day, readings(day))
        energy, money = cumulative_statistics(rows)
        self.assertEqual(len(energy), 25)
        self.assertEqual(energy[0]["sum"], 0)
        self.assertEqual(energy[-1]["sum"], 3.84)
        self.assertEqual(money[-1]["sum"], 1.2)
        self.assertEqual(cumulative_statistics(rows), (energy, money))

    def test_correction_updates_subsequent_sums_without_duplicates(self):
        day = date(2026, 11, 29)
        rows = parse_hours(day, readings(day))
        rows[sorted(rows)[3]]["energy"] = "0.20"
        energy, _ = cumulative_statistics(rows)
        self.assertEqual(energy[-1]["sum"], 3.88)
        self.assertEqual(len({r["start"] for r in energy}), 25)

    def test_zero_and_billing_boundary_do_not_reset_statistics(self):
        first, second = date(2026, 11, 18), date(2026, 11, 19)
        rows = parse_hours(first, readings(first, "1", "0.2"))
        rows.update(parse_hours(second, readings(second, "0", "0")))
        energy, money = cumulative_statistics(rows)
        self.assertEqual(energy[-1]["sum"], 24)
        self.assertEqual(money[-1]["sum"], 4.8)

    def test_bad_cache_timestamp_rejected(self):
        with self.assertRaises(ValueError):
            cumulative_statistics({"2026-11-29T00:15:00+00:00": {"energy": "1", "cost": "1"}})


# Small HA adapters let the real import coordinator be exercised without running HA.
CAPTURED = []
class FakeStore:
    def __init__(self, *args): self.data = None
    async def async_load(self): return copy.deepcopy(self.data)
    async def async_save(self, data): self.data = copy.deepcopy(data)
class FakeRecorder:
    async def async_add_executor_job(self, function, *args): return {}
    async def async_block_till_done(self): pass
class UpdateFailed(Exception): pass
def module(name, **members):
    result = types.ModuleType(name)
    result.__dict__.update(members)
    sys.modules[name] = result
    return result
module("homeassistant")
module("homeassistant.components")
module("homeassistant.components.recorder", get_instance=lambda hass: FakeRecorder())
module("homeassistant.components.recorder.models", StatisticMeanType=types.SimpleNamespace(NONE=0))
module("homeassistant.components.recorder.statistics",
       get_last_statistics=lambda *args: {},
       async_add_external_statistics=lambda hass, metadata, rows: CAPTURED.append((metadata, copy.deepcopy(rows))))
module("homeassistant.helpers")
module("homeassistant.helpers.storage", Store=FakeStore)
module("homeassistant.helpers.update_coordinator", UpdateFailed=UpdateFailed)
module("homeassistant.util")
module("homeassistant.util.unit_conversion", EnergyConverter=types.SimpleNamespace(UNIT_CLASS="energy"))
module("vivit_under_test.const", DOMAIN="repsol_vivit", LOGGER=logging.getLogger("test-vivit"))
module("vivit_under_test.api", VivitAPIError=type("VivitAPIError", (Exception,), {}))
from vivit_under_test.history import VivitHistory


class ImportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        CAPTURED.clear()
        self.day = date(2026, 11, 29)
        self.raw = readings(self.day)
        self.fail = False
        outer = self
        class Client:
            async def async_get_daily_consumption(self, *args):
                return {"consumptions": [{"day":"20261129", "consumption":3.80, "amountVariable":1.2, "amount":2.4}]}
            async def async_get_hourly_consumption(self, *args):
                if outer.fail: raise TimeoutError()
                return copy.deepcopy(outer.raw)
        self.history = VivitHistory(
            types.SimpleNamespace(config=types.SimpleNamespace(currency="EUR")),
            types.SimpleNamespace(entry_id="ABC",data={"contract_id":"test"}), Client())
        self.payload = {"contracts":{"house_id":"test"},"costs":{"end":"20261129"}}

    async def test_real_import_and_rounding_diagnostic(self):
        summary = await self.history.async_refresh(self.payload)
        self.assertEqual(summary["imported_hours"], 24)
        self.assertAlmostEqual(summary["hourly_difference"], .04)
        self.assertEqual(CAPTURED[0][1][-1]["sum"], 3.84)
        self.assertEqual(CAPTURED[1][0]["unit_of_measurement"], "EUR")
        self.assertNotIn("test", summary["energy_statistic_id"])

    async def test_repeated_refresh_does_not_add_usage(self):
        await self.history.async_refresh(self.payload)
        await self.history.async_refresh(self.payload)
        self.assertEqual(CAPTURED[-2][1][-1]["sum"], 3.84)

    async def test_changed_provider_hour_replaces_previous_value(self):
        await self.history.async_refresh(self.payload)
        self.raw[0]["consumption"] = ".20"
        await self.history.async_refresh(self.payload)
        self.assertEqual(CAPTURED[-2][1][-1]["sum"], 3.88)

    async def test_failure_retains_history_and_does_not_import_zeros(self):
        await self.history.async_refresh(self.payload)
        saved = copy.deepcopy(self.history.cache)
        count = len(CAPTURED)
        self.fail = True
        with self.assertRaises(UpdateFailed):
            await self.history.async_refresh(self.payload)
        self.assertEqual(saved, self.history.cache)
        self.assertEqual(count, len(CAPTURED))

    async def test_invalid_date_never_uses_arrival_date(self):
        self.payload["costs"]["end"] = None
        with self.assertRaises(UpdateFailed):
            await self.history.async_refresh(self.payload)
        self.assertEqual(CAPTURED, [])

    async def test_restart_reuses_origin_and_sums(self):
        await self.history.async_refresh(self.payload)
        self.history.cache = None
        await self.history.async_refresh(self.payload)
        self.assertEqual(CAPTURED[-2][1][-1]["sum"], 3.84)


if __name__ == "__main__":
    unittest.main()
