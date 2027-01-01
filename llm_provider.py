"""Hybrid LLM provider layer for Astra.

One interface, three backends, chosen by LLM_PROVIDER env var:
- ollama  : local model, free/private (default; strong machines)
- gemini  : Google Gemini free-tier API key (weak machines, BYOK)
- groq    : Groq free-tier API key (weak machines, BYOK)
- openai  : any OpenAI-compatible endpoint (OpenRouter etc.)

Embeddings follow the same idea via EMBED_PROVIDER (ollama|gemini|hashing).
Keys come only from environment variables, never from code.
"""

from __future__ import annotations

import hashlib
import os
import re

import numpy as np
import requests

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "").lower() or (
    "groq" if os.environ.get("GROQ_API_KEY")
    else "gemini" if os.environ.get("GEMINI_API_KEY") else "ollama")
EMBED_PROVIDER = os.environ.get("EMBED_PROVIDER", "ollama").lower()
LLM_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:1.7b")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "all-minilm")
_HASH_DIM = 384


class ProviderError(RuntimeError):
    pass


def _hash_embedding(text: str) -> list[float]:
    vec = np.zeros(_HASH_DIM, dtype=np.float64)
    for token in re.findall(r"[a-z0-9+#.]+", text.lower()):
        digest = hashlib.md5(token.encode()).digest()
        idx = int.from_bytes(digest[:4], "little") % _HASH_DIM
        vec[idx] += 1.0 if digest[4] % 2 == 0 else -1.0
    norm = np.linalg.norm(vec)
    return (vec / norm if norm else vec).tolist()


def embed_texts(texts: list[str]) -> tuple[list[list[float]], str]:
    """Embed with the configured provider; hashing is the last resort."""
    if EMBED_PROVIDER == "gemini" and os.environ.get("GEMINI_API_KEY"):
        try:
            key = os.environ["GEMINI_API_KEY"]
            vectors = []
            for text in texts:
                r = requests.post(
                    "https://generativelanguage.googleapis.com/v1beta/"
                    "models/text-embedding-004:embedContent",
                    params={"key": key},
                    json={"content": {"parts": [{"text": text}]}},
                    timeout=30,
                )
                r.raise_for_status()
                vectors.append(r.json()["embedding"]["values"])
            return vectors, "gemini:text-embedding-004"
        except Exception:
            pass
    if EMBED_PROVIDER != "hashing":
        try:
            r = requests.post(
                f"{OLLAMA_URL.rstrip('/')}/api/embed",
                json={"model": EMBED_MODEL, "input": texts},
                timeout=60,
            )
            r.raise_for_status()
            return r.json()["embeddings"], f"ollama:{EMBED_MODEL}"
        except Exception:
            pass
    return [_hash_embedding(t) for t in texts], "hashing-fallback"


def generate(prompt: str) -> tuple[str, str]:
    """Generate text with the configured provider. Raises ProviderError."""
    if LLM_PROVIDER == "gemini":
        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            raise ProviderError("GEMINI_API_KEY not set")
        model = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
        r = requests.post(
            "https://generativelanguage.googleapis.com/v1beta/"
            f"models/{model}:generateContent",
            params={"key": key},
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=60,
        )
        r.raise_for_status()
        text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
        return text.strip(), f"gemini:{model}"

    if LLM_PROVIDER in ("groq", "openai"):
        if LLM_PROVIDER == "groq":
            key = os.environ.get("GROQ_API_KEY")
            base = "https://api.groq.com/openai/v1"
            model = os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b")  # llama-3.3 removed from Groq free Aug 2026
        else:
            key = os.environ.get("OPENAI_API_KEY")
            base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
            model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
        if not key:
            raise ProviderError(f"{LLM_PROVIDER.upper()}_API_KEY not set")
        r = requests.post(
            f"{base.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": model,
                  "messages": [{"role": "user", "content": prompt}]},
            timeout=60,
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip(), \
            f"{LLM_PROVIDER}:{model}"

    # Default: local Ollama
    r = requests.post(
        f"{OLLAMA_URL.rstrip('/')}/api/generate",
        json={"model": LLM_MODEL, "prompt": prompt, "stream": False},
        timeout=120,
    )
    r.raise_for_status()
    return r.json()["response"].strip(), f"ollama:{LLM_MODEL}"
