"""Comparative benchmark harness: identical cases, injected callables only.

The harness performs no network I/O itself: it calls the callables supplied in
``chat_fn_per_model``.  A model without a callable gets an ``UNKNOWN`` entry
with no score, latency, tokens or cost -- rival performance is never invented.
"""

from __future__ import annotations

import asyncio
import inspect
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field, field_validator

try:  # package import
    from .evidence import EvidenceLevel
    from .methodology import METHODOLOGY_VERSION, QUALITY_CAVEAT
except ImportError:  # direct-file import
    from evidence import EvidenceLevel  # type: ignore
    from methodology import METHODOLOGY_VERSION, QUALITY_CAVEAT  # type: ignore

__all__ = ["BenchmarkModelResult", "run_comparative_benchmark"]

_INPUT_KEYS = ("input_cost_per_1m", "input_per_1m_usd", "input_per_1m")
_OUTPUT_KEYS = ("output_cost_per_1m", "output_per_1m_usd", "output_per_1m")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class BenchmarkModelResult(StrictModel):
    """Validated per-model result; see ``run_comparative_benchmark``."""

    model: str
    score: float | None = None
    latency_ms: float | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    tokens: int | None = None
    cost: float | None = None
    evidence: EvidenceLevel = EvidenceLevel.UNKNOWN
    notes: list[str] = Field(default_factory=list)
    cases_run: int = 0
    cases_failed: int = 0
    is_ours: bool | None = None

    @field_validator("latency_ms", mode="before")
    @classmethod
    def _coerce_latency(cls, value: Any) -> Any:
        if isinstance(value, int):
            return float(value)
        return value


def _as_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, str):
        return {"prompt": value}
    if hasattr(value, "model_dump"):
        return dict(value.model_dump())
    if hasattr(value, "__dict__"):
        return {k: v for k, v in vars(value).items() if not k.startswith("_")}
    return {}


def _rate(row: Mapping[str, Any], keys: tuple[str, ...]) -> Decimal | None:
    for key in keys:
        if row.get(key) is None:
            continue
        try:
            dec = Decimal(str(row[key]))
        except (InvalidOperation, TypeError, ValueError):
            continue
        if dec.is_finite() and dec >= 0:
            return dec
    return None


def _price_row(model: str, price_rows: Any) -> Mapping[str, Any] | None:
    if isinstance(price_rows, Mapping):
        row = price_rows.get(model)
        return row if isinstance(row, Mapping) else None
    if isinstance(price_rows, (list, tuple)):
        for row in price_rows:
            if not isinstance(row, Mapping):
                continue
            if any(str(row.get(key)) == model for key in ("model", "model_id", "name")):
                return row
    return None


def _extract_output(result: Any) -> str | None:
    if isinstance(result, str):
        return result
    if not isinstance(result, Mapping):
        return None
    for key in ("output", "content", "text", "response", "answer", "completion", "result"):
        value = result.get(key)
        if value is not None:
            return str(value)
    choices = result.get("choices")
    if isinstance(choices, (list, tuple)) and choices:
        first = _as_dict(choices[0])
        message = first.get("message")
        if isinstance(message, Mapping) and message.get("content") is not None:
            return str(message["content"])
        if first.get("text") is not None:
            return str(first["text"])
    return None


def _extract_tokens(result: Any) -> tuple[int | None, int | None]:
    if not isinstance(result, Mapping):
        return None, None
    source: Mapping[str, Any] = result
    usage = result.get("usage")
    if isinstance(usage, Mapping):
        source = usage
    def read(*keys: str) -> int | None:
        for key in keys:
            if source.get(key) is not None:
                try:
                    return int(source[key])
                except (TypeError, ValueError):
                    return None
        return None
    return read("input_tokens", "prompt_tokens", "tokens_in"), read("output_tokens", "completion_tokens", "tokens_out")


def _normalise(text: str) -> str:
    return " ".join(str(text).strip().lower().split())


def _invoke(
    fn: Callable[[dict[str, Any]], Any], case: dict[str, Any], timeout_s: float
) -> tuple[Any, float | None, list[str]]:
    """Run one callable with a timeout; sync and async callables both work."""

    notes: list[str] = []
    started = time.perf_counter()
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        future = pool.submit(fn, case)
        try:
            result = future.result(timeout=timeout_s)
        except FuturesTimeout:
            future.cancel()
            notes.append("Case timed out after " + str(timeout_s) + "s; no result recorded.")
            return None, None, notes
        except Exception as exc:  # noqa: BLE001 - report, never fabricate a result
            notes.append(
                "Callable raised " + type(exc).__name__ + ": " + str(exc) + "; no result recorded."
            )
            return None, None, notes
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    if inspect.isawaitable(result):
        remaining = max(0.001, timeout_s - (time.perf_counter() - started))

        async def _bounded(awaitable: Any, limit: float) -> Any:
            return await asyncio.wait_for(awaitable, limit)

        async_pool = ThreadPoolExecutor(max_workers=1)
        try:
            result = async_pool.submit(
                asyncio.run, _bounded(result, remaining)
            ).result(timeout=remaining + 1.0)
        except FuturesTimeout:
            notes.append("Async callable timed out after " + str(timeout_s) + "s.")
            return None, None, notes
        except Exception as exc:  # noqa: BLE001
            notes.append(
                "Async callable raised " + type(exc).__name__ + ": " + str(exc) + "; no result recorded."
            )
            return None, None, notes
        finally:
            async_pool.shutdown(wait=False, cancel_futures=True)

    latency_ms = round((time.perf_counter() - started) * 1000, 3)
    return result, latency_ms, notes


def run_comparative_benchmark(
    task_cases: Sequence[Any],
    chat_fn_per_model: Mapping[str, Callable[[dict[str, Any]], Any]],
    *,
    ours_model_key: str | None = None,
    rival_models: Sequence[str] = (),
    timeout_s: float = 10.0,
    price_rows: Any = None,
) -> dict[str, dict[str, Any]]:
    """Run the same cases through every supplied callable.

    Returns ``{model: {score, latency, tokens, cost, evidence, ...}}``.
    ``rival_models`` names competitors that have no callable: they receive
    ``UNKNOWN`` entries with no numeric values.  ``price_rows`` may be a mapping
    keyed by model or a list of rows; missing pricing yields ``cost=None``.
    """

    cases = [_as_dict(case) for case in (task_cases or [])]
    all_models: list[str] = []
    for model in [*chat_fn_per_model.keys(), *rival_models]:
        if str(model) not in all_models:
            all_models.append(str(model))
    if ours_model_key is not None and str(ours_model_key) not in all_models:
        all_models.append(str(ours_model_key))

    results: dict[str, dict[str, Any]] = {}
    for model in all_models:
        fn = chat_fn_per_model.get(model)
        notes: list[str] = []
        is_ours = True if model == ours_model_key else (False if model in rival_models else None)

        if not callable(fn):
            notes.append(
                "No callable supplied for model '"
                + model
                + "'; no score, latency, tokens or cost was invented (evidence UNKNOWN)."
            )
            notes.append("Quality caveat: " + QUALITY_CAVEAT + ".")
            results[model] = BenchmarkModelResult(
                model=model,
                score=None,
                latency_ms=None,
                tokens_in=None,
                tokens_out=None,
                tokens=None,
                cost=None,
                evidence=EvidenceLevel.UNKNOWN,
                notes=notes,
                cases_run=0,
                cases_failed=0,
                is_ours=is_ours,
            ).model_dump(mode="json")
            results[model].update(
                {"latency": None, "cost_usd": None, "methodology_version": METHODOLOGY_VERSION}
            )
            continue

        latencies: list[float] = []
        tokens_in: int = 0
        tokens_out: int = 0
        outputs: list[str | None] = []
        failures = 0
        for case in cases:
            result, latency_ms, case_notes = _invoke(fn, case, timeout_s)
            notes.extend(case_notes)
            if latency_ms is not None:
                latencies.append(latency_ms)
            if result is None:
                failures += 1
                outputs.append(None)
                continue
            tin, tout = _extract_tokens(result)
            tokens_in += tin or 0
            tokens_out += tout or 0
            outputs.append(_extract_output(result))

        scored = 0
        scored_count = 0
        for index, case in enumerate(cases):
            reference = case.get("reference_answer")
            answer = outputs[index] if index < len(outputs) else None
            if reference is None or answer is None:
                notes.append(
                    "Case "
                    + str(index)
                    + " excluded from score: reference answer or model output unavailable."
                )
                continue
            scored_count += 1
            if _normalise(answer) == _normalise(str(reference)):
                scored += 1
        score = round(scored / scored_count, 4) if scored_count else None
        if score is None:
            notes.append(
                "Score not computed: no case supplied a comparable reference answer "
                "(no score invented)."
            )
        notes.append(
            "Score is exact-match over identical harness cases; "
            + QUALITY_CAVEAT
            + "."
        )

        row = _price_row(model, price_rows)
        in_rate = _rate(row, _INPUT_KEYS) if row is not None else None
        out_rate = _rate(row, _OUTPUT_KEYS) if row is not None else None
        if in_rate is None or out_rate is None:
            cost: float | None = None
            notes.append(
                "Cost Unknown: no usable per-1M USD input/output rate supplied for '"
                + model
                + "' (never $0)."
            )
        else:
            exact = (
                Decimal(tokens_in) * in_rate + Decimal(tokens_out) * out_rate
            ) / Decimal("1000000")
            cost = float(exact.quantize(Decimal("0.0001")))
            if cost == 0.0 and exact > 0:
                notes.append(
                    "Cost is below the 4-decimal USD display precision; "
                    "reported as 0.0000, not as free."
                )

        latency_ms_avg = round(sum(latencies) / len(latencies), 3) if latencies else None
        total_tokens = (tokens_in + tokens_out) if (tokens_in or tokens_out) else None
        result_model = BenchmarkModelResult(
            model=model,
            score=score,
            latency_ms=latency_ms_avg,
            tokens_in=tokens_in if tokens_in else None,
            tokens_out=tokens_out if tokens_out else None,
            tokens=total_tokens,
            cost=cost,
            evidence=EvidenceLevel.MEASURED,
            notes=notes,
            cases_run=len(cases) - failures,
            cases_failed=failures,
            is_ours=is_ours,
        )
        payload = result_model.model_dump(mode="json")
        payload.update(
            {
                "latency": (latency_ms_avg / 1000.0) if latency_ms_avg is not None else None,
                "cost_usd": cost,
                "methodology_version": METHODOLOGY_VERSION,
            }
        )
        results[model] = payload

    return results


if __name__ == "__main__":  # pragma: no cover - inline demo
    from pprint import pprint

    cases = [
        {"prompt": "2+2?", "reference_answer": "4"},
        {"prompt": "capital of France?", "reference_answer": "Paris"},
    ]

    def ours(case: dict[str, Any]) -> dict[str, Any]:
        answer = "4" if "2+2" in case["prompt"] else "Paris"
        return {"output": answer, "usage": {"input_tokens": 100, "output_tokens": 10}}

    print("--- UNKNOWN rival (no callable) + MEASURED ours ---")
    pprint(
        run_comparative_benchmark(
            cases,
            {"ours-model": ours},
            ours_model_key="ours-model",
            rival_models=["example-rival-a", "example-rival-b"],
            timeout_s=2.0,
        )
    )
