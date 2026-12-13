"""Single source of time so tests can control it.

Tests patch ``desk.infra.clock.now``. Demo seeding uses :func:`shifted` to backdate events on the
current thread only, so a seeding request never skews time for other server threads.
"""

import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

_local = threading.local()


def _real_now() -> datetime:
    return datetime.now(timezone.utc)


def now() -> datetime:
    return _real_now() + getattr(_local, "offset", timedelta(0))


def iso(dt=None) -> str:
    return (dt or now()).isoformat(timespec="seconds")


def parse(value: str) -> datetime:
    return datetime.fromisoformat(value)


@contextmanager
def shifted(at: datetime):
    """Make ``now()`` on this thread start from ``at`` (time keeps flowing). Restores on exit."""
    previous = getattr(_local, "offset", timedelta(0))
    _local.offset = at - _real_now()
    try:
        yield
    finally:
        _local.offset = previous
