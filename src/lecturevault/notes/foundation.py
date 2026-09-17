from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable
import hashlib
import json

from lecturevault.db.models import (
    AtomicClaim,
    ConceptGroup,
    ConceptGroupMembership,
    NoteAIEnrichment,
    NoteClaimCoverage,
    NoteConceptSection,
    NoteGenerationRun,
    NoteSummaryUnit,
    NoteSummaryUnitClaim,
)
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.knowledge.evidence import load_canonical_evidence_document
from lecturevault.knowledge.grouping import build_claim_snapshot


NOTE_CONTRACT_VERSION = "stage91-bilingual-note-foundation-v1"
NOTE_GENERATOR_VERSION = "stage91-deterministic-note-foundation-v1"
NOTE_ARTIFACT_KIND = "STRUCTURED_NOTE_DRAFT"
NOTE_ARTIFACT_SCHEMA = "stage91-structured-note-v1"
NOTE_PREVIEW_ARTIFACT_TYPE = "NOTE_DRAFT_PREVIEW_MD"
NOTE_STRUCTURED_ARTIFACT_TYPE = "STRUCTURED_NOTE_DRAFT_JSON"
NOTE_CLASS_ORDER = ("ACADEMIC", "LAB_PROCEDURE", "ADMINISTRATIVE", "OTHER")
NOTE_COVERAGE_STATUSES = ("USED_IN_SUMMARY", "SUPPORTING_ONLY", "REDUNDANT")


class NoteFoundationError(RuntimeError):
    pass


@dataclass(frozen=True)
class NoteSourceSnapshot:
    lecture_pk: str
    canonical_pk: str
    claim_run_pk: str
    grouping_run_pk: str
    canonical_sha256: str
    canonical_text_sha256: str
    claim_snapshot_sha256: str
    grouping_artifact_sha256: str
    source_hash: str
    claim_count: int
    group_count: int
    membership_count: int
    source_languages: tuple[str, ...]


@dataclass(frozen=True)
class AudioEvidenceRange:
    segment_id: str
    start_sec: float
    end_sec: float
    claim_ids: tuple[str, ...]


@dataclass(frozen=True)
class NoteMaterializationReport:
    note_run_pk: str
    lecture_id: str
    section_count: int
    claim_count: int
    summary_pair_count: int
    artifact_path: Path
    artifact_sha256: str
    preview_path: Path
    preview_sha256: str
    reused: bool


def _json_hash(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _transcript_evidence_snapshot(
    repository: LectureVaultRepository,
    claims: Iterable[AtomicClaim],
) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {}
    for claim in claims:
        rows: list[dict[str, Any]] = []
        for ev in repository.list_claim_evidence_spans(claim.claim_pk):
            if ev.source_type != "CANONICAL_TRANSCRIPT" or ev.evidence_role != "CLAIM_SUPPORT":
                continue
            rows.append(
                {
                    "segment_id": ev.segment_id,
                    "start_char": ev.start_char,
                    "end_char": ev.end_char,
                    "excerpt": ev.excerpt,
                    "source_sha256": ev.source_sha256,
                }
            )
        if not rows:
            raise NoteFoundationError(f"Atomic claim has no Canonical CLAIM_SUPPORT: {claim.claim_id}")
        result[claim.claim_pk] = rows
    return result


def build_note_source_snapshot(
    repository: LectureVaultRepository,
    *,
    claim_run_pk: str,
    grouping_run_pk: str,
) -> NoteSourceSnapshot:
    claim_run = repository.get_claim_extraction_run(claim_run_pk)
    if claim_run is None:
        raise NoteFoundationError(f"Claim extraction run not found: {claim_run_pk}")
    if claim_run.status != "COMPLETED":
        raise NoteFoundationError("Stage 9 requires a COMPLETED claim extraction run")
    grouping_run = repository.get_concept_grouping_run(grouping_run_pk)
    if grouping_run is None:
        raise NoteFoundationError(f"Concept grouping run not found: {grouping_run_pk}")
    if grouping_run.status != "COMPLETED":
        raise NoteFoundationError("Stage 9 requires a COMPLETED concept grouping run")
    if grouping_run.claim_run_pk != claim_run_pk or grouping_run.lecture_pk != claim_run.lecture_pk:
        raise NoteFoundationError("Concept grouping is pinned to different Stage 8 inputs")

    canonical = repository.get_golden_transcript_version(claim_run.canonical_pk)
    if canonical is None:
        raise NoteFoundationError(f"Canonical transcript not found: {claim_run.canonical_pk}")
    if canonical.lecture_pk != claim_run.lecture_pk:
        raise NoteFoundationError("Canonical transcript belongs to a different lecture")
    if canonical.sha256.lower() != claim_run.canonical_sha256.lower():
        raise NoteFoundationError("Canonical artifact SHA-256 differs from claim-run provenance")
    document = load_canonical_evidence_document(
        canonical,
        expected_text_sha256=claim_run.canonical_text_sha256,
    )

    grouping_artifact = Path(grouping_run.artifact_path or "")
    if not grouping_artifact.is_file():
        raise NoteFoundationError(f"Concept grouping artifact is missing: {grouping_artifact}")
    actual_grouping_sha = _sha256_file(grouping_artifact)
    if not grouping_run.artifact_sha256 or actual_grouping_sha != grouping_run.artifact_sha256.lower():
        raise NoteFoundationError("Concept grouping artifact SHA-256 mismatch")
    try:
        grouping_payload = json.loads(grouping_artifact.read_text(encoding="utf-8"))
    except Exception as exc:
        raise NoteFoundationError("Concept grouping artifact is not valid UTF-8 JSON") from exc
    if str(grouping_payload.get("grouping_run_pk", "")) != grouping_run_pk:
        raise NoteFoundationError("Concept grouping artifact run identity mismatch")
    if str(grouping_payload.get("claim_run_pk", "")) != claim_run_pk:
        raise NoteFoundationError("Concept grouping artifact claim-run identity mismatch")
    if str(grouping_payload.get("claim_snapshot_sha256", "")).lower() != grouping_run.claim_snapshot_sha256.lower():
        raise NoteFoundationError("Concept grouping artifact claim snapshot mismatch")

    claims = tuple(repository.list_atomic_claims(claim_run_pk))
    groups = tuple(repository.list_concept_groups(grouping_run_pk))
    memberships = tuple(repository.list_concept_group_memberships(grouping_run_pk))
    if not claims or not groups or len(memberships) != len(claims):
        raise NoteFoundationError(
            f"Stage 8 grouping coverage is incomplete: claims={len(claims)}, groups={len(groups)}, memberships={len(memberships)}"
        )
    claim_pks = {c.claim_pk for c in claims}
    membership_claims = {m.claim_pk for m in memberships}
    if membership_claims != claim_pks:
        raise NoteFoundationError("Stage 8 concept memberships do not cover the exact claim set")

    relations = tuple(repository.list_claim_relations(claim_run_pk))
    evidence = _transcript_evidence_snapshot(repository, claims)
    _, actual_claim_snapshot_sha = build_claim_snapshot(
        claims,
        transcript_evidence=evidence,
        relations=relations,
    )
    if actual_claim_snapshot_sha != grouping_run.claim_snapshot_sha256.lower():
        raise NoteFoundationError("Current grounded claim snapshot differs from completed grouping provenance")

    source_languages = tuple(sorted({(claim.source_language or "unknown").strip().lower() or "unknown" for claim in claims}))
    source_payload = {
        "contract_version": NOTE_CONTRACT_VERSION,
        "lecture_pk": claim_run.lecture_pk,
        "canonical_pk": canonical.golden_pk,
        "canonical_sha256": canonical.sha256.lower(),
        "canonical_text_sha256": document.text_sha256,
        "claim_run_pk": claim_run_pk,
        "claim_snapshot_sha256": actual_claim_snapshot_sha,
        "grouping_run_pk": grouping_run_pk,
        "grouping_artifact_sha256": actual_grouping_sha,
        "claim_count": len(claims),
        "group_count": len(groups),
        "membership_count": len(memberships),
        "source_languages": list(source_languages),
    }
    return NoteSourceSnapshot(
        lecture_pk=claim_run.lecture_pk,
        canonical_pk=canonical.golden_pk,
        claim_run_pk=claim_run_pk,
        grouping_run_pk=grouping_run_pk,
        canonical_sha256=canonical.sha256.lower(),
        canonical_text_sha256=document.text_sha256,
        claim_snapshot_sha256=actual_claim_snapshot_sha,
        grouping_artifact_sha256=actual_grouping_sha,
        source_hash=_json_hash(source_payload),
        claim_count=len(claims),
        group_count=len(groups),
        membership_count=len(memberships),
        source_languages=source_languages,
    )


def section_audio_evidence_ranges(
    repository: LectureVaultRepository,
    *,
    grouping_run_pk: str,
    concept_pk: str,
) -> tuple[AudioEvidenceRange, ...]:
    grouping_run = repository.get_concept_grouping_run(grouping_run_pk)
    if grouping_run is None:
        raise NoteFoundationError(f"Concept grouping run not found: {grouping_run_pk}")
    memberships = [
        item
        for item in repository.list_concept_group_memberships(grouping_run_pk)
        if item.concept_pk == concept_pk
    ]
    if not memberships:
        raise NoteFoundationError(f"Concept has no Stage 8 memberships: {concept_pk}")
    claims = {claim.claim_pk: claim for claim in repository.list_atomic_claims(grouping_run.claim_run_pk)}
    duplicate_sources = {
        rel.source_claim_pk
        for rel in repository.list_claim_relations(grouping_run.claim_run_pk)
        if rel.relation_type == "OVERLAP_DUPLICATE_OF"
    }
    by_segment: dict[str, dict[str, Any]] = {}
    for membership in memberships:
        if membership.claim_pk in duplicate_sources:
            continue
        claim = claims[membership.claim_pk]
        for ev in repository.list_claim_evidence_spans(claim.claim_pk):
            if ev.source_type != "CANONICAL_TRANSCRIPT" or ev.evidence_role != "CLAIM_SUPPORT":
                continue
            if not ev.segment_id or ev.start_sec is None or ev.end_sec is None:
                raise NoteFoundationError(f"Canonical evidence lacks chunk envelope: {claim.claim_id}")
            current = by_segment.get(ev.segment_id)
            envelope = (float(ev.start_sec), float(ev.end_sec))
            if current is None:
                by_segment[ev.segment_id] = {
                    "start_sec": envelope[0],
                    "end_sec": envelope[1],
                    "claim_ids": {claim.claim_id},
                }
            else:
                if (current["start_sec"], current["end_sec"]) != envelope:
                    raise NoteFoundationError(
                        f"Inconsistent chunk envelope for segment {ev.segment_id}: "
                        f"{(current['start_sec'], current['end_sec'])} != {envelope}"
                    )
                current["claim_ids"].add(claim.claim_id)
    if not by_segment:
        raise NoteFoundationError(f"Concept has no renderable Canonical audio evidence: {concept_pk}")
    rows = [
        AudioEvidenceRange(
            segment_id=segment_id,
            start_sec=data["start_sec"],
            end_sec=data["end_sec"],
            claim_ids=tuple(sorted(data["claim_ids"])),
        )
        for segment_id, data in by_segment.items()
    ]
    rows.sort(key=lambda item: (item.start_sec, item.end_sec, item.segment_id))
    return tuple(rows)


def _fmt_audio_time(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


class NoteDraftMaterializer:
    def __init__(
        self,
        *,
        repository: LectureVaultRepository,
        output_root: str | Path,
    ):
        self.repository = repository
        self.output_root = Path(output_root)

    def _verify_completed(self, run: NoteGenerationRun, lecture_id: str) -> NoteMaterializationReport:
        if not run.artifact_path or not run.artifact_sha256 or not run.preview_path or not run.preview_sha256:
            raise NoteFoundationError("Completed note run is missing artifact provenance")
        artifact = Path(run.artifact_path)
        preview = Path(run.preview_path)
        if not artifact.is_file() or _sha256_file(artifact) != run.artifact_sha256.lower():
            raise NoteFoundationError("Completed structured note artifact is missing or has been modified")
        if not preview.is_file() or _sha256_file(preview) != run.preview_sha256.lower():
            raise NoteFoundationError("Completed note preview is missing or has been modified")
        counts = self.repository.validate_note_generation_run(run.note_run_pk)
        return NoteMaterializationReport(
            note_run_pk=run.note_run_pk,
            lecture_id=lecture_id,
            section_count=counts["section_count"],
            claim_count=counts["claim_count"],
            summary_pair_count=counts["summary_pair_count"],
            artifact_path=artifact,
            artifact_sha256=run.artifact_sha256,
            preview_path=preview,
            preview_sha256=run.preview_sha256,
            reused=True,
        )

    def materialize(self, note_run_pk: str, *, model_run_pk: str | None = None) -> NoteMaterializationReport:
        run = self.repository.get_note_generation_run(note_run_pk)
        if run is None:
            raise NoteFoundationError(f"Note generation run not found: {note_run_pk}")
        lecture = self.repository.get_lecture_by_pk(run.lecture_pk)
        if lecture is None:
            raise NoteFoundationError(f"Lecture not found: {run.lecture_pk}")
        if run.status == "COMPLETED":
            return self._verify_completed(run, lecture.lecture_id)
        if run.status != "PREPARED":
            raise NoteFoundationError(f"Note run cannot be materialized from status={run.status}")

        source = build_note_source_snapshot(
            self.repository,
            claim_run_pk=run.claim_run_pk,
            grouping_run_pk=run.grouping_run_pk,
        )
        if (
            source.canonical_pk != run.canonical_pk
            or source.canonical_sha256 != run.canonical_sha256
            or source.claim_snapshot_sha256 != run.claim_snapshot_sha256
            or source.grouping_artifact_sha256 != run.grouping_artifact_sha256
        ):
            raise NoteFoundationError("Pinned Stage 8 provenance changed after note-run creation")
        counts = self.repository.validate_note_generation_run(note_run_pk)

        claims = {c.claim_pk: c for c in self.repository.list_atomic_claims(run.claim_run_pk)}
        groups = {g.concept_pk: g for g in self.repository.list_concept_groups(run.grouping_run_pk)}
        sections = self.repository.list_note_concept_sections(note_run_pk)
        units = self.repository.list_note_summary_units(note_run_pk)
        unit_claims = self.repository.list_note_summary_unit_claims(note_run_pk)
        coverage = self.repository.list_note_claim_coverage(note_run_pk)
        enrichments = self.repository.list_note_ai_enrichments(note_run_pk)

        units_by_section: dict[str, list[NoteSummaryUnit]] = {}
        for unit in units:
            units_by_section.setdefault(unit.section_pk, []).append(unit)
        support_by_unit: dict[str, list[str]] = {}
        for link in unit_claims:
            support_by_unit.setdefault(link.summary_unit_pk, []).append(link.claim_pk)
        coverage_by_section: dict[str, list[NoteClaimCoverage]] = {}
        for item in coverage:
            coverage_by_section.setdefault(item.section_pk, []).append(item)
        enrich_by_section: dict[str, list[NoteAIEnrichment]] = {}
        for item in enrichments:
            enrich_by_section.setdefault(item.section_pk, []).append(item)

        section_payloads: list[dict[str, Any]] = []
        for section in sections:
            group = groups[section.concept_pk]
            section_units = units_by_section.get(section.section_pk, [])
            by_pair: dict[str, dict[str, NoteSummaryUnit]] = {}
            for unit in section_units:
                by_pair.setdefault(unit.pair_id, {})[unit.language] = unit
            pairs = []
            for pair_id, lang_map in sorted(
                by_pair.items(), key=lambda item: lang_map_position(item[1])
            ):
                en = lang_map["EN"]
                ko = lang_map["KO"]
                support_pks = tuple(sorted(support_by_unit[en.summary_unit_pk]))
                support_rows = [
                    {
                        "claim_pk": pk,
                        "claim_id": claims[pk].claim_id,
                        "source_language": claims[pk].source_language or "unknown",
                    }
                    for pk in support_pks
                ]
                pairs.append(
                    {
                        "pair_id": pair_id,
                        "unit_type": en.unit_type,
                        "position": en.position,
                        "en": {"summary_unit_pk": en.summary_unit_pk, "text": en.text},
                        "ko": {"summary_unit_pk": ko.summary_unit_pk, "text": ko.text},
                        "supporting_claims": support_rows,
                    }
                )
            audio = section_audio_evidence_ranges(
                self.repository,
                grouping_run_pk=run.grouping_run_pk,
                concept_pk=section.concept_pk,
            )
            section_payloads.append(
                {
                    "section_pk": section.section_pk,
                    "concept_pk": section.concept_pk,
                    "concept_id": section.concept_id,
                    "concept_class": section.concept_class,
                    "display_name_en": section.display_name_en,
                    "display_name_ko": section.display_name_ko,
                    "section_order": section.section_order,
                    "summary_pairs": pairs,
                    "claim_coverage": [
                        {
                            "claim_pk": row.claim_pk,
                            "claim_id": claims[row.claim_pk].claim_id,
                            "source_language": claims[row.claim_pk].source_language or "unknown",
                            "coverage_status": row.coverage_status,
                            "reason": row.reason,
                        }
                        for row in sorted(
                            coverage_by_section.get(section.section_pk, []),
                            key=lambda row: claims[row.claim_pk].claim_id,
                        )
                    ],
                    "ai_enrichments": [
                        {
                            "enrichment_pk": row.enrichment_pk,
                            "position": row.position,
                            "language": row.language,
                            "text": row.text,
                            "basis_type": row.basis_type,
                        }
                        for row in sorted(
                            enrich_by_section.get(section.section_pk, []),
                            key=lambda row: row.position,
                        )
                    ],
                    "lecture_evidence": [asdict(row) for row in audio],
                }
            )

        payload = {
            "schema_version": NOTE_ARTIFACT_SCHEMA,
            "artifact_kind": NOTE_ARTIFACT_KIND,
            "publication_status": "DRAFT_ONLY",
            "lecture_id": lecture.lecture_id,
            "lecture_pk": lecture.lecture_pk,
            "note_run_pk": note_run_pk,
            "canonical_pk": run.canonical_pk,
            "claim_run_pk": run.claim_run_pk,
            "grouping_run_pk": run.grouping_run_pk,
            "contract_version": run.contract_version,
            "generator_version": run.generator_version,
            "input_hash": run.input_hash,
            "source": asdict(source),
            "summary": counts,
            "sections": section_payloads,
        }

        run_dir = self.output_root / lecture.lecture_id / note_run_pk
        run_dir.mkdir(parents=True, exist_ok=True)
        artifact_path = run_dir / "structured_note.json"
        preview_path = run_dir / "note_preview.md"
        artifact_bytes = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        artifact_path.write_bytes(artifact_bytes)
        preview_path.write_bytes(self._render_preview(section_payloads).encode("utf-8"))
        artifact_sha = _sha256_file(artifact_path)
        preview_sha = _sha256_file(preview_path)

        self.repository.create_artifact(
            lecture_pk=lecture.lecture_pk,
            artifact_type=NOTE_STRUCTURED_ARTIFACT_TYPE,
            file_path=artifact_path,
            schema_version=NOTE_ARTIFACT_SCHEMA,
            sha256=artifact_sha,
            producer="LectureVault",
            producer_version=run.generator_version,
        )
        self.repository.create_artifact(
            lecture_pk=lecture.lecture_pk,
            artifact_type=NOTE_PREVIEW_ARTIFACT_TYPE,
            file_path=preview_path,
            schema_version=NOTE_ARTIFACT_SCHEMA,
            sha256=preview_sha,
            producer="LectureVault",
            producer_version=run.generator_version,
        )
        completed = self.repository.finalize_note_generation_run(
            note_run_pk=note_run_pk,
            artifact_path=artifact_path,
            artifact_sha256=artifact_sha,
            preview_path=preview_path,
            preview_sha256=preview_sha,
            model_run_pk=model_run_pk,
        )
        return NoteMaterializationReport(
            note_run_pk=note_run_pk,
            lecture_id=lecture.lecture_id,
            section_count=counts["section_count"],
            claim_count=counts["claim_count"],
            summary_pair_count=counts["summary_pair_count"],
            artifact_path=artifact_path,
            artifact_sha256=completed.artifact_sha256 or artifact_sha,
            preview_path=preview_path,
            preview_sha256=completed.preview_sha256 or preview_sha,
            reused=False,
        )

    @staticmethod
    def _render_preview(sections: list[dict[str, Any]]) -> str:
        lines = ["# Lecture Notes", ""]
        headings = {
            "ACADEMIC": "Academic Concepts",
            "LAB_PROCEDURE": "Lab / Practice",
            "ADMINISTRATIVE": "Course Administration",
            "OTHER": "Other",
        }
        by_class: dict[str, list[dict[str, Any]]] = {key: [] for key in NOTE_CLASS_ORDER}
        for section in sections:
            by_class.setdefault(section["concept_class"], []).append(section)
        for klass in NOTE_CLASS_ORDER:
            rows = by_class.get(klass, [])
            if not rows:
                continue
            lines.extend([f"## {headings[klass]}", ""])
            for section in sorted(rows, key=lambda row: row["section_order"]):
                lines.extend(
                    [
                        f"### {section['display_name_en']} · {section['display_name_ko']}",
                        "",
                        "#### English",
                    ]
                )
                for pair in sorted(section["summary_pairs"], key=lambda row: row["position"]):
                    prefix = "1." if pair["unit_type"] == "STEP" else "-"
                    lines.append(f"{prefix} {pair['en']['text']}")
                lines.extend(["", "#### 한국어"])
                for pair in sorted(section["summary_pairs"], key=lambda row: row["position"]):
                    prefix = "1." if pair["unit_type"] == "STEP" else "-"
                    lines.append(f"{prefix} {pair['ko']['text']}")
                if section["ai_enrichments"]:
                    lines.extend(["", "#### Additional Explanation — AI"])
                    for item in section["ai_enrichments"]:
                        lines.append(f"- {item['text']}")
                lines.extend(["", "<details>", "<summary>Lecture Evidence</summary>", "", "🎧 Original audio"])
                for item in section["lecture_evidence"]:
                    lines.append(
                        f"- {_fmt_audio_time(item['start_sec'])}–{_fmt_audio_time(item['end_sec'])} · {item['segment_id']}"
                    )
                lines.extend(
                    [
                        "",
                        "※ Chunk-level evidence ranges; not exact sentence timestamps.",
                        "",
                        "</details>",
                        "",
                    ]
                )
        return "\n".join(lines).rstrip() + "\n"


def lang_map_position(lang_map: dict[str, NoteSummaryUnit]) -> tuple[int, str]:
    unit = lang_map.get("EN") or lang_map.get("KO")
    assert unit is not None
    return unit.position, unit.pair_id
