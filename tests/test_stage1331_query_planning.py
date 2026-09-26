from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sqlite3

import pytest

from lecturevault.db.schema import SCHEMA_VERSION, initialize_database
from lecturevault.qa.backend import BackendCall, GroundedQAError
from lecturevault.qa.planning import PLAN_VERSION, PLANNER_PROMPT_VERSION
from lecturevault.qa.service import GroundedQAService, QUERY_PLAN_CONTRACT_VERSION
from lecturevault.qa.store import GroundedQAStore


def _load(name: str, filename: str):
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


_stage132 = _load("_stage1331_stage132_fixture", "test_stage132_grounded_qa.py")
_stage131 = _stage132._stage131
_qa_config = _stage132._qa_config
FakeQABackend = _stage132.FakeQABackend


class PlanningBackend(FakeQABackend):
    def __init__(self, *, invalid_anchor: bool = False):
        super().__init__()
        self.plan_calls = 0
        self.invalid_anchor = invalid_anchor

    def plan(self, *, question, lecture_id, seed_catalog):
        self.plan_calls += 1
        anchor = "S999" if self.invalid_anchor else seed_catalog[0].anchor_id
        return BackendCall(
            payload={
                "is_multi_part": False,
                "max_graph_hops": 1,
                "subquestions": [
                    {
                        "kind": "COMPARE_CONCEPTS",
                        "text": question,
                        "anchor_ids": [anchor],
                        "operations": ["FETCH_SECTION_EVIDENCE", "EXPAND_GRAPH"],
                        "relation_types": ["PART_OF"],
                    }
                ],
            },
            provider_call_count=1,
            input_tokens=30,
            output_tokens=10,
            estimated_cost_usd=0.0004,
            request_ids=(f"plan-{self.plan_calls}",),
            latency_ms=1,
        )


def _snapshot(conn: sqlite3.Connection, table: str):
    cols = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
    rows = conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
    return cols, rows


def test_stage1331_schema_v21_is_additive_and_preserves_stage132_history(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=False)
    result = GroundedQAService(
        repository=repo, config=_qa_config(), backend=FakeQABackend()
    ).ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="Stationarity",
        lecture_id=lecture.lecture_id,
    )
    assert result.outcome == "ANSWERED"

    new_tables = [
        "grounded_qa_answer_unit_subquestions",
        "grounded_qa_comparison_evidence",
        "grounded_qa_comparisons",
        "grounded_qa_retrieval_steps",
        "grounded_qa_subquestions",
        "grounded_qa_plans",
    ]
    with sqlite3.connect(repo.db_path) as conn:
        before = {
            table: _snapshot(conn, table)
            for table in ("grounded_qa_runs", "grounded_qa_evidence", "grounded_qa_answer_units")
        }
        for table in new_tables:
            conn.execute(f"DROP TABLE {table}")
        conn.execute("UPDATE schema_meta SET value='20' WHERE key='schema_version'")
        conn.commit()

    initialize_database(repo.db_path)
    assert SCHEMA_VERSION == 21
    with sqlite3.connect(repo.db_path) as conn:
        assert conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0] == "21"
        after = {
            table: _snapshot(conn, table)
            for table in ("grounded_qa_runs", "grounded_qa_evidence", "grounded_qa_answer_units")
        }
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert after == before
    assert set(new_tables) <= tables


def test_stage1331_simple_question_uses_deterministic_plan_without_planner_call(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=False)
    backend = PlanningBackend()
    result = GroundedQAService(repository=repo, config=_qa_config(), backend=backend).ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="What is stationarity?",
        lecture_id=lecture.lecture_id,
    )
    store = GroundedQAStore(repo.db_path)
    plan = store.load_plan(result.qa_run_pk)
    subquestions = store.load_subquestions(result.qa_run_pk)
    assert result.outcome == "ANSWERED"
    assert backend.plan_calls == 0
    assert backend.generate_calls == 1 and backend.verify_calls == 1
    assert result.provider_call_count == 2
    assert plan is not None and plan.validation_status == "VALID"
    assert plan.planner_mode == "DETERMINISTIC"
    assert plan.plan_version == PLAN_VERSION
    assert plan.planner_prompt_version == PLANNER_PROMPT_VERSION
    assert plan.provider_call_count == 0
    assert len(subquestions) == 1 and subquestions[0].kind == "DEFINITION"


def test_stage1331_structured_plan_is_closed_over_seed_catalog_and_persisted(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    backend = PlanningBackend()
    result = GroundedQAService(repository=repo, config=_qa_config(), backend=backend).ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="Compare stationarity and its related concept",
        lecture_id=lecture.lecture_id,
    )
    store = GroundedQAStore(repo.db_path)
    run = store.get_run(result.qa_run_pk)
    plan = store.load_plan(result.qa_run_pk)
    subquestions = store.load_subquestions(result.qa_run_pk)
    assert run is not None and run.contract_version == QUERY_PLAN_CONTRACT_VERSION
    assert plan is not None and plan.planner_mode == "STRUCTURED_MODEL"
    assert plan.validation_status == "VALID"
    assert plan.provider_call_count == 1
    assert json.loads(plan.request_ids_json) == ["plan-1"]
    assert json.loads(subquestions[0].anchor_ids_json) == ["S001"]
    assert backend.plan_calls == 1 and backend.generate_calls == 1 and backend.verify_calls == 1
    assert result.provider_call_count == 3
    assert result.input_tokens == 180
    assert result.output_tokens == 40
    assert result.estimated_cost_usd == pytest.approx(0.0019)


def test_stage1331_invalid_planner_anchor_persists_failed_run_and_usage(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    backend = PlanningBackend(invalid_anchor=True)
    service = GroundedQAService(repository=repo, config=_qa_config(), backend=backend)
    with pytest.raises(GroundedQAError, match="unknown seed anchor ID"):
        service.ask(
            search_corpus_run_pk=corpus.search_corpus_run_pk,
            question="Compare stationarity and its related concept",
            lecture_id=lecture.lecture_id,
        )
    rows = service.store.list_runs(limit=10)
    run = rows[0]
    plan = service.store.load_plan(run.qa_run_pk)
    assert run.status == "FAILED"
    assert run.error_code == "QUERY_PLANNING_FAILED"
    assert run.provider_call_count == 1
    assert run.input_tokens == 30 and run.output_tokens == 10
    assert run.estimated_cost_usd == pytest.approx(0.0004)
    assert plan is not None and plan.validation_status == "INVALID"
    assert plan.provider_call_count == 1
    assert "S999" in (plan.planner_output_json or "")
    assert backend.generate_calls == backend.verify_calls == 0


def test_stage1331_exact_repeat_complex_request_reuses_before_planner_and_clones_plan(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    backend = PlanningBackend()
    service = GroundedQAService(repository=repo, config=_qa_config(), backend=backend)
    kwargs = dict(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="Compare stationarity and its related concept",
        lecture_id=lecture.lecture_id,
    )
    first = service.ask(**kwargs)
    second = service.ask(**kwargs)
    assert second.qa_run_pk != first.qa_run_pk
    assert second.reused is True
    assert second.reused_from_qa_run_pk == first.qa_run_pk
    assert second.answer_text == first.answer_text
    assert second.provider_call_count == 0
    assert second.input_tokens == 0 and second.output_tokens == 0
    assert second.estimated_cost_usd == pytest.approx(0.0)
    assert backend.plan_calls == 1 and backend.generate_calls == 1 and backend.verify_calls == 1

    first_plan = service.store.load_plan(first.qa_run_pk)
    second_plan = service.store.load_plan(second.qa_run_pk)
    assert first_plan and second_plan
    assert first_plan.plan_json == second_plan.plan_json
    assert first_plan.request_key_hash == second_plan.request_key_hash
    assert second_plan.provider_call_count == 0
    first_subq = service.store.load_subquestions(first.qa_run_pk)
    second_subq = service.store.load_subquestions(second.qa_run_pk)
    assert [(x.kind, x.text, x.anchor_ids_json, x.operations_json) for x in first_subq] == [
        (x.kind, x.text, x.anchor_ids_json, x.operations_json) for x in second_subq
    ]
