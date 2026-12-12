"""Hybrid semantic classification tests (Phase 2, T1).

Covers the frozen contract in PHASE2_ADAPTIVE_CONTRACT.md:
``semantic_classifier.classify`` escalation rules, conservative merging, the
in-process cache, cost tracking, the ``analysis_model`` bootstrap policy, the
``analyze_profile(analysis_hook=...)`` seam, and the eval script/dataset.
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.services.analysis_model import (
    ANALYSIS_MAX_TOKENS,
    ANALYSIS_SYSTEM_PROMPT,
    ANALYSIS_TEMPERATURE,
    DEFAULT_ANALYSIS_BUDGET_USD,
    AnalysisClassifier,
    analysis_budget_usd,
    build_analysis_classifier,
    estimate_analysis_cost_usd,
    get_analysis_classifier,
    resolve_analysis_model_id,
)
from app.services.analyzer import ANALYZER_VERSION, TaskAnalyzer
from app.services.semantic_classifier import (
    CACHE_MAX_ENTRIES,
    CACHE_TTL_S,
    Classification,
    ambiguous_markers,
    classify,
    clear_classification_cache,
    confidence_for,
    is_multilingual,
    merge_semantic_override,
    semantic_cost_of,
    should_escalate,
)
from app.services.task_profile import TaskDomain

BACKEND_ROOT = Path(__file__).resolve().parents[1]
DATASET_PATH = BACKEND_ROOT / "scripts" / "classification_eval.json"

SIMPLE_PROMPT = "Translate 'Good morning' to Spanish for a greeting card."
AMBIGUOUS_MULTI_PROMPT = (
    "Fix it somehow and get that sales database report working "
    "with the new dashboard layout."
)


@pytest.fixture(autouse=True)
def _isolated_cache():
    clear_classification_cache()
    yield
    clear_classification_cache()


@pytest.fixture(autouse=True)
def _no_analysis_env(monkeypatch):
    monkeypatch.delenv("ANALYSIS_MODEL_ID", raising=False)
    monkeypatch.delenv("ANALYSIS_BUDGET_USD", raising=False)


def _raising_classifier(prompt, context):
    raise AssertionError("classifier must not be called for cheap prompts")


def _profile(prompt=SIMPLE_PROMPT):
    return TaskAnalyzer().analyze_profile(prompt)


# ---- escalation rules ---- #

def test_simple_task_never_escalates():
    result = classify(SIMPLE_PROMPT, classifier=_raising_classifier)
    assert isinstance(result, Classification)
    assert result.source == "deterministic"
    assert result.escalated is False
    assert result.cost_usd == 0.0
    assert result.cached is False
    assert result.profile.primary_domain == TaskDomain.TRANSLATION


def test_cheap_ambiguous_prompt_never_calls_classifier():
    calls: list = []

    def counting(prompt, context):
        calls.append(prompt)
        return {"complexity": 5}

    result = classify("Fix it somehow.", classifier=counting)
    assert calls == []
    assert result.escalated is False
    assert result.source == "deterministic"


def test_ambiguous_multi_domain_escalates_when_classifier_injected():
    def fake(prompt, context):
        assert isinstance(context, dict)
        return {"complexity": 5, "required_capabilities": ["code"]}

    result = classify(AMBIGUOUS_MULTI_PROMPT, classifier=fake)
    assert result.escalated is True
    assert result.source == "hybrid"
    assert "code" in result.profile.required_capabilities
    # Complexity may rise by at most 1 (2 -> 3), never jump to 5.
    assert result.profile.complexity == _profile(AMBIGUOUS_MULTI_PROMPT).complexity + 1


def test_classifier_absent_stays_deterministic_with_zero_cost():
    result = classify(AMBIGUOUS_MULTI_PROMPT, classifier=None)
    assert result.source == "deterministic"
    assert result.escalated is False
    assert result.cost_usd == 0.0


def test_classifier_exception_falls_back_to_deterministic():
    def boom(prompt, context):
        raise RuntimeError("gateway down")

    result = classify(AMBIGUOUS_MULTI_PROMPT, classifier=boom)
    assert result.source == "deterministic"
    assert result.escalated is False
    assert result.cost_usd == 0.0


def test_should_escalate_rule_matrix():
    simple = _profile()
    decision = should_escalate(SIMPLE_PROMPT, simple)
    assert decision["escalate"] is False
    assert decision["cheap_fast_path"] is True

    multi = _profile(AMBIGUOUS_MULTI_PROMPT)
    decision = should_escalate(AMBIGUOUS_MULTI_PROMPT, multi)
    assert decision["escalate"] is True
    assert decision["triggers"]["ambiguous"] is True
    assert decision["triggers"]["multi_domain"] is True


def test_input_validation():
    with pytest.raises(TypeError):
        classify(123, classifier=None)  # type: ignore
    with pytest.raises(ValueError):
        classify("   ", classifier=None)


# ---- confidence heuristic ---- #

def test_confidence_markers_lower_score():
    base = confidence_for(SIMPLE_PROMPT, _profile())
    assert base["confidence"] == pytest.approx(0.85)
    assert base["ambiguous"] is False

    vague = _profile("Fix it somehow.")
    info = confidence_for("Fix it somehow.", vague)
    assert set(info["markers"]) == {"it", "somehow"}
    assert info["confidence"] == pytest.approx(0.85 - 2 * 0.15)
    assert info["ambiguous"] is True


def test_confidence_long_prompt_penalty():
    long_prompt = "Write a python function to sort a list. " * 30
    assert len(long_prompt) > 600
    info = confidence_for(long_prompt, _profile(long_prompt))
    assert info["confidence"] < 0.85


def test_confidence_short_prompt_without_domain_hit():
    info = confidence_for("Hi", _profile("Hi"))
    assert info["confidence"] == pytest.approx(0.85 - 0.2)


def test_multilingual_floor_and_detection():
    prompt = "Translate 'Bonjour' to German, s'il te pla\u00eet."
    assert is_multilingual(prompt) is True
    assert is_multilingual(SIMPLE_PROMPT) is False
    info = confidence_for(prompt, _profile(prompt))
    assert info["multilingual"] is True
    assert info["confidence"] >= 0.55


def test_multilingual_not_misclassified_as_unknown():
    prompt = "Analiza los datos de ventas y pronostica el pr\u00f3ximo trimestre, por favor."
    result = classify(prompt, classifier=None)
    assert result.profile.primary_domain.value in {d.value for d in TaskDomain}
    assert result.escalated is False


# ---- conservative merge ---- #

def test_merge_cannot_remove_required_capability():
    base = _profile("Write a python function to sort a list of numbers.")
    assert "code" in base.required_capabilities
    merged = merge_semantic_override(base, {"required_capabilities": ["vision"], "complexity": 1})
    assert "code" in merged.required_capabilities
    assert "vision" in merged.required_capabilities


def test_merge_complexity_capped_and_monotonic():
    base = _profile("Write a python function to sort a list of numbers.")
    base_cx = base.complexity
    assert merge_semantic_override(base, {"complexity": 5}).complexity == min(5, base_cx + 1)
    assert merge_semantic_override(base, {"complexity": 1}).complexity == base_cx
    assert merge_semantic_override(base, {"complexity": 99}).complexity == min(5, base_cx + 1)
    assert merge_semantic_override(base, {}).complexity == base_cx


def test_merge_primary_domain_retained_and_secondary_union():
    base = _profile("Write a python function to sort a list of numbers.")
    merged = merge_semantic_override(
        base, {"primary_domain": "debugging", "secondary_domains": ["data"]}
    )
    assert merged.primary_domain == TaskDomain.SOFTWARE
    assert TaskDomain.DATA in merged.secondary_domains


def test_merge_drops_unknown_capabilities():
    base = _profile()
    merged = merge_semantic_override(base, {"required_capabilities": ["telepathy"]})
    assert "telepathy" not in merged.required_capabilities
    assert merged.classification_source == "deterministic"


def test_merge_flags_only_additive():
    base = _profile()
    assert base.needs_validation is False
    merged = merge_semantic_override(base, {"needs_validation": True})
    assert merged.needs_validation is True
    assert merged.classification_source == "hybrid"


# ---- cache ---- #

def test_cache_hit_path_records_cached():
    calls: list = []

    def counting(prompt, context):
        calls.append(prompt)
        return {"complexity": 4, "usage": {"cost_usd": 0.001, "total_tokens": 50}}

    first = classify(AMBIGUOUS_MULTI_PROMPT, classifier=counting)
    assert first.cached is False
    second = classify(AMBIGUOUS_MULTI_PROMPT, classifier=counting)
    assert second.cached is True
    assert calls == [AMBIGUOUS_MULTI_PROMPT]
    assert second.cost_usd == first.cost_usd == pytest.approx(0.001)


def test_cache_key_includes_context():
    profile_a = classify(SIMPLE_PROMPT, {"expected_deliverable": "version A"}, classifier=None)
    profile_b = classify(SIMPLE_PROMPT, {"expected_deliverable": "version B"}, classifier=None)
    assert profile_a.cached is False
    assert profile_b.cached is False
    assert profile_a.profile.deliverable != profile_b.profile.deliverable


def test_cache_limits_documented():
    assert CACHE_TTL_S == 3600
    assert CACHE_MAX_ENTRIES == 512
    assert isinstance(ANALYZER_VERSION, str) and ANALYZER_VERSION


# ---- cost tracking ---- #

def test_cost_recorded_from_classifier_usage():
    def priced(prompt, context):
        return {"complexity": 4, "usage": {"cost_usd": 0.0015, "total_tokens": 120}}

    result = classify(AMBIGUOUS_MULTI_PROMPT, classifier=priced)
    assert result.cost_usd == pytest.approx(0.0015)
    assert result.profile.classification_cost_usd == pytest.approx(0.0015)


def test_semantic_cost_of_never_estimates():
    assert semantic_cost_of(None) == 0.0
    assert semantic_cost_of({}) == 0.0
    assert semantic_cost_of({"usage": {"cost_usd": 0.002}}) == pytest.approx(0.002)
    assert semantic_cost_of({"cost_usd": "junk"}) == 0.0


# ---- analysis_model bootstrap policy ---- #

def _seed_priced_models(db_session):
    from app.models import Model, ModelPricing, Provider

    provider = Provider(name="cheap-provider", kind="mock", is_enabled=True, is_mock=True)
    db_session.add(provider)
    db_session.flush()
    cheap = Model(provider_id=provider.id, name="cheap-7b", is_enabled=True)
    pricey = Model(provider_id=provider.id, name="pricey-70b", is_enabled=True)
    db_session.add_all([cheap, pricey])
    db_session.flush()
    db_session.add_all([
        ModelPricing(model_id=cheap.id, input_cost_per_1m=0.10, output_cost_per_1m=0.20),
        ModelPricing(model_id=pricey.id, input_cost_per_1m=3.00, output_cost_per_1m=12.00),
    ])
    db_session.commit()
    return cheap, pricey


def test_analysis_model_selection_picks_cheapest_priced(db_session):
    _seed_priced_models(db_session)
    assert resolve_analysis_model_id(db_session) == "cheap-7b"


def test_analysis_model_selection_returns_none_when_no_pricing(db_session):
    from app.models import Model, Provider

    provider = Provider(name="bare-provider", kind="mock", is_enabled=True, is_mock=True)
    db_session.add(provider)
    db_session.flush()
    db_session.add(Model(provider_id=provider.id, name="unpriced", is_enabled=True))
    db_session.commit()
    assert resolve_analysis_model_id(db_session) is None
    classifier, reason = get_analysis_classifier(db_session)
    assert classifier is None
    assert "blocked: no analysis model" in reason


def test_analysis_model_env_pin_wins(monkeypatch, db_session):
    _seed_priced_models(db_session)
    monkeypatch.setenv("ANALYSIS_MODEL_ID", "pinned-model")
    assert resolve_analysis_model_id(db_session) == "pinned-model"


def test_analysis_model_constants_and_prompt():
    assert ANALYSIS_MAX_TOKENS == 400
    assert ANALYSIS_TEMPERATURE == 0
    assert DEFAULT_ANALYSIS_BUDGET_USD == pytest.approx(0.002)
    assert analysis_budget_usd() == pytest.approx(0.002)
    assert "single JSON object" in ANALYSIS_SYSTEM_PROMPT
    assert "primary_domain" in ANALYSIS_SYSTEM_PROMPT
    assert estimate_analysis_cost_usd("hi", input_price_per_1m=None, output_price_per_1m=1.0) is None


def test_analysis_classifier_budget_cap_skips_call():
    calls: list = []

    def invoke(prompt, context, **kwargs):
        calls.append(prompt)
        return {"complexity": 4}

    classifier = build_analysis_classifier(
        "cheap-7b", invoke=invoke, input_price_per_1m=1000.0, output_price_per_1m=1000.0,
        budget_usd=0.002,
    )
    assert classifier("Translate hello to Spanish.", {}) == {}
    assert calls == []


def test_analysis_classifier_without_transport_raises():
    # Env is cleared by fixture; without db there is no model.
    classifier, reason = get_analysis_classifier(None)
    assert classifier is None
    assert "blocked: no analysis model" in reason


def test_no_router_import_static_and_runtime():
    for name in ("analysis_model.py", "semantic_classifier.py"):
        path = BACKEND_ROOT / "app" / "services" / name
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert "router" not in (node.module or ""), f"{name} imports router"
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    assert "router" not in alias.name, f"{name} imports router"
    probe = (
        "import sys; sys.path.insert(0, '.'); "
        "import app.services.analysis_model, app.services.semantic_classifier; "
        "bad = [m for m in sys.modules if m == 'app.services.router' or m.endswith('.router')]; "
        "assert not bad, bad"
    )
    completed = subprocess.run(
        [sys.executable, "-c", probe], cwd=str(BACKEND_ROOT), capture_output=True, text=True
    )
    assert completed.returncode == 0, completed.stderr


# ---- analyzer analysis_hook seam ---- #

def test_analysis_hook_absent_no_behavior_change():
    analyzer = TaskAnalyzer()
    plain = analyzer.analyze_profile(SIMPLE_PROMPT, {"budget_usd": 0.5})
    hooked = analyzer.analyze_profile(SIMPLE_PROMPT, {"budget_usd": 0.5}, analysis_hook=None)
    assert hooked == plain


def test_analysis_hook_applied_conservatively():
    def hook(profile, prompt):
        assert prompt == SIMPLE_PROMPT
        return {"required_capabilities": ["tools"], "complexity": 9}

    result = TaskAnalyzer().analyze_profile(SIMPLE_PROMPT, analysis_hook=hook)
    assert "tools" in result.required_capabilities
    assert result.complexity == _profile().complexity + 1  # 2 -> 3, capped rise
    assert result.classification_source == "hybrid"


def test_analysis_hook_complexity_rise_capped():
    def hook(profile, prompt):
        return {"complexity": 5}

    result = TaskAnalyzer().analyze_profile(SIMPLE_PROMPT, analysis_hook=hook)
    assert result.complexity == _profile().complexity + 1


def test_analysis_hook_failure_ignored():
    def hook(profile, prompt):
        raise RuntimeError("hook blew up")

    result = TaskAnalyzer().analyze_profile(SIMPLE_PROMPT, analysis_hook=hook)
    assert result == _profile()
    assert result.classification_source == "deterministic"


def test_analyzer_signatures_preserved():
    import inspect

    assert "cheap_model_hook" in inspect.signature(TaskAnalyzer.analyze).parameters
    params = inspect.signature(TaskAnalyzer.analyze_profile).parameters
    assert "cheap_model_hook" in params
    assert "analysis_hook" in params
    assert params["analysis_hook"].default is None


# ---- eval script + dataset ---- #

def test_eval_dataset_versioned_with_40_cases():
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    assert dataset["version"] == "1.0.0"
    assert len(dataset["cases"]) == 40
    by_id: dict = {}
    for case in dataset["cases"]:
        assert case["prompt"].strip()
        assert case["expected"]["primary_domain"] in {d.value for d in TaskDomain}
        assert case["id"] not in by_id
        by_id[case["id"]] = case
    groups = ("simple-", "ambig-", "multi-", "multidom-", "implicit-", "complex-", "valid-", "x-")
    assert all(any(cid.startswith(g) for cid in by_id) for g in groups)


def test_eval_script_runs_and_returns_metrics():
    sys.path.insert(0, str(BACKEND_ROOT / "scripts"))
    try:
        import eval_classification
        metrics = eval_classification.run_eval(DATASET_PATH, classifier=None)
    finally:
        sys.path.remove(str(BACKEND_ROOT / "scripts"))
    assert metrics["version"] == "1.0.0"
    assert metrics["n"] == 40
    det = metrics["deterministic"]
    assert det["checked"] == 40
    assert 0.0 <= det["accuracy"] <= 1.0
    assert det["correct"] == 40  # measured on this dataset; fails loudly if heuristics regress
    assert det["accuracy"] == pytest.approx(1.0)
    assert metrics["hybrid"]["status"] == "blocked: no analysis model"
    assert metrics["hybrid"]["accuracy"] is None
    assert len(metrics["confusion"]) >= 10


def test_eval_reports_real_deterministic_accuracy():
    sys.path.insert(0, str(BACKEND_ROOT / "scripts"))
    try:
        import eval_classification
        metrics = eval_classification.run_eval(DATASET_PATH, classifier=None)
    finally:
        sys.path.remove(str(BACKEND_ROOT / "scripts"))
    # Recompute independently: no fabricated numbers allowed.
    analyzer = TaskAnalyzer()
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    correct = sum(
        1 for c in dataset["cases"]
        if analyzer.analyze_profile(c["prompt"]).primary_domain.value == c["expected"]["primary_domain"]
    )
    assert correct == metrics["deterministic"]["correct"] == 40
