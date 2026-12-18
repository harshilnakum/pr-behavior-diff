from datetime import UTC, datetime, timedelta

DEFAULT_START = "2026-01-01T00:00:00Z"


class VirtualClock:
    def __init__(self, start=DEFAULT_START, default_step=1.0):
        self.current = parse_start(start)
        self.default_step = default_step

    def stamp(self):
        text = self.current.isoformat(timespec="milliseconds")
        return text.replace("+00:00", "Z")

    def advance(self, seconds=None):
        if seconds is None:
            seconds = self.default_step
        if seconds < 0:
            raise ValueError("cannot move the clock backwards")
        self.current = self.current + timedelta(seconds=seconds)


def parse_start(start):
    if isinstance(start, datetime):
        value = start
    else:
        value = datetime.fromisoformat(start)
    if value.tzinfo is None:
        raise ValueError("start time needs a time zone: " + str(start))
    return value.astimezone(UTC)
