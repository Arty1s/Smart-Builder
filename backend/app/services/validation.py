"""Bounded, deterministic quality validation for task outputs.

Checks implemented:
    * structured_output  -- JSON parsing / optional jsonschema validation
    * code_compiles      -- py_compile on Python (fenced or raw) snippets
    * tests_pass         -- pytest on a snippet in a temp dir with a timeout
    * file_exists        -- required artifacts exist in the workspace
    * deliverable_completeness -- non-empty and at least ``min_length`` chars
    * review_stub        -- non-blocking placeholder / sanity notes

No check can loop: every check runs at most once and ``suggested_action`` is
bounded to at most one escalation before failing.

Result classification (``VerifiedResult``) is *derived from the deterministic
checks above* and is deliberately conservative:

    FAILED              malformed/empty output or any hard check failure
    VERIFIED            at least one objective deterministic check passed and
                        no check failed
    PARTIALLY_VERIFIED  only self-checks (completeness/review) are available;
                        open-ended output can never reach VERIFIED that way
    UNVERIFIED          no usable deterministic signal at all

An optional judge hook lives in ``evaluator.py``; it never replaces these
deterministic rules (see ``Evaluator.evaluate``).
"""

from __future__ import annotations

import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
from enum import Enum
from pathlib import Path
from typing import Any, Literal, Mapping, Sequence

from pydantic import Field, field_validator

try:
    from .analyzer import StrictModel, hybridmethod
except ImportError:  # direct-file import in unit tests
    from analyzer import StrictModel, hybridmethod  # type: ignore

try:  # optional dependency; a minimal fallback validator is provided below
    import jsonschema as _jsonschema  # type: ignore
except ImportError:  # pragma: no cover - exercised only without jsonschema
    _jsonschema = None


Action = Literal["retry", "escalate", "fail"]


class VerificationStatus(str, Enum):
    """Conservative verification ladder (deterministic checks are primary)."""

    VERIFIED = "VERIFIED"
    PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"
    UNVERIFIED = "UNVERIFIED"
    FAILED = "FAILED"


# Backwards/forwards-friendly alias for callers that prefer the longer name.
VerifiedResultStatus = VerificationStatus

_CODE_FENCE = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.I | re.S)
_JSON_RE = re.compile(r"\b(json|schema|structured|jsonl)\b", re.I)
_CODE_RE = re.compile(r"\b(python|py|code|script|compiles?|syntax|function|class)\b", re.I)
_TEST_RE = re.compile(r"\b(tests?|pytest|unit tests?)\b", re.I)
_FILE_RE = re.compile(
    r"(?:file_exists|must (?:create|write|save)|expected file|artifact path)\s*[:=]?\s*([\w./\\-]+\.\w+)",
    re.I,
)
_MIN_LENGTH_RE = re.compile(r"min_length\s*[:=]\s*(\d+)", re.I)
_TIMEOUT_RE = re.compile(r"timeout(?:_s)?\s*[:=]\s*(\d+)", re.I)
_PLACEHOLDER_RE = re.compile(
    r"\b(TODO|TBD|FIXME|lorem ipsum|placeholder|implement me|coming soon)\b|<<<|>>>", re.I
)


# --------------------------------------------------------------------------- #
# Contracts
# --------------------------------------------------------------------------- #


class CheckEvidence(StrictModel):
    """One attributable signal contributing to a classification."""

    check: str
    source: str = "deterministic"  # deterministic | self | judge
    passed: bool
    reasons: list[str] = Field(default_factory=list)

    @field_validator("source")
    @classmethod
    def _valid_source(cls, v: str) -> str:
        if v not in {"deterministic", "self", "judge"}:
            raise ValueError(f"invalid evidence source: {v!r}")
        return v

    @field_validator("reasons", mode="before")
    @classmethod
    def _list_reasons(cls, v: Any) -> list[str]:
        return [] if v is None else [str(item) for item in v]


class VerifiedResult(StrictModel):
    """Classification of an output, with per-check evidence and reasons."""

    status: VerificationStatus
    reasons: list[str] = Field(default_factory=list)
    evidence: list[CheckEvidence] = Field(default_factory=list)
    deterministic_signals: int = 0
    objective_signals: int = 0
    open_ended: bool = False
    malformed: bool = False

    @property
    def passed(self) -> bool:
        return self.status in (
            VerificationStatus.VERIFIED,
            VerificationStatus.PARTIALLY_VERIFIED,
        )

    @field_validator("reasons", mode="before")
    @classmethod
    def _list_reasons(cls, v: Any) -> list[str]:
        return [] if v is None else [str(item) for item in v]


class ValidationReport(StrictModel):
    passed: bool
    failures: list[str] = Field(default_factory=list)
    suggested_action: Action = "fail"
    details: dict[str, Any] = Field(default_factory=dict)
    verification: VerifiedResult = Field(
        default_factory=lambda: VerifiedResult(status=VerificationStatus.UNVERIFIED)
    )

    @field_validator("suggested_action")
    @classmethod
    def _valid_action(cls, v: str) -> str:
        if v not in {"retry", "escalate", "fail"}:
            raise ValueError(f"invalid suggested_action: {v!r}")
        return v

    @field_validator("failures", mode="before")
    @classmethod
    def _list_failures(cls, v: Any) -> list[str]:
        return [] if v is None else [str(item) for item in v]


class ValidationResult(dict):
    """Dict-compatible view over :class:`ValidationReport`.

    Supports ``result["passed"]``, ``result.passed``, ``isinstance(result, dict)``
    and ``result.report`` so both dict-style and attribute-style callers work.
    """

    def __init__(self, report: ValidationReport) -> None:
        self.report = report
        super().__init__(
            passed=report.passed,
            failures=list(report.failures),
            suggested_action=report.suggested_action,
            details=dict(report.details),
            status=report.verification.status.value,
            verification=report.verification.model_dump(mode="json"),
            reasons=list(report.verification.reasons),
        )

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

    @property
    def model_dump(self) -> Any:
        """Return ``model.model_dump()`` for callers expecting a pydantic model."""
        return self.report.model_dump


# --------------------------------------------------------------------------- #
# Criteria / output helpers (pure)
# --------------------------------------------------------------------------- #


def criteria_text(acceptance_criteria: Any) -> str:
    """Flatten any criteria shape into a single lower-case-friendly string."""
    if acceptance_criteria is None:
        return ""
    if isinstance(acceptance_criteria, str):
        return acceptance_criteria
    if isinstance(acceptance_criteria, Mapping):
        parts: list[str] = []
        for key, value in acceptance_criteria.items():
            if isinstance(value, (list, tuple, set)):
                parts.append(f"{key}: " + " ".join(str(v) for v in value))
            else:
                parts.append(f"{key}: {value}")
        return "\n".join(parts)
    if isinstance(acceptance_criteria, Sequence):
        return "\n".join(criteria_text(item) for item in acceptance_criteria)
    explicit = getattr(acceptance_criteria, "acceptance_criteria", None)
    if explicit is not None:
        return criteria_text(explicit)
    if hasattr(acceptance_criteria, "__dataclass_fields__"):
        # Execution-engine task objects: only their criteria/description matter.
        fields = getattr(acceptance_criteria, "__dataclass_fields__", {})
        parts = [
            criteria_text(getattr(acceptance_criteria, name))
            for name in ("acceptance_criteria", "criteria", "description", "task")
            if name in fields
        ]
        return "\n".join(part for part in parts if part)
    return str(acceptance_criteria)


def output_text(task_output: Any) -> str:
    if task_output is None:
        return ""
    if isinstance(task_output, str):
        return task_output
    if isinstance(task_output, (dict, list, tuple)):
        return json.dumps(task_output, ensure_ascii=False, default=str, indent=2)
    if hasattr(task_output, "model_dump"):
        try:
            return json.dumps(task_output.model_dump(mode="json"), ensure_ascii=False, default=str, indent=2)
        except Exception:
            pass
    return str(task_output)


def _extract_schema(criteria: str) -> dict[str, Any] | None:
    match = re.search(r"schema\s*[:=]\s*(\{.*\})", criteria, re.I | re.S)
    if match:
        try:
            parsed = json.loads(match.group(1))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return None
    return None


def _extract_python_code(text: str) -> list[str]:
    blocks = [block.strip() for block in _CODE_FENCE.findall(text) if block.strip()]
    if blocks:
        return blocks
    stripped = text.strip()
    if re.search(r"\b(def|class|import|from|async def|print\(|assert )\b", stripped):
        return [stripped]
    return []


def _minimal_schema_check(instance: Any, schema: Mapping[str, Any], path: str = "$") -> list[str]:
    """Tiny jsonschema fallback: type/required/properties/enum/bounds/items."""
    problems: list[str] = []
    expected = schema.get("type")
    type_map: dict[str, tuple[type, ...]] = {
        "object": (dict,), "array": (list, tuple), "string": (str,),
        "number": (int, float), "integer": (int,), "boolean": (bool,),
        "null": (type(None),),
    }
    if expected in type_map and not isinstance(instance, type_map[expected]):
        problems.append(f"{path}: expected type {expected}, got {type(instance).__name__}")
        return problems
    if "enum" in schema and instance not in schema["enum"]:
        problems.append(f"{path}: value {instance!r} not in enum")
    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance:
                problems.append(f"{path}: missing required key {key!r}")
        for key, subschema in (schema.get("properties") or {}).items():
            if key in instance and isinstance(subschema, Mapping):
                problems.extend(_minimal_schema_check(instance[key], subschema, f"{path}.{key}"))
        extra = schema.get("additionalProperties")
        if extra is False:
            for key in instance:
                if key not in (schema.get("properties") or {}):
                    problems.append(f"{path}: unexpected key {key!r}")
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            problems.append(f"{path}: below minimum {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            problems.append(f"{path}: above maximum {schema['maximum']}")
    if isinstance(instance, (list, tuple)) and isinstance(schema.get("items"), Mapping):
        for i, item in enumerate(instance):
            problems.extend(_minimal_schema_check(item, schema["items"], f"{path}[{i}]"))
    return problems


def _schema_errors(instance: Any, schema: Mapping[str, Any]) -> list[str]:
    if _jsonschema is not None:
        try:
            _jsonschema.validate(instance, dict(schema))
            return []
        except Exception as exc:  # jsonschema.ValidationError and friends
            message = getattr(exc, "message", str(exc))
            return [f"schema violation: {message}"]
    return _minimal_schema_check(instance, schema)


# --------------------------------------------------------------------------- #
# Individual checks (pure except for file/process checks, always bounded)
# --------------------------------------------------------------------------- #


def check_structured_output(task_output: Any, acceptance_criteria: Any) -> list[str]:
    criteria = criteria_text(acceptance_criteria)
    if not _JSON_RE.search(criteria):
        return []
    if isinstance(task_output, (dict, list, tuple)):
        parsed: Any = task_output
    else:
        text = output_text(task_output).strip()
        fenced = _CODE_FENCE.findall(text)
        candidate = fenced[0].strip() if fenced else text
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError as exc:
            return [f"structured_output: invalid JSON ({exc.msg} at line {exc.lineno} col {exc.colno})"]
    schema = _extract_schema(criteria)
    if schema:
        for problem in _schema_errors(parsed, schema):
            return [f"structured_output: {problem}"]
    return []


def check_code_compiles(task_output: Any, acceptance_criteria: Any) -> list[str]:
    criteria = criteria_text(acceptance_criteria)
    if not _CODE_RE.search(criteria):
        return []
    blocks = _extract_python_code(output_text(task_output))
    if not blocks:
        if re.search(r"\b(python|py)\b", criteria, re.I):
            return ["code_compiles: no Python code found in output"]
        return []
    failures: list[str] = []
    workdir = Path(tempfile.mkdtemp(prefix="orchestrator_compile_"))
    try:
        for index, code in enumerate(blocks[:5]):  # bounded: at most 5 snippets
            source = workdir / f"snippet_{index}.py"
            source.write_text(code, encoding="utf-8")
            try:
                py_compile.compile(
                    str(source), cfile=str(source.with_suffix(".pyc")), doraise=True
                )
            except (py_compile.PyCompileError, SyntaxError) as exc:
                failures.append(f"code_compiles: snippet {index} has a syntax error: {exc}")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return failures


def check_tests_pass(
    task_output: Any, acceptance_criteria: Any, timeout_s: float = 10.0
) -> list[str]:
    criteria = criteria_text(acceptance_criteria)
    if not _TEST_RE.search(criteria):
        return []
    blocks = _extract_python_code(output_text(task_output))
    if not blocks:
        return ["tests_pass: no runnable test code found in output"]
    workdir = Path(tempfile.mkdtemp(prefix="orchestrator_tests_"))
    try:
        (workdir / "snippet_test.py").write_text(blocks[0], encoding="utf-8")
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        try:
            completed = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "snippet_test.py"],
                cwd=str(workdir),
                capture_output=True,
                text=True,
                timeout=max(1.0, float(timeout_s)),
                env=env,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return [f"tests_pass: pytest timed out after {timeout_s}s"]
        except OSError as exc:
            return [f"tests_pass: could not start pytest: {exc}"]
        if completed.returncode != 0:
            detail = (completed.stdout + completed.stderr).strip().splitlines()
            tail = " | ".join(detail[-5:]) if detail else "no output"
            return [f"tests_pass: pytest exited {completed.returncode}: {tail[:500]}"]
        return []
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def check_file_exists(
    task_output: Any, acceptance_criteria: Any, workspace_root: str | Path | None = None
) -> list[str]:
    criteria = criteria_text(acceptance_criteria)
    paths: list[str] = [m.strip() for m in _FILE_RE.findall(criteria)]
    # Paths declared in the output are only enforced when the criteria actually
    # ask for a file/artifact; this avoids random false positives on prose.
    if not paths and re.search(r"\b(file|artifact|save|write|create)\b", criteria, re.I):
        for match in re.findall(
            r"\b([\w./\\-]+\.(?:py|json|md|txt|csv|yaml|yml|html))\b", output_text(task_output)
        ):
            if match not in paths:
                paths.append(match)
    if not paths:
        return []
    root = Path(workspace_root) if workspace_root else Path.cwd()
    failures: list[str] = []
    for raw in paths[:10]:  # bounded
        path = Path(raw)
        if not path.is_absolute():
            path = root / path
        if not path.exists():
            failures.append(f"file_exists: required artifact not found: {raw}")
    return failures


def check_deliverable_completeness(task_output: Any, acceptance_criteria: Any) -> list[str]:
    criteria = criteria_text(acceptance_criteria)
    match = _MIN_LENGTH_RE.search(criteria)
    min_length = int(match.group(1)) if match else 10
    if task_output is None:
        return ["deliverable_completeness: output is empty"]
    if isinstance(task_output, (dict, list, tuple, set)):
        return [] if len(task_output) else ["deliverable_completeness: output is empty"]
    text = output_text(task_output).strip()
    if not text:
        return ["deliverable_completeness: output is empty"]
    if len(text) < min_length:
        return [
            f"deliverable_completeness: output too short ({len(text)} < {min_length} chars)"
        ]
    return []


def review_stub(task_output: Any, acceptance_criteria: Any) -> list[str]:
    """Non-blocking reviewer stub: returns sanity notes, never raises."""
    text = output_text(task_output)
    notes: list[str] = []
    if not text.strip():
        notes.append("review: output is empty")
    placeholders = sorted({m.group(0) for m in _PLACEHOLDER_RE.finditer(text)})
    if placeholders:
        notes.append(f"review: placeholder text found ({', '.join(placeholders[:5])})")
    if "\ufffd" in text:
        notes.append("review: output contains replacement characters")
    return notes


# --------------------------------------------------------------------------- #
# Result classification (pure; deterministic checks stay primary)
# --------------------------------------------------------------------------- #


_OBJECTIVE_CHECKS = ("structured_output", "code_compiles", "tests_pass", "file_exists")
_SELF_CHECKS = ("deliverable_completeness", "review_stub")
_MALFORMED_MARKERS = (
    "output is empty",
    "invalid JSON",
    "schema violation",
    "syntax error",
    "expected type",
    "missing required key",
    "not in enum",
    "unexpected key",
)


def _objective_checks_applicable(criteria: str, task_output: Any) -> list[str]:
    """Checks backed by an external/objective signal rather than self-review."""
    applicable: list[str] = []
    if _JSON_RE.search(criteria):
        applicable.append("structured_output")
    if _CODE_RE.search(criteria) and _extract_python_code(output_text(task_output)):
        applicable.extend(["code_compiles"])
        if _TEST_RE.search(criteria):
            applicable.append("tests_pass")
    if _FILE_RE.search(criteria) or re.search(
        r"\b(file_exists|must (?:create|write|save)|expected file|artifact path)\b",
        criteria,
        re.I,
    ):
        applicable.append("file_exists")
    return applicable


def classify_result(
    task_output: Any,
    acceptance_criteria: Any = None,
    *,
    check_results: Mapping[str, Sequence[str]] | None = None,
    external_signals: Sequence[Any] | None = None,
    open_ended: bool | None = None,
) -> VerifiedResult:
    """Classify an output using deterministic evidence only.

    ``check_results`` maps check name -> failure reasons (empty list = pass).
    When omitted it is computed by running the individual check helpers.
    ``external_signals`` (e.g. a judge finding) is recorded as evidence but can
    *never* raise the status on its own: a judge plus an objective deterministic
    signal is required for VERIFIED, and that upgrade is performed by
    :class:`evaluator.Evaluator`, not here.
    """
    criteria = criteria_text(acceptance_criteria)
    checks = {str(name): [str(r) for r in (reasons or [])] for name, reasons in (
        check_results or {}
    ).items()}
    if not checks:
        checks = {
            "structured_output": check_structured_output(task_output, criteria),
            "code_compiles": check_code_compiles(task_output, criteria),
            "tests_pass": check_tests_pass(task_output, criteria),
            "file_exists": check_file_exists(task_output, criteria),
            "deliverable_completeness": check_deliverable_completeness(task_output, criteria),
        }
    failures = [reason for reasons in checks.values() for reason in reasons]

    objective_names = [
        name for name in _objective_checks_applicable(criteria, task_output)
        if name in checks and not checks[name]
    ]
    self_passed = bool(checks.get("deliverable_completeness") == []) and task_output is not None
    is_open_ended = not objective_names if open_ended is None else bool(open_ended)
    malformed = any(marker in reason for reason in failures for marker in _MALFORMED_MARKERS)

    evidence: list[CheckEvidence] = []
    for name in sorted(checks):
        evidence.append(
            CheckEvidence(
                check=name,
                source="self" if name in _SELF_CHECKS else "deterministic",
                passed=not checks[name],
                reasons=list(checks[name]),
            )
        )
    for signal in external_signals or []:
        if isinstance(signal, CheckEvidence):
            evidence.append(signal)
        elif isinstance(signal, Mapping):
            evidence.append(CheckEvidence.model_validate(dict(signal)))

    if malformed or failures:
        status = VerificationStatus.FAILED
        reasons = list(failures) if failures else ["malformed or empty output"]
        if not reasons:
            reasons = ["malformed or empty output"]
    elif objective_names:
        status = VerificationStatus.VERIFIED
        reasons = [f"objective deterministic checks passed: {', '.join(objective_names)}"]
    elif is_open_ended:
        # Self-review alone is capped: open-ended output cannot be VERIFIED.
        status = VerificationStatus.PARTIALLY_VERIFIED
        reasons = ["open-ended output: self-check only, capped at PARTIALLY_VERIFIED"]
    else:
        status = VerificationStatus.UNVERIFIED
        reasons = ["no deterministic signal available"]

    return VerifiedResult(
        status=status,
        reasons=reasons,
        evidence=evidence,
        deterministic_signals=len(objective_names) + (1 if self_passed else 0),
        objective_signals=len(objective_names),
        open_ended=is_open_ended,
        malformed=malformed,
    )


# --------------------------------------------------------------------------- #
# Service
# --------------------------------------------------------------------------- #


class QualityValidator:
    """Run all applicable checks once and produce a bounded next action."""

    @hybridmethod
    def validate(
        self,
        task_output: Any,
        acceptance_criteria: Any = None,
        *,
        timeout_s: float = 10.0,
        workspace_root: str | Path | None = None,
        attempt: int = 0,
    ) -> ValidationResult:
        """Validate ``task_output`` against ``acceptance_criteria``.

        ``attempt`` is the number of prior retries.  The action ladder is
        ``retry`` -> ``escalate`` (at most once) -> ``fail``; when ``passed`` is
        True the action is informational only and the caller terminates the
        validation loop.
        """
        try:
            attempts = max(0, int(attempt))
        except (TypeError, ValueError):
            attempts = 0
        criteria = criteria_text(acceptance_criteria)
        failures: list[str] = []
        checks: dict[str, list[str]] = {}

        checks["structured_output"] = check_structured_output(task_output, criteria)
        checks["code_compiles"] = check_code_compiles(task_output, criteria)
        timeout_match = _TIMEOUT_RE.search(criteria)
        run_timeout = float(timeout_match.group(1)) if timeout_match else timeout_s
        checks["tests_pass"] = check_tests_pass(task_output, criteria, timeout_s=run_timeout)
        checks["file_exists"] = check_file_exists(task_output, criteria, workspace_root)
        checks["deliverable_completeness"] = check_deliverable_completeness(
            task_output, criteria
        )
        notes = review_stub(task_output, criteria)

        for failures_for_check in checks.values():
            failures.extend(failures_for_check)

        passed = not failures
        if passed:
            action: Action = "retry"  # informational; loop stops because passed=True
        elif attempts >= 2:
            action = "fail"  # bounded: never suggest more than one escalation
        elif attempts >= 1:
            action = "escalate"
        else:
            action = "retry"

        verification = classify_result(
            task_output, criteria, check_results=checks
        )
        report = ValidationReport(
            passed=passed,
            failures=failures,
            suggested_action=action,
            verification=verification,
            details={
                "checks_run": sorted(checks),
                "check_results": checks,
                "review_notes": notes,
                "attempt": attempts,
                "verification_status": verification.status.value,
                "verification_reasons": list(verification.reasons),
                "malformed": verification.malformed,
            },
        )
        return ValidationResult(report)


validate = QualityValidator.validate

__all__ = [
    "VerificationStatus",
    "VerifiedResultStatus",
    "CheckEvidence",
    "VerifiedResult",
    "classify_result",
    "ValidationReport",
    "ValidationResult",
    "QualityValidator",
    "validate",
    "criteria_text",
    "output_text",
    "check_structured_output",
    "check_code_compiles",
    "check_tests_pass",
    "check_file_exists",
    "check_deliverable_completeness",
    "review_stub",
]
