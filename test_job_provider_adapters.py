"""Provider adapter tests using synthetic upstream payloads."""

import tempfile
import unittest
import requests

from job_sources import ArbeitnowProvider, JobicyProvider, RemotiveProvider, OfficialATSProvider, DEFAULT_OFFICIAL_ATS_BOARDS


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse(self.payload)


class PublicProviderAdapterTests(unittest.TestCase):
    def test_verified_default_inventory_is_small_and_explicit(self):
        self.assertEqual([item["board"] for item in DEFAULT_OFFICIAL_ATS_BOARDS], ["canonical", "supabase", "smart-working-solutions"])

    def test_environment_override_replaces_defaults(self):
        import os
        old = os.environ.get("AI_JOB_HUNTER_ATS_BOARDS")
        try:
            os.environ["AI_JOB_HUNTER_ATS_BOARDS"] = '[{"provider":"greenhouse","board":"example","company":"Example"}]'
            provider = OfficialATSProvider(session=FakeSession({}), cache_dir=None)
            self.assertEqual(provider.boards[0]["board"], "example")
        finally:
            if old is None: os.environ.pop("AI_JOB_HUNTER_ATS_BOARDS", None)
            else: os.environ["AI_JOB_HUNTER_ATS_BOARDS"] = old

    def test_greenhouse_adapter_preserves_full_jd_and_official_link(self):
        session = FakeSession({"jobs": [{"id": 7, "title": "Python Engineer", "absolute_url": "https://boards.greenhouse.io/acme/jobs/7", "content": "Minimum 1 year Python experience.", "location": {"name": "Remote"}}]})
        provider = OfficialATSProvider([{"provider": "greenhouse", "board": "acme", "company": "Acme"}], session=session, cache_dir=None)
        jobs = provider.search(["Python Developer"])
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["source"], "Official ATS")
        self.assertEqual(jobs[0]["application_url"], "https://boards.greenhouse.io/acme/jobs/7")
        self.assertIn("Minimum 1 year", jobs[0]["job_description"])

    def test_official_board_failure_isolated(self):
        class Offline:
            def get(self, *args, **kwargs):
                raise requests.RequestException("offline")
        provider = OfficialATSProvider([{"provider": "lever", "board": "missing"}], session=Offline(), cache_dir=None)
        self.assertEqual(provider.search([]), [])
        self.assertTrue(provider.last_errors)

    def test_lever_reconstructs_description_and_requirements_lists(self):
        session = FakeSession({"jobs": [{
            "id": "as349", "text": "Endpoint Engineer", "hostedUrl": "https://jobs.lever.co/x/as349",
            "descriptionPlain": "About the role introduction.",
            "lists": [
                {"text": "Responsibilities", "content": "<li>Build systems.</li>"},
                {"text": "Requirements", "content": "<li>Minimum 5 years professional software engineering experience.</li><li>Minimum 4 years C++17.</li>"},
                {"text": "Nice to Have", "content": "<li>Rust.</li>"},
            ], "categories": {"allLocations": ["Remote"]}
        }]})
        provider = OfficialATSProvider([{"provider": "lever", "board": "x"}], session=session, cache_dir=None)
        job = provider.search([])[0]
        self.assertIn("Responsibilities", job["job_description"])
        self.assertIn("Minimum 5 years", job["job_description"])
        self.assertIn("Nice to Have", job["job_description"])
        self.assertEqual(job["jd_completeness"]["status"], "verified_full_source")

    def test_remotive_adapter_preserves_job_listing_url_without_fabricating_apply_link(self):
        session = FakeSession({"jobs": [{
            "id": 17, "url": "https://remotive.com/remote-jobs/software-dev/python-dev-17",
            "title": "Python Developer", "company_name": "Synthetic Co",
            "candidate_required_location": "Worldwide",
            "description": "<p>Python is required.</p>", "salary": "$90k-$110k",
        }]})
        with tempfile.TemporaryDirectory() as cache:
            jobs = RemotiveProvider(session=session, cache_dir=cache).search(["Python Developer"])
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["source"], "Remotive")
        self.assertEqual(jobs[0]["source_url"], "https://remotive.com/remote-jobs/software-dev/python-dev-17")
        self.assertIsNone(jobs[0]["application_url"])
        self.assertIn("Worldwide", jobs[0]["location"])

    def test_arbeitnow_adapter_normalizes_location_types_and_apply_urls(self):
        session = FakeSession({"data": [{
            "slug": "python-role", "url": "https://www.arbeitnow.com/view/python-role",
            "title": "Python Developer", "company_name": "Synthetic Co",
            "location": "Remote", "remote": True, "description": "Python is required.",
            "tags": ["Python"], "job_types": ["Full-time"], "created_at": "2026-11-06",
        }], "links": {}, "meta": {}})
        with tempfile.TemporaryDirectory() as cache:
            jobs = ArbeitnowProvider(session=session, cache_dir=cache).search(["Python Developer"])
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["work_mode"], "Remote")
        self.assertEqual(jobs[0]["source_url"], "https://www.arbeitnow.com/view/python-role")
        self.assertIsNone(jobs[0]["application_url"])

    def test_jobicy_public_adapter_uses_listing_url_and_preserves_salary_currency(self):
        session = FakeSession({"success": True, "jobs": [{
            "id": 42, "url": "https://jobicy.com/jobs/python-role", "jobTitle": "Python Developer",
            "companyName": "Synthetic Co", "jobGeo": "APAC", "jobDescription": "Python required.",
            "jobIndustry": ["Engineering"], "jobType": ["Full-Time"], "jobLevel": "Mid-level",
            "salaryMin": 90000, "salaryMax": 120000, "salaryCurrency": "USD", "salaryPeriod": "yearly",
        }]})
        with tempfile.TemporaryDirectory() as cache:
            jobs = JobicyProvider(session=session, cache_dir=cache).search(["Python Developer"])
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["source"], "Jobicy")
        self.assertEqual(jobs[0]["source_url"], "https://jobicy.com/jobs/python-role")
        self.assertIsNone(jobs[0]["application_url"])
        self.assertEqual(jobs[0]["salary_currency"], "USD")
        self.assertIsNone(jobs[0]["minimum_salary_lpa"])
        self.assertEqual(jobs[0]["seniority"], ["Mid-level"])

    def test_remotive_cache_prevents_repeated_requests_within_provider_window(self):
        session = FakeSession({"jobs": [{
            "id": 17, "url": "https://remotive.com/remote-jobs/software-dev/python-dev-17",
            "title": "Python Developer", "company_name": "Synthetic Co",
            "candidate_required_location": "Worldwide", "description": "Python required.",
        }]})
        with tempfile.TemporaryDirectory() as cache:
            provider = RemotiveProvider(session=session, cache_dir=cache)
            first = provider.search(["Python Developer"])
            self.assertFalse(provider.last_cache_hit)
            second = provider.search(["Python Developer"])
        self.assertEqual(len(first), len(second))
        self.assertTrue(provider.last_cache_hit)
        self.assertEqual(len(session.calls), 1)


if __name__ == "__main__":
    unittest.main()
