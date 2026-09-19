from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

from lecturevault.db.models import (
    PublicationGate,
    VerificationResult,
    VerificationRun,
)
from lecturevault.db.repository import LectureVaultRepository


VERIFICATION_CONTRACT_VERSION = "stage101-independent-verification-foundation-v1"
VERIFICATION_VERIFIER_VERSION = "stage101-deterministic-verification-foundation-v1"
VERIFICATION_REPORT_SCHEMA = "stage101-verification-report-v1"
PUBLICATION_GATE_SCHEMA = "stage101-publication-gate-v1"
VERIFICATION_REPORT_ARTIFACT_TYPE = "VERIFICATION_REPORT_JSON"
VERIFICATION_PREVIEW_ARTIFACT_TYPE = "VERIFICATION_REPORT_MD"
PUBLICATION_GATE_ARTIFACT_TYPE = "PUBLICATION_GATE_JSON"

VERIFICATION_DIMENSIONS = (
    "CLAIM_GROUNDING",
    "SUMMARY_GROUNDING",
    "TRANSLATION_ALIGNMENT",
    "RESOURCE_CONSISTENCY",
    "AI_ENRICHMENT_VERIFICATION",
)
VERIFICATION_VERDICTS = (
    "SUPPORTED",
    "PARTIALLY_SUPPORTED",
    "CONTRADICTED",
    "INSUFFICIENT_EVIDENCE",
)
MANDATORY_DIMENSIONS = (
    "CLAIM_GROUNDING",
    "SUMMARY_GROUNDING",
    "TRANSLATION_ALIGNMENT",
    "AI_ENRICHMENT_VERIFICATION",
)
GATE_STATUSES = ("READY", "HOLD", "OMIT", "READY_WITH_HELD_SECTIONS")


class VerificationFoundationError(RuntimeError):
    pass


@dataclass(frozen=True)
class VerificationSourceSnapshot:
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
    source_hash: str
    claim_count: int
    section_count: int
    summary_pair_count: int
    ai_enrichment_count: int
    source_languages: tuple[str, ...]


@dataclass(frozen=True)
class GateCandidate:
    target_type: str
    target_pk: str
    gate_status: str
    blocker_result_pks: tuple[str, ...]
    reason: str | None = None


@dataclass(frozen=True)
class VerificationMaterializationReport:
    verification_run_pk: str
    lecture_id: str
    note_run_pk: str
    result_count: int
    evidence_count: int
    gate_count: int
    held_section_count: int
    omitted_ai_enrichment_count: int
    note_gate_status: str
    report_path: Path
    report_sha256: str
    preview_path: Path
    preview_sha256: str
    gate_path: Path
    gate_sha256: str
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


def _write_json(path: Path, payload: Any) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def _write_text(path: Path, text: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode("utf-8")
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def summary_pair_target_pk(section_pk: str, pair_id: str) -> str:
    section = section_pk.strip()
    pair = pair_id.strip()
    if not section or not pair or "::" in section or "::" in pair:
        raise ValueError("section_pk and pair_id are required and cannot contain '::'")
    return f"{section}::{pair}"


def build_verification_source_snapshot(
    repository: LectureVaultRepository,
    *,
    note_run_pk: str,
) -> VerificationSourceSnapshot:
    note_run = repository.get_note_generation_run(note_run_pk)
    if note_run is None:
        raise VerificationFoundationError(f"Note generation run not found: {note_run_pk}")
    if note_run.status != "COMPLETED":
        raise VerificationFoundationError("Stage 10 requires a COMPLETED Stage 9 note run")

    artifact_path = Path(note_run.artifact_path or "")
    preview_path = Path(note_run.preview_path or "")
    if not artifact_path.is_file():
        raise VerificationFoundationError(f"Structured note artifact is missing: {artifact_path}")
    if not preview_path.is_file():
        raise VerificationFoundationError(f"Note preview artifact is missing: {preview_path}")
    artifact_sha = _sha256_file(artifact_path)
    preview_sha = _sha256_file(preview_path)
    if not note_run.artifact_sha256 or artifact_sha != note_run.artifact_sha256.lower():
        raise VerificationFoundationError("Structured note artifact SHA-256 mismatch")
    if not note_run.preview_sha256 or preview_sha != note_run.preview_sha256.lower():
        raise VerificationFoundationError("Note preview artifact SHA-256 mismatch")

    try:
        payload = json.loads(artifact_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise VerificationFoundationError("Structured note artifact is not valid UTF-8 JSON") from exc
    if not isinstance(payload, dict):
        raise VerificationFoundationError("Structured note artifact root must be an object")
    if payload.get("artifact_kind") != "STRUCTURED_NOTE_DRAFT":
        raise VerificationFoundationError("Stage 10 requires a STRUCTURED_NOTE_DRAFT artifact")
    if payload.get("publication_status") != "DRAFT_ONLY":
        raise VerificationFoundationError("Stage 10 foundation only accepts DRAFT_ONLY note artifacts")
    if payload.get("note_run_pk") != note_run.note_run_pk:
        raise VerificationFoundationError("Structured note artifact note_run_pk mismatch")
    if payload.get("canonical_pk") != note_run.canonical_pk:
        raise VerificationFoundationError("Structured note artifact canonical_pk mismatch")
    if payload.get("claim_run_pk") != note_run.claim_run_pk:
        raise VerificationFoundationError("Structured note artifact claim_run_pk mismatch")
    if payload.get("grouping_run_pk") != note_run.grouping_run_pk:
        raise VerificationFoundationError("Structured note artifact grouping_run_pk mismatch")

    claims = tuple(repository.list_atomic_claims(note_run.claim_run_pk))
    sections = tuple(repository.list_note_concept_sections(note_run.note_run_pk))
    units = tuple(repository.list_note_summary_units(note_run.note_run_pk))
    enrichments = tuple(repository.list_note_ai_enrichments(note_run.note_run_pk))
    if not claims or not sections or not units:
        raise VerificationFoundationError("Stage 10 requires a non-empty completed note draft")
    en_units = [unit for unit in units if unit.language == "EN"]
    ko_units = [unit for unit in units if unit.language == "KO"]
    if len(en_units) != len(ko_units):
        raise VerificationFoundationError("Completed note has mismatched EN/KO summary counts")

    source_languages = tuple(
        sorted({(claim.source_language or "unknown").strip().lower() or "unknown" for claim in claims})
    )
    source_payload = {
        "contract_version": VERIFICATION_CONTRACT_VERSION,
        "lecture_pk": note_run.lecture_pk,
        "canonical_pk": note_run.canonical_pk,
        "claim_run_pk": note_run.claim_run_pk,
        "grouping_run_pk": note_run.grouping_run_pk,
        "note_run_pk": note_run.note_run_pk,
        "canonical_sha256": note_run.canonical_sha256.lower(),
        "claim_snapshot_sha256": note_run.claim_snapshot_sha256.lower(),
        "grouping_artifact_sha256": note_run.grouping_artifact_sha256.lower(),
        "note_artifact_sha256": artifact_sha,
        "note_preview_sha256": preview_sha,
        "claim_count": len(claims),
        "section_count": len(sections),
        "summary_pair_count": len(en_units),
        "ai_enrichment_count": len(enrichments),
        "source_languages": list(source_languages),
    }
    return VerificationSourceSnapshot(
        lecture_pk=note_run.lecture_pk,
        canonical_pk=note_run.canonical_pk,
        claim_run_pk=note_run.claim_run_pk,
        grouping_run_pk=note_run.grouping_run_pk,
        note_run_pk=note_run.note_run_pk,
        canonical_sha256=note_run.canonical_sha256.lower(),
        claim_snapshot_sha256=note_run.claim_snapshot_sha256.lower(),
        grouping_artifact_sha256=note_run.grouping_artifact_sha256.lower(),
        note_artifact_sha256=artifact_sha,
        note_preview_sha256=preview_sha,
        source_hash=_json_hash(source_payload),
        claim_count=len(claims),
        section_count=len(sections),
        summary_pair_count=len(en_units),
        ai_enrichment_count=len(enrichments),
        source_languages=source_languages,
    )


def build_publication_gate_candidates(
    repository: LectureVaultRepository,
    *,
    verification_run_pk: str,
) -> tuple[GateCandidate, ...]:
    run = repository.get_verification_run(verification_run_pk)
    if run is None:
        raise VerificationFoundationError(f"Verification run not found: {verification_run_pk}")
    repository.validate_verification_run(verification_run_pk)

    results = tuple(repository.list_verification_results(verification_run_pk))
    sections = tuple(repository.list_note_concept_sections(run.note_run_pk))
    units = tuple(repository.list_note_summary_units(run.note_run_pk))
    links = tuple(repository.list_note_summary_unit_claims(run.note_run_pk))
    enrichments = tuple(repository.list_note_ai_enrichments(run.note_run_pk))

    results_by_pk = {r.result_pk: r for r in results}
    results_by_section: dict[str, list[VerificationResult]] = {s.section_pk: [] for s in sections}
    for result in results:
        if result.section_pk:
            results_by_section.setdefault(result.section_pk, []).append(result)

    pair_result: dict[tuple[str, str], VerificationResult] = {}
    unit_result: dict[str, VerificationResult] = {}
    claim_results: dict[str, list[VerificationResult]] = {}
    ai_result: dict[str, VerificationResult] = {}
    for result in results:
        if result.dimension == "TRANSLATION_ALIGNMENT" and result.target_type == "SUMMARY_PAIR":
            if "::" in result.target_pk:
                section_pk, pair_id = result.target_pk.split("::", 1)
                pair_result[(section_pk, pair_id)] = result
        elif result.dimension == "SUMMARY_GROUNDING" and result.target_type == "SUMMARY_UNIT":
            unit_result[result.target_pk] = result
        elif result.target_type == "ATOMIC_CLAIM":
            claim_results.setdefault(result.target_pk, []).append(result)
        elif result.dimension == "AI_ENRICHMENT_VERIFICATION" and result.target_type == "AI_ENRICHMENT":
            ai_result[result.target_pk] = result

    support_by_unit: dict[str, set[str]] = {}
    for link in links:
        support_by_unit.setdefault(link.summary_unit_pk, set()).add(link.claim_pk)

    candidates: list[GateCandidate] = []

    def blocks_publication(result: VerificationResult) -> bool:
        if result.verdict == "SUPPORTED":
            return False
        if result.dimension == "RESOURCE_CONSISTENCY" and result.verdict == "INSUFFICIENT_EVIDENCE":
            return False
        if result.dimension == "AI_ENRICHMENT_VERIFICATION":
            return False
        return True

    # AI enrichment failures degrade only the AI addition itself.
    for enrichment in enrichments:
        result = ai_result[enrichment.enrichment_pk]
        if result.verdict == "SUPPORTED":
            candidates.append(GateCandidate("AI_ENRICHMENT", enrichment.enrichment_pk, "READY", ()))
        else:
            candidates.append(
                GateCandidate(
                    "AI_ENRICHMENT",
                    enrichment.enrichment_pk,
                    "OMIT",
                    (result.result_pk,),
                    f"AI enrichment verification verdict: {result.verdict}",
                )
            )

    # Summary unit gate incorporates its grounding, pair alignment, supporting-claim grounding,
    # and any explicit resource-consistency result attached to those claims/unit.
    for unit in units:
        blockers: set[str] = set()
        if unit.language == "EN":
            result = unit_result.get(unit.summary_unit_pk)
            if result and result.verdict != "SUPPORTED":
                blockers.add(result.result_pk)
        pair = pair_result.get((unit.section_pk, unit.pair_id))
        if pair and pair.verdict != "SUPPORTED":
            blockers.add(pair.result_pk)
        for claim_pk in support_by_unit.get(unit.summary_unit_pk, set()):
            for result in claim_results.get(claim_pk, ()):  # claim grounding + optional resource consistency
                if blocks_publication(result):
                    blockers.add(result.result_pk)
        for result in results_by_section.get(unit.section_pk, ()):  # unit-targeted resource result
            if result.target_type == "SUMMARY_UNIT" and result.target_pk == unit.summary_unit_pk:
                if blocks_publication(result):
                    blockers.add(result.result_pk)
        candidates.append(
            GateCandidate(
                "SUMMARY_UNIT",
                unit.summary_unit_pk,
                "HOLD" if blockers else "READY",
                tuple(sorted(blockers)),
                "Verification blockers affect this bilingual summary unit" if blockers else None,
            )
        )

    section_status: dict[str, str] = {}
    for section in sections:
        blockers = {
            result.result_pk
            for result in results_by_section.get(section.section_pk, ())
            if blocks_publication(result)
        }
        # Include unit blockers in the section gate.
        section_unit_pks = {unit.summary_unit_pk for unit in units if unit.section_pk == section.section_pk}
        for candidate in candidates:
            if candidate.target_type == "SUMMARY_UNIT" and candidate.target_pk in section_unit_pks:
                blockers.update(candidate.blocker_result_pks)
        status = "HOLD" if blockers else "READY"
        section_status[section.section_pk] = status
        candidates.append(
            GateCandidate(
                "CONCEPT_SECTION",
                section.section_pk,
                status,
                tuple(sorted(blockers)),
                "One or more lecture-derived verification results block this section" if blockers else None,
            )
        )

    held_sections = sum(status == "HOLD" for status in section_status.values())
    if held_sections == 0:
        note_status = "READY"
    elif held_sections == len(section_status):
        note_status = "HOLD"
    else:
        note_status = "READY_WITH_HELD_SECTIONS"
    note_blockers = sorted(
        {
            blocker
            for candidate in candidates
            if candidate.target_type == "CONCEPT_SECTION" and candidate.gate_status == "HOLD"
            for blocker in candidate.blocker_result_pks
        }
    )
    candidates.append(
        GateCandidate(
            "NOTE",
            run.note_run_pk,
            note_status,
            tuple(note_blockers),
            (
                f"{held_sections} of {len(section_status)} concept sections are held"
                if held_sections
                else "All lecture-derived concept sections passed the publication gate"
            ),
        )
    )
    return tuple(candidates)


def _result_payload(result: VerificationResult, evidence: Iterable[Any]) -> dict[str, Any]:
    return {
        "result_pk": result.result_pk,
        "section_pk": result.section_pk,
        "target_type": result.target_type,
        "target_pk": result.target_pk,
        "dimension": result.dimension,
        "verdict": result.verdict,
        "severity": result.severity,
        "verification_basis": result.verification_basis,
        "rationale": result.rationale,
        "evidence": [
            {
                "evidence_pk": ev.evidence_pk,
                "evidence_role": ev.evidence_role,
                "source_type": ev.source_type,
                "claim_evidence_pk": ev.claim_evidence_pk,
                "claim_pk": ev.claim_pk,
                "summary_unit_pk": ev.summary_unit_pk,
                "enrichment_pk": ev.enrichment_pk,
                "resource_pk": ev.resource_pk,
                "version_pk": ev.version_pk,
                "block_pk": ev.block_pk,
                "source_sha256": ev.source_sha256,
                "locator_json": ev.locator_json,
            }
            for ev in evidence
        ],
    }


class VerificationFoundationMaterializer:
    def __init__(self, *, repository: LectureVaultRepository, output_root: str | Path):
        self.repository = repository
        self.output_root = Path(output_root)

    def _paths(self, lecture_id: str, verification_run_pk: str) -> tuple[Path, Path, Path]:
        root = self.output_root / lecture_id / verification_run_pk
        return (
            root / "verification_report.json",
            root / "verification_report.md",
            root / "publication_gate.json",
        )

    def _validate_completed_reuse(self, run: VerificationRun) -> VerificationMaterializationReport:
        lecture = self.repository.get_lecture_by_pk(run.lecture_pk)
        if lecture is None:
            raise VerificationFoundationError(f"Lecture not found: {run.lecture_pk}")
        report_path = Path(run.report_path or "")
        preview_path = Path(run.preview_path or "")
        gate_path = Path(run.gate_path or "")
        checks = (
            (report_path, run.report_sha256, "verification report"),
            (preview_path, run.preview_sha256, "verification preview"),
            (gate_path, run.gate_sha256, "publication gate artifact"),
        )
        for path, expected, label in checks:
            if not path.is_file() or not expected or _sha256_file(path) != expected.lower():
                raise VerificationFoundationError(f"Completed {label} is missing or has been modified")
        gates = self.repository.list_publication_gates(run.verification_run_pk)
        note_gate = next((g for g in gates if g.target_type == "NOTE"), None)
        if note_gate is None:
            raise VerificationFoundationError("Completed verification run has no NOTE publication gate")
        return VerificationMaterializationReport(
            verification_run_pk=run.verification_run_pk,
            lecture_id=lecture.lecture_id,
            note_run_pk=run.note_run_pk,
            result_count=len(self.repository.list_verification_results(run.verification_run_pk)),
            evidence_count=len(self.repository.list_verification_evidence(run.verification_run_pk)),
            gate_count=len(gates),
            held_section_count=sum(g.target_type == "CONCEPT_SECTION" and g.gate_status == "HOLD" for g in gates),
            omitted_ai_enrichment_count=sum(g.target_type == "AI_ENRICHMENT" and g.gate_status == "OMIT" for g in gates),
            note_gate_status=note_gate.gate_status,
            report_path=report_path,
            report_sha256=run.report_sha256,
            preview_path=preview_path,
            preview_sha256=run.preview_sha256,
            gate_path=gate_path,
            gate_sha256=run.gate_sha256,
            reused=True,
        )

    def materialize(
        self,
        verification_run_pk: str,
        *,
        run_metadata: dict[str, Any] | None = None,
    ) -> VerificationMaterializationReport:
        run = self.repository.get_verification_run(verification_run_pk)
        if run is None:
            raise VerificationFoundationError(f"Verification run not found: {verification_run_pk}")
        if run.status == "COMPLETED":
            return self._validate_completed_reuse(run)
        if run.status != "PREPARED":
            raise VerificationFoundationError(f"Cannot materialize verification run from {run.status}")

        snapshot = build_verification_source_snapshot(self.repository, note_run_pk=run.note_run_pk)
        pinned = {
            "lecture_pk": snapshot.lecture_pk,
            "canonical_pk": snapshot.canonical_pk,
            "claim_run_pk": snapshot.claim_run_pk,
            "grouping_run_pk": snapshot.grouping_run_pk,
            "note_run_pk": snapshot.note_run_pk,
            "canonical_sha256": snapshot.canonical_sha256,
            "claim_snapshot_sha256": snapshot.claim_snapshot_sha256,
            "grouping_artifact_sha256": snapshot.grouping_artifact_sha256,
            "note_artifact_sha256": snapshot.note_artifact_sha256,
            "note_preview_sha256": snapshot.note_preview_sha256,
        }
        for field, current in pinned.items():
            if getattr(run, field) != current:
                raise VerificationFoundationError(
                    f"Verification run pinned provenance changed for {field}"
                )
        self.repository.validate_verification_run(verification_run_pk)
        candidates = build_publication_gate_candidates(
            self.repository,
            verification_run_pk=verification_run_pk,
        )
        self.repository.replace_publication_gates(
            verification_run_pk=verification_run_pk,
            gates=candidates,
        )

        results = tuple(self.repository.list_verification_results(verification_run_pk))
        evidence = tuple(self.repository.list_verification_evidence(verification_run_pk))
        evidence_by_result: dict[str, list[Any]] = {}
        for item in evidence:
            evidence_by_result.setdefault(item.result_pk, []).append(item)
        sections = {s.section_pk: s for s in self.repository.list_note_concept_sections(run.note_run_pk)}
        gates = tuple(self.repository.list_publication_gates(verification_run_pk))
        blockers = tuple(self.repository.list_publication_gate_blockers(verification_run_pk))
        blocker_map: dict[str, list[str]] = {}
        for blocker in blockers:
            blocker_map.setdefault(blocker.gate_pk, []).append(blocker.result_pk)
        note_gate = next((g for g in gates if g.target_type == "NOTE"), None)
        if note_gate is None:
            raise VerificationFoundationError("NOTE publication gate was not generated")

        report_payload = {
            "schema_version": VERIFICATION_REPORT_SCHEMA,
            "artifact_kind": "INDEPENDENT_VERIFICATION_REPORT",
            "verification_run_pk": run.verification_run_pk,
            "note_run_pk": run.note_run_pk,
            "lecture_pk": run.lecture_pk,
            "contract_version": run.contract_version,
            "verifier_version": run.verifier_version,
            "input_hash": run.input_hash,
            "source": {
                "canonical_pk": run.canonical_pk,
                "claim_run_pk": run.claim_run_pk,
                "grouping_run_pk": run.grouping_run_pk,
                "note_artifact_sha256": run.note_artifact_sha256,
                "note_preview_sha256": run.note_preview_sha256,
                "source_languages": list(snapshot.source_languages),
            },
            "results": [
                _result_payload(result, evidence_by_result.get(result.result_pk, ()))
                for result in results
            ],
            "publication_gate_status": note_gate.gate_status,
        }
        if run_metadata:
            report_payload["run_metadata"] = run_metadata
        gate_payload = {
            "schema_version": PUBLICATION_GATE_SCHEMA,
            "artifact_kind": "PUBLICATION_GATE",
            "verification_run_pk": run.verification_run_pk,
            "note_run_pk": run.note_run_pk,
            "note_gate_status": note_gate.gate_status,
            "gates": [
                {
                    "gate_pk": gate.gate_pk,
                    "target_type": gate.target_type,
                    "target_pk": gate.target_pk,
                    "gate_status": gate.gate_status,
                    "reason": gate.reason,
                    "blocking_result_pks": sorted(blocker_map.get(gate.gate_pk, [])),
                }
                for gate in gates
            ],
        }

        lecture = self.repository.get_lecture_by_pk(run.lecture_pk)
        if lecture is None:
            raise VerificationFoundationError(f"Lecture not found: {run.lecture_pk}")
        report_path, preview_path, gate_path = self._paths(lecture.lecture_id, run.verification_run_pk)
        report_sha = _write_json(report_path, report_payload)
        gate_sha = _write_json(gate_path, gate_payload)

        lines = [
            "# Verification Report",
            "",
            f"- Verification run: `{run.verification_run_pk}`",
            f"- Note run: `{run.note_run_pk}`",
            f"- Publication gate: **{note_gate.gate_status}**",
            "",
        ]
        for section in sorted(sections.values(), key=lambda s: s.section_order):
            section_gate = next(
                g for g in gates if g.target_type == "CONCEPT_SECTION" and g.target_pk == section.section_pk
            )
            lines.extend([
                f"## {section.display_name_en} · {section.display_name_ko}",
                "",
                f"Publication: **{section_gate.gate_status}**",
                "",
            ])
            for result in results:
                if result.section_pk != section.section_pk:
                    continue
                lines.extend([
                    f"- `{result.dimension}` / **{result.verdict}** — {result.rationale}",
                ])
            lines.append("")
        preview_sha = _write_text(preview_path, "\n".join(lines).rstrip() + "\n")

        finalized = self.repository.finalize_verification_run(
            verification_run_pk=run.verification_run_pk,
            report_path=report_path,
            report_sha256=report_sha,
            preview_path=preview_path,
            preview_sha256=preview_sha,
            gate_path=gate_path,
            gate_sha256=gate_sha,
        )
        return VerificationMaterializationReport(
            verification_run_pk=finalized.verification_run_pk,
            lecture_id=lecture.lecture_id,
            note_run_pk=finalized.note_run_pk,
            result_count=len(results),
            evidence_count=len(evidence),
            gate_count=len(gates),
            held_section_count=sum(g.target_type == "CONCEPT_SECTION" and g.gate_status == "HOLD" for g in gates),
            omitted_ai_enrichment_count=sum(g.target_type == "AI_ENRICHMENT" and g.gate_status == "OMIT" for g in gates),
            note_gate_status=note_gate.gate_status,
            report_path=report_path,
            report_sha256=report_sha,
            preview_path=preview_path,
            preview_sha256=preview_sha,
            gate_path=gate_path,
            gate_sha256=gate_sha,
            reused=False,
        )
