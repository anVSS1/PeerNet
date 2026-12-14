"""One way to get the time: UTC, cut to milliseconds like MongoDB stores it."""

from datetime import datetime, timezone


def now() -> datetime:
    value = datetime.now(timezone.utc).replace(tzinfo=None)
    return value.replace(microsecond=value.microsecond // 1000 * 1000)
