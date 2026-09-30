from __future__ import annotations

import importlib.util
from pathlib import Path
import sqlite3

import pytest

from lecturevault.app import build_parser
from lecturevault.db.schema import SCHEMA_VERSION, initialize_database
from lecturevault.qa.conversation import (
    ConversationalQAService,
    DIRECT_RESOLVER_VERSION,
    QASessionStore,
    SESSION_CONTRACT_VERSION,
)
from lecturevault.qa.store import GroundedQAStore


def _load(name: str, filename: str):
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


_stage1333 = _load("_stage1341_stage1333_fixture", "test_stage1333_comparison_coverage.py")
_stage1332 = _stage1333._stage1332
_stage131 = _load("_stage1341_stage131_fixture", "test_stage131_retrieval.py")
_stage132 = _stage1333._stage132
_qa_config = _stage1333._qa_config
FakeQABackend = _stage1333.FakeQABackend


def test_stage1341_schema_v22_adds_session_tables_additively(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    backend = FakeQABackend()
    qa = _stage132.GroundedQAService(repository=repo, config=_qa_config(), backend=backend).ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="What is stationarity?",
        lecture_id=lecture.lecture_id,
    )
    with sqlite3.connect(repo.db_path) as conn:
        before = conn.execute(
            "SELECT qa_run_pk, outcome, answer_text FROM grounded_qa_runs WHERE qa_run_pk=?",
            (qa.qa_run_pk,),
        ).fetchone()
        for table in (
            "grounded_qa_turn_context_refs",
            "grounded_qa_turn_resolutions",
            "grounded_qa_session_turns",
            "grounded_qa_sessions",
        ):
            conn.execute(f"DROP TABLE {table}")
        conn.execute("UPDATE schema_meta SET value='21' WHERE key='schema_version'")
        conn.commit()

    initialize_database(repo.db_path)
    assert SCHEMA_VERSION == 22
    with sqlite3.connect(repo.db_path) as conn:
        assert conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0] == "22"
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        after = conn.execute(
            "SELECT qa_run_pk, outcome, answer_text FROM grounded_qa_runs WHERE qa_run_pk=?",
            (qa.qa_run_pk,),
        ).fetchone()
    assert after == before
    assert {
        "grounded_qa_sessions",
        "grounded_qa_session_turns",
        "grounded_qa_turn_resolutions",
        "grounded_qa_turn_context_refs",
    } <= tables


def test_stage1341_direct_turn_wraps_existing_grounded_qa_without_history_as_evidence(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    backend = FakeQABackend()
    service = ConversationalQAService(repository=repo, config=_qa_config(), backend=backend)
    session = service.start_session(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        default_lecture_id=lecture.lecture_id,
    )
    result = service.ask_direct(
        qa_session_pk=session.qa_session_pk,
        message="What is stationarity?",
    )

    assert result.session.contract_version == SESSION_CONTRACT_VERSION
    assert result.turn.turn_number == 1
    assert result.turn.status == "COMPLETED"
    assert result.turn.lecture_id == lecture.lecture_id
    assert result.resolution.resolution_mode == "DIRECT"
    assert result.resolution.resolver_version == DIRECT_RESOLVER_VERSION
    assert result.resolution.original_message == "What is stationarity?"
    assert result.resolution.resolved_question == "What is stationarity?"
    assert result.resolution.provider_call_count == 0
    assert result.qa_result.outcome == "ANSWERED"
    assert result.turn.qa_run_pk == result.qa_result.qa_run_pk

    with sqlite3.connect(repo.db_path) as conn:
        refs = conn.execute(
            "SELECT COUNT(*) FROM grounded_qa_turn_context_refs WHERE qa_turn_pk=?",
            (result.turn.qa_turn_pk,),
        ).fetchone()[0]
    assert refs == 0


def test_stage1341_session_turn_reuses_underlying_answer_but_preserves_new_turn(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    backend = FakeQABackend()
    service = ConversationalQAService(repository=repo, config=_qa_config(), backend=backend)
    session = service.start_session(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        default_lecture_id=lecture.lecture_id,
    )
    first = service.ask_direct(qa_session_pk=session.qa_session_pk, message="What is stationarity?")
    second = service.ask_direct(qa_session_pk=session.qa_session_pk, message="What is stationarity?")

    assert first.turn.qa_turn_pk != second.turn.qa_turn_pk
    assert second.turn.turn_number == 2
    assert second.qa_result.reused is True
    assert second.qa_result.reused_from_qa_run_pk == first.qa_result.qa_run_pk
    assert second.qa_result.provider_call_count == 0
    turns = service.store.list_turns(session.qa_session_pk)
    assert [turn.turn_number for turn in turns] == [1, 2]
    assert [turn.qa_run_pk for turn in turns] == [first.qa_result.qa_run_pk, second.qa_result.qa_run_pk]


def test_stage1341_closed_session_rejects_new_turn(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=False)
    store = QASessionStore(repo.db_path)
    session = store.create_session(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        default_lecture_id=lecture.lecture_id,
    )
    closed = store.close_session(session.qa_session_pk)
    assert closed.status == "CLOSED"
    assert closed.closed_at
    with pytest.raises(RuntimeError, match="not active"):
        store.create_direct_turn(
            qa_session_pk=session.qa_session_pk,
            user_message="What is stationarity?",
            lecture_id=None,
        )


def test_stage1341_cli_registers_session_commands():
    parser = build_parser()
    assert parser.parse_args(["start-qa-session", "--search-corpus-run-pk", "x"]).func.__name__ == "cmd_start_qa_session"
    assert parser.parse_args(["ask-session", "--qa-session-pk", "s", "--message", "hello"]).func.__name__ == "cmd_ask_session"
    assert parser.parse_args(["list-qa-sessions"]).func.__name__ == "cmd_list_qa_sessions"
    assert parser.parse_args(["show-qa-session", "--qa-session-pk", "s"]).func.__name__ == "cmd_show_qa_session"
    assert parser.parse_args(["close-qa-session", "--qa-session-pk", "s"]).func.__name__ == "cmd_close_qa_session"
