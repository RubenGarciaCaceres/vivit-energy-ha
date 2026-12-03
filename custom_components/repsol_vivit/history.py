"""Import dated Repsol readings using Home Assistant's external statistics API."""
from datetime import UTC, datetime, timedelta

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
)
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.util.unit_conversion import EnergyConverter

from .api import VivitAPIError
from .const import DOMAIN, LOGGER
from .energy_history import cumulative_statistics, number, parse_hours, provider_date

INITIAL_DAYS = 30
CORRECTION_DAYS = 7


class VivitHistory:
    def __init__(self, hass, entry, client):
        self.hass = hass
        self.client = client
        self.entry = entry
        self.store = Store(hass, 1, f"{DOMAIN}.history.{entry.entry_id}")
        self.cache = None
        prefix = f"{DOMAIN}:{entry.entry_id.lower()}_electricity"
        self.energy_id = prefix + "_consumption"
        self.cost_id = prefix + "_variable_cost"

    async def async_refresh(self, payload):
        if not payload or not payload.get("costs"):
            raise UpdateFailed("No dated Repsol consumption available")
        costs = payload["costs"]
        try:
            latest = provider_date(costs.get("end"))
        except ValueError as err:
            raise UpdateFailed("Repsol did not return a valid consumption date") from err
        if self.cache is None:
            self.cache = await self.store.async_load() or {"hours": {}, "days": {}}
        hours = dict(self.cache["hours"])
        days = dict(self.cache["days"])
        first_sync = not hours
        if first_sync:
            previous = await get_instance(self.hass).async_add_executor_job(
                get_last_statistics, self.hass, 1, self.energy_id, True, {"sum"}
            )
            if previous:
                raise UpdateFailed("History cache is missing; existing statistics preserved")
            first = latest - timedelta(days=INITIAL_DAYS - 1)
        else:
            first = provider_date(self.cache["initial_date"])
        # Fetch daily dates to discover gaps; only re-fetch old hours for a bounded
        # correction window. New dates and previously failed days are always fetched.
        house = payload["contracts"]["house_id"]
        contract = self.entry.data["contract_id"]
        daily = await self.client.async_get_daily_consumption(
            house, contract, first.strftime("%Y%m%d"), latest.strftime("%Y%m%d")
        )
        readings = daily.get("consumptions") if isinstance(daily, dict) else None
        if not isinstance(readings, list) or not readings:
            raise UpdateFailed("Repsol returned no daily readings; history preserved")
        failures = []
        successful = 0
        changed_dates = []
        cutoff = latest - timedelta(days=CORRECTION_DAYS - 1)
        for day_row in readings:
            try:
                day = provider_date(day_row.get("day"))
                if not first <= day <= latest:
                    raise ValueError("Daily reading outside requested period")
                key = day.strftime("%Y%m%d")
                number(day_row.get("consumption"), nonnegative=True)
                if key in days and day < cutoff:
                    continue
                raw = await self.client.async_get_hourly_consumption(house, contract, key)
                parsed = parse_hours(day, raw)
                # Update complete days only. A timeout or incomplete response cannot
                # turn existing readings into zeros or remove previously imported hours.
                daily_energy = number(day_row["consumption"], nonnegative=True)
                hourly_energy = sum(number(r["energy"]) for r in parsed.values())
                summary = {
                    "energy": float(daily_energy),
                    "variable_cost": float(number(day_row.get("amountVariable"))),
                    "total_cost": float(number(day_row.get("amount"))),
                    "difference": float(hourly_energy - daily_energy),
                }
                hours.update(parsed)
                days[key] = summary
                successful += 1
                changed_dates.append(day)
            except (VivitAPIError, ValueError, TypeError, KeyError, AttributeError, OSError) as err:
                failures.append(str(day_row.get("day", "invalid")))
                LOGGER.warning("Vivit historical day could not be updated (%s)", type(err).__name__)
        if not hours or not successful:
            raise UpdateFailed("No complete hourly day received; existing history preserved")
        energy, money = cumulative_statistics(hours)
        # Re-import all hours from the earliest refreshed day. Recompute sums from
        # the same origin so corrections never double count or reset the meter.
        from datetime import time

        from .energy_history import ZONE
        import_start = datetime.combine(min(changed_dates), time(), ZONE).astimezone(UTC)
        if not first_sync:
            energy = [r for r in energy if r["start"] >= import_start]
            money = [r for r in money if r["start"] >= import_start]
        metadata = {
            "source": DOMAIN, "mean_type": StatisticMeanType.NONE,
            "has_sum": True, "name": "Repsol Vivit — Consumo de red",
            "statistic_id": self.energy_id, "unit_class": EnergyConverter.UNIT_CLASS,
            "unit_of_measurement": "kWh",
        }
        async_add_external_statistics(self.hass, metadata, energy)
        async_add_external_statistics(self.hass, {
            **metadata, "name": "Repsol Vivit — Coste variable de red",
            "statistic_id": self.cost_id, "unit_class": None,
            "unit_of_measurement": self.hass.config.currency,
        }, money)
        await get_instance(self.hass).async_block_till_done()
        stamp = datetime.now(UTC).isoformat()
        new_cache = {
            "hours": hours, "days": days,
            "initial_date": first.strftime("%Y%m%d"), "last_success": stamp,
        }
        await self.store.async_save(new_cache)
        self.cache = new_cache
        last_key = max(days)
        last = days[last_key]
        return {
            "latest_date": provider_date(last_key).isoformat(),
            "last_day_energy": last["energy"], "last_day_variable_cost": last["variable_cost"],
            "last_day_total_cost": last["total_cost"], "hourly_difference": last["difference"],
            "imported_hours": len(hours), "last_success": stamp,
            "status": "partial" if failures else "ok", "failed_days": failures,
            "energy_statistic_id": self.energy_id, "cost_statistic_id": self.cost_id,
        }
