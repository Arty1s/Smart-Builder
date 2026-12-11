"""Bounded, deterministic quality validation for task outputs.

Checks implemented:
    * structured_output  -- JSON parsing / optional jsonschema validation
    * code_compiles      -- py_compile on Python (fenced or raw) snippets
    * tests_pass         -- pytest on a snippet in a temp dir with a timeout
    * file_exists        -- required artifacts exist in the workspace
    * deliverable_completeness -- non-empty and at least ``min_length`` chars
    * review_stub        -- non-blocking placeholder / sanity notes

Deliverable-kind aware checks, selected by ``deliverable: ...`` in the
acceptance criteria or ``metadata['deliverable']`` and returned as
``CheckEvidence`` rows:
    * software -- Python compile, JSON parse, basic HTML structure,
      declared file existence and tests when requested
    * research -- >=2 distinct citations, no "as an AI", unsupported-claim and
      contradictory-number heuristics
    * numeric/business -- safe (AST-whitelisted) arithmetic, parts-vs-total
      within 1%, currency/unit consistency
    * writing -- max words, required sections, min length, jargon ratio for
      plain-language audiences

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

import ast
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
_CODE_RE = re.compile(r"\b(python|code|script|compiles?|syntax|function|class|def)\b", re.I)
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

# --- deliverable-kind aware checks ------------------------------------------ #
_DELIVERABLE_RE = re.compile(r"\bdeliverable\s*[:=]\s*([A-Za-z][\w -]{0,30})", re.I)
_DELIVERABLE_KINDS = {
    "software": "software", "code": "software", "python": "software",
    "program": "software", "application": "software",
    "research": "research", "report": "research", "study": "research",
    "numeric": "numeric", "business": "numeric", "finance": "numeric",
    "financial": "numeric", "math": "numeric", "numbers": "numeric",
    "writing": "writing", "prose": "writing", "article": "writing", "essay": "writing",
}
_URL_RE = re.compile(r"https?://[^\s<>\]\)\"']+", re.I)
_REF_RE = re.compile(r"\[(\d{1,3})\]")
_SELF_REFERENCE_RE = re.compile(r"\bas an AI\b", re.I)
_UNSUPPORTED_PHRASE_RE = re.compile(
    r"\b(studies show|study shows|research indicates|experts say|"
    r"scientists claim|it is widely believed|evidence suggests)\b",
    re.I,
)
_CONTRADICTION_RE = re.compile(
    r"\b([A-Za-z][\w ]{2,40}?)\s+(?:is|was|equals|=|reached|grew to)\s*"
    r"\$?\s*(-?\d[\d,]*(?:\.\d+)?)\s*(%|percent|million|billion|kg|km)?\b",
    re.I,
)
_ARITH_RE = re.compile(
    r"(-?\d[\d,.]*)\s*([+\-*/])\s*(-?\d[\d,.]*)\s*=\s*(-?\d[\d,.]*)"
)
_PERCENT_OF_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*%\s+of\s+(\d+(?:\.\d+)?)\s*=\s*(\d+(?:\.\d+)?)", re.I
)
_PERCENT_ADD_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*\+\s*(\d+(?:\.\d+)?)\s*%\s*=\s*(\d+(?:\.\d+)?)"
)
_TOTAL_RE = re.compile(
    r"\btotal\s*(?:is|:|=|of)?\s*[$€£]?\s*(\d[\d,]*(?:\.\d+)?)", re.I
)
_PARTS_RE = re.compile(r"\b(?:parts|breakdown|items|components)\s*[:=]", re.I)
_NUMBER_RE = re.compile(r"[$€£]?\s*(\d[\d,]*(?:\.\d+)?)")
_CURRENCY_RE = re.compile(r"(?<![A-Za-z])(?:\$|USD|€|EUR|£|GBP)(?![A-Za-z])", re.I)
_UNIT_RE = re.compile(
    r"(?<![\w])(kg|g|lb|oz|km|m|mi|ft|°c|°f)(?![\w])", re.I
)
_SOFTWARE_CODE_RE = re.compile(
    r"\b(python|code|script|compiles?|syntax|function|class|def)\b", re.I
)
_UNIT_FAMILIES = {
    "mass": {"kg", "g", "lb", "oz"},
    "distance": {"km", "m", "mi", "ft"},
    "temperature": {"°c", "°f"},
}
_CONVERSION_RE = re.compile(r"\b(convert|conversion|exchange rate|approx(?:imately)?)\b", re.I)
_MAX_WORDS_RE = re.compile(
    r"(?:max_words|maximum words)\s*[:=]\s*(\d+)\s*(?:words?)?"
    r"|(?:at most|no more than|under|within)\s+(\d+)\s*words?",
    re.I,
)
_REQUIRED_SECTIONS_RE = re.compile(
    r"(?:required_sections|include sections?|sections? required)\s*[:=]?\s*([A-Za-z0-9 ,|;-]+)",
    re.I,
)
_PLAIN_LANGUAGE_RE = re.compile(
    r"\b(plain language|non-technical|simple language|general audience|audience\s*[:=]\s*general)\b",
    re.I,
)
_JARGON_WORDS = {
    "leverage", "synergy", "paradigm", "utilize", "facilitate", "methodology",
    "operationalize", "heterogeneous", "idempotency", "middleware", "heuristic",
    "telemetry", "orchestration", "normalization", "convolution", "stochastic",
    "epistemology", "ontological", "heterogeneous", "approximation", "algorithm",
}
_OBJECTIVE_KIND_CHECKS = {
    "software_python_compile", "software_json_parse", "software_html_structure",
    "software_file_exists", "software_tests_pass", "research_citations",
    "research_no_self_reference", "numeric_arithmetic", "numeric_totals",
    "numeric_units",
}
_SUBJECTIVE_KIND_CHECKS = {
    "research_unsupported_claims", "research_contradictions", "writing_tone",
    # Writing instruction/quality checks are subjective: they can fail a
    # deliverable but cannot by themselves raise it to VERIFIED.
    "writing_max_words", "writing_sections", "writing_completeness",
    "deliverable_kind",
}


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
# Deliverable-kind aware checks (each returns CheckEvidence rows)
# --------------------------------------------------------------------------- #


def _evidence(
    check: str, passed: bool, reasons: Any = None, source: str = "deterministic"
) -> CheckEvidence:
    return CheckEvidence(
        check=check, source=source, passed=bool(passed),
        reasons=[] if passed else [str(r) for r in (reasons or [])],
    )


def _criteria_metadata(acceptance_criteria: Any, metadata: Any = None) -> dict[str, Any]:
    result: dict[str, Any] = {}
    if isinstance(acceptance_criteria, Mapping):
        nested = acceptance_criteria.get("metadata")
        if isinstance(nested, Mapping):
            result.update(nested)
    else:
        nested = getattr(acceptance_criteria, "metadata", None)
        if isinstance(nested, Mapping):
            result.update(nested)
    if isinstance(metadata, Mapping):
        result.update(metadata)
    return result


def deliverable_kind(
    acceptance_criteria: Any = None, metadata: Any = None
) -> str | None:
    """Return ``software|research|numeric|writing|unknown|None``.

    ``None`` means no deliverable was declared, so the legacy checks apply
    unchanged. An explicit but unrecognised kind is reported as ``unknown``
    and caps the classification at PARTIALLY_VERIFIED.
    """
    meta = _criteria_metadata(acceptance_criteria, metadata)
    raw: Any = meta.get("deliverable")
    if isinstance(raw, Mapping):
        raw = raw.get("kind")
    if raw is None:
        match = _DELIVERABLE_RE.search(criteria_text(acceptance_criteria))
        raw = match.group(1).strip() if match else None
    if raw is None or not str(raw).strip():
        return None
    key = re.sub(r"[\s_-]+", " ", str(raw).strip().lower())
    canonical = _DELIVERABLE_KINDS.get(key) or _DELIVERABLE_KINDS.get(key.split(" ")[0])
    return canonical or "unknown"


def _number(value: Any) -> float:
    return float(str(value).replace(",", ""))


def _safe_arithmetic(expression: str) -> float:
    """Evaluate a short arithmetic expression without ``eval``."""
    if len(expression) > 100:
        raise ValueError("expression too long")
    node = ast.parse(expression, mode="eval").body

    def visit(current: ast.AST) -> float:
        if isinstance(current, ast.Constant) and isinstance(current.value, (int, float)):
            if isinstance(current.value, bool):
                raise ValueError("booleans are not numbers")
            return float(current.value)
        if isinstance(current, ast.UnaryOp) and isinstance(current.op, (ast.UAdd, ast.USub)):
            value = visit(current.operand)
            return value if isinstance(current.op, ast.UAdd) else -value
        if isinstance(current, ast.BinOp):
            left, right = visit(current.left), visit(current.right)
            if isinstance(current.op, ast.Add):
                return left + right
            if isinstance(current.op, ast.Sub):
                return left - right
            if isinstance(current.op, ast.Mult):
                return left * right
            if isinstance(current.op, ast.Div):
                return left / right
        raise ValueError("unsupported expression")

    return visit(node)


def _compile_python_blocks(text: str) -> list[str]:
    blocks = _extract_python_code(text)
    if not blocks:
        return []
    failures: list[str] = []
    workdir = Path(tempfile.mkdtemp(prefix="orchestrator_kind_compile_"))
    try:
        for index, code in enumerate(blocks[:5]):  # bounded
            source = workdir / f"kind_snippet_{index}.py"
            source.write_text(code, encoding="utf-8")
            try:
                py_compile.compile(
                    str(source), cfile=str(source.with_suffix(".pyc")), doraise=True
                )
            except (py_compile.PyCompileError, SyntaxError) as exc:
                failures.append(f"software_python_compile: snippet {index}: {exc}")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return failures


def _software_checks(
    text: str, criteria: str, metadata: Mapping[str, Any],
    workspace_root: str | Path | None, timeout_s: float,
) -> list[CheckEvidence]:
    rows: list[CheckEvidence] = []
    compile_failures = _compile_python_blocks(text)
    if not _extract_python_code(text) and _SOFTWARE_CODE_RE.search(criteria):
        compile_failures = ["software_python_compile: no Python code found in output"]
    rows.append(_evidence("software_python_compile", not compile_failures, compile_failures))

    if _JSON_RE.search(criteria) or re.match(r"\s*[{[]", text):
        candidate = text.strip()
        fenced = _CODE_FENCE.findall(candidate)
        if fenced:
            candidate = fenced[0].strip()
        try:
            json.loads(candidate)
            failures: list[str] = []
        except (json.JSONDecodeError, TypeError) as exc:
            failures = [f"software_json_parse: invalid JSON ({exc})"]
        rows.append(_evidence("software_json_parse", not failures, failures))

    if re.search(r"<\s*(?:html|!doctype)", text, re.I):
        html_failures: list[str] = []
        for tag in ("html", "head", "body", "div", "p", "span", "ul", "li", "script", "style"):
            opens = len(re.findall(rf"<\s*{tag}\b[^>]*>", text, re.I))
            closes = len(re.findall(rf"<\s*/\s*{tag}\s*>", text, re.I))
            if closes < opens:
                html_failures.append(
                    f"software_html_structure: unclosed <{tag}> ({opens} open, {closes} closed)"
                )
        rows.append(_evidence("software_html_structure", not html_failures, html_failures))

    file_failures = check_file_exists(text, criteria, workspace_root)
    rows.append(_evidence("software_file_exists", not file_failures, file_failures))

    if _TEST_RE.search(criteria):
        test_failures = check_tests_pass(text, criteria, timeout_s=timeout_s)
        rows.append(_evidence("software_tests_pass", not test_failures, test_failures))
    return rows


def _research_checks(text: str, criteria: str, metadata: Mapping[str, Any]) -> list[CheckEvidence]:
    rows: list[CheckEvidence] = []
    required = bool(
        metadata.get("require_citations")
        or re.search(r"require_citations|citations?\s+required|with\s+citations", criteria, re.I)
    )
    urls = set(_URL_RE.findall(text))
    refs = set(_REF_RE.findall(text))
    distinct = len(urls) + len(refs)
    if required:
        failures = [] if distinct >= 2 else [
            f"research_citations: {distinct} distinct source(s), at least 2 required"
        ]
        rows.append(_evidence("research_citations", not failures, failures))
    else:
        rows.append(
            _evidence(
                "research_citations", True,
                [f"{distinct} distinct source(s) found (citations not required)"],
            )
        )

    self_ref = bool(_SELF_REFERENCE_RE.search(text))
    rows.append(
        _evidence(
            "research_no_self_reference", not self_ref,
            ["research: self-referential 'as an AI' language is not a source"],
        )
    )

    unsupported: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if not _UNSUPPORTED_PHRASE_RE.search(sentence):
            continue
        if _URL_RE.search(sentence) or _REF_RE.search(sentence):
            continue
        phrase = _UNSUPPORTED_PHRASE_RE.search(sentence).group(0)
        unsupported.append(f"research_unsupported_claims: '{phrase}' without a source")
    rows.append(
        _evidence("research_unsupported_claims", not unsupported, unsupported, source="self")
    )

    values: dict[str, set[float]] = {}
    for match in _CONTRADICTION_RE.finditer(text):
        label = re.sub(r"\s+", " ", match.group(1).strip().lower())
        if len(label) < 3:
            continue
        values.setdefault(label, set()).add(_number(match.group(2)))
    conflicts = [
        f"research_contradictions: {label} reported as {sorted(numbers)}"
        for label, numbers in values.items() if len(numbers) > 1
    ]
    rows.append(
        _evidence("research_contradictions", not conflicts, conflicts, source="self")
    )
    return rows


def _numeric_checks(text: str, criteria: str, metadata: Mapping[str, Any]) -> list[CheckEvidence]:
    rows: list[CheckEvidence] = []
    arithmetic_failures: list[str] = []
    for match in _ARITH_RE.finditer(text):
        left, op, right, stated = match.groups()
        try:
            actual = _safe_arithmetic(f"{_number(left)}{op}{_number(right)}")
            expected = _number(stated)
        except (ValueError, ZeroDivisionError, SyntaxError):
            continue  # not a well-formed equation, not evidence of an error
        if abs(actual - expected) > max(0.01, abs(expected) * 0.01):
            arithmetic_failures.append(
                f"numeric_arithmetic: {left} {op} {right} = {stated} is incorrect "
                f"(expected {round(actual, 6)})"
            )
    for pattern in (_PERCENT_OF_RE, _PERCENT_ADD_RE):
        for match in pattern.finditer(text):
            first, second, stated = match.groups()
            if pattern is _PERCENT_OF_RE:
                actual = _number(first) * _number(second) / 100.0
            else:
                actual = _number(first) * (1 + _number(second) / 100.0)
            if abs(actual - _number(stated)) > max(0.01, abs(_number(stated)) * 0.01):
                arithmetic_failures.append(
                    f"numeric_arithmetic: stated {stated}, expected {round(actual, 6)}"
                )
    rows.append(_evidence("numeric_arithmetic", not arithmetic_failures, arithmetic_failures))

    total_match = _TOTAL_RE.search(text)
    parts_match = _PARTS_RE.search(text)
    total_failures: list[str] = []
    if total_match and parts_match:
        segment = text[parts_match.end():total_match.start()]
        parts = [_number(n) for n in _NUMBER_RE.findall(segment)]
        if len(parts) >= 2:
            stated_total = _number(total_match.group(1))
            summed = sum(parts)
            if abs(summed - stated_total) > max(0.01, abs(stated_total) * 0.01):
                total_failures.append(
                    f"numeric_totals: parts sum to {round(summed, 6)} but total is "
                    f"{round(stated_total, 6)} (outside 1% tolerance)"
                )
    rows.append(_evidence("numeric_totals", not total_failures, total_failures))

    units_failures: list[str] = []
    currencies = {m.group(0).upper().replace("€", "EUR").replace("£", "GBP").replace("$", "USD")
                  for m in _CURRENCY_RE.finditer(text)}
    if len(currencies) > 1 and not _CONVERSION_RE.search(text):
        units_failures.append(
            f"numeric_units: mixed currencies {sorted(currencies)} without conversion"
        )
    found_units = {m.group(1).lower() for m in _UNIT_RE.finditer(text)}
    for family, members in _UNIT_FAMILIES.items():
        used = members & found_units
        if len(used) > 1 and not _CONVERSION_RE.search(text):
            units_failures.append(
                f"numeric_units: mixed {family} units {sorted(used)} without conversion"
            )
    rows.append(_evidence("numeric_units", not units_failures, units_failures))
    return rows


def _writing_checks(text: str, criteria: str, metadata: Mapping[str, Any]) -> list[CheckEvidence]:
    rows: list[CheckEvidence] = []
    words = re.findall(r"\b[\w'-]+\b", text)
    max_match = _MAX_WORDS_RE.search(criteria)
    limit = int(max_match.group(1) or max_match.group(2)) if max_match else None
    if metadata.get("max_words") is not None:
        try:
            limit = int(metadata["max_words"])
        except (TypeError, ValueError):
            pass
    if limit is not None:
        failures = [] if len(words) <= limit else [
            f"writing_max_words: {len(words)} words exceeds limit of {limit}"
        ]
        rows.append(_evidence("writing_max_words", not failures, failures, source="self"))
    else:
        rows.append(_evidence("writing_max_words", True, ["no max_words instruction"], source="self"))

    section_failures: list[str] = []
    section_match = _REQUIRED_SECTIONS_RE.search(criteria)
    sections: list[str] = []
    if section_match:
        sections = [
            part.strip() for part in re.split(r"[,|;]", section_match.group(1)) if part.strip()
        ][:10]  # bounded
    elif metadata.get("required_sections"):
        raw = metadata["required_sections"]
        sections = [str(s).strip() for s in raw] if isinstance(raw, (list, tuple)) else [str(raw)]
    for section in sections[:10]:
        if not re.search(rf"\b{re.escape(section)}\b", text, re.I):
            section_failures.append(f"writing_sections: required section {section!r} missing")
    if sections:
        rows.append(_evidence("writing_sections", not section_failures, section_failures, source="self"))

    completeness = check_deliverable_completeness(text, criteria)
    rows.append(_evidence("writing_completeness", not completeness, completeness, source="self"))

    plain_language = bool(
        _PLAIN_LANGUAGE_RE.search(criteria)
        or str(metadata.get("audience") or "").lower() in ("general", "plain", "non-technical")
    )
    if plain_language and words:
        jargon = sum(1 for word in words if word.lower() in _JARGON_WORDS)
        ratio = jargon / len(words)
        failures = [] if ratio <= 0.10 else [
            f"writing_tone: jargon ratio {ratio:.2f} exceeds 0.10 for plain language"
        ]
        rows.append(_evidence("writing_tone", not failures, failures, source="self"))
    return rows


def deliverable_checks(
    task_output: Any,
    acceptance_criteria: Any = None,
    *,
    metadata: Any = None,
    workspace_root: str | Path | None = None,
    timeout_s: float = 10.0,
) -> list[CheckEvidence]:
    """Run the checks appropriate for the declared deliverable kind."""
    kind = deliverable_kind(acceptance_criteria, metadata)
    if kind is None:
        return []
    text = output_text(task_output)
    criteria = criteria_text(acceptance_criteria)
    meta = _criteria_metadata(acceptance_criteria, metadata)
    if kind == "software":
        return _software_checks(text, criteria, meta, workspace_root, timeout_s)
    if kind == "research":
        return _research_checks(text, criteria, meta)
    if kind == "numeric":
        return _numeric_checks(text, criteria, meta)
    if kind == "writing":
        return _writing_checks(text, criteria, meta)
    return [
        _evidence(
            "deliverable_kind", True,
            [f"unknown deliverable kind {kind!r}; deterministic checks unavailable"],
            source="self",
        )
    ]


# --------------------------------------------------------------------------- #
# Result classification (pure; deterministic checks stay primary)
# --------------------------------------------------------------------------- #


_OBJECTIVE_CHECKS = (
    "structured_output", "code_compiles", "tests_pass", "file_exists",
    *tuple(sorted(_OBJECTIVE_KIND_CHECKS)),
)
_SELF_CHECKS = (
    "deliverable_completeness", "review_stub",
    *tuple(sorted(_SUBJECTIVE_KIND_CHECKS)),
)
_MALFORMED_MARKERS = (
    "output is empty",
    "invalid JSON",
    "schema violation",
    "syntax error",
    "expected type",
    "missing required key",
    "not in enum",
    "unexpected key",
    "unclosed <",
    "is incorrect",
    "outside 1% tolerance",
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
    metadata: Any = None,
    workspace_root: str | Path | None = None,
    timeout_s: float = 10.0,
) -> VerifiedResult:
    """Classify an output using deterministic evidence only.

    ``check_results`` maps check name -> failure reasons (empty list = pass).
    When omitted it is computed by running the individual check helpers.
    Deliverable-kind checks (``deliverable: software|research|numeric|writing``)
    add their own ``CheckEvidence`` rows and can only ever *downgrade* a result:
    objective deterministic passes with no failures reach VERIFIED, subjective
    signals alone cap at PARTIALLY_VERIFIED, and an unknown deliverable also
    caps at PARTIALLY_VERIFIED.
    """
    criteria = criteria_text(acceptance_criteria)
    kind = deliverable_kind(acceptance_criteria, metadata)
    kind_evidence = deliverable_checks(
        task_output, acceptance_criteria, metadata=metadata,
        workspace_root=workspace_root, timeout_s=timeout_s,
    )
    kind_names = {row.check for row in kind_evidence}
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
    for row in kind_evidence:
        checks.setdefault(row.check, list(row.reasons))
    failures = [reason for reasons in checks.values() for reason in reasons]

    objective_names = [
        name for name in _objective_checks_applicable(criteria, task_output)
        if name in checks and not checks[name]
    ]
    objective_names.extend(
        row.check for row in kind_evidence
        if row.source == "deterministic" and row.passed and row.check in checks
        and not checks[row.check]
    )
    objective_names = list(dict.fromkeys(objective_names))
    self_passed = bool(checks.get("deliverable_completeness") == []) and task_output is not None
    is_open_ended = not objective_names if open_ended is None else bool(open_ended)
    malformed = any(marker in reason for reason in failures for marker in _MALFORMED_MARKERS)

    evidence: list[CheckEvidence] = []
    for name in sorted(checks):
        if name in kind_names:
            continue  # keep the kind checker's own source/passed flags
        evidence.append(
            CheckEvidence(
                check=name,
                source="self" if name in _SELF_CHECKS else "deterministic",
                passed=not checks[name],
                reasons=list(checks[name]),
            )
        )
    evidence.extend(kind_evidence)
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
    elif kind == "unknown":
        # Unknown deliverables get no deterministic verification.
        status = VerificationStatus.PARTIALLY_VERIFIED
        reasons = ["unknown deliverable kind: capped at PARTIALLY_VERIFIED"]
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
        metadata: Any = None,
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
        kind = deliverable_kind(acceptance_criteria, metadata)
        kind_evidence = deliverable_checks(
            task_output, acceptance_criteria, metadata=metadata,
            workspace_root=workspace_root, timeout_s=timeout_s,
        )
        for row in kind_evidence:
            checks.setdefault(row.check, list(row.reasons))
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
            task_output, criteria, check_results=checks, metadata=metadata,
            workspace_root=workspace_root, timeout_s=timeout_s,
        )
        report = ValidationReport(
            passed=passed,
            failures=failures,
            suggested_action=action,
            verification=verification,
            details={
                "checks_run": sorted(checks),
                "check_results": checks,
                "deliverable_kind": kind,
                "kind_evidence": [row.model_dump(mode="json") for row in kind_evidence],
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
    "deliverable_kind",
    "deliverable_checks",
    "check_structured_output",
    "check_code_compiles",
    "check_tests_pass",
    "check_file_exists",
    "check_deliverable_completeness",
    "review_stub",
]
