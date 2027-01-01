"""Offline evaluation: retrieval hit-rate + tailoring honesty checks.

Run: python evaluate.py
Prints a small table; numbers go into the README as honest eval evidence.
"""

import tempfile

from agent_graph import run_agent
from rag_store import RagStore

RESUME = (
    "Project Engineer Generative AI at Wipro. Six-agent proof of concept "
    "in Python with Azure AI Foundry and prompt engineering. Astra uses "
    "FastAPI, Ollama LLMs, embeddings, ChromaDB and LangGraph."
)
CASES = [
    ("Python Generative AI Azure", True),
    ("FastAPI embeddings ChromaDB", True),
    ("Kubernetes Helm Terraform", False),
    ("React TypeScript frontend", False),
]
JD = "GenAI Engineer: Python, LLM, RAG, LangGraph, Docker, Kubernetes, Azure."


def main():
    store = RagStore(path=tempfile.mkdtemp())
    store.ingest("resume", RESUME, {"kind": "resume"})
    hits = 0
    for query, should_hit in CASES:
        top = store.query(query, top_k=1)[0]
        predicted = top["similarity"] >= 0.18
        ok = predicted == should_hit
        hits += ok
        print(f"{query!r}: similarity={top['similarity']} "
              f"expected_hit={should_hit} correct={ok}")
    print(f"Retrieval accuracy: {hits}/{len(CASES)}")
    report = run_agent(store, JD)
    print("Coverage %:", report["evidence_coverage_pct"])
    print("Proven:", report["proven_skills"])
    print("Missing:", report["missing_skills"])
    invented = [s for s in report["missing_skills"]
                if s in " ".join(report["tailored_bullets"]).lower()]
    print("Invented skills in bullets (must be []):", invented)


if __name__ == "__main__":
    main()
