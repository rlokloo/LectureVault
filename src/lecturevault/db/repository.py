from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
import sqlite3
import uuid

from lecturevault.config import CourseConfig
from lecturevault.identity import make_lecture_id
from lecturevault.pipeline.states import (
    BLOCKED_STATES,
    FAILURE_STATES,
    JobState,
    JobType,
    validate_transition,
)

from .connection import open_connection, transaction
from .models import (
    Artifact,
    CostUsage,
    Course,
    Job,
    Lecture,
    Marker,
    ModelRun,
    Recording,
    RecordingSource,
    Resource,
    ResourceBlock,
    ResourceVersion,
    LectureResourceBinding,
    ResourceVisual,
    ResourceVisualAnalysis,
    TranscriptSegment,
    CourseLexiconBuild,
    CourseLexiconTerm,
    CourseLexiconAlias,
    CourseLexiconEvidence,
    TranscriptAmbiguity,
    AmbiguityCandidate,
    AmbiguityEvidence,
    AmbiguityResolution,
    GoldenTranscriptVersion,
    GoldenTranscriptResolutionLink,
    BenchmarkSample,
    GoldReferenceVersion,
    BenchmarkEvaluationRun,
    ClaimExtractionRun,
    AtomicClaim,
    ClaimEvidenceSpan,
    ClaimAmbiguityDependency,
    ClaimRelation,
    ConceptGroupingRun,
    ConceptGroup,
    ConceptGroupMembership,
    NoteGenerationRun,
    NoteConceptSection,
    NoteSummaryUnit,
    NoteSummaryUnitClaim,
    NoteClaimCoverage,
    NoteAIEnrichment,
    VerificationRun,
    VerificationResult,
    VerificationEvidence,
    PublicationGate,
    PublicationGateBlocker,
    VerificationResolutionRun,
    VerificationResolution,
    VerificationResolutionOverride,
    NotePublicationRun,
    PublishedNote,
    ConceptGraphRun,
    KnowledgeConcept,
    KnowledgeConceptAlias,
    KnowledgeConceptMention,
    KnowledgeRelation,
    KnowledgeRelationEvidence,
    ConceptNotePublication,
    ConceptGraphProjectionSelection,
    LectureAnchorPublication,
    PipelineRun,
    PipelineStepRun,
    SearchCorpusRun,
    SearchCorpusMembership,
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_pk(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"




def _row_to_concept_graph_run(row: sqlite3.Row) -> ConceptGraphRun:
    return ConceptGraphRun(**dict(row))


def _row_to_knowledge_concept(row: sqlite3.Row) -> KnowledgeConcept:
    return KnowledgeConcept(**dict(row))


def _row_to_knowledge_concept_alias(row: sqlite3.Row) -> KnowledgeConceptAlias:
    return KnowledgeConceptAlias(**dict(row))


def _row_to_knowledge_concept_mention(row: sqlite3.Row) -> KnowledgeConceptMention:
    return KnowledgeConceptMention(**dict(row))


def _row_to_knowledge_relation(row: sqlite3.Row) -> KnowledgeRelation:
    return KnowledgeRelation(**dict(row))


def _row_to_knowledge_relation_evidence(row: sqlite3.Row) -> KnowledgeRelationEvidence:
    return KnowledgeRelationEvidence(**dict(row))


def _row_to_concept_note_publication(row: sqlite3.Row) -> ConceptNotePublication:
    return ConceptNotePublication(**dict(row))


def _row_to_concept_graph_projection_selection(row: sqlite3.Row) -> ConceptGraphProjectionSelection:
    return ConceptGraphProjectionSelection(**dict(row))


def _row_to_lecture_anchor_publication(row: sqlite3.Row) -> LectureAnchorPublication:
    return LectureAnchorPublication(**dict(row))

def _row_to_search_corpus_run(row: sqlite3.Row) -> SearchCorpusRun:
    return SearchCorpusRun(**dict(row))


def _row_to_search_corpus_membership(row: sqlite3.Row) -> SearchCorpusMembership:
    return SearchCorpusMembership(**dict(row))


def _row_to_pipeline_run(row: sqlite3.Row) -> PipelineRun:
    return PipelineRun(**dict(row))


def _row_to_pipeline_step_run(row: sqlite3.Row) -> PipelineStepRun:
    return PipelineStepRun(**dict(row))


def _row_to_course(row: sqlite3.Row) -> Course:
    return Course(**dict(row))


def _row_to_lecture(row: sqlite3.Row) -> Lecture:
    data = dict(row)
    data["lecture_date"] = date.fromisoformat(data["lecture_date"])
    data["status"] = JobState(data["status"])
    return Lecture(**data)


def _row_to_job(row: sqlite3.Row) -> Job:
    data = dict(row)
    data["job_type"] = JobType(data["job_type"])
    data["state"] = JobState(data["state"])
    return Job(**data)


def _row_to_artifact(row: sqlite3.Row) -> Artifact:
    return Artifact(**dict(row))


def _row_to_recording(row: sqlite3.Row) -> Recording:
    return Recording(**dict(row))


def _row_to_recording_source(row: sqlite3.Row) -> RecordingSource:
    return RecordingSource(**dict(row))


def _row_to_marker(row: sqlite3.Row) -> Marker:
    return Marker(**dict(row))


def _row_to_resource(row: sqlite3.Row) -> Resource:
    return Resource(**dict(row))


def _row_to_resource_version(row: sqlite3.Row) -> ResourceVersion:
    return ResourceVersion(**dict(row))


def _row_to_lecture_resource_binding(row: sqlite3.Row) -> LectureResourceBinding:
    return LectureResourceBinding(**dict(row))


def _row_to_resource_block(row: sqlite3.Row) -> ResourceBlock:
    return ResourceBlock(**dict(row))


def _row_to_resource_visual(row: sqlite3.Row) -> ResourceVisual:
    return ResourceVisual(**dict(row))


def _row_to_resource_visual_analysis(row: sqlite3.Row) -> ResourceVisualAnalysis:
    return ResourceVisualAnalysis(**dict(row))


def _row_to_transcript_segment(row: sqlite3.Row) -> TranscriptSegment:
    return TranscriptSegment(**dict(row))


def _row_to_model_run(row: sqlite3.Row) -> ModelRun:
    return ModelRun(**dict(row))


def _row_to_cost_usage(row: sqlite3.Row) -> CostUsage:
    return CostUsage(**dict(row))




def _row_to_claim_extraction_run(row: sqlite3.Row) -> ClaimExtractionRun:
    return ClaimExtractionRun(**dict(row))


def _row_to_atomic_claim(row: sqlite3.Row) -> AtomicClaim:
    return AtomicClaim(**dict(row))


def _row_to_claim_evidence_span(row: sqlite3.Row) -> ClaimEvidenceSpan:
    return ClaimEvidenceSpan(**dict(row))


def _row_to_claim_ambiguity_dependency(row: sqlite3.Row) -> ClaimAmbiguityDependency:
    return ClaimAmbiguityDependency(**dict(row))


def _row_to_claim_relation(row: sqlite3.Row) -> ClaimRelation:
    return ClaimRelation(**dict(row))


def _row_to_concept_grouping_run(row: sqlite3.Row) -> ConceptGroupingRun:
    return ConceptGroupingRun(**dict(row))


def _row_to_concept_group(row: sqlite3.Row) -> ConceptGroup:
    return ConceptGroup(**dict(row))


def _row_to_concept_group_membership(row: sqlite3.Row) -> ConceptGroupMembership:
    return ConceptGroupMembership(**dict(row))


def _row_to_note_generation_run(row: sqlite3.Row) -> NoteGenerationRun:
    return NoteGenerationRun(**dict(row))


def _row_to_note_concept_section(row: sqlite3.Row) -> NoteConceptSection:
    return NoteConceptSection(**dict(row))


def _row_to_note_summary_unit(row: sqlite3.Row) -> NoteSummaryUnit:
    return NoteSummaryUnit(**dict(row))


def _row_to_note_summary_unit_claim(row: sqlite3.Row) -> NoteSummaryUnitClaim:
    return NoteSummaryUnitClaim(**dict(row))


def _row_to_note_claim_coverage(row: sqlite3.Row) -> NoteClaimCoverage:
    return NoteClaimCoverage(**dict(row))


def _row_to_note_ai_enrichment(row: sqlite3.Row) -> NoteAIEnrichment:
    return NoteAIEnrichment(**dict(row))


def _row_to_verification_run(row: sqlite3.Row) -> VerificationRun:
    return VerificationRun(**dict(row))


def _row_to_verification_result(row: sqlite3.Row) -> VerificationResult:
    return VerificationResult(**dict(row))


def _row_to_verification_evidence(row: sqlite3.Row) -> VerificationEvidence:
    return VerificationEvidence(**dict(row))


def _row_to_publication_gate(row: sqlite3.Row) -> PublicationGate:
    return PublicationGate(**dict(row))


def _row_to_publication_gate_blocker(row: sqlite3.Row) -> PublicationGateBlocker:
    return PublicationGateBlocker(**dict(row))


def _row_to_verification_resolution_run(row: sqlite3.Row) -> VerificationResolutionRun:
    return VerificationResolutionRun(**dict(row))


def _row_to_verification_resolution(row: sqlite3.Row) -> VerificationResolution:
    return VerificationResolution(**dict(row))


def _row_to_verification_resolution_override(row: sqlite3.Row) -> VerificationResolutionOverride:
    return VerificationResolutionOverride(**dict(row))


def _row_to_note_publication_run(row: sqlite3.Row) -> NotePublicationRun:
    return NotePublicationRun(**dict(row))


def _row_to_published_note(row: sqlite3.Row) -> PublishedNote:
    return PublishedNote(**dict(row))

def _row_to_lexicon_build(row: sqlite3.Row) -> CourseLexiconBuild:
    return CourseLexiconBuild(**dict(row))


def _row_to_lexicon_term(row: sqlite3.Row) -> CourseLexiconTerm:
    return CourseLexiconTerm(**dict(row))


def _row_to_lexicon_alias(row: sqlite3.Row) -> CourseLexiconAlias:
    return CourseLexiconAlias(**dict(row))


def _row_to_lexicon_evidence(row: sqlite3.Row) -> CourseLexiconEvidence:
    return CourseLexiconEvidence(**dict(row))


def _row_to_transcript_ambiguity(row: sqlite3.Row) -> TranscriptAmbiguity:
    return TranscriptAmbiguity(**dict(row))


def _row_to_ambiguity_candidate(row: sqlite3.Row) -> AmbiguityCandidate:
    return AmbiguityCandidate(**dict(row))


def _row_to_ambiguity_evidence(row: sqlite3.Row) -> AmbiguityEvidence:
    return AmbiguityEvidence(**dict(row))


def _row_to_ambiguity_resolution(row: sqlite3.Row) -> AmbiguityResolution:
    return AmbiguityResolution(**dict(row))


def _row_to_golden_transcript_version(row: sqlite3.Row) -> GoldenTranscriptVersion:
    return GoldenTranscriptVersion(**dict(row))


def _row_to_golden_transcript_resolution_link(row: sqlite3.Row) -> GoldenTranscriptResolutionLink:
    return GoldenTranscriptResolutionLink(**dict(row))


def _row_to_benchmark_sample(row: sqlite3.Row) -> BenchmarkSample:
    return BenchmarkSample(**dict(row))


def _row_to_gold_reference_version(row: sqlite3.Row) -> GoldReferenceVersion:
    return GoldReferenceVersion(**dict(row))


def _row_to_benchmark_evaluation_run(row: sqlite3.Row) -> BenchmarkEvaluationRun:
    return BenchmarkEvaluationRun(**dict(row))


class LectureVaultRepository:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)

    def ensure_course(self, course: CourseConfig) -> Course:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM courses WHERE course_code = ? AND term = ?",
                (course.code, course.term),
            ).fetchone()

            if row is None:
                course_pk = new_pk("course")
                conn.execute(
                    """
                    INSERT INTO courses(
                        course_pk, course_code, slug, name_ko, name_en,
                        professor_id, term, lectures_per_week,
                        default_duration_min, total_weeks, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        course_pk,
                        course.code,
                        course.slug,
                        course.name_ko,
                        course.name_en,
                        course.professor_id,
                        course.term,
                        course.lectures_per_week,
                        course.default_duration_min,
                        course.total_weeks,
                        now,
                        now,
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM courses WHERE course_pk = ?", (course_pk,)
                ).fetchone()
            else:
                conn.execute(
                    """
                    UPDATE courses
                    SET slug = ?, name_ko = ?, name_en = ?, professor_id = ?,
                        lectures_per_week = ?, default_duration_min = ?,
                        total_weeks = ?, updated_at = ?
                    WHERE course_pk = ?
                    """,
                    (
                        course.slug,
                        course.name_ko,
                        course.name_en,
                        course.professor_id,
                        course.lectures_per_week,
                        course.default_duration_min,
                        course.total_weeks,
                        now,
                        row["course_pk"],
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM courses WHERE course_pk = ?", (row["course_pk"],)
                ).fetchone()

        assert row is not None
        return _row_to_course(row)

    def get_course(self, course_code: str, term: str) -> Course | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM courses WHERE course_code = ? AND term = ?",
                (course_code.upper(), term),
            ).fetchone()
            return _row_to_course(row) if row else None
        finally:
            conn.close()

    def list_courses(self) -> list[Course]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM courses ORDER BY term, course_code"
            ).fetchall()
            return [_row_to_course(row) for row in rows]
        finally:
            conn.close()

    def create_lecture(
        self,
        *,
        course_code: str,
        term: str,
        lecture_sequence: int,
        lecture_date: date,
        create_pipeline_job: bool = True,
    ) -> tuple[Lecture, Job | None]:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            course = conn.execute(
                "SELECT * FROM courses WHERE course_code = ? AND term = ?",
                (course_code.upper(), term),
            ).fetchone()
            if course is None:
                raise KeyError(f"Course not found: {course_code}/{term}")

            lecture_id = make_lecture_id(
                course_code=course["course_code"],
                term=course["term"],
                lecture_date=lecture_date,
                sequence=lecture_sequence,
            )
            lecture_pk = new_pk("lecture")
            conn.execute(
                """
                INSERT INTO lectures(
                    lecture_pk, lecture_id, course_pk, lecture_sequence,
                    lecture_date, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lecture_pk,
                    lecture_id,
                    course["course_pk"],
                    lecture_sequence,
                    lecture_date.isoformat(),
                    JobState.CREATED.value,
                    now,
                    now,
                ),
            )

            job: Job | None = None
            if create_pipeline_job:
                job_pk = new_pk("job")
                conn.execute(
                    """
                    INSERT INTO jobs(
                        job_pk, lecture_pk, job_type, state,
                        attempt_count, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 0, ?, ?)
                    """,
                    (
                        job_pk,
                        lecture_pk,
                        JobType.LECTURE_PIPELINE.value,
                        JobState.CREATED.value,
                        now,
                        now,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO job_events(event_pk, job_pk, from_state, to_state, reason, created_at)
                    VALUES (?, ?, NULL, ?, ?, ?)
                    """,
                    (new_pk("event"), job_pk, JobState.CREATED.value, "job_created", now),
                )
                job_row = conn.execute(
                    "SELECT * FROM jobs WHERE job_pk = ?", (job_pk,)
                ).fetchone()
                assert job_row is not None
                job = _row_to_job(job_row)

            lecture_row = conn.execute(
                "SELECT * FROM lectures WHERE lecture_pk = ?", (lecture_pk,)
            ).fetchone()
            assert lecture_row is not None
            lecture = _row_to_lecture(lecture_row)

        return lecture, job

    def next_lecture_sequence(self, course_code: str, term: str) -> int:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                """
                SELECT COALESCE(MAX(l.lecture_sequence), 0) AS max_sequence
                FROM lectures l
                JOIN courses c ON c.course_pk = l.course_pk
                WHERE c.course_code = ? AND c.term = ?
                """,
                (course_code.upper(), term),
            ).fetchone()
            return int(row["max_sequence"] or 0) + 1
        finally:
            conn.close()

    def get_lecture(self, lecture_id: str) -> Lecture | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM lectures WHERE lecture_id = ?", (lecture_id,)
            ).fetchone()
            return _row_to_lecture(row) if row else None
        finally:
            conn.close()

    def list_lectures(self, *, newest_first: bool = False) -> list[Lecture]:
        conn = open_connection(self.db_path)
        try:
            direction = "DESC" if newest_first else "ASC"
            rows = conn.execute(
                f"SELECT * FROM lectures ORDER BY lecture_date {direction}, lecture_sequence {direction}, lecture_id {direction}"
            ).fetchall()
            return [_row_to_lecture(row) for row in rows]
        finally:
            conn.close()

    def get_job(self, job_pk: str) -> Job | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM jobs WHERE job_pk = ?", (job_pk,)
            ).fetchone()
            return _row_to_job(row) if row else None
        finally:
            conn.close()

    def get_pipeline_job_for_lecture(self, lecture_pk: str) -> Job | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                """
                SELECT * FROM jobs
                WHERE lecture_pk = ? AND job_type = ?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (lecture_pk, JobType.LECTURE_PIPELINE.value),
            ).fetchone()
            return _row_to_job(row) if row else None
        finally:
            conn.close()

    def transition_job(
        self,
        job_pk: str,
        target: JobState,
        *,
        reason: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> Job:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_pk = ?", (job_pk,)).fetchone()
            if row is None:
                raise KeyError(f"Job not found: {job_pk}")

            current = JobState(row["state"])
            validate_transition(current, target)

            started_at = row["started_at"] or (now if target != JobState.CREATED else None)
            completed_at = now if target == JobState.ARCHIVED or target in FAILURE_STATES else None

            conn.execute(
                """
                UPDATE jobs
                SET state = ?, started_at = ?, completed_at = ?,
                    last_error_code = ?, last_error_message = ?, updated_at = ?
                WHERE job_pk = ?
                """,
                (
                    target.value,
                    started_at,
                    completed_at,
                    error_code,
                    error_message,
                    now,
                    job_pk,
                ),
            )
            conn.execute(
                """
                INSERT INTO job_events(event_pk, job_pk, from_state, to_state, reason, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (new_pk("event"), job_pk, current.value, target.value, reason, now),
            )

            if row["lecture_pk"]:
                conn.execute(
                    "UPDATE lectures SET status = ?, updated_at = ? WHERE lecture_pk = ?",
                    (target.value, now, row["lecture_pk"]),
                )

            updated = conn.execute("SELECT * FROM jobs WHERE job_pk = ?", (job_pk,)).fetchone()
            assert updated is not None
            return _row_to_job(updated)

    def retry_job(self, job_pk: str, resume_state: JobState, *, reason: str) -> Job:
        """Resume a failed/blocked job at an explicit safe checkpoint.

        Retry is deliberately not treated as an ordinary transition. The caller must
        choose the checkpoint based on persisted artifacts and input hashes.
        """
        if resume_state in FAILURE_STATES or resume_state in BLOCKED_STATES:
            raise ValueError("resume_state must be an active pipeline state")
        if resume_state == JobState.ARCHIVED:
            raise ValueError("Cannot retry directly into ARCHIVED")

        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_pk = ?", (job_pk,)).fetchone()
            if row is None:
                raise KeyError(f"Job not found: {job_pk}")

            current = JobState(row["state"])
            if current not in FAILURE_STATES and current not in BLOCKED_STATES:
                raise ValueError(f"Job is not retryable from state {current}")

            conn.execute(
                """
                UPDATE jobs
                SET state = ?, attempt_count = attempt_count + 1,
                    completed_at = NULL, last_error_code = NULL,
                    last_error_message = NULL, updated_at = ?
                WHERE job_pk = ?
                """,
                (resume_state.value, now, job_pk),
            )
            conn.execute(
                """
                INSERT INTO job_events(event_pk, job_pk, from_state, to_state, reason, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (new_pk("event"), job_pk, current.value, resume_state.value, reason, now),
            )
            if row["lecture_pk"]:
                conn.execute(
                    "UPDATE lectures SET status = ?, updated_at = ? WHERE lecture_pk = ?",
                    (resume_state.value, now, row["lecture_pk"]),
                )

            updated = conn.execute("SELECT * FROM jobs WHERE job_pk = ?", (job_pk,)).fetchone()
            assert updated is not None
            return _row_to_job(updated)

    def get_latest_artifact(
        self,
        *,
        lecture_pk: str | None,
        artifact_type: str,
    ) -> Artifact | None:
        conn = open_connection(self.db_path)
        try:
            if lecture_pk is None:
                row = conn.execute(
                    """
                    SELECT * FROM artifacts
                    WHERE lecture_pk IS NULL AND artifact_type = ?
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (artifact_type,),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT * FROM artifacts
                    WHERE lecture_pk = ? AND artifact_type = ?
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (lecture_pk, artifact_type),
                ).fetchone()
            return _row_to_artifact(row) if row else None
        finally:
            conn.close()

    def get_artifact_by_path(
        self,
        *,
        lecture_pk: str | None,
        artifact_type: str,
        file_path: str | Path,
    ) -> Artifact | None:
        absolute_path = str(Path(file_path).resolve())
        conn = open_connection(self.db_path)
        try:
            if lecture_pk is None:
                row = conn.execute(
                    """
                    SELECT * FROM artifacts
                    WHERE lecture_pk IS NULL AND artifact_type = ? AND file_path = ?
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (artifact_type, absolute_path),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT * FROM artifacts
                    WHERE lecture_pk = ? AND artifact_type = ? AND file_path = ?
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (lecture_pk, artifact_type, absolute_path),
                ).fetchone()
            return _row_to_artifact(row) if row else None
        finally:
            conn.close()

    def create_artifact(
        self,
        *,
        lecture_pk: str | None,
        artifact_type: str,
        file_path: str | Path,
        schema_version: str | None = None,
        sha256: str | None = None,
        producer: str | None = None,
        producer_version: str | None = None,
    ) -> Artifact:
        now = utc_now_iso()
        artifact_pk = new_pk("artifact")
        absolute_path = str(Path(file_path).resolve())
        with transaction(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO artifacts(
                    artifact_pk, lecture_pk, artifact_type, file_path,
                    schema_version, sha256, producer, producer_version, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    artifact_pk,
                    lecture_pk,
                    artifact_type,
                    absolute_path,
                    schema_version,
                    sha256,
                    producer,
                    producer_version,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM artifacts WHERE artifact_pk = ?", (artifact_pk,)
            ).fetchone()
            assert row is not None
            return _row_to_artifact(row)



    def set_lecture_started(self, lecture_pk: str) -> Lecture:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute("SELECT * FROM lectures WHERE lecture_pk = ?", (lecture_pk,)).fetchone()
            if row is None:
                raise KeyError(f"Lecture not found: {lecture_pk}")
            started_at = row["started_at"] or now
            conn.execute(
                "UPDATE lectures SET started_at = ?, updated_at = ? WHERE lecture_pk = ?",
                (started_at, now, lecture_pk),
            )
            updated = conn.execute("SELECT * FROM lectures WHERE lecture_pk = ?", (lecture_pk,)).fetchone()
            assert updated is not None
            return _row_to_lecture(updated)

    def set_lecture_ended(self, lecture_pk: str) -> Lecture:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute("SELECT * FROM lectures WHERE lecture_pk = ?", (lecture_pk,)).fetchone()
            if row is None:
                raise KeyError(f"Lecture not found: {lecture_pk}")
            conn.execute(
                "UPDATE lectures SET ended_at = ?, updated_at = ? WHERE lecture_pk = ?",
                (now, now, lecture_pk),
            )
            updated = conn.execute("SELECT * FROM lectures WHERE lecture_pk = ?", (lecture_pk,)).fetchone()
            assert updated is not None
            return _row_to_lecture(updated)

    def get_recording_for_lecture(self, lecture_pk: str) -> Recording | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM recordings WHERE lecture_pk = ? ORDER BY created_at DESC LIMIT 1",
                (lecture_pk,),
            ).fetchone()
            return _row_to_recording(row) if row else None
        finally:
            conn.close()

    def get_lecture_by_pk(self, lecture_pk: str) -> Lecture | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM lectures WHERE lecture_pk = ?", (lecture_pk,)
            ).fetchone()
            return _row_to_lecture(row) if row else None
        finally:
            conn.close()

    def get_recording_source_for_lecture(self, lecture_pk: str) -> RecordingSource | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM recording_sources WHERE lecture_pk = ?",
                (lecture_pk,),
            ).fetchone()
            return _row_to_recording_source(row) if row else None
        finally:
            conn.close()

    def find_recording_source_by_hash(self, source_sha256: str) -> RecordingSource | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM recording_sources WHERE source_sha256 = ?",
                (source_sha256.lower(),),
            ).fetchone()
            return _row_to_recording_source(row) if row else None
        finally:
            conn.close()

    def register_recording_source(
        self,
        *,
        recording_pk: str,
        lecture_pk: str,
        source_type: str,
        original_path: str | Path,
        preserved_path: str | Path,
        original_name: str,
        original_format: str,
        original_file_size: int,
        source_sha256: str,
    ) -> RecordingSource:
        now = utc_now_iso()
        source_pk = new_pk("source")
        with transaction(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO recording_sources(
                    source_pk, recording_pk, lecture_pk, source_type,
                    original_path, preserved_path, original_name, original_format,
                    original_file_size, source_sha256, imported_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    source_pk,
                    recording_pk,
                    lecture_pk,
                    source_type,
                    str(Path(original_path).resolve()),
                    str(Path(preserved_path).resolve()),
                    original_name,
                    original_format.lower(),
                    int(original_file_size),
                    source_sha256.lower(),
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM recording_sources WHERE source_pk = ?",
                (source_pk,),
            ).fetchone()
            assert row is not None
            return _row_to_recording_source(row)

    def delete_lecture_if_unrecorded(self, lecture_pk: str) -> bool:
        """Delete a newly-created lecture only when no finalized recording exists."""
        with transaction(self.db_path) as conn:
            count = conn.execute(
                "SELECT COUNT(*) AS n FROM recordings WHERE lecture_pk = ?",
                (lecture_pk,),
            ).fetchone()
            if count is None or int(count["n"]) != 0:
                return False
            cursor = conn.execute(
                "DELETE FROM lectures WHERE lecture_pk = ?",
                (lecture_pk,),
            )
            return cursor.rowcount > 0

    def delete_lecture(self, lecture_pk: str) -> bool:
        """Delete a lecture and cascade-owned runtime rows.

        This is intended for services that created a lecture in the same operation and
        must roll that operation back before it becomes user-visible.
        """
        with transaction(self.db_path) as conn:
            cursor = conn.execute(
                "DELETE FROM lectures WHERE lecture_pk = ?",
                (lecture_pk,),
            )
            return cursor.rowcount > 0

    def update_recording_quality_status(
        self,
        *,
        lecture_pk: str,
        quality_status: str,
    ) -> Recording:
        with transaction(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM recordings WHERE lecture_pk = ? ORDER BY created_at DESC LIMIT 1",
                (lecture_pk,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Recording not found for lecture: {lecture_pk}")
            conn.execute(
                "UPDATE recordings SET quality_status = ? WHERE recording_pk = ?",
                (quality_status, row["recording_pk"]),
            )
            updated = conn.execute(
                "SELECT * FROM recordings WHERE recording_pk = ?",
                (row["recording_pk"],),
            ).fetchone()
            assert updated is not None
            return _row_to_recording(updated)

    def register_finalized_recording(
        self,
        *,
        lecture_pk: str,
        master_audio_path: str | Path,
        format: str,
        duration_sec: float,
        sample_rate: int,
        channels: int,
        file_size: int,
        sha256: str,
        quality_status: str,
    ) -> tuple[Recording, Artifact]:
        now = utc_now_iso()
        absolute_path = str(Path(master_audio_path).resolve())
        recording_pk = new_pk("recording")
        artifact_pk = new_pk("artifact")
        with transaction(self.db_path) as conn:
            lecture = conn.execute(
                "SELECT lecture_pk FROM lectures WHERE lecture_pk = ?", (lecture_pk,)
            ).fetchone()
            if lecture is None:
                raise KeyError(f"Lecture not found: {lecture_pk}")
            existing = conn.execute(
                "SELECT recording_pk FROM recordings WHERE lecture_pk = ?", (lecture_pk,)
            ).fetchone()
            if existing is not None:
                raise ValueError(f"Lecture already has a finalized recording: {lecture_pk}")

            conn.execute(
                """
                INSERT INTO recordings(
                    recording_pk, lecture_pk, master_audio_path, format,
                    duration_sec, sample_rate, channels, file_size, sha256,
                    quality_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    recording_pk,
                    lecture_pk,
                    absolute_path,
                    format,
                    duration_sec,
                    sample_rate,
                    channels,
                    file_size,
                    sha256,
                    quality_status,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO artifacts(
                    artifact_pk, lecture_pk, artifact_type, file_path,
                    schema_version, sha256, producer, producer_version, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    artifact_pk,
                    lecture_pk,
                    "MASTER_AUDIO",
                    absolute_path,
                    "1.0",
                    sha256,
                    "lecturevault.recorder.audio_engine",
                    "stage1-v1",
                    now,
                ),
            )
            recording_row = conn.execute(
                "SELECT * FROM recordings WHERE recording_pk = ?", (recording_pk,)
            ).fetchone()
            artifact_row = conn.execute(
                "SELECT * FROM artifacts WHERE artifact_pk = ?", (artifact_pk,)
            ).fetchone()
            assert recording_row is not None and artifact_row is not None
            return _row_to_recording(recording_row), _row_to_artifact(artifact_row)

    def create_marker(
        self,
        *,
        lecture_pk: str,
        timestamp_sec: float,
        marker_type: str,
        note: str | None = None,
    ) -> Marker:
        if timestamp_sec < 0:
            raise ValueError("timestamp_sec must be >= 0")
        normalized = marker_type.strip().upper()
        if normalized not in {"IMPORTANT", "UNCLEAR", "EXAM"}:
            raise ValueError(f"Unsupported marker type: {marker_type}")
        now = utc_now_iso()
        marker_pk = new_pk("marker")
        with transaction(self.db_path) as conn:
            lecture = conn.execute(
                "SELECT lecture_pk FROM lectures WHERE lecture_pk = ?", (lecture_pk,)
            ).fetchone()
            if lecture is None:
                raise KeyError(f"Lecture not found: {lecture_pk}")
            conn.execute(
                """
                INSERT INTO markers(
                    marker_pk, lecture_pk, timestamp_sec, marker_type, note, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (marker_pk, lecture_pk, float(timestamp_sec), normalized, note, now),
            )
            row = conn.execute(
                "SELECT * FROM markers WHERE marker_pk = ?", (marker_pk,)
            ).fetchone()
            assert row is not None
            return _row_to_marker(row)

    def list_markers(self, lecture_pk: str) -> list[Marker]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM markers WHERE lecture_pk = ? ORDER BY timestamp_sec, created_at",
                (lecture_pk,),
            ).fetchall()
            return [_row_to_marker(row) for row in rows]
        finally:
            conn.close()


    def list_job_events(self, job_pk: str) -> list[dict[str, str | None]]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT from_state, to_state, reason, created_at
                FROM job_events WHERE job_pk = ?
                ORDER BY created_at, rowid
                """,
                (job_pk,),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()


    def replace_transcript_segments(
        self,
        *,
        lecture_pk: str,
        transcript_level: str,
        segments: list[dict],
    ) -> list[TranscriptSegment]:
        """Persist transcript segments. RAW is write-once and immutable.

        Stage 7 depends on stable RAW segment identities for character-span and
        provenance references. An exact repeat write is treated as idempotent
        and returns the existing rows; any content-changing RAW rewrite is
        rejected. Non-RAW levels keep the historical replace behavior.
        """
        now = utc_now_iso()
        level = transcript_level.strip().upper()

        normalized = [
            {
                "segment_id": str(item["segment_id"]),
                "start_sec": float(item["start_sec"]),
                "end_sec": float(item["end_sec"]),
                "text": str(item["text"]),
                "language": item.get("language"),
            }
            for item in segments
        ]
        for item in normalized:
            if item["start_sec"] < 0 or item["end_sec"] < item["start_sec"]:
                raise ValueError("Transcript segment timestamps are invalid.")

        with transaction(self.db_path) as conn:
            existing_rows = conn.execute(
                """
                SELECT * FROM transcript_segments
                WHERE lecture_pk = ? AND transcript_level = ?
                ORDER BY start_sec, segment_id
                """,
                (lecture_pk, level),
            ).fetchall()

            if level == "RAW" and existing_rows:
                existing_payload = [
                    {
                        "segment_id": row["segment_id"],
                        "start_sec": float(row["start_sec"]),
                        "end_sec": float(row["end_sec"]),
                        "text": row["text"],
                        "language": row["language"],
                    }
                    for row in existing_rows
                ]
                normalized_sorted = sorted(
                    normalized, key=lambda item: (item["start_sec"], item["segment_id"])
                )
                if existing_payload != normalized_sorted:
                    raise ValueError(
                        "RAW transcript is immutable once written; create a resolved overlay instead."
                    )
                return [_row_to_transcript_segment(row) for row in existing_rows]

            if level != "RAW":
                conn.execute(
                    "DELETE FROM transcript_segments WHERE lecture_pk = ? AND transcript_level = ?",
                    (lecture_pk, level),
                )

            result: list[TranscriptSegment] = []
            for item in normalized:
                segment_pk = new_pk("segment")
                conn.execute(
                    """
                    INSERT INTO transcript_segments(
                        segment_pk, lecture_pk, transcript_level, segment_id,
                        start_sec, end_sec, text, language, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        segment_pk, lecture_pk, level, item["segment_id"],
                        item["start_sec"], item["end_sec"], item["text"],
                        item["language"], now,
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM transcript_segments WHERE segment_pk = ?",
                    (segment_pk,),
                ).fetchone()
                assert row is not None
                result.append(_row_to_transcript_segment(row))
            return result

    def list_transcript_segments(
        self,
        *,
        lecture_pk: str,
        transcript_level: str,
    ) -> list[TranscriptSegment]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT * FROM transcript_segments
                WHERE lecture_pk = ? AND transcript_level = ?
                ORDER BY start_sec, segment_id
                """,
                (lecture_pk, transcript_level.strip().upper()),
            ).fetchall()
            return [_row_to_transcript_segment(row) for row in rows]
        finally:
            conn.close()

    def create_model_run(
        self,
        *,
        lecture_pk: str | None,
        stage: str,
        provider: str,
        model: str,
        prompt_version: str | None,
        input_hash: str | None,
        output_hash: str | None,
        latency_ms: int | None,
        status: str,
    ) -> ModelRun:
        now = utc_now_iso()
        model_run_pk = new_pk("modelrun")
        with transaction(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO model_runs(
                    model_run_pk, lecture_pk, stage, provider, model, prompt_version,
                    input_hash, output_hash, latency_ms, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    model_run_pk, lecture_pk, stage, provider, model, prompt_version,
                    input_hash, output_hash, latency_ms, status, now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM model_runs WHERE model_run_pk = ?",
                (model_run_pk,),
            ).fetchone()
            assert row is not None
            return _row_to_model_run(row)

    def create_cost_usage(
        self,
        *,
        lecture_pk: str | None,
        model_run_pk: str | None,
        provider: str,
        model: str,
        audio_minutes: float | None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        estimated_cost: float = 0.0,
        currency: str = "USD",
        pricing_version: str | None = None,
    ) -> CostUsage:
        now = utc_now_iso()
        cost_pk = new_pk("cost")
        with transaction(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO cost_usage(
                    cost_pk, lecture_pk, model_run_pk, provider, model, audio_minutes,
                    input_tokens, output_tokens, estimated_cost, currency,
                    pricing_version, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cost_pk, lecture_pk, model_run_pk, provider, model, audio_minutes,
                    input_tokens, output_tokens, float(estimated_cost), currency,
                    pricing_version, now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM cost_usage WHERE cost_pk = ?",
                (cost_pk,),
            ).fetchone()
            assert row is not None
            return _row_to_cost_usage(row)

    def get_course_by_pk(self, course_pk: str) -> Course | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM courses WHERE course_pk = ?",
                (course_pk,),
            ).fetchone()
            return _row_to_course(row) if row else None
        finally:
            conn.close()


    def ensure_resource(
        self,
        *,
        course_pk: str,
        resource_type: str,
        file_path_or_url: str,
        file_name: str | None,
        mime_type: str | None,
        sha256: str | None,
        parse_status: str = "DISCOVERED",
    ) -> Resource:
        now = utc_now_iso()
        normalized = str(file_path_or_url)
        with transaction(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM resources WHERE course_pk = ? AND file_path_or_url = ? ORDER BY created_at LIMIT 1",
                (course_pk, normalized),
            ).fetchone()
            if row is None:
                resource_pk = new_pk("resource")
                conn.execute(
                    """
                    INSERT INTO resources(
                        resource_pk, course_pk, resource_type, file_path_or_url, file_name,
                        mime_type, sha256, parse_status, indexed_at, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
                    """,
                    (resource_pk, course_pk, resource_type, normalized, file_name, mime_type, sha256, parse_status, now),
                )
                row = conn.execute("SELECT * FROM resources WHERE resource_pk = ?", (resource_pk,)).fetchone()
            else:
                conn.execute(
                    """
                    UPDATE resources
                    SET resource_type = ?, file_name = ?, mime_type = ?, sha256 = ?, parse_status = ?
                    WHERE resource_pk = ?
                    """,
                    (resource_type, file_name, mime_type, sha256, parse_status, row["resource_pk"]),
                )
                row = conn.execute("SELECT * FROM resources WHERE resource_pk = ?", (row["resource_pk"],)).fetchone()
            assert row is not None
            return _row_to_resource(row)

    def update_resource_status(
        self,
        resource_pk: str,
        *,
        sha256: str | None,
        parse_status: str,
        indexed_at: str | None = None,
    ) -> Resource:
        with transaction(self.db_path) as conn:
            row = conn.execute("SELECT * FROM resources WHERE resource_pk = ?", (resource_pk,)).fetchone()
            if row is None:
                raise KeyError(f"Resource not found: {resource_pk}")
            conn.execute(
                "UPDATE resources SET sha256 = ?, parse_status = ?, indexed_at = ? WHERE resource_pk = ?",
                (sha256, parse_status, indexed_at, resource_pk),
            )
            updated = conn.execute("SELECT * FROM resources WHERE resource_pk = ?", (resource_pk,)).fetchone()
            assert updated is not None
            return _row_to_resource(updated)

    def get_resource(self, resource_pk: str) -> Resource | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute("SELECT * FROM resources WHERE resource_pk = ?", (resource_pk,)).fetchone()
            return _row_to_resource(row) if row else None
        finally:
            conn.close()

    def list_resources_for_course(self, course_pk: str) -> list[Resource]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM resources WHERE course_pk = ? ORDER BY resource_type, file_name, created_at",
                (course_pk,),
            ).fetchall()
            return [_row_to_resource(row) for row in rows]
        finally:
            conn.close()

    def get_resource_by_path(self, *, course_pk: str, file_path_or_url: str) -> Resource | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                """
                SELECT * FROM resources
                WHERE course_pk = ? AND file_path_or_url = ?
                ORDER BY created_at LIMIT 1
                """,
                (course_pk, str(file_path_or_url)),
            ).fetchone()
            return _row_to_resource(row) if row else None
        finally:
            conn.close()

    def get_resource_version_by_hash(
        self, resource_pk: str, sha256: str, *, parser_version: str | None = None
    ) -> ResourceVersion | None:
        conn = open_connection(self.db_path)
        try:
            if parser_version is None:
                row = conn.execute(
                    "SELECT * FROM resource_versions WHERE resource_pk = ? AND sha256 = ? ORDER BY created_at DESC LIMIT 1",
                    (resource_pk, sha256.lower()),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM resource_versions WHERE resource_pk = ? AND sha256 = ? AND parser_version = ? ORDER BY created_at DESC LIMIT 1",
                    (resource_pk, sha256.lower(), parser_version),
                ).fetchone()
            return _row_to_resource_version(row) if row else None
        finally:
            conn.close()

    def get_latest_resource_version(self, resource_pk: str) -> ResourceVersion | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM resource_versions WHERE resource_pk = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (resource_pk,),
            ).fetchone()
            return _row_to_resource_version(row) if row else None
        finally:
            conn.close()

    def get_resource_version(self, version_pk: str) -> ResourceVersion | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM resource_versions WHERE version_pk = ?",
                (version_pk,),
            ).fetchone()
            return _row_to_resource_version(row) if row else None
        finally:
            conn.close()

    def list_bound_resource_versions_for_course(self, course_pk: str) -> list[ResourceVersion]:
        """Read distinct pinned PRIMARY versions, including non-latest versions."""
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT DISTINCT rv.* FROM resource_versions rv
                JOIN lecture_resource_bindings b ON b.version_pk = rv.version_pk
                    AND b.resource_pk = rv.resource_pk
                JOIN lectures l ON l.lecture_pk = b.lecture_pk
                JOIN resources r ON r.resource_pk = rv.resource_pk
                WHERE l.course_pk = ? AND r.course_pk = ? AND b.role = 'PRIMARY'
                ORDER BY rv.resource_pk, rv.version_pk
                """, (course_pk, course_pk),
            ).fetchall()
            return [_row_to_resource_version(row) for row in rows]
        finally:
            conn.close()

    def find_resource_version_by_sha_for_course(
        self,
        *,
        course_pk: str,
        sha256: str,
    ) -> tuple[Resource, ResourceVersion] | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                """
                SELECT r.resource_pk AS r_resource_pk, r.course_pk AS r_course_pk,
                       r.resource_type AS r_resource_type, r.file_path_or_url AS r_file_path_or_url,
                       r.file_name AS r_file_name, r.mime_type AS r_mime_type,
                       r.sha256 AS r_sha256, r.parse_status AS r_parse_status,
                       r.indexed_at AS r_indexed_at, r.created_at AS r_created_at,
                       rv.*
                FROM resource_versions rv
                JOIN resources r ON r.resource_pk = rv.resource_pk
                WHERE r.course_pk = ? AND rv.sha256 = ?
                  AND rv.parse_status IN ('PARSED', 'PARSED_WITH_WARNING')
                ORDER BY rv.created_at DESC
                LIMIT 1
                """,
                (course_pk, sha256.lower()),
            ).fetchone()
            if row is None:
                return None
            resource = Resource(
                resource_pk=row["r_resource_pk"],
                course_pk=row["r_course_pk"],
                resource_type=row["r_resource_type"],
                file_path_or_url=row["r_file_path_or_url"],
                file_name=row["r_file_name"],
                mime_type=row["r_mime_type"],
                sha256=row["r_sha256"],
                parse_status=row["r_parse_status"],
                indexed_at=row["r_indexed_at"],
                created_at=row["r_created_at"],
            )
            version = ResourceVersion(
                version_pk=row["version_pk"],
                resource_pk=row["resource_pk"],
                sha256=row["sha256"],
                preserved_path=row["preserved_path"],
                file_size=row["file_size"],
                parser_name=row["parser_name"],
                parser_version=row["parser_version"],
                parse_status=row["parse_status"],
                parsed_artifact_path=row["parsed_artifact_path"],
                warning_count=row["warning_count"],
                created_at=row["created_at"],
                indexed_at=row["indexed_at"],
            )
            return resource, version
        finally:
            conn.close()

    def upsert_lecture_resource_binding(
        self,
        *,
        lecture_pk: str,
        resource_pk: str,
        version_pk: str,
        role: str = "PRIMARY",
        selected_by: str = "USER",
    ) -> LectureResourceBinding:
        now = utc_now_iso()
        role_u = role.strip().upper()
        selected_u = selected_by.strip().upper()
        if role_u not in {"PRIMARY"}:
            raise ValueError(f"Unsupported resource binding role: {role}")
        with transaction(self.db_path) as conn:
            lecture = conn.execute(
                "SELECT course_pk FROM lectures WHERE lecture_pk = ?", (lecture_pk,)
            ).fetchone()
            if lecture is None:
                raise KeyError(f"Lecture not found: {lecture_pk}")
            resource = conn.execute(
                "SELECT course_pk FROM resources WHERE resource_pk = ?", (resource_pk,)
            ).fetchone()
            if resource is None:
                raise KeyError(f"Resource not found: {resource_pk}")
            if lecture["course_pk"] != resource["course_pk"]:
                raise ValueError("Lecture and resource must belong to the same course.")
            version = conn.execute(
                "SELECT resource_pk FROM resource_versions WHERE version_pk = ?", (version_pk,)
            ).fetchone()
            if version is None or version["resource_pk"] != resource_pk:
                raise ValueError("Resource version does not belong to the selected resource.")
            row = conn.execute(
                "SELECT * FROM lecture_resource_bindings WHERE lecture_pk = ? AND resource_pk = ?",
                (lecture_pk, resource_pk),
            ).fetchone()
            if row is None:
                binding_pk = new_pk("binding")
                conn.execute(
                    """
                    INSERT INTO lecture_resource_bindings(
                        binding_pk, lecture_pk, resource_pk, version_pk,
                        role, selected_by, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (binding_pk, lecture_pk, resource_pk, version_pk, role_u, selected_u, now, now),
                )
            else:
                binding_pk = row["binding_pk"]
                conn.execute(
                    """
                    UPDATE lecture_resource_bindings
                    SET version_pk = ?, role = ?, selected_by = ?, updated_at = ?
                    WHERE binding_pk = ?
                    """,
                    (version_pk, role_u, selected_u, now, binding_pk),
                )
            updated = conn.execute(
                "SELECT * FROM lecture_resource_bindings WHERE binding_pk = ?",
                (binding_pk,),
            ).fetchone()
            assert updated is not None
            return _row_to_lecture_resource_binding(updated)

    def list_lecture_resource_bindings(self, lecture_pk: str) -> list[LectureResourceBinding]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT * FROM lecture_resource_bindings
                WHERE lecture_pk = ?
                ORDER BY created_at, binding_pk
                """,
                (lecture_pk,),
            ).fetchall()
            return [_row_to_lecture_resource_binding(row) for row in rows]
        finally:
            conn.close()

    def delete_lecture_resource_binding(self, *, lecture_pk: str, resource_pk: str) -> bool:
        with transaction(self.db_path) as conn:
            cur = conn.execute(
                "DELETE FROM lecture_resource_bindings WHERE lecture_pk = ? AND resource_pk = ?",
                (lecture_pk, resource_pk),
            )
            return cur.rowcount > 0

    def create_resource_version(
        self,
        *,
        resource_pk: str,
        sha256: str,
        preserved_path: str | Path | None,
        file_size: int | None,
        parser_name: str,
        parser_version: str,
        parse_status: str,
        parsed_artifact_path: str | Path | None,
        warning_count: int,
        indexed_at: str | None,
    ) -> ResourceVersion:
        now = utc_now_iso()
        preserved = str(Path(preserved_path).resolve()) if preserved_path else None
        parsed_path = str(Path(parsed_artifact_path).resolve()) if parsed_artifact_path else None
        with transaction(self.db_path) as conn:
            existing = conn.execute(
                "SELECT version_pk FROM resource_versions WHERE resource_pk = ? AND sha256 = ? AND parser_version = ?",
                (resource_pk, sha256.lower(), parser_version),
            ).fetchone()
            if existing is None:
                version_pk = new_pk("resourcever")
                conn.execute(
                    """
                    INSERT INTO resource_versions(
                        version_pk, resource_pk, sha256, preserved_path, file_size, parser_name,
                        parser_version, parse_status, parsed_artifact_path, warning_count, created_at, indexed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        version_pk, resource_pk, sha256.lower(), preserved, file_size, parser_name,
                        parser_version, parse_status, parsed_path, int(warning_count), now, indexed_at,
                    ),
                )
            else:
                version_pk = existing["version_pk"]
                conn.execute(
                    """
                    UPDATE resource_versions
                    SET preserved_path = ?, file_size = ?, parser_name = ?, parse_status = ?,
                        parsed_artifact_path = ?, warning_count = ?, indexed_at = ?
                    WHERE version_pk = ?
                    """,
                    (preserved, file_size, parser_name, parse_status, parsed_path, int(warning_count), indexed_at, version_pk),
                )
            row = conn.execute("SELECT * FROM resource_versions WHERE version_pk = ?", (version_pk,)).fetchone()
            assert row is not None
            return _row_to_resource_version(row)

    def replace_resource_blocks(
        self,
        *,
        version_pk: str,
        resource_pk: str,
        blocks: list[dict],
    ) -> list[ResourceBlock]:
        import json

        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            conn.execute("DELETE FROM resource_blocks WHERE version_pk = ?", (version_pk,))
            result: list[ResourceBlock] = []
            for block in blocks:
                block_pk = new_pk("rblock")
                conn.execute(
                    """
                    INSERT INTO resource_blocks(
                        block_pk, version_pk, resource_pk, block_id, ordinal, block_type,
                        locator_json, text, metadata_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        block_pk, version_pk, resource_pk, str(block["block_id"]), int(block["ordinal"]),
                        str(block["block_type"]), json.dumps(block.get("locator") or {}, ensure_ascii=False, sort_keys=True, default=str),
                        str(block["text"]), json.dumps(block.get("metadata") or {}, ensure_ascii=False, sort_keys=True, default=str), now,
                    ),
                )
                row = conn.execute("SELECT * FROM resource_blocks WHERE block_pk = ?", (block_pk,)).fetchone()
                assert row is not None
                result.append(_row_to_resource_block(row))
            return result

    def get_resource_block(self, block_pk: str) -> ResourceBlock | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM resource_blocks WHERE block_pk = ?",
                (block_pk,),
            ).fetchone()
            return _row_to_resource_block(row) if row else None
        finally:
            conn.close()

    def list_resource_blocks(
        self,
        *,
        resource_pk: str | None = None,
        version_pk: str | None = None,
    ) -> list[ResourceBlock]:
        if not resource_pk and not version_pk:
            raise ValueError("resource_pk or version_pk is required")
        conn = open_connection(self.db_path)
        try:
            if version_pk:
                rows = conn.execute(
                    "SELECT * FROM resource_blocks WHERE version_pk = ? ORDER BY ordinal",
                    (version_pk,),
                ).fetchall()
            else:
                latest = conn.execute(
                    "SELECT version_pk FROM resource_versions WHERE resource_pk = ? ORDER BY created_at DESC LIMIT 1",
                    (resource_pk,),
                ).fetchone()
                if latest is None:
                    return []
                rows = conn.execute(
                    "SELECT * FROM resource_blocks WHERE version_pk = ? ORDER BY ordinal",
                    (latest["version_pk"],),
                ).fetchall()
            return [_row_to_resource_block(row) for row in rows]
        finally:
            conn.close()


    def replace_resource_visuals(
        self,
        *,
        version_pk: str,
        resource_pk: str,
        visuals: list[dict],
    ) -> list[ResourceVisual]:
        import json

        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            conn.execute("DELETE FROM resource_visuals WHERE version_pk = ?", (version_pk,))
            result: list[ResourceVisual] = []
            for item in visuals:
                visual_pk = new_pk("rvisual")
                conn.execute(
                    """
                    INSERT INTO resource_visuals(
                        visual_pk, version_pk, resource_pk, visual_id, ordinal, locator_json,
                        image_path, image_sha256, width_px, height_px, importance,
                        features_json, renderer, render_status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        visual_pk, version_pk, resource_pk, str(item["visual_id"]), int(item["ordinal"]),
                        json.dumps(item.get("locator") or {}, ensure_ascii=False, sort_keys=True, default=str),
                        str(Path(item["image_path"]).resolve()), str(item["image_sha256"]),
                        int(item["width_px"]), int(item["height_px"]), str(item["importance"]),
                        json.dumps(item.get("features") or {}, ensure_ascii=False, sort_keys=True, default=str),
                        str(item["renderer"]), str(item.get("render_status", "RENDERED")), now,
                    ),
                )
                row = conn.execute("SELECT * FROM resource_visuals WHERE visual_pk = ?", (visual_pk,)).fetchone()
                assert row is not None
                result.append(_row_to_resource_visual(row))
            return result

    def list_resource_visuals(
        self,
        *,
        resource_pk: str | None = None,
        version_pk: str | None = None,
    ) -> list[ResourceVisual]:
        if not resource_pk and not version_pk:
            raise ValueError("resource_pk or version_pk is required")
        conn = open_connection(self.db_path)
        try:
            if version_pk:
                rows = conn.execute(
                    "SELECT * FROM resource_visuals WHERE version_pk = ? ORDER BY ordinal",
                    (version_pk,),
                ).fetchall()
            else:
                latest = conn.execute(
                    "SELECT version_pk FROM resource_versions WHERE resource_pk = ? ORDER BY created_at DESC LIMIT 1",
                    (resource_pk,),
                ).fetchone()
                if latest is None:
                    return []
                rows = conn.execute(
                    "SELECT * FROM resource_visuals WHERE version_pk = ? ORDER BY ordinal",
                    (latest["version_pk"],),
                ).fetchall()
            return [_row_to_resource_visual(row) for row in rows]
        finally:
            conn.close()

    def get_resource_visual(self, visual_pk: str) -> ResourceVisual | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM resource_visuals WHERE visual_pk = ?",
                (visual_pk,),
            ).fetchone()
            return _row_to_resource_visual(row) if row else None
        finally:
            conn.close()

    def get_resource_visual_analysis(
        self,
        *,
        visual_pk: str,
        provider: str,
        model: str,
        prompt_version: str,
        input_hash: str,
    ) -> ResourceVisualAnalysis | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                """
                SELECT * FROM resource_visual_analyses
                WHERE visual_pk = ? AND provider = ? AND model = ?
                  AND prompt_version = ? AND input_hash = ?
                ORDER BY created_at DESC LIMIT 1
                """,
                (visual_pk, provider, model, prompt_version, input_hash),
            ).fetchone()
            return _row_to_resource_visual_analysis(row) if row else None
        finally:
            conn.close()

    def create_resource_visual_analysis(
        self,
        *,
        visual_pk: str,
        provider: str,
        model: str,
        prompt_version: str,
        input_hash: str,
        output_json: str,
        output_path: str | Path,
        input_tokens: int | None,
        output_tokens: int | None,
        estimated_cost: float,
        status: str = "COMPLETED",
    ) -> ResourceVisualAnalysis:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            existing = conn.execute(
                """
                SELECT analysis_pk FROM resource_visual_analyses
                WHERE visual_pk = ? AND provider = ? AND model = ?
                  AND prompt_version = ? AND input_hash = ?
                """,
                (visual_pk, provider, model, prompt_version, input_hash),
            ).fetchone()
            if existing is None:
                analysis_pk = new_pk("vanalysis")
                conn.execute(
                    """
                    INSERT INTO resource_visual_analyses(
                        analysis_pk, visual_pk, provider, model, prompt_version, input_hash,
                        output_json, output_path, input_tokens, output_tokens, estimated_cost, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        analysis_pk, visual_pk, provider, model, prompt_version, input_hash,
                        output_json, str(Path(output_path).resolve()), input_tokens, output_tokens, float(estimated_cost), status, now,
                    ),
                )
            else:
                analysis_pk = existing["analysis_pk"]
                conn.execute(
                    """
                    UPDATE resource_visual_analyses
                    SET output_json = ?, output_path = ?, input_tokens = ?, output_tokens = ?,
                        estimated_cost = ?, status = ?
                    WHERE analysis_pk = ?
                    """,
                    (output_json, str(Path(output_path).resolve()), input_tokens, output_tokens, float(estimated_cost), status, analysis_pk),
                )
            row = conn.execute(
                "SELECT * FROM resource_visual_analyses WHERE analysis_pk = ?",
                (analysis_pk,),
            ).fetchone()
            assert row is not None
            return _row_to_resource_visual_analysis(row)

    def list_resource_visual_analyses(self, visual_pk: str) -> list[ResourceVisualAnalysis]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM resource_visual_analyses WHERE visual_pk = ? ORDER BY created_at",
                (visual_pk,),
            ).fetchall()
            return [_row_to_resource_visual_analysis(row) for row in rows]
        finally:
            conn.close()

    def get_course_lexicon_build(
        self,
        *,
        course_pk: str,
        input_hash: str,
        extractor_version: str,
    ) -> CourseLexiconBuild | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                """
                SELECT * FROM course_lexicon_builds
                WHERE course_pk = ? AND input_hash = ? AND extractor_version = ?
                ORDER BY created_at DESC, rowid DESC LIMIT 1
                """,
                (course_pk, input_hash, extractor_version),
            ).fetchone()
            return _row_to_lexicon_build(row) if row else None
        finally:
            conn.close()

    def get_latest_course_lexicon_build(self, course_pk: str) -> CourseLexiconBuild | None:
        from lecturevault.lexicon.cache_head import active_build_key

        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                """
                SELECT * FROM course_lexicon_builds
                WHERE course_pk = ?
                ORDER BY created_at DESC, rowid DESC LIMIT 1
                """,
                (course_pk,),
            ).fetchone()
            if row is not None:
                active_pk = active_build_key(row["artifact_path"], course_pk)
                if active_pk:
                    active_row = conn.execute(
                        "SELECT * FROM course_lexicon_builds WHERE course_pk = ? AND build_pk = ?",
                        (course_pk, active_pk),
                    ).fetchone()
                    if active_row is None:
                        raise RuntimeError("Active lexicon head references an unavailable build")
                    row = active_row
            return _row_to_lexicon_build(row) if row else None
        finally:
            conn.close()

    def upsert_course_lexicon_build(
        self,
        *,
        course_pk: str,
        input_hash: str,
        extractor_version: str,
        artifact_path: str | Path,
        term_count: int,
        alias_count: int,
        evidence_count: int,
        visual_analysis_count: int,
    ) -> CourseLexiconBuild:
        now = utc_now_iso()
        artifact = str(Path(artifact_path).resolve())
        with transaction(self.db_path) as conn:
            existing = conn.execute(
                """
                SELECT build_pk FROM course_lexicon_builds
                WHERE course_pk = ? AND input_hash = ? AND extractor_version = ?
                """,
                (course_pk, input_hash, extractor_version),
            ).fetchone()
            if existing is None:
                build_pk = new_pk("lexbuild")
                conn.execute(
                    """
                    INSERT INTO course_lexicon_builds(
                        build_pk, course_pk, input_hash, extractor_version, artifact_path,
                        term_count, alias_count, evidence_count, visual_analysis_count, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        build_pk, course_pk, input_hash, extractor_version, artifact,
                        int(term_count), int(alias_count), int(evidence_count),
                        int(visual_analysis_count), now,
                    ),
                )
            else:
                build_pk = existing["build_pk"]
                conn.execute(
                    """
                    UPDATE course_lexicon_builds
                    SET artifact_path = ?, term_count = ?, alias_count = ?, evidence_count = ?,
                        visual_analysis_count = ?
                    WHERE build_pk = ?
                    """,
                    (
                        artifact, int(term_count), int(alias_count), int(evidence_count),
                        int(visual_analysis_count), build_pk,
                    ),
                )
            row = conn.execute(
                "SELECT * FROM course_lexicon_builds WHERE build_pk = ?", (build_pk,)
            ).fetchone()
            assert row is not None
            return _row_to_lexicon_build(row)

    def replace_course_lexicon_terms(
        self,
        *,
        build_pk: str,
        course_pk: str,
        terms: list[dict],
    ) -> list[CourseLexiconTerm]:
        import json

        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            conn.execute("DELETE FROM course_lexicon_terms WHERE build_pk = ?", (build_pk,))
            result: list[CourseLexiconTerm] = []
            for item in terms:
                term_pk = new_pk("lexterm")
                conn.execute(
                    """
                    INSERT INTO course_lexicon_terms(
                        term_pk, build_pk, course_pk, canonical_term, normalized_term, term_type,
                        score, occurrence_count, resource_count, visual_support_count, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        term_pk, build_pk, course_pk, str(item["canonical_term"]),
                        str(item["normalized_term"]), str(item["term_type"]), float(item["score"]),
                        int(item["occurrence_count"]), int(item["resource_count"]),
                        int(item["visual_support_count"]), str(item.get("status", "ACTIVE")), now,
                    ),
                )
                for alias in item.get("aliases") or []:
                    normalized_alias = str(alias.get("normalized_alias") or "").strip()
                    if not normalized_alias:
                        continue
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO course_lexicon_aliases(
                            alias_pk, term_pk, alias, normalized_alias, created_at
                        ) VALUES (?, ?, ?, ?, ?)
                        """,
                        (new_pk("lexalias"), term_pk, str(alias["alias"]), normalized_alias, now),
                    )
                for evidence in item.get("evidence") or []:
                    conn.execute(
                        """
                        INSERT INTO course_lexicon_evidence(
                            evidence_pk, term_pk, source_type, resource_pk, version_pk, block_pk,
                            visual_pk, analysis_pk, resource_type, resource_name, locator_json,
                            matched_text, weight, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            new_pk("lexev"), term_pk, str(evidence["source_type"]),
                            evidence.get("resource_pk"), evidence.get("version_pk"), evidence.get("block_pk"),
                            evidence.get("visual_pk"), evidence.get("analysis_pk"),
                            evidence.get("resource_type"), evidence.get("resource_name"),
                            json.dumps(evidence.get("locator") or {}, ensure_ascii=False, sort_keys=True, default=str),
                            str(evidence["matched_text"]), float(evidence.get("weight", 1.0)), now,
                        ),
                    )
                row = conn.execute(
                    "SELECT * FROM course_lexicon_terms WHERE term_pk = ?", (term_pk,)
                ).fetchone()
                assert row is not None
                result.append(_row_to_lexicon_term(row))
            return result

    def list_course_lexicon_terms(
        self,
        *,
        course_pk: str,
        build_pk: str | None = None,
        min_score: float = 0.0,
        limit: int | None = None,
    ) -> list[CourseLexiconTerm]:
        if build_pk is None:
            build = self.get_latest_course_lexicon_build(course_pk)
            if build is None:
                return []
            build_pk = build.build_pk
        sql = """
            SELECT * FROM course_lexicon_terms
            WHERE course_pk = ? AND build_pk = ? AND score >= ? AND status = 'ACTIVE'
            ORDER BY score DESC, resource_count DESC, occurrence_count DESC, canonical_term
        """
        params: list[object] = [course_pk, build_pk, float(min_score)]
        if limit is not None:
            sql += " LIMIT ?"
            params.append(max(0, int(limit)))
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(sql, tuple(params)).fetchall()
            return [_row_to_lexicon_term(row) for row in rows]
        finally:
            conn.close()

    def get_course_lexicon_term(self, term_pk: str) -> CourseLexiconTerm | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM course_lexicon_terms WHERE term_pk = ?", (term_pk,)
            ).fetchone()
            return _row_to_lexicon_term(row) if row else None
        finally:
            conn.close()

    def list_course_lexicon_aliases(self, term_pk: str) -> list[CourseLexiconAlias]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM course_lexicon_aliases WHERE term_pk = ? ORDER BY alias",
                (term_pk,),
            ).fetchall()
            return [_row_to_lexicon_alias(row) for row in rows]
        finally:
            conn.close()

    def list_course_lexicon_evidence(self, term_pk: str) -> list[CourseLexiconEvidence]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT * FROM course_lexicon_evidence
                WHERE term_pk = ?
                ORDER BY weight DESC, resource_name, created_at
                """,
                (term_pk,),
            ).fetchall()
            return [_row_to_lexicon_evidence(row) for row in rows]
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Stage 7.1: immutable transcript ambiguity / resolution foundation
    # ------------------------------------------------------------------

    def create_transcript_ambiguity(
        self,
        *,
        lecture_pk: str,
        segment_pk: str,
        raw_start_char: int,
        raw_end_char: int,
        raw_text: str,
        ambiguity_type: str,
        detection_method: str,
        detector_version: str,
        detection_score: float | None = None,
        start_sec: float | None = None,
        end_sec: float | None = None,
    ) -> TranscriptAmbiguity:
        start = int(raw_start_char)
        end = int(raw_end_char)
        kind = ambiguity_type.strip().upper()
        method = detection_method.strip().upper()
        detector = detector_version.strip()
        raw = str(raw_text)
        if kind not in {"TECHNICAL_TERM", "ACRONYM"}:
            raise ValueError(f"Unsupported Stage 7 ambiguity type: {ambiguity_type}")
        if not method:
            raise ValueError("detection_method is required")
        if not detector:
            raise ValueError("detector_version is required")
        if detection_score is not None and not 0 <= float(detection_score) <= 1:
            raise ValueError("detection_score must be between 0 and 1")
        if start < 0 or end <= start:
            raise ValueError("Ambiguity character span is invalid")

        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            segment = conn.execute(
                "SELECT * FROM transcript_segments WHERE segment_pk = ?",
                (segment_pk,),
            ).fetchone()
            if segment is None:
                raise KeyError(f"Transcript segment not found: {segment_pk}")
            if segment["lecture_pk"] != lecture_pk:
                raise ValueError("Transcript segment does not belong to the selected lecture")
            if segment["transcript_level"] != "RAW":
                raise ValueError("Stage 7 ambiguities must reference immutable RAW transcript segments")
            segment_text = str(segment["text"])
            if end > len(segment_text):
                raise ValueError("Ambiguity character span exceeds the RAW segment length")
            if segment_text[start:end] != raw:
                raise ValueError("raw_text must exactly match the referenced RAW transcript span")
            if start_sec is not None:
                if float(start_sec) < float(segment["start_sec"]) - 1e-6:
                    raise ValueError("Ambiguity start_sec precedes the RAW segment")
            if end_sec is not None:
                if float(end_sec) > float(segment["end_sec"]) + 1e-6:
                    raise ValueError("Ambiguity end_sec exceeds the RAW segment")
            if start_sec is not None and end_sec is not None and float(end_sec) < float(start_sec):
                raise ValueError("Ambiguity timestamps are invalid")

            existing = conn.execute(
                """
                SELECT * FROM transcript_ambiguities
                WHERE segment_pk = ? AND raw_start_char = ? AND raw_end_char = ?
                  AND detector_version = ?
                """,
                (segment_pk, start, end, detector),
            ).fetchone()
            if existing is not None:
                if (
                    existing["raw_text"] != raw
                    or existing["ambiguity_type"] != kind
                    or existing["detection_method"] != method
                ):
                    raise ValueError("Existing ambiguity identity conflicts with the requested payload")
                return _row_to_transcript_ambiguity(existing)

            ambiguity_pk = new_pk("ambiguity")
            conn.execute(
                """
                INSERT INTO transcript_ambiguities(
                    ambiguity_pk, lecture_pk, segment_pk, raw_start_char, raw_end_char,
                    start_sec, end_sec, raw_text, ambiguity_type, detection_method,
                    detection_score, status, detector_version, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'DETECTED', ?, ?)
                """,
                (
                    ambiguity_pk,
                    lecture_pk,
                    segment_pk,
                    start,
                    end,
                    float(start_sec) if start_sec is not None else None,
                    float(end_sec) if end_sec is not None else None,
                    raw,
                    kind,
                    method,
                    float(detection_score) if detection_score is not None else None,
                    detector,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM transcript_ambiguities WHERE ambiguity_pk = ?",
                (ambiguity_pk,),
            ).fetchone()
            assert row is not None
            return _row_to_transcript_ambiguity(row)

    def get_transcript_ambiguity(self, ambiguity_pk: str) -> TranscriptAmbiguity | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM transcript_ambiguities WHERE ambiguity_pk = ?",
                (ambiguity_pk,),
            ).fetchone()
            return _row_to_transcript_ambiguity(row) if row else None
        finally:
            conn.close()

    def list_transcript_ambiguities(self, lecture_pk: str) -> list[TranscriptAmbiguity]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT a.* FROM transcript_ambiguities a
                JOIN transcript_segments s ON s.segment_pk = a.segment_pk
                WHERE a.lecture_pk = ?
                ORDER BY s.start_sec, a.raw_start_char, a.created_at, a.ambiguity_pk
                """,
                (lecture_pk,),
            ).fetchall()
            return [_row_to_transcript_ambiguity(row) for row in rows]
        finally:
            conn.close()

    def create_ambiguity_candidate(
        self,
        *,
        ambiguity_pk: str,
        candidate_text: str,
        candidate_source: str,
        generator_version: str,
        rank: int,
        term_pk: str | None = None,
        alias_pk: str | None = None,
        lexical_score: float | None = None,
        context_score: float | None = None,
        semantic_score: float | None = None,
        final_score: float | None = None,
        eligible_for_auto_resolution: bool = False,
    ) -> AmbiguityCandidate:
        text = candidate_text.strip()
        source = candidate_source.strip().upper()
        generator = generator_version.strip()
        if not text:
            raise ValueError("candidate_text is required")
        if source not in {
            "LECTURE_LEXICON", "PRIMARY_RESOURCE", "VALIDATED_ALIAS", "LLM_UNVERIFIED"
        }:
            raise ValueError(f"Unsupported candidate source: {candidate_source}")
        if not generator:
            raise ValueError("generator_version is required")
        if int(rank) <= 0:
            raise ValueError("rank must be > 0")
        scores = {
            "lexical_score": lexical_score,
            "context_score": context_score,
            "semantic_score": semantic_score,
            "final_score": final_score,
        }
        for name, value in scores.items():
            if value is not None and not 0 <= float(value) <= 1:
                raise ValueError(f"{name} must be between 0 and 1")
        auto_eligible = bool(eligible_for_auto_resolution)
        if source == "LLM_UNVERIFIED" and auto_eligible:
            raise ValueError("LLM_UNVERIFIED candidates can never be eligible for AUTO_RESOLVED")
        if source == "LECTURE_LEXICON" and term_pk is None:
            raise ValueError("LECTURE_LEXICON candidates require term_pk provenance")
        if source == "VALIDATED_ALIAS" and alias_pk is None:
            raise ValueError("VALIDATED_ALIAS candidates require alias_pk provenance")

        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            ambiguity = conn.execute(
                "SELECT * FROM transcript_ambiguities WHERE ambiguity_pk = ?",
                (ambiguity_pk,),
            ).fetchone()
            if ambiguity is None:
                raise KeyError(f"Ambiguity not found: {ambiguity_pk}")

            lecture = conn.execute(
                "SELECT course_pk FROM lectures WHERE lecture_pk = ?",
                (ambiguity["lecture_pk"],),
            ).fetchone()
            assert lecture is not None

            if term_pk is not None:
                term = conn.execute(
                    "SELECT * FROM course_lexicon_terms WHERE term_pk = ?",
                    (term_pk,),
                ).fetchone()
                if term is None:
                    raise KeyError(f"Lexicon term not found: {term_pk}")
                if term["course_pk"] != lecture["course_pk"]:
                    raise ValueError("Candidate lexicon term belongs to a different course")
            if alias_pk is not None:
                alias = conn.execute(
                    "SELECT * FROM course_lexicon_aliases WHERE alias_pk = ?",
                    (alias_pk,),
                ).fetchone()
                if alias is None:
                    raise KeyError(f"Lexicon alias not found: {alias_pk}")
                if term_pk is not None and alias["term_pk"] != term_pk:
                    raise ValueError("Alias does not belong to candidate term_pk")
                if source == "VALIDATED_ALIAS" and alias["alias"] != text:
                    raise ValueError("VALIDATED_ALIAS candidate_text must exactly match the stored alias")

            existing = conn.execute(
                """
                SELECT * FROM ambiguity_candidates
                WHERE ambiguity_pk = ? AND candidate_text = ? AND candidate_source = ?
                  AND generator_version = ?
                """,
                (ambiguity_pk, text, source, generator),
            ).fetchone()
            if existing is not None:
                return _row_to_ambiguity_candidate(existing)

            candidate_pk = new_pk("candidate")
            conn.execute(
                """
                INSERT INTO ambiguity_candidates(
                    candidate_pk, ambiguity_pk, candidate_text, term_pk, alias_pk,
                    candidate_source, generator_version, lexical_score, context_score, semantic_score,
                    final_score, rank, eligible_for_auto_resolution, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    candidate_pk,
                    ambiguity_pk,
                    text,
                    term_pk,
                    alias_pk,
                    source,
                    generator,
                    float(lexical_score) if lexical_score is not None else None,
                    float(context_score) if context_score is not None else None,
                    float(semantic_score) if semantic_score is not None else None,
                    float(final_score) if final_score is not None else None,
                    int(rank),
                    int(auto_eligible),
                    now,
                ),
            )
            conn.execute(
                "UPDATE transcript_ambiguities SET status = 'CANDIDATES_READY' WHERE ambiguity_pk = ?",
                (ambiguity_pk,),
            )
            row = conn.execute(
                "SELECT * FROM ambiguity_candidates WHERE candidate_pk = ?",
                (candidate_pk,),
            ).fetchone()
            assert row is not None
            return _row_to_ambiguity_candidate(row)

    def list_ambiguity_candidates(self, ambiguity_pk: str) -> list[AmbiguityCandidate]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT * FROM ambiguity_candidates
                WHERE ambiguity_pk = ?
                ORDER BY rank, final_score DESC, candidate_pk
                """,
                (ambiguity_pk,),
            ).fetchall()
            return [_row_to_ambiguity_candidate(row) for row in rows]
        finally:
            conn.close()

    def create_ambiguity_evidence(
        self,
        *,
        candidate_pk: str,
        evidence_type: str,
        excerpt: str,
        strength: float = 1.0,
        resource_pk: str | None = None,
        version_pk: str | None = None,
        block_pk: str | None = None,
        transcript_segment_pk: str | None = None,
        marker_pk: str | None = None,
    ) -> AmbiguityEvidence:
        kind = evidence_type.strip().upper()
        allowed = {
            "TRANSCRIPT_CONTEXT", "PRIMARY_RESOURCE", "COURSE_LEXICON",
            "VALIDATED_ALIAS", "UNCLEAR_MARKER", "COURSE_CONTEXT",
        }
        if kind not in allowed:
            raise ValueError(f"Unsupported ambiguity evidence type: {evidence_type}")
        if not 0 <= float(strength) <= 1:
            raise ValueError("strength must be between 0 and 1")
        if kind == "TRANSCRIPT_CONTEXT" and transcript_segment_pk is None:
            raise ValueError("TRANSCRIPT_CONTEXT evidence requires transcript_segment_pk")
        if kind == "UNCLEAR_MARKER" and marker_pk is None:
            raise ValueError("UNCLEAR_MARKER evidence requires marker_pk")
        if kind == "PRIMARY_RESOURCE" and not (resource_pk and version_pk and block_pk):
            raise ValueError("PRIMARY_RESOURCE evidence requires resource/version/block provenance")

        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            candidate = conn.execute(
                """
                SELECT c.*, a.lecture_pk
                FROM ambiguity_candidates c
                JOIN transcript_ambiguities a ON a.ambiguity_pk = c.ambiguity_pk
                WHERE c.candidate_pk = ?
                """,
                (candidate_pk,),
            ).fetchone()
            if candidate is None:
                raise KeyError(f"Ambiguity candidate not found: {candidate_pk}")

            if resource_pk is not None:
                resource = conn.execute(
                    "SELECT resource_pk FROM resources WHERE resource_pk = ?",
                    (resource_pk,),
                ).fetchone()
                if resource is None:
                    raise KeyError(f"Resource not found: {resource_pk}")
            if version_pk is not None:
                version = conn.execute(
                    "SELECT resource_pk FROM resource_versions WHERE version_pk = ?",
                    (version_pk,),
                ).fetchone()
                if version is None:
                    raise KeyError(f"Resource version not found: {version_pk}")
                if resource_pk is not None and version["resource_pk"] != resource_pk:
                    raise ValueError("Evidence version does not belong to resource_pk")
            if block_pk is not None:
                block = conn.execute(
                    "SELECT resource_pk, version_pk FROM resource_blocks WHERE block_pk = ?",
                    (block_pk,),
                ).fetchone()
                if block is None:
                    raise KeyError(f"Resource block not found: {block_pk}")
                if resource_pk is not None and block["resource_pk"] != resource_pk:
                    raise ValueError("Evidence block does not belong to resource_pk")
                if version_pk is not None and block["version_pk"] != version_pk:
                    raise ValueError("Evidence block does not belong to version_pk")
            if transcript_segment_pk is not None:
                segment = conn.execute(
                    "SELECT lecture_pk FROM transcript_segments WHERE segment_pk = ?",
                    (transcript_segment_pk,),
                ).fetchone()
                if segment is None:
                    raise KeyError(f"Transcript segment not found: {transcript_segment_pk}")
                if segment["lecture_pk"] != candidate["lecture_pk"]:
                    raise ValueError("Transcript evidence belongs to a different lecture")
            if marker_pk is not None:
                marker = conn.execute(
                    "SELECT lecture_pk, marker_type FROM markers WHERE marker_pk = ?",
                    (marker_pk,),
                ).fetchone()
                if marker is None:
                    raise KeyError(f"Marker not found: {marker_pk}")
                if marker["lecture_pk"] != candidate["lecture_pk"]:
                    raise ValueError("Marker evidence belongs to a different lecture")
                if kind == "UNCLEAR_MARKER" and marker["marker_type"] != "UNCLEAR":
                    raise ValueError("UNCLEAR_MARKER evidence must reference an UNCLEAR marker")

            evidence_pk = new_pk("ambev")
            conn.execute(
                """
                INSERT INTO ambiguity_evidence(
                    evidence_pk, candidate_pk, evidence_type, resource_pk, version_pk,
                    block_pk, transcript_segment_pk, marker_pk, excerpt, strength, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    evidence_pk, candidate_pk, kind, resource_pk, version_pk, block_pk,
                    transcript_segment_pk, marker_pk, str(excerpt), float(strength), now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM ambiguity_evidence WHERE evidence_pk = ?",
                (evidence_pk,),
            ).fetchone()
            assert row is not None
            return _row_to_ambiguity_evidence(row)

    def list_ambiguity_evidence(self, candidate_pk: str) -> list[AmbiguityEvidence]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT * FROM ambiguity_evidence
                WHERE candidate_pk = ?
                ORDER BY strength DESC, created_at, evidence_pk
                """,
                (candidate_pk,),
            ).fetchall()
            return [_row_to_ambiguity_evidence(row) for row in rows]
        finally:
            conn.close()

    def create_ambiguity_resolution(
        self,
        *,
        ambiguity_pk: str,
        resolution_status: str,
        resolution_method: str,
        resolver_version: str,
        selected_candidate_pk: str | None = None,
        resolved_text: str | None = None,
        confidence: float | None = None,
        auto_resolution_eligible: bool = False,
        reason: str | None = None,
    ) -> AmbiguityResolution:
        status = resolution_status.strip().upper()
        method = resolution_method.strip().upper()
        allowed_status = {
            "AUTO_RESOLVED", "REVIEW_REQUIRED", "UNRESOLVED",
            "MANUALLY_ACCEPTED", "MANUALLY_REJECTED",
        }
        if status not in allowed_status:
            raise ValueError(f"Unsupported resolution status: {resolution_status}")
        if method not in {"DETERMINISTIC", "LLM", "HUMAN"}:
            raise ValueError(f"Unsupported resolution method: {resolution_method}")
        if not resolver_version.strip():
            raise ValueError("resolver_version is required")
        if confidence is not None and not 0 <= float(confidence) <= 1:
            raise ValueError("confidence must be between 0 and 1")
        if status in {"MANUALLY_ACCEPTED", "MANUALLY_REJECTED"} and method != "HUMAN":
            raise ValueError("Manual resolution statuses require resolution_method=HUMAN")
        if status == "AUTO_RESOLVED" and method == "HUMAN":
            raise ValueError("AUTO_RESOLVED cannot use resolution_method=HUMAN")
        if status in {"REVIEW_REQUIRED", "UNRESOLVED", "MANUALLY_REJECTED"} and resolved_text is not None:
            raise ValueError(f"{status} must preserve RAW text and cannot carry resolved_text")
        if status in {"AUTO_RESOLVED", "MANUALLY_ACCEPTED"} and not (resolved_text or "").strip():
            raise ValueError(f"{status} requires resolved_text")

        now = utc_now_iso()
        reviewed_at = now if method == "HUMAN" else None
        with transaction(self.db_path) as conn:
            ambiguity = conn.execute(
                "SELECT * FROM transcript_ambiguities WHERE ambiguity_pk = ?",
                (ambiguity_pk,),
            ).fetchone()
            if ambiguity is None:
                raise KeyError(f"Ambiguity not found: {ambiguity_pk}")

            candidate = None
            if selected_candidate_pk is not None:
                candidate = conn.execute(
                    "SELECT * FROM ambiguity_candidates WHERE candidate_pk = ?",
                    (selected_candidate_pk,),
                ).fetchone()
                if candidate is None:
                    raise KeyError(f"Ambiguity candidate not found: {selected_candidate_pk}")
                if candidate["ambiguity_pk"] != ambiguity_pk:
                    raise ValueError("Selected candidate belongs to a different ambiguity")

            auto_eligible = bool(auto_resolution_eligible)
            if status == "AUTO_RESOLVED":
                if candidate is None:
                    raise ValueError("AUTO_RESOLVED requires a selected candidate")
                if candidate["candidate_source"] == "LLM_UNVERIFIED":
                    raise ValueError("LLM_UNVERIFIED candidates can never be AUTO_RESOLVED")
                if not bool(candidate["eligible_for_auto_resolution"]):
                    raise ValueError("Selected candidate is not eligible for AUTO_RESOLVED")
                if not auto_eligible:
                    raise ValueError("AUTO_RESOLVED requires the resolver auto-resolution gate to pass")
                if str(resolved_text) != candidate["candidate_text"]:
                    raise ValueError("AUTO_RESOLVED text must exactly equal the verified candidate_text")
            elif auto_eligible:
                raise ValueError("auto_resolution_eligible may only be true for AUTO_RESOLVED")

            resolution_pk = new_pk("resolution")
            conn.execute(
                """
                INSERT INTO ambiguity_resolutions(
                    resolution_pk, ambiguity_pk, selected_candidate_pk, resolved_text,
                    resolution_status, resolution_method, resolver_version, confidence,
                    auto_resolution_eligible, reason, created_at, reviewed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    resolution_pk, ambiguity_pk, selected_candidate_pk,
                    resolved_text.strip() if resolved_text is not None else None,
                    status, method, resolver_version.strip(),
                    float(confidence) if confidence is not None else None,
                    int(auto_eligible), reason, now, reviewed_at,
                ),
            )
            conn.execute(
                "UPDATE transcript_ambiguities SET status = ? WHERE ambiguity_pk = ?",
                (status, ambiguity_pk),
            )
            row = conn.execute(
                "SELECT * FROM ambiguity_resolutions WHERE resolution_pk = ?",
                (resolution_pk,),
            ).fetchone()
            assert row is not None
            return _row_to_ambiguity_resolution(row)

    def list_ambiguity_resolutions(self, ambiguity_pk: str) -> list[AmbiguityResolution]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT * FROM ambiguity_resolutions
                WHERE ambiguity_pk = ?
                ORDER BY rowid
                """,
                (ambiguity_pk,),
            ).fetchall()
            return [_row_to_ambiguity_resolution(row) for row in rows]
        finally:
            conn.close()

    def get_current_ambiguity_resolution(self, ambiguity_pk: str) -> AmbiguityResolution | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                """
                SELECT * FROM ambiguity_resolutions
                WHERE ambiguity_pk = ?
                ORDER BY rowid DESC
                LIMIT 1
                """,
                (ambiguity_pk,),
            ).fetchone()
            return _row_to_ambiguity_resolution(row) if row else None
        finally:
            conn.close()

    def create_golden_transcript_version(
        self,
        *,
        lecture_pk: str,
        raw_snapshot_hash: str,
        resolution_snapshot_hash: str,
        artifact_path: str | Path,
        sha256: str,
        producer_version: str,
        resolution_pks: list[str] | tuple[str, ...] = (),
        resolution_output_spans: dict[str, tuple[int, int]] | None = None,
    ) -> GoldenTranscriptVersion:
        raw_hash = raw_snapshot_hash.strip().lower()
        resolution_hash = resolution_snapshot_hash.strip().lower()
        artifact_sha = sha256.strip().lower()
        if not raw_hash or not resolution_hash or not artifact_sha:
            raise ValueError("Golden transcript snapshot hashes are required")
        if not producer_version.strip():
            raise ValueError("producer_version is required")
        absolute_path = str(Path(artifact_path).resolve())
        now = utc_now_iso()

        with transaction(self.db_path) as conn:
            lecture = conn.execute(
                "SELECT lecture_pk FROM lectures WHERE lecture_pk = ?",
                (lecture_pk,),
            ).fetchone()
            if lecture is None:
                raise KeyError(f"Lecture not found: {lecture_pk}")

            existing = conn.execute(
                """
                SELECT * FROM golden_transcript_versions
                WHERE lecture_pk = ? AND raw_snapshot_hash = ? AND resolution_snapshot_hash = ?
                """,
                (lecture_pk, raw_hash, resolution_hash),
            ).fetchone()
            if existing is not None:
                return _row_to_golden_transcript_version(existing)

            valid_resolution_rows: list[sqlite3.Row] = []
            for resolution_pk in resolution_pks:
                resolution = conn.execute(
                    """
                    SELECT r.*, a.lecture_pk
                    FROM ambiguity_resolutions r
                    JOIN transcript_ambiguities a ON a.ambiguity_pk = r.ambiguity_pk
                    WHERE r.resolution_pk = ?
                    """,
                    (resolution_pk,),
                ).fetchone()
                if resolution is None:
                    raise KeyError(f"Resolution not found: {resolution_pk}")
                if resolution["lecture_pk"] != lecture_pk:
                    raise ValueError("Golden transcript resolution belongs to a different lecture")
                if resolution["resolution_status"] not in {"AUTO_RESOLVED", "MANUALLY_ACCEPTED"}:
                    raise ValueError(
                        "Golden transcript may link only AUTO_RESOLVED or MANUALLY_ACCEPTED resolutions"
                    )
                valid_resolution_rows.append(resolution)

            row = conn.execute(
                "SELECT COALESCE(MAX(version_number), 0) AS max_version FROM golden_transcript_versions WHERE lecture_pk = ?",
                (lecture_pk,),
            ).fetchone()
            version_number = int(row["max_version"] or 0) + 1
            golden_pk = new_pk("golden")
            conn.execute(
                """
                INSERT INTO golden_transcript_versions(
                    golden_pk, lecture_pk, version_number, source_transcript_level,
                    raw_snapshot_hash, resolution_snapshot_hash, artifact_path, sha256,
                    producer_version, created_at
                ) VALUES (?, ?, ?, 'RAW', ?, ?, ?, ?, ?, ?)
                """,
                (
                    golden_pk, lecture_pk, version_number, raw_hash, resolution_hash,
                    absolute_path, artifact_sha, producer_version.strip(), now,
                ),
            )
            span_map = resolution_output_spans or {}
            unknown_span_pks = set(span_map) - {row["resolution_pk"] for row in valid_resolution_rows}
            if unknown_span_pks:
                raise ValueError(
                    "Golden transcript output spans reference resolutions outside resolution_pks: "
                    + ", ".join(sorted(unknown_span_pks))
                )
            for resolution in valid_resolution_rows:
                span = span_map.get(resolution["resolution_pk"])
                output_start = None
                output_end = None
                if span is not None:
                    output_start, output_end = int(span[0]), int(span[1])
                    if output_start < 0 or output_end < output_start:
                        raise ValueError("Invalid Golden transcript output span")
                conn.execute(
                    """
                    INSERT INTO golden_transcript_resolution_links(
                        link_pk, golden_pk, resolution_pk, output_start_char,
                        output_end_char, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_pk("goldenlink"), golden_pk, resolution["resolution_pk"],
                        output_start, output_end, now,
                    ),
                )
            created = conn.execute(
                "SELECT * FROM golden_transcript_versions WHERE golden_pk = ?",
                (golden_pk,),
            ).fetchone()
            assert created is not None
            return _row_to_golden_transcript_version(created)

    def get_golden_transcript_version(self, golden_pk: str) -> GoldenTranscriptVersion | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM golden_transcript_versions WHERE golden_pk = ?",
                (golden_pk,),
            ).fetchone()
            return None if row is None else _row_to_golden_transcript_version(row)
        finally:
            conn.close()

    def list_golden_transcript_versions(self, lecture_pk: str) -> list[GoldenTranscriptVersion]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT * FROM golden_transcript_versions
                WHERE lecture_pk = ?
                ORDER BY version_number
                """,
                (lecture_pk,),
            ).fetchall()
            return [_row_to_golden_transcript_version(row) for row in rows]
        finally:
            conn.close()

    def list_golden_transcript_resolution_links(
        self, golden_pk: str
    ) -> list[GoldenTranscriptResolutionLink]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT * FROM golden_transcript_resolution_links
                WHERE golden_pk = ?
                ORDER BY rowid
                """,
                (golden_pk,),
            ).fetchall()
            return [_row_to_golden_transcript_resolution_link(row) for row in rows]
        finally:
            conn.close()

    def create_benchmark_sample(
        self,
        *,
        lecture_pk: str,
        segment_pk: str,
        sample_id: str,
        sample_kind: str,
        raw_snapshot_hash: str,
        notes: str | None = None,
    ) -> tuple[BenchmarkSample, bool]:
        normalized_id = sample_id.strip()
        normalized_kind = sample_kind.strip().upper()
        raw_hash = raw_snapshot_hash.strip().lower()
        allowed = {"RANDOM", "TECHNICAL_DENSE", "KNOWN_DIFFICULT", "AMBIGUITY", "CODE_IDENTIFIER", "OTHER"}
        if not normalized_id:
            raise ValueError("sample_id is required")
        if normalized_kind not in allowed:
            raise ValueError(f"Unsupported benchmark sample kind: {sample_kind}")
        if not raw_hash:
            raise ValueError("raw_snapshot_hash is required")
        normalized_notes = notes.strip() if notes is not None and notes.strip() else None
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            lecture = conn.execute("SELECT lecture_pk FROM lectures WHERE lecture_pk = ?", (lecture_pk,)).fetchone()
            if lecture is None:
                raise KeyError(f"Lecture not found: {lecture_pk}")
            segment = conn.execute(
                "SELECT segment_pk, lecture_pk, transcript_level FROM transcript_segments WHERE segment_pk = ?",
                (segment_pk,),
            ).fetchone()
            if segment is None:
                raise KeyError(f"Transcript segment not found: {segment_pk}")
            if segment["lecture_pk"] != lecture_pk or segment["transcript_level"] != "RAW":
                raise ValueError("Benchmark sample must reference a RAW segment from the same lecture")
            existing = conn.execute(
                "SELECT * FROM benchmark_samples WHERE lecture_pk = ? AND sample_id = ?",
                (lecture_pk, normalized_id),
            ).fetchone()
            if existing is not None:
                item = _row_to_benchmark_sample(existing)
                if (
                    item.segment_pk != segment_pk
                    or item.sample_kind != normalized_kind
                    or item.raw_snapshot_hash != raw_hash
                    or item.notes != normalized_notes
                ):
                    raise ValueError(
                        f"Benchmark sample_id already exists with different immutable metadata: {normalized_id}"
                    )
                return item, True
            sample_pk = new_pk("benchsample")
            conn.execute(
                """
                INSERT INTO benchmark_samples(
                    sample_pk, lecture_pk, segment_pk, sample_id, sample_kind,
                    raw_snapshot_hash, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (sample_pk, lecture_pk, segment_pk, normalized_id, normalized_kind, raw_hash, normalized_notes, now),
            )
            row = conn.execute("SELECT * FROM benchmark_samples WHERE sample_pk = ?", (sample_pk,)).fetchone()
            assert row is not None
            return _row_to_benchmark_sample(row), False

    def get_benchmark_sample(self, sample_pk: str) -> BenchmarkSample | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute("SELECT * FROM benchmark_samples WHERE sample_pk = ?", (sample_pk,)).fetchone()
            return _row_to_benchmark_sample(row) if row else None
        finally:
            conn.close()

    def list_benchmark_samples(self, lecture_pk: str) -> list[BenchmarkSample]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT b.* FROM benchmark_samples b
                JOIN transcript_segments s ON s.segment_pk = b.segment_pk
                WHERE b.lecture_pk = ?
                ORDER BY s.start_sec, b.sample_id
                """,
                (lecture_pk,),
            ).fetchall()
            return [_row_to_benchmark_sample(row) for row in rows]
        finally:
            conn.close()

    def create_gold_reference_version(
        self,
        *,
        sample_pk: str,
        source_raw_snapshot_hash: str,
        artifact_path: str | Path,
        sha256: str,
        text_sha256: str,
        technical_terms_json: str,
        annotator: str | None = None,
        notes: str | None = None,
    ) -> tuple[GoldReferenceVersion, bool]:
        raw_hash = source_raw_snapshot_hash.strip().lower()
        artifact_sha = sha256.strip().lower()
        text_hash = text_sha256.strip().lower()
        technical_json = technical_terms_json.strip() or "[]"
        if not raw_hash or not artifact_sha or not text_hash:
            raise ValueError("Gold Reference hashes are required")
        absolute_path = str(Path(artifact_path).resolve())
        normalized_annotator = annotator.strip() if annotator is not None and annotator.strip() else None
        normalized_notes = notes.strip() if notes is not None and notes.strip() else None
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            sample = conn.execute("SELECT * FROM benchmark_samples WHERE sample_pk = ?", (sample_pk,)).fetchone()
            if sample is None:
                raise KeyError(f"Benchmark sample not found: {sample_pk}")
            if sample["raw_snapshot_hash"] != raw_hash:
                raise ValueError("Gold Reference source RAW snapshot does not match benchmark sample")
            existing = conn.execute(
                """
                SELECT * FROM gold_reference_versions
                WHERE sample_pk = ? AND source_raw_snapshot_hash = ?
                  AND text_sha256 = ? AND technical_terms_json = ?
                ORDER BY version_number LIMIT 1
                """,
                (sample_pk, raw_hash, text_hash, technical_json),
            ).fetchone()
            if existing is not None:
                return _row_to_gold_reference_version(existing), True
            row = conn.execute(
                "SELECT COALESCE(MAX(version_number), 0) AS max_version FROM gold_reference_versions WHERE sample_pk = ?",
                (sample_pk,),
            ).fetchone()
            version_number = int(row["max_version"] or 0) + 1
            pk = new_pk("goldref")
            conn.execute(
                """
                INSERT INTO gold_reference_versions(
                    gold_reference_pk, sample_pk, version_number, source_raw_snapshot_hash,
                    artifact_path, sha256, text_sha256, technical_terms_json,
                    annotator, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pk, sample_pk, version_number, raw_hash, absolute_path, artifact_sha,
                    text_hash, technical_json, normalized_annotator, normalized_notes, now,
                ),
            )
            created = conn.execute("SELECT * FROM gold_reference_versions WHERE gold_reference_pk = ?", (pk,)).fetchone()
            assert created is not None
            return _row_to_gold_reference_version(created), False

    def list_gold_reference_versions(self, sample_pk: str) -> list[GoldReferenceVersion]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM gold_reference_versions WHERE sample_pk = ? ORDER BY version_number",
                (sample_pk,),
            ).fetchall()
            return [_row_to_gold_reference_version(row) for row in rows]
        finally:
            conn.close()

    def get_latest_gold_reference_version(self, sample_pk: str) -> GoldReferenceVersion | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM gold_reference_versions WHERE sample_pk = ? ORDER BY version_number DESC LIMIT 1",
                (sample_pk,),
            ).fetchone()
            return _row_to_gold_reference_version(row) if row else None
        finally:
            conn.close()

    def create_benchmark_evaluation_run(
        self,
        *,
        lecture_pk: str,
        canonical_pk: str,
        detector_version: str,
        metrics_version: str,
        benchmark_set_hash: str,
        sample_count: int,
        report_path: str | Path,
        sha256: str,
    ) -> tuple[BenchmarkEvaluationRun, bool]:
        if int(sample_count) <= 0:
            raise ValueError("sample_count must be > 0")
        detector = detector_version.strip()
        metrics = metrics_version.strip()
        set_hash = benchmark_set_hash.strip().lower()
        report_sha = sha256.strip().lower()
        if not detector or not metrics or not set_hash or not report_sha:
            raise ValueError("Evaluation run identity fields are required")
        absolute_path = str(Path(report_path).resolve())
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            existing = conn.execute(
                """
                SELECT * FROM benchmark_evaluation_runs
                WHERE lecture_pk = ? AND canonical_pk = ? AND detector_version = ?
                  AND metrics_version = ? AND benchmark_set_hash = ?
                """,
                (lecture_pk, canonical_pk, detector, metrics, set_hash),
            ).fetchone()
            if existing is not None:
                item = _row_to_benchmark_evaluation_run(existing)
                if item.sha256 != report_sha or item.report_path != absolute_path or item.sample_count != int(sample_count):
                    raise ValueError("Existing evaluation-run identity points to different report bytes")
                return item, True
            pk = new_pk("evalrun")
            conn.execute(
                """
                INSERT INTO benchmark_evaluation_runs(
                    evaluation_run_pk, lecture_pk, canonical_pk, detector_version,
                    metrics_version, benchmark_set_hash, sample_count,
                    report_path, sha256, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (pk, lecture_pk, canonical_pk, detector, metrics, set_hash, int(sample_count), absolute_path, report_sha, now),
            )
            row = conn.execute("SELECT * FROM benchmark_evaluation_runs WHERE evaluation_run_pk = ?", (pk,)).fetchone()
            assert row is not None
            return _row_to_benchmark_evaluation_run(row), False

    def list_benchmark_evaluation_runs(self, lecture_pk: str) -> list[BenchmarkEvaluationRun]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM benchmark_evaluation_runs WHERE lecture_pk = ? ORDER BY created_at, evaluation_run_pk",
                (lecture_pk,),
            ).fetchall()
            return [_row_to_benchmark_evaluation_run(row) for row in rows]
        finally:
            conn.close()


    # Stage 8.0: grounded evidence and atomic claim foundation.
    def create_claim_extraction_run(
        self,
        *,
        lecture_pk: str,
        canonical_pk: str,
        canonical_sha256: str,
        canonical_text_sha256: str,
        contract_version: str,
        extractor_version: str,
        input_hash: str,
        model_run_pk: str | None = None,
        status: str = "PREPARED",
    ) -> tuple[ClaimExtractionRun, bool]:
        canonical_sha = canonical_sha256.strip().lower()
        text_sha = canonical_text_sha256.strip().lower()
        contract = contract_version.strip()
        extractor = extractor_version.strip()
        identity_hash = input_hash.strip().lower()
        normalized_status = status.strip().upper()
        if not all((canonical_sha, text_sha, contract, extractor, identity_hash)):
            raise ValueError("Stage 8 extraction-run identity fields are required")
        if normalized_status not in {"PREPARED", "COMPLETED", "FAILED"}:
            raise ValueError(f"Unsupported extraction run status: {status}")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            canonical = conn.execute(
                "SELECT * FROM golden_transcript_versions WHERE golden_pk = ?",
                (canonical_pk,),
            ).fetchone()
            if canonical is None:
                raise KeyError(f"Canonical transcript not found: {canonical_pk}")
            if canonical["lecture_pk"] != lecture_pk:
                raise ValueError("Canonical transcript belongs to a different lecture")
            if canonical["sha256"].lower() != canonical_sha:
                raise ValueError("Canonical artifact SHA-256 mismatch")
            from lecturevault.knowledge.evidence import load_canonical_evidence_document

            canonical_version = _row_to_golden_transcript_version(canonical)
            load_canonical_evidence_document(
                canonical_version,
                expected_text_sha256=text_sha,
            )
            if model_run_pk is not None:
                model_run = conn.execute(
                    "SELECT lecture_pk FROM model_runs WHERE model_run_pk = ?",
                    (model_run_pk,),
                ).fetchone()
                if model_run is None:
                    raise KeyError(f"Model run not found: {model_run_pk}")
                if model_run["lecture_pk"] not in {None, lecture_pk}:
                    raise ValueError("Model run belongs to a different lecture")
            existing = conn.execute(
                """
                SELECT * FROM claim_extraction_runs
                WHERE canonical_pk = ? AND contract_version = ?
                  AND extractor_version = ? AND input_hash = ?
                """,
                (canonical_pk, contract, extractor, identity_hash),
            ).fetchone()
            if existing is not None:
                item = _row_to_claim_extraction_run(existing)
                if (
                    item.lecture_pk != lecture_pk
                    or item.canonical_sha256 != canonical_sha
                    or item.canonical_text_sha256 != text_sha
                    or (model_run_pk is not None and item.model_run_pk != model_run_pk)
                ):
                    raise ValueError("Existing Stage 8 extraction-run identity points to different provenance")
                return item, True
            pk = new_pk("claimrun")
            conn.execute(
                """
                INSERT INTO claim_extraction_runs(
                    run_pk, lecture_pk, canonical_pk, canonical_sha256,
                    canonical_text_sha256, contract_version, extractor_version,
                    input_hash, model_run_pk, status, created_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pk, lecture_pk, canonical_pk, canonical_sha, text_sha,
                    contract, extractor, identity_hash, model_run_pk,
                    normalized_status, now, now if normalized_status != "PREPARED" else None,
                ),
            )
            row = conn.execute("SELECT * FROM claim_extraction_runs WHERE run_pk = ?", (pk,)).fetchone()
            assert row is not None
            return _row_to_claim_extraction_run(row), False

    def get_claim_extraction_run(self, run_pk: str) -> ClaimExtractionRun | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM claim_extraction_runs WHERE run_pk = ?",
                (run_pk,),
            ).fetchone()
            return None if row is None else _row_to_claim_extraction_run(row)
        finally:
            conn.close()

    def list_claim_extraction_runs(
        self,
        *,
        lecture_pk: str,
        canonical_pk: str | None = None,
    ) -> list[ClaimExtractionRun]:
        conn = open_connection(self.db_path)
        try:
            if canonical_pk is None:
                rows = conn.execute(
                    """
                    SELECT * FROM claim_extraction_runs
                    WHERE lecture_pk = ?
                    ORDER BY created_at, run_pk
                    """,
                    (lecture_pk,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM claim_extraction_runs
                    WHERE lecture_pk = ? AND canonical_pk = ?
                    ORDER BY created_at, run_pk
                    """,
                    (lecture_pk, canonical_pk),
                ).fetchall()
            return [_row_to_claim_extraction_run(row) for row in rows]
        finally:
            conn.close()

    def finalize_claim_extraction_run(
        self,
        *,
        run_pk: str,
        model_run_pk: str,
    ) -> ClaimExtractionRun:
        """Close one Stage 8 extraction run only after every stored claim is grounded.

        COMPLETED means extraction/storage invariants passed. It is not a Stage 10
        factual-verification verdict.
        """
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            run = conn.execute(
                "SELECT * FROM claim_extraction_runs WHERE run_pk = ?",
                (run_pk,),
            ).fetchone()
            if run is None:
                raise KeyError(f"Claim extraction run not found: {run_pk}")
            if run["status"] == "COMPLETED":
                if run["model_run_pk"] != model_run_pk:
                    raise ValueError("Completed extraction run is pinned to a different model run")
                return _row_to_claim_extraction_run(run)
            if run["status"] != "PREPARED":
                raise ValueError(f"Cannot finalize extraction run from status={run['status']}")

            model_run = conn.execute(
                "SELECT * FROM model_runs WHERE model_run_pk = ?",
                (model_run_pk,),
            ).fetchone()
            if model_run is None:
                raise KeyError(f"Model run not found: {model_run_pk}")
            if model_run["lecture_pk"] not in {None, run["lecture_pk"]}:
                raise ValueError("Model run belongs to a different lecture")

            ungrounded = conn.execute(
                """
                SELECT c.claim_pk
                FROM atomic_claims c
                LEFT JOIN claim_evidence_spans e
                  ON e.claim_pk = c.claim_pk
                 AND e.source_type = 'CANONICAL_TRANSCRIPT'
                 AND e.evidence_role = 'CLAIM_SUPPORT'
                WHERE c.run_pk = ?
                GROUP BY c.claim_pk
                HAVING COUNT(e.evidence_pk) = 0
                LIMIT 1
                """,
                (run_pk,),
            ).fetchone()
            if ungrounded is not None:
                raise ValueError(
                    f"Cannot finalize Stage 8 run with ungrounded claim: {ungrounded['claim_pk']}"
                )

            unsafe = conn.execute(
                """
                SELECT c.claim_pk
                FROM atomic_claims c
                JOIN claim_ambiguity_dependencies d ON d.claim_pk = c.claim_pk
                WHERE c.run_pk = ?
                  AND c.claim_status = 'EXTRACTED'
                  AND d.dependency_type = 'MEANING_CRITICAL'
                  AND d.ambiguity_status_snapshot NOT IN ('AUTO_RESOLVED', 'MANUALLY_ACCEPTED')
                LIMIT 1
                """,
                (run_pk,),
            ).fetchone()
            if unsafe is not None:
                raise ValueError(
                    f"Cannot finalize EXTRACTED claim with unresolved critical dependency: {unsafe['claim_pk']}"
                )

            conn.execute(
                """
                UPDATE claim_extraction_runs
                SET model_run_pk = ?, status = 'COMPLETED', completed_at = ?
                WHERE run_pk = ?
                """,
                (model_run_pk, now, run_pk),
            )
            updated = conn.execute(
                "SELECT * FROM claim_extraction_runs WHERE run_pk = ?",
                (run_pk,),
            ).fetchone()
            assert updated is not None
            return _row_to_claim_extraction_run(updated)

    def get_atomic_claim(self, claim_pk: str) -> AtomicClaim | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM atomic_claims WHERE claim_pk = ?",
                (claim_pk,),
            ).fetchone()
            return None if row is None else _row_to_atomic_claim(row)
        finally:
            conn.close()

    def create_atomic_claim(
        self,
        *,
        run_pk: str,
        claim_id: str,
        claim_category: str,
        claim_text: str,
        claim_status: str,
        source_language: str | None = None,
        concept_key: str | None = None,
        speaker_role: str | None = None,
        speaker_label: str | None = None,
        uncertainty_reason: str | None = None,
        claim_type: str = "LECTURE_CLAIM",
    ) -> AtomicClaim:
        from lecturevault.knowledge.claims import (
            CLAIM_CATEGORIES,
            CLAIM_STATUSES,
            CLAIM_TYPE_LECTURE,
            normalize_enum_value,
        )

        normalized_id = claim_id.strip()
        normalized_text = claim_text.strip()
        normalized_type = claim_type.strip().upper()
        category = normalize_enum_value(claim_category, allowed=CLAIM_CATEGORIES, field="claim category")
        status = normalize_enum_value(claim_status, allowed=CLAIM_STATUSES, field="claim status")
        if normalized_type != CLAIM_TYPE_LECTURE:
            raise ValueError("Stage 8 atomic claims must use claim_type=LECTURE_CLAIM")
        if not normalized_id or not normalized_text:
            raise ValueError("claim_id and claim_text are required")
        if status in {"UNCERTAIN", "BLOCKED"} and not (uncertainty_reason or "").strip():
            raise ValueError(f"{status} claims require uncertainty_reason")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            run = conn.execute("SELECT * FROM claim_extraction_runs WHERE run_pk = ?", (run_pk,)).fetchone()
            if run is None:
                raise KeyError(f"Claim extraction run not found: {run_pk}")
            if run["status"] != "PREPARED":
                raise ValueError("Claims may be added only while the extraction run is PREPARED")
            pk = new_pk("claim")
            conn.execute(
                """
                INSERT INTO atomic_claims(
                    claim_pk, run_pk, lecture_pk, claim_id, claim_type, claim_category,
                    claim_text, source_language, concept_key, claim_status,
                    speaker_role, speaker_label, uncertainty_reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pk, run_pk, run["lecture_pk"], normalized_id, normalized_type, category,
                    normalized_text, source_language, concept_key, status,
                    speaker_role, speaker_label, uncertainty_reason, now,
                ),
            )
            row = conn.execute("SELECT * FROM atomic_claims WHERE claim_pk = ?", (pk,)).fetchone()
            assert row is not None
            return _row_to_atomic_claim(row)

    def add_claim_evidence_span(
        self,
        *,
        claim_pk: str,
        evidence_role: str,
        source_type: str,
        excerpt: str,
        source_sha256: str,
        canonical_pk: str | None = None,
        canonical_text_sha256: str | None = None,
        segment_id: str | None = None,
        start_char: int | None = None,
        end_char: int | None = None,
        segment_start_char: int | None = None,
        segment_end_char: int | None = None,
        start_sec: float | None = None,
        end_sec: float | None = None,
        resource_pk: str | None = None,
        version_pk: str | None = None,
        block_pk: str | None = None,
        locator_json: str | None = None,
    ) -> ClaimEvidenceSpan:
        from lecturevault.knowledge.claims import (
            EVIDENCE_ROLES,
            EVIDENCE_SOURCE_TYPES,
            normalize_enum_value,
        )

        role = normalize_enum_value(evidence_role, allowed=EVIDENCE_ROLES, field="evidence role")
        source = normalize_enum_value(source_type, allowed=EVIDENCE_SOURCE_TYPES, field="evidence source type")
        normalized_excerpt = excerpt.strip()
        source_sha = source_sha256.strip().lower()
        if not normalized_excerpt or not source_sha:
            raise ValueError("evidence excerpt and source_sha256 are required")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            claim = conn.execute(
                """
                SELECT c.*, r.canonical_pk AS run_canonical_pk,
                       r.canonical_text_sha256 AS run_text_sha, r.status AS run_status,
                       l.course_pk AS lecture_course_pk
                FROM atomic_claims c
                JOIN claim_extraction_runs r ON r.run_pk = c.run_pk
                JOIN lectures l ON l.lecture_pk = c.lecture_pk
                WHERE c.claim_pk = ?
                """,
                (claim_pk,),
            ).fetchone()
            if claim is None:
                raise KeyError(f"Atomic claim not found: {claim_pk}")
            if claim["run_status"] != "PREPARED":
                raise ValueError("Evidence may be added only while the extraction run is PREPARED")

            if source == "CANONICAL_TRANSCRIPT":
                if role != "CLAIM_SUPPORT":
                    raise ValueError("Canonical transcript evidence must use CLAIM_SUPPORT")
                if canonical_pk != claim["run_canonical_pk"]:
                    raise ValueError("Transcript evidence must reference the extraction run Canonical")
                normalized_text_sha = (canonical_text_sha256 or "").strip().lower()
                if normalized_text_sha != claim["run_text_sha"] or source_sha != claim["run_text_sha"]:
                    raise ValueError("Canonical text SHA-256 mismatch")
                if start_char is None or end_char is None or int(start_char) < 0 or int(end_char) <= int(start_char):
                    raise ValueError("Canonical transcript evidence requires a valid absolute char span")
                if any(value is not None for value in (resource_pk, version_pk, block_pk)):
                    raise ValueError("Canonical transcript evidence cannot reference resource provenance")

                canonical_row = conn.execute(
                    "SELECT * FROM golden_transcript_versions WHERE golden_pk = ?",
                    (canonical_pk,),
                ).fetchone()
                if canonical_row is None:
                    raise KeyError(f"Canonical transcript not found: {canonical_pk}")
                from lecturevault.knowledge.evidence import load_canonical_evidence_document

                document = load_canonical_evidence_document(
                    _row_to_golden_transcript_version(canonical_row),
                    expected_text_sha256=claim["run_text_sha"],
                )
                location = document.locate_span(
                    start_char=int(start_char),
                    end_char=int(end_char),
                    expected_excerpt=excerpt,
                    segment_id=segment_id,
                )
                if segment_start_char is not None and int(segment_start_char) != location.segment_start_char:
                    raise ValueError("Canonical segment_start_char does not match the exact located span")
                if segment_end_char is not None and int(segment_end_char) != location.segment_end_char:
                    raise ValueError("Canonical segment_end_char does not match the exact located span")
                if start_sec is not None and float(start_sec) != location.start_sec:
                    raise ValueError("Canonical start_sec must equal the source chunk evidence envelope")
                if end_sec is not None and float(end_sec) != location.end_sec:
                    raise ValueError("Canonical end_sec must equal the source chunk evidence envelope")

                segment_id = location.segment_id
                start_char = location.start_char
                end_char = location.end_char
                segment_start_char = location.segment_start_char
                segment_end_char = location.segment_end_char
                normalized_excerpt = location.excerpt
                start_sec = location.start_sec
                end_sec = location.end_sec
                locator_json = location.locator_json()
            else:
                if role not in {"RESOURCE_CONTEXT", "CONFLICT_CONTEXT"}:
                    raise ValueError("Resource evidence cannot be the primary CLAIM_SUPPORT")
                if not (resource_pk and version_pk and block_pk):
                    raise ValueError("Resource evidence requires exact resource/version/block provenance")
                if any(value is not None for value in (canonical_pk, canonical_text_sha256, start_char, end_char)):
                    raise ValueError("Resource evidence cannot use Canonical char provenance")
                block = conn.execute(
                    """
                    SELECT b.*, rv.sha256 AS version_sha, r.course_pk AS resource_course_pk
                    FROM resource_blocks b
                    JOIN resource_versions rv ON rv.version_pk = b.version_pk
                    JOIN resources r ON r.resource_pk = b.resource_pk
                    WHERE b.block_pk = ?
                    """,
                    (block_pk,),
                ).fetchone()
                if block is None:
                    raise KeyError(f"Resource block not found: {block_pk}")
                if block["resource_pk"] != resource_pk or block["version_pk"] != version_pk:
                    raise ValueError("Resource evidence provenance does not match the block")
                if block["resource_course_pk"] != claim["lecture_course_pk"]:
                    raise ValueError("Resource evidence belongs to a different course")
                if block["version_sha"].lower() != source_sha:
                    raise ValueError("Resource version SHA-256 mismatch")
                if source == "PRIMARY_RESOURCE":
                    binding = conn.execute(
                        """
                        SELECT binding_pk FROM lecture_resource_bindings
                        WHERE lecture_pk = ? AND resource_pk = ? AND version_pk = ? AND role = 'PRIMARY'
                        """,
                        (claim["lecture_pk"], resource_pk, version_pk),
                    ).fetchone()
                    if binding is None:
                        raise ValueError("PRIMARY_RESOURCE evidence must reference the exact bound PRIMARY version")

            pk = new_pk("claimev")
            conn.execute(
                """
                INSERT INTO claim_evidence_spans(
                    evidence_pk, claim_pk, evidence_role, source_type,
                    canonical_pk, canonical_text_sha256, segment_id,
                    start_char, end_char, segment_start_char, segment_end_char,
                    excerpt, start_sec, end_sec, resource_pk, version_pk, block_pk,
                    locator_json, source_sha256, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pk, claim_pk, role, source, canonical_pk,
                    (canonical_text_sha256 or "").strip().lower() or None, segment_id,
                    start_char, end_char, segment_start_char, segment_end_char,
                    normalized_excerpt, start_sec, end_sec, resource_pk, version_pk, block_pk,
                    locator_json, source_sha, now,
                ),
            )
            row = conn.execute("SELECT * FROM claim_evidence_spans WHERE evidence_pk = ?", (pk,)).fetchone()
            assert row is not None
            return _row_to_claim_evidence_span(row)

    def add_claim_ambiguity_dependency(
        self,
        *,
        claim_pk: str,
        ambiguity_pk: str,
        dependency_type: str,
    ) -> ClaimAmbiguityDependency:
        dep_type = dependency_type.strip().upper()
        if dep_type not in {"MEANING_CRITICAL", "CONTEXTUAL"}:
            raise ValueError(f"Unsupported claim ambiguity dependency: {dependency_type}")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT c.claim_status, c.lecture_pk, r.status AS run_status,
                       a.status AS ambiguity_status, a.lecture_pk AS ambiguity_lecture_pk
                FROM atomic_claims c
                JOIN claim_extraction_runs r ON r.run_pk = c.run_pk
                JOIN transcript_ambiguities a ON a.ambiguity_pk = ?
                WHERE c.claim_pk = ?
                """,
                (ambiguity_pk, claim_pk),
            ).fetchone()
            if row is None:
                claim_exists = conn.execute("SELECT 1 FROM atomic_claims WHERE claim_pk = ?", (claim_pk,)).fetchone()
                if claim_exists is None:
                    raise KeyError(f"Atomic claim not found: {claim_pk}")
                raise KeyError(f"Transcript ambiguity not found: {ambiguity_pk}")
            if row["run_status"] != "PREPARED":
                raise ValueError("Dependencies may be added only while the extraction run is PREPARED")
            if row["lecture_pk"] != row["ambiguity_lecture_pk"]:
                raise ValueError("Claim ambiguity dependency crosses lecture boundaries")
            unresolved = row["ambiguity_status"] not in {"AUTO_RESOLVED", "MANUALLY_ACCEPTED"}
            if dep_type == "MEANING_CRITICAL" and unresolved and row["claim_status"] == "EXTRACTED":
                raise ValueError("EXTRACTED claim cannot depend critically on an unresolved ambiguity")
            pk = new_pk("claimdep")
            conn.execute(
                """
                INSERT INTO claim_ambiguity_dependencies(
                    dependency_pk, claim_pk, ambiguity_pk, dependency_type,
                    ambiguity_status_snapshot, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (pk, claim_pk, ambiguity_pk, dep_type, row["ambiguity_status"], now),
            )
            created = conn.execute(
                "SELECT * FROM claim_ambiguity_dependencies WHERE dependency_pk = ?",
                (pk,),
            ).fetchone()
            assert created is not None
            return _row_to_claim_ambiguity_dependency(created)

    def add_claim_relation(
        self,
        *,
        run_pk: str,
        source_claim_pk: str,
        target_claim_pk: str,
        relation_type: str = "OVERLAP_DUPLICATE_OF",
    ) -> ClaimRelation:
        relation = relation_type.strip().upper()
        if relation != "OVERLAP_DUPLICATE_OF":
            raise ValueError(f"Unsupported Stage 8 claim relation: {relation_type}")
        if source_claim_pk == target_claim_pk:
            raise ValueError("A claim cannot be an overlap duplicate of itself")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            rows = conn.execute(
                "SELECT claim_pk, run_pk FROM atomic_claims WHERE claim_pk IN (?, ?)",
                (source_claim_pk, target_claim_pk),
            ).fetchall()
            if len(rows) != 2:
                raise KeyError("Both relation claims must exist")
            if any(row["run_pk"] != run_pk for row in rows):
                raise ValueError("Claim relations must stay within one extraction run")
            pk = new_pk("claimrel")
            conn.execute(
                """
                INSERT INTO claim_relations(
                    relation_pk, run_pk, source_claim_pk, target_claim_pk,
                    relation_type, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (pk, run_pk, source_claim_pk, target_claim_pk, relation, now),
            )
            created = conn.execute("SELECT * FROM claim_relations WHERE relation_pk = ?", (pk,)).fetchone()
            assert created is not None
            return _row_to_claim_relation(created)

    def list_atomic_claims(self, run_pk: str) -> list[AtomicClaim]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM atomic_claims WHERE run_pk = ? ORDER BY claim_id, claim_pk",
                (run_pk,),
            ).fetchall()
            return [_row_to_atomic_claim(row) for row in rows]
        finally:
            conn.close()

    def get_claim_evidence_span(self, evidence_pk: str) -> ClaimEvidenceSpan | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM claim_evidence_spans WHERE evidence_pk = ?",
                (evidence_pk,),
            ).fetchone()
            return _row_to_claim_evidence_span(row) if row else None
        finally:
            conn.close()

    def list_claim_evidence_spans(self, claim_pk: str) -> list[ClaimEvidenceSpan]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM claim_evidence_spans WHERE claim_pk = ? ORDER BY created_at, evidence_pk",
                (claim_pk,),
            ).fetchall()
            return [_row_to_claim_evidence_span(row) for row in rows]
        finally:
            conn.close()

    def list_claim_ambiguity_dependencies(self, claim_pk: str) -> list[ClaimAmbiguityDependency]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM claim_ambiguity_dependencies WHERE claim_pk = ? ORDER BY created_at, dependency_pk",
                (claim_pk,),
            ).fetchall()
            return [_row_to_claim_ambiguity_dependency(row) for row in rows]
        finally:
            conn.close()

    def list_claim_relations(self, run_pk: str) -> list[ClaimRelation]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM claim_relations WHERE run_pk = ? ORDER BY created_at, relation_pk",
                (run_pk,),
            ).fetchall()
            return [_row_to_claim_relation(row) for row in rows]
        finally:
            conn.close()


    # Stage 8.3: immutable concept grouping over a completed atomic-claim run.
    def create_concept_grouping_run(
        self,
        *,
        lecture_pk: str,
        claim_run_pk: str,
        claim_snapshot_sha256: str,
        contract_version: str,
        grouper_version: str,
        prompt_version: str,
        input_hash: str,
    ) -> tuple[ConceptGroupingRun, bool]:
        snapshot = claim_snapshot_sha256.strip().lower()
        contract = contract_version.strip()
        grouper = grouper_version.strip()
        prompt = prompt_version.strip()
        identity = input_hash.strip().lower()
        if not all((snapshot, contract, grouper, prompt, identity)):
            raise ValueError("Concept grouping identity fields are required")
        if any(len(value) != 64 for value in (snapshot, identity)):
            raise ValueError("Concept grouping hashes must be SHA-256 hex strings")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            source = conn.execute(
                "SELECT * FROM claim_extraction_runs WHERE run_pk = ?",
                (claim_run_pk,),
            ).fetchone()
            if source is None:
                raise KeyError(f"Claim extraction run not found: {claim_run_pk}")
            if source["lecture_pk"] != lecture_pk:
                raise ValueError("Claim extraction run belongs to a different lecture")
            if source["status"] != "COMPLETED":
                raise ValueError("Concept grouping requires a COMPLETED claim extraction run")
            existing = conn.execute(
                """
                SELECT * FROM concept_grouping_runs
                WHERE claim_run_pk = ? AND contract_version = ?
                  AND grouper_version = ? AND input_hash = ?
                """,
                (claim_run_pk, contract, grouper, identity),
            ).fetchone()
            if existing is not None:
                item = _row_to_concept_grouping_run(existing)
                if (
                    item.lecture_pk != lecture_pk
                    or item.claim_snapshot_sha256 != snapshot
                    or item.prompt_version != prompt
                ):
                    raise ValueError("Existing concept-grouping identity points to different provenance")
                return item, True
            pk = new_pk("conceptgrouping")
            conn.execute(
                """
                INSERT INTO concept_grouping_runs(
                    grouping_run_pk, lecture_pk, claim_run_pk, claim_snapshot_sha256,
                    contract_version, grouper_version, prompt_version, input_hash,
                    status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'PREPARED', ?)
                """,
                (pk, lecture_pk, claim_run_pk, snapshot, contract, grouper, prompt, identity, now),
            )
            row = conn.execute(
                "SELECT * FROM concept_grouping_runs WHERE grouping_run_pk = ?", (pk,)
            ).fetchone()
            assert row is not None
            return _row_to_concept_grouping_run(row), False

    def get_concept_grouping_run(self, grouping_run_pk: str) -> ConceptGroupingRun | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM concept_grouping_runs WHERE grouping_run_pk = ?",
                (grouping_run_pk,),
            ).fetchone()
            return None if row is None else _row_to_concept_grouping_run(row)
        finally:
            conn.close()

    def create_concept_group(
        self,
        *,
        grouping_run_pk: str,
        concept_id: str,
        display_name: str,
        normalized_name: str,
        concept_class: str,
        sort_order: int,
    ) -> ConceptGroup:
        cid = concept_id.strip()
        display = " ".join(display_name.split())
        normalized = " ".join(normalized_name.split()).lower()
        klass = concept_class.strip().upper()
        if not cid or not display or not normalized:
            raise ValueError("Concept id/display/normalized name are required")
        if klass not in {"ACADEMIC", "LAB_PROCEDURE", "ADMINISTRATIVE", "OTHER"}:
            raise ValueError(f"Unsupported concept class: {concept_class}")
        if int(sort_order) <= 0:
            raise ValueError("Concept sort_order must be positive")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            run = conn.execute(
                "SELECT status FROM concept_grouping_runs WHERE grouping_run_pk = ?",
                (grouping_run_pk,),
            ).fetchone()
            if run is None:
                raise KeyError(f"Concept grouping run not found: {grouping_run_pk}")
            if run["status"] != "PREPARED":
                raise ValueError("Concept groups may be created only while run is PREPARED")
            pk = new_pk("concept")
            conn.execute(
                """
                INSERT INTO concept_groups(
                    concept_pk, grouping_run_pk, concept_id, display_name,
                    normalized_name, concept_class, sort_order, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (pk, grouping_run_pk, cid, display, normalized, klass, int(sort_order), now),
            )
            row = conn.execute("SELECT * FROM concept_groups WHERE concept_pk = ?", (pk,)).fetchone()
            assert row is not None
            return _row_to_concept_group(row)

    def add_concept_group_membership(
        self,
        *,
        grouping_run_pk: str,
        concept_pk: str,
        claim_pk: str,
        member_order: int,
    ) -> ConceptGroupMembership:
        if int(member_order) <= 0:
            raise ValueError("Concept member_order must be positive")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT gr.status, gr.claim_run_pk AS source_claim_run_pk,
                       cg.grouping_run_pk AS concept_run_pk, cg.concept_class,
                       ac.run_pk AS atomic_claim_run_pk
                FROM concept_grouping_runs gr
                JOIN concept_groups cg ON cg.concept_pk = ?
                JOIN atomic_claims ac ON ac.claim_pk = ?
                WHERE gr.grouping_run_pk = ?
                """,
                (concept_pk, claim_pk, grouping_run_pk),
            ).fetchone()
            if row is None:
                raise KeyError("Grouping run, concept, or atomic claim was not found")
            if row["status"] != "PREPARED":
                raise ValueError("Concept memberships may be created only while run is PREPARED")
            if row["concept_run_pk"] != grouping_run_pk:
                raise ValueError("Concept belongs to a different grouping run")
            if row["atomic_claim_run_pk"] != row["source_claim_run_pk"]:
                raise ValueError("Atomic claim belongs to a different claim extraction run")
            pk = new_pk("conceptmember")
            conn.execute(
                """
                INSERT INTO concept_group_memberships(
                    membership_pk, grouping_run_pk, concept_pk, claim_pk,
                    member_order, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (pk, grouping_run_pk, concept_pk, claim_pk, int(member_order), now),
            )
            created = conn.execute(
                "SELECT * FROM concept_group_memberships WHERE membership_pk = ?", (pk,)
            ).fetchone()
            assert created is not None
            return _row_to_concept_group_membership(created)

    def finalize_concept_grouping_run(
        self,
        *,
        grouping_run_pk: str,
        model_run_pk: str | None,
        artifact_path: str | Path,
        artifact_sha256: str,
    ) -> ConceptGroupingRun:
        artifact = str(Path(artifact_path).resolve())
        sha = artifact_sha256.strip().lower()
        if len(sha) != 64:
            raise ValueError("Concept grouping artifact_sha256 must be SHA-256")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            run = conn.execute(
                "SELECT * FROM concept_grouping_runs WHERE grouping_run_pk = ?",
                (grouping_run_pk,),
            ).fetchone()
            if run is None:
                raise KeyError(f"Concept grouping run not found: {grouping_run_pk}")
            if run["status"] == "COMPLETED":
                return _row_to_concept_grouping_run(run)
            if run["status"] != "PREPARED":
                raise ValueError(f"Cannot finalize grouping run from {run['status']}")
            total_claims = conn.execute(
                "SELECT COUNT(*) AS n FROM atomic_claims WHERE run_pk = ?",
                (run["claim_run_pk"],),
            ).fetchone()["n"]
            membership_count = conn.execute(
                "SELECT COUNT(*) AS n FROM concept_group_memberships WHERE grouping_run_pk = ?",
                (grouping_run_pk,),
            ).fetchone()["n"]
            group_count = conn.execute(
                "SELECT COUNT(*) AS n FROM concept_groups WHERE grouping_run_pk = ?",
                (grouping_run_pk,),
            ).fetchone()["n"]
            if total_claims <= 0 or group_count <= 0 or membership_count != total_claims:
                raise ValueError(
                    f"Concept grouping must cover every atomic claim exactly once: claims={total_claims}, memberships={membership_count}, groups={group_count}"
                )
            broken = conn.execute(
                """
                SELECT COUNT(*) AS n
                FROM claim_relations r
                JOIN concept_group_memberships sm ON sm.claim_pk = r.source_claim_pk
                    AND sm.grouping_run_pk = ?
                JOIN concept_group_memberships tm ON tm.claim_pk = r.target_claim_pk
                    AND tm.grouping_run_pk = ?
                WHERE r.run_pk = ? AND r.relation_type = 'OVERLAP_DUPLICATE_OF'
                  AND sm.concept_pk != tm.concept_pk
                """,
                (grouping_run_pk, grouping_run_pk, run["claim_run_pk"]),
            ).fetchone()["n"]
            if broken:
                raise ValueError("Overlap-duplicate claims must belong to the same concept group")
            if model_run_pk is not None:
                model = conn.execute(
                    "SELECT lecture_pk FROM model_runs WHERE model_run_pk = ?", (model_run_pk,)
                ).fetchone()
                if model is None:
                    raise KeyError(f"Model run not found: {model_run_pk}")
                if model["lecture_pk"] not in {None, run["lecture_pk"]}:
                    raise ValueError("Model run belongs to a different lecture")
            conn.execute(
                """
                UPDATE concept_grouping_runs
                SET model_run_pk = ?, status = 'COMPLETED', artifact_path = ?,
                    artifact_sha256 = ?, completed_at = ?
                WHERE grouping_run_pk = ?
                """,
                (model_run_pk, artifact, sha, now, grouping_run_pk),
            )
            updated = conn.execute(
                "SELECT * FROM concept_grouping_runs WHERE grouping_run_pk = ?",
                (grouping_run_pk,),
            ).fetchone()
            assert updated is not None
            return _row_to_concept_grouping_run(updated)

    def list_concept_groups(self, grouping_run_pk: str) -> list[ConceptGroup]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM concept_groups WHERE grouping_run_pk = ? ORDER BY sort_order, concept_pk",
                (grouping_run_pk,),
            ).fetchall()
            return [_row_to_concept_group(row) for row in rows]
        finally:
            conn.close()

    def list_concept_group_memberships(self, grouping_run_pk: str) -> list[ConceptGroupMembership]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT * FROM concept_group_memberships
                WHERE grouping_run_pk = ? ORDER BY concept_pk, member_order, membership_pk
                """,
                (grouping_run_pk,),
            ).fetchall()
            return [_row_to_concept_group_membership(row) for row in rows]
        finally:
            conn.close()

    def create_note_generation_run(
        self,
        *,
        lecture_pk: str,
        canonical_pk: str,
        claim_run_pk: str,
        grouping_run_pk: str,
        canonical_sha256: str,
        claim_snapshot_sha256: str,
        grouping_artifact_sha256: str,
        contract_version: str,
        generator_version: str,
        input_hash: str,
        provider: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        prompt_version: str | None = None,
        prompt_sha256: str | None = None,
        output_schema_sha256: str | None = None,
    ) -> tuple[NoteGenerationRun, bool]:
        def sha(value: str, field: str) -> str:
            normalized = value.strip().lower()
            if len(normalized) != 64 or any(ch not in "0123456789abcdef" for ch in normalized):
                raise ValueError(f"{field} must be SHA-256")
            return normalized

        canonical_hash = sha(canonical_sha256, "canonical_sha256")
        claim_hash = sha(claim_snapshot_sha256, "claim_snapshot_sha256")
        grouping_hash = sha(grouping_artifact_sha256, "grouping_artifact_sha256")
        identity = sha(input_hash, "input_hash")
        contract = contract_version.strip()
        generator = generator_version.strip()
        if not contract or not generator:
            raise ValueError("Note contract_version and generator_version are required")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            source = conn.execute(
                """
                SELECT l.lecture_pk,
                       g.golden_pk, g.sha256 AS canonical_sha256,
                       cr.run_pk AS claim_run_pk, cr.status AS claim_status,
                       cr.canonical_pk AS claim_canonical_pk,
                       cr.canonical_sha256 AS claim_canonical_sha256,
                       gr.grouping_run_pk, gr.status AS grouping_status,
                       gr.lecture_pk AS grouping_lecture_pk,
                       gr.claim_run_pk AS grouping_claim_run_pk,
                       gr.claim_snapshot_sha256,
                       gr.artifact_sha256 AS grouping_artifact_sha256
                FROM lectures l
                JOIN golden_transcript_versions g ON g.golden_pk = ?
                JOIN claim_extraction_runs cr ON cr.run_pk = ?
                JOIN concept_grouping_runs gr ON gr.grouping_run_pk = ?
                WHERE l.lecture_pk = ?
                """,
                (canonical_pk, claim_run_pk, grouping_run_pk, lecture_pk),
            ).fetchone()
            if source is None:
                raise KeyError("Lecture, Canonical, claim run, or grouping run was not found")
            if source["claim_status"] != "COMPLETED" or source["grouping_status"] != "COMPLETED":
                raise ValueError("Stage 9 requires completed claim extraction and concept grouping runs")
            if source["claim_canonical_pk"] != canonical_pk:
                raise ValueError("Claim extraction run is pinned to a different Canonical transcript")
            if source["grouping_lecture_pk"] != lecture_pk or source["grouping_claim_run_pk"] != claim_run_pk:
                raise ValueError("Concept grouping run is pinned to different lecture/claim inputs")
            if source["canonical_sha256"].lower() != canonical_hash or source["claim_canonical_sha256"].lower() != canonical_hash:
                raise ValueError("Canonical SHA-256 does not match pinned Stage 8 provenance")
            if source["claim_snapshot_sha256"].lower() != claim_hash:
                raise ValueError("Claim snapshot SHA-256 does not match grouping provenance")
            if not source["grouping_artifact_sha256"] or source["grouping_artifact_sha256"].lower() != grouping_hash:
                raise ValueError("Grouping artifact SHA-256 does not match completed grouping run")

            existing = conn.execute(
                """
                SELECT * FROM note_generation_runs
                WHERE grouping_run_pk = ? AND contract_version = ?
                  AND generator_version = ? AND input_hash = ?
                """,
                (grouping_run_pk, contract, generator, identity),
            ).fetchone()
            if existing is not None:
                row = _row_to_note_generation_run(existing)
                if (
                    row.canonical_pk != canonical_pk
                    or row.claim_run_pk != claim_run_pk
                    or row.canonical_sha256 != canonical_hash
                    or row.claim_snapshot_sha256 != claim_hash
                    or row.grouping_artifact_sha256 != grouping_hash
                ):
                    raise ValueError("Existing note-run identity has inconsistent pinned provenance")
                return row, True

            pk = new_pk("noterun")
            conn.execute(
                """
                INSERT INTO note_generation_runs(
                    note_run_pk, lecture_pk, canonical_pk, claim_run_pk, grouping_run_pk,
                    canonical_sha256, claim_snapshot_sha256, grouping_artifact_sha256,
                    contract_version, generator_version, input_hash,
                    provider, model, reasoning_effort, prompt_version, prompt_sha256,
                    output_schema_sha256, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PREPARED', ?)
                """,
                (
                    pk, lecture_pk, canonical_pk, claim_run_pk, grouping_run_pk,
                    canonical_hash, claim_hash, grouping_hash,
                    contract, generator, identity,
                    provider, model, reasoning_effort, prompt_version,
                    prompt_sha256.strip().lower() if prompt_sha256 else None,
                    output_schema_sha256.strip().lower() if output_schema_sha256 else None,
                    now,
                ),
            )
            created = conn.execute(
                "SELECT * FROM note_generation_runs WHERE note_run_pk = ?", (pk,)
            ).fetchone()
            assert created is not None
            return _row_to_note_generation_run(created), False

    def get_note_generation_run(self, note_run_pk: str) -> NoteGenerationRun | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM note_generation_runs WHERE note_run_pk = ?", (note_run_pk,)
            ).fetchone()
            return None if row is None else _row_to_note_generation_run(row)
        finally:
            conn.close()

    def create_note_concept_section(
        self,
        *,
        note_run_pk: str,
        concept_pk: str,
        display_name_ko: str,
        section_order: int,
    ) -> NoteConceptSection:
        ko = " ".join(display_name_ko.split())
        if not ko:
            raise ValueError("Korean section display name is required")
        if int(section_order) <= 0:
            raise ValueError("section_order must be positive")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT nr.status, nr.grouping_run_pk,
                       cg.concept_id, cg.concept_class, cg.display_name,
                       cg.grouping_run_pk AS concept_grouping_run_pk
                FROM note_generation_runs nr
                JOIN concept_groups cg ON cg.concept_pk = ?
                WHERE nr.note_run_pk = ?
                """,
                (concept_pk, note_run_pk),
            ).fetchone()
            if row is None:
                raise KeyError("Note run or concept group was not found")
            if row["status"] != "PREPARED":
                raise ValueError("Note sections may be created only while run is PREPARED")
            if row["concept_grouping_run_pk"] != row["grouping_run_pk"]:
                raise ValueError("Concept belongs to a different grouping run")
            pk = new_pk("notesection")
            conn.execute(
                """
                INSERT INTO note_concept_sections(
                    section_pk, note_run_pk, concept_pk, concept_id, concept_class,
                    display_name_en, display_name_ko, section_order, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pk, note_run_pk, concept_pk, row["concept_id"], row["concept_class"],
                    row["display_name"], ko, int(section_order), now,
                ),
            )
            created = conn.execute(
                "SELECT * FROM note_concept_sections WHERE section_pk = ?", (pk,)
            ).fetchone()
            assert created is not None
            return _row_to_note_concept_section(created)

    def add_note_summary_unit(
        self,
        *,
        note_run_pk: str,
        section_pk: str,
        pair_id: str,
        language: str,
        unit_type: str,
        position: int,
        text: str,
    ) -> NoteSummaryUnit:
        pair = pair_id.strip()
        lang = language.strip().upper()
        kind = unit_type.strip().upper()
        content = text.strip()
        if not pair or not content:
            raise ValueError("Summary pair_id and text are required")
        if lang not in {"EN", "KO"}:
            raise ValueError("Summary language must be EN or KO")
        if kind not in {"BULLET", "STEP"}:
            raise ValueError("Summary unit_type must be BULLET or STEP")
        if int(position) <= 0:
            raise ValueError("Summary position must be positive")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT nr.status, s.note_run_pk AS section_run_pk
                FROM note_generation_runs nr
                JOIN note_concept_sections s ON s.section_pk = ?
                WHERE nr.note_run_pk = ?
                """,
                (section_pk, note_run_pk),
            ).fetchone()
            if row is None:
                raise KeyError("Note run or section was not found")
            if row["status"] != "PREPARED":
                raise ValueError("Summary units may be created only while run is PREPARED")
            if row["section_run_pk"] != note_run_pk:
                raise ValueError("Section belongs to a different note run")
            pk = new_pk("notesummary")
            conn.execute(
                """
                INSERT INTO note_summary_units(
                    summary_unit_pk, note_run_pk, section_pk, pair_id,
                    language, unit_type, position, text, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (pk, note_run_pk, section_pk, pair, lang, kind, int(position), content, now),
            )
            created = conn.execute(
                "SELECT * FROM note_summary_units WHERE summary_unit_pk = ?", (pk,)
            ).fetchone()
            assert created is not None
            return _row_to_note_summary_unit(created)

    def add_note_summary_unit_claim(
        self,
        *,
        note_run_pk: str,
        summary_unit_pk: str,
        claim_pk: str,
    ) -> NoteSummaryUnitClaim:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT nr.status, nr.grouping_run_pk, nr.claim_run_pk,
                       u.note_run_pk AS unit_run_pk, s.concept_pk,
                       ac.run_pk AS atomic_claim_run_pk,
                       gm.membership_pk
                FROM note_generation_runs nr
                JOIN note_summary_units u ON u.summary_unit_pk = ?
                JOIN note_concept_sections s ON s.section_pk = u.section_pk
                JOIN atomic_claims ac ON ac.claim_pk = ?
                LEFT JOIN concept_group_memberships gm
                  ON gm.grouping_run_pk = nr.grouping_run_pk
                 AND gm.concept_pk = s.concept_pk
                 AND gm.claim_pk = ac.claim_pk
                WHERE nr.note_run_pk = ?
                """,
                (summary_unit_pk, claim_pk, note_run_pk),
            ).fetchone()
            if row is None:
                raise KeyError("Note run, summary unit, or atomic claim was not found")
            if row["status"] != "PREPARED":
                raise ValueError("Summary support may be added only while run is PREPARED")
            if row["unit_run_pk"] != note_run_pk or row["atomic_claim_run_pk"] != row["claim_run_pk"]:
                raise ValueError("Summary support belongs to a different note/claim run")
            if row["membership_pk"] is None:
                raise ValueError("Summary support claim must belong to the section concept group")
            pk = new_pk("notesupport")
            conn.execute(
                """
                INSERT INTO note_summary_unit_claims(
                    link_pk, note_run_pk, summary_unit_pk, claim_pk, created_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (pk, note_run_pk, summary_unit_pk, claim_pk, now),
            )
            created = conn.execute(
                "SELECT * FROM note_summary_unit_claims WHERE link_pk = ?", (pk,)
            ).fetchone()
            assert created is not None
            return _row_to_note_summary_unit_claim(created)

    def add_note_claim_coverage(
        self,
        *,
        note_run_pk: str,
        section_pk: str,
        claim_pk: str,
        coverage_status: str,
        reason: str | None = None,
    ) -> NoteClaimCoverage:
        status = coverage_status.strip().upper()
        if status not in {"USED_IN_SUMMARY", "SUPPORTING_ONLY", "REDUNDANT"}:
            raise ValueError(f"Unsupported note coverage status: {coverage_status}")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT nr.status, nr.grouping_run_pk, nr.claim_run_pk,
                       s.note_run_pk AS section_run_pk, s.concept_pk,
                       ac.run_pk AS atomic_claim_run_pk,
                       gm.membership_pk
                FROM note_generation_runs nr
                JOIN note_concept_sections s ON s.section_pk = ?
                JOIN atomic_claims ac ON ac.claim_pk = ?
                LEFT JOIN concept_group_memberships gm
                  ON gm.grouping_run_pk = nr.grouping_run_pk
                 AND gm.concept_pk = s.concept_pk
                 AND gm.claim_pk = ac.claim_pk
                WHERE nr.note_run_pk = ?
                """,
                (section_pk, claim_pk, note_run_pk),
            ).fetchone()
            if row is None:
                raise KeyError("Note run, section, or atomic claim was not found")
            if row["status"] != "PREPARED":
                raise ValueError("Claim coverage may be added only while run is PREPARED")
            if row["section_run_pk"] != note_run_pk or row["atomic_claim_run_pk"] != row["claim_run_pk"]:
                raise ValueError("Coverage belongs to a different note/claim run")
            if row["membership_pk"] is None:
                raise ValueError("Coverage claim must belong to the section concept group")
            pk = new_pk("notecoverage")
            conn.execute(
                """
                INSERT INTO note_claim_coverage(
                    coverage_pk, note_run_pk, section_pk, claim_pk,
                    coverage_status, reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (pk, note_run_pk, section_pk, claim_pk, status, reason, now),
            )
            created = conn.execute(
                "SELECT * FROM note_claim_coverage WHERE coverage_pk = ?", (pk,)
            ).fetchone()
            assert created is not None
            return _row_to_note_claim_coverage(created)

    def add_note_ai_enrichment(
        self,
        *,
        note_run_pk: str,
        section_pk: str,
        position: int,
        text: str,
        basis_type: str = "AI_GENERAL_KNOWLEDGE",
    ) -> NoteAIEnrichment:
        content = text.strip()
        basis = basis_type.strip().upper()
        if not content:
            raise ValueError("AI enrichment text is required")
        if basis != "AI_GENERAL_KNOWLEDGE":
            raise ValueError("Stage 9.1 supports only AI_GENERAL_KNOWLEDGE enrichment basis")
        if int(position) <= 0:
            raise ValueError("AI enrichment position must be positive")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT nr.status, s.note_run_pk AS section_run_pk, s.concept_class
                FROM note_generation_runs nr
                JOIN note_concept_sections s ON s.section_pk = ?
                WHERE nr.note_run_pk = ?
                """,
                (section_pk, note_run_pk),
            ).fetchone()
            if row is None:
                raise KeyError("Note run or section was not found")
            if row["status"] != "PREPARED":
                raise ValueError("AI enrichment may be added only while run is PREPARED")
            if row["section_run_pk"] != note_run_pk:
                raise ValueError("Section belongs to a different note run")
            if row["concept_class"] not in {"ACADEMIC", "LAB_PROCEDURE"}:
                raise ValueError("AI enrichment is not allowed for ADMINISTRATIVE/OTHER sections")
            pk = new_pk("noteenrich")
            conn.execute(
                """
                INSERT INTO note_ai_enrichments(
                    enrichment_pk, note_run_pk, section_pk, position,
                    language, text, basis_type, created_at
                ) VALUES (?, ?, ?, ?, 'KO', ?, ?, ?)
                """,
                (pk, note_run_pk, section_pk, int(position), content, basis, now),
            )
            created = conn.execute(
                "SELECT * FROM note_ai_enrichments WHERE enrichment_pk = ?", (pk,)
            ).fetchone()
            assert created is not None
            return _row_to_note_ai_enrichment(created)

    def _validate_note_generation_run_conn(self, conn: sqlite3.Connection, note_run_pk: str) -> dict[str, int]:
        run = conn.execute(
            "SELECT * FROM note_generation_runs WHERE note_run_pk = ?", (note_run_pk,)
        ).fetchone()
        if run is None:
            raise KeyError(f"Note generation run not found: {note_run_pk}")
        source_groups = conn.execute(
            "SELECT COUNT(*) AS n FROM concept_groups WHERE grouping_run_pk = ?",
            (run["grouping_run_pk"],),
        ).fetchone()["n"]
        sections = conn.execute(
            "SELECT COUNT(*) AS n FROM note_concept_sections WHERE note_run_pk = ?",
            (note_run_pk,),
        ).fetchone()["n"]
        missing_sections = conn.execute(
            """
            SELECT COUNT(*) AS n
            FROM concept_groups cg
            LEFT JOIN note_concept_sections s
              ON s.concept_pk = cg.concept_pk AND s.note_run_pk = ?
            WHERE cg.grouping_run_pk = ? AND s.section_pk IS NULL
            """,
            (note_run_pk, run["grouping_run_pk"]),
        ).fetchone()["n"]
        if source_groups <= 0 or sections != source_groups or missing_sections:
            raise ValueError(
                f"Note draft must create exactly one section per concept group: groups={source_groups}, sections={sections}, missing={missing_sections}"
            )

        source_claims = conn.execute(
            "SELECT COUNT(*) AS n FROM atomic_claims WHERE run_pk = ?", (run["claim_run_pk"],)
        ).fetchone()["n"]
        coverage_count = conn.execute(
            "SELECT COUNT(*) AS n FROM note_claim_coverage WHERE note_run_pk = ?", (note_run_pk,)
        ).fetchone()["n"]
        if source_claims <= 0 or coverage_count != source_claims:
            raise ValueError(
                f"Note draft must cover every source claim exactly once: claims={source_claims}, coverage={coverage_count}"
            )

        section_rows = conn.execute(
            "SELECT section_pk, concept_class FROM note_concept_sections WHERE note_run_pk = ?",
            (note_run_pk,),
        ).fetchall()
        pair_count = 0
        for section in section_rows:
            units = conn.execute(
                """
                SELECT summary_unit_pk, pair_id, language, unit_type
                FROM note_summary_units
                WHERE section_pk = ?
                ORDER BY pair_id, language
                """,
                (section["section_pk"],),
            ).fetchall()
            if not units:
                raise ValueError("Every note section must contain at least one bilingual summary pair")
            pairs: dict[str, list[sqlite3.Row]] = {}
            for unit in units:
                pairs.setdefault(unit["pair_id"], []).append(unit)
            pair_count += len(pairs)
            for pair_id, members in pairs.items():
                if {m["language"] for m in members} != {"EN", "KO"} or len(members) != 2:
                    raise ValueError(f"Summary pair {pair_id} must contain exactly one EN and one KO unit")
                if len({m["unit_type"] for m in members}) != 1:
                    raise ValueError(f"Summary pair {pair_id} must use the same unit_type in EN and KO")
                support_sets = []
                for unit in members:
                    rows = conn.execute(
                        "SELECT claim_pk FROM note_summary_unit_claims WHERE summary_unit_pk = ? ORDER BY claim_pk",
                        (unit["summary_unit_pk"],),
                    ).fetchall()
                    claims = tuple(r["claim_pk"] for r in rows)
                    if not claims:
                        raise ValueError(f"Every EN/KO summary unit requires at least one supporting atomic claim: {pair_id}")
                    support_sets.append(claims)
                if support_sets[0] != support_sets[1]:
                    raise ValueError(f"EN/KO summary pair {pair_id} must reference the same supporting claims")

            enrichment_count = conn.execute(
                "SELECT COUNT(*) AS n FROM note_ai_enrichments WHERE section_pk = ?",
                (section["section_pk"],),
            ).fetchone()["n"]
            if section["concept_class"] == "ACADEMIC" and enrichment_count <= 0:
                raise ValueError("Every ACADEMIC section requires at least one Korean AI enrichment")
            if section["concept_class"] in {"ADMINISTRATIVE", "OTHER"} and enrichment_count:
                raise ValueError("ADMINISTRATIVE/OTHER sections cannot contain AI enrichment")

        mapped_claims = {
            row["claim_pk"]
            for row in conn.execute(
                "SELECT DISTINCT claim_pk FROM note_summary_unit_claims WHERE note_run_pk = ?",
                (note_run_pk,),
            ).fetchall()
        }
        used_claims = {
            row["claim_pk"]
            for row in conn.execute(
                """
                SELECT claim_pk FROM note_claim_coverage
                WHERE note_run_pk = ? AND coverage_status = 'USED_IN_SUMMARY'
                """,
                (note_run_pk,),
            ).fetchall()
        }
        if mapped_claims != used_claims:
            raise ValueError("USED_IN_SUMMARY coverage must exactly match claims referenced by summary units")

        return {
            "section_count": sections,
            "claim_count": source_claims,
            "coverage_count": coverage_count,
            "summary_pair_count": pair_count,
        }

    def validate_note_generation_run(self, note_run_pk: str) -> dict[str, int]:
        conn = open_connection(self.db_path)
        try:
            return self._validate_note_generation_run_conn(conn, note_run_pk)
        finally:
            conn.close()

    def finalize_note_generation_run(
        self,
        *,
        note_run_pk: str,
        artifact_path: str | Path,
        artifact_sha256: str,
        preview_path: str | Path,
        preview_sha256: str,
        model_run_pk: str | None = None,
    ) -> NoteGenerationRun:
        artifact = str(Path(artifact_path).resolve())
        preview = str(Path(preview_path).resolve())
        artifact_sha = artifact_sha256.strip().lower()
        preview_sha = preview_sha256.strip().lower()
        for value, field in ((artifact_sha, "artifact_sha256"), (preview_sha, "preview_sha256")):
            if len(value) != 64 or any(ch not in "0123456789abcdef" for ch in value):
                raise ValueError(f"{field} must be SHA-256")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            run = conn.execute(
                "SELECT * FROM note_generation_runs WHERE note_run_pk = ?", (note_run_pk,)
            ).fetchone()
            if run is None:
                raise KeyError(f"Note generation run not found: {note_run_pk}")
            if run["status"] == "COMPLETED":
                return _row_to_note_generation_run(run)
            if run["status"] != "PREPARED":
                raise ValueError(f"Cannot finalize note run from {run['status']}")
            self._validate_note_generation_run_conn(conn, note_run_pk)
            if model_run_pk is not None:
                model = conn.execute(
                    "SELECT lecture_pk FROM model_runs WHERE model_run_pk = ?", (model_run_pk,)
                ).fetchone()
                if model is None:
                    raise KeyError(f"Model run not found: {model_run_pk}")
                if model["lecture_pk"] not in {None, run["lecture_pk"]}:
                    raise ValueError("Model run belongs to a different lecture")
            conn.execute(
                """
                UPDATE note_generation_runs
                SET model_run_pk = ?, status = 'COMPLETED', artifact_path = ?,
                    artifact_sha256 = ?, preview_path = ?, preview_sha256 = ?, completed_at = ?
                WHERE note_run_pk = ?
                """,
                (model_run_pk, artifact, artifact_sha, preview, preview_sha, now, note_run_pk),
            )
            updated = conn.execute(
                "SELECT * FROM note_generation_runs WHERE note_run_pk = ?", (note_run_pk,)
            ).fetchone()
            assert updated is not None
            return _row_to_note_generation_run(updated)

    def list_note_concept_sections(self, note_run_pk: str) -> list[NoteConceptSection]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM note_concept_sections WHERE note_run_pk = ? ORDER BY section_order, section_pk",
                (note_run_pk,),
            ).fetchall()
            return [_row_to_note_concept_section(row) for row in rows]
        finally:
            conn.close()

    def list_note_summary_units(self, note_run_pk: str) -> list[NoteSummaryUnit]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT u.* FROM note_summary_units u
                JOIN note_concept_sections s ON s.section_pk = u.section_pk
                WHERE u.note_run_pk = ?
                ORDER BY s.section_order, u.position, u.language, u.summary_unit_pk
                """,
                (note_run_pk,),
            ).fetchall()
            return [_row_to_note_summary_unit(row) for row in rows]
        finally:
            conn.close()

    def list_note_summary_unit_claims(self, note_run_pk: str) -> list[NoteSummaryUnitClaim]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM note_summary_unit_claims WHERE note_run_pk = ? ORDER BY summary_unit_pk, claim_pk",
                (note_run_pk,),
            ).fetchall()
            return [_row_to_note_summary_unit_claim(row) for row in rows]
        finally:
            conn.close()

    def list_note_claim_coverage(self, note_run_pk: str) -> list[NoteClaimCoverage]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM note_claim_coverage WHERE note_run_pk = ? ORDER BY section_pk, claim_pk",
                (note_run_pk,),
            ).fetchall()
            return [_row_to_note_claim_coverage(row) for row in rows]
        finally:
            conn.close()

    def list_note_ai_enrichments(self, note_run_pk: str) -> list[NoteAIEnrichment]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM note_ai_enrichments WHERE note_run_pk = ? ORDER BY section_pk, position",
                (note_run_pk,),
            ).fetchall()
            return [_row_to_note_ai_enrichment(row) for row in rows]
        finally:
            conn.close()


    # ------------------------------------------------------------------
    # Stage 10.1 independent verification foundation
    # ------------------------------------------------------------------
    def create_verification_run(
        self,
        *,
        lecture_pk: str,
        canonical_pk: str,
        claim_run_pk: str,
        grouping_run_pk: str,
        note_run_pk: str,
        canonical_sha256: str,
        claim_snapshot_sha256: str,
        grouping_artifact_sha256: str,
        note_artifact_sha256: str,
        note_preview_sha256: str,
        contract_version: str,
        verifier_version: str,
        input_hash: str,
        provider: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        prompt_version: str | None = None,
        prompt_sha256: str | None = None,
        output_schema_sha256: str | None = None,
    ) -> tuple[VerificationRun, bool]:
        def sha(value: str, field: str) -> str:
            normalized = value.strip().lower()
            if len(normalized) != 64 or any(ch not in "0123456789abcdef" for ch in normalized):
                raise ValueError(f"{field} must be SHA-256")
            return normalized

        canonical_hash = sha(canonical_sha256, "canonical_sha256")
        claim_hash = sha(claim_snapshot_sha256, "claim_snapshot_sha256")
        grouping_hash = sha(grouping_artifact_sha256, "grouping_artifact_sha256")
        note_hash = sha(note_artifact_sha256, "note_artifact_sha256")
        preview_hash = sha(note_preview_sha256, "note_preview_sha256")
        identity = sha(input_hash, "input_hash")
        contract = contract_version.strip()
        verifier = verifier_version.strip()
        if not contract or not verifier:
            raise ValueError("Verification contract_version and verifier_version are required")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            source = conn.execute(
                """
                SELECT nr.*, gr.artifact_sha256 AS current_grouping_artifact_sha256
                FROM note_generation_runs nr
                JOIN concept_grouping_runs gr ON gr.grouping_run_pk = nr.grouping_run_pk
                WHERE nr.note_run_pk = ? AND nr.lecture_pk = ?
                """,
                (note_run_pk, lecture_pk),
            ).fetchone()
            if source is None:
                raise KeyError("Completed Stage 9 note run was not found for the lecture")
            if source["status"] != "COMPLETED":
                raise ValueError("Stage 10 requires a COMPLETED Stage 9 note run")
            expected = {
                "canonical_pk": canonical_pk,
                "claim_run_pk": claim_run_pk,
                "grouping_run_pk": grouping_run_pk,
            }
            for field, value in expected.items():
                if source[field] != value:
                    raise ValueError(f"Stage 9 note run is pinned to a different {field}")
            if source["canonical_sha256"].lower() != canonical_hash:
                raise ValueError("Canonical SHA-256 differs from Stage 9 provenance")
            if source["claim_snapshot_sha256"].lower() != claim_hash:
                raise ValueError("Claim snapshot SHA-256 differs from Stage 9 provenance")
            if source["grouping_artifact_sha256"].lower() != grouping_hash:
                raise ValueError("Grouping artifact SHA-256 differs from Stage 9 provenance")
            if not source["artifact_sha256"] or source["artifact_sha256"].lower() != note_hash:
                raise ValueError("Structured note artifact SHA-256 differs from completed Stage 9 run")
            if not source["preview_sha256"] or source["preview_sha256"].lower() != preview_hash:
                raise ValueError("Note preview SHA-256 differs from completed Stage 9 run")

            existing = conn.execute(
                """
                SELECT * FROM verification_runs
                WHERE note_run_pk = ? AND contract_version = ?
                  AND verifier_version = ? AND input_hash = ?
                """,
                (note_run_pk, contract, verifier, identity),
            ).fetchone()
            if existing is not None:
                row = _row_to_verification_run(existing)
                if (
                    row.canonical_pk != canonical_pk
                    or row.claim_run_pk != claim_run_pk
                    or row.grouping_run_pk != grouping_run_pk
                    or row.note_artifact_sha256 != note_hash
                    or row.note_preview_sha256 != preview_hash
                ):
                    raise ValueError("Existing verification-run identity has inconsistent provenance")
                return row, True

            pk = new_pk("verification")
            conn.execute(
                """
                INSERT INTO verification_runs(
                    verification_run_pk, lecture_pk, canonical_pk, claim_run_pk,
                    grouping_run_pk, note_run_pk, canonical_sha256,
                    claim_snapshot_sha256, grouping_artifact_sha256,
                    note_artifact_sha256, note_preview_sha256,
                    contract_version, verifier_version, input_hash,
                    provider, model, reasoning_effort, prompt_version,
                    prompt_sha256, output_schema_sha256, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PREPARED', ?)
                """,
                (
                    pk, lecture_pk, canonical_pk, claim_run_pk, grouping_run_pk, note_run_pk,
                    canonical_hash, claim_hash, grouping_hash, note_hash, preview_hash,
                    contract, verifier, identity, provider, model, reasoning_effort,
                    prompt_version, prompt_sha256, output_schema_sha256, now,
                ),
            )
            created = conn.execute(
                "SELECT * FROM verification_runs WHERE verification_run_pk = ?", (pk,)
            ).fetchone()
            assert created is not None
            return _row_to_verification_run(created), False

    def get_verification_run(self, verification_run_pk: str) -> VerificationRun | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM verification_runs WHERE verification_run_pk = ?",
                (verification_run_pk,),
            ).fetchone()
            return None if row is None else _row_to_verification_run(row)
        finally:
            conn.close()

    def _resolve_verification_target_conn(
        self,
        conn: sqlite3.Connection,
        *,
        run: sqlite3.Row,
        target_type: str,
        target_pk: str,
        dimension: str,
    ) -> str | None:
        allowed = {
            "CLAIM_GROUNDING": {"ATOMIC_CLAIM"},
            "SUMMARY_GROUNDING": {"SUMMARY_UNIT"},
            "TRANSLATION_ALIGNMENT": {"SUMMARY_PAIR"},
            "RESOURCE_CONSISTENCY": {"ATOMIC_CLAIM", "SUMMARY_UNIT", "CONCEPT_SECTION"},
            "AI_ENRICHMENT_VERIFICATION": {"AI_ENRICHMENT"},
        }
        if dimension not in allowed or target_type not in allowed[dimension]:
            raise ValueError(f"{dimension} cannot target {target_type}")

        if target_type == "ATOMIC_CLAIM":
            row = conn.execute(
                """
                SELECT ac.claim_pk, s.section_pk
                FROM atomic_claims ac
                JOIN concept_group_memberships gm
                  ON gm.claim_pk = ac.claim_pk AND gm.grouping_run_pk = ?
                JOIN note_concept_sections s
                  ON s.concept_pk = gm.concept_pk AND s.note_run_pk = ?
                WHERE ac.claim_pk = ? AND ac.run_pk = ?
                """,
                (run["grouping_run_pk"], run["note_run_pk"], target_pk, run["claim_run_pk"]),
            ).fetchone()
            if row is None:
                raise ValueError("Atomic-claim verification target is outside the pinned note source")
            return row["section_pk"]

        if target_type == "SUMMARY_UNIT":
            row = conn.execute(
                """
                SELECT u.section_pk, u.language
                FROM note_summary_units u
                WHERE u.summary_unit_pk = ? AND u.note_run_pk = ?
                """,
                (target_pk, run["note_run_pk"]),
            ).fetchone()
            if row is None:
                raise ValueError("Summary-unit verification target is outside the pinned note run")
            if dimension == "SUMMARY_GROUNDING" and row["language"] != "EN":
                raise ValueError("Stage 10.1 SUMMARY_GROUNDING targets the English unit of each bilingual pair")
            return row["section_pk"]

        if target_type == "SUMMARY_PAIR":
            if "::" not in target_pk:
                raise ValueError("SUMMARY_PAIR target_pk must be '<section_pk>::<pair_id>'")
            section_pk, pair_id = target_pk.split("::", 1)
            rows = conn.execute(
                """
                SELECT language FROM note_summary_units
                WHERE note_run_pk = ? AND section_pk = ? AND pair_id = ?
                ORDER BY language
                """,
                (run["note_run_pk"], section_pk, pair_id),
            ).fetchall()
            if [row["language"] for row in rows] != ["EN", "KO"]:
                raise ValueError("SUMMARY_PAIR target must identify exactly one EN/KO pair in the note run")
            return section_pk

        if target_type == "AI_ENRICHMENT":
            row = conn.execute(
                """
                SELECT section_pk FROM note_ai_enrichments
                WHERE enrichment_pk = ? AND note_run_pk = ?
                """,
                (target_pk, run["note_run_pk"]),
            ).fetchone()
            if row is None:
                raise ValueError("AI-enrichment verification target is outside the pinned note run")
            return row["section_pk"]

        if target_type == "CONCEPT_SECTION":
            row = conn.execute(
                "SELECT section_pk FROM note_concept_sections WHERE section_pk = ? AND note_run_pk = ?",
                (target_pk, run["note_run_pk"]),
            ).fetchone()
            if row is None:
                raise ValueError("Section verification target is outside the pinned note run")
            return row["section_pk"]
        raise AssertionError(target_type)

    def add_verification_result(
        self,
        *,
        verification_run_pk: str,
        target_type: str,
        target_pk: str,
        dimension: str,
        verdict: str,
        rationale: str,
        verification_basis: str,
    ) -> VerificationResult:
        target = target_type.strip().upper()
        dim = dimension.strip().upper()
        decision = verdict.strip().upper()
        basis = verification_basis.strip().upper()
        text = rationale.strip()
        if decision not in {"SUPPORTED", "PARTIALLY_SUPPORTED", "CONTRADICTED", "INSUFFICIENT_EVIDENCE"}:
            raise ValueError(f"Unsupported verification verdict: {verdict}")
        basis_by_dimension = {
            "CLAIM_GROUNDING": "CANONICAL_TRANSCRIPT",
            "SUMMARY_GROUNDING": "ATOMIC_CLAIMS",
            "TRANSLATION_ALIGNMENT": "BILINGUAL_ALIGNMENT",
            "RESOURCE_CONSISTENCY": "PRIMARY_RESOURCE",
            "AI_ENRICHMENT_VERIFICATION": "INDEPENDENT_MODEL_CHECK",
        }
        if dim not in basis_by_dimension:
            raise ValueError(f"Unsupported verification dimension: {dimension}")
        if basis != basis_by_dimension[dim]:
            raise ValueError(f"{dim} requires verification_basis={basis_by_dimension[dim]}")
        if not target_pk.strip() or not text:
            raise ValueError("Verification target_pk and rationale are required")
        severity = (
            "INFO"
            if decision == "SUPPORTED"
            or (dim == "RESOURCE_CONSISTENCY" and decision == "INSUFFICIENT_EVIDENCE")
            else "BLOCKING"
        )
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            run = conn.execute(
                "SELECT * FROM verification_runs WHERE verification_run_pk = ?",
                (verification_run_pk,),
            ).fetchone()
            if run is None:
                raise KeyError(f"Verification run not found: {verification_run_pk}")
            if run["status"] != "PREPARED":
                raise ValueError("Verification results may be added only while run is PREPARED")
            section_pk = self._resolve_verification_target_conn(
                conn,
                run=run,
                target_type=target,
                target_pk=target_pk.strip(),
                dimension=dim,
            )
            pk = new_pk("verificationresult")
            conn.execute(
                """
                INSERT INTO verification_results(
                    result_pk, verification_run_pk, section_pk, target_type,
                    target_pk, dimension, verdict, severity,
                    verification_basis, rationale, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pk, verification_run_pk, section_pk, target, target_pk.strip(), dim,
                    decision, severity, basis, text, now,
                ),
            )
            created = conn.execute(
                "SELECT * FROM verification_results WHERE result_pk = ?", (pk,)
            ).fetchone()
            assert created is not None
            return _row_to_verification_result(created)

    def add_verification_evidence(
        self,
        *,
        verification_run_pk: str,
        result_pk: str,
        evidence_role: str,
        source_type: str,
        claim_evidence_pk: str | None = None,
        claim_pk: str | None = None,
        summary_unit_pk: str | None = None,
        enrichment_pk: str | None = None,
        resource_pk: str | None = None,
        version_pk: str | None = None,
        block_pk: str | None = None,
        source_sha256: str | None = None,
        locator_json: str | None = None,
    ) -> VerificationEvidence:
        role = evidence_role.strip().upper()
        source = source_type.strip().upper()
        if role not in {"SUPPORTING", "CONFLICTING", "CONTEXT"}:
            raise ValueError(f"Unsupported verification evidence role: {evidence_role}")
        if source not in {"CANONICAL_TRANSCRIPT", "ATOMIC_CLAIM", "NOTE_SUMMARY_UNIT", "PRIMARY_RESOURCE_BLOCK", "AI_ENRICHMENT"}:
            raise ValueError(f"Unsupported verification evidence source_type: {source_type}")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            run = conn.execute(
                "SELECT * FROM verification_runs WHERE verification_run_pk = ?",
                (verification_run_pk,),
            ).fetchone()
            result = conn.execute(
                "SELECT * FROM verification_results WHERE result_pk = ? AND verification_run_pk = ?",
                (result_pk, verification_run_pk),
            ).fetchone()
            if run is None or result is None:
                raise KeyError("Verification run or result was not found")
            if run["status"] != "PREPARED":
                raise ValueError("Verification evidence may be added only while run is PREPARED")

            fields = {
                "claim_evidence_pk": claim_evidence_pk,
                "claim_pk": claim_pk,
                "summary_unit_pk": summary_unit_pk,
                "enrichment_pk": enrichment_pk,
                "resource_pk": resource_pk,
                "version_pk": version_pk,
                "block_pk": block_pk,
            }
            required_field = {
                "CANONICAL_TRANSCRIPT": "claim_evidence_pk",
                "ATOMIC_CLAIM": "claim_pk",
                "NOTE_SUMMARY_UNIT": "summary_unit_pk",
                "AI_ENRICHMENT": "enrichment_pk",
            }.get(source)
            if required_field:
                if not fields[required_field] or sum(value is not None for value in fields.values()) != 1:
                    raise ValueError(f"{source} evidence requires only {required_field}")
            elif source == "PRIMARY_RESOURCE_BLOCK":
                if not resource_pk or not version_pk or not block_pk:
                    raise ValueError("PRIMARY_RESOURCE_BLOCK evidence requires resource_pk/version_pk/block_pk")
                if any(value is not None for key, value in fields.items() if key not in {"resource_pk", "version_pk", "block_pk"}):
                    raise ValueError("PRIMARY_RESOURCE_BLOCK cannot mix non-resource evidence identifiers")

            if source == "CANONICAL_TRANSCRIPT":
                ev = conn.execute(
                    """
                    SELECT e.*, ac.run_pk AS claim_run_pk
                    FROM claim_evidence_spans e
                    JOIN atomic_claims ac ON ac.claim_pk = e.claim_pk
                    WHERE e.evidence_pk = ?
                    """,
                    (claim_evidence_pk,),
                ).fetchone()
                if ev is None or ev["claim_run_pk"] != run["claim_run_pk"] or ev["source_type"] != "CANONICAL_TRANSCRIPT":
                    raise ValueError("Canonical verification evidence is outside the pinned claim run")
                if result["dimension"] == "CLAIM_GROUNDING" and ev["claim_pk"] != result["target_pk"]:
                    raise ValueError("CLAIM_GROUNDING Canonical evidence must belong to the target atomic claim")
            elif source == "ATOMIC_CLAIM":
                claim = conn.execute(
                    "SELECT run_pk FROM atomic_claims WHERE claim_pk = ?", (claim_pk,)
                ).fetchone()
                if claim is None or claim["run_pk"] != run["claim_run_pk"]:
                    raise ValueError("Atomic-claim verification evidence is outside the pinned claim run")
                if result["dimension"] == "SUMMARY_GROUNDING":
                    linked = conn.execute(
                        """
                        SELECT 1 FROM note_summary_unit_claims
                        WHERE note_run_pk = ? AND summary_unit_pk = ? AND claim_pk = ?
                        """,
                        (run["note_run_pk"], result["target_pk"], claim_pk),
                    ).fetchone()
                    if linked is None:
                        raise ValueError("SUMMARY_GROUNDING evidence must be an actual supporting claim for the target unit")
            elif source == "NOTE_SUMMARY_UNIT":
                unit = conn.execute(
                    "SELECT section_pk, pair_id FROM note_summary_units WHERE summary_unit_pk = ? AND note_run_pk = ?",
                    (summary_unit_pk, run["note_run_pk"]),
                ).fetchone()
                if unit is None:
                    raise ValueError("Summary-unit evidence is outside the pinned note run")
                if result["dimension"] == "TRANSLATION_ALIGNMENT":
                    expected = f"{unit['section_pk']}::{unit['pair_id']}"
                    if expected != result["target_pk"]:
                        raise ValueError("TRANSLATION_ALIGNMENT evidence must belong to the target EN/KO pair")
            elif source == "AI_ENRICHMENT":
                item = conn.execute(
                    "SELECT note_run_pk FROM note_ai_enrichments WHERE enrichment_pk = ?",
                    (enrichment_pk,),
                ).fetchone()
                if item is None or item["note_run_pk"] != run["note_run_pk"]:
                    raise ValueError("AI-enrichment evidence is outside the pinned note run")
                if result["dimension"] == "AI_ENRICHMENT_VERIFICATION" and enrichment_pk != result["target_pk"]:
                    raise ValueError("AI verification evidence must identify the target enrichment")
            elif source == "PRIMARY_RESOURCE_BLOCK":
                block = conn.execute(
                    """
                    SELECT rb.resource_pk, rb.version_pk, rv.sha256
                    FROM resource_blocks rb
                    JOIN resource_versions rv ON rv.version_pk = rb.version_pk
                    WHERE rb.block_pk = ? AND rb.resource_pk = ? AND rb.version_pk = ?
                    """,
                    (block_pk, resource_pk, version_pk),
                ).fetchone()
                if block is None:
                    raise ValueError("PRIMARY resource block/version identifiers are inconsistent")
                binding = conn.execute(
                    """
                    SELECT 1 FROM lecture_resource_bindings
                    WHERE lecture_pk = ? AND resource_pk = ? AND version_pk = ? AND role = 'PRIMARY'
                    """,
                    (run["lecture_pk"], resource_pk, version_pk),
                ).fetchone()
                if binding is None:
                    raise ValueError("Resource verification evidence must use an exact PRIMARY-bound version")
                if source_sha256 is None:
                    source_sha256 = block["sha256"]
                elif source_sha256.lower() != block["sha256"].lower():
                    raise ValueError("PRIMARY resource source_sha256 mismatch")

            pk = new_pk("verificationevidence")
            conn.execute(
                """
                INSERT INTO verification_evidence(
                    evidence_pk, verification_run_pk, result_pk, evidence_role, source_type,
                    claim_evidence_pk, claim_pk, summary_unit_pk, enrichment_pk,
                    resource_pk, version_pk, block_pk, source_sha256, locator_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pk, verification_run_pk, result_pk, role, source,
                    claim_evidence_pk, claim_pk, summary_unit_pk, enrichment_pk,
                    resource_pk, version_pk, block_pk, source_sha256, locator_json, now,
                ),
            )
            created = conn.execute(
                "SELECT * FROM verification_evidence WHERE evidence_pk = ?", (pk,)
            ).fetchone()
            assert created is not None
            return _row_to_verification_evidence(created)

    def _validate_verification_run_conn(self, conn: sqlite3.Connection, verification_run_pk: str) -> dict[str, int]:
        run = conn.execute(
            "SELECT * FROM verification_runs WHERE verification_run_pk = ?", (verification_run_pk,)
        ).fetchone()
        if run is None:
            raise KeyError(f"Verification run not found: {verification_run_pk}")

        claims = conn.execute(
            "SELECT claim_pk FROM atomic_claims WHERE run_pk = ? ORDER BY claim_pk",
            (run["claim_run_pk"],),
        ).fetchall()
        en_units = conn.execute(
            "SELECT summary_unit_pk FROM note_summary_units WHERE note_run_pk = ? AND language = 'EN' ORDER BY summary_unit_pk",
            (run["note_run_pk"],),
        ).fetchall()
        pairs = conn.execute(
            """
            SELECT section_pk, pair_id, COUNT(*) AS n, GROUP_CONCAT(language, ',') AS langs
            FROM note_summary_units WHERE note_run_pk = ?
            GROUP BY section_pk, pair_id ORDER BY section_pk, pair_id
            """,
            (run["note_run_pk"],),
        ).fetchall()
        enrichments = conn.execute(
            "SELECT enrichment_pk FROM note_ai_enrichments WHERE note_run_pk = ? ORDER BY enrichment_pk",
            (run["note_run_pk"],),
        ).fetchall()

        expected = {
            "CLAIM_GROUNDING": {row["claim_pk"] for row in claims},
            "SUMMARY_GROUNDING": {row["summary_unit_pk"] for row in en_units},
            "TRANSLATION_ALIGNMENT": {f"{row['section_pk']}::{row['pair_id']}" for row in pairs},
            "AI_ENRICHMENT_VERIFICATION": {row["enrichment_pk"] for row in enrichments},
        }
        actual = {
            dim: {
                row["target_pk"]
                for row in conn.execute(
                    "SELECT target_pk FROM verification_results WHERE verification_run_pk = ? AND dimension = ?",
                    (verification_run_pk, dim),
                ).fetchall()
            }
            for dim in expected
        }
        for dim, targets in expected.items():
            if actual[dim] != targets:
                missing = sorted(targets - actual[dim])
                extra = sorted(actual[dim] - targets)
                raise ValueError(f"Incomplete {dim} verification coverage: missing={missing}, extra={extra}")

        results = conn.execute(
            "SELECT * FROM verification_results WHERE verification_run_pk = ? ORDER BY result_pk",
            (verification_run_pk,),
        ).fetchall()
        evidence_count = 0
        for result in results:
            evidence = conn.execute(
                "SELECT * FROM verification_evidence WHERE result_pk = ? ORDER BY evidence_pk",
                (result["result_pk"],),
            ).fetchall()
            evidence_count += len(evidence)
            source_types = {row["source_type"] for row in evidence}
            if result["dimension"] == "CLAIM_GROUNDING":
                actual_evidence = {
                    row["claim_evidence_pk"] for row in evidence
                    if row["source_type"] == "CANONICAL_TRANSCRIPT"
                }
                expected_evidence = {
                    row["evidence_pk"]
                    for row in conn.execute(
                        """
                        SELECT evidence_pk FROM claim_evidence_spans
                        WHERE claim_pk = ? AND source_type = 'CANONICAL_TRANSCRIPT'
                          AND evidence_role = 'CLAIM_SUPPORT'
                        """,
                        (result["target_pk"],),
                    ).fetchall()
                }
                if not expected_evidence or actual_evidence != expected_evidence:
                    raise ValueError("CLAIM_GROUNDING must reference the exact Canonical CLAIM_SUPPORT evidence set")
            elif result["dimension"] == "SUMMARY_GROUNDING":
                actual_claims = {
                    row["claim_pk"] for row in evidence if row["source_type"] == "ATOMIC_CLAIM"
                }
                expected_claims = {
                    row["claim_pk"]
                    for row in conn.execute(
                        "SELECT claim_pk FROM note_summary_unit_claims WHERE summary_unit_pk = ?",
                        (result["target_pk"],),
                    ).fetchall()
                }
                if not expected_claims or actual_claims != expected_claims:
                    raise ValueError("SUMMARY_GROUNDING must reference the exact supporting atomic-claim set")
            elif result["dimension"] == "TRANSLATION_ALIGNMENT":
                section_pk, pair_id = result["target_pk"].split("::", 1)
                actual_units = {
                    row["summary_unit_pk"] for row in evidence
                    if row["source_type"] == "NOTE_SUMMARY_UNIT"
                }
                expected_units = {
                    row["summary_unit_pk"]
                    for row in conn.execute(
                        """
                        SELECT summary_unit_pk FROM note_summary_units
                        WHERE note_run_pk = ? AND section_pk = ? AND pair_id = ?
                        """,
                        (run["note_run_pk"], section_pk, pair_id),
                    ).fetchall()
                }
                if len(expected_units) != 2 or actual_units != expected_units:
                    raise ValueError("TRANSLATION_ALIGNMENT requires the exact EN/KO summary-unit pair")
            elif result["dimension"] == "AI_ENRICHMENT_VERIFICATION":
                actual_ai = {
                    row["enrichment_pk"] for row in evidence
                    if row["source_type"] == "AI_ENRICHMENT"
                }
                if actual_ai != {result["target_pk"]}:
                    raise ValueError("AI_ENRICHMENT_VERIFICATION requires exactly the target AI enrichment")
            elif result["dimension"] == "RESOURCE_CONSISTENCY":
                if "PRIMARY_RESOURCE_BLOCK" not in source_types:
                    raise ValueError("RESOURCE_CONSISTENCY requires exact PRIMARY resource-block evidence")
                if not ({"ATOMIC_CLAIM", "NOTE_SUMMARY_UNIT"} & source_types):
                    raise ValueError("RESOURCE_CONSISTENCY also requires a lecture-derived claim/summary evidence source")

        return {
            "claim_count": len(claims),
            "summary_unit_count": len(en_units),
            "summary_pair_count": len(pairs),
            "ai_enrichment_count": len(enrichments),
            "result_count": len(results),
            "evidence_count": evidence_count,
        }

    def validate_verification_run(self, verification_run_pk: str) -> dict[str, int]:
        conn = open_connection(self.db_path)
        try:
            return self._validate_verification_run_conn(conn, verification_run_pk)
        finally:
            conn.close()

    def replace_publication_gates(self, *, verification_run_pk: str, gates) -> list[PublicationGate]:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            run = conn.execute(
                "SELECT * FROM verification_runs WHERE verification_run_pk = ?", (verification_run_pk,)
            ).fetchone()
            if run is None:
                raise KeyError(f"Verification run not found: {verification_run_pk}")
            if run["status"] != "PREPARED":
                raise ValueError("Publication gates may be replaced only while verification run is PREPARED")
            self._validate_verification_run_conn(conn, verification_run_pk)
            old_gates = conn.execute(
                "SELECT gate_pk FROM publication_gates WHERE verification_run_pk = ?", (verification_run_pk,)
            ).fetchall()
            for row in old_gates:
                conn.execute("DELETE FROM publication_gate_blockers WHERE gate_pk = ?", (row["gate_pk"],))
            conn.execute("DELETE FROM publication_gates WHERE verification_run_pk = ?", (verification_run_pk,))

            created_pks = []
            for candidate in gates:
                target_type = str(candidate.target_type).strip().upper()
                status = str(candidate.gate_status).strip().upper()
                allowed = {
                    "NOTE": {"READY", "HOLD", "READY_WITH_HELD_SECTIONS"},
                    "CONCEPT_SECTION": {"READY", "HOLD"},
                    "SUMMARY_UNIT": {"READY", "HOLD"},
                    "AI_ENRICHMENT": {"READY", "OMIT"},
                }
                if target_type not in allowed or status not in allowed[target_type]:
                    raise ValueError(f"Unsupported publication gate: {target_type}/{status}")
                if target_type == "NOTE" and candidate.target_pk != run["note_run_pk"]:
                    raise ValueError("NOTE gate must target the pinned note run")
                if target_type == "CONCEPT_SECTION":
                    exists = conn.execute(
                        "SELECT 1 FROM note_concept_sections WHERE section_pk = ? AND note_run_pk = ?",
                        (candidate.target_pk, run["note_run_pk"]),
                    ).fetchone()
                    if exists is None:
                        raise ValueError("Section gate target is outside the pinned note run")
                if target_type == "SUMMARY_UNIT":
                    exists = conn.execute(
                        "SELECT 1 FROM note_summary_units WHERE summary_unit_pk = ? AND note_run_pk = ?",
                        (candidate.target_pk, run["note_run_pk"]),
                    ).fetchone()
                    if exists is None:
                        raise ValueError("Summary-unit gate target is outside the pinned note run")
                if target_type == "AI_ENRICHMENT":
                    exists = conn.execute(
                        "SELECT 1 FROM note_ai_enrichments WHERE enrichment_pk = ? AND note_run_pk = ?",
                        (candidate.target_pk, run["note_run_pk"]),
                    ).fetchone()
                    if exists is None:
                        raise ValueError("AI-enrichment gate target is outside the pinned note run")

                blockers = tuple(dict.fromkeys(candidate.blocker_result_pks))
                for result_pk in blockers:
                    result = conn.execute(
                        "SELECT verdict FROM verification_results WHERE result_pk = ? AND verification_run_pk = ?",
                        (result_pk, verification_run_pk),
                    ).fetchone()
                    if result is None:
                        raise ValueError("Gate blocker belongs to a different verification run")
                    if result["verdict"] == "SUPPORTED":
                        raise ValueError("SUPPORTED verification result cannot be a publication blocker")
                if status in {"HOLD", "OMIT", "READY_WITH_HELD_SECTIONS"} and not blockers:
                    raise ValueError(f"{status} gate requires at least one blocking verification result")
                if status == "READY" and blockers:
                    raise ValueError("READY gate cannot contain blocking verification results")

                gate_pk = new_pk("publicationgate")
                conn.execute(
                    """
                    INSERT INTO publication_gates(
                        gate_pk, verification_run_pk, target_type, target_pk,
                        gate_status, reason, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (gate_pk, verification_run_pk, target_type, candidate.target_pk, status, candidate.reason, now),
                )
                for result_pk in blockers:
                    conn.execute(
                        """
                        INSERT INTO publication_gate_blockers(blocker_pk, gate_pk, result_pk, created_at)
                        VALUES (?, ?, ?, ?)
                        """,
                        (new_pk("gateblocker"), gate_pk, result_pk, now),
                    )
                created_pks.append(gate_pk)
            rows = conn.execute(
                "SELECT * FROM publication_gates WHERE verification_run_pk = ? ORDER BY target_type, target_pk",
                (verification_run_pk,),
            ).fetchall()
            return [_row_to_publication_gate(row) for row in rows]

    def finalize_verification_run(
        self,
        *,
        verification_run_pk: str,
        report_path: str | Path,
        report_sha256: str,
        preview_path: str | Path,
        preview_sha256: str,
        gate_path: str | Path,
        gate_sha256: str,
        model_run_pk: str | None = None,
    ) -> VerificationRun:
        paths = [str(Path(value).resolve()) for value in (report_path, preview_path, gate_path)]
        hashes = []
        for value, field in (
            (report_sha256, "report_sha256"),
            (preview_sha256, "preview_sha256"),
            (gate_sha256, "gate_sha256"),
        ):
            normalized = value.strip().lower()
            if len(normalized) != 64 or any(ch not in "0123456789abcdef" for ch in normalized):
                raise ValueError(f"{field} must be SHA-256")
            hashes.append(normalized)
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            run = conn.execute(
                "SELECT * FROM verification_runs WHERE verification_run_pk = ?", (verification_run_pk,)
            ).fetchone()
            if run is None:
                raise KeyError(f"Verification run not found: {verification_run_pk}")
            if run["status"] == "COMPLETED":
                return _row_to_verification_run(run)
            if run["status"] != "PREPARED":
                raise ValueError(f"Cannot finalize verification run from {run['status']}")
            self._validate_verification_run_conn(conn, verification_run_pk)
            required = {
                "NOTE": 1,
                "CONCEPT_SECTION": conn.execute(
                    "SELECT COUNT(*) AS n FROM note_concept_sections WHERE note_run_pk = ?", (run["note_run_pk"],)
                ).fetchone()["n"],
                "SUMMARY_UNIT": conn.execute(
                    "SELECT COUNT(*) AS n FROM note_summary_units WHERE note_run_pk = ?", (run["note_run_pk"],)
                ).fetchone()["n"],
                "AI_ENRICHMENT": conn.execute(
                    "SELECT COUNT(*) AS n FROM note_ai_enrichments WHERE note_run_pk = ?", (run["note_run_pk"],)
                ).fetchone()["n"],
            }
            for target_type, count in required.items():
                actual = conn.execute(
                    "SELECT COUNT(*) AS n FROM publication_gates WHERE verification_run_pk = ? AND target_type = ?",
                    (verification_run_pk, target_type),
                ).fetchone()["n"]
                if actual != count:
                    raise ValueError(f"Publication gate coverage incomplete for {target_type}: expected={count}, actual={actual}")
            if model_run_pk is not None:
                model = conn.execute(
                    "SELECT lecture_pk FROM model_runs WHERE model_run_pk = ?", (model_run_pk,)
                ).fetchone()
                if model is None:
                    raise KeyError(f"Model run not found: {model_run_pk}")
                if model["lecture_pk"] not in {None, run["lecture_pk"]}:
                    raise ValueError("Model run belongs to a different lecture")
            conn.execute(
                """
                UPDATE verification_runs
                SET model_run_pk = ?, status = 'COMPLETED',
                    report_path = ?, report_sha256 = ?, preview_path = ?, preview_sha256 = ?,
                    gate_path = ?, gate_sha256 = ?, completed_at = ?
                WHERE verification_run_pk = ?
                """,
                (
                    model_run_pk, paths[0], hashes[0], paths[1], hashes[1],
                    paths[2], hashes[2], now, verification_run_pk,
                ),
            )
            updated = conn.execute(
                "SELECT * FROM verification_runs WHERE verification_run_pk = ?", (verification_run_pk,)
            ).fetchone()
            assert updated is not None
            return _row_to_verification_run(updated)

    def list_verification_results(self, verification_run_pk: str) -> list[VerificationResult]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM verification_results WHERE verification_run_pk = ? ORDER BY section_pk, dimension, target_pk",
                (verification_run_pk,),
            ).fetchall()
            return [_row_to_verification_result(row) for row in rows]
        finally:
            conn.close()

    def list_verification_evidence(self, verification_run_pk: str) -> list[VerificationEvidence]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM verification_evidence WHERE verification_run_pk = ? ORDER BY result_pk, evidence_pk",
                (verification_run_pk,),
            ).fetchall()
            return [_row_to_verification_evidence(row) for row in rows]
        finally:
            conn.close()

    def list_publication_gates(self, verification_run_pk: str) -> list[PublicationGate]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                "SELECT * FROM publication_gates WHERE verification_run_pk = ? ORDER BY target_type, target_pk",
                (verification_run_pk,),
            ).fetchall()
            return [_row_to_publication_gate(row) for row in rows]
        finally:
            conn.close()

    def list_publication_gate_blockers(self, verification_run_pk: str) -> list[PublicationGateBlocker]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT b.* FROM publication_gate_blockers b
                JOIN publication_gates g ON g.gate_pk = b.gate_pk
                WHERE g.verification_run_pk = ? ORDER BY b.gate_pk, b.result_pk
                """,
                (verification_run_pk,),
            ).fetchall()
            return [_row_to_publication_gate_blocker(row) for row in rows]
        finally:
            conn.close()
    # --- Stage 10.3 verification resolution ---------------------------------
    def create_verification_resolution_run(
        self, *, source_verification_run_pk: str, contract_version: str,
        planner_version: str, input_hash: str,
    ) -> tuple[VerificationResolutionRun, bool]:
        contract = contract_version.strip(); planner = planner_version.strip(); identity = input_hash.strip().lower()
        if not contract or not planner or len(identity) != 64:
            raise ValueError("Resolution contract/planner/input_hash are required")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            source = conn.execute("SELECT * FROM verification_runs WHERE verification_run_pk = ?", (source_verification_run_pk,)).fetchone()
            if source is None or source["status"] != "COMPLETED":
                raise ValueError("Resolution planning requires a COMPLETED verification run")
            existing = conn.execute(
                "SELECT * FROM verification_resolution_runs WHERE source_verification_run_pk = ? AND contract_version = ? AND planner_version = ? AND input_hash = ?",
                (source_verification_run_pk, contract, planner, identity),
            ).fetchone()
            if existing is not None:
                return _row_to_verification_resolution_run(existing), True
            pk = new_pk("resolutionrun")
            conn.execute(
                """INSERT INTO verification_resolution_runs(
                    resolution_run_pk, lecture_pk, source_verification_run_pk, source_note_run_pk,
                    contract_version, planner_version, input_hash, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'PLANNED', ?)""",
                (pk, source["lecture_pk"], source_verification_run_pk, source["note_run_pk"], contract, planner, identity, now),
            )
            row = conn.execute("SELECT * FROM verification_resolution_runs WHERE resolution_run_pk = ?", (pk,)).fetchone()
            return _row_to_verification_resolution_run(row), False

    def get_verification_resolution_run(self, resolution_run_pk: str) -> VerificationResolutionRun | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute("SELECT * FROM verification_resolution_runs WHERE resolution_run_pk = ?", (resolution_run_pk,)).fetchone()
            return None if row is None else _row_to_verification_resolution_run(row)
        finally:
            conn.close()

    def list_completed_resolution_ancestors(
        self, *, source_note_run_pk: str
    ) -> list[VerificationResolutionRun]:
        """Return completed ancestor runs, oldest first."""
        conn = open_connection(self.db_path)
        try:
            ancestors = []
            visited = set()
            note_pk = source_note_run_pk

            while True:
                rows = conn.execute(
                    """
                    SELECT *
                    FROM verification_resolution_runs
                    WHERE resolved_note_run_pk = ?
                      AND status = 'COMPLETED'
                    """,
                    (note_pk,),
                ).fetchall()

                if not rows:
                    break
                if len(rows) != 1:
                    raise ValueError(
                        "Ambiguous completed resolution ancestry"
                    )

                row = rows[0]
                run_pk = row["resolution_run_pk"]

                if run_pk in visited:
                    raise ValueError("Resolution ancestry cycle detected")

                visited.add(run_pk)
                ancestors.append(
                    _row_to_verification_resolution_run(row)
                )
                note_pk = row["source_note_run_pk"]

            ancestors.reverse()
            return ancestors
        finally:
            conn.close()

    def add_verification_resolution(
        self, *, resolution_run_pk: str, result_pk: str, action: str,
        requires_human: bool, rationale: str,
    ) -> VerificationResolution:
        allowed = {"REWRITE_SUMMARY_TO_EVIDENCE", "ADD_SUPPORTING_CLAIM", "REVISE_CLAIM_TO_EVIDENCE", "OMIT_AI_ENRICHMENT", "ACCEPT_RESOURCE_CONFLICT", "KEEP_HOLD"}
        action = action.strip().upper(); text = rationale.strip()
        if action not in allowed or not text:
            raise ValueError("Unsupported resolution action or empty rationale")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            run = conn.execute("SELECT * FROM verification_resolution_runs WHERE resolution_run_pk = ?", (resolution_run_pk,)).fetchone()
            if run is None or run["status"] not in {"PLANNED", "IN_REVIEW"}:
                raise ValueError("Resolution entries may be added only while run is PLANNED/IN_REVIEW")
            result = conn.execute(
                "SELECT * FROM verification_results WHERE result_pk = ? AND verification_run_pk = ?",
                (result_pk, run["source_verification_run_pk"]),
            ).fetchone()
            if result is None or result["severity"] != "BLOCKING":
                raise ValueError("Resolution must target a blocking result from the source verification run")
            pk = new_pk("resolution")
            conn.execute(
                """INSERT INTO verification_resolutions(
                    resolution_pk, resolution_run_pk, result_pk, section_pk, action, approval_state,
                    requires_human, rationale, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'AUTO_PROPOSED', ?, ?, ?, ?)""",
                (pk, resolution_run_pk, result_pk, result["section_pk"], action, int(bool(requires_human)), text, now, now),
            )
            conn.execute("UPDATE verification_resolution_runs SET status = 'IN_REVIEW' WHERE resolution_run_pk = ?", (resolution_run_pk,))
            row = conn.execute("SELECT * FROM verification_resolutions WHERE resolution_pk = ?", (pk,)).fetchone()
            return _row_to_verification_resolution(row)

    def get_verification_resolution(self, resolution_pk: str) -> VerificationResolution | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM verification_resolutions WHERE resolution_pk = ?",
                (resolution_pk,),
            ).fetchone()
            return None if row is None else _row_to_verification_resolution(row)
        finally:
            conn.close()

    def list_verification_resolutions(self, resolution_run_pk: str) -> list[VerificationResolution]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute("SELECT * FROM verification_resolutions WHERE resolution_run_pk = ? ORDER BY section_pk, result_pk", (resolution_run_pk,)).fetchall()
            return [_row_to_verification_resolution(r) for r in rows]
        finally:
            conn.close()

    def set_verification_resolution(
        self, *, resolution_pk: str, action: str | None = None, approval_state: str | None = None,
        replacement_text: str | None = None, replacement_text_ko: str | None = None,
        replacement_supporting_claim_pks: list[str] | tuple[str, ...] | None = None,
        omit_flag: bool | None = None, metadata_json: str = '{}',
    ) -> VerificationResolution:
        import json
        allowed_actions = {"REWRITE_SUMMARY_TO_EVIDENCE", "ADD_SUPPORTING_CLAIM", "REVISE_CLAIM_TO_EVIDENCE", "OMIT_AI_ENRICHMENT", "ACCEPT_RESOURCE_CONFLICT", "KEEP_HOLD"}
        allowed_states = {"HUMAN_APPROVED", "APPLIED", "REJECTED"}
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute("SELECT * FROM verification_resolutions WHERE resolution_pk = ?", (resolution_pk,)).fetchone()
            if row is None: raise KeyError(f"Resolution not found: {resolution_pk}")
            run = conn.execute("SELECT * FROM verification_resolution_runs WHERE resolution_run_pk = ?", (row["resolution_run_pk"],)).fetchone()
            if run["status"] == "COMPLETED": raise ValueError("Completed resolution run is immutable")
            chosen_action = (action or row["action"]).strip().upper()
            if chosen_action not in allowed_actions: raise ValueError("Unsupported resolution action")
            state = (approval_state or "HUMAN_APPROVED").strip().upper()
            if state not in allowed_states: raise ValueError("Unsupported approval state")
            conn.execute("UPDATE verification_resolutions SET action = ?, approval_state = ?, updated_at = ? WHERE resolution_pk = ?", (chosen_action, state, now, resolution_pk))
            if state != "REJECTED" and any(v is not None for v in (replacement_text, replacement_text_ko, replacement_supporting_claim_pks, omit_flag)):
                claims_json = None if replacement_supporting_claim_pks is None else json.dumps(list(dict.fromkeys(replacement_supporting_claim_pks)), sort_keys=True)
                target = conn.execute("SELECT target_type, target_pk FROM verification_results WHERE result_pk = ?", (row["result_pk"],)).fetchone()
                conn.execute("DELETE FROM verification_resolution_overrides WHERE resolution_pk = ?", (resolution_pk,))
                conn.execute(
                    """INSERT INTO verification_resolution_overrides(
                        override_pk, resolution_run_pk, resolution_pk, target_type, original_target_pk,
                        replacement_text, replacement_text_ko, replacement_supporting_claims_json, omit_flag, metadata_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (new_pk("resolutionoverride"), row["resolution_run_pk"], resolution_pk, target["target_type"], target["target_pk"],
                     replacement_text, replacement_text_ko, claims_json, int(bool(omit_flag)), metadata_json, now),
                )
            updated = conn.execute("SELECT * FROM verification_resolutions WHERE resolution_pk = ?", (resolution_pk,)).fetchone()
            return _row_to_verification_resolution(updated)

    def list_verification_resolution_overrides(self, resolution_run_pk: str) -> list[VerificationResolutionOverride]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute("SELECT * FROM verification_resolution_overrides WHERE resolution_run_pk = ? ORDER BY original_target_pk", (resolution_run_pk,)).fetchall()
            return [_row_to_verification_resolution_override(r) for r in rows]
        finally:
            conn.close()

    def set_verification_resolution_candidate(self, *, resolution_run_pk: str, resolved_note_run_pk: str) -> VerificationResolutionRun:
        with transaction(self.db_path) as conn:
            run = conn.execute("SELECT * FROM verification_resolution_runs WHERE resolution_run_pk = ?", (resolution_run_pk,)).fetchone()
            if run is None: raise KeyError(f"Resolution run not found: {resolution_run_pk}")
            if run["status"] == "COMPLETED": raise ValueError("Completed resolution run is immutable")
            note = conn.execute("SELECT status, lecture_pk FROM note_generation_runs WHERE note_run_pk = ?", (resolved_note_run_pk,)).fetchone()
            if note is None or note["status"] != "COMPLETED" or note["lecture_pk"] != run["lecture_pk"]:
                raise ValueError("Resolved note run must be COMPLETED and belong to the same lecture")
            conn.execute("UPDATE verification_resolution_runs SET resolved_note_run_pk = ?, status = 'READY_FOR_REVERIFY' WHERE resolution_run_pk = ?", (resolved_note_run_pk, resolution_run_pk))
            row = conn.execute("SELECT * FROM verification_resolution_runs WHERE resolution_run_pk = ?", (resolution_run_pk,)).fetchone()
            return _row_to_verification_resolution_run(row)

    def finalize_verification_resolution_run(
        self, *, resolution_run_pk: str, final_status: str, artifact_path: str | Path, artifact_sha256: str,
        report_path: str | Path, report_sha256: str, targeted_verification_run_pk: str | None = None,
    ) -> VerificationResolutionRun:
        allowed = {"READY", "READY_WITH_WARNINGS", "READY_WITH_HELD_SECTIONS", "HOLD"}
        if final_status not in allowed: raise ValueError("Unsupported final resolution status")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            run = conn.execute("SELECT * FROM verification_resolution_runs WHERE resolution_run_pk = ?", (resolution_run_pk,)).fetchone()
            if run is None: raise KeyError(f"Resolution run not found: {resolution_run_pk}")
            if targeted_verification_run_pk is not None:
                vr = conn.execute("SELECT status FROM verification_runs WHERE verification_run_pk = ?", (targeted_verification_run_pk,)).fetchone()
                if vr is None or vr["status"] != "COMPLETED": raise ValueError("Targeted verification run must be COMPLETED")
            conn.execute(
                """UPDATE verification_resolution_runs SET status='COMPLETED', final_status=?, artifact_path=?, artifact_sha256=?,
                   report_path=?, report_sha256=?, targeted_verification_run_pk=?, completed_at=? WHERE resolution_run_pk=?""",
                (final_status, str(Path(artifact_path).resolve()), artifact_sha256, str(Path(report_path).resolve()), report_sha256, targeted_verification_run_pk, now, resolution_run_pk),
            )
            row = conn.execute("SELECT * FROM verification_resolution_runs WHERE resolution_run_pk = ?", (resolution_run_pk,)).fetchone()
            return _row_to_verification_resolution_run(row)



    # --- Stage 11 Obsidian publication -------------------------------------
    def create_note_publication_run(
        self, *, lecture_pk: str, resolution_run_pk: str, resolved_note_run_pk: str,
        verification_run_pk: str, contract_version: str, renderer_version: str,
        input_hash: str, vault_path: str | Path, lecture_notes_dir: str,
    ) -> tuple[NotePublicationRun, bool]:
        identity = input_hash.strip().lower()
        if len(identity) != 64:
            raise ValueError("Publication input_hash must be SHA-256")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            rr = conn.execute("SELECT * FROM verification_resolution_runs WHERE resolution_run_pk = ?", (resolution_run_pk,)).fetchone()
            if rr is None or rr["status"] != "COMPLETED" or rr["lecture_pk"] != lecture_pk:
                raise ValueError("Publication requires a COMPLETED resolution run for the lecture")
            if rr["resolved_note_run_pk"] != resolved_note_run_pk or rr["targeted_verification_run_pk"] != verification_run_pk:
                raise ValueError("Publication source does not match final resolution provenance")
            existing = conn.execute(
                "SELECT * FROM note_publication_runs WHERE resolution_run_pk=? AND contract_version=? AND renderer_version=? AND input_hash=?",
                (resolution_run_pk, contract_version, renderer_version, identity),
            ).fetchone()
            if existing is not None:
                return _row_to_note_publication_run(existing), True
            pk = new_pk("publicationrun")
            conn.execute(
                """INSERT INTO note_publication_runs(
                    publication_run_pk, lecture_pk, resolution_run_pk, resolved_note_run_pk, verification_run_pk,
                    contract_version, renderer_version, input_hash, vault_path, lecture_notes_dir, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PREPARED', ?)""",
                (pk, lecture_pk, resolution_run_pk, resolved_note_run_pk, verification_run_pk, contract_version,
                 renderer_version, identity, str(Path(vault_path).resolve()), lecture_notes_dir, now),
            )
            row = conn.execute("SELECT * FROM note_publication_runs WHERE publication_run_pk=?", (pk,)).fetchone()
            return _row_to_note_publication_run(row), False

    def get_note_publication_run(self, publication_run_pk: str) -> NotePublicationRun | None:
        conn = open_connection(self.db_path)
        try:
            row = conn.execute("SELECT * FROM note_publication_runs WHERE publication_run_pk=?", (publication_run_pk,)).fetchone()
            return None if row is None else _row_to_note_publication_run(row)
        finally:
            conn.close()

    def find_note_publication_run(
        self, *, resolution_run_pk: str, contract_version: str, renderer_version: str, input_hash: str
    ) -> NotePublicationRun | None:
        """Read-only lookup for a semantic publication identity."""
        identity = input_hash.strip().lower()
        if len(identity) != 64:
            raise ValueError("Publication input_hash must be SHA-256")
        with open_connection(self.db_path) as conn:
            row = conn.execute(
                """SELECT * FROM note_publication_runs
                   WHERE resolution_run_pk=? AND contract_version=? AND renderer_version=? AND input_hash=?""",
                (resolution_run_pk, contract_version, renderer_version, identity),
            ).fetchone()
            return None if row is None else _row_to_note_publication_run(row)

    def get_published_note(self, published_note_pk: str) -> PublishedNote | None:
        with open_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM published_notes WHERE published_note_pk=?",
                (published_note_pk,),
            ).fetchone()
            return None if row is None else _row_to_published_note(row)

    def list_published_notes(self, lecture_pk: str) -> list[PublishedNote]:
        conn = open_connection(self.db_path)
        try:
            rows = conn.execute("SELECT * FROM published_notes WHERE lecture_pk=? ORDER BY version_number", (lecture_pk,)).fetchall()
            return [_row_to_published_note(r) for r in rows]
        finally:
            conn.close()

    def list_published_notes_for_target(self, *, vault_path: str | Path, lecture_notes_dir: str) -> list[PublishedNote]:
        target_vault = str(Path(vault_path).expanduser().resolve())
        target_dir = lecture_notes_dir.strip().strip("/\\") or "LectureVault"
        with open_connection(self.db_path) as conn:
            rows = conn.execute(
                """SELECT p.* FROM published_notes p
                   JOIN note_publication_runs r ON r.publication_run_pk = p.publication_run_pk
                   WHERE r.vault_path=? AND r.lecture_notes_dir=?
                   ORDER BY p.lecture_pk, p.version_number, p.created_at""",
                (target_vault, target_dir),
            ).fetchall()
            return [_row_to_published_note(r) for r in rows]

    def next_published_note_version(
        self,
        lecture_pk: str,
        *,
        vault_path: str | Path,
        lecture_notes_dir: str,
    ) -> int:
        target_vault = str(Path(vault_path).expanduser().resolve())
        target_dir = lecture_notes_dir.strip().strip("/\\") or "LectureVault"
        conn = open_connection(self.db_path)
        try:
            row = conn.execute(
                """
                SELECT COALESCE(MAX(p.version_number), 0) + 1
                FROM published_notes p
                JOIN note_publication_runs r
                  ON r.publication_run_pk = p.publication_run_pk
                WHERE p.lecture_pk = ?
                  AND r.vault_path = ?
                  AND r.lecture_notes_dir = ?
                """,
                (lecture_pk, target_vault, target_dir),
            ).fetchone()
            return int(row[0])
        finally:
            conn.close()

    def add_published_note(
        self, *, publication_run_pk: str, lecture_pk: str, version_number: int, output_path: str | Path,
        content_sha256: str, source_input_hash: str, publication_status: str,
        held_section_count: int, warning_count: int,
    ) -> PublishedNote:
        now = utc_now_iso()
        allowed = {"READY", "READY_WITH_WARNINGS", "READY_WITH_HELD_SECTIONS"}
        if publication_status not in allowed:
            raise ValueError("Unsupported publication status")
        with transaction(self.db_path) as conn:
            run = conn.execute("SELECT * FROM note_publication_runs WHERE publication_run_pk=?", (publication_run_pk,)).fetchone()
            if run is None or run["lecture_pk"] != lecture_pk:
                raise ValueError("Publication run missing or lecture mismatch")
            pk = new_pk("publishednote")
            conn.execute(
                """INSERT INTO published_notes(
                    published_note_pk, publication_run_pk, lecture_pk, version_number, output_path, content_sha256,
                    source_input_hash, publication_status, held_section_count, warning_count, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (pk, publication_run_pk, lecture_pk, int(version_number), str(Path(output_path).resolve()),
                 content_sha256.lower(), source_input_hash.lower(), publication_status, int(held_section_count), int(warning_count), now),
            )
            row = conn.execute("SELECT * FROM published_notes WHERE published_note_pk=?", (pk,)).fetchone()
            return _row_to_published_note(row)

    def finalize_note_publication_run(self, publication_run_pk: str) -> NotePublicationRun:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            run = conn.execute("SELECT * FROM note_publication_runs WHERE publication_run_pk=?", (publication_run_pk,)).fetchone()
            if run is None:
                raise KeyError(f"Publication run not found: {publication_run_pk}")
            conn.execute("UPDATE note_publication_runs SET status='COMPLETED', completed_at=COALESCE(completed_at, ?) WHERE publication_run_pk=?", (now, publication_run_pk))
            row = conn.execute("SELECT * FROM note_publication_runs WHERE publication_run_pk=?", (publication_run_pk,)).fetchone()
            return _row_to_note_publication_run(row)

    # --- Stage 11.2 concept knowledge graph ---------------------------------
    def create_concept_graph_run(self, *, lecture_pk: str, resolution_run_pk: str, resolved_note_run_pk: str,
                                 verification_run_pk: str, contract_version: str, extractor_version: str,
                                 input_hash: str, provider: str | None, model: str | None,
                                 reasoning_effort: str | None, prompt_version: str | None,
                                 prompt_sha256: str | None, output_schema_sha256: str | None):
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute(
                """SELECT * FROM concept_graph_runs WHERE resolution_run_pk=? AND contract_version=? AND extractor_version=? AND input_hash=?""",
                (resolution_run_pk, contract_version, extractor_version, input_hash),
            ).fetchone()
            if row is not None:
                return _row_to_concept_graph_run(row), True
            pk = new_pk("graph")
            conn.execute(
                """INSERT INTO concept_graph_runs(
                    graph_run_pk, lecture_pk, resolution_run_pk, resolved_note_run_pk, verification_run_pk,
                    contract_version, extractor_version, input_hash, provider, model, reasoning_effort,
                    prompt_version, prompt_sha256, output_schema_sha256, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PREPARED', ?)""",
                (pk, lecture_pk, resolution_run_pk, resolved_note_run_pk, verification_run_pk, contract_version,
                 extractor_version, input_hash, provider, model, reasoning_effort, prompt_version, prompt_sha256,
                 output_schema_sha256, now),
            )
            row = conn.execute("SELECT * FROM concept_graph_runs WHERE graph_run_pk=?", (pk,)).fetchone()
            return _row_to_concept_graph_run(row), False

    def get_concept_graph_run(self, graph_run_pk: str) -> ConceptGraphRun | None:
        with open_connection(self.db_path) as conn:
            row = conn.execute("SELECT * FROM concept_graph_runs WHERE graph_run_pk=?", (graph_run_pk,)).fetchone()
            return None if row is None else _row_to_concept_graph_run(row)

    def finalize_concept_graph_run(self, graph_run_pk: str, *, artifact_path: str | Path, artifact_sha256: str,
                                   report_path: str | Path, report_sha256: str) -> ConceptGraphRun:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            conn.execute(
                """UPDATE concept_graph_runs SET status='COMPLETED', artifact_path=?, artifact_sha256=?,
                   report_path=?, report_sha256=?, completed_at=COALESCE(completed_at, ?) WHERE graph_run_pk=?""",
                (str(Path(artifact_path).resolve()), artifact_sha256.lower(), str(Path(report_path).resolve()), report_sha256.lower(), now, graph_run_pk),
            )
            row = conn.execute("SELECT * FROM concept_graph_runs WHERE graph_run_pk=?", (graph_run_pk,)).fetchone()
            if row is None:
                raise KeyError(f"Concept graph run not found: {graph_run_pk}")
            return _row_to_concept_graph_run(row)

    def get_or_create_knowledge_concept(self, *, canonical_name_en: str, canonical_name_ko: str,
                                        normalized_name: str, concept_kind: str, preferred_slug: str) -> KnowledgeConcept:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM knowledge_concepts WHERE normalized_name=? AND concept_kind=?",
                (normalized_name, concept_kind),
            ).fetchone()
            if row is not None:
                return _row_to_knowledge_concept(row)
            slug = preferred_slug
            suffix = 2
            while conn.execute("SELECT 1 FROM knowledge_concepts WHERE note_slug=?", (slug,)).fetchone():
                slug = f"{preferred_slug} ({suffix})"; suffix += 1
            pk = new_pk("knowledgeconcept")
            conn.execute(
                """INSERT INTO knowledge_concepts(
                    knowledge_concept_pk, canonical_name_en, canonical_name_ko, normalized_name,
                    concept_kind, note_slug, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (pk, canonical_name_en, canonical_name_ko, normalized_name, concept_kind, slug, now, now),
            )
            row = conn.execute("SELECT * FROM knowledge_concepts WHERE knowledge_concept_pk=?", (pk,)).fetchone()
            return _row_to_knowledge_concept(row)

    def get_knowledge_concept(self, knowledge_concept_pk: str) -> KnowledgeConcept | None:
        with open_connection(self.db_path) as conn:
            row = conn.execute("SELECT * FROM knowledge_concepts WHERE knowledge_concept_pk=?", (knowledge_concept_pk,)).fetchone()
            return None if row is None else _row_to_knowledge_concept(row)

    def list_knowledge_concepts(self) -> list[KnowledgeConcept]:
        with open_connection(self.db_path) as conn:
            rows = conn.execute("SELECT * FROM knowledge_concepts ORDER BY canonical_name_en, knowledge_concept_pk").fetchall()
            return [_row_to_knowledge_concept(r) for r in rows]

    def add_knowledge_concept_alias(self, knowledge_concept_pk: str, alias_text: str, language: str | None = None) -> KnowledgeConceptAlias:
        normalized = " ".join(alias_text.casefold().split())
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM knowledge_concept_aliases WHERE knowledge_concept_pk=? AND normalized_alias=?",
                (knowledge_concept_pk, normalized),
            ).fetchone()
            if row is None:
                pk = new_pk("conceptalias")
                conn.execute(
                    "INSERT INTO knowledge_concept_aliases(alias_pk, knowledge_concept_pk, alias_text, normalized_alias, language, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (pk, knowledge_concept_pk, alias_text, normalized, language, now),
                )
                row = conn.execute("SELECT * FROM knowledge_concept_aliases WHERE alias_pk=?", (pk,)).fetchone()
            return _row_to_knowledge_concept_alias(row)

    def list_knowledge_concept_aliases(self, knowledge_concept_pk: str) -> list[KnowledgeConceptAlias]:
        with open_connection(self.db_path) as conn:
            rows = conn.execute("SELECT * FROM knowledge_concept_aliases WHERE knowledge_concept_pk=? ORDER BY alias_text", (knowledge_concept_pk,)).fetchall()
            return [_row_to_knowledge_concept_alias(r) for r in rows]

    def add_knowledge_concept_mention(self, *, graph_run_pk: str, knowledge_concept_pk: str, lecture_pk: str,
                                      concept_pk: str, section_pk: str, concept_id: str, publication_state: str) -> KnowledgeConceptMention:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute("SELECT * FROM knowledge_concept_mentions WHERE graph_run_pk=? AND section_pk=?", (graph_run_pk, section_pk)).fetchone()
            if row is None:
                pk = new_pk("conceptmention")
                conn.execute(
                    """INSERT INTO knowledge_concept_mentions(
                        mention_pk, graph_run_pk, knowledge_concept_pk, lecture_pk, concept_pk, section_pk,
                        concept_id, publication_state, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (pk, graph_run_pk, knowledge_concept_pk, lecture_pk, concept_pk, section_pk, concept_id, publication_state, now),
                )
                row = conn.execute("SELECT * FROM knowledge_concept_mentions WHERE mention_pk=?", (pk,)).fetchone()
            return _row_to_knowledge_concept_mention(row)

    def list_knowledge_concept_mentions(self, *, graph_run_pk: str | None = None, knowledge_concept_pk: str | None = None) -> list[KnowledgeConceptMention]:
        query = "SELECT * FROM knowledge_concept_mentions WHERE 1=1"; params: list[str] = []
        if graph_run_pk is not None:
            query += " AND graph_run_pk=?"; params.append(graph_run_pk)
        if knowledge_concept_pk is not None:
            query += " AND knowledge_concept_pk=?"; params.append(knowledge_concept_pk)
        query += " ORDER BY created_at, mention_pk"
        with open_connection(self.db_path) as conn:
            rows = conn.execute(query, params).fetchall()
            return [_row_to_knowledge_concept_mention(r) for r in rows]

    def add_knowledge_relation(self, *, graph_run_pk: str, source_knowledge_concept_pk: str, relation_type: str,
                               target_knowledge_concept_pk: str, rationale: str) -> KnowledgeRelation:
        if relation_type not in {"PART_OF", "EXAMPLE_OF", "USED_FOR", "EVALUATES", "CONTRASTS_WITH"}:
            raise ValueError("Unsupported knowledge relation type")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM knowledge_relations WHERE graph_run_pk=? AND source_knowledge_concept_pk=? AND relation_type=? AND target_knowledge_concept_pk=?",
                (graph_run_pk, source_knowledge_concept_pk, relation_type, target_knowledge_concept_pk),
            ).fetchone()
            if row is None:
                pk = new_pk("knowledgeedge")
                conn.execute(
                    """INSERT INTO knowledge_relations(
                        relation_pk, graph_run_pk, source_knowledge_concept_pk, relation_type,
                        target_knowledge_concept_pk, rationale, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (pk, graph_run_pk, source_knowledge_concept_pk, relation_type, target_knowledge_concept_pk, rationale, now),
                )
                row = conn.execute("SELECT * FROM knowledge_relations WHERE relation_pk=?", (pk,)).fetchone()
            return _row_to_knowledge_relation(row)

    def list_knowledge_relations(self, graph_run_pk: str | None = None) -> list[KnowledgeRelation]:
        with open_connection(self.db_path) as conn:
            if graph_run_pk is None:
                rows = conn.execute("SELECT * FROM knowledge_relations ORDER BY created_at, relation_pk").fetchall()
            else:
                rows = conn.execute("SELECT * FROM knowledge_relations WHERE graph_run_pk=? ORDER BY created_at, relation_pk", (graph_run_pk,)).fetchall()
            return [_row_to_knowledge_relation(r) for r in rows]

    def add_knowledge_relation_evidence(self, *, relation_pk: str, claim_pk: str, evidence_pk: str) -> KnowledgeRelationEvidence:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute("SELECT * FROM knowledge_relation_evidence WHERE relation_pk=? AND claim_pk=? AND evidence_pk=?", (relation_pk, claim_pk, evidence_pk)).fetchone()
            if row is None:
                pk = new_pk("edgeevidence")
                conn.execute("INSERT INTO knowledge_relation_evidence(relation_evidence_pk, relation_pk, claim_pk, evidence_pk, created_at) VALUES (?, ?, ?, ?, ?)", (pk, relation_pk, claim_pk, evidence_pk, now))
                row = conn.execute("SELECT * FROM knowledge_relation_evidence WHERE relation_evidence_pk=?", (pk,)).fetchone()
            return _row_to_knowledge_relation_evidence(row)

    def list_knowledge_relation_evidence(self, relation_pk: str | None = None) -> list[KnowledgeRelationEvidence]:
        with open_connection(self.db_path) as conn:
            if relation_pk is None:
                rows = conn.execute("SELECT * FROM knowledge_relation_evidence ORDER BY created_at, relation_evidence_pk").fetchall()
            else:
                rows = conn.execute("SELECT * FROM knowledge_relation_evidence WHERE relation_pk=? ORDER BY created_at, relation_evidence_pk", (relation_pk,)).fetchall()
            return [_row_to_knowledge_relation_evidence(r) for r in rows]

    def get_concept_note_publication(self, *, knowledge_concept_pk: str, vault_path: str | Path, concepts_dir: str) -> ConceptNotePublication | None:
        with open_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM concept_note_publications WHERE knowledge_concept_pk=? AND vault_path=? AND concepts_dir=?",
                (knowledge_concept_pk, str(Path(vault_path).resolve()), concepts_dir),
            ).fetchone()
            return None if row is None else _row_to_concept_note_publication(row)

    def upsert_concept_note_publication(self, *, knowledge_concept_pk: str, vault_path: str | Path, concepts_dir: str,
                                        output_path: str | Path, managed_sha256: str, full_sha256: str, status: str = "ACTIVE") -> ConceptNotePublication:
        if status not in {"ACTIVE", "CONFLICT"}:
            raise ValueError("Unsupported concept publication status")
        now = utc_now_iso(); vault = str(Path(vault_path).resolve()); output = str(Path(output_path).resolve())
        with transaction(self.db_path) as conn:
            row = conn.execute("SELECT * FROM concept_note_publications WHERE knowledge_concept_pk=? AND vault_path=? AND concepts_dir=?", (knowledge_concept_pk, vault, concepts_dir)).fetchone()
            if row is None:
                pk = new_pk("conceptpublication")
                conn.execute(
                    """INSERT INTO concept_note_publications(
                        concept_note_publication_pk, knowledge_concept_pk, vault_path, concepts_dir, output_path,
                        managed_sha256, full_sha256, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (pk, knowledge_concept_pk, vault, concepts_dir, output, managed_sha256, full_sha256, status, now, now),
                )
                row = conn.execute("SELECT * FROM concept_note_publications WHERE concept_note_publication_pk=?", (pk,)).fetchone()
            elif (row["output_path"], row["managed_sha256"], row["full_sha256"], row["status"]) != (output, managed_sha256, full_sha256, status):
                conn.execute(
                    """UPDATE concept_note_publications SET output_path=?, managed_sha256=?, full_sha256=?, status=?, updated_at=? WHERE concept_note_publication_pk=?""",
                    (output, managed_sha256, full_sha256, status, now, row["concept_note_publication_pk"]),
                )
                row = conn.execute("SELECT * FROM concept_note_publications WHERE concept_note_publication_pk=?", (row["concept_note_publication_pk"],)).fetchone()
            return _row_to_concept_note_publication(row)

    def list_concept_note_publications(self, *, vault_path: str | Path, concepts_dir: str) -> list[ConceptNotePublication]:
        vault = str(Path(vault_path).resolve())
        with open_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM concept_note_publications WHERE vault_path=? AND concepts_dir=? ORDER BY created_at, concept_note_publication_pk",
                (vault, concepts_dir),
            ).fetchall()
            return [_row_to_concept_note_publication(r) for r in rows]

    def get_concept_graph_projection_selection(self, *, lecture_pk: str, vault_path: str | Path,
                                               lecture_notes_dir: str, concepts_dir: str) -> ConceptGraphProjectionSelection | None:
        vault = str(Path(vault_path).resolve())
        with open_connection(self.db_path) as conn:
            row = conn.execute(
                """SELECT * FROM concept_graph_projection_selections
                   WHERE lecture_pk=? AND vault_path=? AND lecture_notes_dir=? AND concepts_dir=?""",
                (lecture_pk, vault, lecture_notes_dir, concepts_dir),
            ).fetchone()
            return None if row is None else _row_to_concept_graph_projection_selection(row)

    def list_concept_graph_projection_selections(self, *, vault_path: str | Path, lecture_notes_dir: str,
                                                  concepts_dir: str) -> list[ConceptGraphProjectionSelection]:
        vault = str(Path(vault_path).resolve())
        with open_connection(self.db_path) as conn:
            rows = conn.execute(
                """SELECT * FROM concept_graph_projection_selections
                   WHERE vault_path=? AND lecture_notes_dir=? AND concepts_dir=?
                   ORDER BY created_at, projection_selection_pk""",
                (vault, lecture_notes_dir, concepts_dir),
            ).fetchall()
            return [_row_to_concept_graph_projection_selection(r) for r in rows]

    def set_concept_graph_projection_selection(self, *, lecture_pk: str, graph_run_pk: str, vault_path: str | Path,
                                               lecture_notes_dir: str, concepts_dir: str) -> ConceptGraphProjectionSelection:
        vault = str(Path(vault_path).resolve()); now = utc_now_iso()
        with transaction(self.db_path) as conn:
            graph = conn.execute(
                "SELECT lecture_pk, status FROM concept_graph_runs WHERE graph_run_pk=?", (graph_run_pk,)
            ).fetchone()
            if graph is None or graph["lecture_pk"] != lecture_pk or graph["status"] != "COMPLETED":
                raise ValueError("Projection selection requires a COMPLETED graph belonging to the lecture")
            row = conn.execute(
                """SELECT * FROM concept_graph_projection_selections
                   WHERE lecture_pk=? AND vault_path=? AND lecture_notes_dir=? AND concepts_dir=?""",
                (lecture_pk, vault, lecture_notes_dir, concepts_dir),
            ).fetchone()
            if row is None:
                pk = new_pk("graphprojection")
                conn.execute(
                    """INSERT INTO concept_graph_projection_selections(
                        projection_selection_pk, lecture_pk, graph_run_pk, vault_path, lecture_notes_dir, concepts_dir, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (pk, lecture_pk, graph_run_pk, vault, lecture_notes_dir, concepts_dir, now, now),
                )
                row = conn.execute("SELECT * FROM concept_graph_projection_selections WHERE projection_selection_pk=?", (pk,)).fetchone()
            elif row["graph_run_pk"] != graph_run_pk:
                conn.execute(
                    "UPDATE concept_graph_projection_selections SET graph_run_pk=?, updated_at=? WHERE projection_selection_pk=?",
                    (graph_run_pk, now, row["projection_selection_pk"]),
                )
                row = conn.execute("SELECT * FROM concept_graph_projection_selections WHERE projection_selection_pk=?", (row["projection_selection_pk"],)).fetchone()
            return _row_to_concept_graph_projection_selection(row)

    def get_lecture_anchor_publication(self, *, lecture_pk: str, vault_path: str | Path, lecture_notes_dir: str,
                                       concepts_dir: str) -> LectureAnchorPublication | None:
        vault = str(Path(vault_path).resolve())
        with open_connection(self.db_path) as conn:
            row = conn.execute(
                """SELECT * FROM lecture_anchor_publications
                   WHERE lecture_pk=? AND vault_path=? AND lecture_notes_dir=? AND concepts_dir=?""",
                (lecture_pk, vault, lecture_notes_dir, concepts_dir),
            ).fetchone()
            return None if row is None else _row_to_lecture_anchor_publication(row)

    def upsert_lecture_anchor_publication(self, *, lecture_pk: str, vault_path: str | Path, lecture_notes_dir: str,
                                          concepts_dir: str, output_path: str | Path, managed_sha256: str,
                                          full_sha256: str, target_published_note_pk: str, status: str = "ACTIVE") -> LectureAnchorPublication:
        if status not in {"ACTIVE", "CONFLICT"}:
            raise ValueError("Unsupported lecture anchor publication status")
        now = utc_now_iso(); vault = str(Path(vault_path).resolve()); output = str(Path(output_path).resolve())
        with transaction(self.db_path) as conn:
            row = conn.execute(
                """SELECT * FROM lecture_anchor_publications
                   WHERE lecture_pk=? AND vault_path=? AND lecture_notes_dir=? AND concepts_dir=?""",
                (lecture_pk, vault, lecture_notes_dir, concepts_dir),
            ).fetchone()
            values = (output, managed_sha256, full_sha256, target_published_note_pk, status)
            if row is None:
                pk = new_pk("lectureanchor")
                conn.execute(
                    """INSERT INTO lecture_anchor_publications(
                        lecture_anchor_publication_pk, lecture_pk, vault_path, lecture_notes_dir, concepts_dir, output_path,
                        managed_sha256, full_sha256, target_published_note_pk, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (pk, lecture_pk, vault, lecture_notes_dir, concepts_dir, output, managed_sha256, full_sha256, target_published_note_pk, status, now, now),
                )
                row = conn.execute("SELECT * FROM lecture_anchor_publications WHERE lecture_anchor_publication_pk=?", (pk,)).fetchone()
            elif (row["output_path"], row["managed_sha256"], row["full_sha256"], row["target_published_note_pk"], row["status"]) != values:
                conn.execute(
                    """UPDATE lecture_anchor_publications SET output_path=?, managed_sha256=?, full_sha256=?,
                       target_published_note_pk=?, status=?, updated_at=? WHERE lecture_anchor_publication_pk=?""",
                    (*values, now, row["lecture_anchor_publication_pk"]),
                )
                row = conn.execute("SELECT * FROM lecture_anchor_publications WHERE lecture_anchor_publication_pk=?", (row["lecture_anchor_publication_pk"],)).fetchone()
            return _row_to_lecture_anchor_publication(row)

    def create_pipeline_run(
        self,
        *,
        lecture_pk: str,
        contract_version: str,
        mode: str,
        vault_path: str | Path | None,
        lecture_notes_dir: str,
        concepts_dir: str,
    ) -> PipelineRun:
        if mode not in {"STANDARD", "NO_PUBLISH"}:
            raise ValueError(f"Unsupported pipeline mode: {mode}")
        now = utc_now_iso()
        pk = new_pk("pipelinerun")
        vault = None if vault_path is None else str(Path(vault_path).resolve())
        with transaction(self.db_path) as conn:
            lecture = conn.execute("SELECT lecture_pk FROM lectures WHERE lecture_pk=?", (lecture_pk,)).fetchone()
            if lecture is None:
                raise KeyError(f"Lecture not found: {lecture_pk}")
            conn.execute(
                """INSERT INTO pipeline_runs(
                    pipeline_run_pk, lecture_pk, contract_version, mode, status, vault_path,
                    lecture_notes_dir, concepts_dir, last_error_code, last_error_message,
                    created_at, started_at, completed_at, updated_at
                ) VALUES (?, ?, ?, ?, 'RUNNING', ?, ?, ?, NULL, NULL, ?, ?, NULL, ?)""",
                (pk, lecture_pk, contract_version, mode, vault, lecture_notes_dir, concepts_dir, now, now, now),
            )
            row = conn.execute("SELECT * FROM pipeline_runs WHERE pipeline_run_pk=?", (pk,)).fetchone()
        return _row_to_pipeline_run(row)

    def get_pipeline_run(self, pipeline_run_pk: str) -> PipelineRun | None:
        with open_connection(self.db_path) as conn:
            row = conn.execute("SELECT * FROM pipeline_runs WHERE pipeline_run_pk=?", (pipeline_run_pk,)).fetchone()
            return None if row is None else _row_to_pipeline_run(row)

    def list_pipeline_runs(self, *, lecture_pk: str | None = None) -> list[PipelineRun]:
        with open_connection(self.db_path) as conn:
            if lecture_pk is None:
                rows = conn.execute(
                    "SELECT * FROM pipeline_runs ORDER BY created_at, pipeline_run_pk"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM pipeline_runs WHERE lecture_pk=? ORDER BY created_at, pipeline_run_pk",
                    (lecture_pk,),
                ).fetchall()
            return [_row_to_pipeline_run(row) for row in rows]

    def get_latest_resumable_pipeline_run(self, lecture_pk: str) -> PipelineRun | None:
        with open_connection(self.db_path) as conn:
            row = conn.execute(
                """SELECT * FROM pipeline_runs
                   WHERE lecture_pk=? AND status IN ('RUNNING', 'WAITING_FOR_REVIEW', 'BLOCKED', 'FAILED')
                   ORDER BY created_at DESC, pipeline_run_pk DESC LIMIT 1""",
                (lecture_pk,),
            ).fetchone()
            return None if row is None else _row_to_pipeline_run(row)

    def update_pipeline_run_status(
        self,
        pipeline_run_pk: str,
        *,
        status: str,
        last_error_code: str | None = None,
        last_error_message: str | None = None,
        completed: bool = False,
    ) -> PipelineRun:
        allowed = {
            "RUNNING", "WAITING_FOR_REVIEW", "BLOCKED", "COMPLETED",
            "COMPLETED_WITH_HELD_SECTIONS", "FAILED", "CANCELLED",
        }
        if status not in allowed:
            raise ValueError(f"Unsupported pipeline run status: {status}")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute("SELECT * FROM pipeline_runs WHERE pipeline_run_pk=?", (pipeline_run_pk,)).fetchone()
            if row is None:
                raise KeyError(f"Pipeline run not found: {pipeline_run_pk}")
            completed_at = now if completed or status in {"COMPLETED", "COMPLETED_WITH_HELD_SECTIONS", "CANCELLED"} else row["completed_at"]
            conn.execute(
                """UPDATE pipeline_runs
                   SET status=?, last_error_code=?, last_error_message=?, completed_at=?, updated_at=?
                   WHERE pipeline_run_pk=?""",
                (status, last_error_code, last_error_message, completed_at, now, pipeline_run_pk),
            )
            row = conn.execute("SELECT * FROM pipeline_runs WHERE pipeline_run_pk=?", (pipeline_run_pk,)).fetchone()
        return _row_to_pipeline_run(row)

    def initialize_pipeline_steps(self, pipeline_run_pk: str, step_names) -> list[PipelineStepRun]:
        now = utc_now_iso()
        names = tuple(step_names)
        if len(names) != len(set(names)):
            raise ValueError("Pipeline step names must be unique")
        with transaction(self.db_path) as conn:
            run = conn.execute("SELECT pipeline_run_pk FROM pipeline_runs WHERE pipeline_run_pk=?", (pipeline_run_pk,)).fetchone()
            if run is None:
                raise KeyError(f"Pipeline run not found: {pipeline_run_pk}")
            for order, name in enumerate(names):
                existing = conn.execute(
                    "SELECT pipeline_step_run_pk FROM pipeline_step_runs WHERE pipeline_run_pk=? AND step_name=?",
                    (pipeline_run_pk, name),
                ).fetchone()
                if existing is None:
                    conn.execute(
                        """INSERT INTO pipeline_step_runs(
                            pipeline_step_run_pk, pipeline_run_pk, step_name, step_order, status,
                            attempt_count, output_kind, output_pk, output_sha256, output_metadata_json,
                            reused, provider_call_count, detail, error_code, error_message,
                            created_at, started_at, completed_at, updated_at
                        ) VALUES (?, ?, ?, ?, 'PENDING', 0, NULL, NULL, NULL, '{}', 0, 0, NULL, NULL, NULL, ?, NULL, NULL, ?)""",
                        (new_pk("pipelinestep"), pipeline_run_pk, name, order, now, now),
                    )
            rows = conn.execute(
                "SELECT * FROM pipeline_step_runs WHERE pipeline_run_pk=? ORDER BY step_order",
                (pipeline_run_pk,),
            ).fetchall()
        return [_row_to_pipeline_step_run(row) for row in rows]

    def list_pipeline_step_runs(self, pipeline_run_pk: str) -> list[PipelineStepRun]:
        with open_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM pipeline_step_runs WHERE pipeline_run_pk=? ORDER BY step_order",
                (pipeline_run_pk,),
            ).fetchall()
            return [_row_to_pipeline_step_run(row) for row in rows]

    def start_pipeline_step(self, pipeline_step_run_pk: str) -> PipelineStepRun:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute("SELECT * FROM pipeline_step_runs WHERE pipeline_step_run_pk=?", (pipeline_step_run_pk,)).fetchone()
            if row is None:
                raise KeyError(f"Pipeline step not found: {pipeline_step_run_pk}")
            if row["status"] in {"COMPLETED", "REUSED", "SKIPPED"}:
                return _row_to_pipeline_step_run(row)
            conn.execute(
                """UPDATE pipeline_step_runs
                   SET status='RUNNING', attempt_count=attempt_count+1, started_at=?, completed_at=NULL,
                       error_code=NULL, error_message=NULL, updated_at=?
                   WHERE pipeline_step_run_pk=?""",
                (now, now, pipeline_step_run_pk),
            )
            row = conn.execute("SELECT * FROM pipeline_step_runs WHERE pipeline_step_run_pk=?", (pipeline_step_run_pk,)).fetchone()
        return _row_to_pipeline_step_run(row)

    def finish_pipeline_step(
        self,
        pipeline_step_run_pk: str,
        *,
        status: str,
        output_kind: str | None = None,
        output_pk: str | None = None,
        output_sha256: str | None = None,
        output_metadata_json: str = "{}",
        reused: bool = False,
        provider_call_count: int = 0,
        detail: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> PipelineStepRun:
        allowed = {"REUSED", "COMPLETED", "WAITING_FOR_REVIEW", "BLOCKED", "FAILED", "SKIPPED"}
        if status not in allowed:
            raise ValueError(f"Unsupported pipeline step terminal status: {status}")
        if provider_call_count < 0:
            raise ValueError("provider_call_count must be non-negative")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute("SELECT * FROM pipeline_step_runs WHERE pipeline_step_run_pk=?", (pipeline_step_run_pk,)).fetchone()
            if row is None:
                raise KeyError(f"Pipeline step not found: {pipeline_step_run_pk}")
            conn.execute(
                """UPDATE pipeline_step_runs
                   SET status=?, output_kind=?, output_pk=?, output_sha256=?, output_metadata_json=?,
                       reused=?, provider_call_count=?, detail=?, error_code=?, error_message=?,
                       completed_at=?, updated_at=?
                   WHERE pipeline_step_run_pk=?""",
                (status, output_kind, output_pk, output_sha256, output_metadata_json,
                 1 if reused else 0, provider_call_count, detail, error_code, error_message,
                 now, now, pipeline_step_run_pk),
            )
            row = conn.execute("SELECT * FROM pipeline_step_runs WHERE pipeline_step_run_pk=?", (pipeline_step_run_pk,)).fetchone()
        return _row_to_pipeline_step_run(row)

    def get_search_corpus_run(self, search_corpus_run_pk: str) -> SearchCorpusRun | None:
        with open_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM search_corpus_runs WHERE search_corpus_run_pk=?",
                (search_corpus_run_pk,),
            ).fetchone()
            return None if row is None else _row_to_search_corpus_run(row)

    def find_search_corpus_run(
        self,
        *,
        course_pk: str,
        contract_version: str,
        selector_version: str,
        input_hash: str,
    ) -> SearchCorpusRun | None:
        with open_connection(self.db_path) as conn:
            row = conn.execute(
                """SELECT * FROM search_corpus_runs
                   WHERE course_pk=? AND contract_version=? AND selector_version=? AND input_hash=?
                   ORDER BY created_at DESC, search_corpus_run_pk DESC LIMIT 1""",
                (course_pk, contract_version, selector_version, input_hash),
            ).fetchone()
            return None if row is None else _row_to_search_corpus_run(row)

    def get_latest_completed_search_corpus(self, course_pk: str) -> SearchCorpusRun | None:
        with open_connection(self.db_path) as conn:
            row = conn.execute(
                """SELECT * FROM search_corpus_runs
                   WHERE course_pk=? AND status='COMPLETED'
                   ORDER BY created_at DESC, search_corpus_run_pk DESC LIMIT 1""",
                (course_pk,),
            ).fetchone()
            return None if row is None else _row_to_search_corpus_run(row)

    def list_search_corpus_runs(self, *, course_pk: str | None = None) -> list[SearchCorpusRun]:
        with open_connection(self.db_path) as conn:
            if course_pk is None:
                rows = conn.execute(
                    "SELECT * FROM search_corpus_runs ORDER BY created_at, search_corpus_run_pk"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM search_corpus_runs WHERE course_pk=? ORDER BY created_at, search_corpus_run_pk",
                    (course_pk,),
                ).fetchall()
            return [_row_to_search_corpus_run(row) for row in rows]

    def list_search_corpus_memberships(self, search_corpus_run_pk: str) -> list[SearchCorpusMembership]:
        with open_connection(self.db_path) as conn:
            rows = conn.execute(
                """SELECT * FROM search_corpus_memberships
                   WHERE search_corpus_run_pk=? ORDER BY lecture_pk, membership_pk""",
                (search_corpus_run_pk,),
            ).fetchall()
            return [_row_to_search_corpus_membership(row) for row in rows]

    def create_search_corpus(
        self,
        *,
        course_pk: str,
        contract_version: str,
        selector_version: str,
        input_hash: str,
        memberships: list[dict[str, str]],
    ) -> tuple[SearchCorpusRun, bool]:
        existing = self.find_search_corpus_run(
            course_pk=course_pk, contract_version=contract_version,
            selector_version=selector_version, input_hash=input_hash,
        )
        if existing is not None and existing.status == "COMPLETED":
            return existing, True
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            row = conn.execute(
                """SELECT * FROM search_corpus_runs
                   WHERE course_pk=? AND contract_version=? AND selector_version=? AND input_hash=?""",
                (course_pk, contract_version, selector_version, input_hash),
            ).fetchone()
            if row is None:
                run_pk = new_pk("searchcorpus")
                conn.execute(
                    """INSERT INTO search_corpus_runs(
                        search_corpus_run_pk, course_pk, contract_version, selector_version, input_hash,
                        status, lecture_count, graph_count, created_at, completed_at
                    ) VALUES (?, ?, ?, ?, ?, 'PREPARED', ?, ?, ?, NULL)""",
                    (run_pk, course_pk, contract_version, selector_version, input_hash,
                     len(memberships), len(memberships), now),
                )
            else:
                run_pk = row["search_corpus_run_pk"]
                conn.execute("DELETE FROM search_corpus_memberships WHERE search_corpus_run_pk=?", (run_pk,))
            for item in memberships:
                conn.execute(
                    """INSERT INTO search_corpus_memberships(
                        membership_pk, search_corpus_run_pk, lecture_pk, graph_run_pk, resolution_run_pk,
                        resolved_note_run_pk, verification_run_pk, graph_artifact_sha256, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (new_pk("searchmember"), run_pk, item["lecture_pk"], item["graph_run_pk"],
                     item["resolution_run_pk"], item["resolved_note_run_pk"], item["verification_run_pk"],
                     item["graph_artifact_sha256"], now),
                )
            conn.execute(
                """UPDATE search_corpus_runs SET status='COMPLETED', lecture_count=?, graph_count=?, completed_at=?
                   WHERE search_corpus_run_pk=?""",
                (len(memberships), len(memberships), now, run_pk),
            )
            row = conn.execute("SELECT * FROM search_corpus_runs WHERE search_corpus_run_pk=?", (run_pk,)).fetchone()
        return _row_to_search_corpus_run(row), False
