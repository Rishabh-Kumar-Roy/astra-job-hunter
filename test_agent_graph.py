import tempfile
import unittest

from agent_graph import run_agent
from rag_store import RagStore
from test_tailor import JD, RESUME


class AgentGraphTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = RagStore(path=self.tmp.name)
        self.store.ingest("resume", RESUME, {"kind": "resume"})

    def tearDown(self):
        self.tmp.cleanup()

    def test_graph_end_to_end_with_gaps(self):
        report = run_agent(self.store, JD)
        self.assertIn("kubernetes", report["missing_skills"])
        self.assertTrue(report["learning_plan"])
        self.assertTrue(report["tailored_bullets"])
        self.assertLess(report["evidence_coverage_pct"], 100)

    def test_graph_no_gap_path_skips_learning_plan(self):
        report = run_agent(self.store, "Python developer with SQL and Git experience needed for backend work.")
        self.assertEqual(report["missing_skills"], [])
        self.assertEqual(report["learning_plan"], [])


if __name__ == "__main__":
    unittest.main()
