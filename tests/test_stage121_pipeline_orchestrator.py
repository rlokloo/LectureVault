from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace
import sqlite3

import pytest

from lecturevault.config import CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database, SCHEMA_VERSION
from lecturevault.pipeline.orchestrator import (
    PIPELINE_STEPS,
    DefaultPipelineExecutor,
    PipelineOrchestrator,
    StepOutcome,
)


def _repo(tmp_path: Path):
    db = tmp_path / "lecturevault.sqlite3"
    initialize_database(db)
    repo = LectureVaultRepository(db)
    repo.ensure_course(CourseConfig(
        code="TSDA", slug="tsda", term="2026F", name_ko="시계열", name_en="Time Series",
        professor_id="N", lectures_per_week=2, default_duration_min=120, total_weeks=15,
    ))
    lecture, _ = repo.create_lecture(
        course_code="TSDA", term="2026F", lecture_sequence=1,
        lecture_date=date(2026, 9, 10), create_pipeline_job=False,
    )
    return repo, lecture


class FakeExecutor:
    def __init__(self, outcomes=None, *, fail_step=None, require_context=None):
        self.outcomes = dict(outcomes or {})
        self.fail_step = fail_step
        self.require_context = dict(require_context or {})
        self.calls = []

    def execute(self, step_name: str, *, context: dict[str, str]):
        self.calls.append(step_name)
        if step_name == self.fail_step:
            raise RuntimeError(f"boom:{step_name}")
        for key, expected in self.require_context.get(step_name, {}).items():
            assert context.get(key) == expected
        return self.outcomes.get(step_name, StepOutcome(status="REUSED", reused=True))


def test_stage121_schema_v18_adds_pipeline_history_tables(tmp_path: Path):
    repo, _ = _repo(tmp_path)
    assert SCHEMA_VERSION == 18
    with sqlite3.connect(repo.db_path) as conn:
        assert conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0] == "18"
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"pipeline_runs", "pipeline_step_runs"} <= tables


def test_stage121_completed_run_records_every_step_and_reuse(tmp_path: Path):
    repo, lecture = _repo(tmp_path)
    executor = FakeExecutor()
    report = PipelineOrchestrator(repository=repo, executor=executor).start(
        lecture_id=lecture.lecture_id,
        vault_path=tmp_path / "vault",
        lecture_notes_dir="LectureVault",
        concepts_dir="LectureVault/Concepts",
    )
    assert report.run.status == "COMPLETED"
    assert executor.calls == list(PIPELINE_STEPS)
    assert len(report.steps) == len(PIPELINE_STEPS)
    assert all(step.status == "REUSED" for step in report.steps)
    assert all(step.attempt_count == 1 for step in report.steps)


def test_stage121_waiting_for_review_resumes_same_run_without_replaying_completed_steps(tmp_path: Path):
    repo, lecture = _repo(tmp_path)
    first = FakeExecutor(outcomes={
        "CANONICAL_TRANSCRIPT": StepOutcome(
            status="REUSED", output_kind="CANONICAL_TRANSCRIPT", output_pk="canonical_1",
            reused=True, values={"canonical_pk": "canonical_1"},
        ),
        "TRANSCRIPT_REVIEW": StepOutcome(
            status="WAITING_FOR_REVIEW", detail="one item remains",
        ),
    })
    orchestrator = PipelineOrchestrator(repository=repo, executor=first)
    waiting = orchestrator.start(
        lecture_id=lecture.lecture_id, vault_path=tmp_path / "vault",
        lecture_notes_dir="LectureVault", concepts_dir="LectureVault/Concepts",
    )
    assert waiting.run.status == "WAITING_FOR_REVIEW"
    assert first.calls[-1] == "TRANSCRIPT_REVIEW"
    completed_prefix = first.calls[:-1]

    second = FakeExecutor(outcomes={
        "TRANSCRIPT_REVIEW": StepOutcome(status="COMPLETED", reused=True),
        "CANONICAL_TRANSCRIPT": StepOutcome(
            status="REUSED", output_kind="CANONICAL_TRANSCRIPT", output_pk="canonical_1",
            reused=True, values={"canonical_pk": "canonical_1"},
        ),
    })
    resumed = PipelineOrchestrator(repository=repo, executor=second).resume(
        pipeline_run_pk=waiting.run.pipeline_run_pk
    )
    assert resumed.run.pipeline_run_pk == waiting.run.pipeline_run_pk
    assert resumed.run.status == "COMPLETED"
    assert second.calls[0] == "TRANSCRIPT_REVIEW"
    assert not any(step in second.calls for step in completed_prefix)


def test_stage121_failure_is_persisted_and_resume_starts_at_failed_step(tmp_path: Path):
    repo, lecture = _repo(tmp_path)
    failing = FakeExecutor(fail_step="CONCEPT_GROUPING")
    with pytest.raises(RuntimeError, match="boom:CONCEPT_GROUPING"):
        PipelineOrchestrator(repository=repo, executor=failing).start(
            lecture_id=lecture.lecture_id, vault_path=tmp_path / "vault",
            lecture_notes_dir="LectureVault", concepts_dir="LectureVault/Concepts",
        )
    run = repo.get_latest_resumable_pipeline_run(lecture.lecture_pk)
    assert run is not None and run.status == "FAILED"
    steps = repo.list_pipeline_step_runs(run.pipeline_run_pk)
    failed = next(s for s in steps if s.step_name == "CONCEPT_GROUPING")
    assert failed.status == "FAILED"
    assert failed.attempt_count == 1

    succeeding = FakeExecutor()
    resumed = PipelineOrchestrator(repository=repo, executor=succeeding).resume(
        pipeline_run_pk=run.pipeline_run_pk
    )
    assert resumed.run.status == "COMPLETED"
    assert succeeding.calls[0] == "CONCEPT_GROUPING"
    assert next(s for s in resumed.steps if s.step_name == "CONCEPT_GROUPING").attempt_count == 2


def test_stage121_resume_reconstructs_output_context_from_step_metadata(tmp_path: Path):
    repo, lecture = _repo(tmp_path)
    outcomes = {
        "CANONICAL_TRANSCRIPT": StepOutcome(
            status="COMPLETED", output_kind="CANONICAL_TRANSCRIPT", output_pk="canonical_x",
            values={"canonical_pk": "canonical_x"},
        ),
        "ATOMIC_CLAIMS": StepOutcome(
            status="COMPLETED", output_kind="CLAIM_RUN", output_pk="claim_x",
            values={"claim_run_pk": "claim_x"},
        ),
        "CONCEPT_GROUPING": StepOutcome(
            status="WAITING_FOR_REVIEW", detail="synthetic pause",
        ),
    }
    waiting = PipelineOrchestrator(repository=repo, executor=FakeExecutor(outcomes)).start(
        lecture_id=lecture.lecture_id, vault_path=tmp_path / "vault",
        lecture_notes_dir="LectureVault", concepts_dir="LectureVault/Concepts",
    )
    assert waiting.run.status == "WAITING_FOR_REVIEW"
    executor = FakeExecutor(
        outcomes={"CONCEPT_GROUPING": StepOutcome(status="COMPLETED", output_pk="group_x", values={"grouping_run_pk": "group_x"})},
        require_context={"CONCEPT_GROUPING": {"canonical_pk": "canonical_x", "claim_run_pk": "claim_x"}},
    )
    report = PipelineOrchestrator(repository=repo, executor=executor).resume(
        pipeline_run_pk=waiting.run.pipeline_run_pk, stop_after="CONCEPT_GROUPING"
    )
    assert report.run.status == "RUNNING"
    assert executor.calls == ["CONCEPT_GROUPING"]


def test_stage121_held_sections_finish_as_nonfailure(tmp_path: Path):
    repo, lecture = _repo(tmp_path)
    executor = FakeExecutor(outcomes={
        "TARGETED_REVERIFICATION": StepOutcome(
            status="COMPLETED", output_kind="RESOLVED_NOTE_CANDIDATE",
            output_pk="resolved_note", values={
                "resolved_note_run_pk": "resolved_note",
                "final_status": "READY_WITH_HELD_SECTIONS",
            },
        )
    })
    report = PipelineOrchestrator(repository=repo, executor=executor).start(
        lecture_id=lecture.lecture_id, vault_path=tmp_path / "vault",
        lecture_notes_dir="LectureVault", concepts_dir="LectureVault/Concepts",
    )
    assert report.run.status == "COMPLETED_WITH_HELD_SECTIONS"


def test_stage121_new_run_preserves_prior_history(tmp_path: Path):
    repo, lecture = _repo(tmp_path)
    orchestrator = PipelineOrchestrator(repository=repo, executor=FakeExecutor())
    first = orchestrator.start(
        lecture_id=lecture.lecture_id, vault_path=tmp_path / "vault",
        lecture_notes_dir="LectureVault", concepts_dir="LectureVault/Concepts",
    )
    second = orchestrator.start(
        lecture_id=lecture.lecture_id, vault_path=tmp_path / "vault",
        lecture_notes_dir="LectureVault", concepts_dir="LectureVault/Concepts",
    )
    assert first.run.pipeline_run_pk != second.run.pipeline_run_pk
    runs = repo.list_pipeline_runs(lecture_pk=lecture.lecture_pk)
    assert {r.pipeline_run_pk for r in runs} == {first.run.pipeline_run_pk, second.run.pipeline_run_pk}


def test_stage121_v17_to_v18_additive_migration_preserves_existing_rows(tmp_path: Path):
    repo, lecture = _repo(tmp_path)
    with sqlite3.connect(repo.db_path) as conn:
        conn.execute("DROP TABLE pipeline_step_runs")
        conn.execute("DROP TABLE pipeline_runs")
        conn.execute("UPDATE schema_meta SET value='17' WHERE key='schema_version'")
        before = conn.execute("SELECT lecture_id FROM lectures WHERE lecture_pk=?", (lecture.lecture_pk,)).fetchone()[0]
        conn.commit()
    initialize_database(repo.db_path)
    with sqlite3.connect(repo.db_path) as conn:
        assert conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0] == "18"
        assert conn.execute("SELECT lecture_id FROM lectures WHERE lecture_pk=?", (lecture.lecture_pk,)).fetchone()[0] == before
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"pipeline_runs", "pipeline_step_runs"} <= tables


def test_stage121_zero_ambiguity_does_not_count_a_provider_call():
    report = SimpleNamespace(ambiguity_count=0, cache_hit=False)
    assert DefaultPipelineExecutor._ambiguity_provider_call_count(report) == 0
    assert DefaultPipelineExecutor._ambiguity_provider_call_count(
        SimpleNamespace(ambiguity_count=2, cache_hit=True)
    ) == 0
    assert DefaultPipelineExecutor._ambiguity_provider_call_count(
        SimpleNamespace(ambiguity_count=2, cache_hit=False)
    ) == 1


def test_stage121_historical_claim_speaker_provenance_is_forwarded(monkeypatch, tmp_path: Path):
    repo, lecture = _repo(tmp_path)
    completed = SimpleNamespace(run_pk="claim_completed", status="COMPLETED")
    claims = [
        SimpleNamespace(speaker_role="TA", speaker_label="Lab TA"),
        SimpleNamespace(speaker_role="TA", speaker_label="Lab TA"),
    ]
    monkeypatch.setattr(
        repo, "list_claim_extraction_runs",
        lambda *, lecture_pk, canonical_pk=None: [completed],
    )
    monkeypatch.setattr(repo, "list_atomic_claims", lambda run_pk: claims)

    app_config = SimpleNamespace(
        claim_extraction=SimpleNamespace(),
        paths=SimpleNamespace(data_dir=tmp_path / "data"),
    )
    executor = DefaultPipelineExecutor(
        app_config=app_config, course_configs=(), repository=repo,
        lecture_id=lecture.lecture_id, vault_path=None,
        lecture_notes_dir="LectureVault", concepts_dir="LectureVault/Concepts",
    )
    captured = {}

    class FakeProcessor:
        def __init__(self, **kwargs):
            pass

        def extract(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                reused=True, run_pk="claim_completed", artifact_sha256="a" * 64,
                provider_call_count=0,
            )

    monkeypatch.setattr(
        "lecturevault.pipeline.orchestrator.OpenAIAtomicClaimExtractor",
        lambda **kwargs: object(),
    )
    monkeypatch.setattr(
        "lecturevault.pipeline.orchestrator.AtomicClaimExtractionProcessor",
        FakeProcessor,
    )

    outcome = executor._claims({"canonical_pk": "golden_fixed"})
    assert captured["speaker_role"] == "TA"
    assert captured["speaker_label"] == "Lab TA"
    assert outcome.status == "REUSED"
    assert outcome.provider_call_count == 0


def test_stage121_lecture_publication_reuses_active_graph_linked_identity(monkeypatch, tmp_path: Path):
    repo, lecture = _repo(tmp_path)
    vault = tmp_path / "vault"
    selection = SimpleNamespace(graph_run_pk="graph_active")
    graph = SimpleNamespace(
        graph_run_pk="graph_active",
        lecture_pk=lecture.lecture_pk,
        resolution_run_pk="resolution_active",
        status="COMPLETED",
    )
    mention = SimpleNamespace(concept_id="concept-1", knowledge_concept_pk="knowledgeconcept_1")
    concept = SimpleNamespace(note_slug="Trend")

    monkeypatch.setattr(
        repo,
        "get_concept_graph_projection_selection",
        lambda **kwargs: selection,
    )
    monkeypatch.setattr(repo, "get_concept_graph_run", lambda graph_run_pk: graph)
    monkeypatch.setattr(
        repo,
        "list_knowledge_concept_mentions",
        lambda *, graph_run_pk=None, knowledge_concept_pk=None: [mention],
    )
    monkeypatch.setattr(repo, "get_knowledge_concept", lambda pk: concept)

    captured = {}

    class FakePublisher:
        def __init__(self, **kwargs):
            pass

        def publish(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                reused=True,
                published_note_pk="published_v003",
                content_sha256="a" * 64,
                publication_status="READY_WITH_HELD_SECTIONS",
            )

    class FakeConceptPublisher:
        def __init__(self, **kwargs):
            pass

        def sync_anchor_for_publication(self, **kwargs):
            captured["anchor_sync"] = kwargs

    monkeypatch.setattr("lecturevault.pipeline.orchestrator.ObsidianPublisher", FakePublisher)
    monkeypatch.setattr("lecturevault.pipeline.orchestrator.ConceptGraphPublisher", FakeConceptPublisher)

    executor = DefaultPipelineExecutor(
        app_config=SimpleNamespace(),
        course_configs=(),
        repository=repo,
        lecture_id=lecture.lecture_id,
        vault_path=vault,
        lecture_notes_dir="LectureVault",
        concepts_dir="LectureVault/Concepts",
    )
    outcome = executor._lecture_publication({"resolution_run_pk": "resolution_active"})

    assert captured["graph_run_pk"] == "graph_active"
    assert captured["renderer_version"] == "stage112-concept-linked-obsidian-v1"
    assert captured["contract_version"] == "stage112-concept-linked-publication-v1"
    assert captured["concept_links"] == {"concept-1": "LectureVault/Concepts/Trend"}
    assert outcome.status == "REUSED"
    assert outcome.reused is True
    assert outcome.output_pk == "published_v003"
    assert outcome.values["graph_run_pk"] == "graph_active"
