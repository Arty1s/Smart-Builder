"""Optional judge-model evaluation and escalation economics.

Design rules (Q1 Quality contract):

* The deterministic validator is always primary.  ``Evaluator.evaluate`` with
  ``judge_fn=None`` is a pure deterministic path: zero judge tokens/cost.
* A judge hook is *callable only* (default ``None``).  It produces an
  independent finding; disagreement with the worker's claim is flagged, never
  silently averaged away.
* Judge confidence alone never upgrades a result.  VERIFIED requires a judge
  pass **plus** an objective deterministic signal; open-ended output therefore
  caps at PARTIALLY_VERIFIED even if the judge is very confident.
* Escalation is an explicit, bounded economic decision (``escalate_to_stronger``):
  one escalation per task by default, at most two when the validator demands it
  and the remaining budget allows it.
"""

from __future__ import annotations

import inspect
from typing import Any, Callable, Mapping, Optional, Sequence

from pydantic import Field, field_validator

try:
    from .validation import (
        CheckEvidence,
        VerificationStatus,
        VerifiedResult,
        classify_result,
    )
    from .analyzer import StrictModel
except ImportError:  # direct-file import in unit tests
    from validation import (  # type: ignore
        CheckEvidence,
        VerificationStatus,
        VerifiedResult,
        classify_result,
    )
    from analyzer import StrictModel  # type: ignore


_TRUE_WORDS = frozenset(
    {"pass", "passed", "true", "yes", "verified", "ok", "accept", "accepted", "agree", "1"}
)
_FALSE_WORDS = frozenset(
    {
        "fail",
        "failed",
        "false",
        "no",
        "unverified",
        "rejected",
        "reject",
        "disagree",
        "0",
        "partially_verified",
        "partial",
    }
)
_VERIFIED_STATUSES = (VerificationStatus.VERIFIED,)


def _field(obj: Any, *names: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        for name in names:
            if name in obj:
                return obj[name]
        return default
    for name in names:
        if hasattr(obj, name):
            return getattr(obj, name)
    return default


async def _maybe_await(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


async def _call_flex(hook: Callable[..., Any], *arg_sets: tuple) -> Any:
    """Call a hook with the first arity it accepts (sync or async)."""
    last_error: Optional[TypeError] = None
    for args in arg_sets:
        try:
            return await _maybe_await(hook(*args))
        except TypeError as exc:
            last_error = exc
    if last_error is not None:
        raise last_error
    return None


# --------------------------------------------------------------------------- #
# Contracts
# --------------------------------------------------------------------------- #


class JudgeFinding(StrictModel):
    """Normalized, untrusted output of an optional judge model."""

    verdict: Optional[bool] = None  # True=pass, False=fail, None=abstain
    confidence: float = 0.0
    reasons: list[str] = Field(default_factory=list)
    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    abstained: bool = False

    @field_validator("reasons", mode="before")
    @classmethod
    def _list_reasons(cls, v: Any) -> list[str]:
        return [] if v is None else [str(item) for item in v]


class EvaluationResult(StrictModel):
    """Combined deterministic + optional judge classification."""

    status: VerificationStatus
    verification: VerifiedResult
    passed: bool = False
    worker_claim: Optional[bool] = None
    judge_used: bool = False
    judge: Optional[JudgeFinding] = None
    disagreement: bool = False
    reasons: list[str] = Field(default_factory=list)
    usage_breakdown: dict[str, Any] = Field(default_factory=dict)

    @field_validator("reasons", mode="before")
    @classmethod
    def _list_reasons(cls, v: Any) -> list[str]:
        return [] if v is None else [str(item) for item in v]


class EscalationDecision(StrictModel):
    """Explicit escalation math, with all inputs and the cap recorded."""

    allowed: bool
    expected_gain: float
    remaining_budget: float
    latency_cost: float
    net_gain: float
    affordable: bool
    worthwhile: bool
    escalations_used: int
    limit: int
    validator_demands: bool
    reason: str

    @property
    def should_escalate(self) -> bool:
        return self.allowed


def escalate_to_stronger(
    expected_gain: float,
    remaining_budget: float,
    latency_cost: float,
    *,
    escalations_used: int = 0,
    validator_demands: bool = False,
    max_escalations: int = 2,
) -> EscalationDecision:
    """Decide whether a stronger (more expensive) model is worth trying.

    Math: ``net_gain = expected_gain - latency_cost`` and escalation is only
    possible when ``remaining_budget >= latency_cost``.  The cap is one per
    task, raised to two only if the validator demands escalation *and* the
    budget can pay for it; the absolute maximum is two.
    """
    try:
        gain = float(expected_gain)
    except (TypeError, ValueError):
        gain = 0.0
    try:
        remaining = float(remaining_budget)
    except (TypeError, ValueError):
        remaining = 0.0
    try:
        cost = float(latency_cost)
    except (TypeError, ValueError):
        cost = 0.0
    try:
        used = max(0, int(escalations_used))
    except (TypeError, ValueError):
        used = 0
    try:
        hard_cap = max(0, int(max_escalations))
    except (TypeError, ValueError):
        hard_cap = 2

    net_gain = gain - cost
    affordable = remaining >= cost + 1e-9
    worthwhile = net_gain > 0
    demanded = bool(validator_demands)
    limit = min(2, hard_cap, 2 if (demanded and affordable) else 1)
    within_cap = used < limit
    allowed = bool(worthwhile and affordable and within_cap)
    comparison = ">=" if affordable else "<"
    reason = (
        f"net_gain={net_gain:.4f} (expected_gain={gain:.4f} - latency_cost={cost:.4f}); "
        f"remaining_budget={remaining:.4f} {comparison} latency_cost={cost:.4f}; "
        f"escalations_used={used} < limit={limit}; "
        f"validator_demands={str(demanded).lower()}; max_escalations={hard_cap}"
    )
    return EscalationDecision(
        allowed=allowed,
        expected_gain=gain,
        remaining_budget=remaining,
        latency_cost=cost,
        net_gain=net_gain,
        affordable=affordable,
        worthwhile=worthwhile,
        escalations_used=used,
        limit=limit,
        validator_demands=demanded,
        reason=reason,
    )


# --------------------------------------------------------------------------- #
# Normalization helpers
# --------------------------------------------------------------------------- #


def normalize_judge_finding(raw: Any) -> JudgeFinding:
    """Turn a judge response (bool/str/dict/object) into a safe finding."""
    if raw is None:
        return JudgeFinding(abstained=True, reasons=["judge returned no result"])

    if isinstance(raw, bool):
        return JudgeFinding(verdict=raw, confidence=1.0)

    if isinstance(raw, str):
        word = raw.strip().lower()
        if word in _TRUE_WORDS:
            return JudgeFinding(verdict=True, confidence=1.0)
        if word in _FALSE_WORDS:
            return JudgeFinding(verdict=False, confidence=1.0, reasons=[raw])
        return JudgeFinding(abstained=True, reasons=[raw])

    verdict_raw = _field(raw, "verdict", "passed", "ok", "finding", "result", "decision")
    status_raw = _field(raw, "status", default=None)
    if verdict_raw is None and status_raw is not None:
        status_word = str(getattr(status_raw, "value", status_raw)).strip().lower()
        if status_word in _TRUE_WORDS:
            verdict_raw = True
        elif status_word in _FALSE_WORDS:
            verdict_raw = False
    if isinstance(verdict_raw, str):
        word = verdict_raw.strip().lower()
        if word in _TRUE_WORDS:
            verdict_raw = True
        elif word in _FALSE_WORDS:
            verdict_raw = False
        else:
            verdict_raw = None

    verdict = bool(verdict_raw) if isinstance(verdict_raw, bool) else None
    try:
        confidence = float(_field(raw, "confidence", "score", default=0.0) or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))

    usage = _field(raw, "usage", "meta", default=None) or {}
    cost = _field(raw, "cost_usd", "total_cost_usd", "judge_cost_usd")
    if cost is None:
        cost = _field(usage, "cost_usd", "total_cost", "cost", "judge_cost_usd", default=0.0)
    try:
        cost_usd = max(0.0, float(cost or 0.0))
    except (TypeError, ValueError):
        cost_usd = 0.0

    input_tokens = _field(usage, "input_tokens", "prompt_tokens", default=None)
    if input_tokens is None:
        input_tokens = _field(raw, "input_tokens", "prompt_tokens", default=0)
    output_tokens = _field(usage, "output_tokens", "completion_tokens", default=None)
    if output_tokens is None:
        output_tokens = _field(raw, "output_tokens", "completion_tokens", default=0)
    try:
        in_tok = max(0, int(input_tokens or 0))
        out_tok = max(0, int(output_tokens or 0))
    except (TypeError, ValueError):
        in_tok, out_tok = 0, 0

    reasons_raw = _field(raw, "reasons", "reason", "feedback", "explanation", default=[])
    if isinstance(reasons_raw, (str, int, float, bool)) or reasons_raw is None:
        reasons = [] if reasons_raw is None else [str(reasons_raw)]
    else:
        reasons = [str(item) for item in reasons_raw]

    return JudgeFinding(
        verdict=verdict,
        confidence=confidence,
        reasons=reasons,
        cost_usd=cost_usd,
        input_tokens=in_tok,
        output_tokens=out_tok,
        abstained=verdict is None,
    )


def _as_verified_result(value: Any) -> VerifiedResult:
    if isinstance(value, VerifiedResult):
        return value
    if isinstance(value, Mapping):
        return VerifiedResult.model_validate(dict(value))
    if hasattr(value, "model_dump"):
        return VerifiedResult.model_validate(value.model_dump())
    raise TypeError("verification must be a VerifiedResult or a mapping")


# --------------------------------------------------------------------------- #
# Evaluator
# --------------------------------------------------------------------------- #


class Evaluator:
    """Independent optional judge evaluation on top of deterministic checks."""

    def __init__(
        self,
        judge_fn: Optional[Callable[..., Any]] = None,
        *,
        max_escalations: int = 2,
    ) -> None:
        if judge_fn is not None and not callable(judge_fn):
            raise TypeError("judge_fn must be callable or None")
        self.judge_fn = judge_fn
        self.max_escalations = min(2, max(0, int(max_escalations)))

    async def evaluate(
        self,
        task_output: Any,
        acceptance_criteria: Any = None,
        *,
        judge_fn: Optional[Callable[..., Any]] = None,
        worker_claim: Optional[bool] = None,
        verification: Any = None,
        check_results: Mapping[str, Sequence[str]] | None = None,
        context: Any = None,
    ) -> EvaluationResult:
        """Classify ``task_output`` and optionally cross-check with a judge.

        ``judge_fn`` may be sync or async and accept 1-3 arguments:
        ``(output, criteria, context)``, ``(output, criteria)`` or ``(output,)``.
        """
        fn = self.judge_fn if judge_fn is None else judge_fn
        if fn is not None and not callable(fn):
            raise TypeError("judge_fn must be callable or None")

        if verification is not None:
            verified = _as_verified_result(verification)
        else:
            verified = classify_result(
                task_output, acceptance_criteria, check_results=check_results
            )

        claim = worker_claim
        if claim is None:
            if verified.status == VerificationStatus.FAILED:
                claim = False
            elif verified.status in _VERIFIED_STATUSES or (
                verified.status == VerificationStatus.PARTIALLY_VERIFIED
            ):
                claim = True

        usage = {
            "deterministic_cost_usd": 0.0,
            "judge_cost_usd": 0.0,
            "judge_input_tokens": 0,
            "judge_output_tokens": 0,
            "total_cost_usd": 0.0,
        }
        reasons = list(verified.reasons)

        if fn is None:
            return EvaluationResult(
                status=verified.status,
                verification=verified,
                passed=verified.passed,
                worker_claim=claim,
                judge_used=False,
                disagreement=False,
                reasons=reasons,
                usage_breakdown=usage,
            )

        try:
            raw = await _call_flex(
                fn,
                (task_output, acceptance_criteria, context),
                (task_output, acceptance_criteria),
                (task_output,),
            )
        except Exception as exc:
            reasons.append(f"judge_error: {type(exc).__name__}: {exc}")
            return EvaluationResult(
                status=verified.status,
                verification=verified,
                passed=verified.passed,
                worker_claim=claim,
                judge_used=True,
                disagreement=False,
                reasons=reasons,
                usage_breakdown=usage,
            )

        finding = normalize_judge_finding(raw)
        usage["judge_cost_usd"] = finding.cost_usd
        usage["judge_input_tokens"] = finding.input_tokens
        usage["judge_output_tokens"] = finding.output_tokens
        usage["total_cost_usd"] = finding.cost_usd

        disagreement = bool(
            finding.verdict is not None
            and claim is not None
            and finding.verdict != claim
        )
        if disagreement:
            reasons.append(
                "disagreement: worker claim "
                f"({claim}) != judge finding ({finding.verdict})"
            )
        if finding.abstained:
            reasons.append("judge abstained (no verdict)")
        reasons.extend(f"judge: {reason}" for reason in finding.reasons)

        judge_evidence = CheckEvidence(
            check="judge",
            source="judge",
            passed=bool(finding.verdict),
            reasons=list(finding.reasons) or [
                f"confidence={finding.confidence:.3f}, verdict={finding.verdict}"
            ],
        )
        verified_with_judge = verified.model_copy(
            update={"evidence": [*verified.evidence, judge_evidence]}
        )

        status = verified.status
        # A judge never overrides a hard deterministic failure.  Disagreement
        # downgrades any positive classification: conflicting evidence is not
        # verification.
        if status != VerificationStatus.FAILED:
            if disagreement:
                status = VerificationStatus.UNVERIFIED
            elif finding.verdict is True:
                # Confidence alone is insufficient: an objective deterministic
                # signal is mandatory for VERIFIED.  Self-check-only/open-ended
                # output stays capped at PARTIALLY_VERIFIED.
                if verified.objective_signals > 0:
                    status = VerificationStatus.VERIFIED
                elif status == VerificationStatus.UNVERIFIED:
                    status = VerificationStatus.PARTIALLY_VERIFIED
            elif finding.verdict is False:
                status = VerificationStatus.UNVERIFIED

        if status != verified.status:
            reasons.append(f"status {verified.status.value} -> {status.value}")

        return EvaluationResult(
            status=status,
            verification=verified_with_judge,
            passed=status in (VerificationStatus.VERIFIED, VerificationStatus.PARTIALLY_VERIFIED),
            worker_claim=claim,
            judge_used=True,
            judge=finding,
            disagreement=disagreement,
            reasons=reasons,
            usage_breakdown=usage,
        )

    def escalate_to_stronger(
        self,
        expected_gain: float,
        remaining_budget: float,
        latency_cost: float,
        **kwargs: Any,
    ) -> EscalationDecision:
        """Module-level economics with this evaluator's hard cap applied."""
        kwargs.setdefault("max_escalations", self.max_escalations)
        return escalate_to_stronger(expected_gain, remaining_budget, latency_cost, **kwargs)


__all__ = [
    "JudgeFinding",
    "EvaluationResult",
    "EscalationDecision",
    "escalate_to_stronger",
    "normalize_judge_finding",
    "Evaluator",
]
