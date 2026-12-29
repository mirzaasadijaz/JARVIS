"""@tool set_alarm, schedule_reminder, list_reminders, cancel_reminder.

Alarms and reminders are rows in data/reminders.db, so they survive a restart and
every running part of Jarvis (voice, server, terminal) sees the same list. Each part
checks for due rows every few seconds, and a row is claimed before it is announced,
so it is announced once. The part that created it goes first; the others step in when
that one is no longer running. Something must be running for anything to be announced.
"""

import logging
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from langchain_core.tools import tool

from config import DATA_DIR, ensure_data_dir, settings

logger = logging.getLogger(__name__)

MAX_JOBS = 50
MAX_LABEL_CHARS = 200
CHECK_SECONDS = 2
OTHERS_WAIT_SECONDS = 15  # how long other processes leave a due row to the one that created it
LATE_SECONDS = 120  # later than this, a reminder is announced as missed and a daily alarm is skipped

DB_PATH = DATA_DIR / "reminders.db"
_process = uuid.uuid4().hex

scheduler = BackgroundScheduler(timezone=ZoneInfo(settings.timezone))


def _connect() -> sqlite3.Connection:
    ensure_data_dir()
    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.execute("PRAGMA secure_delete=ON")
    # hour and minute are only set for daily alarms. due is a Unix time.
    connection.execute(
        "CREATE TABLE IF NOT EXISTS reminders "
        "(id TEXT PRIMARY KEY, label TEXT NOT NULL, due REAL NOT NULL, hour INTEGER, minute INTEGER, created_by TEXT NOT NULL)"
    )
    try:
        DB_PATH.chmod(0o600)
    except OSError:
        pass
    return connection


def _now() -> datetime:
    return datetime.now(ZoneInfo(settings.timezone))


def _next_daily(hour: int, minute: int, after: datetime) -> datetime:
    due = after.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return due if due > after else due + timedelta(days=1)


def announce_due() -> None:
    """Announces everything that is due. The scheduler calls this every few seconds."""
    now = _now()
    stamp = now.timestamp()
    ready = []
    with closing(_connect()) as db:
        rows = db.execute(
            "SELECT id, label, due, hour, minute FROM reminders WHERE due <= ? AND (created_by = ? OR due <= ?)",
            (stamp, _process, stamp - OTHERS_WAIT_SECONDS),
        ).fetchall()
        for job_id, label, due, hour, minute in rows:
            # "AND due = ?" makes this a claim: only one process can change or delete the row.
            with db:
                if hour is None:
                    claimed = db.execute("DELETE FROM reminders WHERE id = ? AND due = ?", (job_id, due)).rowcount
                else:
                    following = _next_daily(hour, minute, now).timestamp()
                    claimed = db.execute("UPDATE reminders SET due = ? WHERE id = ? AND due = ?", (following, job_id, due)).rowcount
            late = stamp - due > LATE_SECONDS
            if claimed and not (late and hour is not None):
                when = datetime.fromtimestamp(due, now.tzinfo)
                ready.append(f"{label} (missed, it was for {when:%d %B, %H:%M})" if late else label)
    for text in ready:
        _announce(text)


def _announce(label: str) -> None:
    print(f"\nReminder: {label}", flush=True)
    try:
        from voice.audio_utils import play_pcm
        from voice.tts import SAMPLE_RATE, synthesize_speech

        play_pcm(synthesize_speech(f"Reminder: {label}"), SAMPLE_RATE)
    except Exception as exc:  # noqa: BLE001 - no speakers, no key, no network: it was still printed
        logger.warning("Could not speak a reminder: %s", type(exc).__name__)


def start() -> None:
    """Starts checking for due reminders. Safe to call twice."""
    if not scheduler.running:
        scheduler.add_job(announce_due, "interval", seconds=CHECK_SECONDS, id="announce-due", replace_existing=True, coalesce=True)
        scheduler.start()


def _save(job_id: str, label: str, due: datetime, hour: int | None = None, minute: int | None = None) -> str | None:
    """Stores one row. Returns what is wrong, or None."""
    if len(label) > MAX_LABEL_CHARS:
        return f"Error: keep the text under {MAX_LABEL_CHARS} characters."
    with closing(_connect()) as db, db:
        if db.execute("SELECT COUNT(*) FROM reminders WHERE id != ?", (job_id,)).fetchone()[0] >= MAX_JOBS:
            return f"Error: there are already {MAX_JOBS} alarms and reminders. Cancel some first."
        db.execute("INSERT OR REPLACE INTO reminders VALUES (?, ?, ?, ?, ?, ?)", (job_id, label, due.timestamp(), hour, minute, _process))
    return None


@tool
def set_alarm(hour: int, minute: int, label: str = "Alarm") -> str:
    """Set a daily recurring alarm.

    Args:
        hour: Hour in 24-hour format (0-23)
        minute: Minute (0-59)
        label: What to announce when it fires
    """
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return "Error: hour must be 0-23 and minute 0-59."
    problem = _save(f"alarm-{hour:02d}{minute:02d}-{label}", label, _next_daily(hour, minute, _now()), hour, minute)
    return problem or f"Alarm set for {hour:02d}:{minute:02d} daily: {label}"


@tool
def schedule_reminder(when: str, message: str) -> str:
    """Schedule a one-time reminder.

    Args:
        when: ISO 8601 datetime in the user's time zone, e.g. "2026-09-10T14:30:00"
        message: What to announce
    """
    try:
        run_date = datetime.fromisoformat(when)
    except ValueError:
        return "Error: 'when' must look like 2026-09-10T14:30:00."
    zone = ZoneInfo(settings.timezone)
    run_date = run_date.replace(tzinfo=zone) if run_date.tzinfo is None else run_date.astimezone(zone)
    if run_date <= _now():
        return f"Error: {run_date.isoformat()} is in the past."
    problem = _save(f"reminder-{run_date.isoformat()}-{message[:20]}", message, run_date)
    return problem or f"Reminder set for {run_date.isoformat()}: {message}"


@tool
def list_reminders() -> str:
    """List all upcoming alarms and reminders."""
    with closing(_connect()) as db:
        rows = db.execute("SELECT id, due FROM reminders ORDER BY due").fetchall()
    if not rows:
        return "No upcoming alarms or reminders."
    zone = ZoneInfo(settings.timezone)
    return "\n".join(f"- {job_id}: next run {datetime.fromtimestamp(due, zone):%Y-%m-%d %H:%M %Z}" for job_id, due in rows)


@tool
def cancel_reminder(job_id: str) -> str:
    """Cancel an alarm or reminder by its ID (see list_reminders for IDs)."""
    with closing(_connect()) as db, db:
        found = db.execute("DELETE FROM reminders WHERE id = ?", (job_id,)).rowcount
    return f"Cancelled: {job_id}" if found else f"No alarm or reminder has the id {job_id}."
