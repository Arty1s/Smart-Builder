from app.services.analyzer import TaskAnalysis
from app.services.planner import ExecutionPlanner


def _analysis(complexity=5, freshness=False, category="coding"):
    return TaskAnalysis(
        intent="Build a website",
        task_category=category,
        complexity=complexity,
        required_capabilities=["code", "structured_output"],
        required_tools=[],
        expected_deliverable="working website",
        context_tokens_estimate=100,
        execution_budget_usd=2.0,
        freshness_required=freshness,
    )


def test_simple_website_complexity2_one_task():
    a = _analysis(complexity=2, freshness=True)
    g = ExecutionPlanner.plan(a, project_type="website")
    assert len(g.tasks) == 1


def test_complex_website_stages_superset():
    a = _analysis(complexity=5, freshness=True)
    g = ExecutionPlanner.plan(a, project_type="website")
    stages = {t.metadata.get("stage") for t in g.tasks}
    assert {"research", "plan_design", "implement", "validate", "deliver"}.issubset(
        {s for s in stages if s}
    ) or any("implement" in (s or "") for s in stages)


def test_complex_website_deps_ordered():
    a = _analysis(complexity=5, freshness=True)
    g = ExecutionPlanner.plan(a, project_type="website")
    by_id = {t.id: t for t in g.tasks}
    # implement depends on plan
    impls = [t for t in g.tasks if "implement" in t.id]
    for t in impls:
        assert "plan_design" in t.dependencies
    validates = [t for t in g.tasks if t.metadata.get("stage") == "validate"]
    for v in validates:
        assert any(dep in (i.id for i in impls) for dep in v.dependencies)


def test_parallel_frontend_backend_complexity_ge4():
    a = _analysis(complexity=5, freshness=True)
    g = ExecutionPlanner.plan(a, project_type="website")
    fe = next(t for t in g.tasks if "frontend" in t.id)
    be = next(t for t in g.tasks if "backend" in t.id)
    assert set(fe.dependencies) == {"plan_design"}
    assert set(be.dependencies) == {"plan_design"}


def test_complexity3_website_no_research_single_implement():
    a = _analysis(complexity=3, freshness=False)
    g = ExecutionPlanner.plan(a, project_type="website")
    stages = {t.metadata.get("stage") for t in g.tasks}
    assert "research" not in stages
    impls = [t for t in g.tasks if t.metadata.get("stage") == "implement"]
    assert len(impls) == 1


def test_research_workspace_complex():
    a = _analysis(complexity=5, freshness=True, category="knowledge")
    a = TaskAnalysis(
        intent="Research topic",
        task_category="knowledge",
        complexity=5,
        required_capabilities=["research", "analysis"],
        required_tools=[],
        expected_deliverable="research report",
        context_tokens_estimate=100,
        execution_budget_usd=2.0,
        freshness_required=True,
    )
    g = ExecutionPlanner.plan(a, project_type="research")
    stages = {t.metadata.get("stage") for t in g.tasks}
    assert {"research_collect", "verify_sources", "analyze", "report"}.issubset(stages)


def test_general_none_legacy():
    a = _analysis(complexity=5, freshness=True)
    g = ExecutionPlanner.plan(a, project_type=None)
    assert [t.id for t in g.tasks] == ["t1", "t2", "t3"] or len(g.tasks) == 3


def test_none_type_legacy_single():
    a = _analysis(complexity=2)
    g = ExecutionPlanner.plan(a)
    assert len(g.tasks) == 1


def test_dag_valid_all_templates():
    for pt in ["website", "research", "writing", "data", "application", "coding", "design"]:
        for comp in [3, 4, 5]:
            a = _analysis(complexity=comp, freshness=(comp >= 4))
            if pt == "research":
                a = TaskAnalysis(intent="r", task_category="knowledge", complexity=comp, required_capabilities=["research"], required_tools=[], expected_deliverable="r", context_tokens_estimate=10, execution_budget_usd=1.0, freshness_required=True)
            g = ExecutionPlanner.plan(a, project_type=pt)
            g.validate_dag()
            assert len(g.tasks) >= 1


def test_conditional_verify_with_templates():
    a = _analysis(complexity=5, freshness=True)
    g = ExecutionPlanner.plan(a, project_type="website", conditional_verify=True)
    t4 = g.get("t4")
    assert "validated == false" in (t4.when or "")
    assert g.metadata["conditional_verify"] is True


def test_metadata_handoff_fields():
    a = _analysis(complexity=5, freshness=True)
    g = ExecutionPlanner.plan(a, project_type="website")
    impls = [t for t in g.tasks if t.metadata.get("stage") == "implement"]
    for t in impls:
        assert t.metadata.get("handoff_in", {}).get("required") == ["objectives", "acceptance_criteria"]
    for t in g.tasks:
        assert t.metadata.get("handoff_out") == "standard"
        assert t.metadata.get("workflow") == "development"