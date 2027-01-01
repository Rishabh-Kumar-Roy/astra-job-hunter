import tempfile
import unittest

from rag_store import RagStore
from tailor import extract_jd_skills, tailor_resume

RESUME = (
    "Project Engineer Generative AI at Wipro. Built a six-agent proof of "
    "concept in Python using Azure AI Foundry, prompt engineering and "
    "structured JSON outputs. Astra project uses Ollama LLMs, FastAPI "
    "endpoints, embeddings and SQLite. Skills: Python, Java, SQL, Git."
)
JD = (
    "Generative AI Engineer: Python, LLM, prompt engineering, RAG, "
    "vector database, LangChain, Docker, Kubernetes, FastAPI, Azure."
)


class TailorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = RagStore(path=self.tmp.name)
        self.store.ingest("resume", RESUME, {"kind": "resume"})

    def tearDown(self):
        self.tmp.cleanup()

    def test_extract_jd_skills(self):
        skills = extract_jd_skills(JD)
        for expected in ("python", "rag", "langchain", "docker", "fastapi"):
            self.assertIn(expected, skills)

    def test_missing_skills_are_gaps_not_bullets(self):
        result = tailor_resume(self.store, JD)
        missing = {e["skill"] for e in result["missing"]}
        self.assertIn("kubernetes", missing)
        bullets = " ".join(result["tailored_bullets"]).lower()
        self.assertNotIn("kubernetes", bullets)
        self.assertTrue(result["interview_prep"])
        self.assertIn("honesty_note", result)

    def test_coverage_is_partial_and_honest(self):
        result = tailor_resume(self.store, JD)
        self.assertGreater(result["evidence_coverage_pct"], 0)
        self.assertLess(result["evidence_coverage_pct"], 100)


if __name__ == "__main__":
    unittest.main()
