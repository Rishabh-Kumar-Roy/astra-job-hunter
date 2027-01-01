from pathlib import Path
import tempfile
import unittest

from apscheduler.jobstores.base import JobLookupError
from automation import AutomationManager, AutomationSettings, SMTPAlertSender


class FakeMailer:
    configured = True

    def __init__(self):
        self.sent = []

    def send(self, results):
        self.sent.append(results)
        return "sent"


class FakeScheduler:
    def __init__(self):
        self.running = False
        self.jobs = {}

    def start(self):
        self.running = True

    def shutdown(self, wait=False):
        self.running = False
        self.jobs.clear()

    def remove_job(self, job_id):
        if job_id not in self.jobs:
            raise JobLookupError(job_id)
        del self.jobs[job_id]

    def add_job(self, callback, trigger, id, **kwargs):
        self.jobs[id] = (callback, trigger, kwargs)


class FakeLocalData:
    def profile(self):
        return {"technical_skills": {}}

    def preferences(self):
        return {"target_roles": ["Python Developer"]}


class FakePipeline:
    def scan(self, candidate, preferences):
        return {"scan_id": "scan", "result_count": 0, "results": []}


class FakeSMTP:
    def __init__(self, *args, **kwargs):
        self.messages = []
        self.started_tls = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def starttls(self, context=None):
        self.started_tls = True

    def login(self, username, password):
        self.credentials = (username, password)

    def send_message(self, message):
        self.messages.append(message)


class AutomationTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.settings_path = Path(self.temporary_directory.name) / "automation.json"
        self.scheduler = FakeScheduler()
        self.mailer = FakeMailer()
        self.manager = AutomationManager(
            self.settings_path, FakePipeline(), FakeLocalData(),
            mailer=self.mailer, scheduler=self.scheduler,
        )

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_automation_is_disabled_by_default(self):
        status = self.manager.status()
        self.assertFalse(status["daily_scans_enabled"])
        self.assertFalse(status["email_alerts_enabled"])
        self.assertFalse(status["scheduler_active"])
        self.assertFalse(self.scheduler.running)

    def test_daily_schedule_is_configured_and_can_be_disabled(self):
        self.manager.save_settings(AutomationSettings(
            daily_scans_enabled=True, daily_scan_time="09:30", timezone="Asia/Kolkata"
        ))
        self.assertTrue(self.scheduler.running)
        self.assertIn("daily-job-scan", self.scheduler.jobs)
        self.assertTrue(self.manager.status()["scheduler_active"])

        self.manager.save_settings(AutomationSettings())
        self.assertFalse(self.scheduler.running)
        self.assertFalse(self.manager.status()["scheduler_active"])

    def test_email_is_disabled_until_enabled_and_only_qualifying_matches_are_sent(self):
        scan = {"results": [
            {"job": {"job_title": "Low"}, "match": {"match_score": 68}},
            {"job": {"job_title": "High"}, "match": {"match_score": 85}},
            {"job": {"job_title": "Unknown"}, "match": {"match_score": None}},
        ]}
        self.assertEqual(self.manager.after_scan(scan), "disabled")
        self.assertEqual(self.mailer.sent, [])

        self.manager.save_settings(AutomationSettings(email_alerts_enabled=True, minimum_match_score=70))
        self.assertEqual(self.manager.after_scan(scan), "sent")
        self.assertEqual(len(self.mailer.sent), 1)
        self.assertEqual(len(self.mailer.sent[0]), 1)
        self.assertEqual(self.mailer.sent[0][0]["job"]["job_title"], "High")

    def test_smtp_sender_uses_configured_tls_and_only_job_details(self):
        sent = []
        def smtp_factory(*args, **kwargs):
            client = FakeSMTP(*args, **kwargs)
            sent.append(client)
            return client

        sender = SMTPAlertSender(
            environ={
                "JOB_HUNTER_SMTP_HOST": "mail.example",
                "JOB_HUNTER_SMTP_PORT": "587",
                "JOB_HUNTER_SMTP_USERNAME": "account",
                "JOB_HUNTER_SMTP_PASSWORD": "secret",
                "JOB_HUNTER_SMTP_FROM": "from@example.test",
                "JOB_HUNTER_SMTP_TO": "to@example.test",
            },
            smtp_factory=smtp_factory,
        )
        status = sender.send([{
            "job": {
                "job_title": "Backend Engineer", "company": "Example Co",
                "source_url": "https://jobs.example/role",
                "application_url": "https://apply.example/role",
            },
            "match": {"match_score": 84},
        }])
        self.assertEqual(status, "sent")
        self.assertTrue(sent[0].started_tls)
        body = sent[0].messages[0].get_content()
        self.assertIn("https://jobs.example/role", body)
        self.assertIn("https://apply.example/role", body)
        self.assertNotIn("candidate", body.lower())

    def test_smtp_sender_does_not_send_without_configuration(self):
        sender = SMTPAlertSender(environ={})
        self.assertFalse(sender.configured)
        self.assertEqual(sender.send([{}]), "configuration_missing")


if __name__ == "__main__":
    unittest.main()
