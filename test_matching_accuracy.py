"""Synthetic matching scenarios for score and requirement regressions."""

from datetime import date
import unittest

from job_matcher import calculate_job_match
from job_sources import extract_experience_requirement, extract_skill_requirements, normalize_himalayas_job


TODAY = date(2026, 11, 7)


def candidate(skills, start="Jan 2026", title="Junior Python Developer"):
    return {
        "technical_skills": {"Engineering": skills},
        "work_experience": [{
            "job_title": title,
            "start_date": start,
            "end_date": "Present",
            "responsibilities": [],
        }],
    }


def preferences(*roles):
    return {"target_roles": list(roles), "preferred_locations": [], "work_mode": "Any"}


def job(title, description, seniority=None):
    requirements = extract_skill_requirements(description)
    experience = extract_experience_requirement(description)
    return {
        "job_title": title,
        "company": "Synthetic Example",
        "job_description": description,
        "required_skills": requirements["required"],
        "preferred_skills": requirements["preferred"],
        "other_skills": requirements["other"],
        "job_skills": sorted(set(requirements["required"] + requirements["preferred"] + requirements["other"])),
        "minimum_experience": experience["minimum"],
        "maximum_experience": experience["maximum"],
        "experience_requirement_type": experience["kind"],
        "experience_requirement_preferred": experience["preferred"],
        "seniority": seniority or [],
    }


class MatchingAccuracyTests(unittest.TestCase):
    def test_a_strong_entry_level_match_scores_well(self):
        profile = candidate(["Python", "REST APIs", "FastAPI"])
        role = job(
            "Python Developer",
            "Experience: 0-1 years. Mandatory skills: Python and REST API. Nice to have: FastAPI.",
        )
        match = calculate_job_match(profile, preferences("Python Developer"), role, today=TODAY)
        self.assertEqual(match["scoring_version"], 4)
        self.assertTrue(match["experience_matched"])
        self.assertEqual(match["missing_required_skills"], [])
        self.assertGreaterEqual(match["match_score"], 80)

    def test_b_regression_five_plus_years_cannot_score_perfect(self):
        profile = candidate(["Python", "REST API", "Flask", "SQL", "FastAPI"])
        description = (
            "Experience : 5+ yrs. Python and REST API are must-have skills. "
            "Experience with Flask, SQL, and FastAPI is required."
        )
        normalized = normalize_himalayas_job({
            "title": "Python Developer", "companyName": "Synthetic Example",
            "guid": "https://example.test/jobs/python-developer",
            "applicationLink": "https://example.test/apply/python-developer",
            "description": description, "seniority": ["Senior"],
        })
        match = calculate_job_match(profile, preferences("Python Developer"), normalized, today=TODAY)
        self.assertEqual(normalized["minimum_experience"], 5)
        self.assertFalse(match["experience_matched"])
        self.assertLessEqual(match["match_score"], 75)
        self.assertTrue(any(item["component"] == "experience" for item in match["score_deductions"]))
        self.assertTrue(any(item["component"] == "experience" for item in match["score_deductions"]))
        self.assertTrue(any(item["component"] == "score_cap" for item in match["score_deductions"]))

    def test_c_senior_role_detected_from_title_and_penalized(self):
        profile = candidate(["Python"], title="Junior Python Developer")
        role = job("Python Engineer", "We are hiring a Senior Python Engineer. Minimum 6 years experience. Must have Python.")
        match = calculate_job_match(profile, preferences("Python Developer"), role, today=TODAY)
        self.assertEqual(match["job_seniority"], "senior")
        self.assertEqual(match["candidate_seniority"], "junior")
        self.assertFalse(match["seniority_matched"])
        self.assertTrue(any(item["component"] == "seniority" for item in match["score_deductions"]))

    def test_d_missing_mandatory_skills_have_a_separate_penalty(self):
        profile = candidate(["Python"])
        role = job(
            "GenAI Engineer",
            "Mandatory skills: Python, RAG, LLM and FastAPI.",
        )
        match = calculate_job_match(profile, preferences("GenAI Engineer"), role, today=TODAY)
        self.assertEqual(match["missing_required_skills"], ["fastapi", "llm", "rag"])
        self.assertLess(match["score_breakdown"]["required_skill_coverage"], match["score_weights"]["required_skill_coverage"])

    def test_e_missing_preferred_skill_is_not_a_mandatory_gap(self):
        profile = candidate(["Python", "FastAPI"])
        role = job(
            "GenAI Engineer",
            "Mandatory skills: Python and FastAPI. Nice to have: Pinecone.",
        )
        match = calculate_job_match(profile, preferences("GenAI Engineer"), role, today=TODAY)
        self.assertEqual(match["missing_required_skills"], [])
        self.assertEqual(match["preferred_skills"], ["pinecone"])
        self.assertNotIn("pinecone", match["missing_required_skills"])
        without_preferred = job("GenAI Engineer", "Mandatory skills: Python and FastAPI.")
        baseline = calculate_job_match(profile, preferences("GenAI Engineer"), without_preferred, today=TODAY)
        self.assertGreaterEqual(match["match_score"], baseline["match_score"] - 11)
        missing_mandatory = job("GenAI Engineer", "Mandatory skills: Python, FastAPI and RAG.")
        mandatory_gap = calculate_job_match(profile, preferences("GenAI Engineer"), missing_mandatory, today=TODAY)
        self.assertGreater(
            baseline["match_score"] - mandatory_gap["match_score"],
            baseline["match_score"] - match["match_score"],
        )

    def test_f_unspecified_experience_stays_unknown(self):
        profile = candidate(["Python"])
        role = job("Python Developer", "We build backend software with Python.")
        match = calculate_job_match(profile, preferences("Python Developer"), role, today=TODAY)
        self.assertIsNone(match["experience_matched"])
        self.assertIsNone(match["experience_fit"])
        self.assertNotIn("experience", match["score_breakdown"])

    def test_preferred_experience_shortfall_is_not_treated_as_mandatory_failure(self):
        profile = candidate(["Python"])
        preferred_role = job("Python Developer", "5 years of experience preferred. Must have Python.")
        mandatory_role = job("Python Developer", "Minimum 5 years of experience. Must have Python.")
        preferred_match = calculate_job_match(profile, preferences("Python Developer"), preferred_role, today=TODAY)
        mandatory_match = calculate_job_match(profile, preferences("Python Developer"), mandatory_role, today=TODAY)
        self.assertTrue(preferred_role["experience_requirement_preferred"])
        self.assertFalse(mandatory_match["experience_matched"])
        self.assertNotIn("score_cap", [item["component"] for item in preferred_match["score_deductions"]])
        self.assertIn("preferred", " ".join(item["reason"] for item in preferred_match["score_deductions"]))
        self.assertGreater(preferred_match["match_score"], mandatory_match["match_score"])

    def test_maximum_experience_is_enforced(self):
        experienced_candidate = candidate(["Python"], start="Jan 2023")
        role = job("Python Developer", "Maximum 2 years of experience. Must have Python.")
        match = calculate_job_match(experienced_candidate, preferences("Python Developer"), role, today=TODAY)
        self.assertEqual(role["maximum_experience"], 2)
        self.assertFalse(match["experience_matched"])
        self.assertLessEqual(match["match_score"], 75)

    def test_g_incomplete_description_does_not_crash_or_invent_requirements(self):
        profile = candidate(["Python"])
        role = job("Python Developer", "")
        match = calculate_job_match(profile, preferences("Python Developer"), role, today=TODAY)
        self.assertEqual(role["required_skills"], [])
        self.assertIsNone(match["experience_matched"])
        self.assertIsNotNone(match["match_score"])
        self.assertLess(match["score_coverage"], 100)
        self.assertLessEqual(match["match_score"], 60)
        self.assertTrue(any(item["component"] == "score_cap" for item in match["score_deductions"]))

    def test_h_role_mismatch_scores_below_python_target_role(self):
        profile = candidate(["Python", "FastAPI"])
        role = job(
            "Senior Java Architect",
            "Minimum 6 years of experience. Mandatory skills: Java, AWS and System Design.",
        )
        match = calculate_job_match(profile, preferences("Python Developer", "GenAI Engineer"), role, today=TODAY)
        self.assertFalse(match["role_matched"])
        self.assertFalse(match["experience_matched"])
        self.assertLess(match["match_score"], 60)

    def test_experience_parser_handles_common_ranges_preferred_and_maximum(self):
        cases = [
            ("Experience: 0-1 years", 0, 1, "range", False),
            ("Experience: 1 to 2 yrs", 1, 2, "range", False),
            ("2-3 years of experience", 2, 3, "range", False),
            ("Minimum 3-5 years experience", 3, 5, "range", False),
            ("5+ years of experience", 5, None, "minimum", False),
            ("3 years preferred", 3, None, "preferred_minimum", True),
            ("Maximum 2 years", None, 2, "maximum", False),
            ("Python development experience required", None, None, "unspecified", False),
        ]
        for text, minimum, maximum, kind, preferred in cases:
            with self.subTest(text=text):
                parsed = extract_experience_requirement(text)
                self.assertEqual(parsed["minimum"], minimum)
                self.assertEqual(parsed["maximum"], maximum)
                self.assertEqual(parsed["kind"], kind)
                self.assertEqual(parsed["preferred"], preferred)


if __name__ == "__main__":
    unittest.main()
