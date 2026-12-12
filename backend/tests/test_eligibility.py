"""Eligibility filtering -- specific, auditable rejection reasons."""

from __future__ import annotations

from app.services.eligibility import BUDGET_ASSUMPTION, Rejection, filter_eligible
from app.services.model_profile import ModelProfile


def _profile(model_id=1, name="model-1", **overrides):
    values = dict(
        model_id=model_id,
        name=name,
        display_name=name,
        provider_id=7,
        provider_name="provider-a",
        status="active",
        enabled=True,
        healthy=True,
        capabilities=set(),
        modalities=set(),
        context_window=128000,
        max_output=4096,
        supports_tools=True,
        supports_streaming=True,
        supports_structured=True,
        input_cost=None,
        output_cost=None,
        cached_cost=None,
        pricing_verified_at=None,
        benchmark={},
        benchmark_samples={},
        extra={},
    )
    values.update(overrides)
    return ModelProfile(**values)


def test_missing_capability_reason_is_specific():
    profile = _profile(capabilities={"code"})
    eligible, rejected = filter_eligible([profile], required_capabilities=("code", "math"))
    assert eligible == []
    assert isinstance(rejected[0], Rejection)
    assert rejected[0].reasons == ["missing capability: math"]
    assert (rejected[0].model_id, rejected[0].name) == (1, "model-1")


def test_missing_modality_reason_is_specific():
    profile = _profile(modalities={"text"})
    _, rejected = filter_eligible([profile], required_modalities=("image",))
    assert rejected[0].reasons == ["missing modality: image"]


def test_context_window_reason_uses_k_notation():
    profile = _profile(context_window=8000)
    _, rejected = filter_eligible([profile], min_context=32000)
    assert rejected[0].reasons == ["context window 8k < required 32k"]

    unknown = _profile(context_window=None)
    _, rejected_unknown = filter_eligible([unknown], min_context=32000)
    assert rejected_unknown[0].reasons == ["context window unknown < required 32k"]


def test_tools_streaming_structured_reasons():
    profile = _profile(supports_tools=False, supports_streaming=False, supports_structured=False)
    _, rejected = filter_eligible(
        [profile], need_tools=True, need_streaming=True, need_structured=True
    )
    assert rejected[0].reasons == ["tools required", "streaming required", "structured output required"]


def test_status_and_enablement_reasons():
    deprecated = _profile(model_id=1, status="deprecated")
    provider_off = _profile(model_id=2, healthy=False, extra={"provider_enabled": False})
    model_off = _profile(model_id=3, enabled=False)
    discovered = _profile(model_id=4, status="discovered")

    _, rejected = filter_eligible([deprecated, provider_off, model_off, discovered])
    by_id = {item.model_id: item.reasons for item in rejected}
    assert by_id[1] == ["status deprecated"]
    assert by_id[2] == ["provider disabled"]
    assert by_id[3] == ["model disabled"]
    assert by_id[4] == ["status discovered not allowed"]

    eligible, _ = filter_eligible(
        [deprecated, discovered], allow_statuses=("active", "deprecated", "discovered")
    )
    assert {profile.model_id for profile in eligible} == {1, 4}


def test_budget_reason_and_unknown_pricing_assumption():
    priced = _profile(input_cost=15.0, output_cost=25.0)
    _, rejected = filter_eligible([priced], budget=0.01)
    assert rejected[0].reasons == ["budget 0.01 < estimated minimum 0.05"]

    unpriced = _profile(model_id=2, input_cost=None, output_cost=30.0)
    eligible, not_rejected = filter_eligible([unpriced], budget=0.01)
    assert [profile.model_id for profile in eligible] == [2]
    assert not_rejected == []
    assert BUDGET_ASSUMPTION in unpriced.extra["assumptions"]


def test_allowed_model_and_provider_filters():
    first = _profile(model_id=1, provider_id=7, provider_name="provider-a")
    second = _profile(model_id=2, provider_id=8, provider_name="provider-b")
    eligible, rejected = filter_eligible(
        [first, second], allowed_model_ids=[1], allowed_providers=["provider-b"]
    )
    assert eligible == []
    assert rejected[0].reasons == ["provider not allowed"]
    assert rejected[1].reasons == ["model not allowed"]

    eligible_by_id, _ = filter_eligible([first, second], allowed_providers=[8])
    assert [profile.model_id for profile in eligible_by_id] == [2]


def test_eligible_profiles_keep_order_and_pass_every_filter():
    good = _profile(model_id=3, capabilities={"code"}, modalities={"text"})
    weak = _profile(model_id=1, capabilities={"code"}, modalities={"text"})
    eligible, rejected = filter_eligible(
        [good, weak], required_capabilities=("code",), min_context=1000
    )
    assert [profile.model_id for profile in eligible] == [3, 1]
    assert rejected == []
