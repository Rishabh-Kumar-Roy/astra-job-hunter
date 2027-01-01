"""Synthetic regression coverage for strict resume-grounded matching."""

from datetime import date
import unittest

from job_matcher import calculate_job_match, infer_professional_backend_years, infer_professional_skill_years
from job_sources import extract_experience_requirement, extract_role_requirements, extract_skill_requirements
from skill_evidence import build_resume_grounding, extract_skill_evidence


TODAY = date(2026, 11, 7)


def profile(skills=(), responsibilities=(), projects=(), start="Jan 2024", end="Present", title="Software Engineer"):
    return {
        "technical_skills": {"Programming": list(skills)},
        "work_experience": [{
            "job_title": title,
            "start_date": start,
            "end_date": end,
            "responsibilities": list(responsibilities),
        }],
        "projects": list(projects),
    }


def job(title, description, required=(), preferred=(), **extra):
    role_requirements = extract_role_requirements(title, description)
    experience = extract_experience_requirement(description)
    skill_requirements = extract_skill_requirements(description)
    return {
        "job_title": title,
        "company": "Synthetic Co",
        "job_description": description,
        "required_skills": list(required) or skill_requirements["required"],
        "preferred_skills": list(preferred) or skill_requirements["preferred"],
        "other_skills": skill_requirements["other"],
        "minimum_experience": experience["minimum"],
        "maximum_experience": experience["maximum"],
        "experience_requirement_type": experience["kind"],
        "experience_requirement_preferred": experience["preferred"],
        **role_requirements,
        **extra,
    }


def preferences(role="Backend Engineer"):
    return {
        "target_roles": [role],
        "preferred_locations": ["Pune", "Bangalore"],
        "work_mode": "Any",
    }


class ResumeGroundedMatchingTests(unittest.TestCase):
    def test_python_listed_without_work_or_project_action_is_not_professional_backend_evidence(self):
        resume = profile(
            ["Python"],
            responsibilities=["Supported engineering delivery and attended design reviews."],
        )
        evidence = {item["skill"]: item for item in extract_skill_evidence(resume)}
        self.assertIn("listed", {item["evidence_level"] for item in evidence["python"]["sources"]})
        self.assertIsNone(infer_professional_skill_years(resume, "Python", today=TODAY))
        self.assertIsNone(infer_professional_backend_years(resume, today=TODAY))

    def test_python_backend_project_is_project_evidence_not_professional_experience(self):
        resume = profile(
            ["Python"],
            projects=[{
                "project_name": "Demo API",
                "technologies_used": ["Python", "FastAPI"],
                "description": "Built a Python backend service with FastAPI.",
            }],
        )
        python = next(item for item in extract_skill_evidence(resume) if item["skill"] == "python")
        self.assertIn("project", {item["evidence_level"] for item in python["sources"]})
        self.assertIsNone(infer_professional_backend_years(resume, today=TODAY))

    def test_python_used_in_professional_backend_work_has_dated_evidence(self):
        resume = profile(
            ["Python"],
            responsibilities=["Built and deployed a Python backend service and REST API."],
            start="Jan 2023",
            end="Dec 2024",
            title="Software Engineer",
        )
        self.assertGreaterEqual(infer_professional_skill_years(resume, "Python", today=TODAY), 2)
        self.assertGreaterEqual(infer_professional_backend_years(resume, today=TODAY), 2)

    def test_pdf_grounding_requires_a_verbatim_source_quote_for_professional_evidence(self):
        resume = profile(
            ["Python"],
            responsibilities=["Built and deployed a Python backend service."],
            start="Jan 2023", end="Dec 2024",
            title="Software Engineer",
        )
        grounded = build_resume_grounding(resume, "EXPERIENCE\nSynthetic Co · Software Engineer\nBuilt and deployed a Python backend service.\nEDUCATION\nBSc")
        resume["resume_grounding"] = grounded
        self.assertEqual(grounded["professional_skills"]["python"][0]["quote"], "Built and deployed a Python backend service.")
        self.assertGreaterEqual(infer_professional_skill_years(resume, "Python", today=TODAY), 2)
        resume["resume_grounding"] = {"listed_skills": ["python"], "professional_skills": {}, "professional_backend_evidence": [], "project_skills": {}}
        self.assertIsNone(infer_professional_skill_years(resume, "Python", today=TODAY))
        self.assertIsNone(infer_professional_backend_years(resume, today=TODAY))

    def test_java_listed_without_professional_use_is_not_pro_experience(self):
        resume = profile(["Java"])
        self.assertIsNone(infer_professional_skill_years(resume, "Java", today=TODAY))
        report = calculate_job_match(
            resume,
            preferences(),
            job("Backend Engineer", "Professional Java experience required.", required=["Java"],
                professional_experience_skills=["java"]),
            today=TODAY,
        )
        self.assertEqual(report["skill_requirement_details"][0]["status"], "insufficient_evidence")
        self.assertIn("java", report["listed_but_unproven_skills"])

    def test_node_absent_from_resume_is_missing_not_inferred(self):
        resume = profile(["Python"])
        report = calculate_job_match(
            resume,
            preferences(),
            job("Backend Engineer", "Node.js is required.", required=["Node.js"]),
            today=TODAY,
        )
        self.assertIn("node.js", report["missing_skills"])
        self.assertEqual(report["skill_requirement_details"][0]["status"], "does_not_meet")

    def test_model_inference_is_visible_but_never_counted_as_verified_skill(self):
        resume = profile([])
        resume["inferred_skills"] = ["Node.js"]
        report = calculate_job_match(
            resume,
            preferences(),
            job("Backend Engineer", "Node.js is required.", required=["Node.js"]),
            today=TODAY,
        )
        self.assertIn("node.js", report["inferred_skills"])
        self.assertNotIn("node.js", report["matched_skills"])
        self.assertEqual(report["skill_requirement_details"][0]["status"], "insufficient_evidence")

    def test_one_plus_backend_years_with_only_total_employment_is_insufficient(self):
        resume = profile(["Python"], start="Jan 2024")
        role = job(
            "Backend Engineer",
            "1+ years of professional experience as a backend engineer. Python is the primary language.",
            required=["Python"],
        )
        report = calculate_job_match(resume, preferences(), role, today=TODAY)
        self.assertGreater(report["candidate_total_experience_years"], 1)
        self.assertIsNone(report["candidate_backend_experience_years"])
        self.assertEqual(report["experience_status"], "insufficient_evidence")
        self.assertIsNone(report["experience_matched"])
        self.assertLessEqual(report["match_score"], 50)
        self.assertIn("backend", " ".join(item["reason"] for item in report["score_deductions"]).lower())

    def test_backend_api_experience_scope_is_not_treated_as_total_tenure(self):
        resume = profile(["Python"], start="Jan 2020")
        role = job(
            "Python API Developer",
            "2+ years of professional experience in Python backend/API development. Python is required.",
            required=["Python"],
        )
        report = calculate_job_match(resume, preferences("Python Developer"), role, today=TODAY)
        self.assertGreater(report["candidate_total_experience_years"], 2)
        self.assertEqual(report["experience_scope"], "backend")
        self.assertIsNone(report["candidate_backend_experience_years"])
        self.assertEqual(report["experience_status"], "insufficient_evidence")
        self.assertIsNone(report["experience_matched"])

    def test_mandatory_five_year_minimum_fails_when_python_evidence_is_unknown(self):
        resume = profile(["Python"], start="Nov 2025")
        role = job(
            "PySide/Python/QML/Rasa Developer",
            "Years of Experience: 5+ Years. Relevant Experience: 5 Years. "
            "Mandatory Skills: Python, PySide6, QML, Rasa.",
            required=["Python"],
        )
        report = calculate_job_match(
            resume, preferences("Python Developer"), role, today=TODAY
        )
        self.assertEqual(report["minimum_experience"], 5)
        self.assertEqual(report["candidate_total_experience_years"], 1.08)
        self.assertEqual(report["experience_status"], "does_not_meet")
        self.assertEqual(report["eligibility"], "INELIGIBLE")

    def test_equivalent_language_list_is_a_professional_alternative_group(self):
        description = (
            "1+ years of experience as a backend engineer with Python as primary language. "
            "Strong backend experience in Java, Node.js, Go, Rust, TypeScript, Python, C++ or similar."
        )
        role = job("Backend Engineer", description)
        self.assertEqual(role["required_skills"], ["python"])
        self.assertEqual(len(role["professional_experience_skill_groups"]), 1)
        self.assertEqual(
            set(role["professional_experience_skill_groups"][0]),
            {"Java", "Node.js", "Go", "Rust", "TypeScript", "Python", "C++"},
        )

    def test_must_have_and_preferred_sections_are_not_collapsed(self):
        skills = extract_skill_requirements(
            "Must-Have: Python and API development. Preferred Experience: Go."
        )
        self.assertIn("Python", skills["required"])
        self.assertIn("API Development", skills["required"])
        self.assertIn("Go", skills["preferred"])

    def test_five_plus_years_uses_total_dates_and_is_not_satisfied_by_skill_listing(self):
        resume = profile(["Python"], start="Jan 2024")
        role = job("Python Developer", "5+ years of professional experience required.", required=["Python"])
        report = calculate_job_match(resume, preferences("Python Developer"), role, today=TODAY)
        self.assertEqual(report["experience_status"], "does_not_meet")
        self.assertFalse(report["experience_matched"])
        self.assertLessEqual(report["match_score"], 55)

    def test_optional_backend_skills_do_not_become_mandatory_requirements(self):
        resume = profile(["Python"])
        role = job(
            "Python Developer",
            "Required: Python. Nice to have: Node.js, Go, Rust and FastAPI.",
        )
        report = calculate_job_match(resume, preferences("Python Developer"), role, today=TODAY)
        self.assertEqual(report["missing_required_skills"], [])
        self.assertTrue({"node.js", "go", "rust", "fastapi"}.issubset(set(report["missing_preferred_skills"])))
        self.assertIsNone(report["backend_experience_status"])

    def test_genai_role_with_resume_project_overlap_scores_well_with_evidence(self):
        resume = profile(
            ["Python", "Generative AI", "Prompt Engineering"],
            projects=[{
                "project_name": "Agent Demo",
                "technologies_used": ["Python", "LLM", "RAG", "FastAPI"],
                "description": "Built a retrieval augmented generation assistant using Python and FastAPI.",
            }],
        )
        role = job(
            "GenAI Engineer",
            "Required: Python, LLM, RAG, FastAPI. Nice to have: Kubernetes.",
        )
        report = calculate_job_match(resume, preferences("GenAI Engineer"), role, today=TODAY)
        self.assertGreaterEqual(report["match_score"], 75)
        self.assertTrue(all(report["skill_evidence"][skill] for skill in report["matched_skills"]))
        self.assertIn("project", {item["evidence_level"] for item in report["skill_evidence"]["rag"]})

    def test_senior_backend_with_weak_experience_is_capped_and_explained(self):
        resume = profile(["Python"], title="Software Engineer", start="Jan 2024")
        role = job(
            "Senior Backend Engineer",
            "5+ years professional backend engineering experience required. Strong backend experience in Python.",
            required=["Python"],
        )
        report = calculate_job_match(resume, preferences(), role, today=TODAY)
        self.assertEqual(report["backend_experience_status"], "does_not_meet")
        self.assertLessEqual(report["match_score"], 50)
        self.assertTrue(any(item["component"] in {"experience", "backend_experience"} for item in report["score_deductions"]))


if __name__ == "__main__":
    unittest.main()
