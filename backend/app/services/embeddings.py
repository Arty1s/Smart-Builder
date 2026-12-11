"""Deterministic hash-based text embedder (no network, no model downloads).

Contract (ARCH_COMPLETION_CONTRACT.md):
- ``embed(text) -> list[float]``: 512 dims, L2-normalized float32-range values.
- Token unigrams + bigrams hashed with blake2b.
- Version const ``EMBEDDING_VERSION = "hashv1"``.
- ``embed_batch`` and ``cosine`` helpers.
- Pure: only stdlib (``math``/``hashlib``/``re``); numpy must NOT be required.

Determinism: hashing uses blake2b (stable across runs/processes), never
Python's salted ``hash()``.
"""

from __future__ import annotations

import hashlib
import math
import re

EMBEDDING_VERSION = "hashv1"

DIMENSIONS = 512

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def _terms(text: str) -> list[tuple[str, float]]:
    toks = _tokens(text)
    out: list[tuple[str, float]] = [(t, 1.0) for t in toks]
    for a, b in zip(toks, toks[1:]):
        out.append((a + " " + b, 0.5))
    return out


def _index_for(term: str) -> int:
    digest = hashlib.blake2b(term.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") % DIMENSIONS


def embed(text: str) -> list[float]:
    """Embed ``text`` into a 512-dim L2-normalized vector (list of floats)."""
    vec = [0.0] * DIMENSIONS
    if not text:
        return vec
    for term, weight in _terms(text):
        vec[_index_for(term)] += weight
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 0.0:
        return vec
    # Values fit in float32 range; stored/compared as Python floats.
    return [float(v / norm) for v in vec]


def embed_batch(texts: list[str]) -> list[list[float]]:
    """Embed a batch of texts (pure, sequential, deterministic)."""
    return [embed(t) for t in texts]


def cosine(a: list[float], b: list[float]) -> float:
    """Cosine similarity in [-1, 1]; 0.0 when either vector is zero/empty."""
    if not a or not b:
        return 0.0
    n = min(len(a), len(b))
    if n == 0:
        return 0.0
    dot = sum(a[i] * b[i] for i in range(n))
    na = math.sqrt(sum(v * v for v in a))
    nb = math.sqrt(sum(v * v for v in b))
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    sim = dot / (na * nb)
    # Clamp float noise to the valid range.
    if sim > 1.0:
        return 1.0
    if sim < -1.0:
        return -1.0
    return float(sim)


__all__ = ["DIMENSIONS", "EMBEDDING_VERSION", "cosine", "embed", "embed_batch"]
