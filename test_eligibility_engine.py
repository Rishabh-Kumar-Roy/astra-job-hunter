"""Regression tests for eligibility decisions, kept separate from compatibility scoring."""

from datetime import date
import unittest

from job_matcher import calculate_job_match
from job_sources import extract_experience_requirement, extract_role_requirements, extract_skill_requirements
from jd_requirements import extract_jd_requirements


TODAY = date(2026, 11, 14)


def candidate(skills=(), start="Jan 2025", education=()):
    return {
        "technical_skills": {"Skills": list(skills)},
        "work_experience": [{"company": "Example", "job_title": "Engineer", "start_date": start, "end_date": "Present", "responsibilities": []}],
        "education": list(education),
    }


def match(profile, description):
    skills = extract_skill_requirements(description)
    exp = extract_experience_requirement(description)
    role = {
        "job_title": "Python Engineer", "job_description": description,
        "required_skills": skills["required"], "preferred_skills": skills["preferred"],
        "other_skills": skills["other"], "job_skills": skills["required"] + skills["preferred"] + skills["other"],
        "minimum_experience": exp["minimum"], "maximum_experience": exp["maximum"],
        "experience_requirement_type": exp["kind"], "experience_requirement_preferred": exp["preferred"],
        **extract_role_requirements("Python Engineer", description),
    }
    return calculate_job_match(profile, {"target_roles": ["Python Engineer"], "preferred_locations": [], "work_mode": "Any"}, role, today=TODAY)


class EligibilityTests(unittest.TestCase):
    def test_must_have_agent_qualifications_are_extracted(self):
        result = extract_jd_requirements(
            "Agent Engineer",
            "Qualifications Must-Have Experience shipping agents used by real users. "
            "Ability to assess agent performance improvements. Knowledge of cloud sandboxes."
        )
        self.assertIn("Production Agent Deployment", result["mandatory_skills"])
        self.assertIn("Agent Evaluation", result["mandatory_skills"])
        self.assertIn("Cloud Sandboxes", result["mandatory_skills"])

    def test_missing_mandatory_skill_needs_verification(self):
        report = match(candidate(["Python"]), "Must have Python and Kubernetes.")
        self.assertEqual(report["eligibility"], "NEEDS_VERIFICATION")
        self.assertEqual(report["unverified_mandatory_requirements"][0]["requirement_name"], "kubernetes")

    def test_known_experience_shortfall_is_ineligible(self):
        report = match(candidate(["Python"], start="Jan 2025"), "Minimum 3 years of professional experience. Must have Python.")
        self.assertEqual(report["experience_status"], "does_not_meet")
        self.assertEqual(report["eligibility"], "INELIGIBLE")

    def test_total_tenure_does_not_satisfy_skill_specific_experience(self):
        profile = candidate(["Python"], start="Jan 2020")
        report = match(profile, "3+ years of professional Python experience required.")
        self.assertEqual(report["experience_scope"], "skill:python")
        self.assertIsNone(report["candidate_backend_experience_years"])
        self.assertEqual(report["experience_status"], "insufficient_evidence")
        self.assertEqual(report["eligibility"], "NEEDS_VERIFICATION")

    def test_mandatory_phd_mismatch_is_ineligible(self):
        report = match(candidate(["Python"], education=[{"degree": "B.Tech in Computer Science", "graduation_year": "2025"}]), "Must have PhD in a technical field.")
        self.assertEqual(report["eligibility"], "INELIGIBLE")
        self.assertIn("Education", [item["requirement_name"] for item in report["failed_mandatory_requirements"]])

    def test_bachelors_requirement_is_met_by_btech(self):
        report = match(candidate(["Python"], education=[{"degree": "B.Tech in Computer Science", "graduation_year": "2025"}]), "Bachelor's degree in CS or related field required.")
        self.assertEqual(report["eligibility"], "ELIGIBLE")

    def test_recent_graduate_is_not_rejected_from_intern_role(self):
        report = match(candidate(["Python"], education=[{"degree": "B.Tech Computer Science", "graduation_year": "2025"}]), "Final-year students and recent graduates may apply. Must have Python.")
        self.assertEqual(report["eligibility"], "ELIGIBLE")

    def test_preferred_aws_does_not_make_job_ineligible(self):
        report = match(candidate(["Python"]), "Must-have: Python. Good-to-have: AWS.")
        self.assertNotEqual(report["eligibility"], "INELIGIBLE")
        self.assertNotIn("aws", [item["requirement_name"].lower() for item in report["eligibility_requirements"]])

    def test_good_to_have_heading_is_classified_as_preferred(self):
        requirements = extract_skill_requirements(
            "Must-have: Python, Flask, Angular, TypeScript, HTML, CSS, REST API.\nGood-to-have: AWS, DevOps, CI/CD, Flutter."
        )
        self.assertIn("AWS", requirements["preferred"])
        self.assertNotIn("AWS", requirements["required"])
        self.assertTrue({"Angular", "HTML", "CSS"}.issubset(set(requirements["required"])))

    def test_canonical_requirements_heading_and_single_letter_c_are_extracted(self):
        description = (
            "What we are looking for in you\n"
            "Programming experience in C and possibly Rust.\n"
            "Nice-to-have skills\nPython and Bash scripting ability."
        )
        parsed = extract_jd_requirements("Junior Linux Kernel Engineer", description)
        self.assertIn("C", parsed["mandatory_skills"])
        self.assertNotIn("Rust", parsed["mandatory_skills"])
        self.assertIn("Rust", parsed["preferred_skills"])
        self.assertIn("Python", parsed["preferred_skills"])

        report = match(candidate(["Python"]), description)
        self.assertEqual(report["eligibility"], "NEEDS_VERIFICATION")
        self.assertIn("c", [item["requirement_name"].lower() for item in report["unverified_mandatory_requirements"]])

    def test_django_or_flask_is_one_requirement_group(self):
        profile = candidate(["Flask"])
        report = match(profile, "Experience with Django or Flask is required.")
        self.assertEqual(report["eligibility"], "ELIGIBLE")
        self.assertTrue(any(" OR " in item["requirement_name"] for item in report["eligibility_requirements"]))


if __name__ == "__main__":
    unittest.main()
