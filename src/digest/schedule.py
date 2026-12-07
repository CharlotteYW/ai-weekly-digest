"""Local-time scheduling on top of GitHub's UTC-only cron."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .config import Delivery

_CRON_DOW = ["1", "2", "3", "4", "5", "6", "0"]  # Monday=0 → cron 1 ... Sunday → 0


def target_datetime(cfg: Delivery, now_utc: datetime) -> datetime:
    """The most recent scheduled local datetime at or before now (in the configured timezone)."""
    tz = ZoneInfo(cfg.timezone)
    local = now_utc.astimezone(tz)
    days_back = (local.weekday() - cfg.weekday_index) % 7
    day = local.date() - timedelta(days=days_back)
    target = datetime.combine(day, cfg.local_time, tzinfo=tz)
    if target > local:
        target -= timedelta(days=7)
    return target


def is_due(cfg: Delivery, now_utc: datetime) -> bool:
    target = target_datetime(cfg, now_utc)
    return now_utc.astimezone(target.tzinfo) - target <= timedelta(hours=cfg.window_hours)


def digest_date(cfg: Delivery, now_utc: datetime, scheduled: bool = False) -> date:
    """The local date the digest is named after.

    Scheduled runs are named after the scheduled day (e.g. the Friday), even when
    GitHub starts them hours late, so every retry for the same week finds the same
    archive file and skips instead of sending twice. Manual runs use today's date.
    """
    if scheduled:
        return target_datetime(cfg, now_utc).date()
    return now_utc.astimezone(ZoneInfo(cfg.timezone)).date()


def cron_lines(cfg: Delivery, year: int | None = None) -> list[str]:
    """UTC cron lines covering the local time in both standard and daylight time."""
    year = year or datetime.now().year
    tz = ZoneInfo(cfg.timezone)
    lines: list[str] = []
    for month in (1, 7):
        day = date(year, month, 1)
        day += timedelta(days=(cfg.weekday_index - day.weekday()) % 7)
        local = datetime.combine(day, cfg.local_time, tzinfo=tz)
        utc = local.astimezone(ZoneInfo("UTC"))
        line = f"{utc.minute} {utc.hour} * * {_CRON_DOW[utc.weekday()]}"
        if line not in lines:
            lines.append(line)
    return lines
