import datetime
import unittest

from application import LoadWeekProgressUseCase
from domain import Activity, Record, RecordTime, User, WeekGoal, WeekStart
from infra import InMemoryRepositories
from representation.progress_chart import (
    ProgressChartData,
    build_goal_time_series,
    format_goal_hours,
    goal_time_to_hours,
    render_progress_chart,
)


class BuildGoalTimeSeriesTest(unittest.TestCase):
    def test_collects_goal_times_per_week_for_both_activities(self) -> None:
        repositories = InMemoryRepositories()
        use_case = LoadWeekProgressUseCase(repositories.goals, repositories.records)
        self._save_goal(
            repositories, Activity.HOME, datetime.date(2026, 4, 27), datetime.time(18, 0)
        )
        self._save_goal(
            repositories, Activity.HOME, datetime.date(2026, 5, 4), datetime.time(18, 30)
        )
        self._save_goal(
            repositories, Activity.BED, datetime.date(2026, 4, 27), datetime.time(23, 0)
        )
        self._save_goal(
            repositories, Activity.BED, datetime.date(2026, 5, 11), datetime.time(23, 30)
        )

        data = build_goal_time_series(User(123), use_case)

        self.assertIsNotNone(data)
        assert data is not None
        self.assertEqual(
            data.weeks,
            (
                datetime.date(2026, 4, 27),
                datetime.date(2026, 5, 4),
                datetime.date(2026, 5, 11),
            ),
        )
        self.assertEqual(data.series[Activity.HOME], (12.0, 12.5, None))
        self.assertEqual(data.series[Activity.BED], (17.0, None, 17.5))

    def test_single_activity_series(self) -> None:
        repositories = InMemoryRepositories()
        use_case = LoadWeekProgressUseCase(repositories.goals, repositories.records)
        self._save_goal(
            repositories, Activity.HOME, datetime.date(2026, 4, 27), datetime.time(18, 0)
        )
        self._save_goal(
            repositories, Activity.BED, datetime.date(2026, 4, 27), datetime.time(23, 0)
        )

        data = build_goal_time_series(
            User(123), use_case, activities=(Activity.HOME,)
        )

        self.assertIsNotNone(data)
        assert data is not None
        self.assertEqual(data.weeks, (datetime.date(2026, 4, 27),))
        self.assertEqual(data.series, {Activity.HOME: (12.0,)})

    def test_week_with_records_but_no_goal_is_excluded(self) -> None:
        repositories = InMemoryRepositories()
        use_case = LoadWeekProgressUseCase(repositories.goals, repositories.records)
        self._save_goal(
            repositories, Activity.HOME, datetime.date(2026, 4, 27), datetime.time(18, 0)
        )
        repositories.records.save(
            Record(
                user_id=123,
                activity=Activity.BED,
                time=RecordTime(datetime.date(2026, 5, 6), datetime.time(23, 15)),
            )
        )

        data = build_goal_time_series(User(123), use_case)

        self.assertIsNotNone(data)
        assert data is not None
        self.assertEqual(data.weeks, (datetime.date(2026, 4, 27),))
        self.assertEqual(data.series[Activity.HOME], (12.0,))
        self.assertEqual(data.series[Activity.BED], (None,))

    def test_returns_none_when_no_goals(self) -> None:
        repositories = InMemoryRepositories()
        use_case = LoadWeekProgressUseCase(repositories.goals, repositories.records)
        repositories.records.save(
            Record(
                user_id=123,
                activity=Activity.HOME,
                time=RecordTime(datetime.date(2026, 5, 6), datetime.time(19, 0)),
            )
        )

        data = build_goal_time_series(User(123), use_case)

        self.assertIsNone(data)

    @staticmethod
    def _save_goal(
        repositories: InMemoryRepositories,
        activity: Activity,
        week: datetime.date,
        target_time: datetime.time,
    ) -> None:
        repositories.goals.save(
            WeekGoal(
                user_id=123,
                activity=activity,
                week=WeekStart(week),
                target_time=target_time,
            )
        )


class GoalHoursConversionTest(unittest.TestCase):
    def test_day_start_maps_to_zero(self) -> None:
        self.assertEqual(goal_time_to_hours(datetime.time(6, 0)), 0.0)

    def test_evening_goal_maps_past_midday(self) -> None:
        self.assertEqual(goal_time_to_hours(datetime.time(18, 0)), 12.0)
        self.assertEqual(goal_time_to_hours(datetime.time(18, 30)), 12.5)

    def test_goal_just_before_midnight_maps_near_top(self) -> None:
        self.assertAlmostEqual(goal_time_to_hours(datetime.time(23, 55)), 1075 / 60)

    def test_goal_after_midnight_plots_above_just_before_midnight(self) -> None:
        late = goal_time_to_hours(datetime.time(23, 55))
        after = goal_time_to_hours(datetime.time(0, 0))
        self.assertEqual(after, 18.0)
        self.assertLess(after - late, 0.1)

    def test_formats_axis_value_back_to_clock_time(self) -> None:
        self.assertEqual(format_goal_hours(0.0), "06:00")
        self.assertEqual(format_goal_hours(12.0), "18:00")
        self.assertEqual(format_goal_hours(18.0), "00:00")
        self.assertEqual(format_goal_hours(1075 / 60), "23:55")

    def test_formats_padding_values_below_day_start(self) -> None:
        self.assertEqual(format_goal_hours(-0.5), "05:30")

    def test_format_round_trips_goal_times(self) -> None:
        for goal_time in (
            datetime.time(0, 0),
            datetime.time(5, 59),
            datetime.time(6, 0),
            datetime.time(18, 30),
            datetime.time(23, 55),
        ):
            with self.subTest(goal_time=goal_time):
                self.assertEqual(
                    format_goal_hours(goal_time_to_hours(goal_time)),
                    goal_time.strftime("%H:%M"),
                )


class RenderProgressChartTest(unittest.TestCase):
    def test_renders_png_bytes(self) -> None:
        data = ProgressChartData(
            weeks=(datetime.date(2026, 4, 27), datetime.date(2026, 5, 4)),
            series={
                Activity.HOME: (12.0, 12.5),
                Activity.BED: (17.0, None),
            },
        )

        payload = render_progress_chart(data)

        self.assertTrue(payload.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(len(payload), 1000)

    def test_renders_chart_for_goal_times_around_midnight(self) -> None:
        data = ProgressChartData(
            weeks=(datetime.date(2026, 4, 27), datetime.date(2026, 5, 4)),
            series={
                Activity.BED: (
                    goal_time_to_hours(datetime.time(23, 55)),
                    goal_time_to_hours(datetime.time(0, 0)),
                ),
            },
        )

        payload = render_progress_chart(data)

        self.assertTrue(payload.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_skips_activity_without_any_goal(self) -> None:
        data = ProgressChartData(
            weeks=(datetime.date(2026, 4, 27),),
            series={Activity.HOME: (12.0,), Activity.BED: (None,)},
        )

        payload = render_progress_chart(data)

        self.assertTrue(payload.startswith(b"\x89PNG\r\n\x1a\n"))


if __name__ == "__main__":
    unittest.main()