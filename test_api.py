from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import requests
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from api import create_app
from candidate_extractor import validate_candidate_profile
from job_sources import normalize_himalayas_job


class FakeSource:
    name = "Himalayas"
    last_errors = []

    def search(self, roles, country="IN"):
        return [normalize_himalayas_job({
            "title": "Python Backend Engineer",
            "companyName": "Example Co",
            "guid": "https://himalayas.app/jobs/example-2",
            "applicationLink": "https://apply.example/2?source=himalayas",
            "locationRestrictions": ["India"],
            "timezoneRestrictions": [5.5],
            "description": "Python REST APIs.",
            "pubDate": 1790000000,
        })]


class FailedSource:
    name = "UnavailableProvider"

    def search(self, roles, country="IN"):
        raise RuntimeError("synthetic provider timeout")


class BackendRequirementSource:
    name = "SyntheticBackendProvider"
    last_errors = []

    def search(self, roles, country="IN"):
        return [normalize_himalayas_job({
            "title": "Backend Engineer", "companyName": "Synthetic Co",
            "guid": "https://example.test/jobs/backend-engineer",
            "applicationLink": "https://example.test/apply/backend-engineer",
            "locationRestrictions": ["India"],
            "description": "1+ years of professional experience as a backend engineer. Python is required.",
        })]


def minimal_pdf():
    output = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.write(output)
    return output.getvalue()


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self.temporary_directory.name)
        self.profile_path = root / "candidate_profile.json"
        self.preferences_path = root / "candidate_preferences.json"
        self.database_path = root / "scans.sqlite3"
        self.automation_path = root / "automation.json"
        self.app = create_app(
            profile_path=self.profile_path,
            preferences_path=self.preferences_path,
            database_path=self.database_path,
            automation_path=self.automation_path,
            job_source=FakeSource(),
            profile_extractor=lambda _text: {"technical_skills": {"Backend": ["Python"]}},
        )
        self.client = TestClient(self.app)

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_health_and_missing_local_profile(self):
        self.assertEqual(self.client.get("/health").json()["status"], "ok")
        self.assertIn("AI Job Hunter", self.client.get("/").text)
        self.assertEqual(self.client.get("/static/app.js").status_code, 200)
        # Hosted boot seeds a safe default profile instead of 404.
        self.assertEqual(self.client.get("/candidate/profile").status_code, 200)

    def test_resume_upload_returns_reviewable_profile_without_saving(self):
        with patch("api.extract_text_from_pdf", return_value="Synthetic resume body"):
            response = self.client.post(
                "/resume/upload",
                files={"file": ("resume.pdf", minimal_pdf(), "application/pdf")},
            )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["saved"])
        self.assertEqual(response.json()["profile"]["technical_skills"], {"Backend": ["Python"]})
        # Seeded default profile exists; uploaded profile itself is not saved over it.
        self.assertTrue(self.profile_path.exists())

    def test_actual_blank_pdf_is_rejected_for_missing_readable_text(self):
        response = self.client.post(
            "/resume/upload",
            files={"file": ("blank.pdf", minimal_pdf(), "application/pdf")},
        )
        self.assertEqual(response.status_code, 422)

    def test_resume_upload_rejects_non_pdf_and_oversized_files(self):
        non_pdf = self.client.post(
            "/resume/upload", files={"file": ("resume.txt", b"text", "text/plain")}
        )
        self.assertEqual(non_pdf.status_code, 415)
        oversized = self.client.post(
            "/resume/upload",
            files={"file": ("resume.pdf", b"x" * (10 * 1024 * 1024 + 1), "application/pdf")},
        )
        self.assertEqual(oversized.status_code, 413)

    def test_invalid_pdf_and_unavailable_ollama_are_reported_safely(self):
        with patch("api.extract_text_from_pdf", side_effect=ValueError("no text")):
            invalid = self.client.post("/resume/upload", files={"file": ("resume.pdf", b"bad")})
        self.assertEqual(invalid.status_code, 422)

        app = create_app(
            profile_path=self.profile_path,
            preferences_path=self.preferences_path,
            database_path=self.database_path,
            automation_path=self.automation_path,
            profile_extractor=lambda _text: (_ for _ in ()).throw(requests.ConnectionError()),
        )
        with patch("api.extract_text_from_pdf", return_value="Resume text"):
            unavailable = TestClient(app).post(
                "/resume/upload", files={"file": ("resume.pdf", minimal_pdf())}
            )
        self.assertEqual(unavailable.status_code, 503)

    def test_ollama_timeout_and_missing_model_have_distinct_errors(self):
        with patch("api.extract_text_from_pdf", return_value="Resume text"):
            timeout_app = create_app(
                profile_path=self.profile_path, preferences_path=self.preferences_path,
                database_path=self.database_path, automation_path=self.automation_path,
                profile_extractor=lambda _text: (_ for _ in ()).throw(requests.Timeout()),
            )
            timeout = TestClient(timeout_app).post(
                "/resume/upload", files={"file": ("resume.pdf", minimal_pdf())}
            )
            response = requests.Response()
            response.status_code = 404
            response._content = b"model not found"
            missing_model_app = create_app(
                profile_path=self.profile_path, preferences_path=self.preferences_path,
                database_path=self.database_path, automation_path=self.automation_path,
                profile_extractor=lambda _text: (_ for _ in ()).throw(requests.HTTPError(response=response)),
            )
            missing = TestClient(missing_model_app).post(
                "/resume/upload", files={"file": ("resume.pdf", minimal_pdf())}
            )
        self.assertEqual(timeout.status_code, 504)
        self.assertIn("timed out", timeout.json()["detail"])
        self.assertEqual(missing.status_code, 503)
        self.assertIn("model", missing.json()["detail"])

    def test_profile_preferences_scan_and_history_endpoints(self):
        profile = {
            "technical_skills": {"Backend": ["Python", "REST APIs"]},
            "work_experience": [], "projects": [], "education": [],
        }
        saved_profile = self.client.put("/candidate/profile", json=profile)
        self.assertEqual(saved_profile.status_code, 200)
        self.assertEqual(self.client.get("/candidate/profile").json()["technical_skills"], profile["technical_skills"])

        preferences = {
            "target_roles": ["Backend Engineer"],
            "preferred_locations": ["Pune", "Bangalore"],
            "minimum_salary_lpa": 12,
            "work_mode": "Any",
        }
        saved_preferences = self.client.put("/candidate/preferences", json=preferences)
        self.assertEqual(saved_preferences.status_code, 200)
        self.assertEqual(self.client.get("/candidate/preferences").json()["minimum_salary_lpa"], 12)

        scan = self.client.post("/jobs/scan")
        self.assertEqual(scan.status_code, 200)
        self.assertEqual(scan.json()["summary"]["final_jobs_displayed"], 1)
        self.assertEqual(scan.json()["summary"]["fetched_by_source"], {"Himalayas": 1})
        scan_id = scan.json()["scan_id"]
        job_id = scan.json()["results"][0]["job"]["job_id"]
        self.assertEqual(self.client.get("/jobs").json()[0]["source"], "Himalayas")
        self.assertIn("latest_match", self.client.get(f"/jobs/{job_id}").json())
        self.assertEqual(self.client.get("/scans").json()[0]["scan_id"], scan_id)
        self.assertEqual(len(self.client.get(f"/scans/{scan_id}").json()["results"]), 1)
        self.assertEqual(self.client.get(f"/scans/{scan_id}").json()["diagnostics"]["final_jobs_displayed"], 1)

    def test_api_multi_provider_scan_records_provider_failures_and_continues(self):
        profile = {"technical_skills": {"Backend": ["Python"]}, "work_experience": [], "projects": []}
        self.client.put("/candidate/profile", json=profile)
        self.client.put("/candidate/preferences", json={"target_roles": ["Python Developer"], "work_mode": "Any"})
        app = create_app(
            profile_path=self.profile_path,
            preferences_path=self.preferences_path,
            database_path=self.database_path,
            automation_path=self.automation_path,
            job_providers=[FailedSource(), FakeSource()],
        )
        client = TestClient(app)
        scan = client.post("/jobs/scan")
        self.assertEqual(scan.status_code, 200)
        self.assertEqual(scan.json()["result_count"], 1)
        providers = {item["source"]: item["status"] for item in scan.json()["summary"]["providers"]}
        self.assertEqual(providers, {"UnavailableProvider": "failed", "Himalayas": "success"})
        self.assertEqual(scan.json()["summary"]["successful_providers"], 1)

    def test_api_does_not_turn_paraphrased_work_profile_into_source_verified_backend_experience(self):
        self.profile_path.parent.joinpath("resume.pdf").write_bytes(minimal_pdf())
        profile = {
            "technical_skills": {"Programming": ["Python"]},
            "work_experience": [{
                "job_title": "Software Engineer", "company": "Synthetic Co",
                "start_date": "Jan 2020", "end_date": "Present",
                "responsibilities": ["Built and deployed a Python backend service."],
            }],
            "projects": [],
        }
        self.profile_path.write_text(json.dumps(profile), encoding="utf-8")
        self.preferences_path.write_text(json.dumps({
            "target_roles": ["Backend Engineer"], "preferred_locations": ["Pune"],
            "work_mode": "Any",
        }), encoding="utf-8")
        app = create_app(
            profile_path=self.profile_path,
            preferences_path=self.preferences_path,
            database_path=self.database_path,
            automation_path=self.automation_path,
            job_source=BackendRequirementSource(),
        )
        with patch("api.extract_text_from_pdf", return_value=(
            "SKILLS\nPython\nWORK EXPERIENCE\nSynthetic Co\nSoftware Engineer\n"
            "Participated in engineering meetings and completed assigned tasks.\nEDUCATION\nB.Tech"
        )):
            scan = TestClient(app).post("/jobs/scan")
        self.assertEqual(scan.status_code, 200)
        payload = scan.json()
        self.assertEqual(payload["results"], [])
        match = payload["verification_results"][0]["match"]
        self.assertGreater(match["candidate_total_experience_years"], 1)
        self.assertIsNone(match["candidate_backend_experience_years"])
        self.assertEqual(match["backend_experience_status"], "insufficient_evidence")
        self.assertLessEqual(match["match_score"], 50)

    def test_invalid_preferences_are_rejected(self):
        response = self.client.put("/candidate/preferences", json={
            "target_roles": [], "preferred_locations": [],
            "minimum_salary_lpa": -1, "work_mode": "Any",
        })
        self.assertEqual(response.status_code, 422)

    def test_automation_settings_can_be_managed_without_smtp_secrets(self):
        status = self.client.get("/automation/status")
        self.assertEqual(status.status_code, 200)
        self.assertFalse(status.json()["daily_scans_enabled"])
        self.assertFalse(status.json()["email_alerts_enabled"])
        self.assertIn("smtp_configured", status.json())

        saved = self.client.put("/automation/settings", json={
            "daily_scans_enabled": True,
            "daily_scan_time": "09:15",
            "timezone": "Asia/Kolkata",
            "email_alerts_enabled": True,
            "minimum_match_score": 82,
        })
        self.assertEqual(saved.status_code, 200)
        self.assertTrue(saved.json()["daily_scans_enabled"])
        self.assertTrue(saved.json()["email_alerts_enabled"])
        self.assertNotIn("password", saved.json())

        with TestClient(self.app) as running_client:
            self.assertTrue(running_client.get("/automation/status").json()["scheduler_active"])
        self.assertFalse(self.app.state.automation.scheduler.running)

        invalid = self.client.put("/automation/settings", json={
            "daily_scans_enabled": True,
            "daily_scan_time": "99:00",
            "timezone": "Asia/Kolkata",
            "email_alerts_enabled": False,
        })
        self.assertEqual(invalid.status_code, 422)

    def test_profile_validation_fills_missing_fields_and_drops_malformed_entries(self):
        profile = validate_candidate_profile({
            "work_experience": ["bad row", {"responsibilities": "bad type"}],
            "technical_skills": {"Backend": ["Python", 42], "Invalid": "not a list"},
            "certifications": ["Cert", None],
        })
        self.assertEqual(profile["full_name"], None)
        self.assertEqual(profile["work_experience"], [{"responsibilities": []}])
        self.assertEqual(profile["technical_skills"], {"Backend": ["Python"]})
        self.assertEqual(profile["certifications"], ["Cert"])

    def test_profile_validation_moves_unknown_company_projects_out_of_employment(self):
        profile = validate_candidate_profile({
            "work_experience": [
                {"company": "Unknown", "job_title": "AI Job Hunter Project", "start_date": "Jan 2024", "end_date": "Feb 2024"},
                {"company": "Wipro", "job_title": "Project Engineer – Generative AI Pune, India", "start_date": "Jun 2025", "end_date": "Present"},
            ],
            "projects": [{"project_name": "AI Job Hunter Project", "technologies_used": ["Python"]}],
        })
        self.assertEqual(len(profile["work_experience"]), 1)
        self.assertEqual(profile["work_experience"][0]["job_title"], "Project Engineer – Generative AI")
        self.assertEqual(profile["location"], "Pune, India")
        self.assertEqual(len(profile["projects"]), 1)

    def test_profile_validation_tracks_internships_separately(self):
        profile = validate_candidate_profile({
            "work_experience": [{"company": "Acme", "job_title": "Software Intern", "start_date": "Jan 2024", "end_date": "Jun 2024"}],
            "projects": [],
        })
        self.assertEqual(profile["work_experience"], [])
        self.assertEqual(len(profile["internships"]), 1)
        self.assertEqual(profile["internships"][0]["employment_type"], "internship")

    def test_frontend_does_not_treat_missing_eligibility_as_eligible(self):
        frontend = (Path(__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('return value === "ELIGIBLE" || value === "NEEDS_VERIFICATION" || value === "INELIGIBLE"', frontend)
        self.assertIn('return value === "ELIGIBLE" || value === "NEEDS_VERIFICATION" || value === "INELIGIBLE"\n    ? value : "LEGACY_UNKNOWN"', frontend)
        self.assertNotIn('!item.match?.eligibility || item.match.eligibility === "ELIGIBLE"', frontend)


if __name__ == "__main__":
    unittest.main()
