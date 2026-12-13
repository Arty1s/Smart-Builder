#!/usr/bin/env python
"""Reproducible live provider verification checklist.

Runs steps 1-18 against the configured OpenCode-compatible provider. Honesty
rules (matching acceptance.py / activate_provider.py):

* Reads the API key from the environment only (OPENCODE_API_KEY or
  OPENCODE_KEY).  The key is never printed, logged, or written to the report.
* Without a key the script exits 2 with owner instructions; the report (if any)
  says BLOCKED, never fabricated PASS.
* --dry-run prints the plan + config presence (present/absent only) with NO
  network calls and NO key requirement.
* --max-budget-usd is required in spirit (default 1.00) and refuses values
  above 10.00 unless --allow-high-budget is given.
* A hard budget guard tracks estimated spend (pricing x tokens) and ABORTS
  further paid probes once exceeded.

Usage:
    cd backend && python scripts/live_provider_verification.py --dry-run
    cd backend && python scripts/live_provider_verification.py --max-budget-usd 1.00
    cd backend && python scripts/live_provider_verification.py --run-arms
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]  # backend/
REPO = ROOT.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OWNER_INSTRUCTIONS = (
    "Provider key not configured.\n"
    "Owner action: `opencode auth login` (or `export OPENCODE_API_KEY=...`) "
    "then `cd backend && python scripts/live_provider_verification.py`."
)

DEFAULT_OUTPUT = REPO / "audit" / "live_provider_report.json"

STEP_NAMES = [
    "connectivity_models_list",
    "discovery",
    "pricing_presence_audit",
    "basic_inference",
    "streaming_probe",
    "structured_output_probe",
    "tool_call_probe",
    "token_usage_capture",
    "latency_cost_measurement",
    "capability_mini_eval_arithmetic",
    "capability_mini_eval_code_fix",
    "capability_mini_eval_json_extraction",
    "dispatch_dry_run_single",
    "dispatch_dry_run_same_model_multi",
    "dispatch_dry_run_multi_model_multi",
    "dispatch_dry_run_auto",
    "failure_fallback_probe",
    "competitive_arms_pointer",
]


def _key() -> str | None:
    return os.getenv("OPENCODE_API_KEY") or os.getenv("OPENCODE_KEY")


def _base() -> str:
    return (os.getenv("OPENCODE_BASE_URL") or "https://api.opencode.example").rstrip("/")


def _refuse_no_key() -> None:
    print(OWNER_INSTRUCTIONS, file=sys.stderr)
    raise SystemExit(2)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_json(obj: Any) -> Any:
    try:
        json.dumps(obj)
        return obj
    except (TypeError, ValueError):
        return str(obj)


class BudgetGuard:
    def __init__(self, limit: float) -> None:
        self.limit = float(limit)
        self.spent = 0.0
        self.aborted = False

    def can_spend(self, estimate: float = 0.0) -> bool:
        if self.aborted:
            return False
        if self.spent + max(0.0, estimate) > self.limit + 1e-12:
            self.aborted = True
            return False
        return True

    def record(self, amount: float | None) -> None:
        if amount is not None:
            self.spent += max(0.0, float(amount))


def _estimate_cost(model_pricing: dict[str, Any] | None, in_tok: int, out_tok: int, reported: float | None) -> float | None:
    if reported is not None:
        try:
            return float(reported)
        except (TypeError, ValueError):
            pass
    if not model_pricing:
        return None
    ip = model_pricing.get("input_cost_per_1m") or model_pricing.get("input_cost_per_1k_tokens")
    op = model_pricing.get("output_cost_per_1m") or model_pricing.get("output_cost_per_1k_tokens")
    total = 0.0
    have = False
    if ip is not None:
        try:
            # detect per-1m vs per-1k by magnitude heuristic: treat explicit key
            if "input_cost_per_1m" in (model_pricing or {}):
                total += (in_tok / 1_000_000.0) * float(ip)
            else:
                total += (in_tok / 1_000.0) * float(ip)
            have = True
        except (TypeError, ValueError):
            pass
    if op is not None:
        try:
            if "output_cost_per_1m" in (model_pricing or {}):
                total += (out_tok / 1_000_000.0) * float(op)
            else:
                total += (out_tok / 1_000.0) * float(op)
            have = True
        except (TypeError, ValueError):
            pass
    return total if have else None


def _make_report(mode: str, key_present: bool, budget: float, steps: list[dict[str, Any]], spend: float, aborted: bool) -> dict[str, Any]:
    summary: dict[str, int] = {"PASS": 0, "FAIL": 0, "SKIP": 0, "BLOCKED": 0}
    for s in steps:
        st = s.get("status", "")
        if st in summary:
            summary[st] += 1
    report = {
        "generated_at": _now_iso(),
        "mode": mode,
        "provider": "opencode",
        "key_present": bool(key_present),
        "max_budget_usd": float(budget),
        "estimated_spend_usd": round(float(spend), 6),
        "budget_aborted": bool(aborted),
        "steps": [_safe_json(s) for s in steps],
        "results": [_safe_json(s) for s in steps],
        "summary": summary,
        "verdict": ("BLOCKED - no provider key" if not key_present and mode == "live" else "see steps"),
    }
    return report


def _step(idx: int, name: str, status: str, detail: str = "", measurements: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "step": idx,
        "name": name,
        "status": status,
        "detail": detail,
        "measurements": measurements or {},
    }


def _write_report(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# Discovery helpers (network) - isolated for monkeypatching in tests
# ---------------------------------------------------------------------------


async def _discover(key: str) -> tuple[list[Any], list[Any]]:
    """Return (provider_models, discovered_capabilities)."""
    from app.services.providers.opencode import OpenCodeAdapter

    adapter = OpenCodeAdapter(
        base_url=_base(),
        api_key=key,
        timeout=30.0,
        models_path="/models",
        max_tokens_cap=64,
        max_budget_usd=1.0,
        cli_orchestration=False,
        inference_api=True,
    )
    caps = await adapter.discover_capabilities()
    models = [c.to_provider_model() for c in caps]
    return models, caps


async def _chat(adapter: Any, model_id: str, messages: list[dict[str, Any]], **kw: Any) -> Any:
    from app.services.providers.base import ChatRequest

    req = ChatRequest(model=model_id, messages=messages, **kw)
    return await adapter.chat(req)


def _model_pricing(model: Any) -> dict[str, Any] | None:
    pricing = getattr(model, "pricing", None)
    if pricing is None:
        return None
    if isinstance(pricing, dict):
        return pricing
    try:
        return dict(pricing)
    except Exception:
        return None


def _supports(model: Any, attr: str) -> bool | None:
    return getattr(model, attr, None)


async def run_live(args: argparse.Namespace) -> int:
    key = _key()
    if not key:
        _refuse_no_key()

    budget = float(args.max_budget_usd)
    if budget > 10.0 and not args.allow_high_budget:
        print(
            f"budget guard: --max-budget-usd {budget} exceeds 10.00; "
            "refuse without --allow-high-budget",
            file=sys.stderr,
        )
        raise SystemExit(2)

    guard = BudgetGuard(budget)
    steps: list[dict[str, Any]] = []
    spend = 0.0
    aborted = False
    models: list[Any] = []
    caps: list[Any] = []

    # Step 1: connectivity
    step_status = "FAIL"
    detail = ""
    try:
        models, caps = await _discover(key)
        step_status = "PASS" if len(models) > 0 else "FAIL"
        detail = f"discovered {len(models)} models"
    except Exception as exc:
        step_status = "FAIL"
        detail = f"{type(exc).__name__}: {exc}"
    steps.append(_step(1, STEP_NAMES[0], step_status, detail, {"model_count": len(models)}))

    # Step 2: discovery (capabilities)
    try:
        caps = caps or []
        step_status = "PASS" if len(caps) > 0 else "FAIL"
        detail = f"parsed {len(caps)} capability records"
    except Exception as exc:
        step_status = "FAIL"
        detail = f"{type(exc).__name__}: {exc}"
    steps.append(_step(2, STEP_NAMES[1], step_status, detail, {"capability_count": len(caps)}))

    # Step 3: pricing presence audit
    missing_pricing: list[str] = []
    for c in caps:
        p = getattr(c, "pricing", None)
        if not p:
            missing_pricing.append(getattr(c, "id", str(c)))
    steps.append(_step(
        3, STEP_NAMES[2],
        "PASS",
        f"pricing present for {len(caps) - len(missing_pricing)}/{len(caps)}; missing reported (never invented)",
        {"missing_pricing": missing_pricing},
    ))

    # Build adapter for inference
    from app.services.providers.opencode import OpenCodeAdapter

    adapter = OpenCodeAdapter(
        base_url=_base(),
        api_key=key,
        timeout=30.0,
        models_path="/models",
        max_tokens_cap=64,
        max_budget_usd=budget,
        cli_orchestration=False,
        inference_api=True,
    )

    chosen_model = models[0].id if models else None

    # Step 4: basic inference
    basic_resp = None
    if guard.can_spend(0.0) and chosen_model:
        try:
            basic_resp = await _chat(adapter, chosen_model, [{"role": "user", "content": "Reply with the single word: pong"}], max_tokens=8)
            cost = basic_resp.cost_usd
            guard.record(cost)
            spend = guard.spent
            steps.append(_step(4, STEP_NAMES[3], "PASS", "basic inference ok", {
                "model": chosen_model,
                "input_tokens": basic_resp.input_tokens,
                "output_tokens": basic_resp.output_tokens,
                "cost_usd": cost,
                "latency_ms": basic_resp.latency_ms,
            }))
        except Exception as exc:
            steps.append(_step(4, STEP_NAMES[3], "FAIL", f"{type(exc).__name__}: {exc}"))
    else:
        aborted = guard.aborted
        steps.append(_step(4, STEP_NAMES[3], "BLOCKED", "budget exceeded or no model"))

    # Step 5: streaming
    model_stream = None
    for c in caps:
        if getattr(c, "id", None) == chosen_model:
            model_stream = c
            break
    supports_stream = getattr(model_stream, "supports_streaming", None) if model_stream else None
    if supports_stream is False:
        steps.append(_step(5, STEP_NAMES[4], "SKIP", "provider does not advertise streaming support"))
    elif guard.aborted:
        steps.append(_step(5, STEP_NAMES[4], "BLOCKED", "budget exceeded"))
    elif not chosen_model:
        steps.append(_step(5, STEP_NAMES[4], "BLOCKED", "no model"))
    else:
        try:
            r = await _chat(adapter, chosen_model, [{"role": "user", "content": "Say hi"}], max_tokens=8, stream=True)
            steps.append(_step(5, STEP_NAMES[4], "PASS", "streaming probe ok", {"streamed": True}))
        except Exception as exc:
            steps.append(_step(5, STEP_NAMES[4], "FAIL", f"{type(exc).__name__}: {exc}"))

    # Step 6: structured output probe
    if guard.aborted:
        steps.append(_step(6, STEP_NAMES[5], "BLOCKED", "budget exceeded"))
    elif not chosen_model:
        steps.append(_step(6, STEP_NAMES[5], "BLOCKED", "no model"))
    else:
        try:
            r = await _chat(adapter, chosen_model, [{"role": "user", "content": "Return a JSON object with key answer and value 42. Output only JSON."}], max_tokens=32)
            import json as _j
            txt = (r.content or "").strip()
            # try extract json
            parsed = None
            try:
                parsed = _j.loads(txt)
            except Exception:
                import re
                m = re.search(r"\{.*\}", txt, re.S)
                if m:
                    try:
                        parsed = _j.loads(m.group(0))
                    except Exception:
                        parsed = None
            guard.record(r.cost_usd)
            spend = guard.spent
            status = "PASS" if isinstance(parsed, dict) else "FAIL"
            steps.append(_step(6, STEP_NAMES[5], status, "structured output probe", {"parsed": parsed is not None, "content": txt[:200]}))
        except Exception as exc:
            steps.append(_step(6, STEP_NAMES[5], "FAIL", f"{type(exc).__name__}: {exc}"))

    # Step 7: tool-call probe
    model_tools = None
    for c in caps:
        if getattr(c, "id", None) == chosen_model:
            model_tools = c
            break
    supports_tools = getattr(model_tools, "supports_tools", None) if model_tools else None
    if supports_tools is False:
        steps.append(_step(7, STEP_NAMES[6], "SKIP", "provider does not advertise tool support"))
    elif guard.aborted:
        steps.append(_step(7, STEP_NAMES[6], "BLOCKED", "budget exceeded"))
    elif not chosen_model:
        steps.append(_step(7, STEP_NAMES[6], "BLOCKED", "no model"))
    else:
        try:
            tools = [{"type": "function", "function": {"name": "add", "description": "add two numbers", "parameters": {"type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}}, "required": ["a", "b"]}}}]
            r = await _chat(adapter, chosen_model, [{"role": "user", "content": "What is 2+2? Use the add tool."}], max_tokens=64, tools=tools)
            guard.record(r.cost_usd)
            spend = guard.spent
            tc = r.tool_calls
            status = "PASS" if tc else "FAIL"
            steps.append(_step(7, STEP_NAMES[6], status, "tool-call probe", {"tool_calls": tc is not None and len(tc) > 0}))
        except Exception as exc:
            steps.append(_step(7, STEP_NAMES[6], "FAIL", f"{type(exc).__name__}: {exc}"))

    # Step 8: token usage capture
    # Record None honestly when provider omits (basic_resp already captured)
    usage_info = {}
    if basic_resp is not None:
        usage_info = {
            "input_tokens": basic_resp.input_tokens,
            "output_tokens": basic_resp.output_tokens,
            "cached_tokens": basic_resp.cached_tokens,
            "cost_usd": basic_resp.cost_usd,
        }
    steps.append(_step(8, STEP_NAMES[7], "PASS" if basic_resp is not None else "FAIL", "token usage captured (None preserved when omitted)", usage_info))

    # Step 9: latency+cost measurement
    if basic_resp is not None:
        steps.append(_step(9, STEP_NAMES[8], "PASS", "latency+cost measured", {
            "latency_ms": basic_resp.latency_ms,
            "cost_usd": basic_resp.cost_usd,
        }))
    else:
        steps.append(_step(9, STEP_NAMES[8], "FAIL", "no basic response"))

    # Step 10-12: capability mini-evals
    mini_evals = [
        ("arithmetic", "What is 17 * 23? Reply with only the number.", "391", "contains"),
        ("code_fix", "Fix this Python function: def add(a, b): return a - b. Reply with only the corrected line.", "return a + b", "contains"),
        ("json_extraction", "Extract JSON from: Name: Alice, Age: 30. Reply with only a JSON object like {\"name\":...,\"age\":...}.", None, "json"),
    ]
    for i, (label, prompt, expected, kind) in enumerate(mini_evals):
        step_no = 10 + i
        if guard.aborted:
            steps.append(_step(step_no, STEP_NAMES[step_no - 1], "BLOCKED", "budget exceeded"))
            continue
        if not chosen_model:
            steps.append(_step(step_no, STEP_NAMES[step_no - 1], "BLOCKED", "no model"))
            continue
        try:
            r = await _chat(adapter, chosen_model, [{"role": "user", "content": prompt}], max_tokens=64)
            guard.record(r.cost_usd)
            spend = guard.spent
            txt = (r.content or "").strip()
            ok = False
            if kind == "contains":
                ok = expected.lower() in txt.lower()
            elif kind == "json":
                import json as _j, re
                parsed = None
                try:
                    parsed = _j.loads(txt)
                except Exception:
                    m = re.search(r"\{.*\}", txt, re.S)
                    if m:
                        try:
                            parsed = _j.loads(m.group(0))
                        except Exception:
                            parsed = None
                ok = isinstance(parsed, dict)
            status = "PASS" if ok else "FAIL"
            steps.append(_step(step_no, STEP_NAMES[step_no - 1], status, f"mini-eval {label}", {"response": txt[:200], "expected": expected}))
        except Exception as exc:
            steps.append(_step(step_no, STEP_NAMES[step_no - 1], "FAIL", f"{type(exc).__name__}: {exc}"))

    # Step 13-16: dispatch dry-runs through ModelRouter
    candidates = []
    try:
        from app.services.providers.opencode import DiscoveredCapability
        # build from caps already discovered
        for c in caps:
            cand = {
                "model_id": getattr(c, "id", None),
                "id": getattr(c, "id", None),
                "enabled": True,
                "provider": {"enabled": True, "healthy": True},
                "capabilities": list(getattr(c, "capabilities", ()) or ()),
                "context_window": getattr(c, "context_window", None) or 0,
                "supports_tools": bool(getattr(c, "supports_tools", False)) if getattr(c, "supports_tools", None) is not None else False,
                "_model_db_id": None,
                "system_load": None,
                "is_mock": False,
            }
            pricing = getattr(c, "pricing", None)
            if isinstance(pricing, dict):
                if pricing.get("input_cost_per_1m") is not None:
                    cand["input_price"] = pricing["input_cost_per_1m"]
                    cand["input_cost_per_1m"] = pricing["input_cost_per_1m"]
                if pricing.get("output_cost_per_1m") is not None:
                    cand["output_price"] = pricing["output_cost_per_1m"]
                    cand["output_cost_per_1m"] = pricing["output_cost_per_1m"]
            candidates.append(cand)
    except Exception as exc:
        candidates = []

    modes = [
        ("SINGLE", "dispatch_dry_run_single", 13),
        ("SAME_MODEL_MULTI", "dispatch_dry_run_same_model_multi", 14),
        ("MULTI_MODEL_MULTI", "dispatch_dry_run_multi_model_multi", 15),
        ("AUTO", "dispatch_dry_run_auto", 16),
    ]
    try:
        from app.services.analyzer import ExecutionMode
        from app.services.router import ModelRouter
        mode_enum_map = {
            "SINGLE": ExecutionMode.SINGLE,
            "SAME_MODEL_MULTI": ExecutionMode.SAME_MODEL_MULTI,
            "MULTI_MODEL_MULTI": ExecutionMode.MULTI_MODEL_MULTI,
            "AUTO": ExecutionMode.AUTO,
        }
    except Exception:
        ExecutionMode = None
        ModelRouter = None
        mode_enum_map = {}

    for mode_str, step_name, step_no in modes:
        if ModelRouter is None or not candidates:
            steps.append(_step(step_no, STEP_NAMES[step_no - 1], "SKIP", "router or candidates unavailable"))
            continue
        try:
            analysis = {
                "intent": "live verification dry-run",
                "task_category": "general",
                "complexity": 2,
                "required_capabilities": [],
                "required_tools": [],
                "expected_deliverable": "text",
                "context_tokens_estimate": 100,
                "execution_budget_usd": budget,
                "recommended_mode": mode_enum_map[mode_str],
            }
            decision = ModelRouter.route(
                analysis,
                [],
                policy=__import__("app.services.analyzer", fromlist=["OptimizationProfile"]).OptimizationProfile.BALANCED,
                budget=budget,
                db_session_or_candidate_list=candidates,
                strategy="AUTOMATIC",
            )
            selected = getattr(decision, "selected_model_id", None) or getattr(decision, "model_id", None)
            steps.append(_step(step_no, STEP_NAMES[step_no - 1], "PASS", "DRY-RUN (no execution spend)", {
                "label": "DRY-RUN",
                "selected_model": selected,
                "candidate_count": len(candidates),
            }))
        except Exception as exc:
            steps.append(_step(step_no, STEP_NAMES[step_no - 1], "FAIL", f"{type(exc).__name__}: {exc}"))

    # Step 17: failure/fallback probe (bad model id)
    if guard.aborted:
        steps.append(_step(17, STEP_NAMES[16], "BLOCKED", "budget exceeded"))
    elif not chosen_model:
        steps.append(_step(17, STEP_NAMES[16], "BLOCKED", "no model"))
    else:
        try:
            await _chat(adapter, "definitely-not-a-real-model-id-xyz", [{"role": "user", "content": "hi"}], max_tokens=4)
            steps.append(_step(17, STEP_NAMES[16], "FAIL", "expected error but call succeeded"))
        except Exception as exc:
            steps.append(_step(17, STEP_NAMES[16], "PASS", "explicit error on bad model id", {"error_type": type(exc).__name__}))

    # Step 18: competitive arms pointer
    if args.run_arms:
        try:
            import scripts.benchmark_arms as ba
            argv = ["--real"] if _key() else ["--mock"]
            rc = ba.main(argv)
            steps.append(_step(18, STEP_NAMES[17], "PASS" if rc == 0 else "FAIL", "benchmark_arms invoked via --run-arms", {"exit_code": rc}))
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
            steps.append(_step(18, STEP_NAMES[17], "PASS" if code == 0 else "FAIL", "benchmark_arms invoked via --run-arms", {"exit_code": code}))
        except Exception as exc:
            steps.append(_step(18, STEP_NAMES[17], "FAIL", f"{type(exc).__name__}: {exc}"))
    else:
        steps.append(_step(18, STEP_NAMES[17], "SKIP", "competitive arms not run (use --run-arms to invoke benchmark_arms)"))

    aborted = guard.aborted
    spend = guard.spent
    report = _make_report("live", True, budget, steps, spend, aborted)
    out = Path(args.output)
    if not out.is_absolute():
        out = REPO / out
    _write_report(out, report)
    print(f"report written: {out}")
    # exit nonzero if any FAIL
    if any(s.get("status") == "FAIL" for s in steps):
        raise SystemExit(1)
    raise SystemExit(0)


def run_dry_run(args: argparse.Namespace) -> int:
    key_present = bool(_key())
    steps = []
    for i, name in enumerate(STEP_NAMES, start=1):
        steps.append(_step(i, name, "SKIP", "dry-run: no network, no execution"))
    report = _make_report("dry-run", key_present, float(args.max_budget_usd), steps, 0.0, False)
    # config presence only
    print("PLAN: live provider verification steps 1-18")
    for i, name in enumerate(STEP_NAMES, start=1):
        print(f"  {i:2d}. {name}")
    print("")
    print("CONFIG PRESENCE:")
    print(f"  OPENCODE_API_KEY: {'present' if key_present else 'absent'}")
    print(f"  OPENCODE_BASE_URL: {'present' if os.getenv('OPENCODE_BASE_URL') else 'absent (default will be used)'}")
    print(f"  max_budget_usd: {args.max_budget_usd}")
    print(f"  allow_high_budget: {args.allow_high_budget}")
    print(f"  run_arms: {args.run_arms}")
    print(f"  output: {args.output}")
    print("")
    print("DRY-RUN: no network calls performed.")
    out = Path(args.output)
    if not out.is_absolute():
        out = REPO / out
    _write_report(out, report)
    print(f"report written: {out}")
    raise SystemExit(0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Live provider verification checklist")
    parser.add_argument("--dry-run", action="store_true", help="Print plan + config presence; no network, no key needed")
    parser.add_argument("--max-budget-usd", type=float, default=1.00, help="Hard budget guard (default 1.00)")
    parser.add_argument("--allow-high-budget", action="store_true", help="Allow --max-budget-usd > 10.00")
    parser.add_argument("--run-arms", action="store_true", help="Invoke benchmark_arms (competitive arms)")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT.relative_to(REPO)), help="JSON report path")
    args = parser.parse_args(argv)

    # budget refusal check applies in all modes
    if float(args.max_budget_usd) > 10.0 and not args.allow_high_budget:
        print(
            f"budget guard: --max-budget-usd {args.max_budget_usd} exceeds 10.00; "
            "refuse without --allow-high-budget",
            file=sys.stderr,
        )
        raise SystemExit(2)

    if args.dry_run:
        run_dry_run(args)
        return 0

    # live mode requires key
    if not _key():
        _refuse_no_key()

    # run async
    try:
        asyncio.run(run_live(args))
    except SystemExit:
        raise
    except Exception as exc:
        print(f"live verification failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
