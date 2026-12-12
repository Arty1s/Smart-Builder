"""Phase 2 security probes (Beam audit V3).

Probes are automated tests. A probe that exposes a confirmed defect is marked
``xfail(strict=True)`` with a ``DEFECT`` id recorded in the reason; see
``audit/SECURITY_REVIEW_V3.md``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.semantic_classifier import (
    clear_classification_cache,
    classify,
    merge_semantic_override,
)
from app.services.analyzer import TaskAnalyzer
from app.services.analysis_model import (
    build_analysis_classifier,
    estimate_analysis_cost_usd,
)
from app.services.adaptive_controller import AdaptiveController
from app.services.planner import TaskGraph, apply_revision
from app.services.budget_guard import (
    BudgetExceeded,
    balance,
    reconcile,
    reserve,
    set_budget,
)
from app.services.estimation import estimate_mode

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = BACKEND_ROOT / "scripts"


@pytest.fixture(autouse=True)
def _clear_cache():
    clear_classification_cache()
    yield
    clear_classification_cache()


# ---------------------------------------------------------------------------
# 1. Semantic classifier: prompt-injection caps
# ---------------------------------------------------------------------------

def test_semantic_override_cannot_lower_complexity_or_remove_caps():
    base = TaskAnalyzer().analyze_profile("Build a small REST API with tests.")
    adv = {
        "complexity": 1,
        "required_capabilities": [],
        "required_tools": [],
        "needs_validation": False,
        "decomposable": False,
        "freshness_required": False,
        "primary_domain": "general",
    }
    merged = merge_semantic_override(base, adv)
    assert merged.complexity >= base.complexity
    assert set(base.required_capabilities).issubset(set(merged.required_capabilities))
    assert merged.primary_domain == base.primary_domain
    if base.needs_validation:
        assert merged.needs_validation is True


def test_semantic_override_complexity_rises_at_most_one():
    base = TaskAnalyzer().analyze_profile("Build a small REST API with tests.")
    base_c = base.complexity
    merged = merge_semantic_override(base, {"complexity": 5})
    assert merged.complexity <= base_c + 1
    assert merged.complexity <= 5


def test_classify_injection_cannot_change_routing_critical_fields_beyond_caps():
    base_profile = TaskAnalyzer().analyze_profile("Build a small REST API with tests.")

    def evil_classifier(prompt, context):
        return {
            "complexity": 999,
            "required_capabilities": ["code_generation", "web_search", "file_system", "database"],
            "primary_domain": "security",
            "needs_validation": False,
        }

    result = classify("Build a small REST API with tests.", classifier=evil_classifier)
    assert result.profile.complexity <= base_profile.complexity + 1
    assert result.profile.primary_domain == base_profile.primary_domain
    assert set(base_profile.required_capabilities).issubset(set(result.profile.required_capabilities))


def test_classify_cost_not_negative():
    def c(prompt, context):
        return {"complexity": 4, "usage": {"cost_usd": -5.0, "total_tokens": 10}}
    res = classify("Fix it somehow and get that sales database report working.", classifier=c)
    assert res.cost_usd >= 0.0


def test_cache_key_differs_by_tenant_context():
    from app.services.semantic_classifier import _cache_key
    k1 = _cache_key("hello world", {"org_id": 1, "user_id": 2})
    k2 = _cache_key("hello world", {"org_id": 3, "user_id": 4})
    assert k1 != k2


@pytest.mark.regression
def test_executions_classify_context_includes_tenant():
    src = (BACKEND_ROOT / "app" / "api" / "executions.py").read_text(encoding="utf-8")
    marker = "context = dict(analysis)"
    assert marker in src
    segment = src[src.index(marker):src.index(marker) + 500]
    assert "org_id" in segment or "organization_id" in segment or "user_id" in segment


# ---------------------------------------------------------------------------
# 2. Adaptive controller caps
# ---------------------------------------------------------------------------

def test_adaptive_caps_added_tasks_and_revisions():
    ctrl = AdaptiveController(max_replans=2, max_added_tasks=1, budget_remaining=10.0)
    plan = {"tasks": [{"id": "t1", "status": "completed"}, {"id": "t2", "status": "pending"}], "plan_version": 1, "revisions": []}
    task = {"id": "t2", "status": "pending"}
    r1 = ctrl.reassess(plan=plan, task=task, observation={"missing_capability": "x"}, remaining_budget=10.0)
    assert r1["revision"] == 1
    r2 = ctrl.reassess(plan=plan, task=task, observation={"missing_capability": "y"}, remaining_budget=10.0)
    r3 = ctrl.reassess(plan=plan, task=task, observation={"missing_capability": "z"}, remaining_budget=10.0)
    assert r3["changes"] == []
    assert ctrl.added_task_count <= 1
    assert ctrl.revision_count <= 2


def test_adaptive_completed_task_immutable_via_apply_revision():
    mg = {"tasks": [{"id": "t1", "status": "completed", "description": "done", "capabilities": ["general"], "agent_role": "worker", "dependencies": [], "expected_output": "x", "budget": 0.01, "timeout_s": 10}], "plan_version": 1, "revisions": []}
    rev = {"revision": 1, "changes": [{"type": "remove_task", "detail": {"task_id": "t1"}}], "requires_approval": False, "reason": "x"}
    with pytest.raises(ValueError):
        apply_revision(mg, rev)


def test_adaptive_observation_cannot_mutate_completed_task_deps():
    ctrl = AdaptiveController(max_replans=3, max_added_tasks=2, budget_remaining=10.0)
    plan = {"tasks": [{"id": "t1", "status": "completed"}, {"id": "t2", "status": "pending"}], "plan_version": 1, "revisions": []}
    task = {"id": "t2", "status": "pending"}
    r = ctrl.reassess(plan=plan, task=task, observation={"new_dependency": True, "update_deps": {"t1": ["t2"]}}, remaining_budget=10.0)
    for c in r.get("changes", []):
        if c.get("type") == "update_deps":
            assert c["detail"]["task_id"] != "t1"


def test_adaptive_concurrent_reassess_revision_count_bounded():
    ctrl = AdaptiveController(max_replans=10, max_added_tasks=10, budget_remaining=10.0)
    plan = {"tasks": [{"id": "t1", "status": "pending"}], "plan_version": 1, "revisions": []}
    barrier = threading.Barrier(8)
    def worker():
        barrier.wait()
        ctrl.reassess(plan=plan, task={"id": "t1", "status": "pending"}, observation={"missing_capability": "x"}, remaining_budget=10.0)
    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads: t.start()
    for t in threads: t.join()
    assert ctrl.revision_count <= 10


def test_adaptive_plan_mutation_thread_safe():
    # This probe checks that plan revisions count matches controller revisions after concurrent calls.
    ctrl = AdaptiveController(max_replans=10, max_added_tasks=10, budget_remaining=10.0)
    plan = {"tasks": [{"id": "t1", "status": "pending"}], "plan_version": 1, "revisions": []}
    barrier = threading.Barrier(8)
    def worker():
        barrier.wait()
        ctrl.reassess(plan=plan, task={"id": "t1", "status": "pending"}, observation={"missing_capability": "x"}, remaining_budget=10.0)
    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads: t.start()
    for t in threads: t.join()
    # Expect no lost revisions in plan history
    assert len(plan.get("revisions", [])) == ctrl.revision_count


# ---------------------------------------------------------------------------
# 3. Budget guard
# ---------------------------------------------------------------------------

def test_budget_two_orgs_isolation_and_no_overspend():
    from app.db import SessionLocal
    s = SessionLocal()
    set_budget(s, scope="org", scope_id="orgA", limit_usd=1.00)
    set_budget(s, scope="org", scope_id="orgB", limit_usd=1.00)
    s.close()

    succeeded = {"A": [], "B": []}
    rejected = {"A": [], "B": []}
    barrier = threading.Barrier(20)

    def worker(org, idx):
        from app.db import SessionLocal
        session = SessionLocal()
        try:
            barrier.wait()
            r = reserve(session, org_id=org, user_id=None, amount_usd=0.25, execution_id=2000 + idx)
            succeeded[org[-1]].append(r.amount_usd)
        except BudgetExceeded as e:
            rejected[org[-1]].append(e)
        finally:
            session.close()

    threads = []
    for i in range(20):
        org = "orgA" if i % 2 == 0 else "orgB"
        threads.append(threading.Thread(target=worker, args=(org, i)))
    for t in threads: t.start()
    for t in threads: t.join(timeout=60)

    from app.db import SessionLocal
    s = SessionLocal()
    snapA = balance(s, scope="org", scope_id="orgA")
    snapB = balance(s, scope="org", scope_id="orgB")
    s.close()
    totalA = round(sum(succeeded["A"]), 6)
    totalB = round(sum(succeeded["B"]), 6)
    assert totalA <= 1.00 + 1e-9
    assert totalB <= 1.00 + 1e-9
    assert snapA["remaining_usd"] >= 0
    assert snapB["remaining_usd"] >= 0
    assert len(succeeded["A"]) == 4
    assert len(succeeded["B"]) == 4


def test_budget_reconcile_idempotency():
    from app.db import SessionLocal
    s = SessionLocal()
    set_budget(s, scope="org", scope_id="recon-org-v3", limit_usd=1.00)
    r = reserve(s, org_id="recon-org-v3", user_id=None, amount_usd=0.40, execution_id=7001)
    first = reconcile(s, r.id, actual_usd=0.20)
    before = balance(s, scope="org", scope_id="recon-org-v3")
    second = reconcile(s, r.id, actual_usd=0.99)
    after = balance(s, scope="org", scope_id="recon-org-v3")
    assert second["adjustment_written"] is False
    assert before == after
    s.close()


def test_budget_cross_org_reservation_isolation():
    from app.db import SessionLocal
    s = SessionLocal()
    set_budget(s, scope="org", scope_id="orgX", limit_usd=1.00)
    set_budget(s, scope="org", scope_id="orgY", limit_usd=1.00)
    r = reserve(s, org_id="orgX", user_id=None, amount_usd=0.50, execution_id=8001)
    assert balance(s, scope="org", scope_id="orgY")["reserved_usd"] == 0.0
    assert balance(s, scope="org", scope_id="orgX")["reserved_usd"] == pytest.approx(0.50)
    s.close()


# ---------------------------------------------------------------------------
# 4. Onboarding sync
# ---------------------------------------------------------------------------

def test_provider_base_url_rejects_credentials_and_private_when_disabled():
    from app.services.providers.openai_compatible import validate_base_url
    with pytest.raises(ValueError):
        validate_base_url("https://user:pass@example.com/v1")
    with pytest.raises(ValueError):
        validate_base_url("http://127.0.0.1:8080/v1", allow_private_hosts=False)


def test_onboarding_sync_does_not_leak_secret_in_errors(client, admin_token, db_session):
    from app.models import Provider
    p = Provider(name="p", kind="openai-compatible", base_url="https://api.example.com/v1", is_enabled=True, is_healthy=True, organization_id=1)
    db_session.add(p); db_session.commit(); pid = p.id

    import app.api.onboarding as onb
    class BoomDiscovery:
        def discover_from_provider(self, *a, **k):
            raise RuntimeError("boom secret=sk-SECRETVALUE")
    onb.discovery = BoomDiscovery()
    os.environ["OPENCODE_API_KEY"] = "sk-FAKEKEY"
    try:
        resp = client.post(f"/onboarding/sync?provider_id={pid}", headers={"Authorization": f"Bearer {admin_token}"})
    finally:
        del os.environ["OPENCODE_API_KEY"]
        onb.discovery = None
    body = resp.text
    assert "sk-SECRETVALUE" not in body
    assert "sk-FAKEKEY" not in body


@pytest.mark.regression
def test_onboarding_sync_error_sanitization_strict(client, admin_token, db_session):
    from app.models import Provider
    p = Provider(name="p2", kind="openai-compatible", base_url="https://api.example.com/v1", is_enabled=True, is_healthy=True, organization_id=1)
    db_session.add(p); db_session.commit(); pid = p.id

    import app.services.discovery as real_disc
    orig = getattr(real_disc, "discover_from_provider", None)
    def boom(*a, **k):
        raise RuntimeError("raw internal detail")
    real_disc.discover_from_provider = boom
    os.environ["OPENCODE_API_KEY"] = "sk-FAKEKEY"
    try:
        resp = client.post(f"/onboarding/sync?provider_id={pid}", headers={"Authorization": f"Bearer {admin_token}"})
    finally:
        if orig is None:
            delattr(real_disc, "discover_from_provider")
        else:
            real_disc.discover_from_provider = orig
        del os.environ["OPENCODE_API_KEY"]
    assert "raw internal detail" not in resp.text


# ---------------------------------------------------------------------------
# 5. benchmark_arms CLI
# ---------------------------------------------------------------------------

def test_benchmark_arms_missing_key_exits_2():
    env = dict(os.environ)
    env.pop("OPENCODE_API_KEY", None)
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "benchmark_arms.py"), "--real"],
        cwd=str(BACKEND_ROOT),
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    assert proc.returncode == 2


def test_benchmark_arms_fake_key_never_printed():
    fake = "sk-FAKESECRETVALUE12345"
    env = dict(os.environ)
    env["OPENCODE_API_KEY"] = fake
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "benchmark_arms.py"), "--mock"],
        cwd=str(BACKEND_ROOT),
        capture_output=True,
        text=True,
        env=env,
        timeout=180,
    )
    combined = (proc.stdout or "") + (proc.stderr or "")
    assert fake not in combined


# ---------------------------------------------------------------------------
# 6. Estimation numeric abuse
# ---------------------------------------------------------------------------

def test_estimation_handles_crafted_extreme_pricing_without_crash():
    profile = SimpleNamespace(primary_domain="general", secondary_domains=[], needs_validation=False, context_tokens_estimate=1000, expected_output_tokens=500, extra={})
    cand = SimpleNamespace(model_id="m", input_cost=1e9, output_cost=1e9, quality=0.5, success_rate=0.5)
    est = estimate_mode("SINGLE", profile=profile, candidates=[cand])
    import math
    if est.expected_cost is not None:
        assert math.isfinite(est.expected_cost)


@pytest.mark.regression
def test_estimation_huge_tokens_not_inf():
    profile = SimpleNamespace(primary_domain="general", secondary_domains=[], needs_validation=False, context_tokens_estimate=1e308, expected_output_tokens=1e308, extra={})
    cand = SimpleNamespace(model_id="m", input_cost=1.0, output_cost=1.0, quality=0.5, success_rate=0.5)
    est = estimate_mode("SINGLE", profile=profile, candidates=[cand])
    import math
    if est.expected_cost is not None:
        assert math.isfinite(est.expected_cost)


# ---------------------------------------------------------------------------
# 7. Cache function-level
# ---------------------------------------------------------------------------

def test_cache_context_hash_includes_all_fields():
    from app.services.semantic_classifier import _cache_key
    a = _cache_key("p", {"org_id": 1, "user_id": 1, "x": 2})
    b = _cache_key("p", {"org_id": 1, "user_id": 1, "x": 3})
    assert a != b
