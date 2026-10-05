from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


class ConfigError(ValueError):
    """Raised when a LectureVault configuration file is invalid."""


@dataclass(frozen=True)
class AppPaths:
    project_root: Path
    data_dir: Path
    courses_dir: Path
    logs_dir: Path
    db_path: Path


@dataclass(frozen=True)
class LoggingConfig:
    level: str = "INFO"
    file_name: str = "lecturevault.log"




@dataclass(frozen=True)
class AudioProcessingConfig:
    quality_window_ms: int = 100
    near_silence_dbfs: float = -50.0
    low_level_warning_dbfs: float = -38.0
    clipping_warning_ratio: float = 0.0005
    vad_frame_ms: int = 30
    vad_min_speech_ms: int = 150
    vad_bridge_silence_ms: int = 300
    vad_padding_ms: int = 180
    min_total_speech_ratio: float = 0.005
    chunk_target_sec: float = 210.0
    chunk_overlap_sec: float = 10.0
    max_chunk_bytes: int = 22_000_000
    min_chunk_speech_ratio: float = 0.001


@dataclass(frozen=True)
class ResourceIngestionConfig:
    preserve_source_copies: bool = True
    max_block_chars: int = 20_000
    tabular_preview_rows: int = 50
    tabular_max_scan_rows: int = 100_000
    parser_version: str = "stage5-v1"


@dataclass(frozen=True)
class VisualGroundingConfig:
    render_pdf_dpi: int = 160
    render_pptx_width_px: int = 1600
    renderer_version: str = "stage55-v1"
    ai_enabled_by_default: bool = False
    ai_min_importance: str = "VISUAL_RELEVANT"
    ai_provider: str = "openai"
    ai_model: str = "gpt-5.6-terra"
    api_key_env: str = "OPENAI_API_KEY"
    timeout_sec: float = 180.0
    max_retries: int = 2
    image_detail: str = "high"
    prompt_version: str = "stage55-visual-v1"
    input_price_per_million_usd: float = 2.0
    output_price_per_million_usd: float = 12.0
    pricing_version: str = "2026-09-13"


@dataclass(frozen=True)
class CourseLexiconConfig:
    extractor_version: str = "stage611-v3"
    max_ngram: int = 4
    min_score: float = 4.0
    min_occurrences: int = 2
    max_terms: int = 500
    include_visual_analysis: bool = True
    keyword_limit: int = 40


@dataclass(frozen=True)
class SemanticRoutingConfig:
    enabled_by_default: bool = False
    provider: str = "openai"
    model: str = "gpt-5.6-luna"
    api_key_env: str = "OPENAI_API_KEY"
    timeout_sec: float = 120.0
    max_retries: int = 2
    reasoning_effort: str = "low"
    prompt_version: str = "stage623-semantic-v4"
    max_candidates: int = 160
    transcript_max_chars: int = 60_000
    evidence_per_candidate: int = 3
    evidence_excerpt_chars: int = 360
    max_ambiguities_per_request: int = 8
    validation_retries: int = 1
    cache_enabled: bool = True
    input_price_per_million_usd: float = 0.20
    output_price_per_million_usd: float = 1.20
    pricing_version: str = "2026-09-14"




@dataclass(frozen=True)
class AmbiguityDetectionConfig:
    detector_version: str = "stage77-detector-v4"
    generator_version: str = "stage77-candidates-v4"
    candidate_pool_limit: int = 80
    max_candidates_per_ambiguity: int = 3
    max_span_tokens: int = 6
    similarity_threshold: float = 0.76
    single_token_similarity_threshold: float = 0.88
    min_detection_score: float = 0.82
    acronym_max_edit_distance: int = 1
    context_window_segments: int = 1
    unclear_window_sec: float = 12.0
    primary_bonus: float = 0.06
    lecture_lexicon_bonus: float = 0.04
    validated_alias_bonus: float = 0.04
    context_bonus: float = 0.04
    unclear_bonus: float = 0.03
    code_identifier_enabled: bool = True
    code_identifier_max_edit_distance: int = 2
    code_identifier_min_context_score: float = 0.75
    code_identifier_min_detection_score: float = 0.93
    code_identifier_auto_candidate_margin: float = 0.12


@dataclass(frozen=True)
class AmbiguityResolutionConfig:
    resolver_version: str = "stage77-resolver-v3-batched"
    policy_version: str = "stage77-code-aware-v2"
    prompt_version: str = "stage77-semantic-resolution-v2"
    provider: str = "openai"
    model: str = "gpt-5.6-luna"
    api_key_env: str = "OPENAI_API_KEY"
    timeout_sec: float = 120.0
    max_retries: int = 2
    reasoning_effort: str = "low"
    context_window_segments: int = 1
    evidence_per_candidate: int = 4
    evidence_excerpt_chars: int = 360
    max_ambiguities_per_request: int = 8
    validation_retries: int = 1
    cache_enabled: bool = True
    auto_confidence_threshold: float = 0.985
    auto_detection_score_threshold: float = 0.95
    auto_lexical_score_threshold: float = 0.84
    auto_final_score_threshold: float = 0.95
    auto_candidate_margin: float = 0.08
    require_primary_for_auto: bool = True
    input_price_per_million_usd: float = 0.20
    output_price_per_million_usd: float = 1.20
    pricing_version: str = "2026-09-15"
    code_identifier_auto_confidence_threshold: float = 0.99
    code_identifier_auto_detection_score_threshold: float = 0.93
    code_identifier_auto_lexical_score_threshold: float = 0.45
    code_identifier_auto_context_score_threshold: float = 0.75
    code_identifier_auto_final_score_threshold: float = 0.93
    code_identifier_auto_candidate_margin: float = 0.12


@dataclass(frozen=True)
class ClaimExtractionConfig:
    provider: str = "openai"
    model: str = "gpt-5.6-terra"
    api_key_env: str = "OPENAI_API_KEY"
    timeout_sec: float = 180.0
    max_retries: int = 2
    reasoning_effort: str = "medium"
    prompt_version: str = "stage821-atomic-claims-v2"
    cache_enabled: bool = True
    max_claims_per_segment: int = 24
    primary_context_blocks: int = 6
    primary_context_excerpt_chars: int = 900
    input_price_per_million_usd: float = 2.0
    output_price_per_million_usd: float = 12.0
    pricing_version: str = "2026-09-17"


@dataclass(frozen=True)
class ConceptGroupingConfig:
    provider: str = "openai"
    model: str = "gpt-5.6-terra"
    api_key_env: str = "OPENAI_API_KEY"
    timeout_sec: float = 180.0
    max_retries: int = 2
    reasoning_effort: str = "medium"
    prompt_version: str = "stage831-concept-grouping-v2"
    cache_enabled: bool = True
    max_groups: int = 64
    input_price_per_million_usd: float = 2.0
    output_price_per_million_usd: float = 12.0
    pricing_version: str = "2026-09-17"


@dataclass(frozen=True)
class NoteSynthesisConfig:
    provider: str = "openai"
    model: str = "gpt-5.6-terra"
    api_key_env: str = "OPENAI_API_KEY"
    timeout_sec: float = 180.0
    max_retries: int = 2
    reasoning_effort: str = "medium"
    prompt_version: str = "stage92-grounded-bilingual-note-v1"
    cache_enabled: bool = True
    repair_attempts: int = 1
    max_summary_pairs_per_concept: int = 6
    max_ai_enrichments_per_concept: int = 3
    input_price_per_million_usd: float = 2.0
    output_price_per_million_usd: float = 12.0
    pricing_version: str = "2026-09-17"


@dataclass(frozen=True)
class VerificationConfig:
    provider: str = "openai"
    model: str = "gpt-5.6-terra"
    api_key_env: str = "OPENAI_API_KEY"
    timeout_sec: float = 180.0
    max_retries: int = 2
    reasoning_effort: str = "medium"
    prompt_version: str = "stage1022-context-aware-grounding-v3"
    cache_enabled: bool = True
    repair_attempts: int = 1
    primary_context_blocks: int = 6
    primary_context_excerpt_chars: int = 1200
    claim_context_chars: int = 320
    max_rationale_chars: int = 600
    input_price_per_million_usd: float = 2.0
    output_price_per_million_usd: float = 12.0
    pricing_version: str = "2026-09-18"




@dataclass(frozen=True)
class ConceptGraphConfig:
    provider: str = "openai"
    model: str = "gpt-5.6-terra"
    api_key_env: str = "OPENAI_API_KEY"
    timeout_sec: float = 180.0
    max_retries: int = 2
    reasoning_effort: str = "medium"
    prompt_version: str = "stage1121-grounded-relations-v2"
    cache_enabled: bool = True
    max_relations: int = 48
    input_price_per_million_usd: float = 2.0
    output_price_per_million_usd: float = 12.0
    pricing_version: str = "2026-09-19"


@dataclass(frozen=True)
class GroundedQAConfig:
    provider: str = "openai"
    model: str = "gpt-5.6-terra"
    api_key_env: str = "OPENAI_API_KEY"
    timeout_sec: float = 180.0
    max_retries: int = 2
    reasoning_effort: str = "medium"
    retrieval_limit: int = 8
    max_evidence_items: int = 24
    evidence_excerpt_chars: int = 900
    max_context_chars: int = 24_000
    repair_attempts: int = 1
    input_price_per_million_usd: float = 2.0
    output_price_per_million_usd: float = 12.0
    pricing_version: str = "2026-09-26"


@dataclass(frozen=True)
class ObsidianConfig:
    enabled: bool = True
    vault_path: Path | None = None
    lecture_notes_dir: str = "LectureVault"


@dataclass(frozen=True)
class TranscriptionConfig:
    provider: str = "openai"
    model: str = "gpt-transcribe"
    api_key_env: str = "OPENAI_API_KEY"
    timeout_sec: float = 180.0
    max_retries: int = 2
    price_per_audio_minute_usd: float = 0.0045
    pricing_version: str = "2026-09-13"
    prompt_version: str = "stage4-context-v1"


@dataclass(frozen=True)
class AppConfig:
    name: str
    environment: str
    paths: AppPaths
    logging: LoggingConfig
    audio_processing: AudioProcessingConfig = field(default_factory=AudioProcessingConfig)
    resource_ingestion: ResourceIngestionConfig = field(default_factory=ResourceIngestionConfig)
    visual_grounding: VisualGroundingConfig = field(default_factory=VisualGroundingConfig)
    course_lexicon: CourseLexiconConfig = field(default_factory=CourseLexiconConfig)
    semantic_routing: SemanticRoutingConfig = field(default_factory=SemanticRoutingConfig)
    ambiguity_detection: AmbiguityDetectionConfig = field(default_factory=AmbiguityDetectionConfig)
    ambiguity_resolution: AmbiguityResolutionConfig = field(default_factory=AmbiguityResolutionConfig)
    claim_extraction: ClaimExtractionConfig = field(default_factory=ClaimExtractionConfig)
    concept_grouping: ConceptGroupingConfig = field(default_factory=ConceptGroupingConfig)
    note_synthesis: NoteSynthesisConfig = field(default_factory=NoteSynthesisConfig)
    verification: VerificationConfig = field(default_factory=VerificationConfig)
    concept_graph: ConceptGraphConfig = field(default_factory=ConceptGraphConfig)
    grounded_qa: GroundedQAConfig = field(default_factory=GroundedQAConfig)
    obsidian: ObsidianConfig = field(default_factory=ObsidianConfig)
    transcription: TranscriptionConfig = field(default_factory=TranscriptionConfig)


@dataclass(frozen=True)
class CourseConfig:
    code: str
    slug: str
    term: str
    name_ko: str
    name_en: str
    professor_id: str
    lectures_per_week: int
    default_duration_min: int
    total_weeks: int
    current_week: int | None = None
    primary_language: str = "en"
    expected_languages: tuple[str, ...] = ("en", "ko")
    stt_reviewed_terms: tuple[str, ...] = ()
    stt_reviewed_acronyms: tuple[str, ...] = ()
    stt_blocked_terms: tuple[str, ...] = ()


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ConfigError(f"Configuration file not found: {path}")
    try:
        content = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {path}: {exc}") from exc
    if not isinstance(content, dict):
        raise ConfigError(f"Top-level YAML value must be a mapping: {path}")
    return content


def _resolve(project_root: Path, value: str) -> Path:
    candidate = Path(value)
    return candidate if candidate.is_absolute() else (project_root / candidate).resolve()


def load_app_config(path: str | Path = "config/app.yaml") -> AppConfig:
    config_path = Path(path).resolve()
    raw = _read_yaml(config_path)

    app_raw = raw.get("app", {})
    paths_raw = raw.get("paths", {})
    logging_raw = raw.get("logging", {})
    audio_raw = raw.get("audio_processing", {})
    resource_raw = raw.get("resource_ingestion", {})
    visual_raw = raw.get("visual_grounding", {})
    lexicon_raw = raw.get("course_lexicon", {})
    semantic_raw = raw.get("semantic_routing", {})
    ambiguity_raw = raw.get("ambiguity_detection", {})
    resolution_raw = raw.get("ambiguity_resolution", {})
    claim_raw = raw.get("claim_extraction", {})
    concept_grouping_raw = raw.get("concept_grouping", {})
    note_synthesis_raw = raw.get("note_synthesis", {})
    verification_raw = raw.get("verification", {})
    concept_graph_raw = raw.get("concept_graph", {})
    grounded_qa_raw = raw.get("grounded_qa", {})
    obsidian_raw = raw.get("obsidian", {})
    transcription_raw = raw.get("transcription", {})

    # app.yaml is expected under <project_root>/config/app.yaml.
    project_root = config_path.parent.parent.resolve()

    required_paths = ("data_dir", "courses_dir", "logs_dir", "db_path")
    missing = [key for key in required_paths if not paths_raw.get(key)]
    if missing:
        raise ConfigError(f"Missing path settings in {config_path}: {', '.join(missing)}")

    paths = AppPaths(
        project_root=project_root,
        data_dir=_resolve(project_root, str(paths_raw["data_dir"])),
        courses_dir=_resolve(project_root, str(paths_raw["courses_dir"])),
        logs_dir=_resolve(project_root, str(paths_raw["logs_dir"])),
        db_path=_resolve(project_root, str(paths_raw["db_path"])),
    )

    return AppConfig(
        name=str(app_raw.get("name", "LectureVault")),
        environment=str(app_raw.get("environment", "development")),
        paths=paths,
        logging=LoggingConfig(
            level=str(logging_raw.get("level", "INFO")).upper(),
            file_name=str(logging_raw.get("file_name", "lecturevault.log")),
        ),
        audio_processing=AudioProcessingConfig(
            quality_window_ms=int(audio_raw.get("quality_window_ms", 100)),
            near_silence_dbfs=float(audio_raw.get("near_silence_dbfs", -50.0)),
            low_level_warning_dbfs=float(audio_raw.get("low_level_warning_dbfs", -38.0)),
            clipping_warning_ratio=float(audio_raw.get("clipping_warning_ratio", 0.0005)),
            vad_frame_ms=int(audio_raw.get("vad_frame_ms", 30)),
            vad_min_speech_ms=int(audio_raw.get("vad_min_speech_ms", 150)),
            vad_bridge_silence_ms=int(audio_raw.get("vad_bridge_silence_ms", 300)),
            vad_padding_ms=int(audio_raw.get("vad_padding_ms", 180)),
            min_total_speech_ratio=float(audio_raw.get("min_total_speech_ratio", 0.005)),
            chunk_target_sec=float(audio_raw.get("chunk_target_sec", 210.0)),
            chunk_overlap_sec=float(audio_raw.get("chunk_overlap_sec", 10.0)),
            max_chunk_bytes=int(audio_raw.get("max_chunk_bytes", 22_000_000)),
            min_chunk_speech_ratio=float(audio_raw.get("min_chunk_speech_ratio", 0.001)),
        ),
        resource_ingestion=ResourceIngestionConfig(
            preserve_source_copies=bool(resource_raw.get("preserve_source_copies", True)),
            max_block_chars=int(resource_raw.get("max_block_chars", 20_000)),
            tabular_preview_rows=int(resource_raw.get("tabular_preview_rows", 50)),
            tabular_max_scan_rows=int(resource_raw.get("tabular_max_scan_rows", 100_000)),
            parser_version=str(resource_raw.get("parser_version", "stage5-v1")),
        ),
        visual_grounding=VisualGroundingConfig(
            render_pdf_dpi=int(visual_raw.get("render_pdf_dpi", 160)),
            render_pptx_width_px=int(visual_raw.get("render_pptx_width_px", 1600)),
            renderer_version=str(visual_raw.get("renderer_version", "stage55-v1")),
            ai_enabled_by_default=bool(visual_raw.get("ai_enabled_by_default", False)),
            ai_min_importance=str(visual_raw.get("ai_min_importance", "VISUAL_RELEVANT")),
            ai_provider=str(visual_raw.get("ai_provider", "openai")),
            ai_model=str(visual_raw.get("ai_model", "gpt-5.6-terra")),
            api_key_env=str(visual_raw.get("api_key_env", "OPENAI_API_KEY")),
            timeout_sec=float(visual_raw.get("timeout_sec", 180.0)),
            max_retries=int(visual_raw.get("max_retries", 2)),
            image_detail=str(visual_raw.get("image_detail", "high")),
            prompt_version=str(visual_raw.get("prompt_version", "stage55-visual-v1")),
            input_price_per_million_usd=float(visual_raw.get("input_price_per_million_usd", 2.0)),
            output_price_per_million_usd=float(visual_raw.get("output_price_per_million_usd", 12.0)),
            pricing_version=str(visual_raw.get("pricing_version", "2026-09-13")),
        ),
        course_lexicon=CourseLexiconConfig(
            extractor_version=str(lexicon_raw.get("extractor_version", "stage611-v3")),
            max_ngram=int(lexicon_raw.get("max_ngram", 4)),
            min_score=float(lexicon_raw.get("min_score", 4.0)),
            min_occurrences=int(lexicon_raw.get("min_occurrences", 2)),
            max_terms=int(lexicon_raw.get("max_terms", 500)),
            include_visual_analysis=bool(lexicon_raw.get("include_visual_analysis", True)),
            keyword_limit=int(lexicon_raw.get("keyword_limit", 40)),
        ),
        semantic_routing=SemanticRoutingConfig(
            enabled_by_default=bool(semantic_raw.get("enabled_by_default", False)),
            provider=str(semantic_raw.get("provider", "openai")),
            model=str(semantic_raw.get("model", "gpt-5.6-luna")),
            api_key_env=str(semantic_raw.get("api_key_env", "OPENAI_API_KEY")),
            timeout_sec=float(semantic_raw.get("timeout_sec", 120.0)),
            max_retries=int(semantic_raw.get("max_retries", 2)),
            reasoning_effort=str(semantic_raw.get("reasoning_effort", "low")),
            prompt_version=str(semantic_raw.get("prompt_version", "stage623-semantic-v4")),
            max_candidates=int(semantic_raw.get("max_candidates", 160)),
            transcript_max_chars=int(semantic_raw.get("transcript_max_chars", 60_000)),
            evidence_per_candidate=int(semantic_raw.get("evidence_per_candidate", 3)),
            evidence_excerpt_chars=int(semantic_raw.get("evidence_excerpt_chars", 360)),
            cache_enabled=bool(semantic_raw.get("cache_enabled", True)),
            input_price_per_million_usd=float(semantic_raw.get("input_price_per_million_usd", 0.20)),
            output_price_per_million_usd=float(semantic_raw.get("output_price_per_million_usd", 1.20)),
            pricing_version=str(semantic_raw.get("pricing_version", "2026-09-14")),
        ),
        ambiguity_detection=AmbiguityDetectionConfig(
            detector_version=str(ambiguity_raw.get("detector_version", "stage77-detector-v4")),
            generator_version=str(ambiguity_raw.get("generator_version", "stage77-candidates-v4")),
            candidate_pool_limit=max(1, int(ambiguity_raw.get("candidate_pool_limit", 80))),
            max_candidates_per_ambiguity=max(1, int(ambiguity_raw.get("max_candidates_per_ambiguity", 3))),
            max_span_tokens=max(2, int(ambiguity_raw.get("max_span_tokens", 6))),
            similarity_threshold=float(ambiguity_raw.get("similarity_threshold", 0.76)),
            single_token_similarity_threshold=float(ambiguity_raw.get("single_token_similarity_threshold", 0.88)),
            min_detection_score=float(ambiguity_raw.get("min_detection_score", 0.82)),
            acronym_max_edit_distance=max(0, int(ambiguity_raw.get("acronym_max_edit_distance", 1))),
            context_window_segments=max(0, int(ambiguity_raw.get("context_window_segments", 1))),
            unclear_window_sec=max(0.0, float(ambiguity_raw.get("unclear_window_sec", 12.0))),
            primary_bonus=float(ambiguity_raw.get("primary_bonus", 0.06)),
            lecture_lexicon_bonus=float(ambiguity_raw.get("lecture_lexicon_bonus", 0.04)),
            validated_alias_bonus=float(ambiguity_raw.get("validated_alias_bonus", 0.04)),
            context_bonus=float(ambiguity_raw.get("context_bonus", 0.04)),
            unclear_bonus=float(ambiguity_raw.get("unclear_bonus", 0.03)),
            code_identifier_enabled=bool(ambiguity_raw.get("code_identifier_enabled", True)),
            code_identifier_max_edit_distance=max(0, int(ambiguity_raw.get("code_identifier_max_edit_distance", 2))),
            code_identifier_min_context_score=float(ambiguity_raw.get("code_identifier_min_context_score", 0.75)),
            code_identifier_min_detection_score=float(ambiguity_raw.get("code_identifier_min_detection_score", 0.93)),
            code_identifier_auto_candidate_margin=float(ambiguity_raw.get("code_identifier_auto_candidate_margin", 0.12)),
        ),
        ambiguity_resolution=AmbiguityResolutionConfig(
            resolver_version=str(resolution_raw.get("resolver_version", "stage77-resolver-v3-batched")),
            policy_version=str(resolution_raw.get("policy_version", "stage77-code-aware-v2")),
            prompt_version=str(resolution_raw.get("prompt_version", "stage77-semantic-resolution-v2")),
            provider=str(resolution_raw.get("provider", "openai")),
            model=str(resolution_raw.get("model", "gpt-5.6-luna")),
            api_key_env=str(resolution_raw.get("api_key_env", "OPENAI_API_KEY")),
            timeout_sec=float(resolution_raw.get("timeout_sec", 120.0)),
            max_retries=int(resolution_raw.get("max_retries", 2)),
            reasoning_effort=str(resolution_raw.get("reasoning_effort", "low")),
            context_window_segments=max(0, int(resolution_raw.get("context_window_segments", 1))),
            evidence_per_candidate=max(1, int(resolution_raw.get("evidence_per_candidate", 4))),
            evidence_excerpt_chars=max(80, int(resolution_raw.get("evidence_excerpt_chars", 360))),
            max_ambiguities_per_request=max(1, int(resolution_raw.get("max_ambiguities_per_request", 8))),
            validation_retries=max(0, int(resolution_raw.get("validation_retries", 1))),
            cache_enabled=bool(resolution_raw.get("cache_enabled", True)),
            auto_confidence_threshold=float(resolution_raw.get("auto_confidence_threshold", 0.985)),
            auto_detection_score_threshold=float(resolution_raw.get("auto_detection_score_threshold", 0.95)),
            auto_lexical_score_threshold=float(resolution_raw.get("auto_lexical_score_threshold", 0.84)),
            auto_final_score_threshold=float(resolution_raw.get("auto_final_score_threshold", 0.95)),
            auto_candidate_margin=float(resolution_raw.get("auto_candidate_margin", 0.08)),
            require_primary_for_auto=bool(resolution_raw.get("require_primary_for_auto", True)),
            input_price_per_million_usd=float(resolution_raw.get("input_price_per_million_usd", 0.20)),
            output_price_per_million_usd=float(resolution_raw.get("output_price_per_million_usd", 1.20)),
            pricing_version=str(resolution_raw.get("pricing_version", "2026-09-15")),
            code_identifier_auto_confidence_threshold=float(resolution_raw.get("code_identifier_auto_confidence_threshold", 0.99)),
            code_identifier_auto_detection_score_threshold=float(resolution_raw.get("code_identifier_auto_detection_score_threshold", 0.93)),
            code_identifier_auto_lexical_score_threshold=float(resolution_raw.get("code_identifier_auto_lexical_score_threshold", 0.45)),
            code_identifier_auto_context_score_threshold=float(resolution_raw.get("code_identifier_auto_context_score_threshold", 0.75)),
            code_identifier_auto_final_score_threshold=float(resolution_raw.get("code_identifier_auto_final_score_threshold", 0.93)),
            code_identifier_auto_candidate_margin=float(resolution_raw.get("code_identifier_auto_candidate_margin", 0.12)),
        ),
        claim_extraction=ClaimExtractionConfig(
            provider=str(claim_raw.get("provider", "openai")),
            model=str(claim_raw.get("model", "gpt-5.6-terra")),
            api_key_env=str(claim_raw.get("api_key_env", "OPENAI_API_KEY")),
            timeout_sec=float(claim_raw.get("timeout_sec", 180.0)),
            max_retries=int(claim_raw.get("max_retries", 2)),
            reasoning_effort=str(claim_raw.get("reasoning_effort", "medium")),
            prompt_version=str(claim_raw.get("prompt_version", "stage821-atomic-claims-v2")),
            cache_enabled=bool(claim_raw.get("cache_enabled", True)),
            max_claims_per_segment=max(1, int(claim_raw.get("max_claims_per_segment", 24))),
            primary_context_blocks=max(0, int(claim_raw.get("primary_context_blocks", 6))),
            primary_context_excerpt_chars=max(120, int(claim_raw.get("primary_context_excerpt_chars", 900))),
            input_price_per_million_usd=float(claim_raw.get("input_price_per_million_usd", 2.0)),
            output_price_per_million_usd=float(claim_raw.get("output_price_per_million_usd", 12.0)),
            pricing_version=str(claim_raw.get("pricing_version", "2026-09-17")),
        ),
        concept_grouping=ConceptGroupingConfig(
            provider=str(concept_grouping_raw.get("provider", "openai")),
            model=str(concept_grouping_raw.get("model", "gpt-5.6-terra")),
            api_key_env=str(concept_grouping_raw.get("api_key_env", "OPENAI_API_KEY")),
            timeout_sec=float(concept_grouping_raw.get("timeout_sec", 180.0)),
            max_retries=int(concept_grouping_raw.get("max_retries", 2)),
            reasoning_effort=str(concept_grouping_raw.get("reasoning_effort", "medium")),
            prompt_version=str(concept_grouping_raw.get("prompt_version", "stage831-concept-grouping-v2")),
            cache_enabled=bool(concept_grouping_raw.get("cache_enabled", True)),
            max_groups=max(1, int(concept_grouping_raw.get("max_groups", 64))),
            input_price_per_million_usd=float(concept_grouping_raw.get("input_price_per_million_usd", 2.0)),
            output_price_per_million_usd=float(concept_grouping_raw.get("output_price_per_million_usd", 12.0)),
            pricing_version=str(concept_grouping_raw.get("pricing_version", "2026-09-17")),
        ),
        note_synthesis=NoteSynthesisConfig(
            provider=str(note_synthesis_raw.get("provider", "openai")),
            model=str(note_synthesis_raw.get("model", "gpt-5.6-terra")),
            api_key_env=str(note_synthesis_raw.get("api_key_env", "OPENAI_API_KEY")),
            timeout_sec=float(note_synthesis_raw.get("timeout_sec", 180.0)),
            max_retries=int(note_synthesis_raw.get("max_retries", 2)),
            reasoning_effort=str(note_synthesis_raw.get("reasoning_effort", "medium")),
            prompt_version=str(note_synthesis_raw.get("prompt_version", "stage92-grounded-bilingual-note-v1")),
            cache_enabled=bool(note_synthesis_raw.get("cache_enabled", True)),
            repair_attempts=max(0, int(note_synthesis_raw.get("repair_attempts", 1))),
            max_summary_pairs_per_concept=max(1, int(note_synthesis_raw.get("max_summary_pairs_per_concept", 6))),
            max_ai_enrichments_per_concept=max(1, int(note_synthesis_raw.get("max_ai_enrichments_per_concept", 3))),
            input_price_per_million_usd=float(note_synthesis_raw.get("input_price_per_million_usd", 2.0)),
            output_price_per_million_usd=float(note_synthesis_raw.get("output_price_per_million_usd", 12.0)),
            pricing_version=str(note_synthesis_raw.get("pricing_version", "2026-09-17")),
        ),
        verification=VerificationConfig(
            provider=str(verification_raw.get("provider", "openai")),
            model=str(verification_raw.get("model", "gpt-5.6-terra")),
            api_key_env=str(verification_raw.get("api_key_env", "OPENAI_API_KEY")),
            timeout_sec=float(verification_raw.get("timeout_sec", 180.0)),
            max_retries=int(verification_raw.get("max_retries", 2)),
            reasoning_effort=str(verification_raw.get("reasoning_effort", "medium")),
            prompt_version=str(verification_raw.get("prompt_version", "stage1022-context-aware-grounding-v3")),
            cache_enabled=bool(verification_raw.get("cache_enabled", True)),
            repair_attempts=max(0, int(verification_raw.get("repair_attempts", 1))),
            primary_context_blocks=max(0, int(verification_raw.get("primary_context_blocks", 6))),
            primary_context_excerpt_chars=max(120, int(verification_raw.get("primary_context_excerpt_chars", 1200))),
            claim_context_chars=max(0, int(verification_raw.get("claim_context_chars", 320))),
            max_rationale_chars=max(80, int(verification_raw.get("max_rationale_chars", 600))),
            input_price_per_million_usd=float(verification_raw.get("input_price_per_million_usd", 2.0)),
            output_price_per_million_usd=float(verification_raw.get("output_price_per_million_usd", 12.0)),
            pricing_version=str(verification_raw.get("pricing_version", "2026-09-18")),
        ),
        concept_graph=ConceptGraphConfig(
            provider=str(concept_graph_raw.get("provider", "openai")),
            model=str(concept_graph_raw.get("model", "gpt-5.6-terra")),
            api_key_env=str(concept_graph_raw.get("api_key_env", "OPENAI_API_KEY")),
            timeout_sec=float(concept_graph_raw.get("timeout_sec", 180.0)),
            max_retries=int(concept_graph_raw.get("max_retries", 2)),
            reasoning_effort=str(concept_graph_raw.get("reasoning_effort", "medium")),
            prompt_version=str(concept_graph_raw.get("prompt_version", "stage1121-grounded-relations-v2")),
            cache_enabled=bool(concept_graph_raw.get("cache_enabled", True)),
            max_relations=max(0, int(concept_graph_raw.get("max_relations", 48))),
            input_price_per_million_usd=float(concept_graph_raw.get("input_price_per_million_usd", 2.0)),
            output_price_per_million_usd=float(concept_graph_raw.get("output_price_per_million_usd", 12.0)),
            pricing_version=str(concept_graph_raw.get("pricing_version", "2026-09-19")),
        ),
        grounded_qa=GroundedQAConfig(
            provider=str(grounded_qa_raw.get("provider", "openai")),
            model=str(grounded_qa_raw.get("model", "gpt-5.6-terra")),
            api_key_env=str(grounded_qa_raw.get("api_key_env", "OPENAI_API_KEY")),
            timeout_sec=float(grounded_qa_raw.get("timeout_sec", 180.0)),
            max_retries=max(0, int(grounded_qa_raw.get("max_retries", 2))),
            reasoning_effort=str(grounded_qa_raw.get("reasoning_effort", "medium")),
            retrieval_limit=max(1, int(grounded_qa_raw.get("retrieval_limit", 8))),
            max_evidence_items=max(1, int(grounded_qa_raw.get("max_evidence_items", 24))),
            evidence_excerpt_chars=max(120, int(grounded_qa_raw.get("evidence_excerpt_chars", 900))),
            max_context_chars=max(1000, int(grounded_qa_raw.get("max_context_chars", 24000))),
            repair_attempts=max(0, int(grounded_qa_raw.get("repair_attempts", 1))),
            input_price_per_million_usd=float(grounded_qa_raw.get("input_price_per_million_usd", 2.0)),
            output_price_per_million_usd=float(grounded_qa_raw.get("output_price_per_million_usd", 12.0)),
            pricing_version=str(grounded_qa_raw.get("pricing_version", "2026-09-26")),
        ),
        obsidian=ObsidianConfig(
            enabled=bool(obsidian_raw.get("enabled", True)),
            vault_path=_resolve(project_root, str(obsidian_raw.get("vault_path", "data/obsidian_vault"))),
            lecture_notes_dir=str(obsidian_raw.get("lecture_notes_dir", "LectureVault")),
        ),
        transcription=TranscriptionConfig(
            provider=str(transcription_raw.get("provider", "openai")),
            model=str(transcription_raw.get("model", "gpt-transcribe")),
            api_key_env=str(transcription_raw.get("api_key_env", "OPENAI_API_KEY")),
            timeout_sec=float(transcription_raw.get("timeout_sec", 180.0)),
            max_retries=int(transcription_raw.get("max_retries", 2)),
            price_per_audio_minute_usd=float(
                transcription_raw.get("price_per_audio_minute_usd", 0.0045)
            ),
            pricing_version=str(transcription_raw.get("pricing_version", "2026-09-13")),
            prompt_version=str(transcription_raw.get("prompt_version", "stage4-context-v1")),
        ),
    )


def _lexicon_review_values(item: dict[str, Any], key: str) -> tuple[str, ...]:
    policy = item.get("stt_lexicon", {})
    if not isinstance(policy, dict):
        raise ConfigError("stt_lexicon must be a mapping")
    values = policy.get(key, [])
    if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
        raise ConfigError(f"stt_lexicon.{key} must be a list of non-empty strings")
    return tuple(dict.fromkeys(v.strip() for v in values))


def load_courses_config(path: str | Path = "config/courses.yaml") -> list[CourseConfig]:
    config_path = Path(path).resolve()
    raw = _read_yaml(config_path)
    items = raw.get("courses")
    if not isinstance(items, list) or not items:
        raise ConfigError(f"'courses' must be a non-empty list: {config_path}")

    courses: list[CourseConfig] = []
    required = {
        "code",
        "slug",
        "term",
        "name_ko",
        "name_en",
        "professor_id",
        "lectures_per_week",
        "default_duration_min",
        "total_weeks",
    }

    seen: set[tuple[str, str]] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ConfigError(f"Course entry #{index + 1} must be a mapping")
        missing = sorted(required - set(item))
        if missing:
            raise ConfigError(
                f"Course entry #{index + 1} missing required fields: {', '.join(missing)}"
            )

        course = CourseConfig(
            stt_reviewed_terms=_lexicon_review_values(item, "reviewed_terms"),
            stt_reviewed_acronyms=_lexicon_review_values(item, "reviewed_acronyms"),
            stt_blocked_terms=_lexicon_review_values(item, "blocked_terms"),
            code=str(item["code"]).strip().upper(),
            slug=str(item["slug"]).strip(),
            term=str(item["term"]).strip().upper(),
            name_ko=str(item["name_ko"]).strip(),
            name_en=str(item["name_en"]).strip(),
            professor_id=str(item["professor_id"]).strip(),
            lectures_per_week=int(item["lectures_per_week"]),
            default_duration_min=int(item["default_duration_min"]),
            total_weeks=int(item["total_weeks"]),
            current_week=(
                int(item["current_week"]) if item.get("current_week") is not None else None
            ),
            primary_language=str(item.get("primary_language", "en")).strip().lower(),
            expected_languages=tuple(
                str(value).strip().lower()
                for value in item.get("expected_languages", ["en", "ko"])
                if str(value).strip()
            ),
        )

        key = (course.code, course.term)
        if key in seen:
            raise ConfigError(f"Duplicate course code/term pair: {key}")
        seen.add(key)
        courses.append(course)

    return courses


def ensure_runtime_directories(config: AppConfig, courses: list[CourseConfig]) -> None:
    for path in (config.paths.data_dir, config.paths.courses_dir, config.paths.logs_dir):
        path.mkdir(parents=True, exist_ok=True)

    (config.paths.data_dir / "audio" / "master").mkdir(parents=True, exist_ok=True)
    (config.paths.data_dir / "audio" / "temp").mkdir(parents=True, exist_ok=True)
    (config.paths.data_dir / "audio" / "processing").mkdir(parents=True, exist_ok=True)
    (config.paths.data_dir / "audio" / "source").mkdir(parents=True, exist_ok=True)
    (config.paths.data_dir / "audio" / "import_temp").mkdir(parents=True, exist_ok=True)
    for level in ("raw", "reviewed", "normalized"):
        (config.paths.data_dir / "transcripts" / level).mkdir(parents=True, exist_ok=True)
    (config.paths.data_dir / "jobs").mkdir(parents=True, exist_ok=True)
    (config.paths.data_dir / "evaluation").mkdir(parents=True, exist_ok=True)
    for resource_level in ("source", "parsed", "manifests", "visuals", "visual_analysis", "visual_manifests"):
        (config.paths.data_dir / "resources" / resource_level).mkdir(parents=True, exist_ok=True)

    for course in courses:
        root = config.paths.courses_dir / course.slug
        for resource in (
            "syllabus",
            "lecture_slide",
            "lab_practice",
            "reference",
            "assignment",
        ):
            (root / "resources" / resource).mkdir(parents=True, exist_ok=True)
        (root / "vault").mkdir(parents=True, exist_ok=True)
