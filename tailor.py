"""Evidence-grounded resume tailoring — Astra's differentiator.

Job sites match keywords. Astra matches *proof*: every requirement in a
JD is classified as proven / weak / missing based on retrieved resume
chunks, tailored bullets are built only from cited resume excerpts, and
missing skills become an honest gap list with interview-prep questions.
Nothing is added to a tailored resume that the source resume cannot cite.
"""

from __future__ import annotations

import re

from rag_store import RagStore

SKILL_TAXONOMY = [
    "python", "java", "c++", "javascript", "typescript", "react", "node",
    "fastapi", "rest api", "sql", "mysql", "postgresql", "mongodb",
    "generative ai", "llm", "prompt engineering", "agentic ai",
    "multi-agent", "rag", "embeddings", "vector database", "chromadb",
    "langchain", "langgraph", "ollama", "azure", "aws", "gcp", "docker",
    "kubernetes", "git", "github", "pandas", "scikit-learn", "machine learning",
    "deep learning", "pytorch", "tensorflow", "nlp", "data structures",
    "algorithms", "ci/cd", "mlops", "evaluation", "streamlit",
]

PROVEN_THRESHOLD = 0.18
WEAK_THRESHOLD = 0.0


def extract_jd_skills(jd_text: str) -> list[str]:
    lowered = jd_text.lower()
    found = []
    for skill in SKILL_TAXONOMY:
        pattern = r"(?<![a-z0-9])" + re.escape(skill) + r"(?![a-z0-9])"
        if re.search(pattern, lowered):
            found.append(skill)
    return list(dict.fromkeys(found))


def tailor_resume(store: RagStore, jd_text: str, resume_source: str = "resume") -> dict:
    """Classify each JD skill against retrieved resume evidence."""
    skills = extract_jd_skills(jd_text)
    proven, weak, missing = [], [], []
    for skill in skills:
        hits = [h for h in store.query(f"{skill} experience project", top_k=5)
                if h["source"] == resume_source]
        best = hits[0] if hits else None
        mentioned = bool(best and re.search(r"(?<![a-z0-9])" + re.escape(skill) + r"s?(?![a-z0-9])", best["text"].lower()))
        entry = {
            "skill": skill,
            "similarity": best["similarity"] if best else 0.0,
            "evidence": best["text"][:240] if best else None,
            "citation": ({"source": best["source"],
                          "chunk_index": best["chunk_index"]} if best else None),
        }
        if best and mentioned and best["similarity"] >= PROVEN_THRESHOLD:
            proven.append(entry)
        elif best and mentioned and best["similarity"] >= WEAK_THRESHOLD:
            weak.append(entry)
        else:
            missing.append({"skill": skill, "evidence": None, "citation": None})

    bullets = [
        f"{e['skill'].title()}: {e['evidence'].strip()} "
        f"[source: {e['citation']['source']} chunk {e['citation']['chunk_index']}]"
        for e in proven if e["evidence"]
    ]
    interview_prep = [
        f"The JD asks for {e['skill']} and your resume has no cited proof. "
        f"Prepare an honest answer: what you know, what you are building, "
        f"and how it connects to your existing work."
        for e in missing
    ] + [
        f"Your {e['skill']} evidence is weak. Prepare a concrete example "
        f"with numbers before the interview."
        for e in weak
    ]
    total = len(skills) or 1
    warning = None
    if store.count() == 0:
        warning = ("No resume indexed yet. Upload your resume in the "
                   "dashboard or POST /rag/ingest first, then re-run.")
    return {
        "warning": warning,
        "jd_skills": skills,
        "proven": proven,
        "weak": weak,
        "missing": missing,
        "evidence_coverage_pct": round(100 * len(proven) / total, 1),
        "tailored_bullets": bullets,
        "interview_prep": interview_prep,
        "honesty_note": (
            "Tailored bullets contain only claims cited from the source "
            "resume. Missing skills are reported as gaps, never added."
        ),
    }
