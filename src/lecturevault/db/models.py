from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from lecturevault.pipeline.states import JobState, JobType


@dataclass(frozen=True)
class Course:
    course_pk: str
    course_code: str
    slug: str
    name_ko: str
    name_en: str
    professor_id: str
    term: str
    lectures_per_week: int
    default_duration_min: int
    total_weeks: int
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class Lecture:
    lecture_pk: str
    lecture_id: str
    course_pk: str
    lecture_sequence: int
    lecture_date: date
    status: JobState
    created_at: str
    updated_at: str
    started_at: str | None = None
    ended_at: str | None = None


@dataclass(frozen=True)
class Job:
    job_pk: str
    lecture_pk: str | None
    job_type: JobType
    state: JobState
    attempt_count: int
    created_at: str
    updated_at: str
    started_at: str | None = None
    completed_at: str | None = None
    last_error_code: str | None = None
    last_error_message: str | None = None


@dataclass(frozen=True)
class Artifact:
    artifact_pk: str
    lecture_pk: str | None
    artifact_type: str
    file_path: str
    schema_version: str | None
    sha256: str | None
    producer: str | None
    producer_version: str | None
    created_at: str


@dataclass(frozen=True)
class Recording:
    recording_pk: str
    lecture_pk: str
    master_audio_path: str
    format: str | None
    duration_sec: float | None
    sample_rate: int | None
    channels: int | None
    file_size: int | None
    sha256: str | None
    quality_status: str | None
    created_at: str


@dataclass(frozen=True)
class RecordingSource:
    source_pk: str
    recording_pk: str
    lecture_pk: str
    source_type: str
    original_path: str
    preserved_path: str
    original_name: str
    original_format: str
    original_file_size: int
    source_sha256: str
    imported_at: str


@dataclass(frozen=True)
class Marker:
    marker_pk: str
    lecture_pk: str
    timestamp_sec: float
    marker_type: str
    note: str | None
    created_at: str


@dataclass(frozen=True)
class TranscriptSegment:
    segment_pk: str
    lecture_pk: str
    transcript_level: str
    segment_id: str
    start_sec: float
    end_sec: float
    text: str
    language: str | None
    created_at: str


@dataclass(frozen=True)
class ModelRun:
    model_run_pk: str
    lecture_pk: str | None
    stage: str
    provider: str
    model: str
    prompt_version: str | None
    input_hash: str | None
    output_hash: str | None
    latency_ms: int | None
    status: str
    created_at: str


@dataclass(frozen=True)
class CostUsage:
    cost_pk: str
    lecture_pk: str | None
    model_run_pk: str | None
    provider: str
    model: str
    audio_minutes: float | None
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost: float
    currency: str
    pricing_version: str | None
    created_at: str


@dataclass(frozen=True)
class Resource:
    resource_pk: str
    course_pk: str
    resource_type: str
    file_path_or_url: str
    file_name: str | None
    mime_type: str | None
    sha256: str | None
    parse_status: str | None
    indexed_at: str | None
    created_at: str


@dataclass(frozen=True)
class ResourceVersion:
    version_pk: str
    resource_pk: str
    sha256: str
    preserved_path: str | None
    file_size: int | None
    parser_name: str
    parser_version: str
    parse_status: str
    parsed_artifact_path: str | None
    warning_count: int
    created_at: str
    indexed_at: str | None


@dataclass(frozen=True)
class LectureResourceBinding:
    binding_pk: str
    lecture_pk: str
    resource_pk: str
    version_pk: str
    role: str
    selected_by: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class ResourceBlock:
    block_pk: str
    version_pk: str
    resource_pk: str
    block_id: str
    ordinal: int
    block_type: str
    locator_json: str
    text: str
    metadata_json: str
    created_at: str


@dataclass(frozen=True)
class ResourceVisual:
    visual_pk: str
    version_pk: str
    resource_pk: str
    visual_id: str
    ordinal: int
    locator_json: str
    image_path: str
    image_sha256: str
    width_px: int
    height_px: int
    importance: str
    features_json: str
    renderer: str
    render_status: str
    created_at: str


@dataclass(frozen=True)
class ResourceVisualAnalysis:
    analysis_pk: str
    visual_pk: str
    provider: str
    model: str
    prompt_version: str
    input_hash: str
    output_json: str
    output_path: str
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost: float
    status: str
    created_at: str


@dataclass(frozen=True)
class CourseLexiconBuild:
    build_pk: str
    course_pk: str
    input_hash: str
    extractor_version: str
    artifact_path: str
    term_count: int
    alias_count: int
    evidence_count: int
    visual_analysis_count: int
    created_at: str


@dataclass(frozen=True)
class CourseLexiconTerm:
    term_pk: str
    build_pk: str
    course_pk: str
    canonical_term: str
    normalized_term: str
    term_type: str
    score: float
    occurrence_count: int
    resource_count: int
    visual_support_count: int
    status: str
    created_at: str


@dataclass(frozen=True)
class CourseLexiconAlias:
    alias_pk: str
    term_pk: str
    alias: str
    normalized_alias: str
    created_at: str


@dataclass(frozen=True)
class CourseLexiconEvidence:
    evidence_pk: str
    term_pk: str
    source_type: str
    resource_pk: str | None
    version_pk: str | None
    block_pk: str | None
    visual_pk: str | None
    analysis_pk: str | None
    resource_type: str | None
    resource_name: str | None
    locator_json: str
    matched_text: str
    weight: float
    created_at: str
