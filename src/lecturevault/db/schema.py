from __future__ import annotations

from pathlib import Path

from .connection import open_connection


SCHEMA_VERSION = 8


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS courses (
    course_pk TEXT PRIMARY KEY,
    course_code TEXT NOT NULL,
    slug TEXT NOT NULL,
    name_ko TEXT NOT NULL,
    name_en TEXT NOT NULL,
    professor_id TEXT NOT NULL,
    term TEXT NOT NULL,
    lectures_per_week INTEGER NOT NULL CHECK (lectures_per_week > 0),
    default_duration_min INTEGER NOT NULL CHECK (default_duration_min > 0),
    total_weeks INTEGER NOT NULL CHECK (total_weeks > 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(course_code, term),
    UNIQUE(slug, term)
);

CREATE TABLE IF NOT EXISTS lectures (
    lecture_pk TEXT PRIMARY KEY,
    lecture_id TEXT NOT NULL UNIQUE,
    course_pk TEXT NOT NULL REFERENCES courses(course_pk) ON DELETE RESTRICT,
    lecture_sequence INTEGER NOT NULL CHECK (lecture_sequence > 0),
    lecture_date TEXT NOT NULL,
    started_at TEXT,
    ended_at TEXT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(course_pk, lecture_sequence)
);

CREATE TABLE IF NOT EXISTS recordings (
    recording_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE CASCADE,
    master_audio_path TEXT NOT NULL,
    format TEXT,
    duration_sec REAL,
    sample_rate INTEGER,
    channels INTEGER,
    file_size INTEGER,
    sha256 TEXT,
    quality_status TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS recording_sources (
    source_pk TEXT PRIMARY KEY,
    recording_pk TEXT NOT NULL UNIQUE REFERENCES recordings(recording_pk) ON DELETE CASCADE,
    lecture_pk TEXT NOT NULL UNIQUE REFERENCES lectures(lecture_pk) ON DELETE CASCADE,
    source_type TEXT NOT NULL,
    original_path TEXT NOT NULL,
    preserved_path TEXT NOT NULL,
    original_name TEXT NOT NULL,
    original_format TEXT NOT NULL,
    original_file_size INTEGER NOT NULL CHECK (original_file_size >= 0),
    source_sha256 TEXT NOT NULL UNIQUE,
    imported_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS markers (
    marker_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE CASCADE,
    timestamp_sec REAL NOT NULL CHECK (timestamp_sec >= 0),
    marker_type TEXT NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resources (
    resource_pk TEXT PRIMARY KEY,
    course_pk TEXT NOT NULL REFERENCES courses(course_pk) ON DELETE CASCADE,
    resource_type TEXT NOT NULL,
    file_path_or_url TEXT NOT NULL,
    file_name TEXT,
    mime_type TEXT,
    sha256 TEXT,
    parse_status TEXT,
    indexed_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resource_versions (
    version_pk TEXT PRIMARY KEY,
    resource_pk TEXT NOT NULL REFERENCES resources(resource_pk) ON DELETE CASCADE,
    sha256 TEXT NOT NULL,
    preserved_path TEXT,
    file_size INTEGER,
    parser_name TEXT NOT NULL,
    parser_version TEXT NOT NULL,
    parse_status TEXT NOT NULL,
    parsed_artifact_path TEXT,
    warning_count INTEGER NOT NULL DEFAULT 0 CHECK (warning_count >= 0),
    created_at TEXT NOT NULL,
    indexed_at TEXT,
    UNIQUE(resource_pk, sha256, parser_version)
);

CREATE TABLE IF NOT EXISTS resource_blocks (
    block_pk TEXT PRIMARY KEY,
    version_pk TEXT NOT NULL REFERENCES resource_versions(version_pk) ON DELETE CASCADE,
    resource_pk TEXT NOT NULL REFERENCES resources(resource_pk) ON DELETE CASCADE,
    block_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
    block_type TEXT NOT NULL,
    locator_json TEXT NOT NULL,
    text TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(version_pk, block_id)
);

CREATE TABLE IF NOT EXISTS lecture_resource_bindings (
    binding_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE CASCADE,
    resource_pk TEXT NOT NULL REFERENCES resources(resource_pk) ON DELETE CASCADE,
    version_pk TEXT NOT NULL REFERENCES resource_versions(version_pk) ON DELETE RESTRICT,
    role TEXT NOT NULL DEFAULT 'PRIMARY',
    selected_by TEXT NOT NULL DEFAULT 'USER',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(lecture_pk, resource_pk)
);

CREATE TABLE IF NOT EXISTS resource_visuals (
    visual_pk TEXT PRIMARY KEY,
    version_pk TEXT NOT NULL REFERENCES resource_versions(version_pk) ON DELETE CASCADE,
    resource_pk TEXT NOT NULL REFERENCES resources(resource_pk) ON DELETE CASCADE,
    visual_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
    locator_json TEXT NOT NULL,
    image_path TEXT NOT NULL,
    image_sha256 TEXT NOT NULL,
    width_px INTEGER NOT NULL CHECK (width_px > 0),
    height_px INTEGER NOT NULL CHECK (height_px > 0),
    importance TEXT NOT NULL,
    features_json TEXT NOT NULL,
    renderer TEXT NOT NULL,
    render_status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(version_pk, visual_id)
);

CREATE TABLE IF NOT EXISTS resource_visual_analyses (
    analysis_pk TEXT PRIMARY KEY,
    visual_pk TEXT NOT NULL REFERENCES resource_visuals(visual_pk) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    output_json TEXT NOT NULL,
    output_path TEXT NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    estimated_cost REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(visual_pk, provider, model, prompt_version, input_hash)
);

CREATE TABLE IF NOT EXISTS course_lexicon_builds (
    build_pk TEXT PRIMARY KEY,
    course_pk TEXT NOT NULL REFERENCES courses(course_pk) ON DELETE CASCADE,
    input_hash TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    artifact_path TEXT NOT NULL,
    term_count INTEGER NOT NULL DEFAULT 0 CHECK (term_count >= 0),
    alias_count INTEGER NOT NULL DEFAULT 0 CHECK (alias_count >= 0),
    evidence_count INTEGER NOT NULL DEFAULT 0 CHECK (evidence_count >= 0),
    visual_analysis_count INTEGER NOT NULL DEFAULT 0 CHECK (visual_analysis_count >= 0),
    created_at TEXT NOT NULL,
    UNIQUE(course_pk, input_hash, extractor_version)
);

CREATE TABLE IF NOT EXISTS course_lexicon_terms (
    term_pk TEXT PRIMARY KEY,
    build_pk TEXT NOT NULL REFERENCES course_lexicon_builds(build_pk) ON DELETE CASCADE,
    course_pk TEXT NOT NULL REFERENCES courses(course_pk) ON DELETE CASCADE,
    canonical_term TEXT NOT NULL,
    normalized_term TEXT NOT NULL,
    term_type TEXT NOT NULL,
    score REAL NOT NULL,
    occurrence_count INTEGER NOT NULL DEFAULT 0 CHECK (occurrence_count >= 0),
    resource_count INTEGER NOT NULL DEFAULT 0 CHECK (resource_count >= 0),
    visual_support_count INTEGER NOT NULL DEFAULT 0 CHECK (visual_support_count >= 0),
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at TEXT NOT NULL,
    UNIQUE(build_pk, normalized_term)
);

CREATE TABLE IF NOT EXISTS course_lexicon_aliases (
    alias_pk TEXT PRIMARY KEY,
    term_pk TEXT NOT NULL REFERENCES course_lexicon_terms(term_pk) ON DELETE CASCADE,
    alias TEXT NOT NULL,
    normalized_alias TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(term_pk, normalized_alias)
);

CREATE TABLE IF NOT EXISTS course_lexicon_evidence (
    evidence_pk TEXT PRIMARY KEY,
    term_pk TEXT NOT NULL REFERENCES course_lexicon_terms(term_pk) ON DELETE CASCADE,
    source_type TEXT NOT NULL,
    resource_pk TEXT REFERENCES resources(resource_pk) ON DELETE SET NULL,
    version_pk TEXT REFERENCES resource_versions(version_pk) ON DELETE SET NULL,
    block_pk TEXT REFERENCES resource_blocks(block_pk) ON DELETE SET NULL,
    visual_pk TEXT REFERENCES resource_visuals(visual_pk) ON DELETE SET NULL,
    analysis_pk TEXT REFERENCES resource_visual_analyses(analysis_pk) ON DELETE SET NULL,
    resource_type TEXT,
    resource_name TEXT,
    locator_json TEXT NOT NULL,
    matched_text TEXT NOT NULL,
    weight REAL NOT NULL DEFAULT 1.0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    job_pk TEXT PRIMARY KEY,
    lecture_pk TEXT REFERENCES lectures(lecture_pk) ON DELETE CASCADE,
    job_type TEXT NOT NULL,
    state TEXT NOT NULL,
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    last_error_code TEXT,
    last_error_message TEXT,
    started_at TEXT,
    completed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job_events (
    event_pk TEXT PRIMARY KEY,
    job_pk TEXT NOT NULL REFERENCES jobs(job_pk) ON DELETE CASCADE,
    from_state TEXT,
    to_state TEXT NOT NULL,
    reason TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS artifacts (
    artifact_pk TEXT PRIMARY KEY,
    lecture_pk TEXT REFERENCES lectures(lecture_pk) ON DELETE CASCADE,
    artifact_type TEXT NOT NULL,
    file_path TEXT NOT NULL,
    schema_version TEXT,
    sha256 TEXT,
    producer TEXT,
    producer_version TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transcript_segments (
    segment_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE CASCADE,
    transcript_level TEXT NOT NULL,
    segment_id TEXT NOT NULL,
    start_sec REAL NOT NULL,
    end_sec REAL NOT NULL,
    text TEXT NOT NULL,
    language TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(lecture_pk, transcript_level, segment_id)
);

CREATE TABLE IF NOT EXISTS ambiguities (
    ambiguity_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE CASCADE,
    segment_id TEXT,
    start_sec REAL,
    end_sec REAL,
    raw_text TEXT,
    risk_type TEXT NOT NULL,
    risk_level TEXT NOT NULL,
    status TEXT NOT NULL,
    selected_candidate TEXT,
    manual_resolution TEXT,
    created_at TEXT NOT NULL,
    resolved_at TEXT
);


-- Stage 7.1 immutable ambiguity/resolution foundation. The older `ambiguities`
-- table remains in place for backward compatibility; new Stage 7 code uses the
-- normalized transcript_ambiguities/* tables below.
CREATE TABLE IF NOT EXISTS transcript_ambiguities (
    ambiguity_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE CASCADE,
    segment_pk TEXT NOT NULL REFERENCES transcript_segments(segment_pk) ON DELETE RESTRICT,
    raw_start_char INTEGER NOT NULL CHECK (raw_start_char >= 0),
    raw_end_char INTEGER NOT NULL CHECK (raw_end_char > raw_start_char),
    start_sec REAL CHECK (start_sec IS NULL OR start_sec >= 0),
    end_sec REAL CHECK (end_sec IS NULL OR end_sec >= 0),
    raw_text TEXT NOT NULL CHECK (length(raw_text) > 0),
    ambiguity_type TEXT NOT NULL CHECK (ambiguity_type IN ('TECHNICAL_TERM', 'ACRONYM')),
    detection_method TEXT NOT NULL,
    detection_score REAL CHECK (detection_score IS NULL OR (detection_score >= 0 AND detection_score <= 1)),
    status TEXT NOT NULL CHECK (status IN (
        'DETECTED', 'CANDIDATES_READY', 'AUTO_RESOLVED', 'REVIEW_REQUIRED',
        'UNRESOLVED', 'MANUALLY_ACCEPTED', 'MANUALLY_REJECTED'
    )),
    detector_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (end_sec IS NULL OR start_sec IS NULL OR end_sec >= start_sec),
    UNIQUE(segment_pk, raw_start_char, raw_end_char, detector_version)
);

CREATE TABLE IF NOT EXISTS ambiguity_candidates (
    candidate_pk TEXT PRIMARY KEY,
    ambiguity_pk TEXT NOT NULL REFERENCES transcript_ambiguities(ambiguity_pk) ON DELETE RESTRICT,
    candidate_text TEXT NOT NULL CHECK (length(candidate_text) > 0),
    term_pk TEXT REFERENCES course_lexicon_terms(term_pk) ON DELETE RESTRICT,
    alias_pk TEXT REFERENCES course_lexicon_aliases(alias_pk) ON DELETE RESTRICT,
    candidate_source TEXT NOT NULL CHECK (candidate_source IN (
        'LECTURE_LEXICON', 'PRIMARY_RESOURCE', 'VALIDATED_ALIAS', 'LLM_UNVERIFIED'
    )),
    generator_version TEXT NOT NULL,
    lexical_score REAL CHECK (lexical_score IS NULL OR (lexical_score >= 0 AND lexical_score <= 1)),
    context_score REAL CHECK (context_score IS NULL OR (context_score >= 0 AND context_score <= 1)),
    semantic_score REAL CHECK (semantic_score IS NULL OR (semantic_score >= 0 AND semantic_score <= 1)),
    final_score REAL CHECK (final_score IS NULL OR (final_score >= 0 AND final_score <= 1)),
    rank INTEGER NOT NULL CHECK (rank > 0),
    eligible_for_auto_resolution INTEGER NOT NULL DEFAULT 0 CHECK (eligible_for_auto_resolution IN (0, 1)),
    created_at TEXT NOT NULL,
    CHECK (candidate_source != 'LLM_UNVERIFIED' OR eligible_for_auto_resolution = 0),
    CHECK (candidate_source != 'VALIDATED_ALIAS' OR alias_pk IS NOT NULL),
    UNIQUE(ambiguity_pk, candidate_text, candidate_source, generator_version)
);

CREATE TABLE IF NOT EXISTS ambiguity_evidence (
    evidence_pk TEXT PRIMARY KEY,
    candidate_pk TEXT NOT NULL REFERENCES ambiguity_candidates(candidate_pk) ON DELETE RESTRICT,
    evidence_type TEXT NOT NULL CHECK (evidence_type IN (
        'TRANSCRIPT_CONTEXT', 'PRIMARY_RESOURCE', 'COURSE_LEXICON',
        'VALIDATED_ALIAS', 'UNCLEAR_MARKER', 'COURSE_CONTEXT'
    )),
    resource_pk TEXT REFERENCES resources(resource_pk) ON DELETE RESTRICT,
    version_pk TEXT REFERENCES resource_versions(version_pk) ON DELETE RESTRICT,
    block_pk TEXT REFERENCES resource_blocks(block_pk) ON DELETE RESTRICT,
    transcript_segment_pk TEXT REFERENCES transcript_segments(segment_pk) ON DELETE RESTRICT,
    marker_pk TEXT REFERENCES markers(marker_pk) ON DELETE RESTRICT,
    excerpt TEXT NOT NULL,
    strength REAL NOT NULL DEFAULT 1.0 CHECK (strength >= 0 AND strength <= 1),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ambiguity_resolutions (
    resolution_pk TEXT PRIMARY KEY,
    ambiguity_pk TEXT NOT NULL REFERENCES transcript_ambiguities(ambiguity_pk) ON DELETE RESTRICT,
    selected_candidate_pk TEXT REFERENCES ambiguity_candidates(candidate_pk) ON DELETE RESTRICT,
    resolved_text TEXT,
    resolution_status TEXT NOT NULL CHECK (resolution_status IN (
        'AUTO_RESOLVED', 'REVIEW_REQUIRED', 'UNRESOLVED',
        'MANUALLY_ACCEPTED', 'MANUALLY_REJECTED'
    )),
    resolution_method TEXT NOT NULL CHECK (resolution_method IN ('DETERMINISTIC', 'LLM', 'HUMAN')),
    resolver_version TEXT NOT NULL,
    confidence REAL CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
    auto_resolution_eligible INTEGER NOT NULL DEFAULT 0 CHECK (auto_resolution_eligible IN (0, 1)),
    reason TEXT,
    created_at TEXT NOT NULL,
    reviewed_at TEXT,
    CHECK (
        (resolution_status = 'AUTO_RESOLVED' AND selected_candidate_pk IS NOT NULL AND resolved_text IS NOT NULL)
        OR (resolution_status = 'MANUALLY_ACCEPTED' AND resolved_text IS NOT NULL)
        OR (resolution_status IN ('REVIEW_REQUIRED', 'UNRESOLVED', 'MANUALLY_REJECTED') AND resolved_text IS NULL)
    )
);

CREATE TABLE IF NOT EXISTS golden_transcript_versions (
    golden_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
    version_number INTEGER NOT NULL CHECK (version_number > 0),
    source_transcript_level TEXT NOT NULL DEFAULT 'RAW' CHECK (source_transcript_level = 'RAW'),
    raw_snapshot_hash TEXT NOT NULL,
    resolution_snapshot_hash TEXT NOT NULL,
    artifact_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    producer_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(lecture_pk, version_number),
    UNIQUE(lecture_pk, raw_snapshot_hash, resolution_snapshot_hash)
);

CREATE TABLE IF NOT EXISTS golden_transcript_resolution_links (
    link_pk TEXT PRIMARY KEY,
    golden_pk TEXT NOT NULL REFERENCES golden_transcript_versions(golden_pk) ON DELETE RESTRICT,
    resolution_pk TEXT NOT NULL REFERENCES ambiguity_resolutions(resolution_pk) ON DELETE RESTRICT,
    output_start_char INTEGER CHECK (output_start_char IS NULL OR output_start_char >= 0),
    output_end_char INTEGER CHECK (output_end_char IS NULL OR output_end_char >= 0),
    created_at TEXT NOT NULL,
    CHECK (output_end_char IS NULL OR output_start_char IS NULL OR output_end_char >= output_start_char),
    UNIQUE(golden_pk, resolution_pk)
);



CREATE TABLE IF NOT EXISTS benchmark_samples (
    sample_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
    segment_pk TEXT NOT NULL REFERENCES transcript_segments(segment_pk) ON DELETE RESTRICT,
    sample_id TEXT NOT NULL,
    sample_kind TEXT NOT NULL CHECK (sample_kind IN (
        'RANDOM', 'TECHNICAL_DENSE', 'KNOWN_DIFFICULT', 'AMBIGUITY',
        'CODE_IDENTIFIER', 'OTHER'
    )),
    raw_snapshot_hash TEXT NOT NULL,
    notes TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(lecture_pk, sample_id)
);

CREATE TABLE IF NOT EXISTS gold_reference_versions (
    gold_reference_pk TEXT PRIMARY KEY,
    sample_pk TEXT NOT NULL REFERENCES benchmark_samples(sample_pk) ON DELETE RESTRICT,
    version_number INTEGER NOT NULL CHECK (version_number > 0),
    source_raw_snapshot_hash TEXT NOT NULL,
    artifact_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    text_sha256 TEXT NOT NULL,
    technical_terms_json TEXT NOT NULL DEFAULT '[]',
    annotator TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(sample_pk, version_number),
    UNIQUE(sample_pk, source_raw_snapshot_hash, text_sha256, technical_terms_json)
);

CREATE TABLE IF NOT EXISTS benchmark_evaluation_runs (
    evaluation_run_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
    canonical_pk TEXT NOT NULL REFERENCES golden_transcript_versions(golden_pk) ON DELETE RESTRICT,
    detector_version TEXT NOT NULL,
    metrics_version TEXT NOT NULL,
    benchmark_set_hash TEXT NOT NULL,
    sample_count INTEGER NOT NULL CHECK (sample_count > 0),
    report_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(lecture_pk, canonical_pk, detector_version, metrics_version, benchmark_set_hash)
);

CREATE TABLE IF NOT EXISTS claims (
    claim_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE CASCADE,
    claim_id TEXT NOT NULL,
    claim_type TEXT NOT NULL,
    topic TEXT,
    claim_text_en TEXT NOT NULL,
    risk_level TEXT,
    verification_status TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(lecture_pk, claim_id)
);

CREATE TABLE IF NOT EXISTS claim_evidence (
    evidence_pk TEXT PRIMARY KEY,
    claim_pk TEXT NOT NULL REFERENCES claims(claim_pk) ON DELETE CASCADE,
    source_type TEXT NOT NULL,
    source_id TEXT NOT NULL,
    start_sec REAL,
    end_sec REAL,
    locator TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_runs (
    model_run_pk TEXT PRIMARY KEY,
    lecture_pk TEXT REFERENCES lectures(lecture_pk) ON DELETE CASCADE,
    stage TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT,
    input_hash TEXT,
    output_hash TEXT,
    latency_ms INTEGER,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evaluations (
    evaluation_pk TEXT PRIMARY KEY,
    lecture_pk TEXT REFERENCES lectures(lecture_pk) ON DELETE CASCADE,
    evaluation_type TEXT NOT NULL,
    model_run_pk TEXT REFERENCES model_runs(model_run_pk) ON DELETE SET NULL,
    metric_name TEXT NOT NULL,
    metric_value REAL NOT NULL,
    dataset_version TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cost_usage (
    cost_pk TEXT PRIMARY KEY,
    lecture_pk TEXT REFERENCES lectures(lecture_pk) ON DELETE CASCADE,
    model_run_pk TEXT REFERENCES model_runs(model_run_pk) ON DELETE SET NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    audio_minutes REAL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    estimated_cost REAL NOT NULL DEFAULT 0,
    currency TEXT NOT NULL DEFAULT 'USD',
    pricing_version TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_recording_sources_lecture
    ON recording_sources(lecture_pk);
CREATE INDEX IF NOT EXISTS idx_recording_sources_hash
    ON recording_sources(source_sha256);
CREATE INDEX IF NOT EXISTS idx_lectures_course_date
    ON lectures(course_pk, lecture_date);
CREATE INDEX IF NOT EXISTS idx_jobs_lecture_state
    ON jobs(lecture_pk, state);
CREATE INDEX IF NOT EXISTS idx_job_events_job_created
    ON job_events(job_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_artifacts_lecture_type
    ON artifacts(lecture_pk, artifact_type);
CREATE INDEX IF NOT EXISTS idx_resources_course_type
    ON resources(course_pk, resource_type);
CREATE INDEX IF NOT EXISTS idx_resource_versions_resource_created
    ON resource_versions(resource_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_resource_blocks_resource_ordinal
    ON resource_blocks(resource_pk, ordinal);
CREATE INDEX IF NOT EXISTS idx_resource_blocks_version_ordinal
    ON resource_blocks(version_pk, ordinal);
CREATE INDEX IF NOT EXISTS idx_resource_visuals_version_ordinal
    ON resource_visuals(version_pk, ordinal);
CREATE INDEX IF NOT EXISTS idx_resource_visuals_importance
    ON resource_visuals(resource_pk, importance);
CREATE INDEX IF NOT EXISTS idx_resource_visual_analyses_visual
    ON resource_visual_analyses(visual_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_course_lexicon_builds_course_created
    ON course_lexicon_builds(course_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_course_lexicon_terms_build_score
    ON course_lexicon_terms(build_pk, score DESC);
CREATE INDEX IF NOT EXISTS idx_course_lexicon_terms_course_normalized
    ON course_lexicon_terms(course_pk, normalized_term);
CREATE INDEX IF NOT EXISTS idx_course_lexicon_aliases_normalized
    ON course_lexicon_aliases(normalized_alias);
CREATE INDEX IF NOT EXISTS idx_course_lexicon_evidence_term
    ON course_lexicon_evidence(term_pk);
CREATE INDEX IF NOT EXISTS idx_segments_lecture_level
    ON transcript_segments(lecture_pk, transcript_level);
CREATE INDEX IF NOT EXISTS idx_ambiguities_lecture_status
    ON ambiguities(lecture_pk, status);
CREATE INDEX IF NOT EXISTS idx_transcript_ambiguities_lecture_status
    ON transcript_ambiguities(lecture_pk, status);
CREATE INDEX IF NOT EXISTS idx_transcript_ambiguities_segment
    ON transcript_ambiguities(segment_pk, raw_start_char);
CREATE INDEX IF NOT EXISTS idx_ambiguity_candidates_parent_rank
    ON ambiguity_candidates(ambiguity_pk, rank);
CREATE INDEX IF NOT EXISTS idx_ambiguity_evidence_candidate
    ON ambiguity_evidence(candidate_pk);
CREATE INDEX IF NOT EXISTS idx_ambiguity_resolutions_parent_created
    ON ambiguity_resolutions(ambiguity_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_golden_transcripts_lecture_version
    ON golden_transcript_versions(lecture_pk, version_number);
CREATE INDEX IF NOT EXISTS idx_golden_links_golden
    ON golden_transcript_resolution_links(golden_pk);
CREATE INDEX IF NOT EXISTS idx_benchmark_samples_lecture_kind
    ON benchmark_samples(lecture_pk, sample_kind);
CREATE INDEX IF NOT EXISTS idx_gold_reference_versions_sample_version
    ON gold_reference_versions(sample_pk, version_number);
CREATE INDEX IF NOT EXISTS idx_benchmark_evaluation_runs_lecture_created
    ON benchmark_evaluation_runs(lecture_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_claims_lecture_verification
    ON claims(lecture_pk, verification_status);
"""


def initialize_database(db_path: str | Path) -> None:
    conn = open_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.execute(
            "INSERT INTO schema_meta(key, value) VALUES('schema_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (str(SCHEMA_VERSION),),
        )
        conn.commit()
    finally:
        conn.close()
