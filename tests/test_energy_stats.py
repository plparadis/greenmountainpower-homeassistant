"""Tests for the statistics helpers; they run without Home Assistant installed."""
import asyncio
import importlib.util
import pathlib
import unittest
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from zoneinfo import ZoneInfo

_PATH = (
    pathlib.Path(__file__).resolve().parents[1]
    / "custom_components"
    / "gmp_ha"
    / "energy_stats.py"
)
_SPEC = importlib.util.spec_from_file_location("energy_stats", _PATH)
energy_stats = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(energy_stats)

UTC = timezone.utc
NEW_YORK = ZoneInfo("America/New_York")
HOUR = timedelta(hours=1)
T0 = datetime(2026, 12, 5, 0, tzinfo=UTC)


def hours(count, start=T0):
    return [start + HOUR * index for index in range(count)]


def row(start, state=None, total=None):
    return {"start": start.timestamp(), "state": state, "sum": total}


class FloorHourTest(unittest.TestCase):
    def test_drops_minutes_and_seconds(self):
        value = datetime(2026, 12, 5, 13, 47, 12, 5, tzinfo=UTC)
        self.assertEqual(
            energy_stats.floor_hour(value), datetime(2026, 12, 5, 13, tzinfo=UTC)
        )


class LocalizeUsageTest(unittest.TestCase):
    def test_naive_times_are_gmp_local_time(self):
        result = energy_stats.localize_usage(
            [(datetime(2026, 12, 5, 3), 0.35)], NEW_YORK
        )
        self.assertEqual(result, [(datetime(2026, 12, 5, 8, tzinfo=UTC), 0.35)])

    def test_aware_times_are_kept(self):
        start = datetime(2026, 12, 5, 8, tzinfo=UTC)
        self.assertEqual(
            energy_stats.localize_usage([(start, 1.0)], NEW_YORK), [(start, 1.0)]
        )

    def test_skips_missing_values_and_sorts(self):
        result = energy_stats.localize_usage(
            [
                (datetime(2026, 12, 5, 5), 2.0),
                (datetime(2026, 12, 5, 4), None),
                (datetime(2026, 12, 5, 3), 1.0),
            ],
            NEW_YORK,
        )
        self.assertEqual([kwh for _, kwh in result], [1.0, 2.0])

    def test_repeated_fall_back_hour_gets_its_own_start(self):
        result = energy_stats.localize_usage(
            [
                (datetime(2026, 11, 1, 0), 1.0),
                (datetime(2026, 11, 1, 1), 2.0),
                (datetime(2026, 11, 1, 1), 3.0),
                (datetime(2026, 11, 1, 2), 4.0),
            ],
            NEW_YORK,
        )
        self.assertEqual(
            result,
            [
                (datetime(2026, 11, 1, 4, tzinfo=UTC), 1.0),
                (datetime(2026, 11, 1, 5, tzinfo=UTC), 2.0),
                (datetime(2026, 11, 1, 6, tzinfo=UTC), 3.0),
                (datetime(2026, 11, 1, 7, tzinfo=UTC), 4.0),
            ],
        )

    def test_hourly_labels_mark_the_end_of_the_hour(self):
        result = energy_stats.localize_usage(
            [(datetime(2026, 12, 5, 3), 0.35)], NEW_YORK, hour_ending=True
        )
        self.assertEqual(result, [(datetime(2026, 12, 5, 7, tzinfo=UTC), 0.35)])

    def test_hour_ending_across_spring_forward(self):
        # 02:00 is skipped: the 01:00-02:00 EST hour ends at 03:00 EDT.
        result = energy_stats.localize_usage(
            [
                (datetime(2026, 3, 8, 1), 1.0),
                (datetime(2026, 3, 8, 3), 2.0),
                (datetime(2026, 3, 8, 4), 3.0),
            ],
            NEW_YORK,
            hour_ending=True,
        )
        self.assertEqual(
            [start for start, _ in result],
            [datetime(2026, 3, 8, hour, tzinfo=UTC) for hour in (5, 6, 7)],
        )

    def test_hour_ending_across_fall_back(self):
        # "01:00" is sent twice: it ends the 00:00 EDT and the 01:00 EDT hours.
        result = energy_stats.localize_usage(
            [
                (datetime(2026, 11, 1, 1), 1.0),
                (datetime(2026, 11, 1, 1), 2.0),
                (datetime(2026, 11, 1, 2), 3.0),
            ],
            NEW_YORK,
            hour_ending=True,
        )
        self.assertEqual(
            result,
            [
                (datetime(2026, 11, 1, 4, tzinfo=UTC), 1.0),
                (datetime(2026, 11, 1, 5, tzinfo=UTC), 2.0),
                (datetime(2026, 11, 1, 6, tzinfo=UTC), 3.0),
            ],
        )

    def test_values_sharing_a_start_are_added(self):
        # 02:00 does not exist on the spring-forward day and maps onto 03:00.
        result = energy_stats.localize_usage(
            [(datetime(2026, 3, 8, 2), 1.0), (datetime(2026, 3, 8, 3), 2.0)],
            NEW_YORK,
        )
        self.assertEqual(result, [(datetime(2026, 3, 8, 7, tzinfo=UTC), 3.0)])


class MergeChunksTest(unittest.TestCase):
    def test_overlapping_responses_are_not_added(self):
        day = [(datetime(2026, 1, 5, hour), 1.0) for hour in range(24)]
        first = [(datetime(2026, 1, 4, 23), 2.0)] + day
        second = day + [(datetime(2026, 1, 6, 1), 3.0)]
        result = energy_stats.merge_chunks([first, second], NEW_YORK, hour_ending=True)
        self.assertEqual(len(result), 26)
        self.assertAlmostEqual(sum(kwh for _, kwh in result), 29.0)

    def test_later_response_wins(self):
        result = energy_stats.merge_chunks(
            [[(datetime(2026, 1, 5, 3), 1.0)], [(datetime(2026, 1, 5, 3), 1.5)]],
            NEW_YORK,
        )
        self.assertEqual(result, [(datetime(2026, 1, 5, 8, tzinfo=UTC), 1.5)])


class FindMissingHoursTest(unittest.TestCase):
    def test_lists_hours_without_values(self):
        present = [T0, T0 + 2 * HOUR]
        self.assertEqual(
            energy_stats.find_missing_hours(present, T0, T0 + 4 * HOUR),
            [T0 + HOUR, T0 + 3 * HOUR],
        )

    def test_empty_window(self):
        self.assertEqual(energy_stats.find_missing_hours([], T0, T0), [])


class SumBeforeTest(unittest.TestCase):
    def test_returns_latest_sum_before_start(self):
        rows = [row(T0, 1, 1), row(T0 + 2 * HOUR, 1, 3), row(T0 + HOUR, 1, 2)]
        self.assertEqual(energy_stats.sum_before(rows, T0 + 2 * HOUR), 2)

    def test_none_when_nothing_before(self):
        self.assertIsNone(energy_stats.sum_before([row(T0, total=1.0)], T0))


class FakeRecorder:
    """Hourly sums, read back the way Home Assistant's recorder does.

    An hourly query stops at its end. A monthly one is stretched to the end of
    its last month, and each row carries the last sum of its month.
    """

    def __init__(self, sums, time_zone=NEW_YORK):
        self.sums = sums
        self.time_zone = time_zone

    def month_start(self, value):
        return value.astimezone(self.time_zone).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )

    async def load(self, begin, end, period):
        if period == "hour":
            return [
                row(hour, total=total)
                for hour, total in sorted(self.sums.items())
                if begin <= hour < end
            ]
        last_month = self.month_start(end)
        months = {}
        for hour, total in sorted(self.sums.items()):
            month = self.month_start(hour)
            if begin <= hour and month <= last_month:
                months[month] = total
        return [row(month, total=total) for month, total in months.items()]

    def anchor(self, start, loaded_from):
        loaded = [
            row(hour, total=total)
            for hour, total in sorted(self.sums.items())
            if hour >= loaded_from
        ]
        return asyncio.run(
            energy_stats.async_anchor_sum(
                loaded, start, self.month_start(start), self.load
            )
        )


class AnchorSumTest(unittest.TestCase):
    def test_uses_the_loaded_rows_first(self):
        recorder = FakeRecorder({T0: 5.0, T0 + HOUR: 6.0, T0 + 2 * HOUR: 7.0})
        self.assertEqual(recorder.anchor(T0 + 2 * HOUR, T0), 6.0)

    def test_series_that_starts_at_start_is_new(self):
        # A price was just added: the cost of the last two days is imported,
        # and the next refresh starts from the same hour.
        sums = {hour: index + 1.0 for index, hour in enumerate(hours(48))}
        recorder = FakeRecorder(sums)
        self.assertEqual(recorder.anchor(T0, T0 - 48 * HOUR), 0.0)

    def test_gap_longer_than_the_loaded_rows(self):
        # Usage stops for five days, then comes back in the same month.
        before = {hour: index + 1.0 for index, hour in enumerate(hours(24))}
        back = T0 + 144 * HOUR
        after = {hour: 25.0 + index for index, hour in enumerate(hours(12, back))}
        recorder = FakeRecorder({**before, **after})
        start = back - 12 * HOUR
        self.assertEqual(recorder.anchor(start, start - 48 * HOUR), 24.0)

    def test_gap_over_the_end_of_a_month(self):
        november = datetime(2026, 11, 20, tzinfo=UTC)
        before = {hour: index + 1.0 for index, hour in enumerate(hours(24, november))}
        after = {hour: 25.0 + index for index, hour in enumerate(hours(12))}
        recorder = FakeRecorder({**before, **after})
        start = T0 - 12 * HOUR
        self.assertEqual(recorder.anchor(start, start - 48 * HOUR), 24.0)

    def test_empty_series(self):
        self.assertEqual(FakeRecorder({}).anchor(T0, T0), 0.0)


class StatesByHourTest(unittest.TestCase):
    def test_maps_rows_and_skips_missing_states(self):
        rows = [row(T0, 1.5, 10.0), row(T0 + HOUR, None, 10.0)]
        self.assertEqual(energy_stats.states_by_hour(rows), {T0: 1.5})


class BuildRowsTest(unittest.TestCase):
    def test_running_sum_continues_from_anchor(self):
        hourly = {T0 + HOUR: 2.0, T0: 1.0, T0 + 2 * HOUR: 0.5}
        self.assertEqual(
            energy_stats.build_rows(hourly, T0 + HOUR, 100.0),
            [(T0 + HOUR, 2.0, 102.0), (T0 + 2 * HOUR, 0.5, 102.5)],
        )

    def test_rounds_float_noise(self):
        rows = energy_stats.build_rows({T0: 0.1, T0 + HOUR: 0.2}, T0, 0.0)
        self.assertEqual(rows[-1][2], 0.3)


class MergeWindowTest(unittest.TestCase):
    def test_fresh_wins_and_missing_hours_keep_old_state(self):
        fresh = {T0 + HOUR: 5.0, T0 + 3 * HOUR: 7.0}
        existing = {T0: 1.0, T0 + HOUR: 2.0, T0 + 2 * HOUR: 3.0}
        self.assertEqual(
            energy_stats.merge_window(fresh, existing, T0 + HOUR),
            {T0 + HOUR: 5.0, T0 + 2 * HOUR: 3.0, T0 + 3 * HOUR: 7.0},
        )


class CostByHourTest(unittest.TestCase):
    def test_old_hours_keep_their_cost(self):
        consumption = {T0: 1.0, T0 + HOUR: 2.0, T0 + 2 * HOUR: 3.0}
        cost = energy_stats.cost_by_hour(
            consumption, [T0 + 2 * HOUR], {T0: 0.15}, price_per_kwh=0.2
        )
        self.assertEqual(list(cost), [T0, T0 + HOUR, T0 + 2 * HOUR])
        self.assertEqual(cost[T0], 0.15)
        self.assertAlmostEqual(cost[T0 + HOUR], 0.4)
        self.assertAlmostEqual(cost[T0 + 2 * HOUR], 0.6)


class ResyncScenarioTest(unittest.TestCase):
    """Replay what the coordinator does across two refreshes."""

    def test_resync_with_a_dropped_hour_keeps_sums_continuous(self):
        usage = {hour: 1.0 + index / 10 for index, hour in enumerate(hours(72))}

        # First refresh: everything is imported from the start.
        imported = {
            hour: (state, total)
            for hour, state, total in energy_stats.build_rows(usage, T0, 0.0)
        }

        # Second refresh: hour 50 was revised, hour 60 is missing from GMP's
        # answer and two new hours arrived.
        window_start = T0 + 48 * HOUR
        fresh = {h: kwh for h, kwh in usage.items() if h >= window_start}
        fresh[T0 + 50 * HOUR] = 9.0
        del fresh[T0 + 60 * HOUR]
        fresh[T0 + 72 * HOUR] = 2.0
        fresh[T0 + 73 * HOUR] = 2.5

        rows = [row(hour, state, total) for hour, (state, total) in imported.items()]
        existing = energy_stats.states_by_hour(
            r for r in rows if r["start"] >= window_start.timestamp()
        )
        merged = energy_stats.merge_window(fresh, existing, window_start)
        anchor = energy_stats.sum_before(rows, window_start)
        resynced = energy_stats.build_rows(merged, window_start, anchor)
        for hour, state, total in resynced:
            imported[hour] = (state, total)

        expected = dict(usage)
        expected[T0 + 50 * HOUR] = 9.0
        expected[T0 + 72 * HOUR] = 2.0
        expected[T0 + 73 * HOUR] = 2.5

        previous = 0.0
        for hour in sorted(imported):
            state, total = imported[hour]
            self.assertAlmostEqual(state, expected[hour])
            self.assertAlmostEqual(total - previous, state, places=6)
            previous = total
        self.assertAlmostEqual(previous, sum(expected.values()), places=6)


if __name__ == "__main__":
    unittest.main()
