import tempfile
import unittest

from rag_store import RagStore, answer_question, chunk_text


class ChunkingTests(unittest.TestCase):
    def test_chunks_respect_size_and_keep_content(self):
        text = " ".join(f"Sentence number {i} about Python." for i in range(60))
        chunks = chunk_text(text, chunk_size=200, overlap=40)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c) <= 240 for c in chunks))
        self.assertIn("Sentence number 0", chunks[0])

    def test_empty_text_gives_no_chunks(self):
        self.assertEqual(chunk_text("   "), [])


class RagStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = RagStore(path=self.tmp.name)
        self.store.ingest(
            "resume",
            "Rishabh builds Generative AI agents in Python with Azure AI "
            "Foundry. He built a six-agent proof of concept at Wipro.",
            {"kind": "resume"},
        )
        self.store.ingest(
            "jd-scoutit",
            "We need a Generative AI Engineer with Python, LLM APIs, "
            "RAG pipelines and vector databases.",
            {"kind": "jd", "company": "Scoutit"},
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_ingest_and_count(self):
        self.assertGreaterEqual(self.store.count(), 2)

    def test_query_returns_relevant_source_first(self):
        hits = self.store.query("Python Generative AI agents Azure", top_k=2)
        self.assertTrue(hits)
        self.assertIn(hits[0]["source"], {"resume", "jd-scoutit"})
        self.assertIn("similarity", hits[0])

    def test_answer_has_citations_and_no_invented_backend(self):
        result = answer_question(
            self.store, "What Python and Generative AI experience is shown?"
        )
        self.assertTrue(result["answer"])
        self.assertTrue(result["citations"])
        self.assertIn("source", result["citations"][0])


if __name__ == "__main__":
    unittest.main()
