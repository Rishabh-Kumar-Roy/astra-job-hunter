import unittest

from job_matcher import calculate_job_match, extract_candidate_skills
from skill_evidence import (
    build_resume_grounding,
    extract_skill_evidence,
    normalize_skill,
)


class SkillEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.candidate = {
            "technical_skills": {
                "Backend": ["REST APIs", "Python", "K8s"],
            },
            "work_experience": [
                {
                    "responsibilities": [
                        "Built Python services and integrated REST APIs."
                    ]
                }
            ],
            "projects": [
                {
                    "project_name": "Demo",
                    "technologies_used": ["Large Language Models (LLMs)"],
                }
            ],
        }
        self.candidate["resume_grounding"] = build_resume_grounding(
            self.candidate,
            """TECHNICAL SKILLS
REST APIs, Python, K8s
WORK EXPERIENCE
Built Python services and integrated REST APIs.
PROJECTS
Demo
Built using Large Language Models (LLMs).""",
        )

    def test_aliases_are_normalized_consistently(self):
        self.assertEqual(normalize_skill("RESTful APIs"), "rest api")
        self.assertEqual(normalize_skill("K8s"), "kubernetes")
        self.assertEqual(normalize_skill("LLMs"), "llm")
        self.assertEqual(normalize_skill("Fast API"), "fastapi")
        self.assertEqual(normalize_skill("SQL Alchemy"), "sqlalchemy")

    def test_evidence_is_deduplicated_and_preserves_all_sources(self):
        evidence = {item["skill"]: item["sources"]
                    for item in extract_skill_evidence(self.candidate)}

        self.assertEqual(extract_candidate_skills(self.candidate),
                         {"rest api", "python", "kubernetes", "llm"})
        self.assertEqual(
            {item["source"] for item in evidence["python"]},
            {"technical_skills", "work_experience"},
        )
        self.assertEqual(evidence["llm"][0]["source"], "project")

    def test_match_report_includes_resume_evidence(self):
        report = calculate_job_match(
            self.candidate,
            {"target_roles": [], "preferred_locations": [], "work_mode": "Any"},
            {
                "job_title": "Backend Engineer",
                "job_description": "Mandatory skills: REST API and LLM.",
                "required_skills": ["RESTful API", "LLM"],
            },
        )

        self.assertEqual(report["matched_skills"], ["llm", "rest api"])
        self.assertIn("skill_evidence", report)
        self.assertEqual(report["skill_evidence"]["llm"][0]["source"], "project")
        self.assertEqual(report["missing_skills"], [])


if __name__ == "__main__":
    unittest.main()
