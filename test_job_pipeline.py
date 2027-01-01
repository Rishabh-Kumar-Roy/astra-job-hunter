from pathlib import Path
import tempfile
import unittest

from datetime import date

from job_matcher import calculate_job_match, infer_experience_years
from job_sources import HimalayasJobSource, deduplicate_jobs, normalize_himalayas_job, generate_search_queries
from job_pipeline import JobScanPipeline
from scan_store import ScanStore


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeSession:
    def get(self, url, **kwargs):
        return FakeResponse({"jobs": [
            {
                "title": "Python Backend Engineer",
                "companyName": "Example Co",
                "guid": "https://himalayas.app/jobs/example-1",
                "applicationLink": "https://apply.example/1?source=himalayas",
                "locationRestrictions": ["India"],
                "timezoneRestrictions": [5.5],
                "description": "<p>Python REST APIs. 2+ years experience.</p>",
                "pubDate": 1790000000,
                "employmentType": "Full Time",
            }
        ]})


class FixedSource:
    def __init__(self, jobs):
        self.jobs = jobs

    def search(self, roles, country="IN"):
        return self.jobs


class PartiallyFailingSource(FixedSource):
    last_errors = ["one role query timed out"]


class JobPipelineTests(unittest.TestCase):
    def setUp(self):
        self.raw_job = {
            "title": "Python Backend Engineer",
            "companyName": "Example Co",
            "guid": "https://himalayas.app/jobs/example-1",
            "applicationLink": "https://apply.example/1?source=himalayas",
            "locationRestrictions": ["India"],
            "timezoneRestrictions": [5.5],
            "description": "<p>Python REST APIs. 2+ years experience.</p>",
            "pubDate": 1790000000,
            "employmentType": "Full Time",
        }

    def test_search_queries_are_profile_driven_and_bounded(self):
        queries = generate_search_queries(
            {"professional_summary": "Python backend and Generative AI engineer", "technical_skills": {"Programming": ["Python"]}},
            {"target_roles": ["GenAI Engineer", "openai"]},
        )
        self.assertLessEqual(len(queries), 6)
        self.assertIn("Python Developer", queries)
        self.assertIn("Generative AI Engineer", queries)
        self.assertNotIn("openai", [item.lower() for item in queries])

    def test_normalization_preserves_source_links_and_extracts_fields(self):
        job = normalize_himalayas_job(self.raw_job)

        self.assertEqual(job["source_url"], self.raw_job["guid"])
        self.assertEqual(job["application_url"], self.raw_job["applicationLink"])
        self.assertEqual(job["source"], "Himalayas")
        self.assertEqual(job["location"], "Remote (India)")
        self.assertEqual(job["minimum_experience"], 2)
        self.assertEqual(job["required_skills"], [])
        self.assertEqual(job["job_skills"], ["Python", "REST API"])
        self.assertNotIn("<p>", job["job_description"])

    def test_deduplication_uses_stable_source_identifiers(self):
        job = normalize_himalayas_job(self.raw_job)
        deduplicated = deduplicate_jobs([job, dict(job)])
        self.assertEqual(len(deduplicated), 1)
        self.assertEqual(deduplicated[0]["source_records"], [job["source_records"][0]])

    def test_himalayas_adapter_uses_india_search_and_normalizes_results(self):
        source = HimalayasJobSource(session=FakeSession(), request_delay=0, cache_dir=None)
        jobs = source.search(["Python Developer"], country="IN")
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["company"], "Example Co")
        self.assertEqual(jobs[0]["location_restrictions"], ["India"])

    def test_unknown_salary_does_not_reduce_score_and_scan_is_persisted(self):
        job = normalize_himalayas_job(self.raw_job)
        candidate = {"technical_skills": {"Backend": ["Python", "REST APIs"]}}
        preferences = {
            "target_roles": ["Backend Engineer"],
            "preferred_locations": ["Pune", "Bangalore"],
            "minimum_salary_lpa": 12,
            "work_mode": "Any",
        }
        direct = calculate_job_match(candidate, preferences, job)
        self.assertIsNone(direct["salary_matched"])
        self.assertNotIn("salary", direct["score_breakdown"])
        self.assertEqual(direct["location_matched"], True)

        with tempfile.TemporaryDirectory() as directory:
            store = ScanStore(Path(directory) / "scans.sqlite3")
            pipeline = JobScanPipeline(FixedSource([job, dict(job)]), store)
            scan = pipeline.scan(candidate, preferences)
            self.assertEqual(scan["result_count"], 0)
            self.assertEqual(scan["summary"]["jobs_needing_verification"], 1)
            stored = store.get_scan(scan["scan_id"])
            self.assertEqual(stored["status"], "complete")
            self.assertEqual(len(stored["results"]), 1)
            self.assertEqual(store.list_scans()[0]["scan_id"], scan["scan_id"])

    def test_partial_source_failures_are_visible_in_scan_history(self):
        job = normalize_himalayas_job(self.raw_job)
        with tempfile.TemporaryDirectory() as directory:
            store = ScanStore(Path(directory) / "scans.sqlite3")
            pipeline = JobScanPipeline(PartiallyFailingSource([job]), store)
            scan = pipeline.scan({"technical_skills": {}}, {"target_roles": ["Python"]})
            self.assertEqual(store.get_scan(scan["scan_id"])["status"], "partial")
            self.assertEqual(
                store.get_scan(scan["scan_id"])["source_errors"],
                ["one role query timed out"],
            )

    def test_experience_is_unknown_without_resume_dates(self):
        self.assertIsNone(infer_experience_years({"work_experience": []}))
        candidate = {"work_experience": [{
            "start_date": "Jan 2024", "end_date": "Dec 2024"
        }]}
        self.assertEqual(infer_experience_years(candidate, today=date(2025, 1, 1)), 1.0)

    def test_ineligible_three_year_role_is_not_saved_as_main_recommendation(self):
        job = normalize_himalayas_job({
            **self.raw_job,
            "title": "Python Developer",
            "description": "Python Developer. Minimum 3 years of professional experience. Python is required.",
            "guid": "https://himalayas.app/jobs/three-years",
        })
        candidate = {
            "technical_skills": {"Backend": ["Python"]},
            "work_experience": [{"company": "Example", "job_title": "Engineer", "start_date": "Nov 2025", "end_date": "Present", "responsibilities": []}],
        }
        with tempfile.TemporaryDirectory() as directory:
            store = ScanStore(Path(directory) / "scan.sqlite3")
            scan = JobScanPipeline(FixedSource([job]), store).scan(
                candidate, {"target_roles": ["Python Developer"], "preferred_locations": [], "work_mode": "Any"}
            )
            self.assertEqual(scan["result_count"], 0)
            self.assertEqual(scan["summary"]["ineligible_jobs"], 1)
            self.assertEqual(scan["ineligible_results"][0]["match"]["eligibility"], "INELIGIBLE")
            reloaded = store.get_scan(scan["scan_id"])
            self.assertEqual(reloaded["results"][0]["match"]["eligibility"], "INELIGIBLE")
            self.assertEqual(reloaded["eligible_results"], [])
            self.assertEqual(len(reloaded["ineligible_results"]), 1)

    def test_eligible_limit_is_applied_after_ineligible_separation(self):
        ineligible = normalize_himalayas_job({
            **self.raw_job,
            "title": "Python Developer",
            "guid": "https://himalayas.app/jobs/three-years-high-score",
            "description": "Python Developer. Minimum 3 years of professional experience. Python is required.",
        })
        eligible = normalize_himalayas_job({
            **self.raw_job,
            "title": "Junior Python Developer",
            "guid": "https://himalayas.app/jobs/entry-level",
            "description": "Python Developer. Python is required.",
        })
        candidate = {"technical_skills": {"Backend": ["Python"]}, "work_experience": [{"start_date": "Nov 2025", "end_date": "Present", "job_title": "Engineer"}]}
        with tempfile.TemporaryDirectory() as directory:
            store = ScanStore(Path(directory) / "scan.sqlite3")
            scan = JobScanPipeline(FixedSource([ineligible, eligible]), store, max_results=1).scan(
                candidate, {"target_roles": ["Python Developer"], "preferred_locations": [], "work_mode": "Any"}
            )
            self.assertEqual(scan["result_count"], 1)
            self.assertEqual(scan["results"][0]["job"]["source_id"], eligible["source_id"])
            self.assertEqual(scan["summary"]["ineligible_jobs"], 1)

    def test_scan_store_reloads_all_categories_without_promoting_legacy(self):
        def result(job_id, status=None):
            job = {"job_id": job_id, "source": "Test", "source_id": job_id,
                   "date_discovered": "2026-11-15", "application_url": f"https://apply/{job_id}"}
            match = {"match_score": 42, **({"eligibility": status} if status else {})}
            return {"job": job, "match": match}

        with tempfile.TemporaryDirectory() as directory:
            store = ScanStore(Path(directory) / "scan.sqlite3")
            scan_id = store.save_scan([
                result("eligible", "ELIGIBLE"), result("verify", "NEEDS_VERIFICATION"),
                result("ineligible", "INELIGIBLE"), result("legacy"),
            ])
            reloaded = store.get_scan(scan_id)
            self.assertEqual(reloaded["stored_result_count"], 4)
            self.assertEqual(len(reloaded["eligible_results"]), 1)
            self.assertEqual(len(reloaded["verification_results"]), 1)
            self.assertEqual(len(reloaded["ineligible_results"]), 1)
            self.assertEqual(len(reloaded["legacy_results"]), 1)
            self.assertEqual(reloaded["legacy_results"][0]["job"]["application_url"], "https://apply/legacy")


if __name__ == "__main__":
    unittest.main()
