from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
import json

from lecturevault.audio.processor import AudioProcessor
from lecturevault.config import AppConfig, CourseConfig
from lecturevault.db.models import PipelineRun, PipelineStepRun
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.knowledge.extraction import AtomicClaimExtractionProcessor, OpenAIAtomicClaimExtractor
from lecturevault.knowledge.grouping import ConceptGroupingProcessor, OpenAIConceptGrouper
from lecturevault.knowledge_graph import ConceptGraphBuilder, OpenAIRelationExtractor
from lecturevault.lexicon.router import LexiconRouter
from lecturevault.notes.synthesis import BilingualNoteSynthesisProcessor, OpenAINoteSynthesizer
from lecturevault.publication.concepts import (
    CONCEPT_LINKED_CONTRACT_VERSION,
    CONCEPT_LINKED_RENDERER_VERSION,
    ConceptGraphPublisher,
)
from lecturevault.publication.obsidian import ObsidianPublisher
from lecturevault.stt.openai_transcribe import OpenAITranscribeBackend
from lecturevault.stt.processor import TranscriptionProcessor
from lecturevault.transcript.ambiguity import TechnicalAmbiguityDetector
from lecturevault.transcript.canonical import CanonicalTranscriptMaterializer
from lecturevault.transcript.resolver import AmbiguityResolutionProcessor, OpenAIAmbiguityResolver
from lecturevault.transcript.review import TranscriptReviewService
from lecturevault.verification.resolution import TargetedResolutionReverifier, VerificationResolutionPlanner
from lecturevault.verification.semantic import IndependentSemanticVerificationProcessor, OpenAIConceptVerifier


PIPELINE_CONTRACT_VERSION = "stage121-e2e-orchestrator-v1"
PIPELINE_STEPS: tuple[str, ...] = (
    "AUDIO_PROCESSING",
    "TRANSCRIPTION",
    "AMBIGUITY_DETECTION",
    "AMBIGUITY_RESOLUTION",
    "TRANSCRIPT_REVIEW",
    "CANONICAL_TRANSCRIPT",
    "ATOMIC_CLAIMS",
    "CONCEPT_GROUPING",
    "NOTE_SYNTHESIS",
    "NOTE_VERIFICATION",
    "VERIFICATION_RESOLUTION",
    "TARGETED_REVERIFICATION",
    "LECTURE_PUBLICATION",
    "CONCEPT_GRAPH_BUILD",
    "CONCEPT_GRAPH_PUBLICATION",
)


class PipelineOrchestrationError(RuntimeError):
    pass


@dataclass(frozen=True)
class StepOutcome:
    status: str
    output_kind: str | None = None
    output_pk: str | None = None
    output_sha256: str | None = None
    reused: bool = False
    provider_call_count: int = 0
    detail: str | None = None
    values: dict[str, str] | None = None


@dataclass(frozen=True)
class PipelineReport:
    run: PipelineRun
    steps: tuple[PipelineStepRun, ...]


class PipelineExecutor(Protocol):
    def execute(self, step_name: str, *, context: dict[str, str]) -> StepOutcome: ...


class DefaultPipelineExecutor:
    """Concrete Stage 12.1 adapter over the existing immutable/reusable processors."""

    def __init__(
        self,
        *,
        app_config: AppConfig,
        course_configs: tuple[CourseConfig, ...],
        repository: LectureVaultRepository,
        lecture_id: str,
        vault_path: Path | None,
        lecture_notes_dir: str,
        concepts_dir: str,
        no_publish: bool = False,
    ) -> None:
        self.app_config = app_config
        self.course_configs = course_configs
        self.repository = repository
        self.lecture_id = lecture_id
        self.vault_path = vault_path
        self.lecture_notes_dir = lecture_notes_dir
        self.concepts_dir = concepts_dir
        self.no_publish = no_publish

    def _lecture(self):
        lecture = self.repository.get_lecture(self.lecture_id)
        if lecture is None:
            raise KeyError(f"Lecture not found: {self.lecture_id}")
        return lecture

    def _review_service(self) -> TranscriptReviewService:
        return TranscriptReviewService(
            repository=self.repository,
            detector_version=self.app_config.ambiguity_detection.detector_version,
        )

    @staticmethod
    def _ambiguity_provider_call_count(report: Any) -> int:
        # Stage 7.3 may issue multiple bounded semantic batches and may retry only
        # a batch that fails strict validation. Prefer the exact audited count
        # when available; retain the legacy fallback for older report fixtures.
        if int(report.ambiguity_count) == 0:
            return 0
        if hasattr(report, "provider_call_count"):
            return int(report.provider_call_count)
        return 0 if report.cache_hit else 1

    @staticmethod
    def _value(context: dict[str, str], key: str) -> str:
        value = context.get(key)
        if not value:
            raise PipelineOrchestrationError(f"Pipeline context is missing required value: {key}")
        return value

    def execute(self, step_name: str, *, context: dict[str, str]) -> StepOutcome:
        if step_name == "AUDIO_PROCESSING":
            return self._audio_processing()
        if step_name == "TRANSCRIPTION":
            return self._transcription()
        if step_name == "AMBIGUITY_DETECTION":
            return self._ambiguity_detection()
        if step_name == "AMBIGUITY_RESOLUTION":
            return self._ambiguity_resolution()
        if step_name == "TRANSCRIPT_REVIEW":
            return self._transcript_review()
        if step_name == "CANONICAL_TRANSCRIPT":
            return self._canonical()
        if step_name == "ATOMIC_CLAIMS":
            return self._claims(context)
        if step_name == "CONCEPT_GROUPING":
            return self._grouping(context)
        if step_name == "NOTE_SYNTHESIS":
            return self._note(context)
        if step_name == "NOTE_VERIFICATION":
            return self._verification(context)
        if step_name == "VERIFICATION_RESOLUTION":
            return self._resolution(context)
        if step_name == "TARGETED_REVERIFICATION":
            return self._reverification(context)
        if step_name == "LECTURE_PUBLICATION":
            return self._lecture_publication(context)
        if step_name == "CONCEPT_GRAPH_BUILD":
            return self._graph(context)
        if step_name == "CONCEPT_GRAPH_PUBLICATION":
            return self._graph_publication(context)
        raise PipelineOrchestrationError(f"Unsupported pipeline step: {step_name}")

    def _audio_processing(self) -> StepOutcome:
        lecture = self._lecture()
        recording = self.repository.get_recording_for_lecture(lecture.lecture_pk)
        artifact = self.repository.get_latest_artifact(
            lecture_pk=lecture.lecture_pk, artifact_type=AudioProcessor.MANIFEST_ARTIFACT_TYPE
        )
        # Stage 3's legacy reuse predicate is tied to job.state=AUDIO_VALIDATED. For later
        # immutable stages, validate the preserved manifest/recording identity directly.
        if recording is not None and artifact is not None and Path(artifact.file_path).is_file():
            from lecturevault.audio.validator import sha256_file
            payload = json.loads(Path(artifact.file_path).read_text(encoding="utf-8"))
            artifact_valid = not artifact.sha256 or sha256_file(artifact.file_path) == artifact.sha256
            if artifact_valid and payload.get("master_audio", {}).get("sha256") == recording.sha256:
                return StepOutcome(
                    status="REUSED", output_kind="AUDIO_PROCESSING_MANIFEST",
                    output_pk=artifact.artifact_pk, output_sha256=artifact.sha256,
                    reused=True,
                )
        result = AudioProcessor(app_config=self.app_config, repository=self.repository).process(
            lecture_id=self.lecture_id, retry=True, materialize_chunks=True
        )
        return StepOutcome(
            status="REUSED" if result.reused else "COMPLETED",
            output_kind="AUDIO_PROCESSING_MANIFEST",
            output_pk=result.artifact.artifact_pk if result.artifact else None,
            output_sha256=result.artifact.sha256 if result.artifact else None,
            reused=result.reused,
        )

    def _transcription(self) -> StepOutcome:
        lecture = self._lecture()
        artifact = self.repository.get_latest_artifact(
            lecture_pk=lecture.lecture_pk, artifact_type=TranscriptionProcessor.RAW_ARTIFACT_TYPE
        )
        segments = self.repository.list_transcript_segments(lecture_pk=lecture.lecture_pk, transcript_level="RAW")
        recording = self.repository.get_recording_for_lecture(lecture.lecture_pk)
        manifest_artifact = self.repository.get_latest_artifact(
            lecture_pk=lecture.lecture_pk, artifact_type=AudioProcessor.MANIFEST_ARTIFACT_TYPE
        )
        if (
            artifact is not None and Path(artifact.file_path).is_file() and segments
            and recording is not None and manifest_artifact is not None
        ):
            from lecturevault.audio.validator import sha256_file
            try:
                payload = json.loads(Path(artifact.file_path).read_text(encoding="utf-8"))
            except Exception:
                payload = {}
            source_audio = payload.get("source_audio", {}) if isinstance(payload, dict) else {}
            artifact_valid = not artifact.sha256 or sha256_file(artifact.file_path) == artifact.sha256
            source_valid = (
                source_audio.get("master_sha256") == recording.sha256
                and source_audio.get("audio_processing_manifest_sha256") == manifest_artifact.sha256
            )
            if artifact_valid and source_valid:
                return StepOutcome(
                    status="REUSED", output_kind="RAW_TRANSCRIPT_JSON",
                    output_pk=artifact.artifact_pk, output_sha256=artifact.sha256, reused=True,
                )
        if self.app_config.transcription.provider.lower() != "openai":
            raise PipelineOrchestrationError(
                f"Stage 12.1 transcription supports provider=openai; got {self.app_config.transcription.provider}"
            )
        backend = OpenAITranscribeBackend(
            model=self.app_config.transcription.model,
            api_key_env=self.app_config.transcription.api_key_env,
            timeout_sec=self.app_config.transcription.timeout_sec,
            max_retries=self.app_config.transcription.max_retries,
        )
        processor = TranscriptionProcessor(
            app_config=self.app_config, repository=self.repository, backend=backend,
            course_configs=self.course_configs,
        )
        course = self.repository.get_course_by_pk(lecture.course_pk)
        keywords: tuple[str, ...] = ()
        if course is not None:
            router = LexiconRouter(repository=self.repository, course_configs=self.course_configs)
            selections = router.select(
                course_code=course.course_code, term=course.term, lecture_id=self.lecture_id, limit=40
            )
            keywords = router.keyword_strings(selections, limit=40, include_aliases=True)
        result = processor.process(lecture_id=self.lecture_id, retry=True, keywords=keywords)
        return StepOutcome(
            status="REUSED" if result.reused else "COMPLETED",
            output_kind="RAW_TRANSCRIPT_JSON", output_pk=result.artifact.artifact_pk,
            output_sha256=result.artifact.sha256, reused=result.reused,
            provider_call_count=result.api_chunk_count,
        )

    def _ambiguity_detection(self) -> StepOutcome:
        detector = TechnicalAmbiguityDetector(
            repository=self.repository,
            course_configs=self.course_configs,
            config=self.app_config.ambiguity_detection,
            semantic_config=self.app_config.semantic_routing,
            semantic_cache_dir=self.app_config.paths.data_dir / "lexicon" / "semantic_routing",
        )
        report = detector.detect(lecture_id=self.lecture_id)
        return StepOutcome(
            status="COMPLETED", output_kind="AMBIGUITY_SET",
            output_pk=report.candidate_universe_hash, output_sha256=report.candidate_universe_hash,
            reused=bool(report.semantic_cache_used),
            provider_call_count=0,
        )

    def _ambiguity_resolution(self) -> StepOutcome:
        backend = OpenAIAmbiguityResolver(
            config=self.app_config.ambiguity_resolution,
            cache_dir=self.app_config.paths.data_dir / "transcript" / "semantic_resolution",
        )
        report = AmbiguityResolutionProcessor(
            repository=self.repository,
            detection_config=self.app_config.ambiguity_detection,
            resolution_config=self.app_config.ambiguity_resolution,
            resolver=backend,
        ).resolve(lecture_id=self.lecture_id, force=False)
        return StepOutcome(
            status="REUSED" if report.reused_resolution_count == report.ambiguity_count else "COMPLETED",
            output_kind="AMBIGUITY_RESOLUTION_SET", output_pk=report.cache_key,
            reused=report.reused_resolution_count == report.ambiguity_count,
            # A zero-ambiguity report never calls the semantic provider.  Its
            # cache_hit field is false because there is no cache lookup at all.
            provider_call_count=self._ambiguity_provider_call_count(report),
        )

    def _transcript_review(self) -> StepOutcome:
        queue = self._review_service().list_queue(lecture_id=self.lecture_id)
        if queue:
            return StepOutcome(
                status="WAITING_FOR_REVIEW", output_kind="TRANSCRIPT_REVIEW_QUEUE",
                detail=f"{len(queue)} ambiguity item(s) require human review",
                values={"review_item_count": str(len(queue))},
            )
        return StepOutcome(status="COMPLETED", output_kind="TRANSCRIPT_REVIEW", reused=True)

    def _canonical(self) -> StepOutcome:
        result = CanonicalTranscriptMaterializer(
            repository=self.repository,
            review_service=self._review_service(),
            output_root=self.app_config.paths.data_dir / "transcripts" / "canonical",
            legacy_output_root=self.app_config.paths.data_dir / "transcripts" / "golden",
        ).materialize(lecture_id=self.lecture_id)
        return StepOutcome(
            status="REUSED" if result.reused else "COMPLETED",
            output_kind="CANONICAL_TRANSCRIPT", output_pk=result.canonical_pk,
            output_sha256=result.sha256, reused=result.reused,
            values={"canonical_pk": result.canonical_pk},
        )

    def _historical_claim_speaker_provenance(
        self,
        *,
        canonical_pk: str,
    ) -> tuple[str | None, str | None]:
        """Recover immutable speaker provenance for an already-extracted Canonical.

        Stage 8 includes speaker role/label in its input identity, but those values
        predate the Stage 12 pipeline-run tables and are not lecture columns.  For
        historical lectures, recover them only from a completed claim run over the
        same Canonical.  This preserves the original processor identity without
        forcing reuse when any other input/configuration has changed.
        """
        lecture = self._lecture()
        runs = self.repository.list_claim_extraction_runs(
            lecture_pk=lecture.lecture_pk,
            canonical_pk=canonical_pk,
        )
        for run in reversed(runs):
            if run.status != "COMPLETED":
                continue
            claims = self.repository.list_atomic_claims(run.run_pk)
            pairs = {
                (
                    (claim.speaker_role or "UNKNOWN").strip().upper(),
                    (claim.speaker_label or "").strip() or None,
                )
                for claim in claims
            }
            if len(pairs) != 1:
                continue
            role, label = next(iter(pairs))
            if role == "UNKNOWN":
                return None, label
            return role, label
        return None, None

    def _claims(self, context: dict[str, str]) -> StepOutcome:
        canonical_pk = self._value(context, "canonical_pk")
        speaker_role, speaker_label = self._historical_claim_speaker_provenance(
            canonical_pk=canonical_pk
        )
        backend = OpenAIAtomicClaimExtractor(
            config=self.app_config.claim_extraction,
            cache_dir=self.app_config.paths.data_dir / "claims" / "cache",
        )
        report = AtomicClaimExtractionProcessor(
            repository=self.repository, config=self.app_config.claim_extraction, backend=backend,
            output_root=self.app_config.paths.data_dir / "claims" / "atomic",
        ).extract(
            lecture_id=self.lecture_id,
            canonical_pk=canonical_pk,
            speaker_role=speaker_role,
            speaker_label=speaker_label,
        )
        return StepOutcome(
            status="REUSED" if report.reused else "COMPLETED", output_kind="CLAIM_RUN",
            output_pk=report.run_pk, output_sha256=report.artifact_sha256, reused=report.reused,
            provider_call_count=report.provider_call_count,
            values={"claim_run_pk": report.run_pk},
        )

    def _grouping(self, context: dict[str, str]) -> StepOutcome:
        backend = OpenAIConceptGrouper(
            config=self.app_config.concept_grouping,
            cache_dir=self.app_config.paths.data_dir / "claims" / "concept_grouping_cache",
        )
        report = ConceptGroupingProcessor(
            repository=self.repository, config=self.app_config.concept_grouping, backend=backend,
            output_root=self.app_config.paths.data_dir / "claims" / "concepts",
        ).group(lecture_id=self.lecture_id, claim_run_pk=self._value(context, "claim_run_pk"))
        return StepOutcome(
            status="REUSED" if report.reused else "COMPLETED", output_kind="CONCEPT_GROUPING_RUN",
            output_pk=report.grouping_run_pk, output_sha256=report.artifact_sha256, reused=report.reused,
            provider_call_count=report.provider_call_count,
            values={"grouping_run_pk": report.grouping_run_pk},
        )

    def _note(self, context: dict[str, str]) -> StepOutcome:
        backend = OpenAINoteSynthesizer(
            config=self.app_config.note_synthesis,
            cache_dir=self.app_config.paths.data_dir / "notes" / "cache",
        )
        report = BilingualNoteSynthesisProcessor(
            repository=self.repository, config=self.app_config.note_synthesis, backend=backend,
            output_root=self.app_config.paths.data_dir / "notes" / "drafts",
        ).generate(
            lecture_id=self.lecture_id,
            claim_run_pk=self._value(context, "claim_run_pk"),
            grouping_run_pk=self._value(context, "grouping_run_pk"),
        )
        return StepOutcome(
            status="REUSED" if report.reused else "COMPLETED", output_kind="NOTE_RUN",
            output_pk=report.note_run_pk, output_sha256=report.artifact_sha256, reused=report.reused,
            provider_call_count=report.provider_call_count + report.repair_call_count,
            values={"note_run_pk": report.note_run_pk},
        )

    def _verification(self, context: dict[str, str]) -> StepOutcome:
        backend = OpenAIConceptVerifier(
            config=self.app_config.verification,
            cache_dir=self.app_config.paths.data_dir / "verification" / "cache",
        )
        report = IndependentSemanticVerificationProcessor(
            repository=self.repository, config=self.app_config.verification, backend=backend,
            output_root=self.app_config.paths.data_dir / "verification",
        ).verify(lecture_id=self.lecture_id, note_run_pk=self._value(context, "note_run_pk"))
        return StepOutcome(
            status="REUSED" if report.reused else "COMPLETED", output_kind="VERIFICATION_RUN",
            output_pk=report.verification_run_pk, output_sha256=report.report_sha256, reused=report.reused,
            provider_call_count=report.provider_call_count + report.repair_call_count,
            values={"verification_run_pk": report.verification_run_pk},
        )

    def _resolution(self, context: dict[str, str]) -> StepOutcome:
        report = VerificationResolutionPlanner(
            repository=self.repository,
            output_root=self.app_config.paths.data_dir / "verification_resolution",
        ).plan(source_verification_run_pk=self._value(context, "verification_run_pk"))
        resolutions = self.repository.list_verification_resolutions(report.resolution_run_pk)
        pending = [r for r in resolutions if r.approval_state not in {"APPLIED", "REJECTED", "HUMAN_APPROVED"}]
        values = {"resolution_run_pk": report.resolution_run_pk}
        if pending:
            return StepOutcome(
                status="WAITING_FOR_REVIEW", output_kind="VERIFICATION_RESOLUTION_RUN",
                output_pk=report.resolution_run_pk, output_sha256=report.artifact_sha256,
                reused=report.reused,
                detail=f"{len(pending)} verification resolution proposal(s) require a decision",
                values=values,
            )
        return StepOutcome(
            status="REUSED" if report.reused else "COMPLETED", output_kind="VERIFICATION_RESOLUTION_RUN",
            output_pk=report.resolution_run_pk, output_sha256=report.artifact_sha256,
            reused=report.reused, values=values,
        )

    def _reverification(self, context: dict[str, str]) -> StepOutcome:
        backend = OpenAIConceptVerifier(
            config=self.app_config.verification,
            cache_dir=self.app_config.paths.data_dir / "verification" / "cache",
        )
        report = TargetedResolutionReverifier(
            repository=self.repository, config=self.app_config.verification, backend=backend,
            verification_output_root=self.app_config.paths.data_dir / "verification",
            note_output_root=self.app_config.paths.data_dir / "notes" / "drafts",
            resolution_output_root=self.app_config.paths.data_dir / "verification_resolution",
        ).run(lecture_id=self.lecture_id, resolution_run_pk=self._value(context, "resolution_run_pk"))
        values = {
            "resolved_note_run_pk": report.resolved_note_run_pk,
            "targeted_verification_run_pk": report.verification_run_pk,
            "final_status": report.final_status,
        }
        status = "BLOCKED" if report.final_status == "HOLD" else "COMPLETED"
        return StepOutcome(
            status=status, output_kind="RESOLVED_NOTE_CANDIDATE",
            output_pk=report.resolved_note_run_pk, output_sha256=report.artifact_sha256,
            reused=report.provider_call_count == 0,
            provider_call_count=report.provider_call_count, values=values,
            detail="All sections remain held" if status == "BLOCKED" else None,
        )

    def _require_vault(self) -> Path:
        if self.vault_path is None:
            raise PipelineOrchestrationError(
                "Obsidian vault path is not configured; pass --vault-path or use --no-publish"
            )
        return self.vault_path

    def _active_graph_for_resolution(self, *, resolution_run_pk: str):
        if self.vault_path is None:
            return None
        lecture = self._lecture()
        selection = self.repository.get_concept_graph_projection_selection(
            lecture_pk=lecture.lecture_pk,
            vault_path=self.vault_path,
            lecture_notes_dir=self.lecture_notes_dir,
            concepts_dir=self.concepts_dir,
        )
        if selection is None:
            return None
        graph = self.repository.get_concept_graph_run(selection.graph_run_pk)
        if (
            graph is None
            or graph.status != "COMPLETED"
            or graph.lecture_pk != lecture.lecture_pk
            or graph.resolution_run_pk != resolution_run_pk
        ):
            return None
        return graph

    def _concept_link_map(self, *, graph_run_pk: str) -> dict[str, str]:
        links: dict[str, str] = {}
        for mention in self.repository.list_knowledge_concept_mentions(graph_run_pk=graph_run_pk):
            concept = self.repository.get_knowledge_concept(mention.knowledge_concept_pk)
            if concept is not None:
                links[mention.concept_id] = f"{self.concepts_dir}/{concept.note_slug}".replace("\\", "/")
        return links

    def _lecture_publication(self, context: dict[str, str]) -> StepOutcome:
        if self.no_publish:
            return StepOutcome(status="SKIPPED", detail="Publication disabled by --no-publish")
        resolution_run_pk = self._value(context, "resolution_run_pk")
        publisher = ObsidianPublisher(
            repository=self.repository, vault_path=self._require_vault(),
            lecture_notes_dir=self.lecture_notes_dir,
        )
        active_graph = self._active_graph_for_resolution(resolution_run_pk=resolution_run_pk)
        if active_graph is None:
            report = publisher.publish(
                lecture_id=self.lecture_id,
                resolution_run_pk=resolution_run_pk,
            )
        else:
            # A verified graph-linked publication already owns the stable projection for
            # this lecture/target. Reuse that semantic publication identity instead of
            # creating a plain-note revision immediately before graph publication.
            report = publisher.publish(
                lecture_id=self.lecture_id,
                resolution_run_pk=resolution_run_pk,
                concept_links=self._concept_link_map(graph_run_pk=active_graph.graph_run_pk),
                renderer_version=CONCEPT_LINKED_RENDERER_VERSION,
                contract_version=CONCEPT_LINKED_CONTRACT_VERSION,
                graph_run_pk=active_graph.graph_run_pk,
            )
        ConceptGraphPublisher(
            repository=self.repository, vault_path=self._require_vault(),
            lecture_notes_dir=self.lecture_notes_dir, concepts_dir=self.concepts_dir,
        ).sync_anchor_for_publication(lecture_id=self.lecture_id, lecture_pub=report)
        values = {
            "published_note_pk": report.published_note_pk,
            "publication_status": report.publication_status,
        }
        if active_graph is not None:
            values["graph_run_pk"] = active_graph.graph_run_pk
        return StepOutcome(
            status="REUSED" if report.reused else "COMPLETED", output_kind="PUBLISHED_NOTE",
            output_pk=report.published_note_pk, output_sha256=report.content_sha256,
            reused=report.reused, values=values,
        )

    def _graph(self, context: dict[str, str]) -> StepOutcome:
        backend = OpenAIRelationExtractor(
            config=self.app_config.concept_graph,
            cache_dir=self.app_config.paths.data_dir / "cache" / "concept_graph",
        )
        report = ConceptGraphBuilder(
            repository=self.repository, config=self.app_config.concept_graph, backend=backend,
            output_root=self.app_config.paths.data_dir / "concept_graph",
            cache_root=self.app_config.paths.data_dir / "cache" / "concept_graph",
        ).build(lecture_id=self.lecture_id, resolution_run_pk=self._value(context, "resolution_run_pk"))
        return StepOutcome(
            status="REUSED" if report.reused else "COMPLETED", output_kind="CONCEPT_GRAPH_RUN",
            output_pk=report.graph_run_pk, output_sha256=report.artifact_sha256,
            reused=report.reused, provider_call_count=report.provider_call_count,
            values={"graph_run_pk": report.graph_run_pk},
        )

    def _graph_publication(self, context: dict[str, str]) -> StepOutcome:
        if self.no_publish:
            return StepOutcome(status="SKIPPED", detail="Publication disabled by --no-publish")
        report = ConceptGraphPublisher(
            repository=self.repository, vault_path=self._require_vault(),
            lecture_notes_dir=self.lecture_notes_dir, concepts_dir=self.concepts_dir,
        ).publish(lecture_id=self.lecture_id, graph_run_pk=self._value(context, "graph_run_pk"))
        reused = (
            report.concept_note_created_count == 0
            and report.concept_note_updated_count == 0
            and report.lecture_reused
            and not report.anchor_created
            and not report.anchor_updated
        )
        return StepOutcome(
            status="REUSED" if reused else "COMPLETED", output_kind="CONCEPT_GRAPH_PROJECTION",
            output_pk=report.graph_run_pk, reused=reused,
        )


class PipelineOrchestrator:
    def __init__(self, *, repository: LectureVaultRepository, executor: PipelineExecutor) -> None:
        self.repository = repository
        self.executor = executor

    def start(
        self,
        *,
        lecture_id: str,
        vault_path: str | Path | None,
        lecture_notes_dir: str,
        concepts_dir: str,
        stop_after: str | None = None,
        mode: str = "STANDARD",
    ) -> PipelineReport:
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise KeyError(f"Lecture not found: {lecture_id}")
        run = self.repository.create_pipeline_run(
            lecture_pk=lecture.lecture_pk,
            contract_version=PIPELINE_CONTRACT_VERSION,
            mode=mode,
            vault_path=vault_path,
            lecture_notes_dir=lecture_notes_dir,
            concepts_dir=concepts_dir,
        )
        self.repository.initialize_pipeline_steps(run.pipeline_run_pk, PIPELINE_STEPS)
        return self._drive(run.pipeline_run_pk, stop_after=stop_after)

    def resume(self, *, pipeline_run_pk: str, stop_after: str | None = None) -> PipelineReport:
        run = self.repository.get_pipeline_run(pipeline_run_pk)
        if run is None:
            raise KeyError(f"Pipeline run not found: {pipeline_run_pk}")
        if run.status in {"COMPLETED", "COMPLETED_WITH_HELD_SECTIONS"}:
            return PipelineReport(run=run, steps=tuple(self.repository.list_pipeline_step_runs(pipeline_run_pk)))
        return self._drive(pipeline_run_pk, stop_after=stop_after)

    def _context_from_steps(self, steps: list[PipelineStepRun]) -> dict[str, str]:
        context: dict[str, str] = {}
        key_by_step = {
            "CANONICAL_TRANSCRIPT": "canonical_pk",
            "ATOMIC_CLAIMS": "claim_run_pk",
            "CONCEPT_GROUPING": "grouping_run_pk",
            "NOTE_SYNTHESIS": "note_run_pk",
            "NOTE_VERIFICATION": "verification_run_pk",
            "VERIFICATION_RESOLUTION": "resolution_run_pk",
            "TARGETED_REVERIFICATION": "resolved_note_run_pk",
            "LECTURE_PUBLICATION": "published_note_pk",
            "CONCEPT_GRAPH_BUILD": "graph_run_pk",
        }
        for step in steps:
            key = key_by_step.get(step.step_name)
            if key and step.output_pk:
                context[key] = step.output_pk
            try:
                metadata = json.loads(step.output_metadata_json or "{}")
            except Exception:
                metadata = {}
            if isinstance(metadata, dict):
                for meta_key, meta_value in metadata.items():
                    if meta_value is not None:
                        context[str(meta_key)] = str(meta_value)
        return context

    def _drive(self, pipeline_run_pk: str, *, stop_after: str | None) -> PipelineReport:
        if stop_after is not None and stop_after not in PIPELINE_STEPS:
            raise ValueError(f"Unknown --stop-after step: {stop_after}")
        run = self.repository.get_pipeline_run(pipeline_run_pk)
        assert run is not None
        self.repository.update_pipeline_run_status(pipeline_run_pk, status="RUNNING")
        steps = self.repository.list_pipeline_step_runs(pipeline_run_pk)
        context = self._context_from_steps(steps)

        for step in steps:
            if step.status in {"COMPLETED", "REUSED", "SKIPPED"}:
                if stop_after == step.step_name:
                    break
                continue
            self.repository.start_pipeline_step(step.pipeline_step_run_pk)
            try:
                outcome = self.executor.execute(step.step_name, context=context)
            except Exception as exc:
                self.repository.finish_pipeline_step(
                    step.pipeline_step_run_pk, status="FAILED",
                    error_code=exc.__class__.__name__, error_message=str(exc),
                )
                self.repository.update_pipeline_run_status(
                    pipeline_run_pk, status="FAILED",
                    last_error_code=exc.__class__.__name__, last_error_message=str(exc),
                )
                raise

            self.repository.finish_pipeline_step(
                step.pipeline_step_run_pk,
                status=outcome.status,
                output_kind=outcome.output_kind,
                output_pk=outcome.output_pk,
                output_sha256=outcome.output_sha256,
                output_metadata_json=json.dumps(outcome.values or {}, ensure_ascii=False, sort_keys=True),
                reused=outcome.reused,
                provider_call_count=outcome.provider_call_count,
                detail=outcome.detail,
            )
            if outcome.values:
                context.update({k: str(v) for k, v in outcome.values.items()})
            elif outcome.output_pk:
                # Resume reconstructs the canonical keys from persisted step output.
                context.update(self._context_from_steps(self.repository.list_pipeline_step_runs(pipeline_run_pk)))

            if outcome.status == "WAITING_FOR_REVIEW":
                self.repository.update_pipeline_run_status(pipeline_run_pk, status="WAITING_FOR_REVIEW")
                break
            if outcome.status == "BLOCKED":
                self.repository.update_pipeline_run_status(pipeline_run_pk, status="BLOCKED")
                break
            if stop_after == step.step_name:
                break
        else:
            final_status = "COMPLETED_WITH_HELD_SECTIONS" if context.get("final_status") == "READY_WITH_HELD_SECTIONS" else "COMPLETED"
            self.repository.update_pipeline_run_status(pipeline_run_pk, status=final_status, completed=True)

        run = self.repository.get_pipeline_run(pipeline_run_pk)
        assert run is not None
        return PipelineReport(run=run, steps=tuple(self.repository.list_pipeline_step_runs(pipeline_run_pk)))
