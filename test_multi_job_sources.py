"""Synthetic tests for multi-provider fetch, relevance, and deduplication."""

from pathlib import Path
import tempfile
import unittest

from job_pipeline import JobScanPipeline
from scan_store import ScanStore


def listing(source, source_id, title="Python Developer", company="Acme", location="Remote (India)", app=None):
    url = f"https://{source.lower()}.example/jobs/{source_id}"
    return {
        "job_id": f"{source.lower()}-{source_id}",
        "source_id": source_id,
        "source": source,
        "source_url": url,
        "application_url": app,
        "job_title": title,
        "company": company,
        "location": location,
        "location_restrictions": ["India"] if "India" in location else [],
        "work_mode": "Remote" if "Remote" in location else "On-site",
        "job_description": "Python developer role. Python is required.",
        "required_skills": ["Python"],
        "preferred_skills": [],
        "other_skills": [],
        "job_skills": ["Python"],
        "minimum_experience": None,
        "maximum_experience": None,
        "employment_type": "Full Time",
        "date_discovered": "2026-11-07T00:00:00+00:00",
    }


class FakeProvider:
    def __init__(self, name, jobs=(), error=None):
        self.name = name
        self.jobs = list(jobs)
        self.error = error
        self.last_errors = []

    def search(self, roles, country="IN"):
        if self.error:
            raise RuntimeError(self.error)
        return self.jobs


class MultiSourcePipelineTests(unittest.TestCase):
    def run_pipeline(self, providers, candidate=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        store = ScanStore(Path(temporary.name) / "scan.sqlite3")
        pipeline = JobScanPipeline(providers=providers, store=store, max_results=10)
        scan = pipeline.scan(
            candidate or {"technical_skills": {"Programming": ["Python"]}},
            {"target_roles": ["Python Developer"], "preferred_locations": ["Pune", "Bangalore"], "work_mode": "Any"},
        )
        return scan, store

    def test_multiple_providers_all_contribute_status_and_counts(self):
        scan, _ = self.run_pipeline([
            FakeProvider("ProviderA", [listing("ProviderA", "a")]),
            FakeProvider("ProviderB", [listing("ProviderB", "b", company="Beta")]),
        ])
        self.assertEqual(scan["result_count"], 2)
        counts = {item["source"]: item["fetched"] for item in scan["summary"]["providers"]}
        self.assertEqual(counts, {"ProviderA": 1, "ProviderB": 1})
        self.assertEqual(scan["summary"]["duplicates_removed"], 0)

    def test_one_provider_failure_does_not_drop_successful_provider_results(self):
        scan, _ = self.run_pipeline([
            FakeProvider("BrokenProvider", error="synthetic timeout"),
            FakeProvider("HealthyProvider", [listing("HealthyProvider", "a")]),
        ])
        self.assertEqual(scan["result_count"], 1)
        statuses = {item["source"]: item["status"] for item in scan["summary"]["providers"]}
        self.assertEqual(statuses["BrokenProvider"], "failed")
        self.assertEqual(statuses["HealthyProvider"], "success")
        self.assertEqual(scan["summary"]["successful_providers"], 1)

    def test_cross_provider_duplicate_merges_source_and_application_links(self):
        scan, _ = self.run_pipeline([
            FakeProvider("ProviderA", [listing("ProviderA", "a", app="https://apply.example/a")]),
            FakeProvider("ProviderB", [listing("ProviderB", "b", app="https://apply.example/b")]),
        ])
        self.assertEqual(scan["result_count"], 1)
        self.assertEqual(scan["summary"]["duplicates_removed"], 1)
        sources = scan["results"][0]["job"]["sources"]
        self.assertEqual({item["source"] for item in sources}, {"ProviderA", "ProviderB"})
        self.assertEqual({item["application_url"] for item in sources}, {"https://apply.example/a", "https://apply.example/b"})

    def test_irrelevant_roles_are_counted_and_filtered(self):
        scan, _ = self.run_pipeline([
            FakeProvider("ProviderA", [
                listing("ProviderA", "python"),
                listing("ProviderA", "sales", title="Enterprise Sales Director", company="Sales Co"),
            ]),
        ])
        self.assertEqual(scan["summary"]["jobs_rejected_as_irrelevant"], 1)
        self.assertEqual(scan["summary"]["final_jobs_displayed"], 1)
        self.assertEqual(scan["results"][0]["job"]["job_title"], "Python Developer")

    def test_shared_resume_skill_does_not_make_unrelated_software_role_relevant(self):
        kernel = listing(
            "ProviderA",
            "kernel",
            title="Junior Linux Kernel Engineer",
        )
        kernel["job_description"] = "Develop Linux kernel features using C and Rust."
        kernel["required_skills"] = ["C", "Rust"]
        kernel["job_skills"] = ["C", "Rust", "Python"]
        scan, _ = self.run_pipeline([FakeProvider("ProviderA", [kernel])])
        self.assertEqual(scan["result_count"], 0)
        self.assertEqual(scan["summary"]["jobs_rejected_as_irrelevant"], 1)
        self.assertEqual(scan["summary"]["rejected_by_reason"]["role_not_relevant"], 1)

    def test_senior_role_is_filtered_when_candidate_level_is_clearly_junior(self):
        senior = listing("ProviderA", "senior", title="Senior Python Developer")
        senior.update({"seniority": ["Senior"]})
        scan, _ = self.run_pipeline([FakeProvider("ProviderA", [senior])], candidate={
            "technical_skills": {"Programming": ["Python"]},
            "work_experience": [{"job_title": "Software Engineer", "start_date": "Jan 2026", "end_date": "Present", "responsibilities": []}],
        })
        self.assertEqual(scan["result_count"], 0)
        self.assertEqual(scan["summary"]["rejected_by_reason"].get("seniority_mismatch"), 1)


if __name__ == "__main__":
    unittest.main()
