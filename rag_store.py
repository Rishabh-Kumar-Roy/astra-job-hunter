"""Persistent vector store + grounded RAG answers for Astra.

Milestone 1 of the skill-gap plan: ChromaDB-backed storage of resume/JD
chunks with Ollama embeddings (all-minilm, same model semantic_matcher.py
already uses), chunking with metadata, top-k retrieval, and answers that
cite the retrieved chunks. If Ollama is unavailable, a deterministic
hashing embedder keeps ingestion/retrieval working (lower quality) and
answers fall back to extractive citations instead of an LLM generation.
"""

from __future__ import annotations

import hashlib
import os
import logging
import re

LOGGER = logging.getLogger(__name__)

import numpy as np
import requests

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "all-minilm")
LLM_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:1.7b")
CHROMA_PATH = os.environ.get("CHROMA_PATH", ".chroma")
COLLECTION = "astra_documents"
_HASH_DIM = 384


def chunk_text(text: str, chunk_size: int = 800, overlap: int = 120) -> list[str]:
    """Split text into overlapping chunks on sentence/line boundaries."""
    text = re.sub(r"\n{3,}", "\n\n", text.strip())
    if not text:
        return []
    pieces = re.split(r"(?<=[.!?])\s+|\n+", text)
    chunks, current = [], ""
    for piece in pieces:
        piece = piece.strip()
        if not piece:
            continue
        if len(current) + len(piece) + 1 <= chunk_size:
            current = f"{current} {piece}".strip()
        else:
            if current:
                chunks.append(current)
            tail = current[-overlap:] if overlap and current else ""
            current = f"{tail} {piece}".strip()[:chunk_size]
    if current:
        chunks.append(current)
    return chunks


def _hash_embedding(text: str) -> list[float]:
    """Deterministic bag-of-words hashing embedding (Ollama fallback)."""
    vec = np.zeros(_HASH_DIM, dtype=np.float64)
    for token in re.findall(r"[a-z0-9+#.]+", text.lower()):
        digest = hashlib.md5(token.encode()).digest()
        idx = int.from_bytes(digest[:4], "little") % _HASH_DIM
        vec[idx] += 1.0 if digest[4] % 2 == 0 else -1.0
    norm = np.linalg.norm(vec)
    return (vec / norm if norm else vec).tolist()


from llm_provider import embed_texts, generate


class RagStore:
    """ChromaDB collection wrapper: ingest documents, retrieve chunks."""

    def __init__(self, path: str = CHROMA_PATH):
        import chromadb

        self._client = chromadb.PersistentClient(path=path)
        self._collection = self._client.get_or_create_collection(
            COLLECTION, metadata={"hnsw:space": "cosine"}
        )

    def ingest(self, doc_id: str, text: str, metadata: dict | None = None) -> int:
        chunks = chunk_text(text)
        if not chunks:
            return 0
        vectors, backend = embed_texts(chunks)
        base = dict(metadata or {})
        base.setdefault("source", doc_id)
        base["embedding_backend"] = backend
        self._collection.upsert(
            ids=[f"{doc_id}::chunk-{i}" for i in range(len(chunks))],
            documents=chunks,
            embeddings=vectors,
            metadatas=[{**base, "chunk_index": i} for i in range(len(chunks))],
        )
        return len(chunks)

    def query(self, question: str, top_k: int = 5) -> list[dict]:
        vectors, _ = embed_texts([question])
        result = self._collection.query(
            query_embeddings=vectors, n_results=top_k,
            include=["documents", "metadatas", "distances"],
        )
        hits = []
        for doc, meta, dist in zip(
            result["documents"][0], result["metadatas"][0], result["distances"][0]
        ):
            hits.append({
                "text": doc,
                "source": meta.get("source", "unknown"),
                "chunk_index": meta.get("chunk_index"),
                "similarity": round(1.0 - float(dist), 4),
                "metadata": meta,
            })
        return hits

    def count(self) -> int:
        return self._collection.count()


def answer_question(store: RagStore, question: str, top_k: int = 5) -> dict:
    """Retrieve chunks and answer grounded in them, with citations.

    Uses the local Ollama LLM when available; otherwise returns an
    extractive answer built only from retrieved text. Never invents
    skills or facts that are not in the retrieved chunks.
    """
    hits = store.query(question, top_k=top_k)
    citations = [
        {"source": h["source"], "chunk_index": h["chunk_index"],
         "similarity": h["similarity"], "excerpt": h["text"][:240]}
        for h in hits
    ]
    if not hits:
        return {"answer": "No indexed documents match this question.",
                "citations": [], "backend": "none"}

    context = "\n\n".join(
        f"[{i + 1}] ({h['source']}) {h['text']}" for i, h in enumerate(hits)
    )
    prompt = (
        "Answer the question using ONLY the context below. Cite sources "
        "like [1], [2]. If the context does not contain the answer, say "
        "so plainly. Do not invent skills, experience, or facts.\n\n"
        f"Context:\n{context}\n\nQuestion: {question}\nAnswer:"
    )
    try:
        text, backend = generate(prompt)
        return {"answer": text, "citations": citations, "backend": backend}
    except Exception as exc:
        LOGGER.warning("LLM generate failed: %s", exc)
        extractive = " ".join(
            f"[{i + 1}] {h['text'][:280]}" for i, h in enumerate(hits[:3])
        )
        return {"answer": extractive, "citations": citations,
                "backend": "extractive-fallback", "llm_error": str(exc)[:200]}
