import os
import unittest
from unittest.mock import MagicMock, patch

import llm_provider


class ProviderTests(unittest.TestCase):
    def test_hashing_fallback_embeddings(self):
        with patch.object(llm_provider, "EMBED_PROVIDER", "hashing"):
            vectors, backend = llm_provider.embed_texts(["python llm", "cooking"])
        self.assertEqual(backend, "hashing-fallback")
        self.assertEqual(len(vectors), 2)
        self.assertEqual(len(vectors[0]), 384)

    def test_gemini_requires_key(self):
        with patch.object(llm_provider, "LLM_PROVIDER", "gemini"), \
             patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(llm_provider.ProviderError):
                llm_provider.generate("hello")

    def test_groq_generate_shape(self):
        fake = MagicMock()
        fake.json.return_value = {
            "choices": [{"message": {"content": "  answer  "}}]
        }
        fake.raise_for_status.return_value = None
        with patch.object(llm_provider, "LLM_PROVIDER", "groq"), \
             patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), \
             patch.object(llm_provider.requests, "post", return_value=fake) as post:
            text, backend = llm_provider.generate("prompt")
        self.assertEqual(text, "answer")
        self.assertTrue(backend.startswith("groq:"))
        self.assertIn("api.groq.com", post.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
