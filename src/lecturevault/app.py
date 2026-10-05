from __future__ import annotations

import argparse
import csv
from datetime import date
import json
from pathlib import Path
import logging
import sys
import time

from lecturevault.audio.importer import ExternalAudioImporter
from lecturevault.audio.processor import AudioProcessor
from lecturevault.config import (
    ensure_runtime_directories,
    load_app_config,
    load_courses_config,
)
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.logging_config import configure_logging
from lecturevault.maintenance.purge import LecturePurgeService
from lecturevault.lexicon.processor import CourseLexiconProcessor
from lecturevault.lexicon.router import LexiconRouter
from lecturevault.lexicon.semantic_router import OpenAISemanticLexiconRouter
from lecturevault.knowledge.extraction import (
    AtomicClaimExtractionProcessor,
    OpenAIAtomicClaimExtractor,
)
from lecturevault.knowledge.grouping import (
    ConceptGroupingProcessor,
    OpenAIConceptGrouper,
)
from lecturevault.notes.synthesis import (
    BilingualNoteSynthesisProcessor,
    OpenAINoteSynthesizer,
)
from lecturevault.verification.semantic import (
    IndependentSemanticVerificationProcessor,
    OpenAIConceptVerifier,
)
from lecturevault.verification.resolution import (
    VerificationResolutionPlanner,
    TargetedResolutionReverifier,
)
from lecturevault.publication.obsidian import ObsidianPublisher
from lecturevault.publication.concepts import ConceptGraphPublisher
from lecturevault.knowledge_graph import ConceptGraphBuilder, OpenAIRelationExtractor
from lecturevault.pipeline.orchestrator import (
    PIPELINE_STEPS,
    PipelineOrchestrator,
)
from lecturevault.search.corpus import SearchCorpusBuilder
from lecturevault.search.retrieval import SearchRetriever
from lecturevault.qa.backend import OpenAIGroundedQABackend
from lecturevault.qa.service import GroundedQAService
from lecturevault.qa.store import GroundedQAStore
from lecturevault.qa.conversation import ConversationalQAService, QASessionStore
from lecturevault.pipeline.factory import create_default_pipeline_executor
from lecturevault.recorder.audio_engine import RecordingConfig
from lecturevault.recorder.device_manager import DeviceManager
from lecturevault.recorder.markers import MarkerType
from lecturevault.recorder.recording_service import RecordingService
from lecturevault.resources.processor import ResourceIngestionProcessor
from lecturevault.resources.binding import LectureResourceBindingService
from lecturevault.stt.openai_transcribe import OpenAITranscribeBackend
from lecturevault.stt.processor import TranscriptionProcessor
from lecturevault.transcript.ambiguity import TechnicalAmbiguityDetector
from lecturevault.transcript.resolver import AmbiguityResolutionProcessor, OpenAIAmbiguityResolver
from lecturevault.transcript.review import TranscriptReviewService
from lecturevault.transcript.golden import GoldenTranscriptMaterializer
from lecturevault.transcript.canonical import (
    CanonicalTranscriptMaterializer,
    classify_canonical_version,
)
from lecturevault.evaluation.benchmark import BenchmarkEvaluator, BenchmarkService
from lecturevault.visual.processor import VisualGroundingProcessor
from lecturevault.visual.analysis_processor import VisualAnalysisProcessor


LOGGER = logging.getLogger(__name__)


def _configure_cli_stdio_utf8() -> None:
    """Use UTF-8 for CLI text so Windows legacy code pages cannot reject valid output."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="strict")


def bootstrap(app_config_path: str, courses_config_path: str):
    app_config = load_app_config(app_config_path)
    try:
        from dotenv import load_dotenv
        load_dotenv(app_config.paths.project_root / ".env", override=False)
    except ImportError:
        pass
    courses = load_courses_config(courses_config_path)
    ensure_runtime_directories(app_config, courses)
    configure_logging(app_config)
    initialize_database(app_config.paths.db_path)

    repo = LectureVaultRepository(app_config.paths.db_path)
    stored = [repo.ensure_course(course) for course in courses]
    return app_config, stored, repo


def bootstrap_read_only(app_config_path: str, courses_config_path: str):
    """Load CLI configuration without mutating the database or runtime state.

    Read-only commands must not call ``initialize_database`` or ``ensure_course``:
    both are intentionally write-capable bootstrap operations.
    """
    app_config = load_app_config(app_config_path)
    try:
        from dotenv import load_dotenv
        load_dotenv(app_config.paths.project_root / ".env", override=False)
    except ImportError:
        pass
    courses = load_courses_config(courses_config_path)
    configure_logging(app_config)
    repo = LectureVaultRepository(app_config.paths.db_path)
    return app_config, courses, repo


def cmd_init(args: argparse.Namespace) -> int:
    app_config, courses, _ = bootstrap(args.config, args.courses)
    print(f"LectureVault initialized: {app_config.paths.project_root}")
    print(f"Database: {app_config.paths.db_path}")
    for course in courses:
        print(f"Course: {course.course_code}/{course.term} - {course.name_en}")
    return 0


def cmd_create_lecture(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    lecture, job = repo.create_lecture(
        course_code=args.course,
        term=args.term,
        lecture_sequence=args.sequence,
        lecture_date=date.fromisoformat(args.date),
    )
    print(f"lecture_id={lecture.lecture_id}")
    print(f"lecture_pk={lecture.lecture_pk}")
    if job:
        print(f"job_pk={job.job_pk}")
        print(f"job_state={job.state}")
    return 0


def cmd_list_courses(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    for course in repo.list_courses():
        print(f"{course.course_code}\t{course.term}\t{course.name_en}\t{course.professor_id}")
    return 0


def cmd_list_input_devices(args: argparse.Namespace) -> int:
    bootstrap(args.config, args.courses)
    manager = DeviceManager()
    devices = manager.list_input_devices()
    if not devices:
        print("No input-capable microphone devices found.")
        return 2
    print("ID\tDEFAULT\tCHANNELS\tSAMPLE_RATE\tHOST_API\tNAME")
    for device in devices:
        default = "*" if device.is_default else ""
        print(
            f"{device.device_id}\t{default}\t{device.max_input_channels}\t"
            f"{device.default_sample_rate:.0f}\t{device.hostapi}\t{device.name}"
        )
    return 0


def cmd_probe_input_devices(args: argparse.Namespace) -> int:
    bootstrap(args.config, args.courses)
    manager = DeviceManager()
    probes = manager.list_probed_input_devices(requested_sample_rate=args.sample_rate)
    if not probes:
        print("No input-capable microphone devices found.")
        return 2
    print("ID\tRECOMMENDED\tDEFAULT\tUSABLE\tRATE\tHOST_API\tNAME\tERROR")
    for probe in probes:
        device = probe.device
        recommended = "*" if probe.recommended else ""
        default = "*" if device.is_default else ""
        usable = "YES" if probe.usable else "NO"
        rate = str(probe.sample_rate or "")
        error = probe.error or ""
        print(
            f"{device.device_id}\t{recommended}\t{default}\t{usable}\t{rate}\t"
            f"{device.hostapi}\t{device.name}\t{error}"
        )
    return 0 if any(probe.usable for probe in probes) else 2


def cmd_gui(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    courses = load_courses_config(args.courses)
    from lecturevault.recorder.recorder_gui import run_recorder_gui

    return run_recorder_gui(
        app_config=app_config,
        courses=courses,
        repository=repo,
    )

def cmd_review_console(args: argparse.Namespace) -> int:
    # Opening the review UI is read-only with respect to the LectureVault DB/Vault.
    # Schema initialization and course upserts remain explicit `lecturevault init` /
    # pipeline responsibilities rather than a window-open side effect.
    app_config = load_app_config(args.config)
    try:
        from dotenv import load_dotenv
        load_dotenv(app_config.paths.project_root / ".env", override=False)
    except ImportError:
        pass
    if not app_config.paths.db_path.is_file():
        raise FileNotFoundError(
            f"LectureVault database does not exist: {app_config.paths.db_path}. Run `lecturevault init` first."
        )
    configure_logging(app_config)
    repo = LectureVaultRepository(app_config.paths.db_path)
    courses = tuple(load_courses_config(args.courses))
    vault_path = Path(args.vault_path).expanduser() if args.vault_path else app_config.obsidian.vault_path
    lecture_notes_dir = args.lecture_notes_dir or app_config.obsidian.lecture_notes_dir
    concepts_dir = args.concepts_dir or f"{lecture_notes_dir}/Concepts"
    from lecturevault.review_console.service import ReviewConsoleService
    from lecturevault.review_console.window import run_review_console

    service = ReviewConsoleService(
        app_config=app_config,
        course_configs=courses,
        repository=repo,
        vault_path=vault_path,
        lecture_notes_dir=lecture_notes_dir,
        concepts_dir=concepts_dir,
    )
    return run_review_console(service=service, initial_lecture_id=args.lecture_id)


def _start_recording_service(args: argparse.Namespace):
    app_config, _, repo = bootstrap(args.config, args.courses)
    manager = DeviceManager()
    device, settings = manager.resolve_recording_settings(
        selector=args.device,
        requested_sample_rate=args.sample_rate,
        channels=1,
        dtype="int16",
    )
    print(f"input_device={device.device_id}:{device.name}")
    print(f"sample_rate={settings.sample_rate}")
    print("channels=1")
    print("format=WAV/PCM16")

    service = RecordingService(app_config=app_config, repository=repo)
    service.start(
        lecture_id=args.lecture_id,
        recording_config=RecordingConfig(
            sample_rate=settings.sample_rate,
            channels=1,
            dtype="int16",
            sample_width_bytes=2,
            blocksize=args.blocksize,
            device_id=settings.device_id,
        ),
        allow_retry=args.retry,
    )
    return service


def _print_finalized(finalized) -> None:
    print(f"recording_path={finalized.recording.master_audio_path}")
    print(f"duration_sec={finalized.recording.duration_sec:.3f}")
    print(f"sha256={finalized.recording.sha256}")
    print(f"job_state={finalized.job.state}")


def cmd_record(args: argparse.Namespace) -> int:
    service = _start_recording_service(args)
    print("Recording started.")

    try:
        if args.duration is not None:
            if args.duration <= 0:
                raise ValueError("--duration must be > 0")
            deadline = time.monotonic() + args.duration
            while time.monotonic() < deadline:
                time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))
            finalized = service.stop()
            _print_finalized(finalized)
            return 0

        print("Commands: p=pause, r=resume, i=IMPORTANT, u=UNCLEAR, e=EXAM, s=stop")
        while True:
            command = input("record> ").strip().lower()
            if command == "p":
                service.pause()
                print(f"paused_at={service.position_sec:.3f}s")
            elif command == "r":
                service.resume()
                print(f"resumed_at={service.position_sec:.3f}s")
            elif command in {"i", "u", "e"}:
                marker_type = {
                    "i": MarkerType.IMPORTANT,
                    "u": MarkerType.UNCLEAR,
                    "e": MarkerType.EXAM,
                }[command]
                marker = service.add_marker(marker_type)
                print(f"marker={marker.marker_type}@{marker.timestamp_sec:.3f}s")
            elif command == "s":
                finalized = service.stop()
                _print_finalized(finalized)
                return 0
            elif command:
                print("Unknown command. Use p/r/i/u/e/s.")
    except KeyboardInterrupt:
        print("\nCtrl+C received; finalizing captured audio safely...")
        finalized = service.stop()
        _print_finalized(finalized)
        return 0
    except Exception:
        try:
            partial = service.abort(reason="record_command_failed")
            if partial:
                print(f"partial_audio={partial}", file=sys.stderr)
        except Exception:
            LOGGER.exception("Failed while aborting recorder")
        raise



def cmd_process_audio(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    processor = AudioProcessor(app_config=app_config, repository=repo)
    result = processor.process(
        lecture_id=args.lecture_id,
        retry=args.retry,
        materialize_chunks=not args.no_materialize_chunks,
    )
    print(f"lecture_id={result.lecture_id}")
    print(f"job_state={result.job.state}")
    print(f"reused={str(result.reused).lower()}")
    print(f"quality_status={result.quality.status}")
    print(f"overall_rms_dbfs={result.quality.overall_rms_dbfs:.3f}")
    print(f"peak_dbfs={result.quality.peak_dbfs:.3f}")
    print(f"speech_ratio={result.vad.speech_ratio:.6f}")
    print(f"speech_intervals={len(result.vad.intervals)}")
    print(f"chunk_count={len(result.chunks.chunks)}")
    print(f"manifest_path={result.manifest_path}")
    for warning in result.quality.warnings:
        print(f"quality_warning={warning}")
    return 0


def _build_audio_importer(app_config, repo) -> ExternalAudioImporter:
    processor = AudioProcessor(app_config=app_config, repository=repo)
    return ExternalAudioImporter(
        app_config=app_config,
        repository=repo,
        audio_processor=processor,
    )


def _print_import_result(result) -> None:
    print(f"lecture_id={result.lecture.lecture_id}")
    print(f"job_state={result.job.state}")
    print(f"source_type={result.recording_source.source_type}")
    print(f"source_format={result.source_format}")
    print(f"source_sha256={result.source_sha256}")
    print(f"source_copy_path={result.source_copy_path}")
    print(f"master_audio_path={result.master_audio_path}")
    if result.audio_processing is not None:
        print(f"quality_status={result.audio_processing.quality.status}")
        print(f"speech_ratio={result.audio_processing.vad.speech_ratio:.6f}")
        print(f"chunk_count={len(result.audio_processing.chunks.chunks)}")
    if result.processing_error:
        print(f"processing_error={result.processing_error}")


def cmd_import_audio(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    importer = _build_audio_importer(app_config, repo)
    result = importer.import_audio(
        source_path=args.file,
        course_code=args.course,
        term=args.term,
        lecture_sequence=args.sequence,
        lecture_date=date.fromisoformat(args.date),
        process_audio=not args.no_process_audio,
    )
    _print_import_result(result)
    return 0


def cmd_import_audio_batch(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    importer = _build_audio_importer(app_config, repo)
    manifest_path = Path(args.manifest).expanduser().resolve()
    if not manifest_path.exists():
        raise FileNotFoundError(f"Batch manifest not found: {manifest_path}")

    successes = 0
    failures = 0
    with manifest_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"file", "course", "term", "date", "sequence"}
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise ValueError(
                "Batch manifest missing columns: " + ", ".join(sorted(missing))
            )
        for row_number, row in enumerate(reader, start=2):
            try:
                raw_path = Path(row["file"]).expanduser()
                source_path = (manifest_path.parent / raw_path).resolve() if not raw_path.is_absolute() else raw_path.resolve()
                result = importer.import_audio(
                    source_path=source_path,
                    course_code=row["course"],
                    term=row["term"],
                    lecture_sequence=int(row["sequence"]),
                    lecture_date=date.fromisoformat(row["date"]),
                    process_audio=not args.no_process_audio,
                )
                successes += 1
                print(f"row={row_number} status=IMPORTED lecture_id={result.lecture.lecture_id} file={source_path}")
            except Exception as exc:
                failures += 1
                print(f"row={row_number} status=FAILED file={row.get('file', '')} error={exc}", file=sys.stderr)
                if not args.continue_on_error:
                    raise
    print(f"batch_imported={successes}")
    print(f"batch_failed={failures}")
    return 0 if failures == 0 else 2


def cmd_transcribe(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    course_configs = load_courses_config(args.courses)
    if app_config.transcription.provider.lower() != "openai":
        raise ValueError(
            f"Stage 4 currently implements provider=openai; got {app_config.transcription.provider}"
        )
    backend = OpenAITranscribeBackend(
        model=args.model or app_config.transcription.model,
        api_key_env=app_config.transcription.api_key_env,
        timeout_sec=app_config.transcription.timeout_sec,
        max_retries=app_config.transcription.max_retries,
    )
    processor = TranscriptionProcessor(
        app_config=app_config,
        repository=repo,
        backend=backend,
        course_configs=course_configs,
    )
    manual_keywords = list(args.keyword or ())
    auto_keywords: tuple[str, ...] = ()
    if getattr(args, "auto_keywords", False):
        lecture = repo.get_lecture(args.lecture_id)
        if lecture is None:
            raise KeyError(f"Lecture not found: {args.lecture_id}")
        course = repo.get_course_by_pk(lecture.course_pk)
        if course is None:
            raise KeyError(f"Course not found for lecture: {args.lecture_id}")
        router = LexiconRouter(repository=repo, course_configs=course_configs)
        selections = router.select(
            course_code=course.course_code,
            term=course.term,
            lecture_id=args.lecture_id,
            limit=max(getattr(args, "keyword_limit", 40), 0),
        )
        auto_keywords = router.keyword_strings(
            selections,
            limit=max(getattr(args, "keyword_limit", 40), 0),
            include_aliases=True,
        )
    merged_keywords = tuple(dict.fromkeys([*manual_keywords, *auto_keywords]))
    result = processor.process(
        lecture_id=args.lecture_id,
        retry=args.retry,
        keywords=merged_keywords,
    )
    print(f"lecture_id={result.lecture_id}")
    print(f"job_state={result.job.state}")
    print(f"reused={str(result.reused).lower()}")
    print(f"provider={backend.provider}")
    print(f"model={backend.model}")
    print(f"chunk_count={result.chunk_count}")
    print(f"api_chunk_count={result.api_chunk_count}")
    print(f"cached_chunk_count={result.cached_chunk_count}")
    print(f"language={result.language_summary.get('overall', 'unknown')}")
    print(f"estimated_cost_usd={result.estimated_cost_usd:.6f}")
    if getattr(args, "auto_keywords", False):
        print(f"auto_keyword_count={len(auto_keywords)}")
    print(f"raw_transcript_json={result.json_path}")
    print(f"raw_transcript_text={result.text_path}")
    return 0


def cmd_show_transcript(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    lecture = repo.get_lecture(args.lecture_id)
    if lecture is None:
        raise KeyError(f"Lecture not found: {args.lecture_id}")
    segments = repo.list_transcript_segments(
        lecture_pk=lecture.lecture_pk,
        transcript_level="RAW",
    )
    if not segments:
        print("raw_transcript=None")
        return 0
    print(f"lecture_id={lecture.lecture_id}")
    print(f"segment_count={len(segments)}")
    for segment in segments:
        preview = " ".join(segment.text.split())
        if len(preview) > args.preview_chars:
            preview = preview[: args.preview_chars - 1] + "…"
        print(
            f"segment={segment.segment_id} "
            f"range={segment.start_sec:.3f}-{segment.end_sec:.3f}s "
            f"language={segment.language or 'unknown'} text={preview}"
        )
    return 0



def cmd_ingest_resources(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    courses = load_courses_config(args.courses)
    processor = ResourceIngestionProcessor(
        app_config=app_config,
        repository=repo,
        courses=courses,
    )
    result = processor.ingest(
        course_code=args.course,
        term=args.term,
        force=args.force,
        fail_fast=args.fail_fast,
    )
    print(f"course={result.course_code}/{result.term}")
    print(f"resource_count={result.item_count}")
    print(f"parsed_count={result.parsed_count}")
    print(f"reused_count={result.reused_count}")
    print(f"failed_count={result.failed_count}")
    print(f"skipped_count={result.skipped_count}")
    print(f"manifest_path={result.manifest_path}")
    for item in result.items:
        warnings = ";".join(item.warnings) if item.warnings else ""
        print(
            f"resource={item.resource_type}|{item.display_name}|status={item.parse_status}|"
            f"blocks={item.block_count}|reused={str(item.reused).lower()}|"
            f"resource_pk={item.resource_pk}|warnings={warnings}"
        )
    return 0 if result.failed_count == 0 else 2


def cmd_list_resources(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    course = repo.get_course(args.course, args.term)
    if course is None:
        raise KeyError(f"Course not found: {args.course}/{args.term}")
    resources = repo.list_resources_for_course(course.course_pk)
    if not resources:
        print("No resources registered.")
        return 0
    print("RESOURCE_PK\tTYPE\tSTATUS\tFILE\tSHA256")
    for resource in resources:
        digest = (resource.sha256 or "")[:12]
        print(
            f"{resource.resource_pk}\t{resource.resource_type}\t"
            f"{resource.parse_status or ''}\t{resource.file_name or resource.file_path_or_url}\t{digest}"
        )
    return 0


def cmd_show_resource(args: argparse.Namespace) -> int:
    import json

    _, _, repo = bootstrap(args.config, args.courses)
    resource = repo.get_resource(args.resource_pk)
    if resource is None:
        raise KeyError(f"Resource not found: {args.resource_pk}")
    version = repo.get_latest_resource_version(resource.resource_pk)
    blocks = repo.list_resource_blocks(resource_pk=resource.resource_pk)
    print(f"resource_pk={resource.resource_pk}")
    print(f"resource_type={resource.resource_type}")
    print(f"source={resource.file_path_or_url}")
    print(f"file_name={resource.file_name}")
    print(f"parse_status={resource.parse_status}")
    print(f"sha256={resource.sha256}")
    if version:
        print(f"version_pk={version.version_pk}")
        print(f"parser={version.parser_name}/{version.parser_version}")
        print(f"parsed_artifact_path={version.parsed_artifact_path}")
        print(f"warning_count={version.warning_count}")
    print(f"block_count={len(blocks)}")
    for block in blocks[: args.max_blocks]:
        locator = json.loads(block.locator_json)
        preview = " ".join(block.text.split())
        if len(preview) > args.preview_chars:
            preview = preview[: args.preview_chars - 1] + "…"
        print(
            f"block={block.block_id} type={block.block_type} "
            f"locator={json.dumps(locator, ensure_ascii=False, sort_keys=True)} text={preview}"
        )
    if len(blocks) > args.max_blocks:
        print(f"blocks_omitted={len(blocks) - args.max_blocks}")
    return 0

def cmd_ground_visuals(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    courses = load_courses_config(args.courses)
    processor = VisualGroundingProcessor(
        app_config=app_config,
        repository=repo,
        courses=courses,
    )
    result = processor.ground(
        course_code=args.course,
        term=args.term,
        resource_pk=args.resource_pk,
        force=args.force,
        fail_fast=args.fail_fast,
    )
    print(f"course={result.course_code}/{result.term}")
    print(f"resource_count={result.resource_count}")
    print(f"visual_count={result.visual_count}")
    print(f"critical_count={result.critical_count}")
    print(f"relevant_count={result.relevant_count}")
    print(f"reused_count={result.reused_count}")
    print(f"failed_count={result.failed_count}")
    print(f"manifest_path={result.manifest_path}")
    for item in result.items:
        warnings = ";".join(item.warnings) if item.warnings else ""
        print(
            f"visual_resource={item.resource_type}|{item.display_name}|status={item.status}|"
            f"visuals={item.visual_count}|critical={item.critical_count}|relevant={item.relevant_count}|"
            f"reused={str(item.reused).lower()}|renderer={item.renderer or ''}|"
            f"resource_pk={item.resource_pk}|warnings={warnings}"
        )
    return 0 if result.failed_count == 0 else 2


def cmd_list_visuals(args: argparse.Namespace) -> int:
    import json

    _, _, repo = bootstrap(args.config, args.courses)
    resource = repo.get_resource(args.resource_pk)
    if resource is None:
        raise KeyError(f"Resource not found: {args.resource_pk}")
    visuals = repo.list_resource_visuals(resource_pk=args.resource_pk)
    if not visuals:
        print("No rendered visuals registered.")
        return 0
    print("VISUAL_PK\tVISUAL_ID\tIMPORTANCE\tSIZE\tLOCATOR\tIMAGE")
    for item in visuals:
        locator = json.loads(item.locator_json)
        print(
            f"{item.visual_pk}\t{item.visual_id}\t{item.importance}\t"
            f"{item.width_px}x{item.height_px}\t"
            f"{json.dumps(locator, ensure_ascii=False, sort_keys=True)}\t{item.image_path}"
        )
    return 0


def cmd_analyze_visuals(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    processor = VisualAnalysisProcessor(app_config=load_app_config(args.config), repository=repo)
    results = processor.analyze_resource(
        resource_pk=args.resource_pk,
        min_importance=args.min_importance,
        force=args.force,
        max_visuals=args.max_visuals,
    )
    print(f"resource_pk={args.resource_pk}")
    print(f"analysis_count={len(results)}")
    print(f"reused_count={sum(item.reused for item in results)}")
    print(f"recorded_estimated_cost_usd={sum(item.estimated_cost_usd for item in results):.6f}")
    print(f"new_estimated_cost_usd={sum(item.estimated_cost_usd for item in results if not item.reused):.6f}")
    for item in results:
        summary = " ".join(str(item.output.get("summary", "")).split())
        if len(summary) > args.preview_chars:
            summary = summary[: args.preview_chars - 1] + "…"
        print(
            f"analysis={item.visual_id}|model={item.model}|reused={str(item.reused).lower()}|"
            f"cost_usd={item.estimated_cost_usd:.6f}|summary={summary}"
        )
    return 0


def cmd_show_visual(args: argparse.Namespace) -> int:
    import json

    _, _, repo = bootstrap(args.config, args.courses)
    visual = repo.get_resource_visual(args.visual_pk)
    if visual is None:
        raise KeyError(f"Visual not found: {args.visual_pk}")
    print(f"visual_pk={visual.visual_pk}")
    print(f"resource_pk={visual.resource_pk}")
    print(f"visual_id={visual.visual_id}")
    print(f"locator={visual.locator_json}")
    print(f"importance={visual.importance}")
    print(f"renderer={visual.renderer}")
    print(f"image_path={visual.image_path}")
    print(f"image_sha256={visual.image_sha256}")
    print(f"size={visual.width_px}x{visual.height_px}")
    print(f"features={visual.features_json}")
    analyses = repo.list_resource_visual_analyses(visual.visual_pk)
    print(f"analysis_count={len(analyses)}")
    for analysis in analyses:
        payload = json.loads(analysis.output_json)
        summary = " ".join(str(payload.get("summary", "")).split())
        if len(summary) > args.preview_chars:
            summary = summary[: args.preview_chars - 1] + "…"
        print(
            f"analysis={analysis.analysis_pk}|provider={analysis.provider}|model={analysis.model}|"
            f"status={analysis.status}|cost_usd={analysis.estimated_cost:.6f}|summary={summary}"
        )
    return 0



def cmd_build_lexicon(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    course_configs = load_courses_config(args.courses)
    processor = CourseLexiconProcessor(
        app_config=app_config,
        repository=repo,
        courses=course_configs,
    )
    result = processor.build(
        course_code=args.course,
        term=args.term,
        force=args.force,
    )
    print(f"course={result.course_code}/{result.term}")
    print(f"build_pk={result.build_pk}")
    print(f"reused={str(result.reused).lower()}")
    print(f"extractor_version={result.extractor_version}")
    print(f"term_count={result.term_count}")
    print(f"alias_count={result.alias_count}")
    print(f"evidence_count={result.evidence_count}")
    print(f"visual_analysis_count={result.visual_analysis_count}")
    print(f"input_hash={result.input_hash}")
    print(f"artifact_path={result.artifact_path}")
    return 0


def cmd_list_lexicon(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    course = repo.get_course(args.course, args.term)
    if course is None:
        raise KeyError(f"Course not found: {args.course}/{args.term}")
    build = repo.get_latest_course_lexicon_build(course.course_pk)
    if build is None:
        print("course_lexicon=None")
        return 0
    terms = repo.list_course_lexicon_terms(
        course_pk=course.course_pk,
        build_pk=build.build_pk,
        min_score=args.min_score,
        limit=args.limit,
    )
    print(f"course={course.course_code}/{course.term}")
    print(f"build_pk={build.build_pk}")
    print(f"term_count={len(terms)}")
    print("TERM_PK\tSCORE\tTYPE\tOCC\tRESOURCES\tVISUAL\tCANONICAL\tALIASES")
    for term in terms:
        aliases = [item.alias for item in repo.list_course_lexicon_aliases(term.term_pk)]
        print(
            f"{term.term_pk}\t{term.score:.3f}\t{term.term_type}\t{term.occurrence_count}\t"
            f"{term.resource_count}\t{term.visual_support_count}\t{term.canonical_term}\t"
            f"{', '.join(aliases)}"
        )
    return 0


def cmd_show_lexicon_term(args: argparse.Namespace) -> int:
    import json

    _, _, repo = bootstrap(args.config, args.courses)
    term = repo.get_course_lexicon_term(args.term_pk)
    if term is None:
        raise KeyError(f"Lexicon term not found: {args.term_pk}")
    aliases = repo.list_course_lexicon_aliases(term.term_pk)
    evidence = repo.list_course_lexicon_evidence(term.term_pk)
    print(f"term_pk={term.term_pk}")
    print(f"canonical={term.canonical_term}")
    print(f"normalized={term.normalized_term}")
    print(f"type={term.term_type}")
    print(f"score={term.score:.6f}")
    print(f"occurrence_count={term.occurrence_count}")
    print(f"resource_count={term.resource_count}")
    print(f"visual_support_count={term.visual_support_count}")
    print(f"aliases={', '.join(item.alias for item in aliases)}")
    print(f"evidence_count={len(evidence)}")
    for item in evidence[: max(0, args.max_evidence)]:
        locator = json.loads(item.locator_json or "{}")
        print(
            f"evidence={item.source_type}|resource={item.resource_name or ''}|"
            f"locator={json.dumps(locator, ensure_ascii=False, sort_keys=True)}|"
            f"weight={item.weight:.3f}|matched={item.matched_text}"
        )
    return 0


def cmd_lexicon_keywords(args: argparse.Namespace) -> int:
    import json
    from dataclasses import asdict

    app_config, _, repo = bootstrap(args.config, args.courses)
    course_configs = load_courses_config(args.courses)
    semantic_mode = getattr(args, "semantic_router", "auto")
    semantic_requested = (
        semantic_mode == "llm"
        or (semantic_mode == "auto" and app_config.semantic_routing.enabled_by_default)
    )
    semantic_backend = None
    if semantic_requested:
        if app_config.semantic_routing.provider.lower() != "openai":
            raise ValueError(
                "Stage 6.2 currently implements semantic_routing.provider=openai; "
                f"got {app_config.semantic_routing.provider}"
            )
        semantic_backend = OpenAISemanticLexiconRouter(
            config=app_config.semantic_routing,
            cache_dir=app_config.paths.data_dir / "lexicon" / "semantic_routing",
        )
    router = LexiconRouter(
        repository=repo, course_configs=course_configs, semantic_router=semantic_backend
    )
    selections = router.select(
        course_code=args.course, term=args.term, lecture_id=args.lecture_id,
        query=args.query, limit=args.limit, semantic=semantic_requested,
        semantic_force=getattr(args, "semantic_force", False),
        semantic_strict=getattr(args, "semantic_strict", False),
    )
    emissions = router.keyword_emissions(
        selections, limit=args.keyword_limit, include_aliases=not args.no_aliases,
    )
    report = router.last_report
    report.update(
        keyword_limit=max(0, args.keyword_limit), selection_count=len(selections),
        keyword_count=len(emissions), include_aliases=not args.no_aliases,
        emitted_canonical_count=sum(e.kind == "canonical" for e in emissions),
        emitted_alias_count=sum(e.kind == "alias" for e in emissions),
        emissions=[asdict(e) for e in emissions],
    )
    by_term = {item.term_pk: [e.value for e in emissions if e.term_pk == item.term_pk] for item in selections}
    for row in report["decisions"]:
        row["emitted_keywords"] = by_term.get(row["term_pk"], [])
        for alias in row["alias_decisions"]:
            if not alias["eligible"]:
                alias["emission_status"] = "REJECTED_ALIAS"
            elif alias["alias"] in row["emitted_keywords"]:
                alias["emission_status"] = "EMITTED"
            elif row["status"] != "SELECTED":
                alias["emission_status"] = "PARENT_NOT_SELECTED"
            elif args.no_aliases:
                alias["emission_status"] = "ALIASES_DISABLED"
            else:
                alias["emission_status"] = "BUDGET_OR_DUPLICATE"
    print(f"course={args.course.upper()}/{args.term}")
    if args.lecture_id:
        print(f"lecture_id={args.lecture_id}")
    for key in ("build_pk", "extractor_version", "routing_policy_version", "candidate_count",
                "selection_count", "keyword_count", "emitted_canonical_count",
                "emitted_alias_count", "ranking_policy", "keyword_policy"):
        print(f"{key}={report[key]}")
    print(f"quality_policy_version={report['quality_policy']['version']}")
    print(f"primary_binding_count={len(report['primary_bindings'])}")
    semantic_report = report.get("semantic_router", {})
    print(f"semantic_router_requested={str(bool(semantic_report.get('requested'))).lower()}")
    print(f"semantic_router_used={str(bool(semantic_report.get('used'))).lower()}")
    if semantic_report.get("used"):
        print(f"semantic_model={semantic_report.get('model')}")
        print(f"semantic_policy_version={semantic_report.get('policy_version')}")
        print(f"semantic_prompt_version={semantic_report.get('prompt_version')}")
        print(f"semantic_emission_policy={report.get('semantic_emission_policy')}")
        print(f"semantic_evidence_policy={report.get('semantic_evidence_policy')}")
        print(f"semantic_cache_hit={str(bool(semantic_report.get('cache_hit'))).lower()}")
        print(f"semantic_evaluated_candidate_count={semantic_report.get('evaluated_candidate_count')}")
        if semantic_report.get("input_tokens") is not None:
            print(f"semantic_input_tokens={semantic_report.get('input_tokens')}")
        if semantic_report.get("output_tokens") is not None:
            print(f"semantic_output_tokens={semantic_report.get('output_tokens')}")
        if semantic_report.get("estimated_cost_usd") is not None:
            print(f"semantic_estimated_cost_usd={float(semantic_report.get('estimated_cost_usd')):.6f}")
        if semantic_report.get("cached_source_estimated_cost_usd") is not None:
            print(
                "semantic_cached_source_estimated_cost_usd="
                f"{float(semantic_report.get('cached_source_estimated_cost_usd')):.6f}"
            )
        print(f"semantic_cache_path={semantic_report.get('cache_path')}")
    for status, count in sorted(report["counts"].items()):
        print(f"audit_count={status}|count={count}")
    for warning in report["warnings"]:
        print(f"warning={warning}")
    for rank, item in enumerate(selections, start=1):
        emitted = ";".join(by_term[item.term_pk])
        semantic_label = item.semantic_relevance or "-"
        print(
            f"selection={rank}|priority={','.join(map(str, item.priority_tier))}|"
            f"semantic={semantic_label}|score={item.selection_score:.3f}|canonical={item.canonical_term}|"
            f"aliases={','.join(item.aliases)}|emitted={emitted}|reasons={','.join(item.reasons)}"
        )
    for emission in emissions:
        print(f"keyword={emission.value}")
    if getattr(args, "audit", False):
        for row in report["decisions"]:
            print(f"audit={row['status']}|canonical={row['canonical']}|"
                  f"reasons={','.join(row['quality_reasons'])}")
            for alias in row["alias_decisions"]:
                print(f"alias_audit={row['canonical']}|alias={alias['alias']}|"
                      f"eligible={str(alias['eligible']).lower()}|reason={alias['reason']}|"
                      f"emission={alias['emission_status']}")
    if getattr(args, "audit_json", None):
        path = Path(args.audit_json).expanduser().resolve()
        # An audit export must never overwrite a previous report or a user file.
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        print(f"audit_json={path}")
    return 0


def _resource_binding_service(args: argparse.Namespace, app_config, repo) -> LectureResourceBindingService:
    return LectureResourceBindingService(
        app_config=app_config,
        repository=repo,
        courses=load_courses_config(args.courses),
    )


def cmd_bind_resources(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    service = _resource_binding_service(args, app_config, repo)
    bindings = service.prepare_and_bind(
        lecture_id=args.lecture_id,
        paths=args.file,
    )
    print(f"lecture_id={args.lecture_id}")
    print(f"bound_count={len(bindings)}")
    for item in service.list_bound(args.lecture_id):
        print(
            f"binding={item.binding.binding_pk}|role={item.binding.role}|"
            f"resource_pk={item.resource.resource_pk}|version_pk={item.version.version_pk}|"
            f"file={item.resource.file_name or item.resource.file_path_or_url}"
        )
    return 0


def cmd_list_lecture_resources(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    service = _resource_binding_service(args, app_config, repo)
    items = service.list_bound(args.lecture_id)
    print(f"lecture_id={args.lecture_id}")
    print(f"primary_resource_count={len(items)}")
    for item in items:
        print(
            f"resource={item.resource.resource_pk}|version={item.version.version_pk}|"
            f"role={item.binding.role}|type={item.resource.resource_type}|"
            f"file={item.resource.file_name or item.resource.file_path_or_url}|"
            f"sha256={item.version.sha256}"
        )
    return 0


def cmd_unbind_resource(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    service = _resource_binding_service(args, app_config, repo)
    removed = service.unbind(lecture_id=args.lecture_id, resource_pk=args.resource_pk)
    print(f"lecture_id={args.lecture_id}")
    print(f"resource_pk={args.resource_pk}")
    print(f"removed={str(removed).lower()}")
    return 0

def cmd_detect_ambiguities(args: argparse.Namespace) -> int:
    import json

    app_config, _, repo = bootstrap(args.config, args.courses)
    detector = TechnicalAmbiguityDetector(
        repository=repo,
        course_configs=load_courses_config(args.courses),
        config=app_config.ambiguity_detection,
        semantic_config=app_config.semantic_routing,
        semantic_cache_dir=app_config.paths.data_dir / "lexicon" / "semantic_routing",
    )
    report = detector.detect(lecture_id=args.lecture_id)
    print(f"lecture_id={report.lecture_id}")
    print(f"detector_version={report.detector_version}")
    print(f"generator_version={report.generator_version}")
    print(f"raw_segment_count={report.raw_segment_count}")
    print(f"candidate_surface_count={report.candidate_surface_count}")
    print(f"candidate_universe_hash={report.candidate_universe_hash}")
    print(f"protected_surface_count={report.protected_surface_count}")
    print(f"primary_attested_surface_count={report.primary_attested_surface_count}")
    print(f"code_identifier_candidate_count={report.code_identifier_candidate_count}")
    print(f"code_identifier_detection_count={report.code_identifier_detection_count}")
    print(f"unclear_marker_count={report.unclear_marker_count}")
    print(f"admission_policy={report.admission_policy}")
    print(f"semantic_cache_used={str(report.semantic_cache_used).lower()}")
    if report.semantic_cache_path is not None:
        print(f"semantic_cache_path={report.semantic_cache_path}")
    print(f"detected_ambiguity_count={report.detected_ambiguity_count}")
    for idx, ambiguity in enumerate(report.ambiguities, start=1):
        print(
            f"ambiguity={idx}|pk={ambiguity.ambiguity_pk}|segment={ambiguity.segment_id}|"
            f"span={ambiguity.raw_start_char}:{ambiguity.raw_end_char}|"
            f"type={ambiguity.ambiguity_type}|family={ambiguity.ambiguity_family}|method={ambiguity.detection_method}|"
            f"score={ambiguity.detection_score:.6f}|raw={ambiguity.raw_text}"
        )
        for candidate in ambiguity.candidates:
            print(
                f"candidate={idx}.{candidate.rank}|pk={candidate.candidate_pk}|"
                f"source={candidate.candidate_source}|text={candidate.candidate_text}|"
                f"lexical={candidate.lexical_score:.6f}|context={candidate.context_score:.6f}|"
                f"final={candidate.final_score:.6f}|auto_eligible="
                f"{str(candidate.eligible_for_auto_resolution).lower()}|"
                f"evidence={','.join(candidate.evidence_types)}"
            )
    if getattr(args, "audit_json", None):
        path = Path(args.audit_json).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as handle:
            json.dump(report.to_dict(), handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        print(f"audit_json={path}")
    return 0


def cmd_resolve_ambiguities(args: argparse.Namespace) -> int:
    import json

    app_config, _, repo = bootstrap(args.config, args.courses)
    backend = OpenAIAmbiguityResolver(
        config=app_config.ambiguity_resolution,
        cache_dir=app_config.paths.data_dir / "transcript" / "semantic_resolution",
    )
    processor = AmbiguityResolutionProcessor(
        repository=repo,
        detection_config=app_config.ambiguity_detection,
        resolution_config=app_config.ambiguity_resolution,
        resolver=backend,
    )
    report = processor.resolve(
        lecture_id=args.lecture_id,
        force=bool(getattr(args, "force", False)),
    )
    print(f"lecture_id={report.lecture_id}")
    print(f"detector_version={report.detector_version}")
    print(f"generator_version_prefix={report.generator_version_prefix}")
    print(f"resolver_version={report.resolver_version}")
    print(f"policy_version={report.policy_version}")
    print(f"prompt_version={report.prompt_version}")
    print(f"model={report.model}")
    print(f"ambiguity_count={report.ambiguity_count}")
    print(f"auto_resolved_count={report.auto_resolved_count}")
    print(f"review_required_count={report.review_required_count}")
    print(f"unresolved_count={report.unresolved_count}")
    print(f"reused_resolution_count={report.reused_resolution_count}")
    print(f"cache_hit={str(report.cache_hit).lower()}")
    print(f"cache_key={report.cache_key}")
    print(f"cache_path={report.cache_path}")
    print(f"batch_count={report.batch_count}")
    print(f"provider_call_count={report.provider_call_count}")
    print(f"batch_cache_hit_count={report.batch_cache_hit_count}")
    if report.request_ids:
        print(f"request_ids={json.dumps(list(report.request_ids), ensure_ascii=False)}")
    if report.request_id:
        print(f"request_id={report.request_id}")
    if report.input_tokens is not None:
        print(f"input_tokens={report.input_tokens}")
    if report.output_tokens is not None:
        print(f"output_tokens={report.output_tokens}")
    if report.estimated_cost_usd is not None:
        print(f"estimated_cost_usd={report.estimated_cost_usd:.8f}")
    if report.cached_source_estimated_cost_usd is not None:
        print(f"cached_source_estimated_cost_usd={report.cached_source_estimated_cost_usd:.8f}")
    for idx, decision in enumerate(report.decisions, start=1):
        print(
            f"resolution={idx}|pk={decision.resolution_pk}|ambiguity={decision.ambiguity_pk}|"
            f"status={decision.resolution_status}|raw={decision.raw_text}|"
            f"candidate={decision.selected_candidate_text or ''}|confidence={decision.confidence:.6f}|"
            f"support={decision.current_lecture_support}|auto_gate={str(decision.auto_gate_passed).lower()}|"
            f"reused={str(decision.resolution_reused).lower()}"
        )
        if decision.auto_gate_reasons:
            print(f"resolution_gate_reasons={idx}|{','.join(decision.auto_gate_reasons)}")
        if decision.unverified_suggestion:
            print(
                f"unverified_suggestion={idx}|pk={decision.unverified_candidate_pk or ''}|"
                f"text={decision.unverified_suggestion}"
            )
    if getattr(args, "audit_json", None):
        path = Path(args.audit_json).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as handle:
            json.dump(report.to_dict(), handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        print(f"audit_json={path}")
    return 0



def _transcript_review_service(app_config, repo) -> TranscriptReviewService:
    return TranscriptReviewService(
        repository=repo,
        detector_version=app_config.ambiguity_detection.detector_version,
    )


def cmd_review_ambiguities(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    service = _transcript_review_service(app_config, repo)
    items = service.list_queue(
        lecture_id=args.lecture_id,
        include_auto=bool(getattr(args, "include_auto", False)),
        include_manual=bool(getattr(args, "include_manual", False)),
    )
    print(f"lecture_id={args.lecture_id}")
    print(f"detector_version={service.detector_version}")
    print(f"review_version={service.review_version}")
    print(f"review_queue_count={len(items)}")
    for idx, item in enumerate(items, start=1):
        print(
            f"review={idx}|ambiguity={item.ambiguity_pk}|segment={item.segment_id}|"
            f"span={item.raw_start_char}:{item.raw_end_char}|raw={item.raw_text}|"
            f"family={item.ambiguity_family}|type={item.ambiguity_type}|"
            f"status={item.current_resolution_status or item.ambiguity_status}|"
            f"resolution_pk={item.current_resolution_pk or ''}"
        )
        for candidate in item.candidates:
            print(
                f"review_candidate={idx}.{candidate.rank}|pk={candidate.candidate_pk}|"
                f"source={candidate.candidate_source}|text={candidate.candidate_text}|"
                f"auto_eligible={str(candidate.eligible_for_auto_resolution).lower()}"
            )
    return 0


def cmd_accept_resolution(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    service = _transcript_review_service(app_config, repo)
    result = service.accept(
        ambiguity_pk=args.ambiguity_pk,
        candidate_pk=getattr(args, "candidate_pk", None),
        resolved_text=getattr(args, "resolved_text", None),
        reason=getattr(args, "reason", None),
    )
    resolution = result.resolution
    print(f"ambiguity_pk={resolution.ambiguity_pk}")
    print(f"resolution_pk={resolution.resolution_pk}")
    print(f"resolution_status={resolution.resolution_status}")
    print(f"resolution_method={resolution.resolution_method}")
    print(f"resolver_version={resolution.resolver_version}")
    print(f"selected_candidate_pk={resolution.selected_candidate_pk or ''}")
    print(f"resolved_text={resolution.resolved_text or ''}")
    print(f"reused={str(result.reused).lower()}")
    return 0


def cmd_reject_resolution(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    service = _transcript_review_service(app_config, repo)
    result = service.reject(
        ambiguity_pk=args.ambiguity_pk,
        reason=getattr(args, "reason", None),
    )
    resolution = result.resolution
    print(f"ambiguity_pk={resolution.ambiguity_pk}")
    print(f"resolution_pk={resolution.resolution_pk}")
    print(f"resolution_status={resolution.resolution_status}")
    print(f"resolution_method={resolution.resolution_method}")
    print(f"resolver_version={resolution.resolver_version}")
    print(f"reused={str(result.reused).lower()}")
    return 0


def cmd_show_resolved_transcript(args: argparse.Namespace) -> int:
    import json

    app_config, _, repo = bootstrap(args.config, args.courses)
    service = _transcript_review_service(app_config, repo)
    view = service.resolved_view(lecture_id=args.lecture_id)
    print(f"lecture_id={view.lecture_id}")
    print(f"detector_version={view.detector_version}")
    print(f"view_version={view.view_version}")
    print(f"raw_snapshot_hash={view.raw_snapshot_hash}")
    print(f"resolution_snapshot_hash={view.resolution_snapshot_hash}")
    print(f"segment_count={view.segment_count}")
    print(f"ambiguity_count={view.ambiguity_count}")
    print(f"applied_resolution_count={view.applied_resolution_count}")
    print(f"pending_ambiguity_count={view.pending_ambiguity_count}")
    print(f"raw_preserving_ambiguity_count={view.raw_preserving_ambiguity_count}")
    for segment in view.segments:
        print(
            f"segment={segment.segment_id}|start={segment.start_sec:.3f}|end={segment.end_sec:.3f}|"
            f"applied={','.join(segment.applied_resolution_pks)}|"
            f"pending={','.join(segment.pending_ambiguity_pks)}|text={segment.resolved_text}"
        )
    if getattr(args, "audit_json", None):
        path = Path(args.audit_json).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as handle:
            json.dump(view.to_dict(), handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        print(f"audit_json={path}")
    return 0

def _golden_materializer(app_config, repo) -> GoldenTranscriptMaterializer:
    # Legacy Stage 7.5 API kept for source compatibility and tests. New user-facing
    # workflows should use _canonical_materializer / materialize-canonical-transcript.
    review_service = _transcript_review_service(app_config, repo)
    return GoldenTranscriptMaterializer(
        repository=repo,
        review_service=review_service,
        output_root=app_config.paths.data_dir / "transcripts" / "golden",
    )


def _canonical_materializer(app_config, repo) -> CanonicalTranscriptMaterializer:
    review_service = _transcript_review_service(app_config, repo)
    return CanonicalTranscriptMaterializer(
        repository=repo,
        review_service=review_service,
        output_root=app_config.paths.data_dir / "transcripts" / "canonical",
        legacy_output_root=app_config.paths.data_dir / "transcripts" / "golden",
    )


def _print_canonical_result(result, *, legacy_command_alias: bool = False) -> None:
    print(f"lecture_id={result.lecture_id}")
    print(f"canonical_pk={result.canonical_pk}")
    # Internal schema-v7 storage keeps the historical golden_* PK prefix/table.
    print(f"legacy_storage_pk={result.canonical_pk}")
    print(f"version_number={result.version_number}")
    print(f"producer_version={result.producer_version}")
    print(f"artifact_schema={result.artifact_schema}")
    print(f"artifact_kind={result.artifact_kind}")
    print(f"detector_version={result.detector_version}")
    print(f"view_version={result.view_version}")
    print(f"raw_snapshot_hash={result.raw_snapshot_hash}")
    print(f"applied_resolution_snapshot_hash={result.applied_resolution_snapshot_hash}")
    print(f"source_resolution_snapshot_hash={result.source_resolution_snapshot_hash}")
    print(f"segment_count={result.segment_count}")
    print(f"ambiguity_count={result.ambiguity_count}")
    print(f"applied_resolution_count={result.applied_resolution_count}")
    print(f"pending_ambiguity_count={result.pending_ambiguity_count}")
    print(f"raw_preserving_ambiguity_count={result.raw_preserving_ambiguity_count}")
    print(f"applied_resolution_pks={','.join(result.applied_resolution_pks)}")
    print(f"artifact_path={result.artifact_path}")
    print(f"text_path={result.text_path}")
    print(f"sha256={result.sha256}")
    print(f"text_sha256={result.text_sha256}")
    print(f"reused={str(result.reused).lower()}")
    print(f"legacy_source={str(result.legacy_source).lower()}")
    print(f"canonical_equivalent={str(result.canonical_equivalent).lower()}")
    print(f"gold_reference=false")
    print(f"storage_backend={result.storage_backend}")
    if legacy_command_alias:
        print("legacy_command_alias=true")
        print("replacement_command=materialize-canonical-transcript")
        # Preserve the historical key for scripts that still parse the old command.
        print(f"golden_pk={result.canonical_pk}")


def _write_canonical_audit(result, audit_json: str | None) -> None:
    if not audit_json:
        return
    import json

    path = Path(audit_json).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        json.dump(result.to_dict(), handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(f"audit_json={path}")


def cmd_materialize_canonical_transcript(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    result = _canonical_materializer(app_config, repo).materialize(lecture_id=args.lecture_id)
    _print_canonical_result(result)
    _write_canonical_audit(result, getattr(args, "audit_json", None))
    return 0


def cmd_extract_claims(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    backend = OpenAIAtomicClaimExtractor(
        config=app_config.claim_extraction,
        cache_dir=app_config.paths.data_dir / "claims" / "cache",
    )
    processor = AtomicClaimExtractionProcessor(
        repository=repo,
        config=app_config.claim_extraction,
        backend=backend,
        output_root=app_config.paths.data_dir / "claims" / "atomic",
    )
    report = processor.extract(
        lecture_id=args.lecture_id,
        canonical_pk=getattr(args, "canonical_pk", None),
        speaker_role=getattr(args, "speaker_role", None),
        speaker_label=getattr(args, "speaker_label", None),
    )
    print(f"lecture_id={report.lecture_id}")
    print(f"canonical_pk={report.canonical_pk}")
    print(f"run_pk={report.run_pk}")
    print(f"contract_version={report.contract_version}")
    print(f"extractor_version={report.extractor_version}")
    print(f"model={report.model}")
    print(f"prompt_version={report.prompt_version}")
    print(f"input_hash={report.input_hash}")
    print(f"claim_count={report.claim_count}")
    print(f"extracted_count={report.extracted_count}")
    print(f"uncertain_count={report.uncertain_count}")
    print(f"overlap_duplicate_count={report.overlap_duplicate_count}")
    print(f"rejected_count={report.rejected_count}")
    print(f"cache_hit_count={report.cache_hit_count}")
    print(f"provider_call_count={report.provider_call_count}")
    if report.input_tokens is not None:
        print(f"input_tokens={report.input_tokens}")
    if report.output_tokens is not None:
        print(f"output_tokens={report.output_tokens}")
    if report.estimated_cost_usd is not None:
        print(f"estimated_cost_usd={report.estimated_cost_usd:.8f}")
    print(f"reused={str(report.reused).lower()}")
    if report.reused:
        if report.source_cache_hit_count is not None:
            print(f"source_cache_hit_count={report.source_cache_hit_count}")
        if report.source_provider_call_count is not None:
            print(f"source_provider_call_count={report.source_provider_call_count}")
        if report.source_input_tokens is not None:
            print(f"source_input_tokens={report.source_input_tokens}")
        if report.source_output_tokens is not None:
            print(f"source_output_tokens={report.source_output_tokens}")
        if report.source_estimated_cost_usd is not None:
            print(f"source_estimated_cost_usd={report.source_estimated_cost_usd:.8f}")
    print(f"artifact_path={report.artifact_path}")
    print(f"artifact_sha256={report.artifact_sha256}")
    return 0


def cmd_group_concepts(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    backend = OpenAIConceptGrouper(
        config=app_config.concept_grouping,
        cache_dir=app_config.paths.data_dir / "claims" / "concept_grouping_cache",
    )
    processor = ConceptGroupingProcessor(
        repository=repo,
        config=app_config.concept_grouping,
        backend=backend,
        output_root=app_config.paths.data_dir / "claims" / "concepts",
    )
    report = processor.group(
        lecture_id=args.lecture_id,
        claim_run_pk=args.claim_run_pk,
    )
    print(f"lecture_id={report.lecture_id}")
    print(f"claim_run_pk={report.claim_run_pk}")
    print(f"grouping_run_pk={report.grouping_run_pk}")
    print(f"contract_version={report.contract_version}")
    print(f"grouper_version={report.grouper_version}")
    print(f"model={report.model}")
    print(f"prompt_version={report.prompt_version}")
    print(f"input_hash={report.input_hash}")
    print(f"claim_snapshot_sha256={report.claim_snapshot_sha256}")
    print(f"group_count={report.group_count}")
    print(f"membership_count={report.membership_count}")
    print(f"academic_count={report.academic_count}")
    print(f"lab_procedure_count={report.lab_procedure_count}")
    print(f"administrative_count={report.administrative_count}")
    print(f"other_count={report.other_count}")
    print(f"provider_call_count={report.provider_call_count}")
    if report.input_tokens is not None:
        print(f"input_tokens={report.input_tokens}")
    if report.output_tokens is not None:
        print(f"output_tokens={report.output_tokens}")
    if report.estimated_cost_usd is not None:
        print(f"estimated_cost_usd={report.estimated_cost_usd:.8f}")
    print(f"reused={str(report.reused).lower()}")
    if report.reused:
        if report.source_provider_call_count is not None:
            print(f"source_provider_call_count={report.source_provider_call_count}")
        if report.source_input_tokens is not None:
            print(f"source_input_tokens={report.source_input_tokens}")
        if report.source_output_tokens is not None:
            print(f"source_output_tokens={report.source_output_tokens}")
        if report.source_estimated_cost_usd is not None:
            print(f"source_estimated_cost_usd={report.source_estimated_cost_usd:.8f}")
    print(f"artifact_path={report.artifact_path}")
    print(f"artifact_sha256={report.artifact_sha256}")
    return 0


def cmd_generate_note(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    backend = OpenAINoteSynthesizer(
        config=app_config.note_synthesis,
        cache_dir=app_config.paths.data_dir / "notes" / "cache",
    )
    processor = BilingualNoteSynthesisProcessor(
        repository=repo,
        config=app_config.note_synthesis,
        backend=backend,
        output_root=app_config.paths.data_dir / "notes" / "drafts",
    )
    report = processor.generate(
        lecture_id=args.lecture_id,
        claim_run_pk=args.claim_run_pk,
        grouping_run_pk=args.grouping_run_pk,
    )
    print(f"lecture_id={report.lecture_id}")
    print(f"canonical_pk={report.canonical_pk}")
    print(f"claim_run_pk={report.claim_run_pk}")
    print(f"grouping_run_pk={report.grouping_run_pk}")
    print(f"note_run_pk={report.note_run_pk}")
    print(f"contract_version={report.contract_version}")
    print(f"generator_version={report.generator_version}")
    print(f"model={report.model}")
    print(f"prompt_version={report.prompt_version}")
    print(f"input_hash={report.input_hash}")
    print(f"section_count={report.section_count}")
    print(f"claim_count={report.claim_count}")
    print(f"summary_pair_count={report.summary_pair_count}")
    print(f"academic_count={report.academic_count}")
    print(f"lab_procedure_count={report.lab_procedure_count}")
    print(f"administrative_count={report.administrative_count}")
    print(f"other_count={report.other_count}")
    print(f"cache_hit_count={report.cache_hit_count}")
    print(f"provider_call_count={report.provider_call_count}")
    print(f"repair_call_count={report.repair_call_count}")
    if report.input_tokens is not None:
        print(f"input_tokens={report.input_tokens}")
    if report.output_tokens is not None:
        print(f"output_tokens={report.output_tokens}")
    if report.estimated_cost_usd is not None:
        print(f"estimated_cost_usd={report.estimated_cost_usd:.8f}")
    print(f"reused={str(report.reused).lower()}")
    print(f"artifact_path={report.artifact_path}")
    print(f"artifact_sha256={report.artifact_sha256}")
    print(f"preview_path={report.preview_path}")
    print(f"preview_sha256={report.preview_sha256}")
    return 0


def cmd_verify_note(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    backend = OpenAIConceptVerifier(
        config=app_config.verification,
        cache_dir=app_config.paths.data_dir / "verification" / "cache",
    )
    processor = IndependentSemanticVerificationProcessor(
        repository=repo,
        config=app_config.verification,
        backend=backend,
        output_root=app_config.paths.data_dir / "verification",
    )
    report = processor.verify(
        lecture_id=args.lecture_id,
        note_run_pk=args.note_run_pk,
    )
    print(f"lecture_id={report.lecture_id}")
    print(f"note_run_pk={report.note_run_pk}")
    print(f"verification_run_pk={report.verification_run_pk}")
    print(f"contract_version={report.contract_version}")
    print(f"verifier_version={report.verifier_version}")
    print(f"model={report.model}")
    print(f"prompt_version={report.prompt_version}")
    print(f"input_hash={report.input_hash}")
    print(f"concept_count={report.concept_count}")
    print(f"claim_verification_count={report.claim_verification_count}")
    print(f"summary_verification_count={report.summary_verification_count}")
    print(f"translation_verification_count={report.translation_verification_count}")
    print(f"resource_consistency_count={report.resource_consistency_count}")
    print(f"ai_enrichment_verification_count={report.ai_enrichment_verification_count}")
    print(f"supported_count={report.supported_count}")
    print(f"partially_supported_count={report.partially_supported_count}")
    print(f"contradicted_count={report.contradicted_count}")
    print(f"insufficient_evidence_count={report.insufficient_evidence_count}")
    print(f"held_section_count={report.held_section_count}")
    print(f"omitted_ai_enrichment_count={report.omitted_ai_enrichment_count}")
    print(f"note_gate_status={report.note_gate_status}")
    print(f"cache_hit_count={report.cache_hit_count}")
    print(f"provider_call_count={report.provider_call_count}")
    print(f"repair_call_count={report.repair_call_count}")
    if report.input_tokens is not None:
        print(f"input_tokens={report.input_tokens}")
    if report.output_tokens is not None:
        print(f"output_tokens={report.output_tokens}")
    if report.estimated_cost_usd is not None:
        print(f"estimated_cost_usd={report.estimated_cost_usd:.8f}")
    print(f"reused={str(report.reused).lower()}")
    if report.reused:
        if report.source_provider_call_count is not None:
            print(f"source_provider_call_count={report.source_provider_call_count}")
        if report.source_repair_call_count is not None:
            print(f"source_repair_call_count={report.source_repair_call_count}")
        if report.source_input_tokens is not None:
            print(f"source_input_tokens={report.source_input_tokens}")
        if report.source_output_tokens is not None:
            print(f"source_output_tokens={report.source_output_tokens}")
        if report.source_estimated_cost_usd is not None:
            print(f"source_estimated_cost_usd={report.source_estimated_cost_usd:.8f}")
    print(f"report_path={report.report_path}")
    print(f"report_sha256={report.report_sha256}")
    print(f"preview_path={report.preview_path}")
    print(f"preview_sha256={report.preview_sha256}")
    print(f"gate_path={report.gate_path}")
    print(f"gate_sha256={report.gate_sha256}")
    return 0


def cmd_plan_verification_resolution(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    planner = VerificationResolutionPlanner(
        repository=repo,
        output_root=app_config.paths.data_dir / "verification_resolution",
    )
    report = planner.plan(source_verification_run_pk=args.verification_run_pk)
    print(f"resolution_run_pk={report.resolution_run_pk}")
    print(f"source_verification_run_pk={report.source_verification_run_pk}")
    print(f"blocker_count={report.blocker_count}")
    print(f"proposal_count={report.proposal_count}")
    print(f"human_required_count={report.human_required_count}")
    print(f"auto_applied_count={report.auto_applied_count}")
    print(f"reused={str(report.reused).lower()}")
    print(f"artifact_path={report.artifact_path}")
    print(f"artifact_sha256={report.artifact_sha256}")
    return 0


def cmd_list_verification_resolutions(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    run = repo.get_verification_resolution_run(args.resolution_run_pk)
    if run is None:
        raise RuntimeError(f"Resolution run not found: {args.resolution_run_pk}")
    print(f"resolution_run_pk={run.resolution_run_pk}")
    print(f"status={run.status}")
    print(f"final_status={run.final_status}")
    for r in repo.list_verification_resolutions(run.resolution_run_pk):
        print(
            f"resolution_pk={r.resolution_pk} result_pk={r.result_pk} action={r.action} "
            f"state={r.approval_state} requires_human={bool(r.requires_human)}"
        )
    return 0


def cmd_set_verification_resolution(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    row = repo.set_verification_resolution(
        resolution_pk=args.resolution_pk,
        action=args.action,
        approval_state=args.state,
        replacement_text=args.replacement_text,
        replacement_text_ko=args.replacement_text_ko,
        replacement_supporting_claim_pks=args.add_supporting_claim_pk,
        omit_flag=True if args.omit else None,
    )
    print(f"resolution_pk={row.resolution_pk}")
    print(f"action={row.action}")
    print(f"approval_state={row.approval_state}")
    return 0


def cmd_reverify_resolution(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    backend = OpenAIConceptVerifier(
        config=app_config.verification,
        cache_dir=app_config.paths.data_dir / "verification" / "cache",
    )
    processor = TargetedResolutionReverifier(
        repository=repo,
        config=app_config.verification,
        backend=backend,
        verification_output_root=app_config.paths.data_dir / "verification",
        note_output_root=app_config.paths.data_dir / "notes" / "drafts",
        resolution_output_root=app_config.paths.data_dir / "verification_resolution",
    )
    report = processor.run(lecture_id=args.lecture_id, resolution_run_pk=args.resolution_run_pk)
    print(f"resolution_run_pk={report.resolution_run_pk}")
    print(f"resolved_note_run_pk={report.resolved_note_run_pk}")
    print(f"verification_run_pk={report.verification_run_pk}")
    print(f"concept_count={report.concept_count}")
    print(f"reverified_concept_count={report.reverified_concept_count}")
    print(f"reused_concept_count={report.reused_concept_count}")
    print(f"provider_call_count={report.provider_call_count}")
    if report.input_tokens is not None: print(f"input_tokens={report.input_tokens}")
    if report.output_tokens is not None: print(f"output_tokens={report.output_tokens}")
    if report.estimated_cost_usd is not None: print(f"estimated_cost_usd={report.estimated_cost_usd:.8f}")
    print(f"verification_note_gate_status={report.verification_note_gate_status}")
    print(f"final_status={report.final_status}")
    print(f"effective_held_section_count={report.effective_held_section_count}")
    print(f"warning_count={report.warning_count}")
    print(f"artifact_path={report.artifact_path}")
    print(f"artifact_sha256={report.artifact_sha256}")
    print(f"report_path={report.report_path}")
    print(f"report_sha256={report.report_sha256}")
    return 0


def cmd_publish_note(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    if not app_config.obsidian.enabled and not args.vault_path:
        raise ValueError("Obsidian publishing is disabled in config; provide --vault-path or enable obsidian")
    vault_path = Path(args.vault_path).expanduser() if args.vault_path else app_config.obsidian.vault_path
    if vault_path is None:
        raise ValueError("Obsidian vault path is not configured")
    lecture_notes_dir = args.lecture_notes_dir or app_config.obsidian.lecture_notes_dir
    report = ObsidianPublisher(
        repository=repo,
        vault_path=vault_path,
        lecture_notes_dir=lecture_notes_dir,
    ).publish(lecture_id=args.lecture_id, resolution_run_pk=args.resolution_run_pk)
    anchor_sync = ConceptGraphPublisher(
        repository=repo,
        vault_path=vault_path,
        lecture_notes_dir=lecture_notes_dir,
        concepts_dir=f"{lecture_notes_dir}/Concepts",
    ).sync_anchor_for_publication(lecture_id=args.lecture_id, lecture_pub=report)
    print(f"publication_run_pk={report.publication_run_pk}")
    print(f"published_note_pk={report.published_note_pk}")
    print(f"lecture_id={report.lecture_id}")
    print(f"version_number={report.version_number}")
    print(f"publication_status={report.publication_status}")
    print(f"held_section_count={report.held_section_count}")
    print(f"warning_count={report.warning_count}")
    print(f"reused={str(report.reused).lower()}")
    print(f"wrote_file={str(report.wrote_file).lower()}")
    print(f"output_path={report.output_path}")
    print(f"content_sha256={report.content_sha256}")
    if anchor_sync is not None:
        anchor_path, anchor_created, anchor_updated = anchor_sync
        print(f"lecture_anchor_path={anchor_path}")
        print(f"lecture_anchor_created={str(anchor_created).lower()}")
        print(f"lecture_anchor_updated={str(anchor_updated).lower()}")
    return 0




def cmd_build_concept_graph(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    backend = OpenAIRelationExtractor(
        config=app_config.concept_graph,
        cache_dir=app_config.paths.data_dir / "cache" / "concept_graph",
    )
    report = ConceptGraphBuilder(
        repository=repo,
        config=app_config.concept_graph,
        backend=backend,
        output_root=app_config.paths.data_dir / "concept_graph",
        cache_root=app_config.paths.data_dir / "cache" / "concept_graph",
    ).build(lecture_id=args.lecture_id, resolution_run_pk=args.resolution_run_pk)
    print(f"graph_run_pk={report.graph_run_pk}")
    print(f"lecture_id={report.lecture_id}")
    print(f"knowledge_concept_count={report.knowledge_concept_count}")
    print(f"mention_count={report.mention_count}")
    print(f"relation_count={report.relation_count}")
    print(f"provider_call_count={report.provider_call_count}")
    if report.input_tokens is not None: print(f"input_tokens={report.input_tokens}")
    if report.output_tokens is not None: print(f"output_tokens={report.output_tokens}")
    if report.estimated_cost_usd is not None: print(f"estimated_cost_usd={report.estimated_cost_usd:.8f}")
    print(f"reused={str(report.reused).lower()}")
    print(f"artifact_path={report.artifact_path}")
    print(f"artifact_sha256={report.artifact_sha256}")
    print(f"report_path={report.report_path}")
    return 0


def cmd_list_concepts(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    rows = repo.list_knowledge_concepts()
    print(f"concept_count={len(rows)}")
    for row in rows:
        mentions = repo.list_knowledge_concept_mentions(knowledge_concept_pk=row.knowledge_concept_pk)
        print(f"concept_pk={row.knowledge_concept_pk}|name_en={row.canonical_name_en}|name_ko={row.canonical_name_ko}|slug={row.note_slug}|mentions={len(mentions)}")
    return 0


def cmd_show_concept(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    row = repo.get_knowledge_concept(args.concept_pk)
    if row is None:
        raise KeyError(f"Knowledge concept not found: {args.concept_pk}")
    print(f"concept_pk={row.knowledge_concept_pk}")
    print(f"name_en={row.canonical_name_en}")
    print(f"name_ko={row.canonical_name_ko}")
    print(f"slug={row.note_slug}")
    for alias in repo.list_knowledge_concept_aliases(row.knowledge_concept_pk):
        print(f"alias={alias.alias_text}|language={alias.language}")
    for mention in repo.list_knowledge_concept_mentions(knowledge_concept_pk=row.knowledge_concept_pk):
        lecture = repo.get_lecture_by_pk(mention.lecture_pk)
        print(f"mention={mention.mention_pk}|lecture_id={lecture.lecture_id if lecture else mention.lecture_pk}|concept_id={mention.concept_id}|state={mention.publication_state}")
    for rel in repo.list_knowledge_relations():
        if rel.source_knowledge_concept_pk == row.knowledge_concept_pk or rel.target_knowledge_concept_pk == row.knowledge_concept_pk:
            print(f"relation={rel.relation_pk}|source={rel.source_knowledge_concept_pk}|type={rel.relation_type}|target={rel.target_knowledge_concept_pk}|rationale={rel.rationale}")
    return 0


def cmd_publish_concept_graph(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    vault_path = Path(args.vault_path).expanduser() if args.vault_path else app_config.obsidian.vault_path
    if vault_path is None:
        raise ValueError("Obsidian vault path is not configured")
    lecture_notes_dir = args.lecture_notes_dir or app_config.obsidian.lecture_notes_dir
    concepts_dir = args.concepts_dir or f"{lecture_notes_dir}/Concepts"
    report = ConceptGraphPublisher(repository=repo, vault_path=vault_path, lecture_notes_dir=lecture_notes_dir, concepts_dir=concepts_dir).publish(lecture_id=args.lecture_id, graph_run_pk=args.graph_run_pk)
    print(f"graph_run_pk={report.graph_run_pk}")
    print(f"lecture_id={report.lecture_id}")
    print(f"concept_note_count={report.concept_note_count}")
    print(f"concept_note_created_count={report.concept_note_created_count}")
    print(f"concept_note_updated_count={report.concept_note_updated_count}")
    print(f"lecture_version_number={report.lecture_version_number}")
    print(f"lecture_output_path={report.lecture_output_path}")
    print(f"lecture_reused={str(report.lecture_reused).lower()}")
    print(f"lecture_anchor_path={report.anchor_output_path}")
    print(f"lecture_anchor_created={str(report.anchor_created).lower()}")
    print(f"lecture_anchor_updated={str(report.anchor_updated).lower()}")
    return 0

def _pipeline_executor(app_config, repo, courses, *, lecture_id: str, vault_path, lecture_notes_dir: str, concepts_dir: str, no_publish: bool):
    return create_default_pipeline_executor(
        app_config=app_config,
        course_configs=tuple(courses),
        repository=repo,
        lecture_id=lecture_id,
        vault_path=vault_path,
        lecture_notes_dir=lecture_notes_dir,
        concepts_dir=concepts_dir,
        no_publish=no_publish,
    )


def _print_pipeline_report(report) -> None:
    print(f"pipeline_run_pk={report.run.pipeline_run_pk}")
    print(f"pipeline_status={report.run.status}")
    print(f"lecture_pk={report.run.lecture_pk}")
    print(f"mode={report.run.mode}")
    provider_calls = 0
    for step in report.steps:
        provider_calls += int(step.provider_call_count)
        print(
            f"step={step.step_order:02d}|name={step.step_name}|status={step.status}|"
            f"attempts={step.attempt_count}|reused={str(bool(step.reused)).lower()}|"
            f"provider_calls={step.provider_call_count}|output_kind={step.output_kind or ''}|"
            f"output_pk={step.output_pk or ''}"
        )
        if step.detail:
            print(f"step_detail={step.step_name}|{step.detail}")
        if step.error_message:
            print(f"step_error={step.step_name}|{step.error_code or ''}|{step.error_message}")
    print(f"run_provider_call_count={provider_calls}")


def cmd_run_pipeline(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    courses = load_courses_config(args.courses)
    vault_path = Path(args.vault_path).expanduser() if args.vault_path else app_config.obsidian.vault_path
    lecture_notes_dir = args.lecture_notes_dir or app_config.obsidian.lecture_notes_dir
    concepts_dir = args.concepts_dir or f"{lecture_notes_dir}/Concepts"
    no_publish = bool(args.no_publish)
    if not no_publish and vault_path is None:
        raise ValueError("Obsidian vault path is not configured; pass --vault-path or --no-publish")
    executor = _pipeline_executor(
        app_config, repo, courses,
        lecture_id=args.lecture_id,
        vault_path=vault_path,
        lecture_notes_dir=lecture_notes_dir,
        concepts_dir=concepts_dir,
        no_publish=no_publish,
    )
    report = PipelineOrchestrator(repository=repo, executor=executor).start(
        lecture_id=args.lecture_id,
        vault_path=vault_path,
        lecture_notes_dir=lecture_notes_dir,
        concepts_dir=concepts_dir,
        stop_after=args.stop_after,
        mode="NO_PUBLISH" if no_publish else "STANDARD",
    )
    _print_pipeline_report(report)
    return 0 if report.run.status not in {"FAILED", "BLOCKED"} else 2


def _resolve_pipeline_run(repo, *, lecture_id: str, pipeline_run_pk: str | None):
    lecture = repo.get_lecture(lecture_id)
    if lecture is None:
        raise KeyError(f"Lecture not found: {lecture_id}")
    if pipeline_run_pk:
        run = repo.get_pipeline_run(pipeline_run_pk)
        if run is None or run.lecture_pk != lecture.lecture_pk:
            raise KeyError(f"Pipeline run not found for lecture {lecture_id}: {pipeline_run_pk}")
        return lecture, run
    run = repo.get_latest_resumable_pipeline_run(lecture.lecture_pk)
    if run is None:
        runs = repo.list_pipeline_runs(lecture_pk=lecture.lecture_pk)
        if not runs:
            raise RuntimeError(f"No pipeline run exists for lecture: {lecture_id}")
        run = runs[-1]
    return lecture, run


def cmd_resume_pipeline(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    courses = load_courses_config(args.courses)
    lecture, run = _resolve_pipeline_run(repo, lecture_id=args.lecture_id, pipeline_run_pk=args.pipeline_run_pk)
    executor = _pipeline_executor(
        app_config, repo, courses,
        lecture_id=lecture.lecture_id,
        vault_path=Path(run.vault_path) if run.vault_path else None,
        lecture_notes_dir=run.lecture_notes_dir,
        concepts_dir=run.concepts_dir,
        no_publish=run.mode == "NO_PUBLISH",
    )
    report = PipelineOrchestrator(repository=repo, executor=executor).resume(
        pipeline_run_pk=run.pipeline_run_pk,
        stop_after=args.stop_after,
    )
    _print_pipeline_report(report)
    return 0 if report.run.status not in {"FAILED", "BLOCKED"} else 2


def cmd_show_pipeline(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    lecture = repo.get_lecture(args.lecture_id)
    if lecture is None:
        raise KeyError(f"Lecture not found: {args.lecture_id}")
    if args.pipeline_run_pk:
        run = repo.get_pipeline_run(args.pipeline_run_pk)
        if run is None or run.lecture_pk != lecture.lecture_pk:
            raise KeyError(f"Pipeline run not found for lecture {args.lecture_id}: {args.pipeline_run_pk}")
    else:
        runs = repo.list_pipeline_runs(lecture_pk=lecture.lecture_pk)
        if not runs:
            print(f"lecture_id={args.lecture_id}")
            print("pipeline_run=None")
            return 0
        run = runs[-1]
    steps = tuple(repo.list_pipeline_step_runs(run.pipeline_run_pk))
    from lecturevault.pipeline.orchestrator import PipelineReport
    print(f"lecture_id={args.lecture_id}")
    _print_pipeline_report(PipelineReport(run=run, steps=steps))
    return 0


def cmd_build_search_corpus(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    run, reused = SearchCorpusBuilder(repo).build(course_code=args.course, term=args.term)
    print(f"search_corpus_run_pk={run.search_corpus_run_pk}")
    print(f"course={args.course}/{args.term}")
    print(f"status={run.status}")
    print(f"lecture_count={run.lecture_count}")
    print(f"graph_count={run.graph_count}")
    print(f"reused={str(reused).lower()}")
    print(f"input_hash={run.input_hash}")
    return 0


def cmd_show_search_corpus(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    run = repo.get_search_corpus_run(args.search_corpus_run_pk)
    if run is None:
        raise KeyError(f"Search corpus not found: {args.search_corpus_run_pk}")
    course = repo.get_course_by_pk(run.course_pk)
    print(f"search_corpus_run_pk={run.search_corpus_run_pk}")
    print(f"status={run.status}")
    print(f"course={course.course_code + '/' + course.term if course else run.course_pk}")
    print(f"contract_version={run.contract_version}")
    print(f"selector_version={run.selector_version}")
    print(f"input_hash={run.input_hash}")
    print(f"lecture_count={run.lecture_count}")
    print(f"graph_count={run.graph_count}")
    for m in repo.list_search_corpus_memberships(run.search_corpus_run_pk):
        lecture = repo.get_lecture_by_pk(m.lecture_pk)
        print(
            f"member={m.membership_pk}|lecture_id={lecture.lecture_id if lecture else m.lecture_pk}|"
            f"graph_run_pk={m.graph_run_pk}|resolution_run_pk={m.resolution_run_pk}|"
            f"resolved_note_run_pk={m.resolved_note_run_pk}|verification_run_pk={m.verification_run_pk}|"
            f"graph_sha256={m.graph_artifact_sha256}"
        )
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap_read_only(args.config, args.courses)
    if args.search_corpus_run_pk:
        corpus = repo.get_search_corpus_run(args.search_corpus_run_pk)
        if corpus is None:
            raise KeyError(f"Search corpus not found: {args.search_corpus_run_pk}")
    else:
        if not args.course or not args.term:
            raise ValueError("search requires --course and --term unless --search-corpus-run-pk is provided")
        course = repo.get_course(args.course, args.term)
        if course is None:
            raise KeyError(f"Course not found: {args.course}/{args.term}")
        corpus = repo.get_latest_completed_search_corpus(course.course_pk)
        if corpus is None:
            raise RuntimeError("No completed search corpus found; run build-search-corpus first")
    response = SearchRetriever(repo).search(
        search_corpus_run_pk=corpus.search_corpus_run_pk, query=args.query,
        lecture_id=args.lecture_id, limit=args.limit,
    )
    print(f"search_corpus_run_pk={response.search_corpus_run_pk}")
    print(f"query={response.query}")
    print(f"result_count={response.result_count}")
    for hit in response.hits:
        print(
            f"result={hit.rank}|score={hit.score:.4f}|channel={hit.channel}|lecture_id={hit.lecture_id}|"
            f"concept={hit.display_name_en}|concept_ko={hit.display_name_ko}|gate={hit.gate_status or ''}|"
            f"matches={','.join(hit.match_types)}|section_pk={hit.section_pk}|graph_run_pk={hit.graph_run_pk}"
        )
        for summary in hit.summaries:
            print(f"summary={hit.rank}|{summary.language}|{summary.pair_id}|{summary.summary_unit_pk}|{summary.text}")
        for claim in hit.claims:
            print(f"claim={hit.rank}|{claim.claim_id}|{claim.claim_pk}|lang={claim.source_language or ''}|{claim.claim_text}")
            for evidence in claim.evidence:
                print(
                    f"evidence={hit.rank}|{evidence.evidence_pk}|source={evidence.source_type}|segment={evidence.segment_id or ''}|"
                    f"start={'' if evidence.start_sec is None else evidence.start_sec:.3f}|"
                    f"end={'' if evidence.end_sec is None else evidence.end_sec:.3f}|{evidence.excerpt}"
                    if evidence.start_sec is not None and evidence.end_sec is not None else
                    f"evidence={hit.rank}|{evidence.evidence_pk}|source={evidence.source_type}|segment={evidence.segment_id or ''}|{evidence.excerpt}"
                )
        for rel in hit.relations:
            print(
                f"relation={hit.rank}|{rel.relation_pk}|{rel.source_name}|{rel.relation_type}|{rel.target_name}|"
                f"direction={rel.direction}|evidence_count={len(rel.evidence)}|{rel.rationale}"
            )
    return 0


def cmd_ask(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    if args.search_corpus_run_pk:
        corpus = repo.get_search_corpus_run(args.search_corpus_run_pk)
        if corpus is None or corpus.status != "COMPLETED":
            raise KeyError(f"Completed search corpus not found: {args.search_corpus_run_pk}")
    else:
        if not args.course or not args.term:
            raise ValueError("ask requires --course and --term unless --search-corpus-run-pk is provided")
        course = repo.get_course(args.course, args.term)
        if course is None:
            raise KeyError(f"Course not found: {args.course}/{args.term}")
        corpus = repo.get_latest_completed_search_corpus(course.course_pk)
        if corpus is None:
            raise RuntimeError("No completed search corpus found; run build-search-corpus first")

    backend = OpenAIGroundedQABackend(config=app_config.grounded_qa)
    result = GroundedQAService(
        repository=repo, config=app_config.grounded_qa, backend=backend,
    ).ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question=args.question,
        lecture_id=args.lecture_id,
        reuse=not args.no_reuse,
    )
    print(f"qa_run_pk={result.qa_run_pk}")
    print(f"search_corpus_run_pk={result.search_corpus_run_pk}")
    print(f"outcome={result.outcome}")
    print(f"reused={str(result.reused).lower()}")
    print(f"reused_from_qa_run_pk={result.reused_from_qa_run_pk or ''}")
    print(f"provider_call_count={result.provider_call_count}")
    print(f"input_tokens={'' if result.input_tokens is None else result.input_tokens}")
    print(f"output_tokens={'' if result.output_tokens is None else result.output_tokens}")
    print(f"estimated_cost_usd={'' if result.estimated_cost_usd is None else f'{result.estimated_cost_usd:.6f}'}")
    metrics = GroundedQAStore(repo.db_path).coverage_metrics(result.qa_run_pk)
    if metrics.subquestion_count:
        print(
            f"coverage={metrics.coverage}|subquestions={metrics.subquestion_count}|"
            f"covered={metrics.covered_subquestion_count}|"
            f"subquestion_coverage={metrics.subquestion_coverage:.6f}|"
            f"factual_answer_units={metrics.factual_answer_unit_count}|"
            f"supported_answer_units={metrics.supported_answer_unit_count}|"
            f"citation_coverage={metrics.citation_coverage:.6f}"
        )
    print("answer:")
    print(result.answer_text)
    if result.reason:
        print(f"reason={result.reason}")
    used = {c for unit in result.answer_units for c in unit.citations}
    for item in result.evidence_items:
        if item.citation_id not in used:
            continue
        relation = (
            f"|relation_pk={item.relation_pk}|relation_evidence_pk={item.relation_evidence_pk}"
            if item.item_type == "RELATION" else ""
        )
        print(
            f"citation={item.citation_id}|type={item.item_type}|lecture_id={item.lecture_id}|"
            f"graph_run_pk={item.graph_run_pk}|section_pk={item.section_pk}|claim_pk={item.claim_pk}|"
            f"evidence_pk={item.evidence_pk}{relation}|source={item.source_type}|excerpt={item.excerpt}"
        )
    return 0



def _resolve_completed_search_corpus_for_qa(repo, args, *, command: str):
    if getattr(args, "search_corpus_run_pk", None):
        corpus = repo.get_search_corpus_run(args.search_corpus_run_pk)
        if corpus is None or corpus.status != "COMPLETED":
            raise KeyError(f"Completed search corpus not found: {args.search_corpus_run_pk}")
        return corpus
    if not getattr(args, "course", None) or not getattr(args, "term", None):
        raise ValueError(
            f"{command} requires --course and --term unless --search-corpus-run-pk is provided"
        )
    course = repo.get_course(args.course, args.term)
    if course is None:
        raise KeyError(f"Course not found: {args.course}/{args.term}")
    corpus = repo.get_latest_completed_search_corpus(course.course_pk)
    if corpus is None:
        raise RuntimeError("No completed search corpus found; run build-search-corpus first")
    return corpus


def _print_session_qa_result(repo, result) -> None:
    qa = result.qa_result
    print(f"qa_session_pk={result.session.qa_session_pk}")
    print(f"qa_turn_pk={result.turn.qa_turn_pk}")
    print(f"turn_number={result.turn.turn_number}")
    print(f"resolution_mode={result.resolution.resolution_mode}")
    print(f"resolver_provider_call_count={result.resolution.provider_call_count}")
    print(f"resolver_input_tokens={'' if result.resolution.input_tokens is None else result.resolution.input_tokens}")
    print(f"resolver_output_tokens={'' if result.resolution.output_tokens is None else result.resolution.output_tokens}")
    print(f"resolver_estimated_cost_usd={'' if result.resolution.estimated_cost_usd is None else f'{result.resolution.estimated_cost_usd:.6f}'}")
    print(f"resolver_request_ids={result.resolution.request_ids_json}")
    print(f"resolved_question={result.resolution.resolved_question or ''}")
    refs = QASessionStore(repo.db_path).list_context_refs(result.turn.qa_turn_pk)
    print(f"context_ref_count={len(refs)}")
    for ref in refs:
        print(
            f"context_ref={ref.position}|source_turn_pk={ref.source_turn_pk}|"
            f"role={ref.context_role}|referent={ref.referent_json}"
        )
    if qa is None:
        print("qa_run_pk=")
        print("outcome=UNRESOLVED")
        print("provider_call_count=0")
        print("clarification_required=true")
        print(f"clarification_question={result.clarification_question or ''}")
        if result.turn.error_message:
            print(f"reason={result.turn.error_message}")
        return
    print(f"qa_run_pk={qa.qa_run_pk}")
    print(f"search_corpus_run_pk={qa.search_corpus_run_pk}")
    print(f"outcome={qa.outcome}")
    print(f"reused={str(qa.reused).lower()}")
    print(f"reused_from_qa_run_pk={qa.reused_from_qa_run_pk or ''}")
    print(f"provider_call_count={qa.provider_call_count}")
    print(f"input_tokens={'' if qa.input_tokens is None else qa.input_tokens}")
    print(f"output_tokens={'' if qa.output_tokens is None else qa.output_tokens}")
    print(f"estimated_cost_usd={'' if qa.estimated_cost_usd is None else f'{qa.estimated_cost_usd:.6f}'}")
    metrics = GroundedQAStore(repo.db_path).coverage_metrics(qa.qa_run_pk)
    if metrics.subquestion_count:
        print(
            f"coverage={metrics.coverage}|subquestions={metrics.subquestion_count}|"
            f"covered={metrics.covered_subquestion_count}|"
            f"subquestion_coverage={metrics.subquestion_coverage:.6f}|"
            f"factual_answer_units={metrics.factual_answer_unit_count}|"
            f"supported_answer_units={metrics.supported_answer_unit_count}|"
            f"citation_coverage={metrics.citation_coverage:.6f}"
        )
    print("answer:")
    print(qa.answer_text)
    if qa.reason:
        print(f"reason={qa.reason}")
    used = {c for unit in qa.answer_units for c in unit.citations}
    for item in qa.evidence_items:
        if item.citation_id not in used:
            continue
        relation = (
            f"|relation_pk={item.relation_pk}|relation_evidence_pk={item.relation_evidence_pk}"
            if item.item_type == "RELATION" else ""
        )
        print(
            f"citation={item.citation_id}|type={item.item_type}|lecture_id={item.lecture_id}|"
            f"graph_run_pk={item.graph_run_pk}|section_pk={item.section_pk}|claim_pk={item.claim_pk}|"
            f"evidence_pk={item.evidence_pk}{relation}|source={item.source_type}|excerpt={item.excerpt}"
        )


def cmd_start_qa_session(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    corpus = _resolve_completed_search_corpus_for_qa(repo, args, command="start-qa-session")
    session = QASessionStore(repo.db_path).create_session(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        default_lecture_id=args.lecture_id,
    )
    print(f"qa_session_pk={session.qa_session_pk}")
    print(f"search_corpus_run_pk={session.search_corpus_run_pk}")
    print(f"default_lecture_id={session.default_lecture_id or ''}")
    print(f"status={session.status}")
    print(f"contract_version={session.contract_version}")
    print(f"created_at={session.created_at}")
    return 0


def cmd_ask_session(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    backend = OpenAIGroundedQABackend(config=app_config.grounded_qa)
    result = ConversationalQAService(
        repository=repo, config=app_config.grounded_qa, backend=backend,
    ).ask(
        qa_session_pk=args.qa_session_pk,
        message=args.message,
        lecture_id=args.lecture_id,
        reuse=not args.no_reuse,
    )
    _print_session_qa_result(repo, result)
    return 0


def cmd_list_qa_sessions(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap_read_only(args.config, args.courses)
    if bool(args.course) != bool(args.term):
        raise ValueError("list-qa-sessions requires --course and --term together")
    course_pk = None
    if args.course:
        course = repo.get_course(args.course, args.term)
        if course is None:
            raise KeyError(f"Course not found: {args.course}/{args.term}")
        course_pk = course.course_pk
    store = QASessionStore(repo.db_path)
    for session in store.list_sessions(course_pk=course_pk, limit=args.limit):
        turns = store.list_turns(session.qa_session_pk)
        print(
            f"qa_session_pk={session.qa_session_pk}|search_corpus_run_pk={session.search_corpus_run_pk}|"
            f"status={session.status}|default_lecture_id={session.default_lecture_id or ''}|"
            f"turn_count={len(turns)}|created_at={session.created_at}|updated_at={session.updated_at}"
        )
    return 0


def cmd_show_qa_session(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap_read_only(args.config, args.courses)
    store = QASessionStore(repo.db_path)
    qa_store = GroundedQAStore(repo.db_path)
    session = store.get_session(args.qa_session_pk)
    if session is None:
        raise KeyError(f"Q&A session not found: {args.qa_session_pk}")
    print(f"qa_session_pk={session.qa_session_pk}")
    print(f"search_corpus_run_pk={session.search_corpus_run_pk}")
    print(f"default_lecture_id={session.default_lecture_id or ''}")
    print(f"status={session.status}")
    print(f"contract_version={session.contract_version}")
    print(f"created_at={session.created_at}")
    print(f"updated_at={session.updated_at}")
    print(f"closed_at={session.closed_at or ''}")
    turns = store.list_turns(session.qa_session_pk)
    print(f"turn_count={len(turns)}")
    for turn in turns:
        resolution = store.load_resolution(turn.qa_turn_pk)
        qa_run = qa_store.get_run(turn.qa_run_pk) if turn.qa_run_pk else None
        print(
            f"turn={turn.turn_number}|qa_turn_pk={turn.qa_turn_pk}|status={turn.status}|"
            f"lecture_id={turn.lecture_id or ''}|qa_run_pk={turn.qa_run_pk or ''}|"
            f"resolution_mode={'' if resolution is None else resolution.resolution_mode}|"
            f"resolver_provider_calls={0 if resolution is None else resolution.provider_call_count}|"
            f"outcome={'' if qa_run is None else (qa_run.outcome or '')}|"
            f"reused_from_qa_run_pk={'' if qa_run is None else (qa_run.reused_from_qa_run_pk or '')}"
        )
        print(f"user_message={turn.turn_number}|{turn.user_message}")
        if resolution is not None:
            print(f"resolved_question={turn.turn_number}|{resolution.resolved_question or ''}")
            print(
                f"resolver_usage={turn.turn_number}|provider_calls={resolution.provider_call_count}|"
                f"input_tokens={'' if resolution.input_tokens is None else resolution.input_tokens}|"
                f"output_tokens={'' if resolution.output_tokens is None else resolution.output_tokens}|"
                f"estimated_cost_usd={'' if resolution.estimated_cost_usd is None else f'{resolution.estimated_cost_usd:.6f}'}|"
                f"request_ids={resolution.request_ids_json}"
            )
            for ref in store.list_context_refs(turn.qa_turn_pk):
                print(
                    f"context_ref={turn.turn_number}:{ref.position}|source_turn_pk={ref.source_turn_pk}|"
                    f"role={ref.context_role}|referent={ref.referent_json}"
                )
        if qa_run is not None and qa_run.answer_text is not None:
            print(f"answer={turn.turn_number}|{qa_run.answer_text}")
        if turn.status == "FAILED":
            print(f"turn_error={turn.turn_number}|{turn.error_code or ''}|{turn.error_message or ''}")
    return 0


def cmd_close_qa_session(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    session = QASessionStore(repo.db_path).close_session(args.qa_session_pk)
    print(f"qa_session_pk={session.qa_session_pk}")
    print(f"status={session.status}")
    print(f"closed_at={session.closed_at or ''}")
    return 0


def cmd_list_qa_runs(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap_read_only(args.config, args.courses)
    if bool(args.course) != bool(args.term):
        raise ValueError("list-qa-runs requires --course and --term together")
    course_pk = None
    if args.course:
        course = repo.get_course(args.course, args.term)
        if course is None:
            raise KeyError(f"Course not found: {args.course}/{args.term}")
        course_pk = course.course_pk
    rows = GroundedQAStore(repo.db_path).list_runs(course_pk=course_pk, limit=args.limit)
    for run in rows:
        print(
            f"qa_run_pk={run.qa_run_pk}|search_corpus_run_pk={run.search_corpus_run_pk}|"
            f"status={run.status}|outcome={run.outcome or ''}|lecture_id={run.lecture_id or ''}|"
            f"reused_from_qa_run_pk={run.reused_from_qa_run_pk or ''}|provider_calls={run.provider_call_count}|"
            f"created_at={run.created_at}"
        )
    return 0


def cmd_show_qa_run(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap_read_only(args.config, args.courses)
    store = GroundedQAStore(repo.db_path)
    run = store.get_run(args.qa_run_pk)
    if run is None:
        raise KeyError(f"Grounded Q&A run not found: {args.qa_run_pk}")
    print(f"qa_run_pk={run.qa_run_pk}")
    print(f"search_corpus_run_pk={run.search_corpus_run_pk}")
    print(f"status={run.status}")
    print(f"outcome={run.outcome or ''}")
    print(f"lecture_id={run.lecture_id or ''}")
    print(f"reused_from_qa_run_pk={run.reused_from_qa_run_pk or ''}")
    print(f"provider_call_count={run.provider_call_count}")
    print(f"created_at={run.created_at}")
    print(f"completed_at={run.completed_at or ''}")
    plan = store.load_plan(run.qa_run_pk)
    if plan is not None:
        print(f"plan_status={plan.validation_status}")
        print(f"plan_version={plan.plan_version}")
        print(f"planner_mode={plan.planner_mode}")
        print(f"planner_prompt_version={plan.planner_prompt_version}")
        print(f"planner_provider_call_count={plan.provider_call_count}")
        print(f"request_key_hash={plan.request_key_hash}")
        if plan.validation_error:
            print(f"plan_error={plan.validation_error}")
        for item in store.load_subquestions(run.qa_run_pk):
            print(
                f"subquestion={item.subquestion_id}|kind={item.kind}|status={item.status}|"
                f"coverage={item.coverage_state or ''}|text={item.text}|"
                f"anchors={item.anchor_ids_json}|operations={item.operations_json}|relations={item.relation_types_json}"
            )
        for step in store.load_retrieval_steps(run.qa_run_pk):
            print(
                f"retrieval_step={step.position}|operation={step.operation_type}|hop={step.hop_depth}|"
                f"graph_run_pk={step.graph_run_pk or ''}|input={step.input_json}|result={step.result_json}"
            )
        for comparison in store.load_comparisons(run.qa_run_pk):
            scope = json.loads(comparison.scope_json)
            print(
                f"comparison={comparison.qa_comparison_pk}|scope={comparison.scope_type}|"
                f"class={comparison.variation_class}|subquestion={scope.get('subquestion_id', '')}|"
                f"analyzer_prompt_version={scope.get('analyzer_prompt_version', '')}|"
                f"provider_calls={scope.get('provider_call_count', 0)}|rationale={comparison.rationale}"
            )
            for item in store.load_comparison_evidence(comparison.qa_comparison_pk):
                print(
                    f"comparison_evidence={comparison.qa_comparison_pk}|side={item.side_label}|"
                    f"citation={item.citation_id}"
                )
        metrics = store.coverage_metrics(run.qa_run_pk)
        if metrics.subquestion_count:
            print(
                f"coverage={metrics.coverage}|subquestions={metrics.subquestion_count}|"
                f"covered={metrics.covered_subquestion_count}|"
                f"subquestion_coverage={metrics.subquestion_coverage:.6f}|"
                f"factual_answer_units={metrics.factual_answer_unit_count}|"
                f"supported_answer_units={metrics.supported_answer_unit_count}|"
                f"citation_coverage={metrics.citation_coverage:.6f}"
            )
    if run.status == "FAILED":
        print(f"error_code={run.error_code or ''}")
        print(f"error_message={run.error_message or ''}")
        return 0
    result = store.load_result(run.qa_run_pk)
    print("answer:")
    print(result.answer_text)
    if result.reason:
        print(f"reason={result.reason}")
    used = {c for unit in result.answer_units for c in unit.citations}
    for item in result.evidence_items:
        if item.citation_id not in used:
            continue
        relation = (
            f"|relation_pk={item.relation_pk}|relation_evidence_pk={item.relation_evidence_pk}"
            if item.item_type == "RELATION" else ""
        )
        print(
            f"citation={item.citation_id}|type={item.item_type}|lecture_id={item.lecture_id}|"
            f"graph_run_pk={item.graph_run_pk}|section_pk={item.section_pk}|claim_pk={item.claim_pk}|"
            f"evidence_pk={item.evidence_pk}{relation}|source={item.source_type}|excerpt={item.excerpt}"
        )
    for position, unit in enumerate(result.answer_units, start=1):
        print(
            f"answer_unit={position}|grounding_verdict={unit.grounding_verdict or ''}|"
            f"subquestions={json.dumps(list(unit.subquestion_ids), ensure_ascii=False, separators=(',', ':'))}|"
            f"grounding_rationale={unit.grounding_rationale or ''}"
        )
    return 0


def cmd_list_canonical_transcripts(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    lecture = repo.get_lecture(args.lecture_id)
    if lecture is None:
        raise KeyError(f"Lecture not found: {args.lecture_id}")
    versions = repo.list_golden_transcript_versions(lecture.lecture_pk)
    print(f"lecture_id={lecture.lecture_id}")
    print(f"canonical_version_count={len(versions)}")
    print("storage_backend=golden_transcript_versions")
    for item in versions:
        links = repo.list_golden_transcript_resolution_links(item.golden_pk)
        artifact_kind, legacy_source = classify_canonical_version(item)
        print(
            f"canonical={item.version_number}|pk={item.golden_pk}|kind={artifact_kind}|"
            f"legacy_source={str(legacy_source).lower()}|canonical_equivalent=true|"
            f"producer={item.producer_version}|raw_snapshot_hash={item.raw_snapshot_hash}|"
            f"resolution_snapshot_hash={item.resolution_snapshot_hash}|"
            f"resolution_link_count={len(links)}|sha256={item.sha256}|artifact={item.artifact_path}"
        )
    return 0


def cmd_materialize_golden_transcript(args: argparse.Namespace) -> int:
    # Backward-compatible alias only. It intentionally delegates to the Canonical
    # materializer so future snapshots are never created under new golden_* paths.
    app_config, _, repo = bootstrap(args.config, args.courses)
    result = _canonical_materializer(app_config, repo).materialize(lecture_id=args.lecture_id)
    _print_canonical_result(result, legacy_command_alias=True)
    _write_canonical_audit(result, getattr(args, "audit_json", None))
    return 0


def cmd_list_golden_transcripts(args: argparse.Namespace) -> int:
    # Keep the old command operational, but make the migration explicit.
    print("legacy_command_alias=true")
    print("replacement_command=list-canonical-transcripts")
    _, _, repo = bootstrap(args.config, args.courses)
    lecture = repo.get_lecture(args.lecture_id)
    if lecture is None:
        raise KeyError(f"Lecture not found: {args.lecture_id}")
    versions = repo.list_golden_transcript_versions(lecture.lecture_pk)
    print(f"lecture_id={lecture.lecture_id}")
    print(f"golden_version_count={len(versions)}")
    print(f"canonical_version_count={len(versions)}")
    for item in versions:
        links = repo.list_golden_transcript_resolution_links(item.golden_pk)
        artifact_kind, legacy_source = classify_canonical_version(item)
        print(
            f"golden={item.version_number}|pk={item.golden_pk}|producer={item.producer_version}|"
            f"kind={artifact_kind}|legacy_source={str(legacy_source).lower()}|"
            f"canonical_equivalent=true|raw_snapshot_hash={item.raw_snapshot_hash}|"
            f"resolution_snapshot_hash={item.resolution_snapshot_hash}|"
            f"resolution_link_count={len(links)}|sha256={item.sha256}|artifact={item.artifact_path}"
        )
    return 0



def _benchmark_service(app_config, repo) -> BenchmarkService:
    return BenchmarkService(
        repository=repo,
        gold_root=app_config.paths.data_dir / "evaluation" / "gold_reference",
    )


def cmd_benchmark_add_sample(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    result = _benchmark_service(app_config, repo).add_sample(
        lecture_id=args.lecture_id,
        segment_id=args.segment_id,
        sample_kind=args.sample_kind,
        sample_id=getattr(args, "sample_id", None),
        notes=getattr(args, "notes", None),
    )
    sample = result.sample
    print(f"lecture_id={args.lecture_id}")
    print(f"sample_pk={sample.sample_pk}")
    print(f"sample_id={sample.sample_id}")
    print(f"sample_kind={sample.sample_kind}")
    print(f"segment_id={result.segment_id}")
    print(f"start_sec={result.start_sec:.3f}")
    print(f"end_sec={result.end_sec:.3f}")
    print(f"raw_snapshot_hash={sample.raw_snapshot_hash}")
    print(f"reused={str(result.reused).lower()}")
    return 0


def cmd_benchmark_list_samples(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    lecture = repo.get_lecture(args.lecture_id)
    if lecture is None:
        raise KeyError(f"Lecture not found: {args.lecture_id}")
    samples = repo.list_benchmark_samples(lecture.lecture_pk)
    raw_segments = {
        item.segment_pk: item
        for item in repo.list_transcript_segments(lecture_pk=lecture.lecture_pk, transcript_level="RAW")
    }
    print(f"lecture_id={lecture.lecture_id}")
    print(f"benchmark_sample_count={len(samples)}")
    for item in samples:
        segment = raw_segments.get(item.segment_pk)
        latest = repo.get_latest_gold_reference_version(item.sample_pk)
        print(
            f"sample={item.sample_id}|pk={item.sample_pk}|kind={item.sample_kind}|"
            f"segment={segment.segment_id if segment else ''}|"
            f"start={segment.start_sec if segment else ''}|end={segment.end_sec if segment else ''}|"
            f"gold_reference_version={latest.version_number if latest else 0}|"
            f"raw_snapshot_hash={item.raw_snapshot_hash}"
        )
    return 0


def cmd_benchmark_export_reference_template(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    path = _benchmark_service(app_config, repo).export_reference_template(
        sample_pk=args.sample_pk,
        output_path=args.output,
    )
    print(f"sample_pk={args.sample_pk}")
    print(f"template_path={path}")
    print("template_is_gold_reference=false")
    print("next_step=listen_to_selected_audio_and_edit_this_text_then_run_benchmark-set-gold-reference")
    return 0


def _technical_terms_from_args(args: argparse.Namespace) -> list[str]:
    terms = list(getattr(args, "technical_term", None) or [])
    terms_file = getattr(args, "technical_terms_file", None)
    if terms_file:
        path = Path(terms_file).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Technical-term file not found: {path}")
        for line in path.read_text(encoding="utf-8").splitlines():
            value = line.strip()
            if value and not value.startswith("#"):
                terms.append(value)
    return terms


def cmd_benchmark_set_gold_reference(args: argparse.Namespace) -> int:
    app_config, _, repo = bootstrap(args.config, args.courses)
    result = _benchmark_service(app_config, repo).set_gold_reference(
        sample_pk=args.sample_pk,
        reference_file=args.reference_file,
        technical_terms=_technical_terms_from_args(args),
        annotator=getattr(args, "annotator", None),
        notes=getattr(args, "notes", None),
        human_verified=bool(getattr(args, "human_verified", False)),
    )
    print(f"lecture_id={result.lecture_id}")
    print(f"sample_id={result.sample_id}")
    print(f"sample_pk={result.sample_pk}")
    print(f"gold_reference_pk={result.gold_reference_pk}")
    print(f"version_number={result.version_number}")
    print("human_verified_reference=true")
    print(f"technical_term_count={len(result.technical_terms)}")
    print(f"artifact_path={result.artifact_path}")
    print(f"text_path={result.text_path}")
    print(f"sha256={result.sha256}")
    print(f"text_sha256={result.text_sha256}")
    print(f"reused={str(result.reused).lower()}")
    return 0


def cmd_benchmark_list_gold_references(args: argparse.Namespace) -> int:
    import json

    _, _, repo = bootstrap(args.config, args.courses)
    sample = repo.get_benchmark_sample(args.sample_pk)
    if sample is None:
        raise KeyError(f"Benchmark sample not found: {args.sample_pk}")
    versions = repo.list_gold_reference_versions(sample.sample_pk)
    print(f"sample_pk={sample.sample_pk}")
    print(f"sample_id={sample.sample_id}")
    print(f"gold_reference_version_count={len(versions)}")
    for item in versions:
        terms = json.loads(item.technical_terms_json)
        print(
            f"gold_reference={item.version_number}|pk={item.gold_reference_pk}|"
            f"technical_term_count={len(terms)}|text_sha256={item.text_sha256}|"
            f"artifact={item.artifact_path}"
        )
    return 0


def _fmt_metric(value) -> str:
    return "NA" if value is None else f"{float(value):.6f}"


def cmd_benchmark_evaluate(args: argparse.Namespace) -> int:
    import json

    app_config, _, repo = bootstrap(args.config, args.courses)
    service = _benchmark_service(app_config, repo)
    evaluator = BenchmarkEvaluator(
        repository=repo,
        benchmark_service=service,
        canonical_materializer=_canonical_materializer(app_config, repo),
        detector_version=app_config.ambiguity_detection.detector_version,
        report_root=app_config.paths.data_dir / "evaluation" / "reports",
    )
    result = evaluator.evaluate(lecture_id=args.lecture_id)
    summary = result.summary
    print(f"lecture_id={result.lecture_id}")
    print(f"evaluation_run_pk={result.evaluation_run_pk}")
    print(f"canonical_pk={result.canonical_pk}")
    print(f"canonical_version_number={result.canonical_version_number}")
    print(f"detector_version={result.detector_version}")
    print(f"metrics_version={result.metrics_version}")
    print(f"benchmark_set_hash={result.benchmark_set_hash}")
    print(f"evaluated_sample_count={result.sample_count}")
    print(f"missing_gold_reference_count={result.missing_gold_reference_count}")
    print(f"raw_wer={_fmt_metric(summary['raw']['wer'])}")
    print(f"canonical_wer={_fmt_metric(summary['canonical']['wer'])}")
    print(f"wer_improvement={_fmt_metric(summary['improvement']['wer_delta_raw_minus_canonical'])}")
    print(f"raw_cer={_fmt_metric(summary['raw']['cer'])}")
    print(f"canonical_cer={_fmt_metric(summary['canonical']['cer'])}")
    print(f"raw_technical_term_recall={_fmt_metric(summary['raw']['technical_term_recall'])}")
    print(f"canonical_technical_term_recall={_fmt_metric(summary['canonical']['technical_term_recall'])}")
    print(f"detection_precision={_fmt_metric(summary['stage7']['detection_precision'])}")
    print(f"detection_recall={_fmt_metric(summary['stage7']['detection_recall'])}")
    print(f"candidate_top1_recall={_fmt_metric(summary['stage7']['candidate_top1_recall'])}")
    print(f"candidate_top3_recall={_fmt_metric(summary['stage7']['candidate_top3_recall'])}")
    print(f"auto_resolution_precision={_fmt_metric(summary['stage7']['auto_resolution_precision'])}")
    print(f"unsupported_auto_resolution_rate={_fmt_metric(summary['stage7']['unsupported_auto_resolution_rate'])}")
    print(f"correction_coverage={_fmt_metric(summary['stage7']['correction_coverage'])}")
    print(f"erroneous_correction_rate={_fmt_metric(summary['stage7']['erroneous_correction_rate'])}")
    print(f"report_path={result.report_path}")
    print(f"sha256={result.sha256}")
    print(f"reused={str(result.reused).lower()}")
    if getattr(args, "audit_json", None):
        path = Path(args.audit_json).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as handle:
            json.dump(result.to_dict(), handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        print(f"audit_json={path}")
    return 0


def cmd_benchmark_show_errors(args: argparse.Namespace) -> int:
    import json

    app_config, _, repo = bootstrap(args.config, args.courses)
    service = _benchmark_service(app_config, repo)
    evaluator = BenchmarkEvaluator(
        repository=repo,
        benchmark_service=service,
        canonical_materializer=_canonical_materializer(app_config, repo),
        detector_version=app_config.ambiguity_detection.detector_version,
        report_root=app_config.paths.data_dir / "evaluation" / "reports",
    )
    result = evaluator.analyze_errors(
        lecture_id=args.lecture_id,
        sample_id=args.sample_id,
        context_words=args.context_words,
    )
    payload = result.to_dict()
    print(f"lecture_id={result.lecture_id}")
    print(f"sample_id={result.sample_id}")
    print(f"sample_pk={result.sample_pk}")
    print(f"sample_kind={result.sample_kind}")
    print(f"segment_id={result.segment_id}")
    print(f"gold_reference_pk={result.gold_reference_pk}")
    print(f"gold_reference_version={result.gold_reference_version}")
    print(f"canonical_pk={result.canonical_pk}")
    print(f"canonical_version_number={result.canonical_version_number}")
    print(f"analysis_version={result.analysis_version}")
    print(f"alignment_version={result.alignment_version}")
    print(f"taxonomy_version={result.taxonomy_version}")
    print(f"raw_error_count={result.raw_error_count}")
    print(f"canonical_error_count={result.canonical_error_count}")
    print(f"fixed_error_count={result.fixed_error_count}")
    print(f"remaining_error_count={result.remaining_error_count}")
    print(f"introduced_error_count={result.introduced_error_count}")
    print("raw_edit_counts=" + json.dumps(result.raw_edit_counts, ensure_ascii=False, sort_keys=True))
    print("canonical_edit_counts=" + json.dumps(result.canonical_edit_counts, ensure_ascii=False, sort_keys=True))
    print("raw_taxonomy_counts=" + json.dumps(result.raw_taxonomy_counts, ensure_ascii=False, sort_keys=True))
    print("canonical_taxonomy_counts=" + json.dumps(result.canonical_taxonomy_counts, ensure_ascii=False, sort_keys=True))
    for item in result.raw_errors:
        print("raw_error=" + json.dumps(item, ensure_ascii=False, separators=(",", ":")))
    for item in result.canonical_errors:
        print("canonical_error=" + json.dumps(item, ensure_ascii=False, separators=(",", ":")))
    if getattr(args, "audit_json", None):
        path = Path(args.audit_json).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        print(f"audit_json={path}")
    return 0


def cmd_benchmark_list_runs(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    lecture = repo.get_lecture(args.lecture_id)
    if lecture is None:
        raise KeyError(f"Lecture not found: {args.lecture_id}")
    runs = repo.list_benchmark_evaluation_runs(lecture.lecture_pk)
    print(f"lecture_id={lecture.lecture_id}")
    print(f"evaluation_run_count={len(runs)}")
    for item in runs:
        print(
            f"evaluation_run={item.evaluation_run_pk}|canonical_pk={item.canonical_pk}|"
            f"detector={item.detector_version}|metrics={item.metrics_version}|"
            f"sample_count={item.sample_count}|benchmark_set_hash={item.benchmark_set_hash}|"
            f"sha256={item.sha256}|report={item.report_path}"
        )
    return 0

def cmd_show_lecture(args: argparse.Namespace) -> int:
    _, _, repo = bootstrap(args.config, args.courses)
    lecture = repo.get_lecture(args.lecture_id)
    if lecture is None:
        raise KeyError(f"Lecture not found: {args.lecture_id}")
    job = repo.get_pipeline_job_for_lecture(lecture.lecture_pk)
    recording = repo.get_recording_for_lecture(lecture.lecture_pk)
    markers = repo.list_markers(lecture.lecture_pk)

    print(f"lecture_id={lecture.lecture_id}")
    print(f"lecture_status={lecture.status}")
    print(f"started_at={lecture.started_at}")
    print(f"ended_at={lecture.ended_at}")
    if job:
        print(f"job_pk={job.job_pk}")
        print(f"job_state={job.state}")
        print(f"job_attempt_count={job.attempt_count}")
    if recording:
        print(f"recording_path={recording.master_audio_path}")
        print(f"recording_duration_sec={recording.duration_sec}")
        print(f"recording_sha256={recording.sha256}")
        print(f"recording_quality_status={recording.quality_status}")
        source = repo.get_recording_source_for_lecture(lecture.lecture_pk)
        if source is not None:
            print(f"recording_source={source.source_type}")
            print(f"recording_source_format={source.original_format}")
            print(f"recording_source_sha256={source.source_sha256}")
            print(f"recording_source_preserved_path={source.preserved_path}")
        else:
            print("recording_source=RECORDER")
    else:
        print("recording_path=None")
    raw_transcript = repo.get_latest_artifact(
        lecture_pk=lecture.lecture_pk,
        artifact_type="RAW_TRANSCRIPT_JSON",
    )
    if raw_transcript:
        print(f"raw_transcript_path={raw_transcript.file_path}")
    else:
        print("raw_transcript_path=None")
    print(f"marker_count={len(markers)}")
    for marker in markers:
        note = f" note={marker.note}" if marker.note else ""
        print(f"marker={marker.marker_type}@{marker.timestamp_sec:.3f}s{note}")
    bindings = repo.list_lecture_resource_bindings(lecture.lecture_pk)
    print(f"primary_resource_count={len(bindings)}")
    for binding in bindings:
        resource = repo.get_resource(binding.resource_pk)
        if resource is not None:
            print(
                f"primary_resource={resource.resource_pk}|version={binding.version_pk}|"
                f"file={resource.file_name or resource.file_path_or_url}"
            )
    return 0



def cmd_purge_lectures(args: argparse.Namespace) -> int:
    app_config = load_app_config(args.config)
    configure_logging(app_config)
    service = LecturePurgeService(
        db_path=app_config.paths.db_path,
        data_dir=app_config.paths.data_dir,
    )
    plan = service.plan(
        course_code=args.course,
        term=args.term,
        keep_lecture_ids=args.keep_lecture_id,
    )

    mode = "EXECUTE" if args.confirm else "DRY_RUN"
    print(f"mode={mode}")
    print(f"course={plan.course_code}/{plan.term}")
    for lecture_id in plan.keep_lecture_ids:
        print(f"keep_lecture={lecture_id}")
    for lecture_id in plan.purge_lecture_ids:
        print(f"purge_lecture={lecture_id}")
    for corpus_pk in plan.contaminated_search_corpus_run_pks:
        print(f"purge_search_corpus_run_pk={corpus_pk}")
    print(f"purge_lecture_count={len(plan.purge_lecture_ids)}")
    print(f"purge_row_count={plan.total_rows}")
    for table, count in sorted(plan.row_counts.items()):
        print(f"row_count={table}|{count}")
    for path in plan.managed_paths:
        print(f"managed_path_to_quarantine={path}")
    for path in plan.external_paths:
        print(f"external_path_preserved={path}")

    if not args.confirm:
        print("dry_run=true")
        print("next=Re-run the exact command with --confirm after reviewing every purge_lecture and path.")
        return 0

    result = service.execute(plan)
    print("dry_run=false")
    print(f"backup_path={result.backup_path}")
    print(f"quarantine_dir={result.quarantine_dir}")
    print(f"moved_path_count={len(result.moved_paths)}")
    for source, destination in result.moved_paths:
        print(f"quarantined={source}|{destination}")
    print("purge_status=COMPLETED")
    return 0

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lecturevault")
    parser.add_argument("--config", default="config/app.yaml")
    parser.add_argument("--courses", default="config/courses.yaml")

    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="Initialize directories, database, and configured courses")
    init.set_defaults(func=cmd_init)

    list_courses = sub.add_parser("list-courses", help="List configured courses")
    list_courses.set_defaults(func=cmd_list_courses)

    create = sub.add_parser("create-lecture", help="Create one lecture and its pipeline job")
    create.add_argument("--course", required=True)
    create.add_argument("--term", required=True)
    create.add_argument("--sequence", type=int, required=True)
    create.add_argument("--date", required=True, help="YYYY-MM-DD")
    create.set_defaults(func=cmd_create_lecture)

    devices = sub.add_parser("list-input-devices", help="List microphone-capable input devices")
    devices.set_defaults(func=cmd_list_input_devices)

    probe_devices = sub.add_parser(
        "probe-input-devices",
        help="Open/close-test input devices and show the recommended usable microphone",
    )
    probe_devices.add_argument("--sample-rate", type=int, default=48_000)
    probe_devices.set_defaults(func=cmd_probe_input_devices)

    gui = sub.add_parser(
        "gui",
        help="Launch the LectureVault Recorder GUI with cumulative lecture-resource attachments",
    )
    gui.set_defaults(func=cmd_gui)

    review_console = sub.add_parser(
        "review-console",
        help="Launch the Stage 12.2 Review Console for pipeline status, transcript review, and audio evidence",
    )
    review_console.add_argument("--lecture-id")
    review_console.add_argument("--vault-path")
    review_console.add_argument("--lecture-notes-dir")
    review_console.add_argument("--concepts-dir")
    review_console.set_defaults(func=cmd_review_console)

    record = sub.add_parser("record", help="Record audio for an existing lecture")
    record.add_argument("--lecture-id", required=True)
    record.add_argument("--device", default="default", help="Device id, unique name fragment, or 'default'")
    record.add_argument("--sample-rate", type=int, default=48_000)
    record.add_argument("--blocksize", type=int, default=2_048)
    record.add_argument("--duration", type=float, help="Non-interactive recording duration in seconds")
    record.add_argument("--retry", action="store_true", help="Retry only when job state is FAILED_RECORDING")
    record.set_defaults(func=cmd_record)

    process_audio = sub.add_parser(
        "process-audio",
        help="Run Stage 3 validation, quality analysis, VAD, and chunking",
    )
    process_audio.add_argument("--lecture-id", required=True)
    process_audio.add_argument(
        "--retry",
        action="store_true",
        help="Retry a lecture currently in FAILED_AUDIO",
    )
    process_audio.add_argument(
        "--no-materialize-chunks",
        action="store_true",
        help="Create the deterministic chunk plan without writing chunk WAV files",
    )
    process_audio.set_defaults(func=cmd_process_audio)

    import_audio = sub.add_parser(
        "import-audio",
        help="Import an existing recording, preserve the source, and create canonical WAV",
    )
    import_audio.add_argument("--file", required=True, help="Existing .wav/.m4a/.mp3/.aac/.flac/.mp4")
    import_audio.add_argument("--course", required=True)
    import_audio.add_argument("--term", required=True)
    import_audio.add_argument("--sequence", type=int, required=True)
    import_audio.add_argument("--date", required=True, help="YYYY-MM-DD")
    import_audio.add_argument(
        "--no-process-audio",
        action="store_true",
        help="Stop at RECORDED instead of automatically running Stage 3",
    )
    import_audio.set_defaults(func=cmd_import_audio)

    import_batch = sub.add_parser(
        "import-audio-batch",
        help="Import recordings from CSV columns file,course,term,date,sequence",
    )
    import_batch.add_argument("--manifest", required=True)
    import_batch.add_argument("--continue-on-error", action="store_true")
    import_batch.add_argument("--no-process-audio", action="store_true")
    import_batch.set_defaults(func=cmd_import_audio_batch)

    transcribe = sub.add_parser(
        "transcribe",
        help="Run Stage 4 multilingual GPT-Transcribe on Stage 3 chunks",
    )
    transcribe.add_argument("--lecture-id", required=True)
    transcribe.add_argument(
        "--keyword",
        action="append",
        default=[],
        help="Optional domain keyword hint; repeat for multiple terms",
    )
    transcribe.add_argument(
        "--model",
        help="Override the configured transcription model for this run",
    )
    transcribe.add_argument(
        "--retry",
        action="store_true",
        help="Resume a FAILED_STT job using already cached successful chunks",
    )
    transcribe.add_argument(
        "--auto-keywords",
        action="store_true",
        help="Add Stage 6 course-lexicon keywords to the STT request",
    )
    transcribe.add_argument(
        "--keyword-limit",
        type=int,
        default=40,
        help="Maximum number of auto-selected lexicon keyword strings",
    )
    transcribe.set_defaults(func=cmd_transcribe)

    show_transcript = sub.add_parser(
        "show-transcript",
        help="Show raw Stage 4 transcript chunk metadata and previews",
    )
    show_transcript.add_argument("--lecture-id", required=True)
    show_transcript.add_argument("--preview-chars", type=int, default=160)
    show_transcript.set_defaults(func=cmd_show_transcript)


    ingest_resources = sub.add_parser(
        "ingest-resources",
        help="Scan and parse course resources into structured Stage 5 blocks",
    )
    ingest_resources.add_argument("--course", required=True)
    ingest_resources.add_argument("--term", required=True)
    ingest_resources.add_argument("--force", action="store_true", help="Reparse unchanged resources")
    ingest_resources.add_argument("--fail-fast", action="store_true", help="Stop on the first parser failure")
    ingest_resources.set_defaults(func=cmd_ingest_resources)

    list_resources = sub.add_parser("list-resources", help="List registered course resources")
    list_resources.add_argument("--course", required=True)
    list_resources.add_argument("--term", required=True)
    list_resources.set_defaults(func=cmd_list_resources)

    show_resource = sub.add_parser("show-resource", help="Show one parsed resource and provenance previews")
    show_resource.add_argument("--resource-pk", required=True)
    show_resource.add_argument("--max-blocks", type=int, default=8)
    show_resource.add_argument("--preview-chars", type=int, default=180)
    show_resource.set_defaults(func=cmd_show_resource)

    ground_visuals = sub.add_parser(
        "ground-visuals",
        help="Render PDF/PPTX pages/slides and classify visual importance (Stage 5.5A)",
    )
    ground_visuals.add_argument("--course", required=True)
    ground_visuals.add_argument("--term", required=True)
    ground_visuals.add_argument("--resource-pk", help="Limit rendering to one resource")
    ground_visuals.add_argument("--force", action="store_true", help="Re-render existing visuals")
    ground_visuals.add_argument("--fail-fast", action="store_true")
    ground_visuals.set_defaults(func=cmd_ground_visuals)

    list_visuals = sub.add_parser("list-visuals", help="List rendered visuals for one resource")
    list_visuals.add_argument("--resource-pk", required=True)
    list_visuals.set_defaults(func=cmd_list_visuals)

    analyze_visuals = sub.add_parser(
        "analyze-visuals",
        help="Run multimodal AI only on selected rendered visuals (Stage 5.5B)",
    )
    analyze_visuals.add_argument("--resource-pk", required=True)
    analyze_visuals.add_argument(
        "--min-importance",
        default="VISUAL_RELEVANT",
        choices=["TEXT_ONLY", "TEXT_HEAVY", "VISUAL_RELEVANT", "VISUAL_CRITICAL"],
    )
    analyze_visuals.add_argument("--max-visuals", type=int)
    analyze_visuals.add_argument("--force", action="store_true")
    analyze_visuals.add_argument("--preview-chars", type=int, default=160)
    analyze_visuals.set_defaults(func=cmd_analyze_visuals)

    show_visual = sub.add_parser("show-visual", help="Show one rendered visual and AI analyses")
    show_visual.add_argument("--visual-pk", required=True)
    show_visual.add_argument("--preview-chars", type=int, default=220)
    show_visual.set_defaults(func=cmd_show_visual)

    build_lexicon = sub.add_parser(
        "build-lexicon",
        help="Build/reuse the Stage 6 grounded course technical lexicon",
    )
    build_lexicon.add_argument("--course", required=True)
    build_lexicon.add_argument("--term", required=True)
    build_lexicon.add_argument("--force", action="store_true")
    build_lexicon.set_defaults(func=cmd_build_lexicon)

    list_lexicon = sub.add_parser("list-lexicon", help="List ranked terms from the latest course lexicon")
    list_lexicon.add_argument("--course", required=True)
    list_lexicon.add_argument("--term", required=True)
    list_lexicon.add_argument("--limit", type=int, default=50)
    list_lexicon.add_argument("--min-score", type=float, default=0.0)
    list_lexicon.set_defaults(func=cmd_list_lexicon)

    show_lexicon_term = sub.add_parser("show-lexicon-term", help="Show aliases and provenance for one lexicon term")
    show_lexicon_term.add_argument("--term-pk", required=True)
    show_lexicon_term.add_argument("--max-evidence", type=int, default=12)
    show_lexicon_term.set_defaults(func=cmd_show_lexicon_term)

    lexicon_keywords = sub.add_parser(
        "lexicon-keywords",
        help="Rank/export Stage 6 terms for STT or downstream ambiguity context",
    )
    lexicon_keywords.add_argument("--course", required=True)
    lexicon_keywords.add_argument("--term", required=True)
    lexicon_keywords.add_argument("--lecture-id")
    lexicon_keywords.add_argument("--query")
    lexicon_keywords.add_argument("--limit", type=int, default=40, help="Term-selection candidate limit")
    lexicon_keywords.add_argument("--keyword-limit", type=int, default=40, help="Final keyword string limit")
    lexicon_keywords.add_argument("--no-aliases", action="store_true")
    lexicon_keywords.add_argument("--audit", action="store_true", help="Print quality/rank/dedup/alias decisions")
    lexicon_keywords.add_argument("--audit-json", help="Export source excerpts and decisions to a NEW JSON file (no overwrite)")
    lexicon_keywords.add_argument(
        "--semantic-router",
        choices=["auto", "off", "llm"],
        default="auto",
        help="Stage 6.2 semantic routing: auto follows config, off is deterministic only, llm opts into one cached OpenAI call",
    )
    lexicon_keywords.add_argument(
        "--semantic-force", action="store_true",
        help="Ignore the local semantic-routing cache and call the configured model again",
    )
    lexicon_keywords.add_argument(
        "--semantic-strict", action="store_true",
        help="Fail instead of falling back to deterministic routing when the semantic API/cache result is invalid",
    )
    lexicon_keywords.set_defaults(func=cmd_lexicon_keywords)

    detect_ambiguities = sub.add_parser(
        "detect-ambiguities",
        help="Detect Stage 7 technical-term and PRIMARY notebook code-identifier ambiguities",
    )
    detect_ambiguities.add_argument("--lecture-id", required=True)
    detect_ambiguities.add_argument(
        "--audit-json",
        help="Export the deterministic detection report to a NEW JSON file (no overwrite)",
    )
    detect_ambiguities.set_defaults(func=cmd_detect_ambiguities)

    resolve_ambiguities = sub.add_parser(
        "resolve-ambiguities",
        help="Run Stage 7.3 semantic resolution with a deterministic precision-first AUTO gate",
    )
    resolve_ambiguities.add_argument("--lecture-id", required=True)
    resolve_ambiguities.add_argument(
        "--force",
        action="store_true",
        help="Ignore the local Stage 7.3 semantic-resolution cache and call the configured model again",
    )
    resolve_ambiguities.add_argument(
        "--audit-json",
        help="Export the Stage 7.3 resolution report to a NEW JSON file (no overwrite)",
    )
    resolve_ambiguities.set_defaults(func=cmd_resolve_ambiguities)


    review_ambiguities = sub.add_parser(
        "review-ambiguities",
        help="List the Stage 7.4 human-review queue for the current detector",
    )
    review_ambiguities.add_argument("--lecture-id", required=True)
    review_ambiguities.add_argument(
        "--include-auto",
        action="store_true",
        help="Also show AUTO_RESOLVED ambiguities for optional human override",
    )
    review_ambiguities.add_argument(
        "--include-manual",
        action="store_true",
        help="Also show already manually accepted/rejected ambiguities",
    )
    review_ambiguities.set_defaults(func=cmd_review_ambiguities)

    accept_resolution = sub.add_parser(
        "accept-resolution",
        help="Append a MANUALLY_ACCEPTED resolution without modifying RAW transcript",
    )
    accept_resolution.add_argument("--ambiguity-pk", required=True)
    accept_resolution.add_argument("--candidate-pk")
    accept_resolution.add_argument(
        "--resolved-text",
        help="Human-verified correction text when no candidate is selected",
    )
    accept_resolution.add_argument("--reason")
    accept_resolution.set_defaults(func=cmd_accept_resolution)

    reject_resolution = sub.add_parser(
        "reject-resolution",
        help="Append MANUALLY_REJECTED and keep RAW text for an ambiguity",
    )
    reject_resolution.add_argument("--ambiguity-pk", required=True)
    reject_resolution.add_argument("--reason")
    reject_resolution.set_defaults(func=cmd_reject_resolution)

    show_resolved = sub.add_parser(
        "show-resolved-transcript",
        help="Render the Stage 7.4 resolved transcript view from RAW plus current accepted overlays",
    )
    show_resolved.add_argument("--lecture-id", required=True)
    show_resolved.add_argument(
        "--audit-json",
        help="Export the resolved view and ambiguity metadata to a NEW JSON file",
    )
    show_resolved.set_defaults(func=cmd_show_resolved_transcript)

    materialize_canonical = sub.add_parser(
        "materialize-canonical-transcript",
        help="Freeze the automatic immutable/versioned Canonical Transcript (not a human gold reference)",
    )
    materialize_canonical.add_argument("--lecture-id", required=True)
    materialize_canonical.add_argument(
        "--audit-json",
        help="Export the Stage 7.5.1 canonical materialization result to a NEW JSON file",
    )
    materialize_canonical.set_defaults(func=cmd_materialize_canonical_transcript)

    extract_claims = sub.add_parser(
        "extract-claims",
        help="Extract grounded atomic lecture claims from one immutable Canonical Transcript",
    )
    extract_claims.add_argument("--lecture-id", required=True)
    extract_claims.add_argument(
        "--canonical-pk",
        help="Pin one Canonical version; defaults to the latest version for the lecture",
    )
    extract_claims.add_argument(
        "--speaker-role",
        help="Explicit speaker role such as TA or PROFESSOR; defaults to UNKNOWN",
    )
    extract_claims.add_argument(
        "--speaker-label",
        help="Optional human-readable speaker label; no diarization or identity inference is performed",
    )
    extract_claims.set_defaults(func=cmd_extract_claims)

    group_concepts = sub.add_parser(
        "group-concepts",
        help="Normalize and group grounded atomic claims into Stage 9-ready concept sections",
    )
    group_concepts.add_argument("--lecture-id", required=True)
    group_concepts.add_argument(
        "--claim-run-pk",
        required=True,
        help="Pin the completed atomic-claim extraction run to group",
    )
    group_concepts.set_defaults(func=cmd_group_concepts)

    generate_note = sub.add_parser(
        "generate-note",
        help="Generate a grounded bilingual Stage 9 draft from pinned Stage 8 claim/grouping runs",
    )
    generate_note.add_argument("--lecture-id", required=True)
    generate_note.add_argument("--claim-run-pk", required=True)
    generate_note.add_argument("--grouping-run-pk", required=True)
    generate_note.set_defaults(func=cmd_generate_note)

    verify_note = sub.add_parser(
        "verify-note",
        help="Independently verify one completed Stage 9 bilingual note and compute publication gates",
    )
    verify_note.add_argument("--lecture-id", required=True)
    verify_note.add_argument(
        "--note-run-pk",
        required=True,
        help="Pin the completed Stage 9 note run to verify",
    )
    verify_note.set_defaults(func=cmd_verify_note)

    plan_resolution = sub.add_parser(
        "plan-verification-resolution",
        help="Create immutable Stage 10.3 resolution proposals for blocking verification findings",
    )
    plan_resolution.add_argument("--verification-run-pk", required=True)
    plan_resolution.set_defaults(func=cmd_plan_verification_resolution)

    list_resolution = sub.add_parser(
        "list-verification-resolutions",
        help="List Stage 10.3 resolution proposals and approval state",
    )
    list_resolution.add_argument("--resolution-run-pk", required=True)
    list_resolution.set_defaults(func=cmd_list_verification_resolutions)

    set_resolution = sub.add_parser(
        "set-verification-resolution",
        help="Approve/apply/reject one verification resolution and optionally attach an immutable override",
    )
    set_resolution.add_argument("--resolution-pk", required=True)
    set_resolution.add_argument("--action", choices=[
        "REWRITE_SUMMARY_TO_EVIDENCE", "ADD_SUPPORTING_CLAIM", "REVISE_CLAIM_TO_EVIDENCE",
        "OMIT_AI_ENRICHMENT", "ACCEPT_RESOURCE_CONFLICT", "KEEP_HOLD"
    ])
    set_resolution.add_argument("--state", choices=["HUMAN_APPROVED", "APPLIED", "REJECTED"], default="APPLIED")
    set_resolution.add_argument("--replacement-text")
    set_resolution.add_argument("--replacement-text-ko")
    set_resolution.add_argument("--add-supporting-claim-pk", action="append", default=None)
    set_resolution.add_argument("--omit", action="store_true")
    set_resolution.set_defaults(func=cmd_set_verification_resolution)

    reverify_resolution = sub.add_parser(
        "reverify-resolution",
        help="Materialize a resolved note revision and reverify only changed concepts",
    )
    reverify_resolution.add_argument("--lecture-id", required=True)
    reverify_resolution.add_argument("--resolution-run-pk", required=True)
    reverify_resolution.set_defaults(func=cmd_reverify_resolution)

    publish_note = sub.add_parser(
        "publish-note",
        help="Publish a completed Stage 10.3 resolved note to a version-safe Obsidian Markdown file",
    )
    publish_note.add_argument("--lecture-id", required=True)
    publish_note.add_argument("--resolution-run-pk", required=True)
    publish_note.add_argument("--vault-path", help="Override obsidian.vault_path for this publication")
    publish_note.add_argument("--lecture-notes-dir", help="Override the configured LectureVault notes directory")
    publish_note.set_defaults(func=cmd_publish_note)

    build_graph = sub.add_parser(
        "build-concept-graph",
        help="Build/reuse a verified academic concept graph from one completed Stage 10.3 resolution run",
    )
    build_graph.add_argument("--lecture-id", required=True)
    build_graph.add_argument("--resolution-run-pk", required=True)
    build_graph.set_defaults(func=cmd_build_concept_graph)

    list_concepts = sub.add_parser("list-concepts", help="List stable Stage 11.2 academic concept nodes")
    list_concepts.set_defaults(func=cmd_list_concepts)

    show_concept = sub.add_parser("show-concept", help="Show one stable concept node, mentions, and verified relations")
    show_concept.add_argument("--concept-pk", required=True)
    show_concept.set_defaults(func=cmd_show_concept)

    publish_graph = sub.add_parser(
        "publish-concept-graph",
        help="Publish stable Concept Notes and a concept-linked Lecture Note into Obsidian",
    )
    publish_graph.add_argument("--lecture-id", required=True)
    publish_graph.add_argument("--graph-run-pk", required=True)
    publish_graph.add_argument("--vault-path")
    publish_graph.add_argument("--lecture-notes-dir")
    publish_graph.add_argument("--concepts-dir")
    publish_graph.set_defaults(func=cmd_publish_concept_graph)

    run_pipeline = sub.add_parser(
        "run-pipeline",
        help="Run a resumable Stage 12.1 artifact-aware lecture pipeline",
    )
    run_pipeline.add_argument("--lecture-id", required=True)
    run_pipeline.add_argument("--vault-path")
    run_pipeline.add_argument("--lecture-notes-dir")
    run_pipeline.add_argument("--concepts-dir")
    run_pipeline.add_argument("--no-publish", action="store_true")
    run_pipeline.add_argument("--stop-after", choices=PIPELINE_STEPS)
    run_pipeline.set_defaults(func=cmd_run_pipeline)

    resume_pipeline = sub.add_parser(
        "resume-pipeline",
        help="Resume the latest interrupted/review-blocked Stage 12.1 run",
    )
    resume_pipeline.add_argument("--lecture-id", required=True)
    resume_pipeline.add_argument("--pipeline-run-pk")
    resume_pipeline.add_argument("--stop-after", choices=PIPELINE_STEPS)
    resume_pipeline.set_defaults(func=cmd_resume_pipeline)

    show_pipeline = sub.add_parser(
        "show-pipeline",
        help="Show persisted Stage 12.1 run/step status and artifact identities",
    )
    show_pipeline.add_argument("--lecture-id", required=True)
    show_pipeline.add_argument("--pipeline-run-pk")
    show_pipeline.set_defaults(func=cmd_show_pipeline)

    build_search = sub.add_parser(
        "build-search-corpus",
        help="Build/reuse a Stage 13.1 immutable search corpus from completed pipeline graph lineages",
    )
    build_search.add_argument("--course", required=True)
    build_search.add_argument("--term", required=True)
    build_search.set_defaults(func=cmd_build_search_corpus)

    show_search = sub.add_parser(
        "show-search-corpus",
        help="Show one Stage 13.1 search corpus and selected lecture graph lineages",
    )
    show_search.add_argument("--search-corpus-run-pk", required=True)
    show_search.set_defaults(func=cmd_show_search_corpus)

    search_cmd = sub.add_parser(
        "search",
        help="Deterministically search verified LectureVault claims, summaries, and graph relations",
    )
    search_cmd.add_argument("--course")
    search_cmd.add_argument("--term")
    search_cmd.add_argument("--search-corpus-run-pk")
    search_cmd.add_argument("--lecture-id")
    search_cmd.add_argument("--query", required=True)
    search_cmd.add_argument("--limit", type=int, default=10)
    search_cmd.set_defaults(func=cmd_search)

    ask_cmd = sub.add_parser(
        "ask",
        help="Answer from Stage 13.1 corpus evidence with Stage 13.3.1 planning and Stage 13.2 grounding",
    )
    ask_cmd.add_argument("--course")
    ask_cmd.add_argument("--term")
    ask_cmd.add_argument("--search-corpus-run-pk")
    ask_cmd.add_argument("--lecture-id")
    ask_cmd.add_argument("--question", required=True)
    ask_cmd.add_argument("--no-reuse", action="store_true", help="Force a new provider call instead of reusing an identical completed grounded answer")
    ask_cmd.set_defaults(func=cmd_ask)

    list_qa_cmd = sub.add_parser(
        "list-qa-runs",
        help="List persisted grounded Q&A history without mutating the database",
    )
    list_qa_cmd.add_argument("--course")
    list_qa_cmd.add_argument("--term")
    list_qa_cmd.add_argument("--limit", type=int, default=50)
    list_qa_cmd.set_defaults(func=cmd_list_qa_runs)

    show_qa_cmd = sub.add_parser(
        "show-qa-run",
        help="Show one persisted Q&A plan, answer, grounding result, and exact evidence citations",
    )
    show_qa_cmd.add_argument("--qa-run-pk", required=True)
    show_qa_cmd.set_defaults(func=cmd_show_qa_run)


    start_session_cmd = sub.add_parser(
        "start-qa-session",
        help="Start a Stage 13.4 conversational grounded-Q&A session",
    )
    start_session_cmd.add_argument("--course")
    start_session_cmd.add_argument("--term")
    start_session_cmd.add_argument("--search-corpus-run-pk")
    start_session_cmd.add_argument("--lecture-id")
    start_session_cmd.set_defaults(func=cmd_start_qa_session)

    ask_session_cmd = sub.add_parser(
        "ask-session",
        help="Ask a Stage 13.4 conversational turn with bounded follow-up resolution; prior turns are never evidence",
    )
    ask_session_cmd.add_argument("--qa-session-pk", required=True)
    ask_session_cmd.add_argument("--message", required=True)
    ask_session_cmd.add_argument("--lecture-id")
    ask_session_cmd.add_argument("--no-reuse", action="store_true")
    ask_session_cmd.set_defaults(func=cmd_ask_session)

    list_sessions_cmd = sub.add_parser(
        "list-qa-sessions",
        help="List persisted conversational Q&A sessions without mutating the database",
    )
    list_sessions_cmd.add_argument("--course")
    list_sessions_cmd.add_argument("--term")
    list_sessions_cmd.add_argument("--limit", type=int, default=50)
    list_sessions_cmd.set_defaults(func=cmd_list_qa_sessions)

    show_session_cmd = sub.add_parser(
        "show-qa-session",
        help="Show a conversational Q&A session and its persisted turns",
    )
    show_session_cmd.add_argument("--qa-session-pk", required=True)
    show_session_cmd.set_defaults(func=cmd_show_qa_session)

    close_session_cmd = sub.add_parser(
        "close-qa-session",
        help="Close a conversational Q&A session",
    )
    close_session_cmd.add_argument("--qa-session-pk", required=True)
    close_session_cmd.set_defaults(func=cmd_close_qa_session)

    list_canonical = sub.add_parser(
        "list-canonical-transcripts",
        help="List Canonical Transcript versions, including legacy Stage 7.5 canonical-equivalent artifacts",
    )
    list_canonical.add_argument("--lecture-id", required=True)
    list_canonical.set_defaults(func=cmd_list_canonical_transcripts)

    materialize_golden = sub.add_parser(
        "materialize-golden-transcript",
        help="LEGACY alias: use materialize-canonical-transcript",
    )
    materialize_golden.add_argument("--lecture-id", required=True)
    materialize_golden.add_argument(
        "--audit-json",
        help="Export the compatibility materialization result to a NEW JSON file",
    )
    materialize_golden.set_defaults(func=cmd_materialize_golden_transcript)

    list_golden = sub.add_parser(
        "list-golden-transcripts",
        help="LEGACY alias: use list-canonical-transcripts",
    )
    list_golden.add_argument("--lecture-id", required=True)
    list_golden.set_defaults(func=cmd_list_golden_transcripts)

    benchmark_add = sub.add_parser(
        "benchmark-add-sample",
        help="Register one selected RAW segment as a Stage 7.6 evaluation sample",
    )
    benchmark_add.add_argument("--lecture-id", required=True)
    benchmark_add.add_argument("--segment-id", required=True)
    benchmark_add.add_argument(
        "--sample-kind",
        required=True,
        choices=["RANDOM", "TECHNICAL_DENSE", "KNOWN_DIFFICULT", "AMBIGUITY", "CODE_IDENTIFIER", "OTHER"],
    )
    benchmark_add.add_argument("--sample-id")
    benchmark_add.add_argument("--notes")
    benchmark_add.set_defaults(func=cmd_benchmark_add_sample)

    benchmark_list = sub.add_parser(
        "benchmark-list-samples",
        help="List selected Stage 7.6 benchmark samples and Gold Reference coverage",
    )
    benchmark_list.add_argument("--lecture-id", required=True)
    benchmark_list.set_defaults(func=cmd_benchmark_list_samples)

    benchmark_template = sub.add_parser(
        "benchmark-export-reference-template",
        help="Export only the selected RAW segment as an editable Gold Reference starting template",
    )
    benchmark_template.add_argument("--sample-pk", required=True)
    benchmark_template.add_argument("--output", required=True)
    benchmark_template.set_defaults(func=cmd_benchmark_export_reference_template)

    benchmark_gold = sub.add_parser(
        "benchmark-set-gold-reference",
        help="Freeze a human-verified Gold Reference for one selected benchmark sample",
    )
    benchmark_gold.add_argument("--sample-pk", required=True)
    benchmark_gold.add_argument("--reference-file", required=True)
    benchmark_gold.add_argument(
        "--technical-term", action="append",
        help="Human-verified technical term in the reference; repeat as needed",
    )
    benchmark_gold.add_argument(
        "--technical-terms-file",
        help="Optional UTF-8 file with one human-verified technical term per line",
    )
    benchmark_gold.add_argument("--annotator")
    benchmark_gold.add_argument("--notes")
    benchmark_gold.add_argument(
        "--human-verified", action="store_true",
        help="Required confirmation that the selected audio sample was actually checked by a human",
    )
    benchmark_gold.set_defaults(func=cmd_benchmark_set_gold_reference)

    benchmark_gold_list = sub.add_parser(
        "benchmark-list-gold-references",
        help="List immutable human Gold Reference versions for one benchmark sample",
    )
    benchmark_gold_list.add_argument("--sample-pk", required=True)
    benchmark_gold_list.set_defaults(func=cmd_benchmark_list_gold_references)

    benchmark_evaluate = sub.add_parser(
        "benchmark-evaluate",
        help="Evaluate RAW, current Canonical Transcript, and Stage 7 technical-term behavior against Gold Reference samples",
    )
    benchmark_evaluate.add_argument("--lecture-id", required=True)
    benchmark_evaluate.add_argument(
        "--audit-json",
        help="Export the compact Stage 7.6 evaluation-run result to a NEW JSON file",
    )
    benchmark_evaluate.set_defaults(func=cmd_benchmark_evaluate)

    benchmark_errors = sub.add_parser(
        "benchmark-show-errors",
        help="Align Gold Reference vs RAW/Canonical word errors and classify deterministic error types",
    )
    benchmark_errors.add_argument("--lecture-id", required=True)
    benchmark_errors.add_argument("--sample-id", required=True)
    benchmark_errors.add_argument(
        "--context-words",
        type=int,
        default=4,
        help="Number of surrounding normalized word positions to show on each side (0-20)",
    )
    benchmark_errors.add_argument(
        "--audit-json",
        help="Export the Stage 7.6.1 error-alignment result to a NEW JSON file",
    )
    benchmark_errors.set_defaults(func=cmd_benchmark_show_errors)

    benchmark_runs = sub.add_parser(
        "benchmark-list-runs",
        help="List immutable Stage 7.6 evaluation reports for a lecture",
    )
    benchmark_runs.add_argument("--lecture-id", required=True)
    benchmark_runs.set_defaults(func=cmd_benchmark_list_runs)

    bind_resources = sub.add_parser(
        "bind-resources",
        help="Import/resolve files and bind them as PRIMARY resources for an existing lecture",
    )
    bind_resources.add_argument("--lecture-id", required=True)
    bind_resources.add_argument(
        "--file",
        action="append",
        required=True,
        help="Resource file to bind; repeat for files from multiple directories",
    )
    bind_resources.set_defaults(func=cmd_bind_resources)

    list_bound = sub.add_parser(
        "list-lecture-resources",
        help="List explicitly bound PRIMARY resources for a lecture",
    )
    list_bound.add_argument("--lecture-id", required=True)
    list_bound.set_defaults(func=cmd_list_lecture_resources)

    unbind = sub.add_parser(
        "unbind-resource",
        help="Remove one PRIMARY resource binding without deleting the course resource",
    )
    unbind.add_argument("--lecture-id", required=True)
    unbind.add_argument("--resource-pk", required=True)
    unbind.set_defaults(func=cmd_unbind_resource)


    purge = sub.add_parser(
        "purge-lectures",
        help="Dry-run or purge all lectures in one course/term except explicitly preserved lecture IDs",
    )
    purge.add_argument("--course", required=True)
    purge.add_argument("--term", required=True)
    purge.add_argument(
        "--keep-lecture-id",
        action="append",
        required=True,
        help="Lecture ID to preserve; repeat to preserve multiple lectures",
    )
    purge.add_argument(
        "--confirm",
        action="store_true",
        help="Execute the reviewed purge; without this flag the command is read-only",
    )
    purge.set_defaults(func=cmd_purge_lectures)

    show = sub.add_parser("show-lecture", help="Show lecture recording/job/marker status")
    show.add_argument("--lecture-id", required=True)
    show.set_defaults(func=cmd_show_lecture)

    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_cli_stdio_utf8()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        LOGGER.exception("LectureVault command failed")
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
