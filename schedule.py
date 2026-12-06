"""Off-hours screen schedule.

`off_hours` in the config (e.g. "23:00-07:00") turns the display off during that
window and back on outside it — evaluated in the board's local time (the
timezone of the first enabled feed's agency, so e.g. a Chicago board uses CST).
Blank/absent = always on. Windows may wrap past midnight.

Used by deploy/screen_schedule.sh (run from cron on the Pi).
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore


# Manual "off until morning" (the touchscreen power panel). Holds the Unix time
# the screen may come back on. It lives in /tmp on purpose: a reboot or power
# cycle clears it, so pulling the plug always gets the normal schedule back.
OVERRIDE_PATH = Path("/tmp/transit_screen_override")


def manual_off_until() -> float | None:
    """Epoch the manual screen-off lasts until, or None if there isn't one."""
    try:
        until = float(OVERRIDE_PATH.read_text().strip())
    except (OSError, ValueError):
        return None
    if until <= time.time():
        clear_manual_off()
        return None
    return until


def set_manual_off(until: float) -> None:
    OVERRIDE_PATH.write_text(str(float(until)))


def clear_manual_off() -> None:
    try:
        OVERRIDE_PATH.unlink()
    except OSError:
        pass


def _parse_hhmm(s: str) -> int:
    """'23:00' -> minutes since midnight (0..1439). Raises ValueError if bad."""
    h, _, m = s.strip().partition(":")
    h, m = int(h), int(m or 0)
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError(f"bad time {s!r}")
    return h * 60 + m


def _board_tz(config: dict) -> str:
    """IANA timezone of the first enabled feed's agency (for local time)."""
    try:
        from renderer.themes import THEMES
    except Exception:  # noqa: BLE001
        return ""
    for feed in config.get("feeds", []):
        if feed.get("enabled"):
            theme = THEMES.get(str(feed.get("type", "")).lower())
            if theme and theme.tz:
                return theme.tz
    return ""


def screen_state(config: dict, now: datetime | None = None) -> str:
    """Return "off" if inside the configured off-hours window, else "on".

    A manual "off until morning" also reads as "off" -- but only for the live
    check (``now`` not given), so schedule maths that passes its own ``now`` is
    unaffected."""
    if now is None and manual_off_until():
        return "off"
    window = str(config.get("off_hours", "")).strip()
    if not window or "-" not in window:
        return "on"
    start_s, _, end_s = window.partition("-")
    try:
        start, end = _parse_hhmm(start_s), _parse_hhmm(end_s)
    except ValueError:
        return "on"
    if start == end:
        return "on"

    if now is None:
        tz = _board_tz(config)
        now = datetime.now(ZoneInfo(tz)) if (tz and ZoneInfo) else datetime.now()
    cur = now.hour * 60 + now.minute

    if start < end:
        off = start <= cur < end
    else:  # window wraps past midnight, e.g. 23:00-07:00
        off = cur >= start or cur < end
    return "off" if off else "on"


def next_off_epoch(config: dict, now: datetime | None = None) -> float | None:
    """Unix timestamp of the NEXT moment the screen enters off-hours, or None.

    Returns None if no off-window is configured. Evaluated in the board's local
    time (same tz as screen_state), but the return value is an absolute epoch, so
    a browser can count down to it regardless of its own timezone. If the start
    time has already passed today (or we're already inside the window), it rolls
    to the next day's start.
    """
    from datetime import timedelta
    window = str(config.get("off_hours", "")).strip()
    if not window or "-" not in window:
        return None
    start_s, _, _ = window.partition("-")
    try:
        start = _parse_hhmm(start_s)
    except ValueError:
        return None

    if now is None:
        tz = _board_tz(config)
        now = datetime.now(ZoneInfo(tz)) if (tz and ZoneInfo) else datetime.now()
    today_start = now.replace(hour=start // 60, minute=start % 60,
                              second=0, microsecond=0)
    # already at/after today's start -> aim at tomorrow's. (Inside the window
    # AFTER midnight, e.g. 3 AM in 22:00-06:00, the next start is still today's.)
    if today_start <= now:
        today_start = today_start + timedelta(days=1)
    return today_start.timestamp()


def next_on_epoch(config: dict, now: datetime | None = None) -> float | None:
    """Unix timestamp of the NEXT moment the off-hours window ENDS (the screen
    comes back on), or None if no off-window is configured."""
    from datetime import timedelta
    window = str(config.get("off_hours", "")).strip()
    if not window or "-" not in window:
        return None
    _, _, end_s = window.partition("-")
    try:
        end = _parse_hhmm(end_s)
    except ValueError:
        return None
    if now is None:
        tz = _board_tz(config)
        now = datetime.now(ZoneInfo(tz)) if (tz and ZoneInfo) else datetime.now()
    on = now.replace(hour=end // 60, minute=end % 60, second=0, microsecond=0)
    if on <= now:
        on = on + timedelta(days=1)
    return on.timestamp()


def window_labels(config: dict) -> tuple[str, str]:
    """The off-hours window as friendly clock times, e.g. ("10:00 PM", "6:00 AM")."""
    window = str(config.get("off_hours", "")).strip()
    start_s, _, end_s = window.partition("-")
    out = []
    for part in (start_s, end_s):
        try:
            m = _parse_hhmm(part)
            out.append(datetime(2000, 1, 1, m // 60, m % 60).strftime("%-I:%M %p"))
        except ValueError:
            out.append("")
    return out[0], out[1]


if __name__ == "__main__":  # quick check: prints "on"/"off"
    from appconfig import load_config
    print(screen_state(load_config()))
