"""APScheduler setup for recurring tasks (weekly email report)."""
import logging
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

logger = logging.getLogger(__name__)

_scheduler = AsyncIOScheduler()
_JOB_ID = "weekly_email_report"

DAY_MAP = {
    "monday": "mon", "tuesday": "tue", "wednesday": "wed",
    "thursday": "thu", "friday": "fri", "saturday": "sat", "sunday": "sun",
}


async def _run_weekly_report():
    from db import db
    from services.email_report import send_weekly_report
    doc = await db.email_config.find_one({}, {"_id": 0})
    if not doc or not doc.get("enabled") or not doc.get("recipients"):
        logger.info("[SCHEDULER] Weekly report skipped — disabled or no recipients.")
        return
    await send_weekly_report(doc["recipients"])


def reschedule_weekly_report(config: dict):
    """Update the scheduler job when config changes."""
    if _scheduler.get_job(_JOB_ID):
        _scheduler.remove_job(_JOB_ID)

    if not config.get("enabled"):
        logger.info("[SCHEDULER] Weekly report job disabled.")
        return

    day  = DAY_MAP.get(config.get("schedule_day", "monday"), "mon")
    hour = config.get("schedule_hour", 9)
    minute = config.get("schedule_minute", 0)

    _scheduler.add_job(
        _run_weekly_report,
        CronTrigger(day_of_week=day, hour=hour, minute=minute),
        id=_JOB_ID,
        replace_existing=True,
    )
    logger.info(f"[SCHEDULER] Weekly report scheduled: {day} at {hour:02d}:{minute:02d}")


async def start_scheduler():
    """Load config from DB and start the scheduler. Called on app startup."""
    from db import db
    doc = await db.email_config.find_one({}, {"_id": 0})
    if doc and doc.get("enabled") and doc.get("recipients"):
        reschedule_weekly_report(doc)
    _scheduler.start()
    logger.info("[SCHEDULER] Started.")


def stop_scheduler():
    if _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("[SCHEDULER] Stopped.")
