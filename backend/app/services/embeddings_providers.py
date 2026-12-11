"""Embedding provider abstraction (REAL_INTELLIGENCE_CONTRACT.md).

Providers (selected via ``EMBEDDINGS_PROVIDER``):
- ``local`` (default): genuine latent-semantic embeddings. Text is normalized
  (lowercased, multi-word synonyms collapsed to a canonical token, stemmed),
  vectorized as TF-IDF over unigrams+bigrams (vocab capped at 4000), then
  projected with Truncated SVD (numpy, dim 256). State is fitted lazily over
  the tenant corpus, cached per process keyed by ``(org_id, corpus_hash)``
  and persisted under ``STORAGE_PATH/embeddings/local-lsa-<hash>.npz``.
  Label: ``local-lsa-v1``. Requires numpy; a missing numpy raises a clear
  error (never a silent fallback).
- ``openai``: real ``POST {base}/embeddings`` via httpx. Model from
  ``EMBEDDINGS_MODEL`` (default ``text-embedding-3-small``), key from
  ``EMBEDDINGS_API_KEY`` or ``OPENAI_API_KEY``. Label ``openai-<model>``.
- ``hash``: deterministic blake2b hash embedder (existing behaviour, wrapped
  for tests). TESTING FALLBACK ONLY -- never selected implicitly.

There is deliberately NO silent fallback: an unknown ``EMBEDDINGS_PROVIDER``
value raises ``ValueError``.
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import re
from typing import Any, Protocol

log = logging.getLogger(__name__)

LSA_VERSION = "local-lsa-v1"
LSA_DIM = 256
LSA_VOCAB_CAP = 4000

_HASH_VERSION = "hashv1"

_TOKEN_RE = re.compile(r"[a-z0-9]+")


# ---------------------------------------------------------------------------
# Text normalization: synonyms + stemming
# ---------------------------------------------------------------------------
# Canonical token -> member words/phrases. Multi-word members are collapsed
# to the canonical token before tokenization; single-word members match
# either raw or stemmed.
SYNONYM_GROUPS: dict[str, list[str]] = {
    "refund": [
        "refund", "refunds", "refunded", "refunding",
        "reimbursement", "reimbursements", "reimburse",
        "money back", "moneyback", "pay back", "payback",
        "chargeback", "chargebacks", "repayment", "repayments",
    ],
    "recruit": [
        "recruit", "recruits", "recruited", "recruiting", "recruitment",
        "recruiter", "recruiters",
        "hire", "hires", "hired", "hiring",
        "talent acquisition",
    ],
    "vacation": [
        "vacation", "vacations", "holiday", "holidays",
        "time off", "pto", "paid leave", "leave",
    ],
    "salary": [
        "salary", "salaries", "compensation", "pay", "wage", "wages",
        "remuneration", "earnings",
    ],
    "remote": [
        "remote", "telecommute", "telecommuting",
        "work from home", "working from home", "wfh",
    ],
    "computer": [
        "computer", "computers", "laptop", "laptops",
        "device", "devices", "workstation", "workstations",
    ],
    "meeting": [
        "meeting", "meetings", "standup", "standups", "sync", "syncs",
        "huddle", "huddles", "call", "calls",
    ],
    "deploy": [
        "deploy", "deploys", "deployed", "deploying", "deployment",
        "release", "releases", "released",
        "ship", "ships", "shipped", "shipping",
        "rollout", "rollouts", "launch", "launched",
    ],
    "bug": [
        "bug", "bugs", "defect", "defects",
        "issue", "issues", "error", "errors",
        "fault", "faults",
    ],
    "onboard": [
        "onboard", "onboarding", "orientation", "orientations",
        "induction", "inductions", "joiner", "joiners", "joining",
    ],
}


def _stem(word: str) -> str:
    """Tiny deterministic stemmer (plural + common verb endings only)."""
    if len(word) <= 3 or not word.isalpha():
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("ing") and len(word) > 5:
        return word[:-3]
    if word.endswith("ed") and len(word) > 4:
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _build_synonym_maps() -> tuple[list[tuple[str, str]], dict[str, str], dict[str, str]]:
    phrases: list[tuple[str, str]] = []  # (phrase, canonical), longest first
    raw: dict[str, str] = {}
    stemmed: dict[str, str] = {}
    for canonical, members in SYNONYM_GROUPS.items():
        canon = _stem(canonical)
        for member in members:
            m = member.lower().strip()
            if " " in m:
                phrases.append((m, canon))
            else:
                raw[m] = canon
                stemmed.setdefault(_stem(m), canon)
        stemmed.setdefault(canon, canon)
    phrases.sort(key=lambda item: -len(item[0]))
    return phrases, raw, stemmed


_PHRASES, _RAW_MEMBERS, _STEM_MEMBERS = _build_synonym_maps()


def analyze(text: str) -> list[str]:
    """Normalize ``text`` to canonical tokens (synonyms + stems, +bigrams)."""
    lowered = (text or "").lower()
    for phrase, canon in _PHRASES:
        if phrase in lowered:
            lowered = lowered.replace(phrase, " " + canon + " ")
    tokens: list[str] = []
    for tok in _TOKEN_RE.findall(lowered):
        if tok in _RAW_MEMBERS:
            tokens.append(_RAW_MEMBERS[tok])
            continue
        stemmed = _stem(tok)
        tokens.append(_STEM_MEMBERS.get(stemmed, stemmed))
    out = list(tokens)
    for a, b in zip(tokens, tokens[1:]):
        out.append(a + " " + b)
    return out


def corpus_hash(texts: list[str]) -> str:
    h = hashlib.sha256()
    for t in texts:
        h.update((t or "").encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()[:32]


def _require_numpy() -> Any:
    try:
        import numpy  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "The 'local' embedding provider requires numpy, which is not "
            "installed. Install numpy or set EMBEDDINGS_PROVIDER=hash "
            "(testing only) / openai."
        ) from exc
    return numpy


def _storage_dir() -> str:
    return os.path.join(os.getenv("STORAGE_PATH", "./storage"), "embeddings")


# ---------------------------------------------------------------------------
# Protocol + implementations
# ---------------------------------------------------------------------------

class EmbeddingProvider(Protocol):
    name: str
    dim: int | None
    version: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...
    def health(self) -> dict[str, Any]: ...


class HashProvider:
    """Deterministic hash embedder. TESTING FALLBACK ONLY (explicit opt-in)."""

    name = "hash"
    version = _HASH_VERSION
    dim = 512

    def embed(self, texts: list[str]) -> list[list[float]]:
        from app.services.embeddings import embed_batch

        return [list(v) for v in embed_batch(list(texts))]

    def health(self) -> dict[str, Any]:
        return {"ok": True, "reason": "test-only deterministic hash provider"}


class LsaProvider:
    """Genuine latent-semantic (TF-IDF + Truncated SVD) embeddings, dim 256.

    ``fit(corpus)`` builds the TF-IDF vocabulary and SVD factors. ``embed``
    on an unfitted instance still works deterministically via a TF-weighted
    hash projection over the same normalized tokens (documented degraded
    mode); after ``fit`` it uses the genuine latent space.
    """

    name = "local-lsa"
    version = LSA_VERSION
    dim = LSA_DIM

    def __init__(self) -> None:
        self._vocab: list[str] | None = None
        self._index: dict[str, int] | None = None
        self._idf: list[float] | None = None
        self._components: Any = None  # (k, V) numpy array
        self._fitted_hash: str | None = None
        self._n_docs = 0

    # -- fitting ------------------------------------------------------
    @property
    def fitted(self) -> bool:
        return self._vocab is not None

    def fit(self, corpus: list[str], org_id: int | None = None) -> "LsaProvider":
        np = _require_numpy()
        texts = [t or "" for t in corpus]
        chash = corpus_hash(texts)
        snap = _LSA_PROCESS_CACHE.get((org_id, chash))
        if snap is not None:
            _restore_lsa(self, snap)
            return self
        loaded = self._load_disk(chash)
        if loaded:
            _LSA_PROCESS_CACHE[(org_id, chash)] = self._snapshot()
            return self
        if not texts:
            self._vocab, self._index, self._idf = [], {}, []
            self._components = np.zeros((0, 0), dtype=np.float64)
            self._fitted_hash, self._n_docs = chash, 0
            self._save_disk(chash)
            _LSA_PROCESS_CACHE[(org_id, chash)] = self._snapshot()
            return self
        # Document frequencies over analyzed tokens.
        df: dict[str, int] = {}
        tf_total: dict[str, float] = {}
        analyzed = [analyze(t) for t in texts]
        for toks in analyzed:
            seen: set[str] = set()
            for tok in toks:
                tf_total[tok] = tf_total.get(tok, 0.0) + 1.0
                if tok not in seen:
                    seen.add(tok)
                    df[tok] = df.get(tok, 0) + 1
        ranked = sorted(tf_total.items(), key=lambda kv: (-kv[1], kv[0]))
        vocab = [term for term, _ in ranked[:LSA_VOCAB_CAP]]
        index = {term: i for i, term in enumerate(vocab)}
        n = len(texts)
        idf = [math.log((1.0 + n) / (1.0 + df.get(term, 0))) + 1.0 for term in vocab]
        # TF-IDF matrix (sublinear tf).
        x = np.zeros((n, len(vocab)), dtype=np.float64)
        for row, toks in enumerate(analyzed):
            counts: dict[int, int] = {}
            for tok in toks:
                j = index.get(tok)
                if j is not None:
                    counts[j] = counts.get(j, 0) + 1
            for j, c in counts.items():
                x[row, j] = (1.0 + math.log(c)) * idf[j] if c > 1 else 1.0 * idf[j]
        # Truncated SVD (exact LAPACK SVD, deterministic for fixed input).
        k = min(LSA_DIM, n, len(vocab))
        if k <= 0:
            comp = np.zeros((0, len(vocab)), dtype=np.float64)
        else:
            _u, _s, vt = np.linalg.svd(x, full_matrices=False)
            comp = np.array(vt[:k, :], dtype=np.float64)
        self._vocab, self._index, self._idf = vocab, index, idf
        self._components = comp
        self._fitted_hash, self._n_docs = chash, n
        self._save_disk(chash)
        _LSA_PROCESS_CACHE[(org_id, chash)] = self._snapshot()
        return self

    # -- embedding ------------------------------------------------------
    def _tfidf_row(self, toks: list[str]) -> list[float]:
        assert self._vocab is not None and self._index is not None and self._idf is not None
        row = [0.0] * len(self._vocab)
        counts: dict[int, int] = {}
        for tok in toks:
            j = self._index.get(tok)
            if j is not None:
                counts[j] = counts.get(j, 0) + 1
        for j, c in counts.items():
            w = 1.0 + math.log(c) if c > 1 else 1.0
            row[j] = w * self._idf[j]
        return row

    def _project(self, np: Any, row: list[float]) -> list[float]:
        comp = self._components
        k = int(comp.shape[0]) if comp is not None and comp.size else 0
        if k <= 0 or not any(row):
            return [0.0] * LSA_DIM
        q = np.asarray(row, dtype=np.float64) @ comp.T  # (k,)
        vec = [float(v) for v in q]
        if len(vec) < LSA_DIM:
            vec.extend([0.0] * (LSA_DIM - len(vec)))
        else:
            vec = vec[:LSA_DIM]
        norm = math.sqrt(sum(v * v for v in vec))
        if norm <= 0.0:
            return [0.0] * LSA_DIM
        return [v / norm for v in vec]

    def _unfitted_project(self, toks: list[str]) -> list[float]:
        vec = [0.0] * LSA_DIM
        if not toks:
            return vec
        counts: dict[str, int] = {}
        for tok in toks:
            counts[tok] = counts.get(tok, 0) + 1
        for tok, c in counts.items():
            w = 1.0 + math.log(c) if c > 1 else 1.0
            idx = int.from_bytes(hashlib.blake2b(tok.encode(), digest_size=8).digest(), "big") % LSA_DIM
            vec[idx] += w
        norm = math.sqrt(sum(v * v for v in vec))
        if norm <= 0.0:
            return vec
        return [v / norm for v in vec]

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not self.fitted:
            return [self._unfitted_project(analyze(t or "")) for t in texts]
        np = _require_numpy()
        return [self._project(np, self._tfidf_row(analyze(t or ""))) for t in texts]

    def health(self) -> dict[str, Any]:
        try:
            _require_numpy()
        except RuntimeError as exc:
            return {"ok": False, "reason": str(exc)}
        state = "fitted" if self.fitted else "unfitted"
        return {"ok": True, "reason": "local LSA provider (%s)" % state}

    # -- persistence ----------------------------------------------------
    def _snapshot(self) -> dict[str, Any]:
        return {
            "vocab": list(self._vocab or []),
            "idf": list(self._idf or []),
            "components": self._components,
            "hash": self._fitted_hash,
            "n_docs": self._n_docs,
        }

    def _disk_path(self, chash: str) -> str:
        return os.path.join(_storage_dir(), "local-lsa-%s.npz" % chash)

    def _save_disk(self, chash: str) -> None:
        try:
            np = _require_numpy()
            os.makedirs(_storage_dir(), exist_ok=True)
            comp = self._components
            if comp is None:
                comp = np.zeros((0, len(self._vocab or [])), dtype=np.float64)
            np.savez(
                self._disk_path(chash),
                vocab=np.array(list(self._vocab or []), dtype=np.str_),
                idf=np.array(list(self._idf or []), dtype=np.float64),
                components=np.array(comp, dtype=np.float64),
                n_docs=np.array([self._n_docs], dtype=np.int64),
            )
        except Exception as exc:  # disk persistence is best-effort
            log.warning("lsa: persist failed (%s)", exc)

    def _load_disk(self, chash: str) -> bool:
        try:
            np = _require_numpy()
            path = self._disk_path(chash)
            if not os.path.exists(path):
                return False
            data = np.load(path, allow_pickle=False)
            self._vocab = [str(t) for t in data["vocab"].tolist()]
            self._index = {t: i for i, t in enumerate(self._vocab)}
            self._idf = [float(v) for v in data["idf"].tolist()]
            self._components = np.array(data["components"], dtype=np.float64)
            self._n_docs = int(data["n_docs"].tolist()[0])
            self._fitted_hash = chash
            return True
        except Exception as exc:
            log.warning("lsa: load failed (%s)", exc)
            return False


_LSA_PROCESS_CACHE: dict[tuple[int | None, str], dict[str, Any]] = {}


def _restore_lsa(provider: LsaProvider, snap: dict[str, Any]) -> None:
    np = _require_numpy()
    provider._vocab = list(snap["vocab"])
    provider._index = {t: i for i, t in enumerate(provider._vocab)}
    provider._idf = list(snap["idf"])
    provider._components = np.array(snap["components"], dtype=np.float64)
    provider._fitted_hash = snap["hash"]
    provider._n_docs = int(snap["n_docs"])


class OpenAIProvider:
    """Real ``POST {base}/embeddings`` provider. Label ``openai-<model>``."""

    name = "openai"
    _KNOWN_DIMS = {
        "text-embedding-3-small": 1536,
        "text-embedding-3-large": 3072,
        "text-embedding-ada-002": 1536,
    }

    def __init__(
        self,
        model: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
    ) -> None:
        self.model = model or os.getenv("EMBEDDINGS_MODEL", "text-embedding-3-small")
        self.api_key = (
            api_key
            if api_key is not None
            else (os.getenv("EMBEDDINGS_API_KEY") or os.getenv("OPENAI_API_KEY"))
        )
        base = (
            base_url
            or os.getenv("EMBEDDINGS_BASE_URL")
            or os.getenv("OPENAI_BASE_URL")
            or "https://api.openai.com/v1"
        )
        self.base_url = base.rstrip("/")
        self._dim = self._KNOWN_DIMS.get(self.model)

    @property
    def version(self) -> str:
        return "openai-%s" % self.model

    @property
    def dim(self) -> int | None:
        return self._dim

    @property
    def label(self) -> str:
        return self.version

    def health(self) -> dict[str, Any]:
        if not self.api_key:
            return {
                "ok": False,
                "reason": (
                    "OpenAI embeddings unavailable: set EMBEDDINGS_API_KEY "
                    "(or OPENAI_API_KEY) and optionally EMBEDDINGS_MODEL "
                    "(default text-embedding-3-small)."
                ),
            }
        return {"ok": True, "reason": "configured model %s" % self.model}

    def embed(self, texts: list[str]) -> list[list[float]]:
        status = self.health()
        if not status["ok"]:
            raise RuntimeError(status["reason"])
        try:
            import httpx
        except ImportError as exc:
            raise RuntimeError("httpx is required for the openai embedding provider") from exc
        out: list[list[float]] = []
        for i in range(0, len(texts), 64):
            batch = [(t or "") for t in texts[i : i + 64]]
            try:
                resp = httpx.post(
                    self.base_url + "/embeddings",
                    headers={"Authorization": "Bearer %s" % self.api_key},
                    json={"model": self.model, "input": batch},
                    timeout=30.0,
                )
            except Exception as exc:
                raise RuntimeError("OpenAI embeddings request failed: %s" % exc) from exc
            if resp.status_code >= 400:
                raise RuntimeError(
                    "OpenAI embeddings error %d: %s" % (resp.status_code, resp.text[:500])
                )
            try:
                payload = resp.json()
                items = sorted(payload.get("data", []), key=lambda d: d.get("index", 0))
                out.extend([list(d["embedding"]) for d in items])
            except Exception as exc:
                raise RuntimeError("OpenAI embeddings: bad response payload (%s)" % exc) from exc
        if len(out) != len(texts):
            raise RuntimeError(
                "OpenAI embeddings: expected %d vectors, got %d" % (len(texts), len(out))
            )
        return out


HashProvider.label = "hashv1"  # type: ignore[attr-defined]
LsaProvider.label = LSA_VERSION  # type: ignore[attr-defined]


def get_embedding_provider(name: str | None = None) -> EmbeddingProvider:
    """Factory from ``EMBEDDINGS_PROVIDER`` (default ``local``). No fallback."""
    key = (name if name is not None else os.getenv("EMBEDDINGS_PROVIDER", "local")).strip().lower()
    if key == "local":
        return LsaProvider()
    if key == "hash":
        log.warning("embeddings: 'hash' provider is a TESTING fallback only")
        return HashProvider()
    if key == "openai":
        return OpenAIProvider()
    raise ValueError(
        "Unknown EMBEDDINGS_PROVIDER=%r (expected 'local', 'openai' or 'hash')." % key
    )


__all__ = [
    "LSA_DIM",
    "LSA_VOCAB_CAP",
    "LSA_VERSION",
    "SYNONYM_GROUPS",
    "EmbeddingProvider",
    "HashProvider",
    "LsaProvider",
    "OpenAIProvider",
    "analyze",
    "corpus_hash",
    "get_embedding_provider",
]
