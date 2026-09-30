from __future__ import annotations

from pathlib import Path

from .connection import open_connection


SCHEMA_VERSION = 22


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



-- Stage 8.0 grounded-evidence/atomic-claim foundation. The earlier generic
-- `claims`/`claim_evidence` tables are intentionally preserved for backward
-- compatibility. Stage 8 code writes only to the normalized tables below.
CREATE TABLE IF NOT EXISTS claim_extraction_runs (
    run_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
    canonical_pk TEXT NOT NULL REFERENCES golden_transcript_versions(golden_pk) ON DELETE RESTRICT,
    canonical_sha256 TEXT NOT NULL,
    canonical_text_sha256 TEXT NOT NULL,
    contract_version TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    model_run_pk TEXT REFERENCES model_runs(model_run_pk) ON DELETE SET NULL,
    status TEXT NOT NULL CHECK (status IN ('PREPARED', 'COMPLETED', 'FAILED')),
    created_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE(canonical_pk, contract_version, extractor_version, input_hash)
);

CREATE TABLE IF NOT EXISTS atomic_claims (
    claim_pk TEXT PRIMARY KEY,
    run_pk TEXT NOT NULL REFERENCES claim_extraction_runs(run_pk) ON DELETE RESTRICT,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
    claim_id TEXT NOT NULL,
    claim_type TEXT NOT NULL CHECK (claim_type = 'LECTURE_CLAIM'),
    claim_category TEXT NOT NULL CHECK (claim_category IN (
        'DEFINITION', 'EXPLANATION', 'EXAMPLE', 'PROCEDURE',
        'RESULT', 'ADMINISTRATIVE', 'OTHER'
    )),
    claim_text TEXT NOT NULL CHECK (length(trim(claim_text)) > 0),
    source_language TEXT,
    concept_key TEXT,
    claim_status TEXT NOT NULL CHECK (claim_status IN ('EXTRACTED', 'UNCERTAIN', 'BLOCKED')),
    speaker_role TEXT,
    speaker_label TEXT,
    uncertainty_reason TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(run_pk, claim_id)
);

CREATE TABLE IF NOT EXISTS claim_evidence_spans (
    evidence_pk TEXT PRIMARY KEY,
    claim_pk TEXT NOT NULL REFERENCES atomic_claims(claim_pk) ON DELETE RESTRICT,
    evidence_role TEXT NOT NULL CHECK (evidence_role IN (
        'CLAIM_SUPPORT', 'RESOURCE_CONTEXT', 'CONFLICT_CONTEXT'
    )),
    source_type TEXT NOT NULL CHECK (source_type IN (
        'CANONICAL_TRANSCRIPT', 'PRIMARY_RESOURCE', 'COURSE_CONTEXT'
    )),
    canonical_pk TEXT REFERENCES golden_transcript_versions(golden_pk) ON DELETE RESTRICT,
    canonical_text_sha256 TEXT,
    segment_id TEXT,
    start_char INTEGER CHECK (start_char IS NULL OR start_char >= 0),
    end_char INTEGER CHECK (end_char IS NULL OR end_char >= 0),
    segment_start_char INTEGER CHECK (segment_start_char IS NULL OR segment_start_char >= 0),
    segment_end_char INTEGER CHECK (segment_end_char IS NULL OR segment_end_char >= 0),
    excerpt TEXT NOT NULL CHECK (length(excerpt) > 0),
    start_sec REAL CHECK (start_sec IS NULL OR start_sec >= 0),
    end_sec REAL CHECK (end_sec IS NULL OR end_sec >= 0),
    resource_pk TEXT REFERENCES resources(resource_pk) ON DELETE RESTRICT,
    version_pk TEXT REFERENCES resource_versions(version_pk) ON DELETE RESTRICT,
    block_pk TEXT REFERENCES resource_blocks(block_pk) ON DELETE RESTRICT,
    locator_json TEXT,
    source_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (end_char IS NULL OR start_char IS NULL OR end_char > start_char),
    CHECK (segment_end_char IS NULL OR segment_start_char IS NULL OR segment_end_char > segment_start_char),
    CHECK (end_sec IS NULL OR start_sec IS NULL OR end_sec >= start_sec),
    CHECK (
        (source_type = 'CANONICAL_TRANSCRIPT'
            AND canonical_pk IS NOT NULL
            AND canonical_text_sha256 IS NOT NULL
            AND start_char IS NOT NULL
            AND end_char IS NOT NULL
            AND resource_pk IS NULL AND version_pk IS NULL AND block_pk IS NULL
            AND evidence_role = 'CLAIM_SUPPORT')
        OR
        (source_type IN ('PRIMARY_RESOURCE', 'COURSE_CONTEXT')
            AND canonical_pk IS NULL
            AND canonical_text_sha256 IS NULL
            AND start_char IS NULL AND end_char IS NULL
            AND resource_pk IS NOT NULL AND version_pk IS NOT NULL AND block_pk IS NOT NULL
            AND evidence_role IN ('RESOURCE_CONTEXT', 'CONFLICT_CONTEXT'))
    )
);

CREATE TABLE IF NOT EXISTS claim_ambiguity_dependencies (
    dependency_pk TEXT PRIMARY KEY,
    claim_pk TEXT NOT NULL REFERENCES atomic_claims(claim_pk) ON DELETE RESTRICT,
    ambiguity_pk TEXT NOT NULL REFERENCES transcript_ambiguities(ambiguity_pk) ON DELETE RESTRICT,
    dependency_type TEXT NOT NULL CHECK (dependency_type IN ('MEANING_CRITICAL', 'CONTEXTUAL')),
    ambiguity_status_snapshot TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(claim_pk, ambiguity_pk, dependency_type)
);

CREATE TABLE IF NOT EXISTS claim_relations (
    relation_pk TEXT PRIMARY KEY,
    run_pk TEXT NOT NULL REFERENCES claim_extraction_runs(run_pk) ON DELETE RESTRICT,
    source_claim_pk TEXT NOT NULL REFERENCES atomic_claims(claim_pk) ON DELETE RESTRICT,
    target_claim_pk TEXT NOT NULL REFERENCES atomic_claims(claim_pk) ON DELETE RESTRICT,
    relation_type TEXT NOT NULL CHECK (relation_type = 'OVERLAP_DUPLICATE_OF'),
    created_at TEXT NOT NULL,
    CHECK (source_claim_pk != target_claim_pk),
    UNIQUE(source_claim_pk, target_claim_pk, relation_type)
);

CREATE TABLE IF NOT EXISTS concept_grouping_runs (
    grouping_run_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
    claim_run_pk TEXT NOT NULL REFERENCES claim_extraction_runs(run_pk) ON DELETE RESTRICT,
    claim_snapshot_sha256 TEXT NOT NULL,
    contract_version TEXT NOT NULL,
    grouper_version TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    model_run_pk TEXT REFERENCES model_runs(model_run_pk) ON DELETE SET NULL,
    status TEXT NOT NULL CHECK (status IN ('PREPARED', 'COMPLETED', 'FAILED')),
    artifact_path TEXT,
    artifact_sha256 TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE(claim_run_pk, contract_version, grouper_version, input_hash)
);

CREATE TABLE IF NOT EXISTS concept_groups (
    concept_pk TEXT PRIMARY KEY,
    grouping_run_pk TEXT NOT NULL REFERENCES concept_grouping_runs(grouping_run_pk) ON DELETE RESTRICT,
    concept_id TEXT NOT NULL,
    display_name TEXT NOT NULL CHECK (length(trim(display_name)) > 0),
    normalized_name TEXT NOT NULL CHECK (length(trim(normalized_name)) > 0),
    concept_class TEXT NOT NULL CHECK (concept_class IN ('ACADEMIC', 'LAB_PROCEDURE', 'ADMINISTRATIVE', 'OTHER')),
    sort_order INTEGER NOT NULL CHECK (sort_order > 0),
    created_at TEXT NOT NULL,
    UNIQUE(grouping_run_pk, concept_id),
    UNIQUE(grouping_run_pk, concept_class, normalized_name)
);

CREATE TABLE IF NOT EXISTS concept_group_memberships (
    membership_pk TEXT PRIMARY KEY,
    grouping_run_pk TEXT NOT NULL REFERENCES concept_grouping_runs(grouping_run_pk) ON DELETE RESTRICT,
    concept_pk TEXT NOT NULL REFERENCES concept_groups(concept_pk) ON DELETE RESTRICT,
    claim_pk TEXT NOT NULL REFERENCES atomic_claims(claim_pk) ON DELETE RESTRICT,
    member_order INTEGER NOT NULL CHECK (member_order > 0),
    created_at TEXT NOT NULL,
    UNIQUE(grouping_run_pk, claim_pk),
    UNIQUE(concept_pk, claim_pk)
);

-- Stage 9.1 deterministic bilingual-note foundation. Stage 9 remains DRAFT-only;
-- publication/verification is deferred to Stage 10.
CREATE TABLE IF NOT EXISTS note_generation_runs (
    note_run_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
    canonical_pk TEXT NOT NULL REFERENCES golden_transcript_versions(golden_pk) ON DELETE RESTRICT,
    claim_run_pk TEXT NOT NULL REFERENCES claim_extraction_runs(run_pk) ON DELETE RESTRICT,
    grouping_run_pk TEXT NOT NULL REFERENCES concept_grouping_runs(grouping_run_pk) ON DELETE RESTRICT,
    canonical_sha256 TEXT NOT NULL,
    claim_snapshot_sha256 TEXT NOT NULL,
    grouping_artifact_sha256 TEXT NOT NULL,
    contract_version TEXT NOT NULL,
    generator_version TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    provider TEXT,
    model TEXT,
    reasoning_effort TEXT,
    prompt_version TEXT,
    prompt_sha256 TEXT,
    output_schema_sha256 TEXT,
    model_run_pk TEXT REFERENCES model_runs(model_run_pk) ON DELETE SET NULL,
    status TEXT NOT NULL CHECK (status IN ('PREPARED', 'COMPLETED', 'FAILED')),
    artifact_path TEXT,
    artifact_sha256 TEXT,
    preview_path TEXT,
    preview_sha256 TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE(grouping_run_pk, contract_version, generator_version, input_hash)
);

CREATE TABLE IF NOT EXISTS note_concept_sections (
    section_pk TEXT PRIMARY KEY,
    note_run_pk TEXT NOT NULL REFERENCES note_generation_runs(note_run_pk) ON DELETE RESTRICT,
    concept_pk TEXT NOT NULL REFERENCES concept_groups(concept_pk) ON DELETE RESTRICT,
    concept_id TEXT NOT NULL,
    concept_class TEXT NOT NULL CHECK (concept_class IN ('ACADEMIC', 'LAB_PROCEDURE', 'ADMINISTRATIVE', 'OTHER')),
    display_name_en TEXT NOT NULL CHECK (length(trim(display_name_en)) > 0),
    display_name_ko TEXT NOT NULL CHECK (length(trim(display_name_ko)) > 0),
    section_order INTEGER NOT NULL CHECK (section_order > 0),
    created_at TEXT NOT NULL,
    UNIQUE(note_run_pk, concept_pk),
    UNIQUE(note_run_pk, section_order)
);

CREATE TABLE IF NOT EXISTS note_summary_units (
    summary_unit_pk TEXT PRIMARY KEY,
    note_run_pk TEXT NOT NULL REFERENCES note_generation_runs(note_run_pk) ON DELETE RESTRICT,
    section_pk TEXT NOT NULL REFERENCES note_concept_sections(section_pk) ON DELETE RESTRICT,
    pair_id TEXT NOT NULL,
    language TEXT NOT NULL CHECK (language IN ('EN', 'KO')),
    unit_type TEXT NOT NULL CHECK (unit_type IN ('BULLET', 'STEP')),
    position INTEGER NOT NULL CHECK (position > 0),
    text TEXT NOT NULL CHECK (length(trim(text)) > 0),
    created_at TEXT NOT NULL,
    UNIQUE(section_pk, pair_id, language),
    UNIQUE(section_pk, language, position)
);

CREATE TABLE IF NOT EXISTS note_summary_unit_claims (
    link_pk TEXT PRIMARY KEY,
    note_run_pk TEXT NOT NULL REFERENCES note_generation_runs(note_run_pk) ON DELETE RESTRICT,
    summary_unit_pk TEXT NOT NULL REFERENCES note_summary_units(summary_unit_pk) ON DELETE RESTRICT,
    claim_pk TEXT NOT NULL REFERENCES atomic_claims(claim_pk) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    UNIQUE(summary_unit_pk, claim_pk)
);

CREATE TABLE IF NOT EXISTS note_claim_coverage (
    coverage_pk TEXT PRIMARY KEY,
    note_run_pk TEXT NOT NULL REFERENCES note_generation_runs(note_run_pk) ON DELETE RESTRICT,
    section_pk TEXT NOT NULL REFERENCES note_concept_sections(section_pk) ON DELETE RESTRICT,
    claim_pk TEXT NOT NULL REFERENCES atomic_claims(claim_pk) ON DELETE RESTRICT,
    coverage_status TEXT NOT NULL CHECK (coverage_status IN ('USED_IN_SUMMARY', 'SUPPORTING_ONLY', 'REDUNDANT')),
    reason TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(note_run_pk, claim_pk)
);

CREATE TABLE IF NOT EXISTS note_ai_enrichments (
    enrichment_pk TEXT PRIMARY KEY,
    note_run_pk TEXT NOT NULL REFERENCES note_generation_runs(note_run_pk) ON DELETE RESTRICT,
    section_pk TEXT NOT NULL REFERENCES note_concept_sections(section_pk) ON DELETE RESTRICT,
    position INTEGER NOT NULL CHECK (position > 0),
    language TEXT NOT NULL CHECK (language = 'KO'),
    text TEXT NOT NULL CHECK (length(trim(text)) > 0),
    basis_type TEXT NOT NULL CHECK (basis_type = 'AI_GENERAL_KNOWLEDGE'),
    created_at TEXT NOT NULL,
    UNIQUE(section_pk, position)
);

-- Stage 10.1 independent-verification foundation. Verification results are
-- versioned and never mutate Stage 8 claims or Stage 9 draft content.
CREATE TABLE IF NOT EXISTS verification_runs (
    verification_run_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
    canonical_pk TEXT NOT NULL REFERENCES golden_transcript_versions(golden_pk) ON DELETE RESTRICT,
    claim_run_pk TEXT NOT NULL REFERENCES claim_extraction_runs(run_pk) ON DELETE RESTRICT,
    grouping_run_pk TEXT NOT NULL REFERENCES concept_grouping_runs(grouping_run_pk) ON DELETE RESTRICT,
    note_run_pk TEXT NOT NULL REFERENCES note_generation_runs(note_run_pk) ON DELETE RESTRICT,
    canonical_sha256 TEXT NOT NULL,
    claim_snapshot_sha256 TEXT NOT NULL,
    grouping_artifact_sha256 TEXT NOT NULL,
    note_artifact_sha256 TEXT NOT NULL,
    note_preview_sha256 TEXT NOT NULL,
    contract_version TEXT NOT NULL,
    verifier_version TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    provider TEXT,
    model TEXT,
    reasoning_effort TEXT,
    prompt_version TEXT,
    prompt_sha256 TEXT,
    output_schema_sha256 TEXT,
    model_run_pk TEXT REFERENCES model_runs(model_run_pk) ON DELETE SET NULL,
    status TEXT NOT NULL CHECK (status IN ('PREPARED', 'COMPLETED', 'FAILED')),
    report_path TEXT,
    report_sha256 TEXT,
    preview_path TEXT,
    preview_sha256 TEXT,
    gate_path TEXT,
    gate_sha256 TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE(note_run_pk, contract_version, verifier_version, input_hash)
);

CREATE TABLE IF NOT EXISTS verification_results (
    result_pk TEXT PRIMARY KEY,
    verification_run_pk TEXT NOT NULL REFERENCES verification_runs(verification_run_pk) ON DELETE RESTRICT,
    section_pk TEXT REFERENCES note_concept_sections(section_pk) ON DELETE RESTRICT,
    target_type TEXT NOT NULL CHECK (target_type IN ('ATOMIC_CLAIM', 'SUMMARY_UNIT', 'SUMMARY_PAIR', 'AI_ENRICHMENT', 'CONCEPT_SECTION')),
    target_pk TEXT NOT NULL,
    dimension TEXT NOT NULL CHECK (dimension IN ('CLAIM_GROUNDING', 'SUMMARY_GROUNDING', 'TRANSLATION_ALIGNMENT', 'RESOURCE_CONSISTENCY', 'AI_ENRICHMENT_VERIFICATION')),
    verdict TEXT NOT NULL CHECK (verdict IN ('SUPPORTED', 'PARTIALLY_SUPPORTED', 'CONTRADICTED', 'INSUFFICIENT_EVIDENCE')),
    severity TEXT NOT NULL CHECK (severity IN ('INFO', 'BLOCKING')),
    verification_basis TEXT NOT NULL CHECK (verification_basis IN ('CANONICAL_TRANSCRIPT', 'ATOMIC_CLAIMS', 'BILINGUAL_ALIGNMENT', 'PRIMARY_RESOURCE', 'INDEPENDENT_MODEL_CHECK')),
    rationale TEXT NOT NULL CHECK (length(trim(rationale)) > 0),
    created_at TEXT NOT NULL,
    UNIQUE(verification_run_pk, target_type, target_pk, dimension)
);

CREATE TABLE IF NOT EXISTS verification_evidence (
    evidence_pk TEXT PRIMARY KEY,
    verification_run_pk TEXT NOT NULL REFERENCES verification_runs(verification_run_pk) ON DELETE RESTRICT,
    result_pk TEXT NOT NULL REFERENCES verification_results(result_pk) ON DELETE RESTRICT,
    evidence_role TEXT NOT NULL CHECK (evidence_role IN ('SUPPORTING', 'CONFLICTING', 'CONTEXT')),
    source_type TEXT NOT NULL CHECK (source_type IN ('CANONICAL_TRANSCRIPT', 'ATOMIC_CLAIM', 'NOTE_SUMMARY_UNIT', 'PRIMARY_RESOURCE_BLOCK', 'AI_ENRICHMENT')),
    claim_evidence_pk TEXT REFERENCES claim_evidence_spans(evidence_pk) ON DELETE RESTRICT,
    claim_pk TEXT REFERENCES atomic_claims(claim_pk) ON DELETE RESTRICT,
    summary_unit_pk TEXT REFERENCES note_summary_units(summary_unit_pk) ON DELETE RESTRICT,
    enrichment_pk TEXT REFERENCES note_ai_enrichments(enrichment_pk) ON DELETE RESTRICT,
    resource_pk TEXT REFERENCES resources(resource_pk) ON DELETE RESTRICT,
    version_pk TEXT REFERENCES resource_versions(version_pk) ON DELETE RESTRICT,
    block_pk TEXT REFERENCES resource_blocks(block_pk) ON DELETE RESTRICT,
    source_sha256 TEXT,
    locator_json TEXT,
    created_at TEXT NOT NULL,
    CHECK (
        (source_type = 'CANONICAL_TRANSCRIPT' AND claim_evidence_pk IS NOT NULL AND claim_pk IS NULL AND summary_unit_pk IS NULL AND enrichment_pk IS NULL AND resource_pk IS NULL AND version_pk IS NULL AND block_pk IS NULL) OR
        (source_type = 'ATOMIC_CLAIM' AND claim_evidence_pk IS NULL AND claim_pk IS NOT NULL AND summary_unit_pk IS NULL AND enrichment_pk IS NULL AND resource_pk IS NULL AND version_pk IS NULL AND block_pk IS NULL) OR
        (source_type = 'NOTE_SUMMARY_UNIT' AND claim_evidence_pk IS NULL AND claim_pk IS NULL AND summary_unit_pk IS NOT NULL AND enrichment_pk IS NULL AND resource_pk IS NULL AND version_pk IS NULL AND block_pk IS NULL) OR
        (source_type = 'AI_ENRICHMENT' AND claim_evidence_pk IS NULL AND claim_pk IS NULL AND summary_unit_pk IS NULL AND enrichment_pk IS NOT NULL AND resource_pk IS NULL AND version_pk IS NULL AND block_pk IS NULL) OR
        (source_type = 'PRIMARY_RESOURCE_BLOCK' AND claim_evidence_pk IS NULL AND claim_pk IS NULL AND summary_unit_pk IS NULL AND enrichment_pk IS NULL AND resource_pk IS NOT NULL AND version_pk IS NOT NULL AND block_pk IS NOT NULL)
    ),
    UNIQUE(result_pk, source_type, claim_evidence_pk, claim_pk, summary_unit_pk, enrichment_pk, block_pk)
);

CREATE TABLE IF NOT EXISTS publication_gates (
    gate_pk TEXT PRIMARY KEY,
    verification_run_pk TEXT NOT NULL REFERENCES verification_runs(verification_run_pk) ON DELETE RESTRICT,
    target_type TEXT NOT NULL CHECK (target_type IN ('NOTE', 'CONCEPT_SECTION', 'SUMMARY_UNIT', 'AI_ENRICHMENT')),
    target_pk TEXT NOT NULL,
    gate_status TEXT NOT NULL CHECK (gate_status IN ('READY', 'HOLD', 'OMIT', 'READY_WITH_HELD_SECTIONS')),
    reason TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(verification_run_pk, target_type, target_pk)
);

CREATE TABLE IF NOT EXISTS publication_gate_blockers (
    blocker_pk TEXT PRIMARY KEY,
    gate_pk TEXT NOT NULL REFERENCES publication_gates(gate_pk) ON DELETE CASCADE,
    result_pk TEXT NOT NULL REFERENCES verification_results(result_pk) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    UNIQUE(gate_pk, result_pk)
);

-- Stage 10.3 immutable verification-resolution layer. Resolutions never mutate
-- Stage 8 claims, Stage 9 draft rows, or prior Stage 10 verification runs.
CREATE TABLE IF NOT EXISTS verification_resolution_runs (
    resolution_run_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
    source_verification_run_pk TEXT NOT NULL REFERENCES verification_runs(verification_run_pk) ON DELETE RESTRICT,
    source_note_run_pk TEXT NOT NULL REFERENCES note_generation_runs(note_run_pk) ON DELETE RESTRICT,
    contract_version TEXT NOT NULL,
    planner_version TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('PLANNED', 'IN_REVIEW', 'READY_FOR_REVERIFY', 'COMPLETED')),
    final_status TEXT CHECK (final_status IN ('READY', 'READY_WITH_WARNINGS', 'READY_WITH_HELD_SECTIONS', 'HOLD')),
    artifact_path TEXT,
    artifact_sha256 TEXT,
    report_path TEXT,
    report_sha256 TEXT,
    resolved_note_run_pk TEXT REFERENCES note_generation_runs(note_run_pk) ON DELETE RESTRICT,
    targeted_verification_run_pk TEXT REFERENCES verification_runs(verification_run_pk) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE(source_verification_run_pk, contract_version, planner_version, input_hash)
);

CREATE TABLE IF NOT EXISTS verification_resolutions (
    resolution_pk TEXT PRIMARY KEY,
    resolution_run_pk TEXT NOT NULL REFERENCES verification_resolution_runs(resolution_run_pk) ON DELETE CASCADE,
    result_pk TEXT NOT NULL REFERENCES verification_results(result_pk) ON DELETE RESTRICT,
    section_pk TEXT NOT NULL REFERENCES note_concept_sections(section_pk) ON DELETE RESTRICT,
    action TEXT NOT NULL CHECK (action IN ('REWRITE_SUMMARY_TO_EVIDENCE', 'ADD_SUPPORTING_CLAIM', 'REVISE_CLAIM_TO_EVIDENCE', 'OMIT_AI_ENRICHMENT', 'ACCEPT_RESOURCE_CONFLICT', 'KEEP_HOLD')),
    approval_state TEXT NOT NULL CHECK (approval_state IN ('AUTO_PROPOSED', 'HUMAN_APPROVED', 'APPLIED', 'REJECTED')),
    requires_human INTEGER NOT NULL CHECK (requires_human IN (0, 1)),
    rationale TEXT NOT NULL CHECK (length(trim(rationale)) > 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(resolution_run_pk, result_pk)
);

CREATE TABLE IF NOT EXISTS verification_resolution_overrides (
    override_pk TEXT PRIMARY KEY,
    resolution_run_pk TEXT NOT NULL REFERENCES verification_resolution_runs(resolution_run_pk) ON DELETE CASCADE,
    resolution_pk TEXT NOT NULL REFERENCES verification_resolutions(resolution_pk) ON DELETE CASCADE,
    target_type TEXT NOT NULL CHECK (target_type IN ('ATOMIC_CLAIM', 'SUMMARY_UNIT', 'SUMMARY_PAIR', 'AI_ENRICHMENT', 'CONCEPT_SECTION')),
    original_target_pk TEXT NOT NULL,
    replacement_text TEXT,
    replacement_text_ko TEXT,
    replacement_supporting_claims_json TEXT,
    omit_flag INTEGER NOT NULL DEFAULT 0 CHECK (omit_flag IN (0, 1)),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE(resolution_pk)
);

CREATE TABLE IF NOT EXISTS note_publication_runs (
    publication_run_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
    resolution_run_pk TEXT NOT NULL REFERENCES verification_resolution_runs(resolution_run_pk) ON DELETE RESTRICT,
    resolved_note_run_pk TEXT NOT NULL REFERENCES note_generation_runs(note_run_pk) ON DELETE RESTRICT,
    verification_run_pk TEXT NOT NULL REFERENCES verification_runs(verification_run_pk) ON DELETE RESTRICT,
    contract_version TEXT NOT NULL,
    renderer_version TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    vault_path TEXT NOT NULL,
    lecture_notes_dir TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('PREPARED', 'COMPLETED')),
    created_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE(resolution_run_pk, contract_version, renderer_version, input_hash)
);

CREATE TABLE IF NOT EXISTS published_notes (
    published_note_pk TEXT PRIMARY KEY,
    publication_run_pk TEXT NOT NULL REFERENCES note_publication_runs(publication_run_pk) ON DELETE RESTRICT,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
    version_number INTEGER NOT NULL CHECK (version_number > 0),
    output_path TEXT NOT NULL UNIQUE,
    content_sha256 TEXT NOT NULL CHECK (length(content_sha256) = 64),
    source_input_hash TEXT NOT NULL CHECK (length(source_input_hash) = 64),
    publication_status TEXT NOT NULL CHECK (publication_status IN ('READY', 'READY_WITH_WARNINGS', 'READY_WITH_HELD_SECTIONS')),
    held_section_count INTEGER NOT NULL CHECK (held_section_count >= 0),
    warning_count INTEGER NOT NULL CHECK (warning_count >= 0),
    -- Version numbers are scoped by publication target (vault_path + lecture_notes_dir)
    -- in repository logic. output_path remains globally unique and immutable.
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS concept_graph_runs (
    graph_run_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
    resolution_run_pk TEXT NOT NULL REFERENCES verification_resolution_runs(resolution_run_pk) ON DELETE RESTRICT,
    resolved_note_run_pk TEXT NOT NULL REFERENCES note_generation_runs(note_run_pk) ON DELETE RESTRICT,
    verification_run_pk TEXT NOT NULL REFERENCES verification_runs(verification_run_pk) ON DELETE RESTRICT,
    contract_version TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    input_hash TEXT NOT NULL CHECK (length(input_hash) = 64),
    provider TEXT,
    model TEXT,
    reasoning_effort TEXT,
    prompt_version TEXT,
    prompt_sha256 TEXT,
    output_schema_sha256 TEXT,
    status TEXT NOT NULL CHECK (status IN ('PREPARED', 'COMPLETED')),
    artifact_path TEXT,
    artifact_sha256 TEXT,
    report_path TEXT,
    report_sha256 TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE(resolution_run_pk, contract_version, extractor_version, input_hash)
);

CREATE TABLE IF NOT EXISTS knowledge_concepts (
    knowledge_concept_pk TEXT PRIMARY KEY,
    canonical_name_en TEXT NOT NULL CHECK (length(trim(canonical_name_en)) > 0),
    canonical_name_ko TEXT NOT NULL CHECK (length(trim(canonical_name_ko)) > 0),
    normalized_name TEXT NOT NULL CHECK (length(trim(normalized_name)) > 0),
    concept_kind TEXT NOT NULL CHECK (concept_kind IN ('ACADEMIC')),
    note_slug TEXT NOT NULL UNIQUE CHECK (length(trim(note_slug)) > 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(normalized_name, concept_kind)
);

CREATE TABLE IF NOT EXISTS knowledge_concept_aliases (
    alias_pk TEXT PRIMARY KEY,
    knowledge_concept_pk TEXT NOT NULL REFERENCES knowledge_concepts(knowledge_concept_pk) ON DELETE CASCADE,
    alias_text TEXT NOT NULL CHECK (length(trim(alias_text)) > 0),
    normalized_alias TEXT NOT NULL CHECK (length(trim(normalized_alias)) > 0),
    language TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(knowledge_concept_pk, normalized_alias)
);

CREATE TABLE IF NOT EXISTS knowledge_concept_mentions (
    mention_pk TEXT PRIMARY KEY,
    graph_run_pk TEXT NOT NULL REFERENCES concept_graph_runs(graph_run_pk) ON DELETE CASCADE,
    knowledge_concept_pk TEXT NOT NULL REFERENCES knowledge_concepts(knowledge_concept_pk) ON DELETE RESTRICT,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
    concept_pk TEXT NOT NULL REFERENCES concept_groups(concept_pk) ON DELETE RESTRICT,
    section_pk TEXT NOT NULL REFERENCES note_concept_sections(section_pk) ON DELETE RESTRICT,
    concept_id TEXT NOT NULL,
    publication_state TEXT NOT NULL CHECK (publication_state IN ('READY')),
    created_at TEXT NOT NULL,
    UNIQUE(graph_run_pk, section_pk)
);

CREATE TABLE IF NOT EXISTS knowledge_relations (
    relation_pk TEXT PRIMARY KEY,
    graph_run_pk TEXT NOT NULL REFERENCES concept_graph_runs(graph_run_pk) ON DELETE CASCADE,
    source_knowledge_concept_pk TEXT NOT NULL REFERENCES knowledge_concepts(knowledge_concept_pk) ON DELETE RESTRICT,
    relation_type TEXT NOT NULL CHECK (relation_type IN ('PART_OF', 'EXAMPLE_OF', 'USED_FOR', 'EVALUATES', 'CONTRASTS_WITH')),
    target_knowledge_concept_pk TEXT NOT NULL REFERENCES knowledge_concepts(knowledge_concept_pk) ON DELETE RESTRICT,
    rationale TEXT NOT NULL CHECK (length(trim(rationale)) > 0),
    created_at TEXT NOT NULL,
    CHECK (source_knowledge_concept_pk <> target_knowledge_concept_pk),
    UNIQUE(graph_run_pk, source_knowledge_concept_pk, relation_type, target_knowledge_concept_pk)
);

CREATE TABLE IF NOT EXISTS knowledge_relation_evidence (
    relation_evidence_pk TEXT PRIMARY KEY,
    relation_pk TEXT NOT NULL REFERENCES knowledge_relations(relation_pk) ON DELETE CASCADE,
    claim_pk TEXT NOT NULL REFERENCES atomic_claims(claim_pk) ON DELETE RESTRICT,
    evidence_pk TEXT NOT NULL REFERENCES claim_evidence_spans(evidence_pk) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    UNIQUE(relation_pk, claim_pk, evidence_pk)
);

CREATE TABLE IF NOT EXISTS concept_note_publications (
    concept_note_publication_pk TEXT PRIMARY KEY,
    knowledge_concept_pk TEXT NOT NULL REFERENCES knowledge_concepts(knowledge_concept_pk) ON DELETE RESTRICT,
    vault_path TEXT NOT NULL,
    concepts_dir TEXT NOT NULL,
    output_path TEXT NOT NULL UNIQUE,
    managed_sha256 TEXT NOT NULL CHECK (length(managed_sha256) = 64),
    full_sha256 TEXT NOT NULL CHECK (length(full_sha256) = 64),
    status TEXT NOT NULL CHECK (status IN ('ACTIVE', 'CONFLICT')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(knowledge_concept_pk, vault_path, concepts_dir)
);

CREATE TABLE IF NOT EXISTS concept_graph_projection_selections (
    projection_selection_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
    graph_run_pk TEXT NOT NULL REFERENCES concept_graph_runs(graph_run_pk) ON DELETE RESTRICT,
    vault_path TEXT NOT NULL,
    lecture_notes_dir TEXT NOT NULL,
    concepts_dir TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(vault_path, lecture_notes_dir, concepts_dir, lecture_pk)
);

CREATE TABLE IF NOT EXISTS lecture_anchor_publications (
    lecture_anchor_publication_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
    vault_path TEXT NOT NULL,
    lecture_notes_dir TEXT NOT NULL,
    concepts_dir TEXT NOT NULL,
    output_path TEXT NOT NULL UNIQUE,
    managed_sha256 TEXT NOT NULL CHECK (length(managed_sha256) = 64),
    full_sha256 TEXT NOT NULL CHECK (length(full_sha256) = 64),
    target_published_note_pk TEXT NOT NULL REFERENCES published_notes(published_note_pk) ON DELETE RESTRICT,
    status TEXT NOT NULL CHECK (status IN ('ACTIVE', 'CONFLICT')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(lecture_pk, vault_path, lecture_notes_dir, concepts_dir)
);

CREATE TABLE IF NOT EXISTS search_corpus_runs (
    search_corpus_run_pk TEXT PRIMARY KEY,
    course_pk TEXT NOT NULL REFERENCES courses(course_pk) ON DELETE RESTRICT,
    contract_version TEXT NOT NULL,
    selector_version TEXT NOT NULL,
    input_hash TEXT NOT NULL CHECK (length(input_hash) = 64),
    status TEXT NOT NULL CHECK (status IN ('PREPARED', 'COMPLETED')),
    lecture_count INTEGER NOT NULL CHECK (lecture_count >= 0),
    graph_count INTEGER NOT NULL CHECK (graph_count >= 0),
    created_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE(course_pk, contract_version, selector_version, input_hash)
);

CREATE TABLE IF NOT EXISTS search_corpus_memberships (
    membership_pk TEXT PRIMARY KEY,
    search_corpus_run_pk TEXT NOT NULL REFERENCES search_corpus_runs(search_corpus_run_pk) ON DELETE CASCADE,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
    graph_run_pk TEXT NOT NULL REFERENCES concept_graph_runs(graph_run_pk) ON DELETE RESTRICT,
    resolution_run_pk TEXT NOT NULL REFERENCES verification_resolution_runs(resolution_run_pk) ON DELETE RESTRICT,
    resolved_note_run_pk TEXT NOT NULL REFERENCES note_generation_runs(note_run_pk) ON DELETE RESTRICT,
    verification_run_pk TEXT NOT NULL REFERENCES verification_runs(verification_run_pk) ON DELETE RESTRICT,
    graph_artifact_sha256 TEXT NOT NULL CHECK (length(graph_artifact_sha256) = 64),
    created_at TEXT NOT NULL,
    UNIQUE(search_corpus_run_pk, lecture_pk)
);

-- Stage 13.2 immutable grounded Q&A history. Every ask request receives its
-- own run row, including requests that reuse a prior completed answer.
CREATE TABLE IF NOT EXISTS grounded_qa_runs (
    qa_run_pk TEXT PRIMARY KEY,
    search_corpus_run_pk TEXT NOT NULL REFERENCES search_corpus_runs(search_corpus_run_pk) ON DELETE RESTRICT,
    question TEXT NOT NULL CHECK (length(trim(question)) > 0),
    lecture_id TEXT,
    contract_version TEXT NOT NULL,
    selector_version TEXT NOT NULL,
    packer_version TEXT NOT NULL,
    answer_prompt_version TEXT NOT NULL,
    verifier_prompt_version TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    reasoning_effort TEXT NOT NULL,
    cache_key_hash TEXT NOT NULL CHECK (length(cache_key_hash) = 64),
    context_hash TEXT NOT NULL CHECK (length(context_hash) = 64),
    context_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('PREPARED', 'COMPLETED', 'FAILED')),
    outcome TEXT CHECK (outcome IN ('ANSWERED', 'HELD', 'ABSTAINED')),
    answer_text TEXT,
    reason TEXT,
    reused_from_qa_run_pk TEXT REFERENCES grounded_qa_runs(qa_run_pk) ON DELETE RESTRICT,
    provider_call_count INTEGER NOT NULL DEFAULT 0 CHECK (provider_call_count >= 0),
    input_tokens INTEGER CHECK (input_tokens IS NULL OR input_tokens >= 0),
    output_tokens INTEGER CHECK (output_tokens IS NULL OR output_tokens >= 0),
    estimated_cost_usd REAL CHECK (estimated_cost_usd IS NULL OR estimated_cost_usd >= 0),
    request_ids_json TEXT NOT NULL DEFAULT '[]',
    error_code TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    CHECK ((status = 'COMPLETED' AND outcome IS NOT NULL AND answer_text IS NOT NULL AND completed_at IS NOT NULL)
        OR status <> 'COMPLETED'),
    CHECK ((status = 'FAILED' AND error_code IS NOT NULL AND completed_at IS NOT NULL)
        OR status <> 'FAILED')
);

CREATE TABLE IF NOT EXISTS grounded_qa_evidence (
    qa_evidence_pk TEXT PRIMARY KEY,
    qa_run_pk TEXT NOT NULL REFERENCES grounded_qa_runs(qa_run_pk) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK (position > 0),
    citation_id TEXT NOT NULL,
    item_type TEXT NOT NULL CHECK (item_type IN ('CLAIM', 'RELATION')),
    channel TEXT NOT NULL,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
    lecture_id TEXT NOT NULL,
    graph_run_pk TEXT NOT NULL REFERENCES concept_graph_runs(graph_run_pk) ON DELETE RESTRICT,
    resolution_run_pk TEXT NOT NULL REFERENCES verification_resolution_runs(resolution_run_pk) ON DELETE RESTRICT,
    verification_run_pk TEXT NOT NULL REFERENCES verification_runs(verification_run_pk) ON DELETE RESTRICT,
    section_pk TEXT NOT NULL REFERENCES note_concept_sections(section_pk) ON DELETE RESTRICT,
    concept_id TEXT NOT NULL,
    accepted_warning INTEGER NOT NULL CHECK (accepted_warning IN (0, 1)),
    claim_pk TEXT NOT NULL REFERENCES atomic_claims(claim_pk) ON DELETE RESTRICT,
    claim_id TEXT NOT NULL,
    override_pk TEXT REFERENCES verification_resolution_overrides(override_pk) ON DELETE RESTRICT,
    effective_claim_text TEXT NOT NULL CHECK (length(trim(effective_claim_text)) > 0),
    evidence_pk TEXT NOT NULL REFERENCES claim_evidence_spans(evidence_pk) ON DELETE RESTRICT,
    evidence_role TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    relation_pk TEXT REFERENCES knowledge_relations(relation_pk) ON DELETE RESTRICT,
    relation_evidence_pk TEXT REFERENCES knowledge_relation_evidence(relation_evidence_pk) ON DELETE RESTRICT,
    relation_type TEXT,
    excerpt TEXT NOT NULL CHECK (length(excerpt) > 0),
    locator_json TEXT,
    snapshot_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(qa_run_pk, citation_id),
    UNIQUE(qa_run_pk, position),
    CHECK ((item_type = 'CLAIM' AND relation_pk IS NULL AND relation_evidence_pk IS NULL AND relation_type IS NULL)
        OR (item_type = 'RELATION' AND relation_pk IS NOT NULL AND relation_evidence_pk IS NOT NULL AND relation_type IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS grounded_qa_answer_units (
    qa_answer_unit_pk TEXT PRIMARY KEY,
    qa_run_pk TEXT NOT NULL REFERENCES grounded_qa_runs(qa_run_pk) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK (position > 0),
    text TEXT NOT NULL CHECK (length(trim(text)) > 0),
    citations_json TEXT NOT NULL,
    grounding_verdict TEXT CHECK (grounding_verdict IS NULL OR grounding_verdict='SUPPORTED'),
    grounding_rationale TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(qa_run_pk, position)
);

-- Stage 13.3.1 query planning foundation. These tables are additive and do not
-- rewrite Stage 13.2 Q&A history. Later Stage 13.3 slices populate executor and
-- comparison records while preserving the same plan identity.
CREATE TABLE IF NOT EXISTS grounded_qa_plans (
    qa_plan_pk TEXT PRIMARY KEY,
    qa_run_pk TEXT NOT NULL UNIQUE REFERENCES grounded_qa_runs(qa_run_pk) ON DELETE CASCADE,
    plan_version TEXT NOT NULL,
    planner_mode TEXT NOT NULL CHECK (planner_mode IN ('DETERMINISTIC', 'STRUCTURED_MODEL')),
    planner_prompt_version TEXT NOT NULL,
    request_key_hash TEXT NOT NULL CHECK (length(request_key_hash) = 64),
    validation_status TEXT NOT NULL CHECK (validation_status IN ('VALID', 'INVALID')),
    plan_json TEXT,
    planner_output_json TEXT,
    validation_error TEXT,
    provider_call_count INTEGER NOT NULL DEFAULT 0 CHECK (provider_call_count >= 0),
    input_tokens INTEGER CHECK (input_tokens IS NULL OR input_tokens >= 0),
    output_tokens INTEGER CHECK (output_tokens IS NULL OR output_tokens >= 0),
    estimated_cost_usd REAL CHECK (estimated_cost_usd IS NULL OR estimated_cost_usd >= 0),
    request_ids_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    CHECK ((validation_status='VALID' AND plan_json IS NOT NULL AND validation_error IS NULL)
        OR (validation_status='INVALID' AND validation_error IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS grounded_qa_subquestions (
    qa_subquestion_pk TEXT PRIMARY KEY,
    qa_run_pk TEXT NOT NULL REFERENCES grounded_qa_runs(qa_run_pk) ON DELETE CASCADE,
    qa_plan_pk TEXT NOT NULL REFERENCES grounded_qa_plans(qa_plan_pk) ON DELETE CASCADE,
    subquestion_id TEXT NOT NULL,
    position INTEGER NOT NULL CHECK (position > 0),
    kind TEXT NOT NULL CHECK (kind IN ('DEFINITION','RELATION','COMPARE_CONCEPTS','COMPARE_LECTURES','EVIDENCE_LOOKUP','OVERVIEW')),
    text TEXT NOT NULL CHECK (length(trim(text)) > 0),
    anchor_ids_json TEXT NOT NULL,
    operations_json TEXT NOT NULL,
    relation_types_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PLANNED' CHECK (status IN ('PLANNED','EXECUTED','UNRESOLVED')),
    coverage_state TEXT CHECK (coverage_state IS NULL OR coverage_state IN ('COMPLETE','PARTIAL','NONE')),
    created_at TEXT NOT NULL,
    UNIQUE(qa_run_pk, subquestion_id),
    UNIQUE(qa_run_pk, position)
);

CREATE TABLE IF NOT EXISTS grounded_qa_retrieval_steps (
    qa_retrieval_step_pk TEXT PRIMARY KEY,
    qa_run_pk TEXT NOT NULL REFERENCES grounded_qa_runs(qa_run_pk) ON DELETE CASCADE,
    qa_subquestion_pk TEXT REFERENCES grounded_qa_subquestions(qa_subquestion_pk) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK (position > 0),
    operation_type TEXT NOT NULL CHECK (operation_type IN ('SEARCH_SUBQUESTION','FETCH_SECTION_EVIDENCE','EXPAND_GRAPH','FETCH_RELATION_PROVENANCE','FETCH_ENDPOINT_EVIDENCE','GROUP_BY_LECTURE')),
    hop_depth INTEGER NOT NULL DEFAULT 0 CHECK (hop_depth BETWEEN 0 AND 2),
    graph_run_pk TEXT REFERENCES concept_graph_runs(graph_run_pk) ON DELETE RESTRICT,
    input_json TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(qa_run_pk, position)
);

CREATE TABLE IF NOT EXISTS grounded_qa_comparisons (
    qa_comparison_pk TEXT PRIMARY KEY,
    qa_run_pk TEXT NOT NULL REFERENCES grounded_qa_runs(qa_run_pk) ON DELETE CASCADE,
    scope_type TEXT NOT NULL CHECK (scope_type IN ('LECTURE','CONCEPT')),
    variation_class TEXT NOT NULL CHECK (variation_class IN ('NO_MATERIAL_DIFFERENCE','COMPATIBLE_VARIATION','DIFFERENT_EMPHASIS','UNRESOLVED_CONFLICT')),
    scope_json TEXT NOT NULL,
    rationale TEXT NOT NULL CHECK (length(trim(rationale)) > 0),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS grounded_qa_comparison_evidence (
    qa_comparison_evidence_pk TEXT PRIMARY KEY,
    qa_comparison_pk TEXT NOT NULL REFERENCES grounded_qa_comparisons(qa_comparison_pk) ON DELETE CASCADE,
    qa_evidence_pk TEXT NOT NULL REFERENCES grounded_qa_evidence(qa_evidence_pk) ON DELETE RESTRICT,
    side_label TEXT NOT NULL CHECK (length(trim(side_label)) > 0),
    created_at TEXT NOT NULL,
    UNIQUE(qa_comparison_pk, qa_evidence_pk, side_label)
);

CREATE TABLE IF NOT EXISTS grounded_qa_answer_unit_subquestions (
    qa_answer_unit_subquestion_pk TEXT PRIMARY KEY,
    qa_answer_unit_pk TEXT NOT NULL REFERENCES grounded_qa_answer_units(qa_answer_unit_pk) ON DELETE CASCADE,
    qa_subquestion_pk TEXT NOT NULL REFERENCES grounded_qa_subquestions(qa_subquestion_pk) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    UNIQUE(qa_answer_unit_pk, qa_subquestion_pk)
);

-- Stage 13.4.1 conversational session foundation. Session turns wrap immutable
-- grounded_qa_runs; prior turns are never copied into grounded evidence.
CREATE TABLE IF NOT EXISTS grounded_qa_sessions (
    qa_session_pk TEXT PRIMARY KEY,
    search_corpus_run_pk TEXT NOT NULL REFERENCES search_corpus_runs(search_corpus_run_pk) ON DELETE RESTRICT,
    default_lecture_id TEXT,
    contract_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('ACTIVE','CLOSED')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    closed_at TEXT,
    CHECK ((status='CLOSED' AND closed_at IS NOT NULL) OR (status='ACTIVE' AND closed_at IS NULL))
);

CREATE TABLE IF NOT EXISTS grounded_qa_session_turns (
    qa_turn_pk TEXT PRIMARY KEY,
    qa_session_pk TEXT NOT NULL REFERENCES grounded_qa_sessions(qa_session_pk) ON DELETE CASCADE,
    turn_number INTEGER NOT NULL CHECK (turn_number > 0),
    user_message TEXT NOT NULL CHECK (length(trim(user_message)) > 0),
    lecture_id TEXT,
    qa_run_pk TEXT UNIQUE REFERENCES grounded_qa_runs(qa_run_pk) ON DELETE RESTRICT,
    status TEXT NOT NULL CHECK (status IN ('PREPARED','COMPLETED','FAILED')),
    error_code TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE(qa_session_pk, turn_number),
    CHECK ((status='COMPLETED' AND qa_run_pk IS NOT NULL AND completed_at IS NOT NULL) OR status<>'COMPLETED'),
    CHECK ((status='FAILED' AND error_code IS NOT NULL AND completed_at IS NOT NULL) OR status<>'FAILED')
);

CREATE TABLE IF NOT EXISTS grounded_qa_turn_resolutions (
    qa_turn_resolution_pk TEXT PRIMARY KEY,
    qa_turn_pk TEXT NOT NULL UNIQUE REFERENCES grounded_qa_session_turns(qa_turn_pk) ON DELETE CASCADE,
    resolution_mode TEXT NOT NULL CHECK (resolution_mode IN ('DIRECT','CONTEXT_RESOLVED','UNRESOLVED')),
    resolver_version TEXT NOT NULL,
    resolver_prompt_version TEXT NOT NULL,
    original_message TEXT NOT NULL CHECK (length(trim(original_message)) > 0),
    resolved_question TEXT,
    context_snapshot_json TEXT NOT NULL DEFAULT '{}',
    resolver_output_json TEXT,
    provider_call_count INTEGER NOT NULL DEFAULT 0 CHECK (provider_call_count >= 0),
    input_tokens INTEGER CHECK (input_tokens IS NULL OR input_tokens >= 0),
    output_tokens INTEGER CHECK (output_tokens IS NULL OR output_tokens >= 0),
    estimated_cost_usd REAL CHECK (estimated_cost_usd IS NULL OR estimated_cost_usd >= 0),
    request_ids_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    CHECK ((resolution_mode IN ('DIRECT','CONTEXT_RESOLVED') AND resolved_question IS NOT NULL)
        OR resolution_mode='UNRESOLVED')
);

CREATE TABLE IF NOT EXISTS grounded_qa_turn_context_refs (
    qa_turn_context_ref_pk TEXT PRIMARY KEY,
    qa_turn_pk TEXT NOT NULL REFERENCES grounded_qa_session_turns(qa_turn_pk) ON DELETE CASCADE,
    source_turn_pk TEXT NOT NULL REFERENCES grounded_qa_session_turns(qa_turn_pk) ON DELETE RESTRICT,
    position INTEGER NOT NULL CHECK (position > 0),
    context_role TEXT NOT NULL CHECK (context_role IN ('USER_MESSAGE','ANSWER_REFERENT','LECTURE_REFERENT','CONCEPT_REFERENT','RELATION_REFERENT')),
    referent_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(qa_turn_pk, position),
    UNIQUE(qa_turn_pk, source_turn_pk, context_role)
);

CREATE TABLE IF NOT EXISTS pipeline_runs (
    pipeline_run_pk TEXT PRIMARY KEY,
    lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
    contract_version TEXT NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('STANDARD', 'NO_PUBLISH')),
    status TEXT NOT NULL CHECK (status IN ('RUNNING', 'WAITING_FOR_REVIEW', 'BLOCKED', 'COMPLETED', 'COMPLETED_WITH_HELD_SECTIONS', 'FAILED', 'CANCELLED')),
    vault_path TEXT,
    lecture_notes_dir TEXT NOT NULL,
    concepts_dir TEXT NOT NULL,
    last_error_code TEXT,
    last_error_message TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pipeline_step_runs (
    pipeline_step_run_pk TEXT PRIMARY KEY,
    pipeline_run_pk TEXT NOT NULL REFERENCES pipeline_runs(pipeline_run_pk) ON DELETE CASCADE,
    step_name TEXT NOT NULL,
    step_order INTEGER NOT NULL CHECK (step_order >= 0),
    status TEXT NOT NULL CHECK (status IN ('PENDING', 'RUNNING', 'REUSED', 'COMPLETED', 'WAITING_FOR_REVIEW', 'BLOCKED', 'FAILED', 'SKIPPED')),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    output_kind TEXT,
    output_pk TEXT,
    output_sha256 TEXT,
    output_metadata_json TEXT NOT NULL DEFAULT '{}',
    reused INTEGER NOT NULL DEFAULT 0 CHECK (reused IN (0, 1)),
    provider_call_count INTEGER NOT NULL DEFAULT 0 CHECK (provider_call_count >= 0),
    detail TEXT,
    error_code TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    completed_at TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE(pipeline_run_pk, step_name),
    UNIQUE(pipeline_run_pk, step_order)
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

CREATE INDEX IF NOT EXISTS idx_search_corpus_course_created
    ON search_corpus_runs(course_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_search_corpus_members_run
    ON search_corpus_memberships(search_corpus_run_pk, lecture_pk);
CREATE INDEX IF NOT EXISTS idx_grounded_qa_runs_corpus_created
    ON grounded_qa_runs(search_corpus_run_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_grounded_qa_runs_cache
    ON grounded_qa_runs(cache_key_hash, status, created_at);
CREATE INDEX IF NOT EXISTS idx_grounded_qa_evidence_run_position
    ON grounded_qa_evidence(qa_run_pk, position);
CREATE INDEX IF NOT EXISTS idx_grounded_qa_evidence_provenance
    ON grounded_qa_evidence(graph_run_pk, section_pk, claim_pk, evidence_pk);
CREATE INDEX IF NOT EXISTS idx_grounded_qa_answer_units_run_position
    ON grounded_qa_answer_units(qa_run_pk, position);
CREATE INDEX IF NOT EXISTS idx_grounded_qa_plans_request
    ON grounded_qa_plans(request_key_hash, validation_status, created_at);
CREATE INDEX IF NOT EXISTS idx_grounded_qa_subquestions_run_position
    ON grounded_qa_subquestions(qa_run_pk, position);
CREATE INDEX IF NOT EXISTS idx_grounded_qa_retrieval_steps_run_position
    ON grounded_qa_retrieval_steps(qa_run_pk, position);
CREATE INDEX IF NOT EXISTS idx_grounded_qa_comparisons_run
    ON grounded_qa_comparisons(qa_run_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_grounded_qa_sessions_corpus_created
    ON grounded_qa_sessions(search_corpus_run_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_grounded_qa_session_turns_session_number
    ON grounded_qa_session_turns(qa_session_pk, turn_number);
CREATE INDEX IF NOT EXISTS idx_grounded_qa_session_turns_qa_run
    ON grounded_qa_session_turns(qa_run_pk);
CREATE INDEX IF NOT EXISTS idx_grounded_qa_turn_context_refs_turn
    ON grounded_qa_turn_context_refs(qa_turn_pk, position);

CREATE INDEX IF NOT EXISTS idx_pipeline_runs_lecture_created
    ON pipeline_runs(lecture_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_pipeline_steps_run_order
    ON pipeline_step_runs(pipeline_run_pk, step_order);

CREATE INDEX IF NOT EXISTS idx_concept_graph_runs_lecture_created
    ON concept_graph_runs(lecture_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_knowledge_mentions_concept
    ON knowledge_concept_mentions(knowledge_concept_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_knowledge_relations_source
    ON knowledge_relations(source_knowledge_concept_pk, relation_type);
CREATE INDEX IF NOT EXISTS idx_knowledge_relations_target
    ON knowledge_relations(target_knowledge_concept_pk, relation_type);
CREATE INDEX IF NOT EXISTS idx_relation_evidence_relation
    ON knowledge_relation_evidence(relation_pk);
CREATE INDEX IF NOT EXISTS idx_concept_note_publications_target
    ON concept_note_publications(vault_path, concepts_dir);
CREATE INDEX IF NOT EXISTS idx_graph_projection_target
    ON concept_graph_projection_selections(vault_path, lecture_notes_dir, concepts_dir);
CREATE INDEX IF NOT EXISTS idx_lecture_anchor_target
    ON lecture_anchor_publications(vault_path, lecture_notes_dir, concepts_dir);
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

CREATE INDEX IF NOT EXISTS idx_claim_extraction_runs_lecture_created
    ON claim_extraction_runs(lecture_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_atomic_claims_run_status
    ON atomic_claims(run_pk, claim_status);
CREATE INDEX IF NOT EXISTS idx_claim_evidence_spans_claim_source
    ON claim_evidence_spans(claim_pk, source_type);
CREATE INDEX IF NOT EXISTS idx_claim_dependencies_claim
    ON claim_ambiguity_dependencies(claim_pk);
CREATE INDEX IF NOT EXISTS idx_claim_relations_run
    ON claim_relations(run_pk);
CREATE INDEX IF NOT EXISTS idx_concept_grouping_runs_claim_created
    ON concept_grouping_runs(claim_run_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_concept_groups_run_order
    ON concept_groups(grouping_run_pk, sort_order);
CREATE INDEX IF NOT EXISTS idx_concept_memberships_run_claim
    ON concept_group_memberships(grouping_run_pk, claim_pk);

CREATE INDEX IF NOT EXISTS idx_note_generation_runs_grouping_created
    ON note_generation_runs(grouping_run_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_note_sections_run_order
    ON note_concept_sections(note_run_pk, section_order);
CREATE INDEX IF NOT EXISTS idx_note_summary_units_section_pair
    ON note_summary_units(section_pk, pair_id, language);
CREATE INDEX IF NOT EXISTS idx_note_summary_claims_unit
    ON note_summary_unit_claims(summary_unit_pk, claim_pk);
CREATE INDEX IF NOT EXISTS idx_note_claim_coverage_run
    ON note_claim_coverage(note_run_pk, claim_pk);
CREATE INDEX IF NOT EXISTS idx_note_ai_enrichments_section
    ON note_ai_enrichments(section_pk, position);

CREATE INDEX IF NOT EXISTS idx_verification_runs_note_created
    ON verification_runs(note_run_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_verification_results_run_section
    ON verification_results(verification_run_pk, section_pk, dimension);
CREATE INDEX IF NOT EXISTS idx_verification_evidence_result
    ON verification_evidence(result_pk, source_type);
CREATE INDEX IF NOT EXISTS idx_publication_gates_run_target
    ON publication_gates(verification_run_pk, target_type, gate_status);
CREATE INDEX IF NOT EXISTS idx_publication_gate_blockers_gate
    ON publication_gate_blockers(gate_pk, result_pk);
CREATE INDEX IF NOT EXISTS idx_resolution_runs_source_created
    ON verification_resolution_runs(source_verification_run_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_resolutions_run_section
    ON verification_resolutions(resolution_run_pk, section_pk, approval_state);
CREATE INDEX IF NOT EXISTS idx_resolution_overrides_run_target
    ON verification_resolution_overrides(resolution_run_pk, target_type, original_target_pk);
CREATE INDEX IF NOT EXISTS idx_publication_runs_lecture_created
    ON note_publication_runs(lecture_pk, created_at);
CREATE INDEX IF NOT EXISTS idx_published_notes_lecture_version
    ON published_notes(lecture_pk, version_number);

CREATE INDEX IF NOT EXISTS idx_claims_lecture_verification
    ON claims(lecture_pk, verification_status);
"""


def _published_notes_has_legacy_global_version_unique(conn) -> bool:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='published_notes'"
    ).fetchone()
    if row is None or not row[0]:
        return False
    compact = "".join(str(row[0]).upper().split())
    return "UNIQUE(LECTURE_PK,VERSION_NUMBER)" in compact


def _migrate_published_notes_target_scoped_versions(conn) -> None:
    """Remove the legacy lecture-global version uniqueness without losing history.

    Stage 11.1 scopes human-facing publication versions by target
    (vault_path + lecture_notes_dir). SQLite cannot drop an inline UNIQUE
    constraint in place, so the v14 table is rebuilt transactionally.
    """
    if not _published_notes_has_legacy_global_version_unique(conn):
        return

    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            """
            CREATE TABLE published_notes_v15_new (
                published_note_pk TEXT PRIMARY KEY,
                publication_run_pk TEXT NOT NULL REFERENCES note_publication_runs(publication_run_pk) ON DELETE RESTRICT,
                lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
                version_number INTEGER NOT NULL CHECK (version_number > 0),
                output_path TEXT NOT NULL UNIQUE,
                content_sha256 TEXT NOT NULL CHECK (length(content_sha256) = 64),
                source_input_hash TEXT NOT NULL CHECK (length(source_input_hash) = 64),
                publication_status TEXT NOT NULL CHECK (publication_status IN ('READY', 'READY_WITH_WARNINGS', 'READY_WITH_HELD_SECTIONS')),
                held_section_count INTEGER NOT NULL CHECK (held_section_count >= 0),
                warning_count INTEGER NOT NULL CHECK (warning_count >= 0),
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO published_notes_v15_new(
                published_note_pk, publication_run_pk, lecture_pk, version_number, output_path,
                content_sha256, source_input_hash, publication_status, held_section_count,
                warning_count, created_at
            )
            SELECT
                published_note_pk, publication_run_pk, lecture_pk, version_number, output_path,
                content_sha256, source_input_hash, publication_status, held_section_count,
                warning_count, created_at
            FROM published_notes
            """
        )
        conn.execute("DROP TABLE published_notes")
        conn.execute("ALTER TABLE published_notes_v15_new RENAME TO published_notes")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_published_notes_lecture_version "
            "ON published_notes(lecture_pk, version_number)"
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def initialize_database(db_path: str | Path) -> None:
    conn = open_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        _migrate_published_notes_target_scoped_versions(conn)
        conn.execute(
            "INSERT INTO schema_meta(key, value) VALUES('schema_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (str(SCHEMA_VERSION),),
        )
        conn.commit()
    finally:
        conn.close()
