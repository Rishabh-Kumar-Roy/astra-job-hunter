"""Opt-in daily scans and SMTP job alerts for the local service."""

from __future__ import annotations

from datetime import datetime
from email.message import EmailMessage
import json
import logging
import os
from pathlib import Path
import smtplib
import ssl
from threading import RLock
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.jobstores.base import JobLookupError
from apscheduler.triggers.cron import CronTrigger
from pydantic import BaseModel, Field, field_validator


LOGGER = logging.getLogger(__name__)
DEFAULT_SETTINGS_PATH = Path("automation_settings.json")


class AutomationSettings(BaseModel):
    daily_scans_enabled: bool = False
    daily_scan_time: str = "08:00"
    timezone: str = "Asia/Kolkata"
    email_alerts_enabled: bool = False
    minimum_match_score: float = Field(default=70, ge=0, le=100)

    @field_validator("daily_scan_time")
    @classmethod
    def validate_daily_scan_time(cls, value):
        try:
            datetime.strptime(value, "%H:%M")
        except ValueError as exc:
            raise ValueError("Daily scan time must use 24-hour HH:MM format.") from exc
        return value

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Timezone must be a valid IANA timezone name.") from exc
        return value


class SMTPAlertSender:
    """Send a small job-only digest through user-configured SMTP."""

    def __init__(self, environ=None, smtp_factory=None):
        self.environ = environ if environ is not None else os.environ
        self.smtp_factory = smtp_factory

    def _configuration(self):
        keys = ("JOB_HUNTER_SMTP_HOST", "JOB_HUNTER_SMTP_FROM", "JOB_HUNTER_SMTP_TO")
        if any(not self.environ.get(key) for key in keys):
            return None
        try:
            port = int(self.environ.get("JOB_HUNTER_SMTP_PORT", "587"))
        except ValueError:
            return None
        if not 1 <= port <= 65535:
            return None
        return {
            "host": self.environ["JOB_HUNTER_SMTP_HOST"],
            "port": port,
            "username": self.environ.get("JOB_HUNTER_SMTP_USERNAME"),
            "password": self.environ.get("JOB_HUNTER_SMTP_PASSWORD"),
            "sender": self.environ["JOB_HUNTER_SMTP_FROM"],
            "recipient": self.environ["JOB_HUNTER_SMTP_TO"],
            "ssl": self.environ.get("JOB_HUNTER_SMTP_SSL", "").lower() == "true" or port == 465,
        }

    @property
    def configured(self):
        return self._configuration() is not None

    def send(self, results):
        config = self._configuration()
        if config is None:
            return "configuration_missing"
        threshold_results = [
            item for item in results
            if item.get("match", {}).get("match_score") is not None
        ]
        if not threshold_results:
            return "no_matches"

        message = EmailMessage()
        message["Subject"] = f"AI Job Hunter: {len(threshold_results)} matching role(s)"
        message["From"] = config["sender"]
        message["To"] = config["recipient"]
        lines = ["Matching job listings from your local AI Job Hunter:", ""]
        for item in threshold_results:
            job = item.get("job", {})
            match = item.get("match", {})
            lines.extend([
                f"{job.get('job_title', 'Untitled role')} — {job.get('company', 'Company unavailable')}",
                f"Compatibility score: {match.get('match_score')} / 100",
                f"Source: {job.get('source_url', '')}",
                f"Apply: {job.get('application_url', '')}",
                "",
            ])
        message.set_content("\n".join(lines))

        factory = self.smtp_factory
        context = ssl.create_default_context()
        if config["ssl"]:
            factory = factory or smtplib.SMTP_SSL
            smtp = factory(config["host"], config["port"], timeout=15, context=context)
        else:
            factory = factory or smtplib.SMTP
            smtp = factory(config["host"], config["port"], timeout=15)
        with smtp as client:
            if not config["ssl"]:
                client.starttls(context=context)
            if config["username"]:
                client.login(config["username"], config["password"] or "")
            client.send_message(message)
        return "sent"


class AutomationManager:
    def __init__(self, settings_path, pipeline, local_data, mailer=None, scheduler=None):
        self.settings_path = Path(settings_path)
        self.pipeline = pipeline
        self.local_data = local_data
        self.mailer = mailer or SMTPAlertSender()
        self.scheduler = scheduler or BackgroundScheduler()
        self._lock = RLock()
        self.settings = self._load_settings()

    def _load_settings(self):
        if not self.settings_path.exists():
            return AutomationSettings()
        try:
            return AutomationSettings.model_validate_json(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            LOGGER.warning("Automation settings are invalid; using disabled defaults")
            return AutomationSettings()

    def save_settings(self, settings):
        temporary = self.settings_path.with_name(self.settings_path.name + ".tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            handle.write(settings.model_dump_json(indent=2))
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(self.settings_path)
        with self._lock:
            self.settings = settings
            if settings.daily_scans_enabled:
                if not self.scheduler.running:
                    self.scheduler.start()
                self._configure_job()
            elif self.scheduler.running:
                self.scheduler.shutdown(wait=False)
        return settings

    def start(self):
        with self._lock:
            if self.settings.daily_scans_enabled:
                if not self.scheduler.running:
                    self.scheduler.start()
                self._configure_job()

    def stop(self):
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)

    def _configure_job(self):
        if not self.scheduler.running:
            return
        try:
            self.scheduler.remove_job("daily-job-scan")
        except JobLookupError:
            pass
        if not self.settings.daily_scans_enabled:
            return
        hour, minute = map(int, self.settings.daily_scan_time.split(":"))
        self.scheduler.add_job(
            self.run_scheduled_scan,
            CronTrigger(hour=hour, minute=minute, timezone=ZoneInfo(self.settings.timezone)),
            id="daily-job-scan",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

    def status(self):
        return {
            **self.settings.model_dump(),
            "scheduler_active": bool(self.settings.daily_scans_enabled and self.scheduler.running),
            "smtp_configured": self.mailer.configured,
        }

    def after_scan(self, scan):
        if not self.settings.email_alerts_enabled:
            return "disabled"
        minimum = self.settings.minimum_match_score
        qualifying = [
            result for result in scan.get("results", [])
            if result.get("match", {}).get("match_score") is not None
            and result["match"]["match_score"] >= minimum
        ]
        if not qualifying:
            return "no_qualifying_matches"
        try:
            return self.mailer.send(qualifying)
        except Exception as exc:
            LOGGER.warning("SMTP job alert delivery failed (%s)", type(exc).__name__)
            return "delivery_failed"

    def run_scheduled_scan(self):
        try:
            candidate = self.local_data.profile()
            preferences = self.local_data.preferences()
            scan = self.pipeline.scan(candidate, preferences)
            alert_status = self.after_scan(scan)
            LOGGER.info("Scheduled job scan completed with %s result(s); email status=%s",
                        scan["result_count"], alert_status)
            return scan
        except Exception as exc:
            LOGGER.warning("Scheduled job scan failed: %s", type(exc).__name__)
            return None
