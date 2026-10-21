"""Manila Mon–Sun week bounds and UTC conversion."""
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

MNL = ZoneInfo("Asia/Manila")
WEEK = timedelta(days=7)
APPEAL = timedelta(days=1)    # appeals for last week close Tue 00:00 Manila


def week_start_of(dt):
    """Monday 00:00 Manila of the week containing `dt`."""
    local = dt.astimezone(MNL)
    return (local - timedelta(days=local.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0)


def is_open_week(start, now):
    """A week takes proofs from its Monday until its appeal window closes."""
    return start <= now < start + WEEK + APPEAL


def open_weeks(now):
    """Weeks currently taking proofs, oldest first (last week only during its appeal)."""
    cur = week_start_of(now)
    return [w for w in (cur - WEEK, cur) if is_open_week(w, now)]


def judged_week(now=None, week_start=None):
    """Return (start, end) of the week being judged, in Manila time.

    `end` is exclusive. By default this is the Mon–Sun week before `now`;
    `week_start` ("YYYY-MM-DD", a Monday) overrides it for re-checks.
    """
    if week_start:
        # Don't echo bad input: in Actions it may be a pasted secret.
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", week_start.strip()):
            raise ValueError("week_start must be a date like 2026-10-12 (a Monday), or blank for last week")
        start = datetime.fromisoformat(week_start.strip()).replace(tzinfo=MNL)
        if start.weekday() != 0:
            raise ValueError(f"week_start must be a Monday, got {week_start} ({start:%A})")
    else:
        now = (now or datetime.now(MNL)).astimezone(MNL)
        this_monday = (now - timedelta(days=now.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0)
        start = this_monday - timedelta(days=7)
    end = start + timedelta(days=7)
    return start, end


def to_utc_iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def actor_bounds(start, end):
    """`since`/`until` strings for the actor; `until` is inclusive, so end − 1s."""
    return to_utc_iso(start), to_utc_iso(end - timedelta(seconds=1))


def format_range(start, end):
    last = end - timedelta(days=1)
    return f"{start:%b} {start.day} – {last:%b} {last.day}, {last.year}"
