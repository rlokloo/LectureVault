from __future__ import annotations

from pathlib import Path
import json

from lecturevault.config import AppConfig, CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.pipeline.factory import create_default_pipeline_executor
from lecturevault.pipeline.orchestrator import PipelineOrchestrator
from lecturevault.publication.obsidian import ObsidianPublisher, ObsidianPublicationError
from lecturevault.publication.concepts import (
    ConceptGraphPublisher,
    CONCEPT_LINKED_CONTRACT_VERSION,
    CONCEPT_LINKED_RENDERER_VERSION,
)
from lecturevault.review_console.models import (
    AmbiguityReviewItem,
    LectureAudioSource,
    LectureListItem,
    PipelineActionResult,
    PipelineSnapshot,
    SupportingClaimChoice,
    VerificationAudioSpan,
    VerificationEvidenceItem,
    VerificationReviewItem,
    VerificationReviewSnapshot,
    PublicationPreviewSnapshot,
)
from lecturevault.transcript.review import TranscriptReviewService


class ReviewConsoleService:
    """Read/action façade for the Stage 12.2 Review Console.

    Merely loading the console is side-effect free. Mutations are restricted to
    explicit review decisions and explicit pipeline start/resume actions.
    """

    def __init__(
        self,
        *,
        app_config: AppConfig,
        course_configs: tuple[CourseConfig, ...],
        repository: LectureVaultRepository,
        vault_path: Path | None = None,
        lecture_notes_dir: str | None = None,
        concepts_dir: str | None = None,
    ) -> None:
        self.app_config = app_config
        self.course_configs = course_configs
        self.repository = repository
        self.vault_path = vault_path if vault_path is not None else app_config.obsidian.vault_path
        self.lecture_notes_dir = lecture_notes_dir or app_config.obsidian.lecture_notes_dir
        self.concepts_dir = concepts_dir or f"{self.lecture_notes_dir}/Concepts"

    def list_lectures(self) -> tuple[LectureListItem, ...]:
        result: list[LectureListItem] = []
        for lecture in self.repository.list_lectures(newest_first=True):
            course = self.repository.get_course_by_pk(lecture.course_pk)
            recording = self.repository.get_recording_for_lecture(lecture.lecture_pk)
            result.append(
                LectureListItem(
                    lecture_id=lecture.lecture_id,
                    lecture_pk=lecture.lecture_pk,
                    course_code=course.course_code if course else "?",
                    term=course.term if course else "?",
                    lecture_date=lecture.lecture_date.isoformat(),
                    lecture_sequence=int(lecture.lecture_sequence),
                    status=getattr(lecture.status, "value", str(lecture.status)),
                    has_recording=recording is not None,
                )
            )
        return tuple(result)


    def lecture_audio_source(self, lecture_id: str) -> LectureAudioSource | None:
        lecture = self._lecture(lecture_id)
        recording = self.repository.get_recording_for_lecture(lecture.lecture_pk)
        if recording is None or not recording.master_audio_path:
            return None
        return LectureAudioSource(
            audio_path=str(recording.master_audio_path),
            duration_sec=float(recording.duration_sec),
        )

    def pipeline_runs(self, lecture_id: str) -> tuple[PipelineSnapshot, ...]:
        lecture = self._lecture(lecture_id)
        runs = self.repository.list_pipeline_runs(lecture_pk=lecture.lecture_pk)
        return tuple(
            PipelineSnapshot(
                run=run,
                steps=tuple(self.repository.list_pipeline_step_runs(run.pipeline_run_pk)),
            )
            for run in reversed(runs)
        )

    def pipeline_snapshot(self, lecture_id: str, pipeline_run_pk: str | None = None) -> PipelineSnapshot | None:
        snapshots = self.pipeline_runs(lecture_id)
        if pipeline_run_pk is None:
            return snapshots[0] if snapshots else None
        for item in snapshots:
            if item.run.pipeline_run_pk == pipeline_run_pk:
                return item
        raise KeyError(f"Pipeline run not found for lecture {lecture_id}: {pipeline_run_pk}")

    def ambiguity_queue(self, lecture_id: str) -> tuple[AmbiguityReviewItem, ...]:
        lecture = self._lecture(lecture_id)
        recording = self.repository.get_recording_for_lecture(lecture.lecture_pk)
        audio_path = recording.master_audio_path if recording is not None else None
        segments = {
            item.segment_pk: item
            for item in self.repository.list_transcript_segments(
                lecture_pk=lecture.lecture_pk,
                transcript_level="RAW",
            )
        }
        service = self._transcript_review_service()
        result: list[AmbiguityReviewItem] = []
        for item in service.list_queue(lecture_id=lecture_id):
            segment = segments.get(item.segment_pk)
            if segment is None:
                continue
            result.append(
                AmbiguityReviewItem(
                    ambiguity_pk=item.ambiguity_pk,
                    segment_pk=item.segment_pk,
                    segment_id=item.segment_id,
                    start_sec=float(segment.start_sec),
                    end_sec=float(segment.end_sec),
                    raw_text=item.raw_text,
                    segment_text=segment.text,
                    raw_start_char=item.raw_start_char,
                    raw_end_char=item.raw_end_char,
                    ambiguity_type=item.ambiguity_type,
                    ambiguity_family=item.ambiguity_family,
                    detection_score=item.detection_score,
                    current_resolution_status=item.current_resolution_status,
                    current_resolved_text=item.current_resolved_text,
                    candidates=item.candidates,
                    audio_path=audio_path,
                )
            )
        return tuple(result)

    def accept_ambiguity_candidate(self, *, ambiguity_pk: str, candidate_pk: str, reason: str | None = None):
        return self._transcript_review_service().accept(
            ambiguity_pk=ambiguity_pk,
            candidate_pk=candidate_pk,
            reason=reason,
        )

    def accept_ambiguity_text(self, *, ambiguity_pk: str, resolved_text: str, reason: str | None = None):
        return self._transcript_review_service().accept(
            ambiguity_pk=ambiguity_pk,
            resolved_text=resolved_text,
            reason=reason,
        )

    def reject_ambiguity(self, *, ambiguity_pk: str, reason: str | None = None):
        return self._transcript_review_service().reject(ambiguity_pk=ambiguity_pk, reason=reason)


    def verification_review(
        self, lecture_id: str, pipeline_run_pk: str | None = None
    ) -> VerificationReviewSnapshot:
        snapshot = self.pipeline_snapshot(lecture_id, pipeline_run_pk)
        if snapshot is None:
            return VerificationReviewSnapshot(None, None, None, None, None, None, ())
        steps = {step.step_name: step for step in snapshot.steps}
        source_verification_pk = self._step_output_pk(steps.get("NOTE_VERIFICATION"))
        resolution_run_pk = self._step_output_pk(steps.get("VERIFICATION_RESOLUTION"))
        resolution_run = (
            self.repository.get_verification_resolution_run(resolution_run_pk)
            if resolution_run_pk
            else None
        )
        if resolution_run is not None:
            source_verification_pk = resolution_run.source_verification_run_pk
        source_run = (
            self.repository.get_verification_run(source_verification_pk)
            if source_verification_pk
            else None
        )
        source_note_run_pk = (
            resolution_run.source_note_run_pk
            if resolution_run is not None
            else (source_run.note_run_pk if source_run is not None else None)
        )
        if source_run is None or source_note_run_pk is None:
            return VerificationReviewSnapshot(
                source_verification_pk,
                resolution_run_pk,
                resolution_run.status if resolution_run else None,
                resolution_run.final_status if resolution_run else None,
                resolution_run.targeted_verification_run_pk if resolution_run else None,
                source_note_run_pk,
                (),
            )

        sections = {s.section_pk: s for s in self.repository.list_note_concept_sections(source_note_run_pk)}
        units = {u.summary_unit_pk: u for u in self.repository.list_note_summary_units(source_note_run_pk)}
        enrichments = {e.enrichment_pk: e for e in self.repository.list_note_ai_enrichments(source_note_run_pk)}
        memberships = self.repository.list_concept_group_memberships(source_run.grouping_run_pk)
        section_claims: dict[str, tuple[SupportingClaimChoice, ...]] = {}
        by_concept: dict[str, list[str]] = {}
        for membership in memberships:
            by_concept.setdefault(membership.concept_pk, []).append(membership.claim_pk)
        for section in sections.values():
            choices: list[SupportingClaimChoice] = []
            for claim_pk in by_concept.get(section.concept_pk, []):
                claim = self.repository.get_atomic_claim(claim_pk)
                if claim is not None:
                    choices.append(SupportingClaimChoice(claim.claim_pk, claim.claim_id, claim.claim_text))
            section_claims[section.section_pk] = tuple(choices)

        evidences_by_result: dict[str, list] = {}
        for evidence in self.repository.list_verification_evidence(source_run.verification_run_pk):
            evidences_by_result.setdefault(evidence.result_pk, []).append(evidence)
        resolutions = (
            self.repository.list_verification_resolutions(resolution_run.resolution_run_pk)
            if resolution_run is not None
            else []
        )
        resolution_by_result = {r.result_pk: r for r in resolutions}
        overrides = (
            self.repository.list_verification_resolution_overrides(resolution_run.resolution_run_pk)
            if resolution_run is not None
            else []
        )
        override_by_resolution = {o.resolution_pk: o for o in overrides}
        recording = self.repository.get_recording_for_lecture(source_run.lecture_pk)
        audio_path = recording.master_audio_path if recording is not None else None
        run_editable = resolution_run is not None and resolution_run.status in {"PLANNED", "IN_REVIEW"}

        items: list[VerificationReviewItem] = []
        for result in self.repository.list_verification_results(source_run.verification_run_pk):
            resolution = resolution_by_result.get(result.result_pk)
            if resolution is None and result.severity != "BLOCKING":
                continue
            section = sections.get(result.section_pk or "")
            override = override_by_resolution.get(resolution.resolution_pk) if resolution else None
            supporting = ()
            omit_flag = False
            replacement_text = None
            replacement_text_ko = None
            if override is not None:
                replacement_text = override.replacement_text
                replacement_text_ko = override.replacement_text_ko
                omit_flag = bool(override.omit_flag)
                if override.replacement_supporting_claims_json:
                    try:
                        supporting = tuple(str(x) for x in json.loads(override.replacement_supporting_claims_json))
                    except (TypeError, ValueError, json.JSONDecodeError):
                        supporting = ()
            evidence_items = tuple(
                self._verification_evidence_item(
                    evidence=e,
                    units=units,
                    enrichments=enrichments,
                    audio_path=audio_path,
                )
                for e in evidences_by_result.get(result.result_pk, [])
            )
            items.append(
                VerificationReviewItem(
                    result_pk=result.result_pk,
                    resolution_pk=resolution.resolution_pk if resolution else None,
                    section_pk=result.section_pk,
                    section_name_en=section.display_name_en if section else "(Note-level / unknown section)",
                    section_name_ko=section.display_name_ko if section else "",
                    target_type=result.target_type,
                    target_pk=result.target_pk,
                    dimension=result.dimension,
                    verdict=result.verdict,
                    severity=result.severity,
                    verification_basis=result.verification_basis,
                    rationale=result.rationale,
                    action=resolution.action if resolution else None,
                    approval_state=resolution.approval_state if resolution else None,
                    requires_human=bool(resolution.requires_human) if resolution else False,
                    resolution_rationale=resolution.rationale if resolution else None,
                    allowed_actions=self._allowed_actions(result.dimension),
                    editable=bool(run_editable and resolution is not None),
                    evidence=evidence_items,
                    supporting_claim_choices=section_claims.get(result.section_pk or "", ()),
                    replacement_text=replacement_text,
                    replacement_text_ko=replacement_text_ko,
                    replacement_supporting_claim_pks=supporting,
                    omit_flag=omit_flag,
                )
            )
        return VerificationReviewSnapshot(
            source_verification_run_pk=source_run.verification_run_pk,
            resolution_run_pk=resolution_run.resolution_run_pk if resolution_run else None,
            resolution_status=resolution_run.status if resolution_run else None,
            final_status=resolution_run.final_status if resolution_run else None,
            targeted_verification_run_pk=resolution_run.targeted_verification_run_pk if resolution_run else None,
            source_note_run_pk=source_note_run_pk,
            items=tuple(items),
        )

    def apply_verification_resolution(
        self,
        *,
        resolution_pk: str,
        action: str,
        replacement_text: str | None = None,
        replacement_text_ko: str | None = None,
        replacement_supporting_claim_pks: tuple[str, ...] = (),
    ):
        action_u = action.strip().upper()
        resolution = self._resolution_for_edit(resolution_pk)
        result = self._verification_result_for_resolution(resolution)
        if action_u not in self._allowed_actions(result.dimension):
            raise ValueError(f"{action_u} is not allowed for {result.dimension}")
        kwargs: dict[str, object] = {}
        if action_u == "REWRITE_SUMMARY_TO_EVIDENCE":
            en = (replacement_text or "").strip()
            ko = (replacement_text_ko or "").strip()
            if not en or not ko:
                raise ValueError("English and Korean replacement summaries are both required")
            kwargs.update(replacement_text=en, replacement_text_ko=ko)
        elif action_u == "ADD_SUPPORTING_CLAIM":
            claims = tuple(dict.fromkeys(replacement_supporting_claim_pks))
            if not claims:
                raise ValueError("Select at least one supporting claim")
            allowed = {c.claim_pk for c in self._supporting_claim_choices(resolution.section_pk, result.verification_run_pk)}
            if not set(claims) <= allowed:
                raise ValueError("Supporting claims must belong to the same concept section")
            kwargs["replacement_supporting_claim_pks"] = claims
        elif action_u == "REVISE_CLAIM_TO_EVIDENCE":
            text = (replacement_text or "").strip()
            if not text:
                raise ValueError("Revised claim text is required")
            kwargs["replacement_text"] = text
        elif action_u == "OMIT_AI_ENRICHMENT":
            kwargs["omit_flag"] = True
        return self.repository.set_verification_resolution(
            resolution_pk=resolution_pk,
            action=action_u,
            approval_state="APPLIED",
            **kwargs,
        )

    def reject_verification_resolution(self, *, resolution_pk: str):
        self._resolution_for_edit(resolution_pk)
        return self.repository.set_verification_resolution(
            resolution_pk=resolution_pk,
            approval_state="REJECTED",
        )

    @staticmethod
    def _step_output_pk(step) -> str | None:
        return None if step is None or not step.output_pk else str(step.output_pk)

    @staticmethod
    def _allowed_actions(dimension: str) -> tuple[str, ...]:
        return {
            "RESOURCE_CONSISTENCY": ("KEEP_HOLD", "ACCEPT_RESOURCE_CONFLICT"),
            "CLAIM_GROUNDING": ("REVISE_CLAIM_TO_EVIDENCE",),
            "SUMMARY_GROUNDING": ("REWRITE_SUMMARY_TO_EVIDENCE", "ADD_SUPPORTING_CLAIM"),
            "TRANSLATION_ALIGNMENT": ("REWRITE_SUMMARY_TO_EVIDENCE",),
            "AI_ENRICHMENT_VERIFICATION": ("OMIT_AI_ENRICHMENT",),
        }.get(dimension, ())

    def _verification_result_for_resolution(self, resolution):
        run = self.repository.get_verification_resolution_run(resolution.resolution_run_pk)
        if run is None:
            raise KeyError(f"Resolution run not found: {resolution.resolution_run_pk}")
        for result in self.repository.list_verification_results(run.source_verification_run_pk):
            if result.result_pk == resolution.result_pk:
                return result
        raise KeyError(f"Verification result not found: {resolution.result_pk}")

    def _resolution_for_edit(self, resolution_pk: str):
        resolution = self.repository.get_verification_resolution(resolution_pk)
        if resolution is None:
            raise KeyError(f"Verification resolution not found: {resolution_pk}")
        run = self.repository.get_verification_resolution_run(resolution.resolution_run_pk)
        if run is None:
            raise KeyError(f"Resolution run not found: {resolution.resolution_run_pk}")
        if run.status not in {"PLANNED", "IN_REVIEW"}:
            raise ValueError(f"Resolution run is read-only in status {run.status}")
        return resolution

    def _supporting_claim_choices(self, section_pk: str, verification_run_pk: str) -> tuple[SupportingClaimChoice, ...]:
        run = self.repository.get_verification_run(verification_run_pk)
        if run is None:
            return ()
        section = next((s for s in self.repository.list_note_concept_sections(run.note_run_pk) if s.section_pk == section_pk), None)
        if section is None:
            return ()
        memberships = self.repository.list_concept_group_memberships(run.grouping_run_pk)
        result = []
        for membership in memberships:
            if membership.concept_pk != section.concept_pk:
                continue
            claim = self.repository.get_atomic_claim(membership.claim_pk)
            if claim is not None:
                result.append(SupportingClaimChoice(claim.claim_pk, claim.claim_id, claim.claim_text))
        return tuple(result)

    def _verification_evidence_item(self, *, evidence, units, enrichments, audio_path: str | None) -> VerificationEvidenceItem:
        title = evidence.source_type
        text = ""
        locator = evidence.locator_json
        spans: list[VerificationAudioSpan] = []
        if evidence.source_type in {"ATOMIC_CLAIM", "CANONICAL_TRANSCRIPT"}:
            claim = self.repository.get_atomic_claim(evidence.claim_pk) if evidence.claim_pk else None
            if claim is not None:
                title = f"Atomic Claim {claim.claim_id}"
                text = claim.claim_text
            raw_spans = []
            if evidence.claim_evidence_pk:
                span = self.repository.get_claim_evidence_span(evidence.claim_evidence_pk)
                if span is not None:
                    raw_spans = [span]
            elif evidence.claim_pk:
                raw_spans = self.repository.list_claim_evidence_spans(evidence.claim_pk)
            for span in raw_spans:
                if span.start_sec is None or span.end_sec is None:
                    continue
                spans.append(VerificationAudioSpan(
                    evidence_pk=span.evidence_pk, segment_id=span.segment_id,
                    start_sec=float(span.start_sec), end_sec=float(span.end_sec),
                    excerpt=span.excerpt, audio_path=audio_path,
                ))
                if not text:
                    text = span.excerpt
        elif evidence.source_type == "NOTE_SUMMARY_UNIT" and evidence.summary_unit_pk:
            unit = units.get(evidence.summary_unit_pk)
            if unit is not None:
                title = f"Summary {unit.language} · {unit.pair_id}"
                text = unit.text
        elif evidence.source_type == "AI_ENRICHMENT" and evidence.enrichment_pk:
            enrichment = enrichments.get(evidence.enrichment_pk)
            if enrichment is not None:
                title = f"AI Enrichment · {enrichment.language}"
                text = enrichment.text
        elif evidence.source_type == "PRIMARY_RESOURCE_BLOCK" and evidence.block_pk:
            block = self.repository.get_resource_block(evidence.block_pk)
            resource = self.repository.get_resource(evidence.resource_pk) if evidence.resource_pk else None
            if block is not None:
                title = f"PRIMARY Resource · {(resource.file_name if resource and resource.file_name else block.block_id)}"
                text = block.text
                locator = block.locator_json
        return VerificationEvidenceItem(
            evidence_pk=evidence.evidence_pk, evidence_role=evidence.evidence_role,
            source_type=evidence.source_type, title=title, text=text, locator=locator,
            audio_spans=tuple(spans),
        )

    def publication_preview(
        self, lecture_id: str, pipeline_run_pk: str | None = None
    ) -> PublicationPreviewSnapshot:
        """Build a side-effect-free publication/graph projection preview."""
        lecture = self._lecture(lecture_id)
        if self.vault_path is None:
            return PublicationPreviewSnapshot(
                lecture_id=lecture_id, publishable=False, error_message="Obsidian vault path is not configured",
                publication_status=None, held_section_count=0, warning_count=0, preview_mode="UNAVAILABLE",
                graph_run_pk=None, would_reuse=False, reuse_reason="vault unavailable",
                candidate_version=None, candidate_path=None, active_version=None, active_published_note_pk=None,
                active_path=None, active_contract_version=None, historical_highest_version=None,
                historical_highest_published_note_pk=None, historical_highest_path=None,
                historical_highest_contract_version=None, anchor_status=None,
                anchor_target_published_note_pk=None, anchor_target_version=None, active_concept_count=0,
                active_relation_count=0, held_section_names=(), projection_conflicts=(), markdown="",
            )

        snapshot = self.pipeline_snapshot(lecture_id, pipeline_run_pk)
        steps = {s.step_name: s for s in snapshot.steps} if snapshot is not None else {}
        resolution_run_pk = self._step_output_pk(steps.get("VERIFICATION_RESOLUTION"))
        if not resolution_run_pk:
            return PublicationPreviewSnapshot(
                lecture_id=lecture_id, publishable=False, error_message="No verification resolution run is available for this pipeline",
                publication_status=None, held_section_count=0, warning_count=0, preview_mode="UNAVAILABLE",
                graph_run_pk=None, would_reuse=False, reuse_reason="resolution unavailable",
                candidate_version=None, candidate_path=None, active_version=None, active_published_note_pk=None,
                active_path=None, active_contract_version=None, historical_highest_version=None,
                historical_highest_published_note_pk=None, historical_highest_path=None,
                historical_highest_contract_version=None, anchor_status=None,
                anchor_target_published_note_pk=None, anchor_target_version=None, active_concept_count=0,
                active_relation_count=0, held_section_names=(), projection_conflicts=(), markdown="",
            )
        rr = self.repository.get_verification_resolution_run(resolution_run_pk)
        if rr is None:
            raise KeyError(f"Resolution run not found: {resolution_run_pk}")

        target_notes = [
            n for n in self.repository.list_published_notes_for_target(
                vault_path=self.vault_path, lecture_notes_dir=self.lecture_notes_dir
            ) if n.lecture_pk == lecture.lecture_pk
        ]
        highest = max(target_notes, key=lambda n: (n.version_number, n.created_at), default=None)
        highest_run = self.repository.get_note_publication_run(highest.publication_run_pk) if highest else None
        anchor = self.repository.get_lecture_anchor_publication(
            lecture_pk=lecture.lecture_pk, vault_path=self.vault_path,
            lecture_notes_dir=self.lecture_notes_dir, concepts_dir=self.concepts_dir,
        )
        active_note = self.repository.get_published_note(anchor.target_published_note_pk) if anchor else None
        active_run = self.repository.get_note_publication_run(active_note.publication_run_pk) if active_note else None

        graph_run_pk = self._step_output_pk(steps.get("CONCEPT_GRAPH_BUILD"))
        selection = self.repository.get_concept_graph_projection_selection(
            lecture_pk=lecture.lecture_pk, vault_path=self.vault_path,
            lecture_notes_dir=self.lecture_notes_dir, concepts_dir=self.concepts_dir,
        )
        if not graph_run_pk and selection is not None:
            candidate_graph = self.repository.get_concept_graph_run(selection.graph_run_pk)
            if candidate_graph is not None and candidate_graph.resolution_run_pk == rr.resolution_run_pk:
                graph_run_pk = selection.graph_run_pk

        preview_mode = "PLAIN"
        graph_count = relation_count = 0
        conflicts: tuple[str, ...] = ()
        concept_links: dict[str, str] | None = None
        contract_version = None
        renderer_version = None
        if graph_run_pk:
            graph = self.repository.get_concept_graph_run(graph_run_pk)
            if graph is not None and graph.status == "COMPLETED" and graph.resolution_run_pk == rr.resolution_run_pk:
                projection = ConceptGraphPublisher(
                    repository=self.repository, vault_path=self.vault_path,
                    lecture_notes_dir=self.lecture_notes_dir, concepts_dir=self.concepts_dir,
                )
                concept_links = projection.concept_link_map(graph_run_pk)
                inspection = projection.inspect_projection(lecture_id=lecture_id, graph_run_pk=graph_run_pk)
                graph_count = inspection.concept_count
                relation_count = inspection.relation_count
                conflicts = inspection.conflicts
                preview_mode = "ACTIVE_GRAPH_LINKED" if selection and selection.graph_run_pk == graph_run_pk else "GRAPH_LINKED"
                contract_version = CONCEPT_LINKED_CONTRACT_VERSION
                renderer_version = CONCEPT_LINKED_RENDERER_VERSION
            else:
                graph_run_pk = None

        publisher = ObsidianPublisher(
            repository=self.repository, vault_path=self.vault_path, lecture_notes_dir=self.lecture_notes_dir
        )
        try:
            kwargs = {}
            if graph_run_pk:
                kwargs = {
                    "concept_links": concept_links or {}, "contract_version": contract_version,
                    "renderer_version": renderer_version, "graph_run_pk": graph_run_pk,
                }
            prepared = publisher.prepare(
                lecture_id=lecture_id, resolution_run_pk=rr.resolution_run_pk, **kwargs
            )
            publishable = True
            error_message = None
        except ObsidianPublicationError as exc:
            prepared = None
            publishable = False
            error_message = str(exc)

        held_names: tuple[str, ...] = ()
        if rr.artifact_path and Path(rr.artifact_path).is_file() and rr.resolved_note_run_pk:
            try:
                payload = json.loads(Path(rr.artifact_path).read_text(encoding="utf-8"))
                held = set(payload.get("effective_held_section_pks") or [])
                sections = self.repository.list_note_concept_sections(rr.resolved_note_run_pk)
                held_names = tuple(
                    f"{s.display_name_en} · {s.display_name_ko}"
                    for s in sorted(sections, key=lambda x: x.section_order) if s.section_pk in held
                )
            except (OSError, json.JSONDecodeError):
                held_names = ()

        return PublicationPreviewSnapshot(
            lecture_id=lecture_id, publishable=publishable, error_message=error_message,
            publication_status=rr.final_status,
            held_section_count=0 if prepared is None else prepared.held_section_count,
            warning_count=0 if prepared is None else prepared.warning_count, preview_mode=preview_mode,
            graph_run_pk=graph_run_pk, would_reuse=False if prepared is None else prepared.would_reuse,
            reuse_reason=error_message or (prepared.reuse_reason if prepared else "unavailable"),
            candidate_version=None if prepared is None else prepared.version_number,
            candidate_path=None if prepared is None else str(prepared.output_path),
            active_version=None if active_note is None else active_note.version_number,
            active_published_note_pk=None if active_note is None else active_note.published_note_pk,
            active_path=None if active_note is None else active_note.output_path,
            active_contract_version=None if active_run is None else active_run.contract_version,
            historical_highest_version=None if highest is None else highest.version_number,
            historical_highest_published_note_pk=None if highest is None else highest.published_note_pk,
            historical_highest_path=None if highest is None else highest.output_path,
            historical_highest_contract_version=None if highest_run is None else highest_run.contract_version,
            anchor_status=None if anchor is None else anchor.status,
            anchor_target_published_note_pk=None if anchor is None else anchor.target_published_note_pk,
            anchor_target_version=None if active_note is None else active_note.version_number,
            active_concept_count=graph_count, active_relation_count=relation_count,
            held_section_names=held_names, projection_conflicts=conflicts,
            markdown="" if prepared is None else prepared.markdown,
        )

    def start_pipeline(self, lecture_id: str) -> PipelineActionResult:
        if self.vault_path is None:
            raise ValueError("Obsidian vault path is not configured for Review Console pipeline execution")
        executor = self._executor(lecture_id=lecture_id, no_publish=False)
        report = PipelineOrchestrator(repository=self.repository, executor=executor).start(
            lecture_id=lecture_id,
            vault_path=self.vault_path,
            lecture_notes_dir=self.lecture_notes_dir,
            concepts_dir=self.concepts_dir,
            mode="STANDARD",
        )
        return PipelineActionResult(
            pipeline_run_pk=report.run.pipeline_run_pk,
            status=report.run.status,
            provider_call_count=sum(int(step.provider_call_count) for step in report.steps),
        )

    def resume_pipeline(self, lecture_id: str, pipeline_run_pk: str) -> PipelineActionResult:
        lecture = self._lecture(lecture_id)
        run = self.repository.get_pipeline_run(pipeline_run_pk)
        if run is None or run.lecture_pk != lecture.lecture_pk:
            raise KeyError(f"Pipeline run not found for lecture {lecture_id}: {pipeline_run_pk}")
        executor = create_default_pipeline_executor(
            app_config=self.app_config,
            course_configs=self.course_configs,
            repository=self.repository,
            lecture_id=lecture_id,
            vault_path=Path(run.vault_path) if run.vault_path else None,
            lecture_notes_dir=run.lecture_notes_dir,
            concepts_dir=run.concepts_dir,
            no_publish=run.mode == "NO_PUBLISH",
        )
        report = PipelineOrchestrator(repository=self.repository, executor=executor).resume(
            pipeline_run_pk=run.pipeline_run_pk
        )
        return PipelineActionResult(
            pipeline_run_pk=report.run.pipeline_run_pk,
            status=report.run.status,
            provider_call_count=sum(int(step.provider_call_count) for step in report.steps),
        )

    def _executor(self, *, lecture_id: str, no_publish: bool):
        return create_default_pipeline_executor(
            app_config=self.app_config,
            course_configs=self.course_configs,
            repository=self.repository,
            lecture_id=lecture_id,
            vault_path=self.vault_path,
            lecture_notes_dir=self.lecture_notes_dir,
            concepts_dir=self.concepts_dir,
            no_publish=no_publish,
        )

    def _lecture(self, lecture_id: str):
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise KeyError(f"Lecture not found: {lecture_id}")
        return lecture

    def _transcript_review_service(self) -> TranscriptReviewService:
        return TranscriptReviewService(
            repository=self.repository,
            detector_version=self.app_config.ambiguity_detection.detector_version,
        )
