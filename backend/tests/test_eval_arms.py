from __future__ import annotations

import json
import os

import pytest

import scripts.benchmark_arms as ba


def test_refuses_real_without_key(monkeypatch):
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    assert ba.main(["--real"]) == 2


def test_mock_run_produces_six_arms_and_report(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    out = tmp_path / "arms_report.json"
    rc = ba.main(["--mock", "--output", str(out)])
    assert rc == 0
    assert out.exists()
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["arms_count"] == 6
    assert len(report["arms"]) == 6
    assert all(r["evidence"] == "MOCK" for r in report["arms"])
    assert "markdown_table" in report
    # arm names
    names = [r["name"] for r in report["arms"]]
    assert "single_flagship" in names
    assert "skept_multi" in names


def test_acceptance_evaluators_contains_schema_tests():
    assert ba.evaluate_acceptance({"type": "contains", "spec": ["foo", "bar"]}, "foo and bar baz") is True
    assert ba.evaluate_acceptance({"type": "contains", "spec": ["foo", "bar"]}, "foo only") is False
    assert ba.evaluate_acceptance({"type": "schema", "spec": {"required": ["name", "age"]}}, '{"name": "Ada", "age": 36}') is True
    assert ba.evaluate_acceptance({"type": "schema", "spec": {"required": ["name", "age"]}}, '{"name": "Ada"}') is False
    assert ba.evaluate_acceptance({"type": "tests", "spec": {"expected": "42"}}, "the answer is 42") is True
    assert ba.evaluate_acceptance({"type": "exact", "spec": "391"}, "391") is True


def test_cost_per_success_none_when_no_successes():
    tasks = [{"id": "t1", "acceptance": {"type": "exact", "spec": "nope"}}]
    def chat_fn(case):
        return {"output": "wrong", "cost_usd": 1.0, "is_mock": True}
    report = ba.run_benchmark(dataset={"tasks": tasks}, chat_fn=chat_fn, mock=True)
    assert report["arms"][0]["cost_per_success"] is None


def test_flagship_better_surfaced_not_hidden():
    tasks = [{"id": "t-better", "acceptance": {"type": "exact", "spec": "yes"}}]

    def chat_fn(arm, case):
        if arm == "A":
            return {"output": "yes", "is_mock": True}
        return {"output": "no", "is_mock": True}

    report = ba.run_benchmark(dataset={"tasks": tasks}, chat_fn=chat_fn, mock=True)
    assert "t-better" in report.get("single_flagship_better", []) or "t-better" in report.get("flagship_better_than_skept_multi", [])


def test_dataset_has_18_tasks_and_three_failure_sensitive():
    import json
    from pathlib import Path

    data = json.loads(Path(ba.DEFAULT_DATASET).read_text(encoding="utf-8"))
    assert data.get("version") == "heldout-1.0"
    assert len(data["tasks"]) == 18
    fs = [t for t in data["tasks"] if t.get("failure_sensitive") is True]
    assert len(fs) == 3
    personas = {t["persona"] for t in data["tasks"]}
    assert {"developer", "marketer", "business"} <= personas


def test_default_mock_run_writes_arms_report(monkeypatch):
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    # run in mock mode via function
    ba.run_benchmark(mock=True)
    assert ba.DEFAULT_OUTPUT.exists()


def test_cost_per_success_computed_when_success():
    tasks = [{"id": "t1", "acceptance": {"type": "exact", "spec": "yes"}}]
    def chat_fn(case):
        return {"output": "yes", "cost_usd": 2.0, "is_mock": True}
    report = ba.run_benchmark(dataset={"tasks": tasks}, chat_fn=chat_fn, mock=True)
    # 6 arms, each success cost 2 => cost_per_success 2.0
    assert report["arms"][0]["cost_per_success"] == 2.0