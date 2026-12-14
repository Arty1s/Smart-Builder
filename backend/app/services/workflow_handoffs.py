"""Handoff packages passed between workflow stages.

A :class:`HandoffPackage` is a compact, serializable summary of what one task
needs from its upstream stages.  It intentionally carries references (ids,
paths, artifact versions) rather than whole file contents.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping

from pydantic import Field, field_validator

try:  # package import (normal application path)
    from .analyzer import StrictModel
except ImportError:  # direct-file import in unit tests
    try:
        from analyzer import StrictModel  # type: ignore
    except Exception:  # pragma: no cover
        from pydantic import BaseModel as StrictModel  # type: ignore


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, Mapping):
        out = []
        for key, val in value.items():
            if val:
                out.append(str(key))
        return out
    if isinstance(value, (list, tuple, set, frozenset)):
        out = []
        for item in value:
            if item is None:
                continue
            if isinstance(item, Mapping):
                name = item.get("id") or item.get("name") or item.get("ref") or item.get("path")
                if name:
                    out.append(str(name))
                elif item:
                    out.append(str(item))
            else:
                text = str(item)
                if text.strip():
                    out.append(text)
        return out
    text = str(value)
    return [text] if text.strip() else []


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        if key in obj:
            return obj.get(key, default)
        # nested metadata
        meta = obj.get("metadata")
        if isinstance(meta, Mapping) and key in meta:
            return meta.get(key, default)
        return default
    if hasattr(obj, key):
        try:
            value = getattr(obj, key)
        except Exception:
            value = default
        if value is not None:
            return value
    if hasattr(obj, "get"):
        try:
            value = obj.get(key, default)
        except Exception:
            value = default
        if value is not None:
            return value
    if hasattr(obj, "metadata") and isinstance(getattr(obj, "metadata", None), Mapping):
        meta = getattr(obj, "metadata")
        if key in meta:
            return meta.get(key, default)
    return default


def _dedup(items: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        text = str(item)
        if text not in seen:
            seen.add(text)
            out.append(text)
    return out


class HandoffPackage(StrictModel):
    task_id: str = ""
    stage: str = ""
    objectives: list[str] = Field(default_factory=list)
    requirements: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    findings: list[str] = Field(default_factory=list)
    specifications: dict[str, Any] = Field(default_factory=dict)
    content_refs: list[str] = Field(default_factory=list)
    file_refs: list[str] = Field(default_factory=list)
    asset_refs: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    validation_requirements: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    artifact_versions: dict[str, Any] = Field(default_factory=dict)

    @field_validator(
        "objectives",
        "requirements",
        "constraints",
        "findings",
        "content_refs",
        "file_refs",
        "asset_refs",
        "dependencies",
        "acceptance_criteria",
        "validation_requirements",
        "open_questions",
        "sources",
        mode="before",
    )
    @classmethod
    def _normalize_list(cls, v: Any) -> list[str]:
        return _as_list(v)

    @field_validator("specifications", "artifact_versions", mode="before")
    @classmethod
    def _normalize_dict(cls, v: Any) -> dict[str, Any]:
        if v is None:
            return {}
        if isinstance(v, Mapping):
            return dict(v)
        return {}


def build_handoff(
    task: Any,
    upstream_outputs: list[dict] | None = None,
    *,
    file_refs: Any = None,
    asset_refs: Any = None,
    artifact_versions: Any = None,
) -> HandoffPackage:
    metadata = _get(task, "metadata") or {}
    if not isinstance(metadata, Mapping):
        metadata = {}

    # task_id
    task_id = _get(task, "id")
    if task_id is None:
        task_id = _get(task, "task_id")
    task_id = str(task_id or "")

    # stage
    stage = _get(task, "stage")
    if stage is None:
        stage = metadata.get("stage") if isinstance(metadata, Mapping) else None
    stage = str(stage or "")

    # objectives: prefer explicit objectives, then objective, then description/task
    objectives: list[str] = []
    explicit_objectives = _get(task, "objectives")
    if explicit_objectives is None:
        explicit_objectives = metadata.get("objectives") if isinstance(metadata, Mapping) else None
    if explicit_objectives is not None and _as_list(explicit_objectives):
        objectives = _as_list(explicit_objectives)
    else:
        for key in ("objective", "description", "task", "title", "name", "goal"):
            value = _get(task, key)
            if value is None and isinstance(metadata, Mapping):
                value = metadata.get(key)
            if value is not None and str(value).strip():
                objectives = [str(value)]
                break
    if not objectives:
        # fallback to expected_output
        eo = _get(task, "expected_output")
        if eo is not None and str(eo).strip():
            objectives = [str(eo)]

    # acceptance criteria
    _ac_direct = _get(task, "acceptance_criteria")
    if not _as_list(_ac_direct) and isinstance(metadata, Mapping):
        _ac_direct = metadata.get("acceptance_criteria") or metadata.get("acceptance") or metadata.get("success_criteria")
    acceptance_criteria = _as_list(_ac_direct)
    # validation requirements
    _vr_direct = _get(task, "validation_requirements")
    if not _as_list(_vr_direct) and isinstance(metadata, Mapping):
        _vr_direct = metadata.get("validation_requirements") or metadata.get("validation")
    validation_requirements = _as_list(_vr_direct)

    # requirements / constraints / open_questions
    requirements = _as_list(
        _get(task, "requirements")
        if _get(task, "requirements") is not None
        else (metadata.get("requirements") if isinstance(metadata, Mapping) else None)
    )
    constraints = _as_list(
        _get(task, "constraints")
        if _get(task, "constraints") is not None
        else (metadata.get("constraints") if isinstance(metadata, Mapping) else None)
    )
    open_questions = _as_list(
        _get(task, "open_questions")
        if _get(task, "open_questions") is not None
        else (metadata.get("open_questions") if isinstance(metadata, Mapping) else None)
    )

    # dependencies
    dependencies_raw = _get(task, "dependencies")
    if dependencies_raw is None:
        dependencies_raw = _get(task, "depends_on")
    if dependencies_raw is None and isinstance(metadata, Mapping):
        dependencies_raw = metadata.get("dependencies") or metadata.get("depends_on")
    dependencies = _as_list(dependencies_raw)

    # file/asset refs from task
    task_file_refs = _as_list(_get(task, "file_refs"))
    if not task_file_refs and isinstance(metadata, Mapping):
        task_file_refs = _as_list(metadata.get("file_refs"))
    task_asset_refs = _as_list(_get(task, "asset_refs"))
    if not task_asset_refs and isinstance(metadata, Mapping):
        task_asset_refs = _as_list(metadata.get("asset_refs"))

    file_refs_list = _dedup(list(_as_list(file_refs)) + task_file_refs)
    asset_refs_list = _dedup(list(_as_list(asset_refs)) + task_asset_refs)

    # artifact versions
    av: dict[str, Any] = {}
    if isinstance(artifact_versions, Mapping):
        av.update(artifact_versions)
    task_av = _get(task, "artifact_versions")
    if isinstance(task_av, Mapping):
        av.update(task_av)
    if isinstance(metadata, Mapping):
        meta_av = metadata.get("artifact_versions")
        if isinstance(meta_av, Mapping):
            av.update(meta_av)

    # upstream harvesting
    findings: list[str] = []
    specifications: dict[str, Any] = {}
    content_refs: list[str] = []
    sources: list[str] = []

    for out in (upstream_outputs or []):
        data = out
        if hasattr(data, "model_dump"):
            try:
                data = data.model_dump()
            except Exception:
                data = out
        # Content-as-JSON: agent outputs frequently embed the structured
        # handoff payload inside a "content" string — merge its keys so
        # specifications/criteria/refs harvest correctly (free-text content
        # stays a finding, never a ref).
        if isinstance(data, Mapping) and isinstance(data.get("content"), str) and data["content"].strip().startswith("{"):
            try:
                import json as _json2

                _parsed2 = _json2.loads(data["content"])
                if isinstance(_parsed2, Mapping):
                    data = {**_parsed2, **dict(data)}
            except Exception:
                pass
        # WV-H2: upstream outputs often arrive as JSON strings (agent text
        # outputs) — parse structured payloads instead of treating them as
        # opaque findings, so specs/criteria/citations survive the handoff.
        if isinstance(data, str) and data.strip().startswith("{"):
            try:
                import json as _json

                _parsed = _json.loads(data)
                if isinstance(_parsed, Mapping):
                    data = _parsed
            except Exception:
                pass
        if not isinstance(data, Mapping):
            # treat as a finding ref
            text = str(data)
            if text.strip():
                findings.append(text)
            continue

        # findings
        for key in ("findings", "finding"):
            if key in data:
                findings.extend(_as_list(data.get(key)))

        # specifications / spec
        for key in ("specifications", "specification", "spec"):
            if key in data:
                val = data.get(key)
                if isinstance(val, Mapping):
                    specifications.update(val)
                elif val is not None:
                    specifications.setdefault(key, val if not isinstance(val, (list, tuple)) else list(val))

        # content refs — REFERENCES only (ids/paths), never raw content
        # blobs: a free-text upstream output is a finding, not a spec ref,
        # so an unstructured "plan" cannot satisfy completeness checks.
        for key in ("content_refs", "content_ref"):
            if key in data:
                content_refs.extend(_as_list(data.get(key)))
        if data.get("content"):
            findings.extend(_as_list(data.get("content")))

        # file refs / asset refs from upstream
        if "file_refs" in data:
            file_refs_list.extend(_as_list(data.get("file_refs")))
        if "asset_refs" in data:
            asset_refs_list.extend(_as_list(data.get("asset_refs")))

        # sources / citations
        for key in ("sources", "citations", "citation"):
            if key in data:
                sources.extend(_as_list(data.get(key)))

        # artifacts -> content refs + versions
        for key in ("artifacts", "artifact"):
            if key in data:
                val = data.get(key)
                if isinstance(val, Mapping):
                    for k, v in val.items():
                        content_refs.append(str(k))
                        if isinstance(v, str) and v.strip():
                            # version-like
                            pass
                else:
                    content_refs.extend(_as_list(val))

        # artifact versions from upstream
        for key in ("artifact_versions", "versions", "artifact_version"):
            if key in data:
                val = data.get(key)
                if isinstance(val, Mapping):
                    av.update(val)

        # requirements/constraints/open_questions can be harvested if present
        if "requirements" in data:
            requirements.extend(_as_list(data.get("requirements")))
        if "constraints" in data:
            constraints.extend(_as_list(data.get("constraints")))
        if "open_questions" in data:
            open_questions.extend(_as_list(data.get("open_questions")))
        if "acceptance_criteria" in data:
            acceptance_criteria.extend(_as_list(data.get("acceptance_criteria")))
        if "validation_requirements" in data:
            validation_requirements.extend(_as_list(data.get("validation_requirements")))

    return HandoffPackage(
        task_id=task_id,
        stage=stage,
        objectives=_dedup(objectives),
        requirements=_dedup(requirements),
        constraints=_dedup(constraints),
        findings=_dedup(findings),
        specifications=specifications,
        content_refs=_dedup(content_refs),
        file_refs=_dedup(file_refs_list),
        asset_refs=_dedup(asset_refs_list),
        dependencies=_dedup(dependencies),
        acceptance_criteria=_dedup(acceptance_criteria),
        validation_requirements=_dedup(validation_requirements),
        open_questions=_dedup(open_questions),
        sources=_dedup(sources),
        artifact_versions=av,
    )


def validate_handoff(pkg: HandoffPackage, deliverable_kind: str | None = None) -> list[str]:
    errors: list[str] = []
    try:
        objectives = list(getattr(pkg, "objectives", []) or [])
    except Exception:
        objectives = []
    if not objectives:
        errors.append("handoff objectives must not be empty")

    stage = str(getattr(pkg, "stage", "") or "")
    stage_l = stage.lower()
    is_implement = "implement" in stage_l
    is_validate = "validate" in stage_l

    try:
        specifications = getattr(pkg, "specifications", {}) or {}
    except Exception:
        specifications = {}
    try:
        content_refs = list(getattr(pkg, "content_refs", []) or [])
    except Exception:
        content_refs = []
    try:
        file_refs = list(getattr(pkg, "file_refs", []) or [])
    except Exception:
        file_refs = []
    try:
        acceptance_criteria = list(getattr(pkg, "acceptance_criteria", []) or [])
    except Exception:
        acceptance_criteria = []

    if deliverable_kind in ("software", "website", "application") and is_implement:
        if not specifications and not content_refs and not file_refs:
            errors.append(
                "implementation handoff requires specifications or content/file references "
                f"for deliverable_kind={deliverable_kind}"
            )

    if is_implement or is_validate:
        if not acceptance_criteria:
            errors.append("acceptance_criteria are required for implement/validate stages")

    return errors


def summarize_for_prompt(pkg: HandoffPackage, max_chars: int = 4000) -> str:
    try:
        task_id = getattr(pkg, "task_id", "")
        stage = getattr(pkg, "stage", "")
        objectives = list(getattr(pkg, "objectives", []) or [])
        requirements = list(getattr(pkg, "requirements", []) or [])
        constraints = list(getattr(pkg, "constraints", []) or [])
        findings = list(getattr(pkg, "findings", []) or [])
        specifications = getattr(pkg, "specifications", {}) or {}
        content_refs = list(getattr(pkg, "content_refs", []) or [])
        file_refs = list(getattr(pkg, "file_refs", []) or [])
        asset_refs = list(getattr(pkg, "asset_refs", []) or [])
        dependencies = list(getattr(pkg, "dependencies", []) or [])
        acceptance_criteria = list(getattr(pkg, "acceptance_criteria", []) or [])
        validation_requirements = list(getattr(pkg, "validation_requirements", []) or [])
        open_questions = list(getattr(pkg, "open_questions", []) or [])
        sources = list(getattr(pkg, "sources", []) or [])
        artifact_versions = getattr(pkg, "artifact_versions", {}) or {}
    except Exception:
        task_id = stage = ""
        objectives = requirements = constraints = findings = content_refs = file_refs = asset_refs = dependencies = acceptance_criteria = validation_requirements = open_questions = sources = []
        specifications = {}
        artifact_versions = {}

    parts: list[str] = []
    parts.append(f"Task: {task_id} ({stage})")
    if objectives:
        parts.append("Objectives: " + "; ".join(str(x) for x in objectives))
    if requirements:
        parts.append("Requirements: " + "; ".join(str(x) for x in requirements))
    if constraints:
        parts.append("Constraints: " + "; ".join(str(x) for x in constraints))
    if findings:
        parts.append("Findings: " + "; ".join(str(x) for x in findings))
    if isinstance(specifications, Mapping) and specifications:
        keys = ", ".join(str(k) for k in list(specifications.keys())[:20])
        parts.append("Specifications: " + keys)
    if content_refs:
        parts.append("Content refs: " + ", ".join(str(x) for x in content_refs))
    if file_refs:
        parts.append("File refs: " + ", ".join(str(x) for x in file_refs))
    if asset_refs:
        parts.append("Asset refs: " + ", ".join(str(x) for x in asset_refs))
    if dependencies:
        parts.append("Dependencies: " + ", ".join(str(x) for x in dependencies))
    if acceptance_criteria:
        parts.append("Acceptance criteria: " + "; ".join(str(x) for x in acceptance_criteria))
    if validation_requirements:
        parts.append("Validation requirements: " + "; ".join(str(x) for x in validation_requirements))
    if open_questions:
        parts.append("Open questions: " + "; ".join(str(x) for x in open_questions))
    if sources:
        parts.append("Sources: " + ", ".join(str(x) for x in sources))
    if isinstance(artifact_versions, Mapping) and artifact_versions:
        parts.append("Artifact versions: " + ", ".join(f"{k}={v}" for k, v in list(artifact_versions.items())[:20]))

    text = "\n".join(parts)
    if max_chars is None or max_chars < 0:
        max_chars = 0
    max_chars = int(max_chars)
    if len(text) > max_chars:
        if max_chars <= 3:
            text = text[:max_chars]
        else:
            text = text[: max_chars - 3] + "..."
    return text


def validate_asset_refs(pkg: Any, exists: Callable[[str], bool]) -> list[str]:
    """Return errors for dangling asset references in ``pkg``.

    Never raises: bad input or a throwing ``exists`` callback yields an empty
    or partial error list instead of propagating.
    """
    errors: list[str] = []
    try:
        asset_refs: list[str] = []
        if isinstance(pkg, HandoffPackage):
            asset_refs = list(getattr(pkg, "asset_refs", []) or [])
        elif isinstance(pkg, Mapping):
            asset_refs = _as_list(pkg.get("asset_refs"))
            if not asset_refs:
                meta = pkg.get("metadata")
                if isinstance(meta, Mapping):
                    asset_refs = _as_list(meta.get("asset_refs"))
        else:
            try:
                asset_refs = _as_list(getattr(pkg, "asset_refs", None))
            except Exception:
                asset_refs = []
        seen: set[str] = set()
        for ref in asset_refs:
            ref_str = str(ref)
            if ref_str in seen:
                continue
            seen.add(ref_str)
            try:
                ok = bool(exists(ref_str)) if callable(exists) else False
            except Exception:
                ok = False
            if not ok:
                errors.append(f"dangling asset ref: {ref_str}")
    except Exception:
        return errors
    return errors