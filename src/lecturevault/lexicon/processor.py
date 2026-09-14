from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

from lecturevault.config import AppConfig, CourseConfig
from lecturevault.db.repository import LectureVaultRepository

from .extract import TechnicalTermExtractor, normalize_term, EXTRACTOR_IMPLEMENTATION_VERSION
from .acronyms import ACRONYM_POLICY_VERSION
from .quality import STTTermQualityGate
from .cache_head import activate_build
from .models import LexiconBuildResult, LexiconSource


class CourseLexiconError(RuntimeError):
    pass


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def _stable_hash(payload: Any) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _flatten_visual_analysis(payload: dict[str, Any]) -> str:
    parts: list[str] = []
    summary = payload.get("summary")
    if isinstance(summary, str) and summary.strip():
        parts.append(summary.strip())
    for key in ("qualitative_observations", "labels"):
        value = payload.get(key)
        if isinstance(value, list):
            parts.extend(str(item).strip() for item in value if str(item).strip())
    relevance = payload.get("lecture_relevance")
    if isinstance(relevance, str) and relevance.strip():
        parts.append(relevance.strip())
    # Numeric values are intentionally not fed into term mining. Stage 5.5
    # treats exact visual numbers as higher-risk evidence.
    return "\n".join(parts)


class CourseLexiconProcessor:
    def __init__(
        self,
        *,
        app_config: AppConfig,
        repository: LectureVaultRepository,
        courses: list[CourseConfig],
    ):
        self.app_config = app_config
        self.repository = repository
        self.courses = courses
        self.config = app_config.course_lexicon
        self.extractor_version = EXTRACTOR_IMPLEMENTATION_VERSION
        self.extractor = TechnicalTermExtractor(
            max_ngram=self.config.max_ngram,
            min_score=self.config.min_score,
            min_occurrences=self.config.min_occurrences,
            max_terms=self.config.max_terms,
        )

    def _course_config(self, code: str, term: str) -> CourseConfig:
        code_u = code.strip().upper()
        term_u = term.strip().upper()
        for course in self.courses:
            if course.code == code_u and course.term == term_u:
                return course
        raise CourseLexiconError(f"Configured course not found: {code_u}/{term_u}")

    def _collect_sources(self, *, course_pk: str) -> tuple[list[LexiconSource], list[dict[str, Any]], int]:
        sources: list[LexiconSource] = []
        signature: list[dict[str, Any]] = []
        visual_analysis_count = 0
        seen_content_hashes: dict[str, str] = {}

        resources = {r.resource_pk: r for r in self.repository.list_resources_for_course(course_pk)}
        versions = {}
        for resource in resources.values():
            latest = self.repository.get_latest_resource_version(resource.resource_pk)
            if latest is not None:
                versions[latest.version_pk] = latest
        for pinned in self.repository.list_bound_resource_versions_for_course(course_pk):
            versions[pinned.version_pk] = pinned
        ordered = sorted(versions.values(), key=lambda v: (
            resources[v.resource_pk].resource_type, resources[v.resource_pk].file_name or "",
            v.resource_pk, v.version_pk,
        ))
        for version in ordered:
            resource = resources[version.resource_pk]
            if version.parse_status not in {"PARSED", "PARSED_WITH_WARNING"}:
                continue
            signature_item: dict[str, Any] = {
                "resource_pk": resource.resource_pk,
                "resource_type": resource.resource_type,
                "file_name": resource.file_name,
                "version_pk": version.version_pk,
                "sha256": version.sha256,
                "parser_version": version.parser_version,
                "blocks": [],
                "visual_analyses": [],
            }
            # The same professor file can be copied into two resource folders.
            # Exact-byte duplicates must not inflate term frequency/resource support.
            duplicate_of = seen_content_hashes.get(version.sha256)
            if duplicate_of is not None:
                signature_item["deduplicated_exact_sha_of"] = duplicate_of
                signature.append(signature_item)
                continue
            seen_content_hashes[version.sha256] = resource.resource_pk
            blocks = self.repository.list_resource_blocks(version_pk=version.version_pk)
            for block in blocks:
                locator = json.loads(block.locator_json or "{}")
                signature_item["blocks"].append(
                    {"block_pk": block.block_pk, "block_id": block.block_id, "text_hash": _stable_hash(block.text)}
                )
                # TABLE_PREVIEW is intentionally excluded from lexical mining;
                # column/schema names are retained via TABLE_SCHEMA.
                if block.block_type == "TABLE_PREVIEW":
                    continue
                weight = 1.0
                if block.block_type in {"PPTX_SLIDE", "PDF_PAGE", "NOTEBOOK_MARKDOWN"}:
                    weight = 1.15
                elif block.block_type == "TABLE_SCHEMA":
                    weight = 0.8
                elif block.block_type == "NOTEBOOK_CODE":
                    weight = 0.7
                sources.append(
                    LexiconSource(
                        source_type="RESOURCE_BLOCK",
                        text=block.text,
                        weight=weight,
                        resource_pk=resource.resource_pk,
                        version_pk=version.version_pk,
                        block_pk=block.block_pk,
                        resource_type=resource.resource_type,
                        resource_name=resource.file_name or resource.file_path_or_url,
                        locator=locator,
                    )
                )

            if self.config.include_visual_analysis:
                for visual in self.repository.list_resource_visuals(version_pk=version.version_pk):
                    analyses = [a for a in self.repository.list_resource_visual_analyses(visual.visual_pk) if a.status == "COMPLETED"]
                    if not analyses:
                        continue
                    # Multiple model/prompt analyses can exist. Use only the newest
                    # completed one for lexicon mining while retaining its identity in
                    # the build fingerprint.
                    analysis = analyses[-1]
                    try:
                        payload = json.loads(analysis.output_json)
                    except json.JSONDecodeError:
                        continue
                    text = _flatten_visual_analysis(payload)
                    if not text.strip():
                        continue
                    visual_analysis_count += 1
                    locator = json.loads(visual.locator_json or "{}")
                    signature_item["visual_analyses"].append(
                        {
                            "analysis_pk": analysis.analysis_pk,
                            "visual_pk": visual.visual_pk,
                            "input_hash": analysis.input_hash,
                            "model": analysis.model,
                            "prompt_version": analysis.prompt_version,
                            "output_hash": _stable_hash(payload),
                        }
                    )
                    sources.append(
                        LexiconSource(
                            source_type="VISUAL_ANALYSIS",
                            text=text,
                            weight=1.8,
                            resource_pk=resource.resource_pk,
                            version_pk=version.version_pk,
                            visual_pk=visual.visual_pk,
                            analysis_pk=analysis.analysis_pk,
                            resource_type=resource.resource_type,
                            resource_name=resource.file_name or resource.file_path_or_url,
                            locator=locator,
                        )
                    )
            signature.append(signature_item)
        signature.sort(key=lambda item: (item["resource_type"], item["file_name"] or "", item["resource_pk"]))
        return sources, signature, visual_analysis_count

    def _artifact_path(self, *, course_code: str, term: str, input_hash: str) -> Path:
        safe_version = self.extractor_version.replace("/", "_").replace("\\", "_")
        return (
            self.app_config.paths.data_dir
            / "lexicon"
            / f"{course_code}-{term}"
            / f"course_lexicon_{input_hash[:12]}_{safe_version}.json"
        )

    def build(self, *, course_code: str, term: str, force: bool = False) -> LexiconBuildResult:
        course_cfg = self._course_config(course_code, term)
        course = self.repository.get_course(course_cfg.code, course_cfg.term)
        if course is None:
            raise CourseLexiconError(f"Course not initialized: {course_cfg.code}/{course_cfg.term}")

        self.extractor.reviewed_terms = (*course_cfg.stt_reviewed_terms, *course_cfg.stt_reviewed_acronyms)
        sources, source_signature, visual_analysis_count = self._collect_sources(course_pk=course.course_pk)
        if not sources:
            raise CourseLexiconError(
                "No parsed resource blocks are available. Run ingest-resources before build-lexicon."
            )
        fingerprint_payload = {
            "course_pk": course.course_pk,
            "extractor_version": self.extractor_version,
            "configured_extractor_label": self.config.extractor_version,
            "acronym_policy_version": ACRONYM_POLICY_VERSION,
            "quality_policy": STTTermQualityGate(
                reviewed_terms=course_cfg.stt_reviewed_terms,
                reviewed_acronyms=course_cfg.stt_reviewed_acronyms,
                blocked_terms=course_cfg.stt_blocked_terms,
            ).policy_signature(),
            "max_ngram": self.config.max_ngram,
            "min_score": self.config.min_score,
            "min_occurrences": self.config.min_occurrences,
            "max_terms": self.config.max_terms,
            "include_visual_analysis": self.config.include_visual_analysis,
            "sources": source_signature,
        }
        input_hash = _stable_hash(fingerprint_payload)
        artifact_path = self._artifact_path(
            course_code=course.course_code,
            term=course.term,
            input_hash=input_hash,
        )
        existing = self.repository.get_course_lexicon_build(
            course_pk=course.course_pk,
            input_hash=input_hash,
            extractor_version=self.extractor_version,
        )
        # Prefer the active compatible build, including a preserved recovery or
        # forced rebuild. Otherwise a missing old artifact would cause a new
        # recovery on every invocation despite an already valid replacement.
        active = self.repository.get_latest_course_lexicon_build(course.course_pk)
        checked: set[str] = set()
        for candidate in (active, existing):
            if candidate is None or candidate.build_pk in checked:
                continue
            checked.add(candidate.build_pk)
            cache_valid = False
            try:
                cached = json.loads(Path(candidate.artifact_path).read_text(encoding="utf-8"))
                stored_fingerprint = cached.get("fingerprint", {})
                comparable = {k: v for k, v in stored_fingerprint.items()
                              if k not in {"rebuild_of", "rebuild_nonce"}}
                cache_valid = (
                    cached.get("input_hash") == candidate.input_hash
                    and _stable_hash(stored_fingerprint) == candidate.input_hash
                    and cached.get("extractor_version") == self.extractor_version
                    and comparable == fingerprint_payload
                    and len(cached.get("terms", [])) == candidate.term_count
                )
            except (OSError, ValueError, AttributeError, TypeError):
                cache_valid = False
            if cache_valid and not force:
                activate_build(artifact_path=candidate.artifact_path,
                               course_pk=course.course_pk, build_pk=candidate.build_pk)
                return LexiconBuildResult(
                    build_pk=candidate.build_pk, course_code=course.course_code,
                    term=course.term, input_hash=candidate.input_hash,
                    extractor_version=candidate.extractor_version,
                    artifact_path=Path(candidate.artifact_path), reused=True,
                    term_count=candidate.term_count, alias_count=candidate.alias_count,
                    evidence_count=candidate.evidence_count,
                    visual_analysis_count=candidate.visual_analysis_count,
                )

        # Never replace an earlier build's terms or artifact on --force or
        # recovery. A normal unchanged build still uses its stable fingerprint.
        if force or existing is not None or artifact_path.exists():
            fingerprint_payload["rebuild_of"] = input_hash
            fingerprint_payload["rebuild_nonce"] = uuid.uuid4().hex
            input_hash = _stable_hash(fingerprint_payload)
            artifact_path = self._artifact_path(course_code=course.course_code,
                                                term=course.term, input_hash=input_hash)

        terms = self.extractor.extract(sources)
        alias_count = sum(len(item.aliases) for item in terms)
        evidence_count = sum(len(item.evidence) for item in terms)
        payload = {
            "schema_version": "1.1",
            "fingerprint": fingerprint_payload,
            "quality_policy": fingerprint_payload["quality_policy"],
            "alias_audit": self.extractor.alias_audit,
            "source_versions": source_signature,
            "course": {"course_pk": course.course_pk, "code": course.course_code, "term": course.term},
            "input_hash": input_hash,
            "extractor_version": self.extractor_version,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source_summary": {
                "source_count": len(sources),
                "resource_count": len({s.resource_pk for s in sources if s.resource_pk}),
                "registered_resource_count": len({s["resource_pk"] for s in source_signature}),
                "resource_version_count": len(source_signature),
                "independent_content_count": len({s["sha256"] for s in source_signature}),
                "visual_analysis_count": visual_analysis_count,
            },
            "terms": [
                {
                    "canonical_term": item.canonical_term,
                    "normalized_term": item.normalized_term,
                    "term_type": item.term_type,
                    "score": item.score,
                    "occurrence_count": item.occurrence_count,
                    "resource_count": item.resource_count,
                    "visual_support_count": item.visual_support_count,
                    "aliases": list(item.aliases),
                    "evidence": [asdict(ev) for ev in item.evidence],
                }
                for item in terms
            ],
        }
        _atomic_json(artifact_path, payload)
        build = self.repository.upsert_course_lexicon_build(
            course_pk=course.course_pk,
            input_hash=input_hash,
            extractor_version=self.extractor_version,
            artifact_path=artifact_path,
            term_count=len(terms),
            alias_count=alias_count,
            evidence_count=evidence_count,
            visual_analysis_count=visual_analysis_count,
        )
        self.repository.replace_course_lexicon_terms(
            build_pk=build.build_pk,
            course_pk=course.course_pk,
            terms=[
                {
                    "canonical_term": item.canonical_term,
                    "normalized_term": item.normalized_term,
                    "term_type": item.term_type,
                    "score": item.score,
                    "occurrence_count": item.occurrence_count,
                    "resource_count": item.resource_count,
                    "visual_support_count": item.visual_support_count,
                    "aliases": [
                        {"alias": alias, "normalized_alias": normalize_term(alias)}
                        for alias in item.aliases
                    ],
                    "evidence": [asdict(ev) for ev in item.evidence],
                }
                for item in terms
            ],
        )
        activate_build(artifact_path=artifact_path, course_pk=course.course_pk, build_pk=build.build_pk)
        return LexiconBuildResult(
            build_pk=build.build_pk,
            course_code=course.course_code,
            term=course.term,
            input_hash=input_hash,
            extractor_version=build.extractor_version,
            artifact_path=artifact_path,
            reused=False,
            term_count=len(terms),
            alias_count=alias_count,
            evidence_count=evidence_count,
            visual_analysis_count=visual_analysis_count,
        )
