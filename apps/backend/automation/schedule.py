"""Trigger and quiet-hours arithmetic on epoch seconds. No I/O."""

import re
from datetime import datetime, timedelta, tzinfo
from datetime import time as clock_time
from enum import StrEnum

from ..tools.policy import Unsupported

MIN_INTERVAL = 5
MAX_INTERVAL = 7 * 24 * 60
MAX_AHEAD = 366 * 24 * 3600
_CLOCK = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])")


class Trigger(StrEnum):
    ONCE = "once"
    INTERVAL = "interval"
    DAILY = "daily"
    FILE = "file_changed"


def parse_clock(text: object) -> clock_time:
    match = _CLOCK.fullmatch(text) if type(text) is str else None
    if not match:
        raise Unsupported("Use a 24-hour time such as 07:30")
    return clock_time(int(match[1]), int(match[2]))


def local(timestamp: float, zone: tzinfo | None) -> datetime:
    return (
        datetime.fromtimestamp(timestamp, zone)
        if zone
        else datetime.fromtimestamp(timestamp).astimezone()
    )


def _at(day: datetime, moment: clock_time, zone: tzinfo | None) -> datetime:
    naive = datetime.combine(day.date(), moment)
    return naive.replace(tzinfo=zone) if zone else naive.astimezone()


def validate(kind: Trigger | str, arguments: dict, now: float) -> tuple[Trigger, dict]:
    """Canonical trigger arguments. File triggers are checked by the caller's workspace."""
    try:
        kind = Trigger(kind)
    except ValueError:
        raise Unsupported("Unknown trigger") from None
    if type(arguments) is not dict:
        raise Unsupported("Trigger arguments must be an object")
    if kind is Trigger.ONCE:
        at = arguments.get("at")
        if set(arguments) != {"at"} or type(at) is not int or not now < at <= now + MAX_AHEAD:
            raise Unsupported("Choose a future time within a year")
        return kind, {"at": at}
    if kind is Trigger.INTERVAL:
        minutes = arguments.get("minutes")
        if (
            set(arguments) != {"minutes"}
            or type(minutes) is not int
            or not (MIN_INTERVAL <= minutes <= MAX_INTERVAL)
        ):
            raise Unsupported(f"Repeat every {MIN_INTERVAL} minutes to 7 days")
        return kind, {"minutes": minutes}
    if kind is Trigger.DAILY:
        if set(arguments) != {"time"}:
            raise Unsupported("Daily triggers need a time")
        moment = parse_clock(arguments["time"])
        return kind, {"time": moment.strftime("%H:%M")}
    if set(arguments) != {"workspace", "path"}:
        raise Unsupported("File triggers need a workspace and path")
    return kind, {"workspace": arguments["workspace"], "path": arguments["path"]}


def first_due(kind: Trigger, arguments: dict, now: float, zone: tzinfo | None = None) -> int | None:
    if kind is Trigger.ONCE:
        return arguments["at"]
    if kind is Trigger.INTERVAL:
        return int(now) + arguments["minutes"] * 60
    if kind is Trigger.DAILY:
        return _next_daily(arguments["time"], now, zone)
    return None  # File triggers become due when a change is observed.


def _next_daily(text: str, now: float, zone: tzinfo | None) -> int:
    moment = parse_clock(text)
    today = local(now, zone)
    candidate = _at(today, moment, zone)
    if candidate.timestamp() <= now:
        candidate = _at(today + timedelta(days=1), moment, zone)
    return int(candidate.timestamp())


def next_due(
    kind: Trigger, arguments: dict, due: int, now: float, zone: tzinfo | None = None
) -> int | None:
    """The next due time after a run claimed for `due`. Missed occurrences coalesce."""
    if kind is Trigger.INTERVAL:
        period = arguments["minutes"] * 60
        missed = max(0, int((now - due) // period))
        return due + (missed + 1) * period
    if kind is Trigger.DAILY:
        return _next_daily(arguments["time"], max(now, due), zone)
    return None


def quiet(now: float, window: tuple[str, str] | None, zone: tzinfo | None = None) -> bool:
    """True inside the quiet window. Windows may wrap past midnight."""
    if window is None:
        return False
    start, end = parse_clock(window[0]), parse_clock(window[1])
    current = local(now, zone).time().replace(second=0, microsecond=0)
    if start < end:
        return start <= current < end
    return current >= start or current < end
