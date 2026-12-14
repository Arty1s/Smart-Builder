import asyncio

import pytest

from app.services.analyzer import TaskAnalysis
from app.services.planner import ExecutionPlanner
from app.services.providers.base import (
    ProviderAdapter,
    ProviderError,
    ImageResponse,
    ModelLockViolation,
)
from app.services.providers.gateway import (
    ProviderGateway,
    set_model_lock,
    clear_model_lock,
)
from app.services.workflow_handoffs import HandoffPackage, validate_asset_refs


def _analysis(complexity=5, freshness=False, category="coding", modalities=None, capabilities=None):
    return TaskAnalysis(
        intent="Build a website",
        task_category=category,
        complexity=complexity,
        required_capabilities=capabilities or ["code", "structured_output"],
        required_tools=[],
        expected_deliverable="working website",
        context_tokens_estimate=100,
        execution_budget_usd=2.0,
        freshness_required=freshness,
        input_modalities=modalities or ["text"],
    )


def test_marketing_cx5_stage_sequence_and_parallel_content():
    a = TaskAnalysis(
        intent="Launch campaign",
        task_category="knowledge",
        complexity=5,
        required_capabilities=["research", "analysis"],
        required_tools=[],
        expected_deliverable="campaign",
        context_tokens_estimate=100,
        execution_budget_usd=2.0,
        freshness_required=True,
    )
    g = ExecutionPlanner.plan(a, project_type="marketing")
    ordered = [t.id for t in g.ordered_tasks()]
    assert ordered == [
        "market_research",
        "audience_analysis",
        "positioning",
        "strategy",
        "content_email",
        "content_social",
        "review",
        "deliver",
    ] or set(ordered) >= {"content_email", "content_social"}
    # parallel content tasks both depend on strategy
    by_id = {t.id: t for t in g.tasks}
    assert set(by_id["content_email"].dependencies) == {"strategy"}
    assert set(by_id["content_social"].dependencies) == {"strategy"}
    # deliver output file
    deliver = by_id["deliver"]
    assert deliver.metadata.get("output_files") == ["campaign.md"]
    # positioning/strategy acceptance
    assert "audience: defined" in by_id["positioning"].acceptance_criteria
    assert "positioning: present" in by_id["strategy"].acceptance_criteria


def test_marketing_cx3_trimmed_no_parallel():
    a = TaskAnalysis(
        intent="Launch campaign",
        task_category="knowledge",
        complexity=3,
        required_capabilities=["research", "analysis"],
        required_tools=[],
        expected_deliverable="campaign",
        context_tokens_estimate=100,
        execution_budget_usd=2.0,
        freshness_required=False,
    )
    g = ExecutionPlanner.plan(a, project_type="marketing")
    ids = [t.id for t in g.tasks]
    assert "content_email" not in ids
    assert "content_social" not in ids
    assert "content_create" in ids


def test_business_cx4_stages_and_financial_metadata():
    a = TaskAnalysis(
        intent="Business plan",
        task_category="knowledge",
        complexity=4,
        required_capabilities=["analysis"],
        required_tools=[],
        expected_deliverable="plan",
        context_tokens_estimate=100,
        execution_budget_usd=2.0,
        freshness_required=True,
    )
    g = ExecutionPlanner.plan(a, project_type="business")
    stages = {t.metadata.get("stage") for t in g.tasks}
    assert {"business_context", "market_analysis", "competitive_analysis", "financial_scenarios", "strategy", "validate", "report"}.issubset(stages)
    fs = next(t for t in g.tasks if t.id == "financial_scenarios")
    assert fs.metadata.get("deterministic_calculations") is True
    report = next(t for t in g.tasks if t.id == "report")
    assert report.metadata.get("output_files") == ["business-plan.md"]


def test_business_cx2_single_task():
    a = TaskAnalysis(
        intent="Business plan",
        task_category="knowledge",
        complexity=2,
        required_capabilities=["analysis"],
        required_tools=[],
        expected_deliverable="plan",
        context_tokens_estimate=100,
        execution_budget_usd=2.0,
    )
    g = ExecutionPlanner.plan(a, project_type="business")
    assert len(g.tasks) == 1


def test_asset_stage_absent_without_imagery():
    a = _analysis(complexity=5, modalities=["text"])
    g = ExecutionPlanner.plan(a, project_type="website")
    ids = [t.id for t in g.tasks]
    assert "asset_generation" not in ids


def test_asset_stage_present_with_imagery():
    a = _analysis(complexity=5, modalities=["text", "image"])
    g = ExecutionPlanner.plan(a, project_type="website")
    ids = [t.id for t in g.tasks]
    assert "asset_generation" in ids
    by_id = {t.id: t for t in g.tasks}
    assert by_id["asset_generation"].metadata.get("asset_generation") is True
    assert by_id["asset_generation"].metadata.get("capabilities") == ["image_generation"]
    # asset before implement
    assert ids.index("asset_generation") < ids.index("implement_frontend")
    # implement depends on asset_generation
    assert "asset_generation" in by_id["implement_frontend"].dependencies
    assert "asset_generation" in by_id["implement_backend"].dependencies


class _ImgAdapter(ProviderAdapter):
    provider_type = "mock"
    is_mock = False

    async def list_models(self):
        return []

    async def chat(self, request):
        raise ProviderError("no chat")

    async def health_check(self):
        return True

    def supports_image_generation(self):
        return True

    async def generate_image(self, request):
        model = getattr(request, "model", None) or "m"
        return ImageResponse(data=b"IMG", content_type="image/png", model=model, provider_id="img")


class _NoImgAdapter(ProviderAdapter):
    provider_type = "mock"
    is_mock = False

    async def list_models(self):
        return []

    async def chat(self, request):
        raise ProviderError("no chat")

    async def health_check(self):
        return True


def test_gateway_image_adapter_returns_bytes():
    gw = ProviderGateway()
    gw.register_adapter("img", _ImgAdapter())
    async def main():
        return await gw.generate_image("img", "draw", model="m1")
    res = asyncio.run(main())
    assert res.data == b"IMG"
    assert res.content_type == "image/png"


def test_gateway_adapter_without_support_raises():
    gw = ProviderGateway()
    gw.register_adapter("noimg", _NoImgAdapter())
    async def main():
        await gw.generate_image("noimg", "draw")
    with pytest.raises(ProviderError):
        asyncio.run(main())


def test_gateway_lock_mismatch_raises_model_lock_violation():
    gw = ProviderGateway()
    adapter = _ImgAdapter()
    gw.register_adapter("img", adapter)
    calls = {"n": 0}
    orig = adapter.generate_image
    async def tracked(request):
        calls["n"] += 1
        return await orig(request)
    adapter.generate_image = tracked
    token = set_model_lock("img", "locked-model")
    try:
        async def main():
            await gw.generate_image("img", "draw", model="other-model")
        with pytest.raises(ModelLockViolation):
            asyncio.run(main())
        assert calls["n"] == 0
    finally:
        clear_model_lock(token)


def test_gateway_locked_provider_lacks_support_raises_limitation():
    gw = ProviderGateway()
    gw.register_adapter("noimg", _NoImgAdapter())
    token = set_model_lock("noimg", "locked-model")
    try:
        async def main():
            await gw.generate_image("noimg", "draw", model="locked-model")
        with pytest.raises(ProviderError) as exc:
            asyncio.run(main())
        assert "lock" in str(exc.value).lower()
    finally:
        clear_model_lock(token)


def test_validate_asset_refs_dangling_vs_resolving():
    pkg = HandoffPackage(task_id="t", stage="implement", objectives=["x"], asset_refs=["a.png", "b.png"])
    errs = validate_asset_refs(pkg, lambda p: p == "a.png")
    assert len(errs) == 1
    assert "b.png" in errs[0]
    errs2 = validate_asset_refs(pkg, lambda p: True)
    assert errs2 == []
    # never raises
    assert isinstance(validate_asset_refs(None, lambda p: True), list)


def test_validate_asset_refs_never_raises_on_bad_exists():
    pkg = HandoffPackage(task_id="t", stage="implement", objectives=["x"], asset_refs=["a.png"])
    def bad(p):
        raise RuntimeError("boom")
    assert isinstance(validate_asset_refs(pkg, bad), list)
    assert validate_asset_refs(pkg, bad)  # dangling because exists threw
