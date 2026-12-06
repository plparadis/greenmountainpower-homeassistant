"""Data update coordinator for GMP HA."""
from __future__ import annotations

import logging
from datetime import date
from datetime import datetime
from datetime import timedelta
from datetime import timezone

from greenmountainpower.api import UsagePrecision
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import StatisticData
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.models import StatisticMetaData
from homeassistant.components.recorder.statistics import async_add_external_statistics
from homeassistant.components.recorder.statistics import get_last_statistics
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import EnergyConverter

from .api import GmpAuthError
from .api import GmpClient
from .api import Usage
from .const import CONF_ACCOUNT_NUMBER
from .const import CONF_BACKFILL_DAYS
from .const import CONF_PRICE_PER_KWH
from .const import DEFAULT_BACKFILL_DAYS
from .const import DEFAULT_PRICE_PER_KWH
from .const import DOMAIN
from .const import HOURLY_AVAILABILITY_DELAY_HOURS
from .const import HOURLY_LOOKBACK_HOURS
from .const import NAME
from .const import SCAN_INTERVAL
from .const import STORAGE_VERSION
from .energy_stats import build_rows
from .energy_stats import cost_by_hour
from .energy_stats import find_missing_hours
from .energy_stats import floor_hour
from .energy_stats import merge_window
from .energy_stats import states_by_hour
from .energy_stats import sum_before

_LOGGER = logging.getLogger(__name__)

# Start of the "find the last sum before this hour" fallback query.
_EARLIEST = datetime(2000, 1, 1, tzinfo=timezone.utc)
_DAILY_MONTHLY_DAYS = 62
_ONE_HOUR = timedelta(hours=1)


def statistic_ids(account_number: int | str) -> tuple[str, str]:
    """Return the consumption and cost statistic ids for an account."""

    prefix = f"{DOMAIN}:{account_number}"
    return f"{prefix}_energy_consumption", f"{prefix}_energy_cost"


def storage_key(entry: ConfigEntry) -> str:
    """Return the storage key that remembers how far back history was imported."""

    return f"{DOMAIN}.{entry.entry_id}"


def entry_option(entry: ConfigEntry, key: str, default):
    """Return an option, falling back to the value given at setup."""

    return entry.options.get(key, entry.data.get(key, default))


class GmpHaCoordinator(DataUpdateCoordinator[dict]):
    """Fetch usage from Green Mountain Power and import it as statistics."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: GmpClient
    ) -> None:
        self.client = client
        account_number = entry.data[CONF_ACCOUNT_NUMBER]
        self.account_number = account_number
        self.price_per_kwh = float(
            entry_option(entry, CONF_PRICE_PER_KWH, DEFAULT_PRICE_PER_KWH)
        )
        self.backfill_days = int(
            entry_option(entry, CONF_BACKFILL_DAYS, DEFAULT_BACKFILL_DAYS)
        )
        self.consumption_statistic_id, self.cost_statistic_id = statistic_ids(
            account_number
        )
        self._store: Store[dict] = Store(hass, STORAGE_VERSION, storage_key(entry))
        self._hourly: dict[datetime, float] = {}
        self._last_hour: datetime | None = None
        self._total_kwh: float | None = None
        self._started = False
        self._backfill_pending = False

        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=NAME,
            update_interval=SCAN_INTERVAL,
        )

    async def _async_update_data(self) -> dict:
        """Fetch usage, import hourly statistics and compute sensor values."""

        now = dt_util.utcnow()
        try:
            hourly_start = await self._async_hourly_start(now)
            hourly = await self.client.async_get_usage(
                UsagePrecision.HOURLY, hourly_start, now
            )
            history_start = now - timedelta(days=_DAILY_MONTHLY_DAYS)
            daily = await self.client.async_get_usage(
                UsagePrecision.DAILY, history_start, now
            )
            monthly = await self.client.async_get_usage(
                UsagePrecision.MONTHLY, history_start, now
            )
        except GmpAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed(f"Error fetching GMP usage: {err}") from err

        fresh = {usage.start_time: usage.consumed_kwh for usage in hourly}
        self._hourly.update(fresh)
        if fresh:
            newest = max(fresh)
            if self._last_hour is None or newest > self._last_hour:
                self._last_hour = newest

        total = await self._async_import_statistics(hourly_start)
        if total is not None:
            self._total_kwh = total

        if self._backfill_pending:
            await self._store.async_save({CONF_BACKFILL_DAYS: self.backfill_days})
            self._backfill_pending = False
        self._started = True

        keep_from = floor_hour(now) - timedelta(hours=HOURLY_LOOKBACK_HOURS + 24)
        self._hourly = {
            hour: kwh for hour, kwh in self._hourly.items() if hour >= keep_from
        }

        return self._build_data(now, daily, monthly)

    async def _async_hourly_start(self, now: datetime) -> datetime:
        """Return where the hourly fetch and statistics resync start."""

        backfill_start = floor_hour(now - timedelta(days=self.backfill_days))
        resync_start = floor_hour(now) - timedelta(hours=HOURLY_LOOKBACK_HOURS)

        if not self._started:
            last = await self._async_last_statistic()
            if last is not None:
                self._last_hour = dt_util.utc_from_timestamp(last["start"])
            stored = await self._store.async_load() or {}
            if last is None or stored.get(CONF_BACKFILL_DAYS, 0) < self.backfill_days:
                _LOGGER.info(
                    "Importing %s days of GMP hourly usage into statistics",
                    self.backfill_days,
                )
                self._backfill_pending = True
                return backfill_start

        start = resync_start
        if self._last_hour is not None:
            # Fill any gap left while Home Assistant or GMP was unavailable.
            start = min(start, self._last_hour + _ONE_HOUR)
        return max(backfill_start, start)

    async def _async_last_statistic(self) -> dict | None:
        last = await get_instance(self.hass).async_add_executor_job(
            get_last_statistics,
            self.hass,
            1,
            self.consumption_statistic_id,
            True,
            {"sum"},
        )
        rows = last.get(self.consumption_statistic_id)
        return rows[0] if rows else None

    async def _async_sum_before(
        self, statistic_id: str, start: datetime, rows: list
    ) -> float:
        """Return the sum of the last row before start, or 0 for a new series."""

        anchor = sum_before(rows, start)
        if anchor is None:
            # Only reached for a new series or after a long gap: monthly rows
            # carry the last hourly sum of each month, so this stays small.
            older = await get_instance(self.hass).async_add_executor_job(
                statistics_during_period,
                self.hass,
                _EARLIEST,
                start,
                {statistic_id},
                "month",
                None,
                {"sum"},
            )
            anchor = sum_before(older.get(statistic_id, []), start)
        return anchor or 0.0

    async def _async_import_statistics(self, start: datetime) -> float | None:
        """Re-import every hour from start and return the latest total kWh."""

        ids = {self.consumption_statistic_id, self.cost_statistic_id}
        existing = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            start - timedelta(days=2),
            None,
            ids,
            "hour",
            None,
            {"state", "sum"},
        )
        consumption_rows = existing.get(self.consumption_statistic_id, [])
        cost_rows = existing.get(self.cost_statistic_id, [])
        window_start = start.timestamp()

        consumption = merge_window(
            self._hourly,
            states_by_hour(
                row for row in consumption_rows if row["start"] >= window_start
            ),
            start,
        )
        anchor = await self._async_sum_before(
            self.consumption_statistic_id, start, consumption_rows
        )
        rows = build_rows(consumption, start, anchor)
        if not rows:
            return anchor if consumption_rows or anchor else None

        async_add_external_statistics(
            self.hass,
            _metadata(
                self.consumption_statistic_id,
                f"GMP {self.account_number} energy consumption",
                EnergyConverter.UNIT_CLASS,
                UnitOfEnergy.KILO_WATT_HOUR,
            ),
            [
                StatisticData(start=hour, state=state, sum=total)
                for hour, state, total in rows
            ],
        )

        if self.price_per_kwh > 0:
            cost = cost_by_hour(
                consumption,
                (hour for hour in self._hourly if hour >= start),
                states_by_hour(
                    row for row in cost_rows if row["start"] >= window_start
                ),
                self.price_per_kwh,
            )
            cost_anchor = await self._async_sum_before(
                self.cost_statistic_id, start, cost_rows
            )
            async_add_external_statistics(
                self.hass,
                _metadata(
                    self.cost_statistic_id,
                    f"GMP {self.account_number} energy cost",
                    None,
                    None,
                ),
                [
                    StatisticData(start=hour, state=state, sum=total)
                    for hour, state, total in build_rows(cost, start, cost_anchor)
                ],
            )

        _LOGGER.debug(
            "Imported %s hourly GMP statistics from %s", len(rows), rows[0][0]
        )
        return rows[-1][2]

    def _build_data(
        self, now: datetime, daily: list[Usage], monthly: list[Usage]
    ) -> dict:
        """Compute the values shown by the sensors."""

        hourly = self._hourly
        local_now = dt_util.as_local(now)
        today = local_now.date()
        yesterday = today - timedelta(days=1)

        today_kwh = sum(
            kwh
            for hour, kwh in hourly.items()
            if dt_util.as_local(hour).date() == today
        )
        yesterday_kwh = _find_daily_value(daily, yesterday)

        current_hour_start = max(hourly, default=None)
        previous_hour_start = (
            current_hour_start - _ONE_HOUR if current_hour_start is not None else None
        )
        current_hour = hourly.get(current_hour_start)
        previous_hour = hourly.get(previous_hour_start)
        if previous_hour is None:
            previous_hour_start = None

        missing_window_end = floor_hour(
            now - timedelta(hours=HOURLY_AVAILABILITY_DELAY_HOURS)
        )
        missing_window_start = missing_window_end - timedelta(
            hours=HOURLY_LOOKBACK_HOURS
        )
        missing_hours = find_missing_hours(
            hourly, missing_window_start, missing_window_end
        )

        current_month_kwh = _find_monthly_value(
            monthly, (local_now.year, local_now.month)
        )
        previous_month_kwh = _find_monthly_value(monthly, _previous_month(local_now))
        month_start = today.replace(day=1)
        previous_month_start = (month_start - timedelta(days=1)).replace(day=1)
        month_to_date_kwh = _sum_usage_between(daily, month_start, today)
        previous_month_to_date_kwh = _sum_usage_between(
            daily,
            previous_month_start,
            _month_to_date_end(previous_month_start, today.day),
        )

        price = self.price_per_kwh
        bill_kwh = (
            current_month_kwh if current_month_kwh is not None else month_to_date_kwh
        )
        estimated_cost = bill_kwh * price if bill_kwh is not None else None
        previous_bill = (
            previous_month_kwh * price if previous_month_kwh is not None else None
        )
        window_start_text = dt_util.as_local(missing_window_start).isoformat()
        window_end_text = dt_util.as_local(missing_window_end).isoformat()

        return {
            "total_kwh": _round_or_none(self._total_kwh),
            "today_kwh": round(today_kwh, 3),
            "estimated_cost": _round_or_none(estimated_cost, 2),
            "yesterday_kwh": _round_or_none(yesterday_kwh),
            "current_hour_kwh": _round_or_none(current_hour),
            "previous_hour_kwh": _round_or_none(previous_hour),
            "current_hour_start": current_hour_start,
            "previous_hour_start": previous_hour_start,
            "hourly_trend": _round_or_none(_trend(current_hour, previous_hour)),
            "daily_trend": _round_or_none(_trend(today_kwh, yesterday_kwh)),
            "month_to_date_kwh": _round_or_none(month_to_date_kwh),
            "previous_month_to_date_kwh": _round_or_none(previous_month_to_date_kwh),
            "month_to_date_trend": _round_or_none(
                _trend(month_to_date_kwh, previous_month_to_date_kwh)
            ),
            "current_month_kwh": _round_or_none(current_month_kwh),
            "previous_month_kwh": _round_or_none(previous_month_kwh),
            "previous_bill": _round_or_none(previous_bill, 2),
            "missing_hour_count": len(missing_hours),
            "missing_hours": [
                dt_util.as_local(hour).isoformat() for hour in missing_hours
            ],
            "missing_hours_window_start": window_start_text,
            "missing_hours_window_end": window_end_text,
        }


def _metadata(
    statistic_id: str, name: str, unit_class: str | None, unit: str | None
) -> StatisticMetaData:
    return StatisticMetaData(
        mean_type=StatisticMeanType.NONE,
        has_sum=True,
        name=name,
        source=DOMAIN,
        statistic_id=statistic_id,
        unit_class=unit_class,
        unit_of_measurement=unit,
    )


def _local_date(usage: Usage) -> date:
    return dt_util.as_local(usage.start_time).date()


def _find_daily_value(usages: list[Usage], target_date: date) -> float | None:
    for usage in usages:
        if _local_date(usage) == target_date:
            return usage.consumed_kwh
    return None


def _find_monthly_value(
    usages: list[Usage], target_month: tuple[int, int]
) -> float | None:
    for usage in usages:
        local = dt_util.as_local(usage.start_time)
        if (local.year, local.month) == target_month:
            return usage.consumed_kwh
    return None


def _sum_usage_between(
    usages: list[Usage], start_date: date, end_date: date
) -> float | None:
    if not usages:
        return None
    return sum(
        usage.consumed_kwh
        for usage in usages
        if start_date <= _local_date(usage) <= end_date
    )


def _month_to_date_end(previous_month_start: date, current_day_of_month: int) -> date:
    next_month = (previous_month_start + timedelta(days=32)).replace(day=1)
    last_day = (next_month - timedelta(days=1)).day
    days = min(current_day_of_month, last_day)
    return previous_month_start + timedelta(days=days - 1)


def _previous_month(value: datetime) -> tuple[int, int]:
    month = value.month - 1 or 12
    year = value.year - 1 if month == 12 else value.year
    return year, month


def _trend(current: float | None, previous: float | None) -> float | None:
    if current is None or previous is None:
        return None
    return current - previous


def _round_or_none(value: float | None, digits: int = 3) -> float | None:
    if value is None:
        return None
    return round(value, digits)
