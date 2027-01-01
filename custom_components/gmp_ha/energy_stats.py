"""Pure helpers that turn GMP hourly usage into long-term statistics rows.

This module must not import Home Assistant so it can be unit tested on its own.
"""
from __future__ import annotations

from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Iterable
from collections.abc import Mapping
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from datetime import tzinfo

HOUR = timedelta(hours=1)
# Start of the search for the last sum before an hour.
_EARLIEST = datetime(2000, 1, 1, tzinfo=timezone.utc)


def floor_hour(value: datetime) -> datetime:
    """Return the start of the hour containing value."""

    return value.replace(minute=0, second=0, microsecond=0)


def localize_usage(
    values: Iterable[tuple[datetime, float | None]],
    time_zone: tzinfo,
    *,
    hour_ending: bool = False,
) -> list[tuple[datetime, float]]:
    """Return (UTC start, kWh) pairs sorted by start.

    GMP labels its timestamps with "Z" but they are local wall-clock times, so
    naive values are placed in the GMP time zone. Hourly values are labelled
    with the end of the hour (the 02:00-03:00 hour is "03:00"), so with
    hour_ending the start is one hour before the label. When the clock falls
    back, a label is sent twice: the second one gets fold=1 so both hours keep
    their own UTC time. Values that still share a start are added together so
    no energy is lost.
    """

    seen: set[datetime] = set()
    merged: dict[datetime, float] = {}
    for start, kwh in values:
        if kwh is None:
            continue
        if start.tzinfo is None:
            fold = 1 if start in seen else 0
            seen.add(start)
            start = start.replace(tzinfo=time_zone, fold=fold)
        start_utc = start.astimezone(timezone.utc)
        if hour_ending:
            start_utc -= HOUR
        merged[start_utc] = merged.get(start_utc, 0.0) + float(kwh)
    return sorted(merged.items())


def merge_chunks(
    chunks: Iterable[Iterable[tuple[datetime, float | None]]],
    time_zone: tzinfo,
    *,
    hour_ending: bool = False,
) -> list[tuple[datetime, float]]:
    """Localize each GMP response and combine them, sorted by start.

    Consecutive requests can return the same day twice. A later response
    replaces the values of an earlier one instead of adding to them.
    """

    merged: dict[datetime, float] = {}
    for chunk in chunks:
        merged.update(localize_usage(chunk, time_zone, hour_ending=hour_ending))
    return sorted(merged.items())


def find_missing_hours(
    hours: Iterable[datetime], start: datetime, end: datetime
) -> list[datetime]:
    """Return every hour in [start, end) that has no value."""

    present = set(hours)
    missing: list[datetime] = []
    current = start
    while current < end:
        if current not in present:
            missing.append(current)
        current += HOUR
    return missing


def sum_before(rows: Iterable[Mapping], start: datetime) -> float | None:
    """Return the sum of the latest statistics row that starts before start.

    Rows are recorder rows: "start" is a UTC timestamp in seconds.
    """

    limit = start.timestamp()
    best_start: float | None = None
    best_sum: float | None = None
    for row in rows:
        row_start = row["start"]
        if row_start < limit and (best_start is None or row_start > best_start):
            best_start = row_start
            best_sum = row.get("sum")
    return best_sum


async def async_anchor_sum(
    rows: Iterable[Mapping],
    start: datetime,
    month_start: datetime,
    load_rows: Callable[[datetime, datetime, str], Awaitable[Iterable[Mapping]]],
) -> float:
    """Return the running sum just before start, or 0 for a new series.

    rows are the hourly rows already loaded around start. When none of them is
    before start (a new series or a long gap), look through the earlier hours
    of start's month, then the months before it. month_start is the local start
    of that month. The recorder stretches a monthly query to the end of its
    last month, so the row of start's own month would include hours after
    start: only the months before it count.
    """

    anchor = sum_before(rows, start)
    if anchor is None:
        anchor = sum_before(await load_rows(month_start, start, "hour"), start)
    if anchor is None:
        months = await load_rows(_EARLIEST, month_start, "month")
        anchor = sum_before(months, month_start)
    return anchor or 0.0


def states_by_hour(rows: Iterable[Mapping]) -> dict[datetime, float]:
    """Map recorder rows to {UTC start: state}, skipping rows without a state."""

    return {
        datetime.fromtimestamp(row["start"], tz=timezone.utc): row["state"]
        for row in rows
        if row.get("state") is not None
    }


def build_rows(
    hourly: Mapping[datetime, float], start: datetime, anchor_sum: float
) -> list[tuple[datetime, float, float]]:
    """Return (start, state, sum) rows for every hour at or after start.

    The running sum continues from anchor_sum, the sum of the row just before
    start, so re-importing a window keeps the series continuous.
    """

    total = anchor_sum
    rows: list[tuple[datetime, float, float]] = []
    for hour in sorted(hour for hour in hourly if hour >= start):
        state = hourly[hour]
        total += state
        rows.append((hour, round(state, 4), round(total, 4)))
    return rows


def merge_window(
    fresh: Mapping[datetime, float],
    existing: Mapping[datetime, float],
    start: datetime,
) -> dict[datetime, float]:
    """Combine fresh values with already-imported states for the resync window.

    Fresh values win. An hour that was imported before but is missing from the
    fresh data keeps its old state, so the sums after it do not drop.
    """

    merged = {hour: value for hour, value in existing.items() if hour >= start}
    merged.update({hour: value for hour, value in fresh.items() if hour >= start})
    return merged


def cost_by_hour(
    consumption: Mapping[datetime, float],
    fresh_hours: Iterable[datetime],
    existing_cost: Mapping[datetime, float],
    price_per_kwh: float,
) -> dict[datetime, float]:
    """Return the cost of each hour.

    Freshly fetched hours use the current price. Other hours keep the cost
    already imported for them, so a price change does not rewrite old hours.
    """

    fresh = set(fresh_hours)
    cost: dict[datetime, float] = {}
    for hour, kwh in consumption.items():
        if hour not in fresh and hour in existing_cost:
            cost[hour] = existing_cost[hour]
        else:
            cost[hour] = kwh * price_per_kwh
    return cost
