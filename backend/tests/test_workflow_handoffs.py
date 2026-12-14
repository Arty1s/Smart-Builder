from app.services.workflow_handoffs import (
    HandoffPackage,
    build_handoff,
    validate_handoff,
    summarize_for_prompt,
)


def test_build_harvests_fields():
    task = {
        "id": "implement",
        "stage": "implement",
        "description": "Implement feature",
        "acceptance_criteria": ["works"],
        "metadata": {"validation_requirements": ["tests pass"]},
        "dependencies": ["plan_design"],
    }
    upstream = [
        {
            "findings": ["found X"],
            "specifications": {"arch": "layered"},
            "content_refs": ["ref1"],
            "sources": ["doc"],
        }
    ]
    pkg = build_handoff(task, upstream)
    assert pkg.task_id == "implement"
    assert pkg.stage == "implement"
    assert pkg.objectives == ["Implement feature"]
    assert pkg.findings == ["found X"]
    assert pkg.specifications == {"arch": "layered"}
    assert pkg.content_refs == ["ref1"]
    assert pkg.sources == ["doc"]
    assert pkg.dependencies == ["plan_design"]
    assert pkg.acceptance_criteria == ["works"]
    assert pkg.validation_requirements == ["tests pass"]


def test_validate_flags_missing_objectives():
    pkg = HandoffPackage(task_id="t", stage="implement", objectives=[])
    errs = validate_handoff(pkg)
    assert errs


def test_validate_software_implement_without_specs_error():
    pkg = HandoffPackage(task_id="t", stage="implement", objectives=["x"], acceptance_criteria=["c"])
    errs = validate_handoff(pkg, deliverable_kind="software")
    assert any("specifications" in e or "references" in e for e in errs)


def test_validate_software_implement_with_file_refs_ok():
    pkg = HandoffPackage(task_id="t", stage="implement", objectives=["x"], acceptance_criteria=["c"], file_refs=["f"])
    errs = validate_handoff(pkg, deliverable_kind="software")
    assert not any("specifications" in e or "references" in e for e in errs)


def test_acceptance_required_implement_validate():
    pkg = HandoffPackage(task_id="t", stage="validate", objectives=["x"], acceptance_criteria=[])
    errs = validate_handoff(pkg)
    assert any("acceptance_criteria" in e for e in errs)


def test_summarize_bounded():
    big = "R" * 100000
    pkg = HandoffPackage(task_id="t", stage="implement", objectives=["x"], content_refs=[big], acceptance_criteria=["c"])
    s = summarize_for_prompt(pkg, max_chars=100)
    assert len(s) <= 100


def test_summarize_contains_refs_not_full_content():
    big = "R" * 100000
    pkg = HandoffPackage(task_id="t", stage="implement", objectives=["x"], content_refs=[big], acceptance_criteria=["c"])
    s = summarize_for_prompt(pkg, max_chars=4000)
    assert "Content refs" in s


def test_artifact_versions_preserved():
    task = {"id": "t", "stage": "implement", "description": "d", "artifact_versions": {"a": 1}}
    pkg = build_handoff(task, artifact_versions={"b": "2"})
    assert pkg.artifact_versions.get("a") == 1
    assert pkg.artifact_versions.get("b") == "2"


def test_build_from_task_object():
    from app.services.planner import Task

    task = Task(
        id="t1",
        description="Do thing",
        capabilities=["general"],
        agent_role="developer",
        expected_output="out",
        budget=0.1,
        timeout_s=60,
        metadata={"stage": "implement", "acceptance_criteria": ["ok"]},
    )
    pkg = build_handoff(task)
    assert pkg.objectives == ["Do thing"]
    assert pkg.acceptance_criteria == ["ok"]
    assert pkg.stage == "implement"


def test_validate_never_raises():
    try:
        validate_handoff(None)  # type: ignore
    except Exception:
        raise AssertionError("raised")
    # even bad input returns list
    assert isinstance(validate_handoff(None), list)  # type: ignore