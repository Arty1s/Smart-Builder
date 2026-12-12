"""Router v3 — TaskProfile completeness, strictness and domain accuracy (Team A)."""

from __future__ import annotations

import pytest

from app.services.analyzer import TaskAnalyzer
from app.services.task_profile import (
    DOMAIN_TO_CATEGORY,
    TaskDomain,
    TaskProfile,
)


def profile_for(prompt: str) -> TaskProfile:
    return TaskAnalyzer().analyze_profile(prompt)


# ---- profile completeness for representative prompts ----------------------- #


def test_translation_simple_profile_complete_and_low_complexity():
    profile = profile_for("Translate 'Good morning' to Spanish for a greeting card.")
    assert profile.primary_domain == TaskDomain.TRANSLATION
    assert profile.complexity <= 2  # simple: bypasses planning
    assert profile.needs_clarification is False
    # every contract field populated
    assert profile.intent
    assert profile.deliverable
    assert isinstance(profile.secondary_domains, list)
    assert profile.input_modalities and "text" in profile.input_modalities
    assert profile.output_modality
    assert profile.context_tokens_estimate >= 0
    assert 0.0 <= profile.reasoning_requirement <= 1.0
    assert 0.0 <= profile.accuracy_requirement <= 1.0
    assert 0.0 <= profile.creativity_requirement <= 1.0
    assert isinstance(profile.freshness_required, bool)
    assert profile.privacy_level.value in {"public", "internal", "confidential"}
    assert profile.latency_sensitivity.value in {"low", "medium", "high"}
    assert profile.budget_sensitivity.value in {"low", "medium", "high"}
    assert isinstance(profile.decomposable, bool)
    assert isinstance(profile.needs_validation, bool)
    assert profile.risk_level.value in {"low", "medium", "high"}
    assert profile.recommended_strategy.value in {
        "SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI", "AUTO",
    }
    assert profile.classification_source == "deterministic"
    assert profile.classification_cost_usd == 0.0


def test_security_audit_profile_marks_high_risk_and_validation():
    profile = profile_for(
        "Audit this login code for SQL injection vulnerabilities before release."
    )
    assert profile.primary_domain == TaskDomain.SECURITY
    assert profile.risk_level.value == "high"
    assert profile.needs_validation is True
    assert profile.accuracy_requirement >= 0.8


def test_research_current_profile_marks_freshness():
    profile = profile_for(
        "What are the latest developments in quantum computing as of 2026? "
        "Cite recent sources."
    )
    assert profile.primary_domain == TaskDomain.RESEARCH
    assert profile.freshness_required is True


def test_multimodal_image_profile_includes_image_modality():
    profile = profile_for("Describe this image in detail for alt text.")
    assert "image" in profile.input_modalities
    assert profile.primary_domain == TaskDomain.MEDIA


def test_confidential_prompt_detected():
    profile = profile_for(
        "Review this confidential NDA draft for legal exposure before signing."
    )
    assert profile.privacy_level.value == "confidential"
    assert profile.risk_level.value == "high"


# ---- strictness ------------------------------------------------------------ #


def test_strict_rejects_out_of_range_and_unknown_values():
    base = {
        "intent": "do work",
        "primary_domain": "software",
        "complexity": 3,
        "deliverable": "done",
    }
    with pytest.raises(Exception):
        TaskProfile(**{**base, "complexity": 6})
    with pytest.raises(Exception):
        TaskProfile(**{**base, "complexity": 0})
    with pytest.raises(Exception):
        TaskProfile(**{**base, "reasoning_requirement": 1.5})
    with pytest.raises(Exception):
        TaskProfile(**{**base, "privacy_level": "top-secret"})
    with pytest.raises(Exception):
        TaskProfile(**{**base, "primary_domain": "astrology"})
    with pytest.raises(Exception):
        TaskProfile(**{**base, "input_modalities": ["telepathy"]})
    # unknown fields are forbidden
    with pytest.raises(Exception):
        TaskProfile(**{**base, "hallucinated_field": 1})


def test_to_router_dict_compatible_with_task_analysis():
    from app.services.analyzer import TaskAnalysis

    profile = profile_for("Translate 'Good morning' to Spanish for a greeting card.")
    payload = profile.to_router_dict()
    assert payload["task_category"] == DOMAIN_TO_CATEGORY["translation"]
    analysis = TaskAnalysis.model_validate(payload)
    assert analysis.complexity == profile.complexity
    assert analysis.task_category == "translation"


def test_domain_count_counts_distinct_domains():
    single = TaskProfile(
        intent="x", primary_domain="software", complexity=2, deliverable="y",
    )
    assert single.domain_count() == 1
    multi = TaskProfile(
        intent="x", primary_domain="multi", complexity=3, deliverable="y",
        secondary_domains=["data", "translation"],
    )
    assert multi.domain_count() == 2


# ---- domain detection accuracy: 12 fixtures -------------------------------- #

DOMAIN_FIXTURES = [
    ("Write a Python function that sorts dictionaries by a key", "software"),
    ("Fix the bug in my Python script; it throws a TypeError on line 10", "debugging"),
    ("Audit this login code for SQL injection vulnerabilities before release", "security"),
    ("Solve the equation 3x + 5 = 20 and show each step", "math"),
    ("Analyze this CSV dataset with pandas and forecast next quarter trends", "data"),
    (
        "What are the latest developments in quantum computing as of 2026? Cite recent sources.",
        "research",
    ),
    ("Draft a business plan and go-to-market strategy for our SaaS startup", "business"),
    ("Create an SEO marketing campaign to grow our newsletter audience", "marketing"),
    ("Write product copy and a catchy tagline for our landing page", "copywriting"),
    ("Write a short fantasy story about a dragon and its lost kingdom", "creative"),
    ("Translate 'Good morning' to Spanish for a greeting card", "translation"),
    ("Design a mobile app dashboard UI mockup with a dark theme", "design"),
]


@pytest.mark.parametrize("prompt,expected", DOMAIN_FIXTURES)
def test_domain_detection_accuracy(prompt: str, expected: str):
    profile = profile_for(prompt)
    assert profile.primary_domain.value == expected
