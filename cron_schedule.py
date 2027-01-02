"""Minimal 5-field cron schedule evaluated in JST (UTC+9).

Supported fields are ``minute hour day-of-month month day-of-week``. Each
field accepts ``*``, lists (``a,b``), ranges (``a-b``), steps (``*/n`` or
``a-b/n``) and ``n/step``. Day-of-week uses 0-6 with 0 (or 7) as Sunday.
When both day-of-month and day-of-week are restricted, a date matches when
either field matches, following standard cron behavior.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

JST = timezone(timedelta(hours=9), name="JST")

DEFAULT_MEETING_LOG_CRON = "0 19 */3 * *"

# Four years covers every valid calendar date combination (including leap day).
_MAX_SEARCH_DAYS = 366 * 4 + 1


def _parse_field(
    raw: str,
    field_name: str,
    setting_name: str,
    minimum: int,
    maximum: int,
) -> frozenset[int]:
    if not raw:
        raise ValueError(f"{setting_name} has an empty {field_name} field.")
    values: set[int] = set()
    for part in raw.split(","):
        token = part.strip()
        if not token:
            raise ValueError(
                f"{setting_name} has an empty item in the {field_name} field."
            )
        base, separator, step_text = token.partition("/")
        if separator:
            if not step_text.isdigit() or int(step_text) <= 0:
                raise ValueError(
                    f"{setting_name} has an invalid step in the "
                    f"{field_name} field: {token!r}."
                )
            step = int(step_text)
        else:
            step = 1
        if base == "*":
            start, end = minimum, maximum
        elif "-" in base:
            start_text, _, end_text = base.partition("-")
            if not start_text.isdigit() or not end_text.isdigit():
                raise ValueError(
                    f"{setting_name} has an invalid range in the "
                    f"{field_name} field: {token!r}."
                )
            start, end = int(start_text), int(end_text)
            if start > end:
                raise ValueError(
                    f"{setting_name} has a reversed range in the "
                    f"{field_name} field: {token!r}."
                )
        else:
            if not base.isdigit():
                raise ValueError(
                    f"{setting_name} has an invalid value in the "
                    f"{field_name} field: {token!r}."
                )
            start = int(base)
            end = maximum if separator else start
        if start < minimum or end > maximum:
            raise ValueError(
                f"{setting_name} has an out-of-range value in the "
                f"{field_name} field: {token!r}."
            )
        values.update(range(start, end + 1, step))
    return frozenset(values)


@dataclass(frozen=True)
class CronSchedule:
    expression: str
    minutes: frozenset[int]
    hours: frozenset[int]
    days_of_month: frozenset[int]
    months: frozenset[int]
    days_of_week: frozenset[int]
    dom_restricted: bool
    dow_restricted: bool

    @classmethod
    def parse(
        cls,
        expression: str,
        setting_name: str = "cron expression",
    ) -> "CronSchedule":
        fields = expression.split()
        if len(fields) != 5:
            raise ValueError(
                f"{setting_name} must be a 5-field cron expression "
                "(minute hour day-of-month month day-of-week)."
            )
        minute_text, hour_text, dom_text, month_text, dow_text = fields
        minutes = _parse_field(
            minute_text, "minute", setting_name, 0, 59
        )
        hours = _parse_field(hour_text, "hour", setting_name, 0, 23)
        days_of_month = _parse_field(
            dom_text, "day-of-month", setting_name, 1, 31
        )
        months = _parse_field(month_text, "month", setting_name, 1, 12)
        raw_days_of_week = _parse_field(
            dow_text, "day-of-week", setting_name, 0, 7
        )
        days_of_week = frozenset(
            0 if value == 7 else value for value in raw_days_of_week
        )
        schedule = cls(
            expression=" ".join(fields),
            minutes=minutes,
            hours=hours,
            days_of_month=days_of_month,
            months=months,
            days_of_week=days_of_week,
            dom_restricted=dom_text != "*",
            dow_restricted=dow_text != "*",
        )
        # Reject expressions that can never match a real calendar date.
        try:
            schedule.previous_occurrence(
                datetime(2032, 3, 1, tzinfo=JST)
            )
        except ValueError as exc:
            raise ValueError(
                f"{setting_name} does not match any date."
            ) from exc
        return schedule

    def _day_matches(self, day: date) -> bool:
        if day.month not in self.months:
            return False
        dom_match = day.day in self.days_of_month
        dow_match = (day.isoweekday() % 7) in self.days_of_week
        if self.dom_restricted and self.dow_restricted:
            return dom_match or dow_match
        if self.dom_restricted:
            return dom_match
        if self.dow_restricted:
            return dow_match
        return True

    def _latest_time_on_day(
        self,
        day: date,
        limit_hour: int | None = None,
        limit_minute: int | None = None,
    ) -> datetime | None:
        latest_minute = max(self.minutes)
        for hour in sorted(self.hours, reverse=True):
            if limit_hour is not None:
                if hour > limit_hour:
                    continue
                if hour == limit_hour:
                    allowed = [
                        minute
                        for minute in self.minutes
                        if limit_minute is not None and minute <= limit_minute
                    ]
                    if not allowed:
                        continue
                    minute = max(allowed)
                else:
                    minute = latest_minute
            else:
                minute = latest_minute
            return datetime(
                day.year, day.month, day.day, hour, minute, tzinfo=JST
            )
        return None

    def previous_occurrence(self, now: datetime) -> datetime:
        """Return the latest scheduled occurrence at or before ``now``."""
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware.")
        local_now = now.astimezone(JST).replace(second=0, microsecond=0)
        today = local_now.date()
        if self._day_matches(today):
            occurrence = self._latest_time_on_day(
                today, local_now.hour, local_now.minute
            )
            if occurrence is not None:
                return occurrence
        for offset in range(1, _MAX_SEARCH_DAYS + 1):
            candidate = today - timedelta(days=offset)
            if self._day_matches(candidate):
                occurrence = self._latest_time_on_day(candidate)
                assert occurrence is not None
                return occurrence
        raise ValueError(
            f"Cron expression has no occurrence: {self.expression!r}."
        )
