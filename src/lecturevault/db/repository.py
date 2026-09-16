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
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_pk(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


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
