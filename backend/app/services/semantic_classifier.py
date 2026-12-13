"""Hybrid deterministic + semantic task classification (Phase 2, T1).

Deterministic profiling (``analyzer.analyze_profile``) always runs first and
is the source of truth.  A cheap analysis-model ``classifier`` callable --
``(prompt, context) -> dict`` with a subset of :class:`TaskProfile` fields --
is consulted ONLY when escalation triggers fire::

    confidence < 0.6 OR ambiguous markers OR >= 2 domains OR complexity >= 4

and never for cheap prompts (complexity <= 2 and a single domain), which stay
on the deterministic fast path.  With no classifier available the result
stays deterministic (``escalated=False``, ``cost_usd=0.0``).

Semantic overrides are merged conservatively
(:func:`merge_semantic_override`): capabilities/tools/flags are additive
only, complexity may rise by at most 1 (never fall), and the deterministic
primary domain is retained.  Results are cached in-process (LRU, TTL 1h, max
512 entries) keyed by ``sha256(prompt + context-hash + analyzer-version)``.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Callable, Mapping

try:  # package import (normal application path)
    from .analyzer import (
        ANALYZER_VERSION,
        CAPABILITY_ALIASES,
        KNOWN_CAPABILITIES,
        TaskAnalyzer,
    )
    from .task_profile import TaskDomain, TaskProfile
except ImportError:  # direct-file import in unit tests
    from analyzer import (  # type: ignore
        ANALYZER_VERSION,
        CAPABILITY_ALIASES,
        KNOWN_CAPABILITIES,
        TaskAnalyzer,
    )
    from task_profile import TaskDomain, TaskProfile  # type: ignore

#: Markers of vague, under-specified references.  Each distinct marker type
#: present in the prompt lowers confidence by ``AMBIGUITY_PENALTY`` and counts
#: as an escalation trigger.  Word boundaries apply (``it`` never matches
#: ``with``).
AMBIGUOUS_MARKERS: tuple[str, ...] = (
    "it",
    "this",
    "that",
    "these",
    "those",
    "something",
    "stuff",
    "thing",
    "things",
    "somehow",
    "whatever",
    "etc",
    "someone",
    "somewhere",
)

BASE_CONFIDENCE = 0.85
AMBIGUITY_PENALTY = 0.15
EXTRA_DOMAIN_PENALTY = 0.2
LONG_PROMPT_PENALTY = 0.1
LONG_PROMPT_CHARS = 600
SHORT_PROMPT_PENALTY = 0.2
SHORT_PROMPT_WORDS = 8
CONFIDENCE_ESCALATION_THRESHOLD = 0.6
MULTILINGUAL_MIN_CONFIDENCE = 0.55
MULTILINGUAL_NON_ASCII_RATIO = 0.005

CACHE_TTL_S = 3600
CACHE_MAX_ENTRIES = 512

_classifier_CACHE: "OrderedDict[str, tuple[float, Classification]]" = OrderedDict()

_ALL_DOMAINS = {d.value for d in TaskDomain}

_CAPABILITY_CANONICAL: dict[str, str] = {}
for _canonical, _aliases in CAPABILITY_ALIASES.items():
    for _alias in _aliases:
        _CAPABILITY_CANONICAL.setdefault(_alias, _canonical)
for _cap in KNOWN_CAPABILITIES:
    _CAPABILITY_CANONICAL.setdefault(_cap, _cap)


def _canonical_capability(value: str) -> str | None:
    token = re.sub(r"[^a-z0-9_]", "_", str(value).strip().lower()).strip("_")
    if token in _CAPABILITY_CANONICAL:
        return _CAPABILITY_CANONICAL[token]
    return token if token in KNOWN_CAPABILITIES else None


def _marker_present(prompt: str, marker: str) -> bool:
    return re.search(r"\b" + re.escape(marker) + r"\b", prompt, re.I) is not None


def ambiguous_markers(prompt: str) -> list[str]:
    """Distinct ambiguous marker types present in ``prompt``."""
    text = prompt or ""
    return [m for m in AMBIGUOUS_MARKERS if _marker_present(text, m)]


def is_multilingual(prompt: str) -> bool:
    """True when the non-ASCII ratio suggests non-English content."""
    text = prompt or ""
    if not text:
        return False
    non_ascii = sum(1 for ch in text if ord(ch) > 127)
    return non_ascii >= 1 and (non_ascii / max(1, len(text))) >= MULTILINGUAL_NON_ASCII_RATIO


def confidence_for(prompt: str, profile: TaskProfile) -> dict[str, Any]:
    """Deterministic confidence heuristic for a profile.

    Returns ``{"confidence", "markers", "ambiguous", "multilingual",
    "domain_count"}``.  Multilingual prompts are floored at 0.55.
    """
    text = prompt or ""
    confidence = BASE_CONFIDENCE
    markers = ambiguous_markers(text)
    confidence -= AMBIGUITY_PENALTY * len(markers)
    domains = profile.domain_count()
    confidence -= EXTRA_DOMAIN_PENALTY * max(0, domains - 1)
    if len(text) > LONG_PROMPT_CHARS:
        confidence -= LONG_PROMPT_PENALTY
    words = re.findall(r"[A-Za-z0-9']+", text)
    if len(words) < SHORT_PROMPT_WORDS and profile.primary_domain == TaskDomain.GENERAL:
        # Short prompt with no domain hit: likely under-specified.
        confidence -= SHORT_PROMPT_PENALTY
    multilingual = is_multilingual(text)
    if multilingual:
        confidence = max(confidence, MULTILINGUAL_MIN_CONFIDENCE)
    confidence = max(0.0, min(1.0, confidence))
    return {
        "confidence": round(confidence, 4),
        "markers": markers,
        "ambiguous": bool(markers),
        "multilingual": multilingual,
        "domain_count": domains,
    }


def should_escalate(prompt: str, profile: TaskProfile) -> dict[str, Any]:
    """Escalation decision for a deterministic profile (classifier-agnostic).

    Cheap prompts (complexity <= 2 and a single domain) never escalate, even
    when ambiguous markers are present: the deterministic fast path stands.
    """
    info = confidence_for(prompt, profile)
    cheap_fast_path = profile.complexity <= 2 and info["domain_count"] <= 1
    triggers = {
        "low_confidence": info["confidence"] < CONFIDENCE_ESCALATION_THRESHOLD,
        "ambiguous": info["ambiguous"],
        "multi_domain": info["domain_count"] >= 2,
        "high_complexity": profile.complexity >= 4,
    }
    escalate = (not cheap_fast_path) and any(triggers.values())
    return {"escalate": escalate, "triggers": triggers, "cheap_fast_path": cheap_fast_path, **info}


def merge_semantic_override(
    base: TaskProfile,
    override: Mapping[str, Any] | None,
    *,
    prompt: str | None = None,
    deterministic_confidence: float | None = None,
    semantic_confidence: float | None = None,
) -> TaskProfile:
    """Merge an untrusted semantic ``override`` into ``base`` conservatively.

    - Capabilities/tools are additive only (unknown tokens dropped).
    - Complexity may rise by at most 1 and never fall (capped at 5).
    - The deterministic primary domain is retained; suggested domains are
      unioned into ``secondary_domains``.
    - Boolean flags (``needs_validation``, ``decomposable``,
      ``freshness_required``) may flip False -> True only.
    - ``classification_source`` becomes ``"hybrid"`` only when at least one
      field actually changed.
    """
    if not isinstance(override, Mapping) or not override:
        return base
    data = base.model_dump(mode="json")
    changed = False

    # Resolve confidences.
    if prompt is not None and deterministic_confidence is None:
        try:
            deterministic_confidence = confidence_for(prompt, base)["confidence"]
        except Exception:
            deterministic_confidence = None
    if semantic_confidence is None:
        for key in ("semantic_confidence", "confidence", "model_confidence", "cls_confidence"):
            value = override.get(key)
            if isinstance(value, bool):
                continue
            if isinstance(value, (int, float)):
                semantic_confidence = float(value)
                break
    if deterministic_confidence is None:
        for key in ("deterministic_confidence", "det_confidence", "base_confidence"):
            value = override.get(key)
            if isinstance(value, bool):
                continue
            if isinstance(value, (int, float)):
                deterministic_confidence = float(value)
                break

    base_primary = base.primary_domain.value if isinstance(base.primary_domain, TaskDomain) else str(base.primary_domain)
    high_certainty = (base.complexity >= 4) and (base.domain_count() <= 1)

    primary_suggestion = override.get("primary_domain")
    semantic_domain = None
    if isinstance(primary_suggestion, str) and primary_suggestion.strip():
        token = primary_suggestion.strip().lower().replace("-", "_")
        if token in _ALL_DOMAINS:
            semantic_domain = token

    allow_correction = (
        semantic_confidence is not None
        and semantic_confidence >= 0.80
        and deterministic_confidence is not None
        and deterministic_confidence <= 0.55
        and semantic_domain is not None
        and not high_certainty
    )

    for key in ("required_capabilities", "capabilities"):
        values = override.get(key)
        if isinstance(values, (list, tuple)):
            for item in values:
                canonical = _canonical_capability(str(item))
                if canonical and canonical not in data["required_capabilities"]:
                    data["required_capabilities"] = [*data["required_capabilities"], canonical]
                    changed = True
    tools = override.get("required_tools", override.get("tools"))
    if isinstance(tools, (list, tuple)):
        for item in tools:
            token = re.sub(r"[^a-z0-9_]", "_", str(item).strip().lower()).strip("_")
            if token and token not in data["required_tools"]:
                data["required_tools"] = [*data["required_tools"], token]
                changed = True

    suggested = override.get("complexity")
    if isinstance(suggested, bool):
        suggested = None
    if isinstance(suggested, (int, float)):
        suggested_value = max(1, min(5, int(suggested)))
        if suggested_value > data["complexity"]:
            new_value = min(5, data["complexity"] + 1)
            # Only flag a change when the value actually moves (SEC3-007).
            if new_value != data["complexity"]:
                data["complexity"] = new_value
                changed = True

    suggested_domains: list[str] = []
    for key in ("secondary_domains", "domains"):
        values = override.get(key)
        if isinstance(values, (list, tuple)):
            suggested_domains.extend(str(v) for v in values)
    primary_suggestion = override.get("primary_domain")
    if isinstance(primary_suggestion, str) and primary_suggestion.strip():
        suggested_domains.append(primary_suggestion)
    primary_value = base.primary_domain.value if isinstance(base.primary_domain, TaskDomain) else str(base.primary_domain)

    if allow_correction and semantic_domain is not None and semantic_domain != primary_value:
        # Replace deterministic primary domain; record previous in secondary.
        data["primary_domain"] = semantic_domain
        if primary_value not in data["secondary_domains"] and primary_value != "general":
            data["secondary_domains"] = [*data["secondary_domains"], primary_value]
        changed = True
        # Do not also union the new primary into secondary.
        filtered_suggested = [r for r in suggested_domains if str(r).strip().lower().replace("-", "_") != semantic_domain]
    else:
        filtered_suggested = suggested_domains

    for raw in filtered_suggested:
        token = str(raw).strip().lower().replace("-", "_")
        if token in _ALL_DOMAINS and token != (data["primary_domain"] if allow_correction and semantic_domain else primary_value) and token not in data["secondary_domains"]:
            data["secondary_domains"] = [*data["secondary_domains"], token]
            changed = True

    for key in ("needs_validation", "decomposable", "freshness_required"):
        if override.get(key) is True and data.get(key) is not True:
            data[key] = True
            changed = True

    if changed:
        data["classification_source"] = "hybrid"
    return TaskProfile(**data)


def semantic_cost_of(override: Mapping[str, Any] | None) -> float:
    """Explicitly reported semantic cost; never estimated, defaults to 0.0."""
    if not isinstance(override, Mapping):
        return 0.0
    candidates: list[Any] = [override.get("cost_usd")]
    usage = override.get("usage")
    if isinstance(usage, Mapping):
        candidates.append(usage.get("cost_usd"))
    for candidate in candidates:
        if candidate is None:
            continue
        try:
            return max(0.0, float(candidate))
        except (TypeError, ValueError):
            continue
    return 0.0


def _cache_key(prompt: str, context: Mapping[str, Any] | None) -> str:
    try:
        context_hash = json.dumps(context or {}, sort_keys=True, default=str)
    except (TypeError, ValueError):
        context_hash = str(sorted((context or {}).keys()))
    material = f"{prompt}\n{context_hash}\n{ANALYZER_VERSION}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def clear_classification_cache() -> int:
    """Empty the classification cache; returns the number of entries dropped."""
    count = len(_classifier_CACHE)
    _classifier_CACHE.clear()
    return count


def _store_in_cache(key: str, classification: "Classification") -> None:
    _classifier_CACHE[key] = (time.monotonic(), classification)
    _classifier_CACHE.move_to_end(key)
    while len(_classifier_CACHE) > CACHE_MAX_ENTRIES:
        _classifier_CACHE.popitem(last=False)


def _lookup_cache(key: str) -> "Classification | None":
    entry = _classifier_CACHE.get(key)
    if entry is None:
        return None
    stored_at, classification = entry
    if time.monotonic() - stored_at > CACHE_TTL_S:
        _classifier_CACHE.pop(key, None)
        return None
    _classifier_CACHE.move_to_end(key)
    return classification


@dataclass
class Classification:
    """Outcome of hybrid task classification."""

    profile: TaskProfile
    source: str  # deterministic | hybrid (semantic reserved for model-only)
    confidence: float
    escalated: bool
    cost_usd: float
    cached: bool


def classify(
    prompt: str,
    context: dict[str, Any] | None = None,
    *,
    classifier: Callable[[str, dict[str, Any]], Mapping[str, Any] | Any] | None = None,
) -> Classification:
    """Classify ``prompt`` deterministically, escalating to ``classifier``.

    ``classifier`` is a ``(prompt, context) -> dict`` callable returning a
    subset of :class:`TaskProfile` fields.  With ``classifier=None`` the
    result stays deterministic (``escalated=False``, ``cost_usd=0.0``).
    """
    if not isinstance(prompt, str):
        raise TypeError("prompt must be a string")
    if not prompt.strip():
        raise ValueError("prompt must not be empty")
    ctx = dict(context or {})

    key = _cache_key(prompt, ctx)
    hit = _lookup_cache(key)
    if hit is not None:
        return Classification(
            profile=hit.profile,
            source=hit.source,
            confidence=hit.confidence,
            escalated=hit.escalated,
            cost_usd=hit.cost_usd,
            cached=True,
        )

    deterministic = TaskAnalyzer().analyze_profile(prompt, ctx)
    info = confidence_for(prompt, deterministic)

    def _deterministic_result() -> Classification:
        result = Classification(
            profile=deterministic,
            source="deterministic",
            confidence=info["confidence"],
            escalated=False,
            cost_usd=0.0,
            cached=False,
        )
        _store_in_cache(key, result)
        return result

    if classifier is None:
        return _deterministic_result()

    decision = should_escalate(prompt, deterministic)
    if not decision["escalate"]:
        return _deterministic_result()

    try:
        override = classifier(prompt, ctx)
    except Exception:
        return _deterministic_result()
    if isinstance(override, str):
        override = {"primary_domain": override}
    if not isinstance(override, Mapping):
        return _deterministic_result()

    merged = merge_semantic_override(
        deterministic, override, prompt=prompt, deterministic_confidence=info["confidence"]
    )
    cost = semantic_cost_of(override)
    applied = merged.classification_source == "hybrid"
    if cost or merged.classification_cost_usd != deterministic.classification_cost_usd:
        merged = merged.model_copy(update={"classification_cost_usd": round(cost, 6)})
        if cost and not applied:
            merged = merged.model_copy(update={"classification_source": "hybrid"})
            applied = True
    result = Classification(
        profile=merged,
        source="hybrid" if applied else "deterministic",
        confidence=info["confidence"],
        escalated=True,
        cost_usd=cost,
        cached=False,
    )
    _store_in_cache(key, result)
    return result


__all__ = [
    "AMBIGUOUS_MARKERS",
    "BASE_CONFIDENCE",
    "CACHE_TTL_S",
    "CACHE_MAX_ENTRIES",
    "Classification",
    "ambiguous_markers",
    "is_multilingual",
    "confidence_for",
    "should_escalate",
    "merge_semantic_override",
    "semantic_cost_of",
    "clear_classification_cache",
    "classify",
]
