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
    ResourceVisual,
    ResourceVisualAnalysis,
    TranscriptSegment,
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
        now = utc_now_iso()
        level = transcript_level.strip().upper()
        with transaction(self.db_path) as conn:
            conn.execute(
                "DELETE FROM transcript_segments WHERE lecture_pk = ? AND transcript_level = ?",
                (lecture_pk, level),
            )
            result: list[TranscriptSegment] = []
            for item in segments:
                segment_pk = new_pk("segment")
                conn.execute(
                    """
                    INSERT INTO transcript_segments(
                        segment_pk, lecture_pk, transcript_level, segment_id,
                        start_sec, end_sec, text, language, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        segment_pk, lecture_pk, level, str(item["segment_id"]),
                        float(item["start_sec"]), float(item["end_sec"]),
                        str(item["text"]), item.get("language"), now,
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
                "SELECT * FROM resource_versions WHERE resource_pk = ? ORDER BY created_at DESC LIMIT 1",
                (resource_pk,),
            ).fetchone()
            return _row_to_resource_version(row) if row else None
        finally:
            conn.close()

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
