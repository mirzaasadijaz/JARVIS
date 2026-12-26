"""@tool set_alarm, schedule_reminder, list_reminders, cancel_reminder.

Uses one shared BackgroundScheduler, started by core/agent.py. Alarms are spoken
through this computer's speakers. They live in memory only: restarting Jarvis
clears them, and each running process (voice, server, terminal) has its own.
"""

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from apscheduler.jobstores.base import JobLookupError
from apscheduler.schedulers.background import BackgroundScheduler
from langchain_core.tools import tool

from config import settings

logger = logging.getLogger(__name__)

MAX_JOBS = 50
MAX_LABEL_CHARS = 200

scheduler = BackgroundScheduler(timezone=ZoneInfo(settings.timezone))


def _announce(label: str) -> None:
    print(f"\nReminder: {label}", flush=True)
    try:
        from voice.audio_utils import play_pcm
        from voice.tts import SAMPLE_RATE, synthesize_speech

        play_pcm(synthesize_speech(f"Reminder: {label}"), SAMPLE_RATE)
    except Exception as exc:  # noqa: BLE001 - no speakers, no key, no network: it was still printed
        logger.warning("Could not speak a reminder: %s", type(exc).__name__)


def _problem(label: str) -> str | None:
    if len(label) > MAX_LABEL_CHARS:
        return f"Error: keep the text under {MAX_LABEL_CHARS} characters."
    if len(scheduler.get_jobs()) >= MAX_JOBS:
        return f"Error: there are already {MAX_JOBS} alarms and reminders. Cancel some first."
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
    if problem := _problem(label):
        return problem
    job_id = f"alarm-{hour:02d}{minute:02d}-{label}"
    scheduler.add_job(
        _announce, trigger="cron", hour=hour, minute=minute, args=[label], id=job_id, replace_existing=True
    )
    return f"Alarm set for {hour:02d}:{minute:02d} daily: {label}"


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
    if run_date <= datetime.now(zone):
        return f"Error: {run_date.isoformat()} is in the past."
    if problem := _problem(message):
        return problem
    job_id = f"reminder-{run_date.isoformat()}-{message[:20]}"
    scheduler.add_job(_announce, trigger="date", run_date=run_date, args=[message], id=job_id, replace_existing=True)
    return f"Reminder set for {run_date.isoformat()}: {message}"


@tool
def list_reminders() -> str:
    """List all upcoming alarms and reminders."""
    jobs = scheduler.get_jobs()
    if not jobs:
        return "No upcoming alarms or reminders."
    lines = [f"- {job.id}: next run {getattr(job, 'next_run_time', None) or 'when the scheduler starts'}" for job in jobs]
    return "\n".join(lines)


@tool
def cancel_reminder(job_id: str) -> str:
    """Cancel an alarm or reminder by its ID (see list_reminders for IDs)."""
    try:
        scheduler.remove_job(job_id)
    except JobLookupError:
        return f"No alarm or reminder has the id {job_id}."
    return f"Cancelled: {job_id}"
