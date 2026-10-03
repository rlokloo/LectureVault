from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sqlite3

from lecturevault.qa.conversation import (
    CLARIFICATION_RECOVERY_VERSION,
    DETERMINISTIC_FOLLOWUP_RESOLVER_VERSION,
    ConversationalQAService,
)


def _load(name: str, filename: str):
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


_stage1342 = _load("_stage1343_stage1342_fixture", "test_stage1342_followup_resolver.py")
_stage131 = _stage1342._stage131
_qa_config = _stage1342._qa_config
FollowupBackend = _stage1342.FollowupBackend
_unresolved_payload = _stage1342._unresolved_payload
_resolved_payload = _stage1342._resolved_payload


def _service(tmp_path: Path, backend: FollowupBackend, *, default=True):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    service = ConversationalQAService(repository=repo, config=_qa_config(), backend=backend)
    session = service.start_session(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        default_lecture_id=lecture.lecture_id if default else None,
    )
    return repo, lecture, corpus, service, session


def test_stage1343_lecture_followup_is_provider_free_deterministic(tmp_path: Path):
    backend = FollowupBackend()
    _, lecture, _, service, session = _service(tmp_path, backend)
    first = service.ask(qa_session_pk=session.qa_session_pk, message="What is stationarity?")
    second = service.ask(qa_session_pk=session.qa_session_pk, message="그럼 L01에서는?")

    assert first.qa_result is not None
    assert second.resolution.resolution_mode == "CONTEXT_RESOLVED"
    assert second.resolution.resolver_version == DETERMINISTIC_FOLLOWUP_RESOLVER_VERSION
    assert second.resolution.provider_call_count == 0
    assert backend.resolve_calls == 0
    assert "stationarity" in (second.resolution.resolved_question or "").lower()
    assert lecture.lecture_id in (second.resolution.resolved_question or "")
    assert second.turn.lecture_id == lecture.lecture_id
    refs = service.store.list_context_refs(second.turn.qa_turn_pk)
    assert len(refs) == 1
    assert refs[0].source_turn_pk == first.turn.qa_turn_pk
    assert refs[0].context_role == "CONCEPT_REFERENT"


def test_stage1343_comparison_followup_carries_prior_lecture_and_topic_without_provider(tmp_path: Path):
    backend = FollowupBackend()
    _, lecture, _, service, session = _service(tmp_path, backend, default=False)
    prior = ({
        "qa_turn_pk": "qaturn_prior",
        "turn_number": 2,
        "user_message": "그럼 L9001에서는?",
        "resolved_question": "TSDA-2026F-20260922-L9001에서는 잔차가 뭐야?",
        "lecture_id": "TSDA-2026F-20260922-L9001",
        "outcome": "ANSWERED",
    },)
    allowed = (lecture.lecture_id, "TSDA-2026F-20260922-L9001")
    resolved = service._deterministic_followup(
        current_message="L01이랑 비교하면?",
        prior_turns=prior,
        allowed_lecture_ids=allowed,
    )
    assert resolved is not None
    question, refs, _ = resolved
    assert lecture.lecture_id in question
    assert "TSDA-2026F-20260922-L9001" in question
    assert "잔차" in question
    assert [ref["context_role"] for ref in refs] == ["LECTURE_REFERENT", "CONCEPT_REFERENT"]
    assert backend.resolve_calls == 0


def test_stage1343_clarification_response_recovers_without_second_resolver_call(tmp_path: Path):
    backend = FollowupBackend([_unresolved_payload()])
    _, _, _, service, session = _service(tmp_path, backend)
    service.ask(qa_session_pk=session.qa_session_pk, message="What is stationarity?")
    unresolved = service.ask(qa_session_pk=session.qa_session_pk, message="그건?")
    assert unresolved.turn.error_code == "FOLLOWUP_UNRESOLVED"

    recovered = service.ask(
        qa_session_pk=session.qa_session_pk,
        message="stationarity를 말한 거야.",
    )
    assert recovered.resolution.resolution_mode == "CONTEXT_RESOLVED"
    assert recovered.resolution.resolver_version == CLARIFICATION_RECOVERY_VERSION
    assert recovered.resolution.provider_call_count == 0
    assert backend.resolve_calls == 1
    assert recovered.qa_result is not None
    assert "stationarity" in (recovered.resolution.resolved_question or "").lower()
    refs = service.store.list_context_refs(recovered.turn.qa_turn_pk)
    assert len(refs) == 1
    assert refs[0].source_turn_pk == unresolved.turn.qa_turn_pk
    assert refs[0].context_role == "USER_MESSAGE"
    snapshot = json.loads(recovered.resolution.context_snapshot_json)
    assert snapshot["answer_text_included"] is False
    assert snapshot["citation_text_included"] is False
    assert snapshot["clarification_source"]["qa_turn_pk"] == unresolved.turn.qa_turn_pk


def test_stage1343_failed_unresolved_turn_does_not_poison_later_referent_chain(tmp_path: Path):
    backend = FollowupBackend([_unresolved_payload()])
    _, _, _, service, session = _service(tmp_path, backend)
    first = service.ask(qa_session_pk=session.qa_session_pk, message="What is stationarity?")
    unresolved = service.ask(qa_session_pk=session.qa_session_pk, message="그건?")
    third = service.ask(qa_session_pk=session.qa_session_pk, message="그럼 L01에서는?")

    assert unresolved.turn.error_code == "FOLLOWUP_UNRESOLVED"
    assert third.resolution.resolver_version == DETERMINISTIC_FOLLOWUP_RESOLVER_VERSION
    assert third.resolution.provider_call_count == 0
    refs = service.store.list_context_refs(third.turn.qa_turn_pk)
    assert refs and all(ref.source_turn_pk == first.turn.qa_turn_pk for ref in refs)
    assert all(ref.source_turn_pk != unresolved.turn.qa_turn_pk for ref in refs)


def test_stage1343_prior_assistant_answer_canary_never_enters_resolver_or_context_snapshot(tmp_path: Path):
    backend = FollowupBackend([_resolved_payload()])
    repo, _, _, service, session = _service(tmp_path, backend)
    first = service.ask(qa_session_pk=session.qa_session_pk, message="What is stationarity?")
    with sqlite3.connect(repo.db_path) as conn:
        conn.execute(
            "UPDATE grounded_qa_runs SET answer_text=? WHERE qa_run_pk=?",
            ("ANSWER_ONLY_SECRET_CANARY", first.qa_result.qa_run_pk),
        )
        conn.commit()

    second = service.ask(qa_session_pk=session.qa_session_pk, message="What about that?")
    assert second.resolution.resolution_mode == "CONTEXT_RESOLVED"
    resolver_blob = json.dumps(backend.resolve_inputs[0], ensure_ascii=False)
    snapshot_blob = second.resolution.context_snapshot_json
    output_blob = second.resolution.resolver_output_json or ""
    assert "ANSWER_ONLY_SECRET_CANARY" not in resolver_blob
    assert "ANSWER_ONLY_SECRET_CANARY" not in snapshot_blob
    assert "ANSWER_ONLY_SECRET_CANARY" not in output_blob


def test_stage1343_exact_repeat_deterministic_followup_reuses_grounded_qa_but_keeps_turns(tmp_path: Path):
    backend = FollowupBackend()
    _, _, _, service, session = _service(tmp_path, backend)
    service.ask(qa_session_pk=session.qa_session_pk, message="What is stationarity?")
    first = service.ask(qa_session_pk=session.qa_session_pk, message="그럼 L01에서는?")
    second = service.ask(qa_session_pk=session.qa_session_pk, message="그럼 L01에서는?")

    assert first.turn.qa_turn_pk != second.turn.qa_turn_pk
    assert first.resolution.resolver_version == DETERMINISTIC_FOLLOWUP_RESOLVER_VERSION
    assert second.resolution.resolver_version == DETERMINISTIC_FOLLOWUP_RESOLVER_VERSION
    assert first.resolution.resolved_question == second.resolution.resolved_question
    assert second.resolution.provider_call_count == 0
    assert second.qa_result is not None and second.qa_result.reused is True
    assert second.qa_result.provider_call_count == 0
    assert second.qa_result.reused_from_qa_run_pk == first.qa_result.qa_run_pk
    assert backend.resolve_calls == 0


def test_stage1343_korean_full_lecture_id_with_postposition_is_scoped_correctly():
    allowed = (
        "TSDA-2026F-20260910-L01",
        "TSDA-2026F-20260922-L9001",
    )
    question = "TSDA-2026F-20260922-L9001에서는 잔차가 뭐야?"
    assert ConversationalQAService._lecture_tokens(question) == {"L9001"}
    assert ConversationalQAService._unique_scoped_lecture_id(question, allowed) == allowed[1]
    assert ConversationalQAService._question_topic(question) == "잔차"
