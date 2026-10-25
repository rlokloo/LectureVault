from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
import hashlib
import json

from lecturevault.config import VerificationConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.notes.foundation import NoteDraftMaterializer
from lecturevault.verification.foundation import (
    VerificationFoundationMaterializer,
    build_verification_source_snapshot,
    summary_pair_target_pk,
)
from lecturevault.verification.semantic import (
    ConceptVerificationBackend,
    ConceptVerificationBackendResult,
    ConceptVerificationInput,
    IndependentSemanticVerificationProcessor,
    SEMANTIC_PROMPT_VERSION,
    SEMANTIC_VERIFIER_VERSION,
    build_concept_verification_inputs,
    validate_concept_verification_payload,
    _candidate_payload,
)

RESOLUTION_CONTRACT_VERSION = "stage103-verification-resolution-v1"
RESOLUTION_PLANNER_VERSION = "stage103-safe-resolution-planner-v1"
RESOLUTION_NOTE_CONTRACT_VERSION = "stage103-resolution-note-overlay-v1"
RESOLUTION_NOTE_GENERATOR_VERSION = "stage103-resolution-note-overlay-v1"
TARGETED_VERIFICATION_CONTRACT_VERSION = "stage103-targeted-reverification-v1"
RESOLUTION_ARTIFACT_SCHEMA = "stage103-resolution-plan-v1"

RESOLUTION_ACTIONS = (
    "REWRITE_SUMMARY_TO_EVIDENCE",
    "ADD_SUPPORTING_CLAIM",
    "REVISE_CLAIM_TO_EVIDENCE",
    "OMIT_AI_ENRICHMENT",
    "ACCEPT_RESOURCE_CONFLICT",
    "KEEP_HOLD",
)


class VerificationResolutionError(RuntimeError):
    pass


@dataclass(frozen=True)
class ResolutionPlanReport:
    resolution_run_pk: str
    source_verification_run_pk: str
    blocker_count: int
    proposal_count: int
    human_required_count: int
    auto_applied_count: int
    artifact_path: Path
    artifact_sha256: str
    reused: bool


@dataclass(frozen=True)
class TargetedReverificationReport:
    resolution_run_pk: str
    resolved_note_run_pk: str
    verification_run_pk: str
    concept_count: int
    reverified_concept_count: int
    reused_concept_count: int
    provider_call_count: int
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    verification_note_gate_status: str
    final_status: str
    effective_held_section_count: int
    warning_count: int
    artifact_path: Path
    artifact_sha256: str
    report_path: Path
    report_sha256: str


def _json_hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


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


def _plan_action(result) -> tuple[str, bool, str]:
    if result.dimension == "AI_ENRICHMENT_VERIFICATION":
        return (
            "OMIT_AI_ENRICHMENT",
            False,
            "AI-only verification failure can be safely omitted without changing lecture-derived content.",
        )
    if result.dimension == "CLAIM_GROUNDING":
        return (
            "REVISE_CLAIM_TO_EVIDENCE",
            True,
            "Atomic-claim wording exceeds or mismatches its grounded evidence and requires an explicit immutable correction.",
        )
    if result.dimension in {"SUMMARY_GROUNDING", "TRANSLATION_ALIGNMENT"}:
        return (
            "REWRITE_SUMMARY_TO_EVIDENCE",
            False,
            "Bilingual summary wording should be narrowed to the verified supporting evidence without changing source claims.",
        )
    if result.dimension == "RESOURCE_CONSISTENCY":
        return (
            "KEEP_HOLD",
            True,
            "A material PRIMARY-resource discrepancy requires an explicit human decision to keep the hold or accept the conflict as a warning.",
        )
    raise VerificationResolutionError(f"Unsupported blocking dimension: {result.dimension}")


class VerificationResolutionPlanner:
    def __init__(self, *, repository: LectureVaultRepository, output_root: str | Path):
        self.repository = repository
        self.output_root = Path(output_root)

    def plan(self, *, source_verification_run_pk: str) -> ResolutionPlanReport:
        source = self.repository.get_verification_run(source_verification_run_pk)
        if source is None or source.status != "COMPLETED":
            raise VerificationResolutionError("Stage 10.3 requires a COMPLETED source verification run")
        results = tuple(self.repository.list_verification_results(source_verification_run_pk))
        blocking = tuple(r for r in results if r.severity == "BLOCKING")
        payload = {
            "contract_version": RESOLUTION_CONTRACT_VERSION,
            "planner_version": RESOLUTION_PLANNER_VERSION,
            "source_verification_run_pk": source_verification_run_pk,
            "source_note_run_pk": source.note_run_pk,
            "blockers": [
                {
                    "result_pk": r.result_pk,
                    "section_pk": r.section_pk,
                    "target_type": r.target_type,
                    "target_pk": r.target_pk,
                    "dimension": r.dimension,
                    "verdict": r.verdict,
                    "rationale": r.rationale,
                }
                for r in blocking
            ],
        }
        input_hash = _json_hash(payload)
        run, reused = self.repository.create_verification_resolution_run(
            source_verification_run_pk=source_verification_run_pk,
            contract_version=RESOLUTION_CONTRACT_VERSION,
            planner_version=RESOLUTION_PLANNER_VERSION,
            input_hash=input_hash,
        )
        if not reused:
            for result in blocking:
                action, requires_human, rationale = _plan_action(result)
                resolution = self.repository.add_verification_resolution(
                    resolution_run_pk=run.resolution_run_pk,
                    result_pk=result.result_pk,
                    action=action,
                    requires_human=requires_human,
                    rationale=rationale,
                )
                if action == "OMIT_AI_ENRICHMENT":
                    self.repository.set_verification_resolution(
                        resolution_pk=resolution.resolution_pk,
                        approval_state="APPLIED",
                        omit_flag=True,
                    )
        resolutions = self.repository.list_verification_resolutions(run.resolution_run_pk)
        lecture = self.repository.get_lecture_by_pk(source.lecture_pk)
        if lecture is None:
            raise VerificationResolutionError("Lecture missing for verification run")
        artifact_path = self.output_root / lecture.lecture_id / run.resolution_run_pk / "resolution_plan.json"
        artifact_payload = {
            "schema_version": RESOLUTION_ARTIFACT_SCHEMA,
            "artifact_kind": "VERIFICATION_RESOLUTION_PLAN",
            "resolution_run_pk": run.resolution_run_pk,
            "source_verification_run_pk": source_verification_run_pk,
            "source_note_run_pk": source.note_run_pk,
            "input_hash": run.input_hash,
            "resolutions": [
                {
                    "resolution_pk": r.resolution_pk,
                    "result_pk": r.result_pk,
                    "section_pk": r.section_pk,
                    "action": r.action,
                    "approval_state": r.approval_state,
                    "requires_human": bool(r.requires_human),
                    "rationale": r.rationale,
                }
                for r in resolutions
            ],
        }
        sha = _write_json(artifact_path, artifact_payload)
        return ResolutionPlanReport(
            resolution_run_pk=run.resolution_run_pk,
            source_verification_run_pk=source_verification_run_pk,
            blocker_count=len(blocking),
            proposal_count=len(resolutions),
            human_required_count=sum(bool(r.requires_human) for r in resolutions),
            auto_applied_count=sum(r.approval_state == "APPLIED" for r in resolutions),
            artifact_path=artifact_path,
            artifact_sha256=sha,
            reused=reused,
        )


class ResolvedNoteBuilder:
    def __init__(self, *, repository: LectureVaultRepository, note_output_root: str | Path):
        self.repository = repository
        self.note_output_root = Path(note_output_root)

    def build(self, *, resolution_run_pk: str) -> tuple[str, dict[str, dict[str, str]]]:
        rr = self.repository.get_verification_resolution_run(resolution_run_pk)
        if rr is None:
            raise VerificationResolutionError(f"Resolution run not found: {resolution_run_pk}")
        resolutions = self.repository.list_verification_resolutions(resolution_run_pk)
        unresolved = [r for r in resolutions if r.approval_state not in {"APPLIED", "HUMAN_APPROVED", "REJECTED"}]
        if unresolved:
            raise VerificationResolutionError(
                f"Resolution run still has {len(unresolved)} unresolved proposals; approve/apply or reject them first"
            )
        source = self.repository.get_note_generation_run(rr.source_note_run_pk)
        if source is None or source.status != "COMPLETED":
            raise VerificationResolutionError("Source Stage 9 note is missing or incomplete")
        overrides = {o.resolution_pk: o for o in self.repository.list_verification_resolution_overrides(resolution_run_pk)}
        applied = [r for r in resolutions if r.approval_state in {"APPLIED", "HUMAN_APPROVED"}]
        identity_payload = {
            "resolution_run_pk": resolution_run_pk,
            "source_note_run_pk": source.note_run_pk,
            "applied": [
                {
                    "resolution_pk": r.resolution_pk,
                    "action": r.action,
                    "override": vars(overrides[r.resolution_pk]) if r.resolution_pk in overrides else None,
                }
                for r in applied
            ],
        }
        note_run, reused = self.repository.create_note_generation_run(
            lecture_pk=source.lecture_pk,
            canonical_pk=source.canonical_pk,
            claim_run_pk=source.claim_run_pk,
            grouping_run_pk=source.grouping_run_pk,
            canonical_sha256=source.canonical_sha256,
            claim_snapshot_sha256=source.claim_snapshot_sha256,
            grouping_artifact_sha256=source.grouping_artifact_sha256,
            contract_version=RESOLUTION_NOTE_CONTRACT_VERSION,
            generator_version=RESOLUTION_NOTE_GENERATOR_VERSION,
            input_hash=_json_hash(identity_payload),
            provider=None,
            model=None,
            reasoning_effort=None,
            prompt_version=None,
        )
        if reused and note_run.status == "COMPLETED":
            # Mapping is reconstructed deterministically below from semantic identity.
            return note_run.note_run_pk, self._mapping(source.note_run_pk, note_run.note_run_pk)
        if note_run.status != "PREPARED":
            raise VerificationResolutionError(f"Resolved note run cannot be built from {note_run.status}")

        src_sections = self.repository.list_note_concept_sections(source.note_run_pk)
        src_units = self.repository.list_note_summary_units(source.note_run_pk)
        src_links = self.repository.list_note_summary_unit_claims(source.note_run_pk)
        src_coverage = self.repository.list_note_claim_coverage(source.note_run_pk)
        src_enrich = self.repository.list_note_ai_enrichments(source.note_run_pk)
        source_results = {r.result_pk: r for r in self.repository.list_verification_results(rr.source_verification_run_pk)}

        # Collect effective overrides keyed by original Stage 9 target.
        summary_text: dict[str, tuple[str | None, str | None]] = {}
        add_support: dict[str, set[str]] = {}
        omitted_ai: set[str] = set()
        for resolution in applied:
            ov = overrides.get(resolution.resolution_pk)
            if resolution.action in {"REWRITE_SUMMARY_TO_EVIDENCE", "ADD_SUPPORTING_CLAIM", "REVISE_CLAIM_TO_EVIDENCE"} and ov is None:
                raise VerificationResolutionError(f"Applied {resolution.action} requires an explicit override: {resolution.resolution_pk}")
            if ov is None:
                continue
            if resolution.action == "REWRITE_SUMMARY_TO_EVIDENCE":
                summary_text[ov.original_target_pk] = (ov.replacement_text, ov.replacement_text_ko)
            elif resolution.action == "ADD_SUPPORTING_CLAIM":
                values = json.loads(ov.replacement_supporting_claims_json or "[]")
                if not values:
                    raise VerificationResolutionError("ADD_SUPPORTING_CLAIM requires at least one claim PK")
                add_support.setdefault(ov.original_target_pk, set()).update(values)
            elif resolution.action == "OMIT_AI_ENRICHMENT":
                omitted_ai.add(ov.original_target_pk)

        section_map: dict[str, str] = {}
        for section in src_sections:
            new = self.repository.create_note_concept_section(
                note_run_pk=note_run.note_run_pk,
                concept_pk=section.concept_pk,
                display_name_ko=section.display_name_ko,
                section_order=section.section_order,
            )
            section_map[section.section_pk] = new.section_pk

        units_by_pair: dict[tuple[str, str], dict[str, Any]] = {}
        for unit in src_units:
            units_by_pair.setdefault((unit.section_pk, unit.pair_id), {})[unit.language] = unit
        link_by_unit: dict[str, set[str]] = {}
        for link in src_links:
            link_by_unit.setdefault(link.summary_unit_pk, set()).add(link.claim_pk)

        unit_map: dict[str, str] = {}
        mapped_claims: set[str] = set()
        for (old_section_pk, pair_id), pair in sorted(units_by_pair.items(), key=lambda x: (x[0][0], x[1]["EN"].position)):
            en, ko = pair["EN"], pair["KO"]
            en_text, ko_text = en.text, ko.text
            pair_target = summary_pair_target_pk(old_section_pk, pair_id)
            if en.summary_unit_pk in summary_text:
                a, b = summary_text[en.summary_unit_pk]
                en_text = a or en_text; ko_text = b or ko_text
            if pair_target in summary_text:
                a, b = summary_text[pair_target]
                en_text = a or en_text; ko_text = b or ko_text
            support = set(link_by_unit.get(en.summary_unit_pk, set()))
            support.update(add_support.get(en.summary_unit_pk, set()))
            support.update(add_support.get(pair_target, set()))
            if not support:
                raise VerificationResolutionError(f"Resolved summary pair has no support: {pair_id}")
            new_units = {}
            for old, text in ((en, en_text), (ko, ko_text)):
                nu = self.repository.add_note_summary_unit(
                    note_run_pk=note_run.note_run_pk,
                    section_pk=section_map[old_section_pk],
                    pair_id=pair_id,
                    language=old.language,
                    unit_type=old.unit_type,
                    position=old.position,
                    text=text,
                )
                unit_map[old.summary_unit_pk] = nu.summary_unit_pk
                new_units[old.language] = nu
            for claim_pk in sorted(support):
                for lang in ("EN", "KO"):
                    self.repository.add_note_summary_unit_claim(
                        note_run_pk=note_run.note_run_pk,
                        summary_unit_pk=new_units[lang].summary_unit_pk,
                        claim_pk=claim_pk,
                    )
                mapped_claims.add(claim_pk)

        # Preserve all source claims exactly once in coverage, promoting any newly linked claim to USED_IN_SUMMARY.
        coverage_by_claim = {c.claim_pk: c for c in src_coverage}
        for claim_pk, cov in coverage_by_claim.items():
            self.repository.add_note_claim_coverage(
                note_run_pk=note_run.note_run_pk,
                section_pk=section_map[cov.section_pk],
                claim_pk=claim_pk,
                coverage_status="USED_IN_SUMMARY" if claim_pk in mapped_claims else cov.coverage_status,
                reason=cov.reason,
            )

        # Keep Stage 9 AI rows immutable in the resolved note; omission is expressed by resolution metadata/gate.
        enrichment_map: dict[str, str] = {}
        for item in src_enrich:
            ne = self.repository.add_note_ai_enrichment(
                note_run_pk=note_run.note_run_pk,
                section_pk=section_map[item.section_pk],
                position=item.position,
                text=item.text,
                basis_type=item.basis_type,
            )
            enrichment_map[item.enrichment_pk] = ne.enrichment_pk

        materialized = NoteDraftMaterializer(
            repository=self.repository,
            output_root=self.note_output_root,
        ).materialize(note_run.note_run_pk)
        self.repository.set_verification_resolution_candidate(
            resolution_run_pk=resolution_run_pk,
            resolved_note_run_pk=materialized.note_run_pk,
        )
        return materialized.note_run_pk, {
            "section": section_map,
            "unit": unit_map,
            "enrichment": enrichment_map,
        }

    def _mapping(self, source_note_run_pk: str, resolved_note_run_pk: str) -> dict[str, dict[str, str]]:
        old_sections = {s.concept_id: s for s in self.repository.list_note_concept_sections(source_note_run_pk)}
        new_sections = {s.concept_id: s for s in self.repository.list_note_concept_sections(resolved_note_run_pk)}
        section_map = {old.section_pk: new_sections[cid].section_pk for cid, old in old_sections.items()}
        old_units = self.repository.list_note_summary_units(source_note_run_pk)
        new_units = self.repository.list_note_summary_units(resolved_note_run_pk)
        new_unit_key = {}
        new_section_by_pk = {s.section_pk: s.concept_id for s in new_sections.values()}
        for u in new_units:
            new_unit_key[(new_section_by_pk[u.section_pk], u.pair_id, u.language)] = u.summary_unit_pk
        old_section_by_pk = {s.section_pk: s.concept_id for s in old_sections.values()}
        unit_map = {u.summary_unit_pk: new_unit_key[(old_section_by_pk[u.section_pk], u.pair_id, u.language)] for u in old_units}
        old_e = self.repository.list_note_ai_enrichments(source_note_run_pk)
        new_e = self.repository.list_note_ai_enrichments(resolved_note_run_pk)
        new_e_key = {(new_section_by_pk[e.section_pk], e.position): e.enrichment_pk for e in new_e}
        enrichment_map = {e.enrichment_pk: new_e_key[(old_section_by_pk[e.section_pk], e.position)] for e in old_e}
        return {"section": section_map, "unit": unit_map, "enrichment": enrichment_map}


class TargetedResolutionReverifier:
    def __init__(
        self, *, repository: LectureVaultRepository, config: VerificationConfig,
        backend: ConceptVerificationBackend, verification_output_root: str | Path,
        note_output_root: str | Path, resolution_output_root: str | Path,
    ):
        self.repository = repository
        self.config = config
        self.backend = backend
        self.verification_output_root = Path(verification_output_root)
        self.note_output_root = Path(note_output_root)
        self.resolution_output_root = Path(resolution_output_root)

    @staticmethod
    def _sum_optional(values):
        vals = [v for v in values if v is not None]
        return sum(vals) if vals else None

    def _apply_claim_overrides(self, concepts: tuple[ConceptVerificationInput, ...], rr_pk: str) -> tuple[ConceptVerificationInput, ...]:
        rr = self.repository.get_verification_resolution_run(rr_pk)
        if rr is None:
            raise VerificationResolutionError(
                f"Resolution run not found: {rr_pk}"
            )

        ancestors = self.repository.list_completed_resolution_ancestors(
            source_note_run_pk=rr.source_note_run_pk
        )
        lineage = [r.resolution_run_pk for r in ancestors] + [rr_pk]

        replacement_by_claim: dict[str, str] = {}

        for lineage_pk in lineage:
            resolutions = {
                r.resolution_pk: r
                for r in self.repository.list_verification_resolutions(lineage_pk)
                if r.approval_state in {"APPLIED", "HUMAN_APPROVED"}
                and r.action == "REVISE_CLAIM_TO_EVIDENCE"
            }

            for ov in self.repository.list_verification_resolution_overrides(
                lineage_pk
            ):
                resolution = resolutions.get(ov.resolution_pk)
                if resolution and ov.replacement_text:
                    replacement_by_claim[ov.original_target_pk] = (
                        ov.replacement_text
                    )
        output = []
        for concept in concepts:
            claims = tuple(
                replace(c, claim_text=replacement_by_claim.get(c.claim_pk, c.claim_text))
                for c in concept.claims
            )
            if claims == concept.claims:
                output.append(concept)
            else:
                payload = concept.prompt_payload()
                payload["claims"] = [c.prompt_payload() for c in claims]
                output.append(replace(concept, claims=claims, snapshot_sha256=_json_hash(payload)))
        return tuple(output)

    def _changed_concept_ids(self, rr_pk: str, source_note_run_pk: str) -> set[str]:
        sections = {s.section_pk: s.concept_id for s in self.repository.list_note_concept_sections(source_note_run_pk)}
        changed = set()
        for r in self.repository.list_verification_resolutions(rr_pk):
            if r.approval_state not in {"APPLIED", "HUMAN_APPROVED"}:
                continue
            if r.action in {"REWRITE_SUMMARY_TO_EVIDENCE", "ADD_SUPPORTING_CLAIM", "REVISE_CLAIM_TO_EVIDENCE"}:
                changed.add(sections[r.section_pk])
        return changed

    def _copy_result(self, *, src_result, new_run_pk: str, mapping: dict[str, dict[str, str]]) -> None:
        target_pk = src_result.target_pk
        if src_result.target_type == "SUMMARY_UNIT":
            target_pk = mapping["unit"][target_pk]
        elif src_result.target_type == "SUMMARY_PAIR":
            old_section, pair = target_pk.split("::", 1)
            target_pk = summary_pair_target_pk(mapping["section"][old_section], pair)
        elif src_result.target_type == "AI_ENRICHMENT":
            target_pk = mapping["enrichment"][target_pk]
        elif src_result.target_type == "CONCEPT_SECTION":
            target_pk = mapping["section"][target_pk]
        new = self.repository.add_verification_result(
            verification_run_pk=new_run_pk,
            target_type=src_result.target_type,
            target_pk=target_pk,
            dimension=src_result.dimension,
            verdict=src_result.verdict,
            rationale=f"[reused:{src_result.result_pk}] {src_result.rationale}",
            verification_basis=src_result.verification_basis,
        )
        for ev in self.repository.list_verification_evidence(src_result.verification_run_pk):
            if ev.result_pk != src_result.result_pk:
                continue
            kwargs = dict(
                verification_run_pk=new_run_pk,
                result_pk=new.result_pk,
                evidence_role=ev.evidence_role,
                source_type=ev.source_type,
                claim_evidence_pk=ev.claim_evidence_pk,
                claim_pk=ev.claim_pk,
                summary_unit_pk=mapping["unit"].get(ev.summary_unit_pk, ev.summary_unit_pk) if ev.summary_unit_pk else None,
                enrichment_pk=mapping["enrichment"].get(ev.enrichment_pk, ev.enrichment_pk) if ev.enrichment_pk else None,
                resource_pk=ev.resource_pk,
                version_pk=ev.version_pk,
                block_pk=ev.block_pk,
                source_sha256=ev.source_sha256,
                locator_json=ev.locator_json,
            )
            self.repository.add_verification_evidence(**kwargs)

    def _persist_candidate(self, *, run_pk: str, concept: ConceptVerificationInput, backend_result: ConceptVerificationBackendResult) -> None:
        candidate = validate_concept_verification_payload(
            _candidate_payload(backend_result.candidate), concept=concept, max_rationale_chars=self.config.max_rationale_chars,
        )
        claims_by_id = {x.claim_id: x for x in concept.claims}
        pairs_by_id = {x.pair_id: x for x in concept.summary_pairs}
        ai_by_alias = {x.alias: x for x in concept.ai_enrichments}
        resources = {x.alias: x for x in concept.resource_blocks}
        for d in candidate.claim_verifications:
            t = claims_by_id[d.target_id]
            r = self.repository.add_verification_result(verification_run_pk=run_pk, target_type="ATOMIC_CLAIM", target_pk=t.claim_pk, dimension="CLAIM_GROUNDING", verdict=d.verdict, rationale=d.rationale, verification_basis="CANONICAL_TRANSCRIPT")
            for ev in t.evidence:
                self.repository.add_verification_evidence(verification_run_pk=run_pk, result_pk=r.result_pk, evidence_role="SUPPORTING" if d.verdict == "SUPPORTED" else "CONFLICTING", source_type="CANONICAL_TRANSCRIPT", claim_evidence_pk=ev.evidence_pk)
        for d in candidate.summary_verifications:
            p = pairs_by_id[d.target_id]
            r = self.repository.add_verification_result(verification_run_pk=run_pk, target_type="SUMMARY_UNIT", target_pk=p.en_unit_pk, dimension="SUMMARY_GROUNDING", verdict=d.verdict, rationale=d.rationale, verification_basis="ATOMIC_CLAIMS")
            for claim_pk in p.supporting_claim_pks:
                self.repository.add_verification_evidence(verification_run_pk=run_pk, result_pk=r.result_pk, evidence_role="SUPPORTING" if d.verdict == "SUPPORTED" else "CONFLICTING", source_type="ATOMIC_CLAIM", claim_pk=claim_pk)
        for d in candidate.translation_verifications:
            p = pairs_by_id[d.target_id]
            r = self.repository.add_verification_result(verification_run_pk=run_pk, target_type="SUMMARY_PAIR", target_pk=summary_pair_target_pk(concept.section_pk, p.pair_id), dimension="TRANSLATION_ALIGNMENT", verdict=d.verdict, rationale=d.rationale, verification_basis="BILINGUAL_ALIGNMENT")
            for unit_pk in (p.en_unit_pk, p.ko_unit_pk):
                self.repository.add_verification_evidence(verification_run_pk=run_pk, result_pk=r.result_pk, evidence_role="SUPPORTING" if d.verdict == "SUPPORTED" else "CONFLICTING", source_type="NOTE_SUMMARY_UNIT", summary_unit_pk=unit_pk)
        for d in candidate.ai_enrichment_verifications:
            t = ai_by_alias[d.target_id]
            r = self.repository.add_verification_result(verification_run_pk=run_pk, target_type="AI_ENRICHMENT", target_pk=t.enrichment_pk, dimension="AI_ENRICHMENT_VERIFICATION", verdict=d.verdict, rationale=d.rationale, verification_basis="INDEPENDENT_MODEL_CHECK")
            self.repository.add_verification_evidence(verification_run_pk=run_pk, result_pk=r.result_pk, evidence_role="SUPPORTING" if d.verdict == "SUPPORTED" else "CONFLICTING", source_type="AI_ENRICHMENT", enrichment_pk=t.enrichment_pk)
        if candidate.resource_consistency is not None:
            d = candidate.resource_consistency
            r = self.repository.add_verification_result(verification_run_pk=run_pk, target_type="CONCEPT_SECTION", target_pk=concept.section_pk, dimension="RESOURCE_CONSISTENCY", verdict=d.verdict, rationale=d.rationale, verification_basis="PRIMARY_RESOURCE")
            for claim in concept.claims:
                self.repository.add_verification_evidence(verification_run_pk=run_pk, result_pk=r.result_pk, evidence_role="CONTEXT", source_type="ATOMIC_CLAIM", claim_pk=claim.claim_pk)
            role = "SUPPORTING" if d.verdict == "SUPPORTED" else "CONTEXT" if d.verdict == "INSUFFICIENT_EVIDENCE" else "CONFLICTING"
            for alias in d.resource_block_ids:
                b = resources[alias]
                self.repository.add_verification_evidence(verification_run_pk=run_pk, result_pk=r.result_pk, evidence_role=role, source_type="PRIMARY_RESOURCE_BLOCK", resource_pk=b.resource_pk, version_pk=b.version_pk, block_pk=b.block_pk, source_sha256=b.source_sha256, locator_json=b.locator_json)

    def run(self, *, lecture_id: str, resolution_run_pk: str) -> TargetedReverificationReport:
        rr = self.repository.get_verification_resolution_run(resolution_run_pk)
        if rr is None:
            raise VerificationResolutionError(f"Resolution run not found: {resolution_run_pk}")
        resolutions = self.repository.list_verification_resolutions(resolution_run_pk)
        unresolved = [r for r in resolutions if r.approval_state not in {"APPLIED", "HUMAN_APPROVED", "REJECTED"}]
        if unresolved:
            raise VerificationResolutionError(f"{len(unresolved)} resolution proposals remain unresolved")
        builder = ResolvedNoteBuilder(repository=self.repository, note_output_root=self.note_output_root)
        resolved_note_run_pk, mapping = builder.build(resolution_run_pk=resolution_run_pk)
        rr = self.repository.get_verification_resolution_run(resolution_run_pk)
        assert rr is not None
        source_v = self.repository.get_verification_run(rr.source_verification_run_pk)
        if source_v is None:
            raise VerificationResolutionError("Source verification disappeared")
        source_snapshot = build_verification_source_snapshot(self.repository, note_run_pk=resolved_note_run_pk)
        concepts = build_concept_verification_inputs(
            self.repository, note_run_pk=resolved_note_run_pk,
            primary_context_blocks=self.config.primary_context_blocks,
            primary_context_excerpt_chars=self.config.primary_context_excerpt_chars,
            claim_context_chars=self.config.claim_context_chars,
        )
        concepts = self._apply_claim_overrides(concepts, resolution_run_pk)
        changed_ids = self._changed_concept_ids(resolution_run_pk, rr.source_note_run_pk)
        input_hash = _json_hash({
            "contract": TARGETED_VERIFICATION_CONTRACT_VERSION,
            "resolution_run_pk": resolution_run_pk,
            "resolved_note_run_pk": resolved_note_run_pk,
            "source_verification_run_pk": rr.source_verification_run_pk,
            "changed_concept_ids": sorted(changed_ids),
            "concept_snapshots": [c.snapshot_sha256 for c in concepts],
        })
        run, reused = self.repository.create_verification_run(
            lecture_pk=source_snapshot.lecture_pk,
            canonical_pk=source_snapshot.canonical_pk,
            claim_run_pk=source_snapshot.claim_run_pk,
            grouping_run_pk=source_snapshot.grouping_run_pk,
            note_run_pk=resolved_note_run_pk,
            canonical_sha256=source_snapshot.canonical_sha256,
            claim_snapshot_sha256=source_snapshot.claim_snapshot_sha256,
            grouping_artifact_sha256=source_snapshot.grouping_artifact_sha256,
            note_artifact_sha256=source_snapshot.note_artifact_sha256,
            note_preview_sha256=source_snapshot.note_preview_sha256,
            contract_version=TARGETED_VERIFICATION_CONTRACT_VERSION,
            verifier_version=SEMANTIC_VERIFIER_VERSION,
            input_hash=input_hash,
            provider=self.config.provider,
            model=self.config.model,
            reasoning_effort=self.config.reasoning_effort,
            prompt_version=SEMANTIC_PROMPT_VERSION,
        )
        if reused and run.status == "COMPLETED":
            mat = VerificationFoundationMaterializer(repository=self.repository, output_root=self.verification_output_root).materialize(run.verification_run_pk)
            return self._finalize_resolution(rr, run.verification_run_pk, resolved_note_run_pk, len(concepts), len(changed_ids), 0, 0, 0, 0.0, mat)
        if run.status != "PREPARED":
            raise VerificationResolutionError(f"Targeted verification run has status={run.status}")

        source_sections = {s.concept_id: s.section_pk for s in self.repository.list_note_concept_sections(rr.source_note_run_pk)}
        source_results = self.repository.list_verification_results(rr.source_verification_run_pk)
        source_result_by_concept: dict[str, list[Any]] = {}
        source_section_to_concept = {pk: cid for cid, pk in source_sections.items()}
        for result in source_results:
            if result.section_pk:
                source_result_by_concept.setdefault(source_section_to_concept[result.section_pk], []).append(result)

        backend_results = []
        for concept in concepts:
            if concept.concept_id in changed_ids:
                br = self.backend.verify(lecture_id=lecture_id, concept=concept)
                self._persist_candidate(run_pk=run.verification_run_pk, concept=concept, backend_result=br)
                backend_results.append(br)
            else:
                for src_result in source_result_by_concept.get(concept.concept_id, []):
                    self._copy_result(src_result=src_result, new_run_pk=run.verification_run_pk, mapping=mapping)

        self.repository.validate_verification_run(run.verification_run_pk)
        meta = {
            "targeted_reverification": {
                "resolution_run_pk": resolution_run_pk,
                "source_verification_run_pk": rr.source_verification_run_pk,
                "reverified_concept_ids": sorted(changed_ids),
                "reused_concept_count": len(concepts) - len(changed_ids),
                "provider_call_count": sum(x.provider_call_count for x in backend_results),
                "input_tokens": self._sum_optional([x.input_tokens for x in backend_results]),
                "output_tokens": self._sum_optional([x.output_tokens for x in backend_results]),
                "estimated_cost_usd": sum(x.estimated_cost_usd or 0 for x in backend_results),
            }
        }
        mat = VerificationFoundationMaterializer(repository=self.repository, output_root=self.verification_output_root).materialize(run.verification_run_pk, run_metadata=meta)
        return self._finalize_resolution(
            rr, run.verification_run_pk, resolved_note_run_pk, len(concepts), len(changed_ids),
            sum(x.provider_call_count for x in backend_results),
            self._sum_optional([x.input_tokens for x in backend_results]),
            self._sum_optional([x.output_tokens for x in backend_results]),
            sum(x.estimated_cost_usd or 0 for x in backend_results), mat,
        )

    def _finalize_resolution(self, rr, verification_run_pk, resolved_note_run_pk, concept_count, changed_count, provider_calls, input_tokens, output_tokens, cost, mat):
        resolutions = [r for r in self.repository.list_verification_resolutions(rr.resolution_run_pk) if r.approval_state in {"APPLIED", "HUMAN_APPROVED"}]
        accepted_source_sections = {r.section_pk for r in resolutions if r.action == "ACCEPT_RESOURCE_CONFLICT"}
        keep_hold_source_sections = {r.section_pk for r in resolutions if r.action == "KEEP_HOLD"}
        old_to_new = ResolvedNoteBuilder(repository=self.repository, note_output_root=self.note_output_root)._mapping(rr.source_note_run_pk, resolved_note_run_pk)["section"]
        accepted_new = {old_to_new[x] for x in accepted_source_sections}
        keep_new = {old_to_new[x] for x in keep_hold_source_sections}
        results = self.repository.list_verification_results(verification_run_pk)
        sections = {s.section_pk for s in self.repository.list_note_concept_sections(resolved_note_run_pk)}
        effective_held: set[str] = set()
        accepted_warning_sections: set[str] = set()
        for section_pk in sections:
            blockers = []
            for result in results:
                if result.section_pk != section_pk:
                    continue
                if result.dimension == "AI_ENRICHMENT_VERIFICATION":
                    continue
                if result.verdict == "SUPPORTED":
                    continue
                if result.dimension == "RESOURCE_CONSISTENCY" and result.verdict == "INSUFFICIENT_EVIDENCE":
                    continue
                if section_pk in accepted_new and result.dimension == "RESOURCE_CONSISTENCY":
                    accepted_warning_sections.add(section_pk)
                    continue
                blockers.append(result)
            if blockers:
                effective_held.add(section_pk)
        effective_held |= keep_new
        warning_count = len(accepted_warning_sections)
        if not effective_held:
            final_status = "READY_WITH_WARNINGS" if warning_count else "READY"
        elif len(effective_held) == concept_count:
            final_status = "HOLD"
        else:
            final_status = "READY_WITH_HELD_SECTIONS"
        lecture = self.repository.get_lecture_by_pk(rr.lecture_pk)
        assert lecture is not None
        root = self.resolution_output_root / lecture.lecture_id / rr.resolution_run_pk
        artifact_path = root / "resolved_note_candidate.json"
        report_path = root / "resolution_report.md"
        payload = {
            "schema_version": RESOLUTION_ARTIFACT_SCHEMA,
            "artifact_kind": "RESOLVED_NOTE_CANDIDATE",
            "resolution_run_pk": rr.resolution_run_pk,
            "source_verification_run_pk": rr.source_verification_run_pk,
            "resolved_note_run_pk": resolved_note_run_pk,
            "targeted_verification_run_pk": verification_run_pk,
            "verification_note_gate_status": mat.note_gate_status,
            "final_status": final_status,
            "effective_held_section_pks": sorted(effective_held),
            "accepted_warning_section_pks": sorted(accepted_warning_sections),
            "resolutions": [
                {"resolution_pk": r.resolution_pk, "result_pk": r.result_pk, "action": r.action, "state": r.approval_state}
                for r in resolutions
            ],
        }
        artifact_sha = _write_json(artifact_path, payload)
        lines = [
            "# Verification Resolution Report", "",
            f"- Resolution run: `{rr.resolution_run_pk}`",
            f"- Resolved note run: `{resolved_note_run_pk}`",
            f"- Targeted verification run: `{verification_run_pk}`",
            f"- Verification gate: **{mat.note_gate_status}**",
            f"- Final resolution status: **{final_status}**",
            f"- Effective held sections: {len(effective_held)}",
            f"- Accepted conflict warnings: {warning_count}", "",
        ]
        report_sha = _write_text(report_path, "\n".join(lines))
        self.repository.finalize_verification_resolution_run(
            resolution_run_pk=rr.resolution_run_pk,
            final_status=final_status,
            artifact_path=artifact_path,
            artifact_sha256=artifact_sha,
            report_path=report_path,
            report_sha256=report_sha,
            targeted_verification_run_pk=verification_run_pk,
        )
        return TargetedReverificationReport(
            resolution_run_pk=rr.resolution_run_pk,
            resolved_note_run_pk=resolved_note_run_pk,
            verification_run_pk=verification_run_pk,
            concept_count=concept_count,
            reverified_concept_count=changed_count,
            reused_concept_count=concept_count - changed_count,
            provider_call_count=provider_calls,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd=cost,
            verification_note_gate_status=mat.note_gate_status,
            final_status=final_status,
            effective_held_section_count=len(effective_held),
            warning_count=warning_count,
            artifact_path=artifact_path,
            artifact_sha256=artifact_sha,
            report_path=report_path,
            report_sha256=report_sha,
        )
