import unittest
from datetime import datetime, timedelta, timezone

from cron_schedule import CronSchedule, JST


class CronScheduleTests(unittest.TestCase):
    def test_default_every_three_days_at_19_jst(self) -> None:
        schedule = CronSchedule.parse("0 19 */3 * *")
        cases = [
            (datetime(2026, 10, 28, 19, 0, 5, tzinfo=JST), datetime(2026, 10, 28, 19, 0, tzinfo=JST)),
            (datetime(2026, 10, 28, 18, 59, tzinfo=JST), datetime(2026, 10, 25, 19, 0, tzinfo=JST)),
            (datetime(2026, 10, 31, 23, 0, tzinfo=JST), datetime(2026, 10, 31, 19, 0, tzinfo=JST)),
            (datetime(2026, 11, 2, 12, 0, tzinfo=JST), datetime(2026, 11, 1, 19, 0, tzinfo=JST)),
        ]
        for now, expected in cases:
            with self.subTest(now=now):
                self.assertEqual(schedule.previous_occurrence(now), expected)

    def test_converts_utc_input_to_jst(self) -> None:
        schedule = CronSchedule.parse("0 19 * * *")
        now = datetime(2026, 10, 27, 10, 0, 5, tzinfo=timezone.utc)
        self.assertEqual(
            schedule.previous_occurrence(now),
            datetime(2026, 10, 27, 19, 0, tzinfo=JST),
        )

    def test_supports_lists_ranges_and_steps(self) -> None:
        schedule = CronSchedule.parse("*/15 9-10 1,15 * 1-5")
        self.assertEqual(
            schedule.previous_occurrence(
                datetime(2026, 10, 15, 10, 45, tzinfo=JST)
            ),
            datetime(2026, 10, 15, 10, 45, tzinfo=JST),
        )
        self.assertEqual(
            schedule.previous_occurrence(
                datetime(2026, 10, 15, 10, 46, tzinfo=JST)
            ),
            datetime(2026, 10, 15, 10, 45, tzinfo=JST),
        )

    def test_day_of_month_and_day_of_week_use_or_when_both_restricted(self) -> None:
        schedule = CronSchedule.parse("0 12 1 * 1")
        # 2026-10-26 is Monday; 2026-11-01 is Sunday (day 1).
        self.assertEqual(
            schedule.previous_occurrence(
                datetime(2026, 10, 27, 12, 0, tzinfo=JST)
            ),
            datetime(2026, 10, 26, 12, 0, tzinfo=JST),
        )
        self.assertEqual(
            schedule.previous_occurrence(
                datetime(2026, 11, 1, 12, 0, tzinfo=JST)
            ),
            datetime(2026, 11, 1, 12, 0, tzinfo=JST),
        )

    def test_sunday_can_be_zero_or_seven(self) -> None:
        for expression in ("0 12 * * 0", "0 12 * * 7"):
            with self.subTest(expression=expression):
                schedule = CronSchedule.parse(expression)
                self.assertEqual(
                    schedule.previous_occurrence(
                        datetime(2026, 10, 26, 12, 0, tzinfo=JST)
                    ),
                    datetime(2026, 10, 25, 12, 0, tzinfo=JST),
                )

    def test_rejects_invalid_expressions(self) -> None:
        for expression in (
            "",
            "* * * *",
            "* * * * * *",
            "60 * * * *",
            "* 24 * * *",
            "* * 0 * *",
            "* * 32 * *",
            "* * * 0 *",
            "* * * 13 *",
            "* * * * 8",
            "*/0 * * * *",
            "5-1 * * * *",
            "abc * * * *",
            "0 19 31 2 *",
        ):
            with self.subTest(expression=expression):
                with self.assertRaises(ValueError):
                    CronSchedule.parse(expression, "TEST_CRON")

    def test_previous_occurrence_requires_aware_datetime(self) -> None:
        schedule = CronSchedule.parse("0 19 * * *")
        with self.assertRaises(ValueError):
            schedule.previous_occurrence(datetime(2026, 10, 27, 19, 0))

    def test_next_occurrence_after_startup_is_used_for_scheduling(self) -> None:
        schedule = CronSchedule.parse("0 19 */3 * *")
        baseline = schedule.previous_occurrence(
            datetime(2026, 10, 28, 18, 59, tzinfo=JST)
        )
        due_at = schedule.previous_occurrence(
            datetime(2026, 10, 28, 19, 0, 5, tzinfo=JST)
        )
        self.assertGreater(due_at, baseline)
        self.assertEqual(due_at - baseline, timedelta(days=3))
