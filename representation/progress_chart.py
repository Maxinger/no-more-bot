"""PNG chart representation for weekly goal times across activities.

Goal times are plotted as fractional hours since the logical day start
(``DAY_START``, 06:00). Late-night goals therefore stay continuous across
midnight: 00:00 plots just above 23:55 instead of wrapping to the bottom.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import date, time

from application import (
    LoadActivityAvailableWeeksCommand,
    LoadWeekProgressCommand,
    LoadWeekProgressUseCase,
)
from domain import DAY_START, Activity, User

_DEFAULT_ACTIVITIES = (Activity.HOME, Activity.BED)
_ACTIVITY_COLORS = {Activity.HOME: "#1f77b4", Activity.BED: "#ff7f0e"}
_ACTIVITY_LABELS = {Activity.HOME: "Home", Activity.BED: "Bed"}


@dataclass(frozen=True)
class ProgressChartData:
    """Plottable weekly-goal series.

    ``weeks`` holds the sorted Monday dates that have at least one goal; ``series``
    maps each activity to a parallel tuple of goal values in fractional hours since
    the logical day start (``None`` where the activity has no goal for that week).
    """

    weeks: tuple[date, ...]
    series: dict[Activity, tuple[float | None, ...]]


def goal_time_to_hours(value: time) -> float:
    """Convert a ``time`` goal into fractional hours since the logical day start.

    The logical day runs from ``DAY_START`` (06:00) to the next 06:00, so
    late-night goals stay on one continuous scale: 23:55 and 00:00 end up
    adjacent instead of on opposite ends of the axis.
    """
    goal_minutes = value.hour * 60 + value.minute
    day_start_minutes = DAY_START.hour * 60 + DAY_START.minute
    return ((goal_minutes - day_start_minutes) % (24 * 60)) / 60.0


def format_goal_hours(value: float) -> str:
    """Format an axis value (hours since the logical day start) as clock ``HH:MM``."""
    total_minutes = int(round(value * 60)) + DAY_START.hour * 60 + DAY_START.minute
    total_minutes %= 24 * 60
    hours, minutes = divmod(total_minutes, 60)
    return f"{hours:02d}:{minutes:02d}"


def _goal_tick_step(span: float) -> float:
    """Pick a Y tick step in hours that keeps roughly five to eight ticks."""
    if span <= 4:
        return 0.5
    if span <= 10:
        return 1.0
    return 2.0


def build_goal_time_series(
    user: User,
    load_week_progress: LoadWeekProgressUseCase,
    activities: tuple[Activity, ...] = _DEFAULT_ACTIVITIES,
) -> ProgressChartData | None:
    """Collect per-week goal times for each activity, or ``None`` when no goals exist."""
    week_dates: set[date] = set()
    goals_by_activity: dict[Activity, dict[date, float]] = {}

    for activity in activities:
        available = load_week_progress.handle(
            LoadActivityAvailableWeeksCommand(user=user, activity=activity)
        )
        values: dict[date, float] = {}
        for week in available.weeks:
            progress = load_week_progress.handle(
                LoadWeekProgressCommand(
                    user=user,
                    activity=activity,
                    date=week.value,
                )
            ).progress
            if progress is not None:
                values[week.value] = goal_time_to_hours(progress.goal.target_time)
                week_dates.add(week.value)
        goals_by_activity[activity] = values

    if not week_dates:
        return None

    sorted_weeks = tuple(sorted(week_dates))
    series = {
        activity: tuple(goals_by_activity[activity].get(week) for week in sorted_weeks)
        for activity in activities
    }
    return ProgressChartData(weeks=sorted_weeks, series=series)


def render_progress_chart(data: ProgressChartData) -> bytes:
    """Render ``data`` to a PNG image using matplotlib's headless Agg backend."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter, MultipleLocator

    weeks = data.weeks
    x_positions = list(range(len(weeks)))
    x_labels = [week.strftime("%d.%m") for week in weeks]

    all_values = [
        value for values in data.series.values() for value in values if value is not None
    ]

    figure, axis = plt.subplots(figsize=(8, 4.5))
    for activity, values in data.series.items():
        if all(value is None for value in values):
            continue
        axis.plot(
            x_positions,
            list(values),
            marker="o",
            color=_ACTIVITY_COLORS[activity],
            label=_ACTIVITY_LABELS[activity],
        )

    if all_values:
        low, high = min(all_values), max(all_values)
    else:
        low, high = 0.0, 24.0
    padding = max((high - low) * 0.15, 0.5)
    axis.set_ylim(low - padding, high + padding)

    axis.set_xticks(x_positions)
    axis.set_xticklabels(x_labels, rotation=45, ha="right", fontsize=8)
    axis.set_ylabel("Goal")
    axis.set_title("Weekly goals")
    axis.yaxis.set_major_locator(
        MultipleLocator(_goal_tick_step((high + padding) - (low - padding)))
    )
    axis.yaxis.set_major_formatter(
        FuncFormatter(lambda value, _pos: format_goal_hours(value))
    )
    axis.grid(True, linestyle="--", alpha=0.4)
    axis.legend()

    figure.tight_layout()
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png", dpi=100)
    plt.close(figure)
    return buffer.getvalue()


class ProgressChartImage:
    """Prepares a PNG chart of one user's weekly goal times."""

    def __init__(self, load_week_progress: LoadWeekProgressUseCase):
        self._load_week_progress = load_week_progress

    def chart_for_activities(
        self,
        user: User,
        activities: tuple[Activity, ...] = _DEFAULT_ACTIVITIES,
    ) -> bytes | None:
        data = build_goal_time_series(user, self._load_week_progress, activities)
        if data is None:
            return None
        return render_progress_chart(data)