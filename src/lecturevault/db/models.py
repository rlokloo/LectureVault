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


@dataclass(frozen=True)
class TranscriptAmbiguity:
    ambiguity_pk: str
    lecture_pk: str
    segment_pk: str
    raw_start_char: int
    raw_end_char: int
    start_sec: float | None
    end_sec: float | None
    raw_text: str
    ambiguity_type: str
    detection_method: str
    detection_score: float | None
    status: str
    detector_version: str
    created_at: str


@dataclass(frozen=True)
class AmbiguityCandidate:
    candidate_pk: str
    ambiguity_pk: str
    candidate_text: str
    term_pk: str | None
    alias_pk: str | None
    candidate_source: str
    generator_version: str
    lexical_score: float | None
    context_score: float | None
    semantic_score: float | None
    final_score: float | None
    rank: int
    eligible_for_auto_resolution: int
    created_at: str


@dataclass(frozen=True)
class AmbiguityEvidence:
    evidence_pk: str
    candidate_pk: str
    evidence_type: str
    resource_pk: str | None
    version_pk: str | None
    block_pk: str | None
    transcript_segment_pk: str | None
    marker_pk: str | None
    excerpt: str
    strength: float
    created_at: str


@dataclass(frozen=True)
class AmbiguityResolution:
    resolution_pk: str
    ambiguity_pk: str
    selected_candidate_pk: str | None
    resolved_text: str | None
    resolution_status: str
    resolution_method: str
    resolver_version: str
    confidence: float | None
    auto_resolution_eligible: int
    reason: str | None
    created_at: str
    reviewed_at: str | None


@dataclass(frozen=True)
class GoldenTranscriptVersion:
    golden_pk: str
    lecture_pk: str
    version_number: int
    source_transcript_level: str
    raw_snapshot_hash: str
    resolution_snapshot_hash: str
    artifact_path: str
    sha256: str
    producer_version: str
    created_at: str


@dataclass(frozen=True)
class GoldenTranscriptResolutionLink:
    link_pk: str
    golden_pk: str
    resolution_pk: str
    output_start_char: int | None
    output_end_char: int | None
    created_at: str


@dataclass(frozen=True)
class BenchmarkSample:
    sample_pk: str
    lecture_pk: str
    segment_pk: str
    sample_id: str
    sample_kind: str
    raw_snapshot_hash: str
    notes: str | None
    created_at: str


@dataclass(frozen=True)
class GoldReferenceVersion:
    gold_reference_pk: str
    sample_pk: str
    version_number: int
    source_raw_snapshot_hash: str
    artifact_path: str
    sha256: str
    text_sha256: str
    technical_terms_json: str
    annotator: str | None
    notes: str | None
    created_at: str


@dataclass(frozen=True)
class BenchmarkEvaluationRun:
    evaluation_run_pk: str
    lecture_pk: str
    canonical_pk: str
    detector_version: str
    metrics_version: str
    benchmark_set_hash: str
    sample_count: int
    report_path: str
    sha256: str
    created_at: str


@dataclass(frozen=True)
class ClaimExtractionRun:
    run_pk: str
    lecture_pk: str
    canonical_pk: str
    canonical_sha256: str
    canonical_text_sha256: str
    contract_version: str
    extractor_version: str
    input_hash: str
    model_run_pk: str | None
    status: str
    created_at: str
    completed_at: str | None


@dataclass(frozen=True)
class AtomicClaim:
    claim_pk: str
    run_pk: str
    lecture_pk: str
    claim_id: str
    claim_type: str
    claim_category: str
    claim_text: str
    source_language: str | None
    concept_key: str | None
    claim_status: str
    speaker_role: str | None
    speaker_label: str | None
    uncertainty_reason: str | None
    created_at: str


@dataclass(frozen=True)
class ClaimEvidenceSpan:
    evidence_pk: str
    claim_pk: str
    evidence_role: str
    source_type: str
    canonical_pk: str | None
    canonical_text_sha256: str | None
    segment_id: str | None
    start_char: int | None
    end_char: int | None
    segment_start_char: int | None
    segment_end_char: int | None
    excerpt: str
    start_sec: float | None
    end_sec: float | None
    resource_pk: str | None
    version_pk: str | None
    block_pk: str | None
    locator_json: str | None
    source_sha256: str
    created_at: str


@dataclass(frozen=True)
class ClaimAmbiguityDependency:
    dependency_pk: str
    claim_pk: str
    ambiguity_pk: str
    dependency_type: str
    ambiguity_status_snapshot: str
    created_at: str


@dataclass(frozen=True)
class ClaimRelation:
    relation_pk: str
    run_pk: str
    source_claim_pk: str
    target_claim_pk: str
    relation_type: str
    created_at: str

@dataclass(frozen=True)
class ConceptGroupingRun:
    grouping_run_pk: str
    lecture_pk: str
    claim_run_pk: str
    claim_snapshot_sha256: str
    contract_version: str
    grouper_version: str
    prompt_version: str
    input_hash: str
    model_run_pk: str | None
    status: str
    artifact_path: str | None
    artifact_sha256: str | None
    created_at: str
    completed_at: str | None


@dataclass(frozen=True)
class ConceptGroup:
    concept_pk: str
    grouping_run_pk: str
    concept_id: str
    display_name: str
    normalized_name: str
    concept_class: str
    sort_order: int
    created_at: str


@dataclass(frozen=True)
class ConceptGroupMembership:
    membership_pk: str
    grouping_run_pk: str
    concept_pk: str
    claim_pk: str
    member_order: int
    created_at: str

@dataclass(frozen=True)
class NoteGenerationRun:
    note_run_pk: str
    lecture_pk: str
    canonical_pk: str
    claim_run_pk: str
    grouping_run_pk: str
    canonical_sha256: str
    claim_snapshot_sha256: str
    grouping_artifact_sha256: str
    contract_version: str
    generator_version: str
    input_hash: str
    provider: str | None
    model: str | None
    reasoning_effort: str | None
    prompt_version: str | None
    prompt_sha256: str | None
    output_schema_sha256: str | None
    model_run_pk: str | None
    status: str
    artifact_path: str | None
    artifact_sha256: str | None
    preview_path: str | None
    preview_sha256: str | None
    created_at: str
    completed_at: str | None


@dataclass(frozen=True)
class NoteConceptSection:
    section_pk: str
    note_run_pk: str
    concept_pk: str
    concept_id: str
    concept_class: str
    display_name_en: str
    display_name_ko: str
    section_order: int
    created_at: str


@dataclass(frozen=True)
class NoteSummaryUnit:
    summary_unit_pk: str
    note_run_pk: str
    section_pk: str
    pair_id: str
    language: str
    unit_type: str
    position: int
    text: str
    created_at: str


@dataclass(frozen=True)
class NoteSummaryUnitClaim:
    link_pk: str
    note_run_pk: str
    summary_unit_pk: str
    claim_pk: str
    created_at: str


@dataclass(frozen=True)
class NoteClaimCoverage:
    coverage_pk: str
    note_run_pk: str
    section_pk: str
    claim_pk: str
    coverage_status: str
    reason: str | None
    created_at: str


@dataclass(frozen=True)
class NoteAIEnrichment:
    enrichment_pk: str
    note_run_pk: str
    section_pk: str
    position: int
    language: str
    text: str
    basis_type: str
    created_at: str


@dataclass(frozen=True)
class VerificationRun:
    verification_run_pk: str
    lecture_pk: str
    canonical_pk: str
    claim_run_pk: str
    grouping_run_pk: str
    note_run_pk: str
    canonical_sha256: str
    claim_snapshot_sha256: str
    grouping_artifact_sha256: str
    note_artifact_sha256: str
    note_preview_sha256: str
    contract_version: str
    verifier_version: str
    input_hash: str
    provider: str | None
    model: str | None
    reasoning_effort: str | None
    prompt_version: str | None
    prompt_sha256: str | None
    output_schema_sha256: str | None
    model_run_pk: str | None
    status: str
    report_path: str | None
    report_sha256: str | None
    preview_path: str | None
    preview_sha256: str | None
    gate_path: str | None
    gate_sha256: str | None
    created_at: str
    completed_at: str | None


@dataclass(frozen=True)
class VerificationResult:
    result_pk: str
    verification_run_pk: str
    section_pk: str | None
    target_type: str
    target_pk: str
    dimension: str
    verdict: str
    severity: str
    verification_basis: str
    rationale: str
    created_at: str


@dataclass(frozen=True)
class VerificationEvidence:
    evidence_pk: str
    verification_run_pk: str
    result_pk: str
    evidence_role: str
    source_type: str
    claim_evidence_pk: str | None
    claim_pk: str | None
    summary_unit_pk: str | None
    enrichment_pk: str | None
    resource_pk: str | None
    version_pk: str | None
    block_pk: str | None
    source_sha256: str | None
    locator_json: str | None
    created_at: str


@dataclass(frozen=True)
class PublicationGate:
    gate_pk: str
    verification_run_pk: str
    target_type: str
    target_pk: str
    gate_status: str
    reason: str | None
    created_at: str


@dataclass(frozen=True)
class PublicationGateBlocker:
    blocker_pk: str
    gate_pk: str
    result_pk: str
    created_at: str


@dataclass(frozen=True)
class VerificationResolutionRun:
    resolution_run_pk: str
    lecture_pk: str
    source_verification_run_pk: str
    source_note_run_pk: str
    contract_version: str
    planner_version: str
    input_hash: str
    status: str
    final_status: str | None
    artifact_path: str | None
    artifact_sha256: str | None
    report_path: str | None
    report_sha256: str | None
    resolved_note_run_pk: str | None
    targeted_verification_run_pk: str | None
    created_at: str
    completed_at: str | None


@dataclass(frozen=True)
class VerificationResolution:
    resolution_pk: str
    resolution_run_pk: str
    result_pk: str
    section_pk: str
    action: str
    approval_state: str
    requires_human: int
    rationale: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class VerificationResolutionOverride:
    override_pk: str
    resolution_run_pk: str
    resolution_pk: str
    target_type: str
    original_target_pk: str
    replacement_text: str | None
    replacement_text_ko: str | None
    replacement_supporting_claims_json: str | None
    omit_flag: int
    metadata_json: str
    created_at: str



@dataclass(frozen=True)
class NotePublicationRun:
    publication_run_pk: str
    lecture_pk: str
    resolution_run_pk: str
    resolved_note_run_pk: str
    verification_run_pk: str
    contract_version: str
    renderer_version: str
    input_hash: str
    vault_path: str
    lecture_notes_dir: str
    status: str
    created_at: str
    completed_at: str | None


@dataclass(frozen=True)
class PublishedNote:
    published_note_pk: str
    publication_run_pk: str
    lecture_pk: str
    version_number: int
    output_path: str
    content_sha256: str
    source_input_hash: str
    publication_status: str
    held_section_count: int
    warning_count: int
    created_at: str

@dataclass(frozen=True)
class ConceptGraphRun:
    graph_run_pk: str
    lecture_pk: str
    resolution_run_pk: str
    resolved_note_run_pk: str
    verification_run_pk: str
    contract_version: str
    extractor_version: str
    input_hash: str
    provider: str | None
    model: str | None
    reasoning_effort: str | None
    prompt_version: str | None
    prompt_sha256: str | None
    output_schema_sha256: str | None
    status: str
    artifact_path: str | None
    artifact_sha256: str | None
    report_path: str | None
    report_sha256: str | None
    created_at: str
    completed_at: str | None


@dataclass(frozen=True)
class KnowledgeConcept:
    knowledge_concept_pk: str
    canonical_name_en: str
    canonical_name_ko: str
    normalized_name: str
    concept_kind: str
    note_slug: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class KnowledgeConceptAlias:
    alias_pk: str
    knowledge_concept_pk: str
    alias_text: str
    normalized_alias: str
    language: str | None
    created_at: str


@dataclass(frozen=True)
class KnowledgeConceptMention:
    mention_pk: str
    graph_run_pk: str
    knowledge_concept_pk: str
    lecture_pk: str
    concept_pk: str
    section_pk: str
    concept_id: str
    publication_state: str
    created_at: str


@dataclass(frozen=True)
class KnowledgeRelation:
    relation_pk: str
    graph_run_pk: str
    source_knowledge_concept_pk: str
    relation_type: str
    target_knowledge_concept_pk: str
    rationale: str
    created_at: str


@dataclass(frozen=True)
class KnowledgeRelationEvidence:
    relation_evidence_pk: str
    relation_pk: str
    claim_pk: str
    evidence_pk: str
    created_at: str


@dataclass(frozen=True)
class ConceptNotePublication:
    concept_note_publication_pk: str
    knowledge_concept_pk: str
    vault_path: str
    concepts_dir: str
    output_path: str
    managed_sha256: str
    full_sha256: str
    status: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class ConceptGraphProjectionSelection:
    projection_selection_pk: str
    lecture_pk: str
    graph_run_pk: str
    vault_path: str
    lecture_notes_dir: str
    concepts_dir: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class LectureAnchorPublication:
    lecture_anchor_publication_pk: str
    lecture_pk: str
    vault_path: str
    lecture_notes_dir: str
    concepts_dir: str
    output_path: str
    managed_sha256: str
    full_sha256: str
    target_published_note_pk: str
    status: str
    created_at: str
    updated_at: str



@dataclass(frozen=True)
class SearchCorpusRun:
    search_corpus_run_pk: str
    course_pk: str
    contract_version: str
    selector_version: str
    input_hash: str
    status: str
    lecture_count: int
    graph_count: int
    created_at: str
    completed_at: str | None


@dataclass(frozen=True)
class SearchCorpusMembership:
    membership_pk: str
    search_corpus_run_pk: str
    lecture_pk: str
    graph_run_pk: str
    resolution_run_pk: str
    resolved_note_run_pk: str
    verification_run_pk: str
    graph_artifact_sha256: str
    created_at: str


@dataclass(frozen=True)
class PipelineRun:
    pipeline_run_pk: str
    lecture_pk: str
    contract_version: str
    mode: str
    status: str
    vault_path: str | None
    lecture_notes_dir: str
    concepts_dir: str
    last_error_code: str | None
    last_error_message: str | None
    created_at: str
    started_at: str
    completed_at: str | None
    updated_at: str


@dataclass(frozen=True)
class PipelineStepRun:
    pipeline_step_run_pk: str
    pipeline_run_pk: str
    step_name: str
    step_order: int
    status: str
    attempt_count: int
    output_kind: str | None
    output_pk: str | None
    output_sha256: str | None
    output_metadata_json: str
    reused: int
    provider_call_count: int
    detail: str | None
    error_code: str | None
    error_message: str | None
    created_at: str
    started_at: str | None
    completed_at: str | None
    updated_at: str
