from __future__ import annotations

import argparse
import csv
from datetime import date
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
from lecturevault.recorder.audio_engine import RecordingConfig
from lecturevault.recorder.device_manager import DeviceManager
from lecturevault.recorder.markers import MarkerType
from lecturevault.recorder.recording_service import RecordingService
from lecturevault.resources.processor import ResourceIngestionProcessor
from lecturevault.stt.openai_transcribe import OpenAITranscribeBackend
from lecturevault.stt.processor import TranscriptionProcessor
from lecturevault.visual.processor import VisualGroundingProcessor
from lecturevault.visual.analysis_processor import VisualAnalysisProcessor


LOGGER = logging.getLogger(__name__)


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
    result = processor.process(
        lecture_id=args.lecture_id,
        retry=args.retry,
        keywords=tuple(args.keyword or ()),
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

    gui = sub.add_parser("gui", help="Launch the Stage 2 LectureVault Recorder GUI")
    gui.set_defaults(func=cmd_gui)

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

    show = sub.add_parser("show-lecture", help="Show lecture recording/job/marker status")
    show.add_argument("--lecture-id", required=True)
    show.set_defaults(func=cmd_show_lecture)

    return parser


def main(argv: list[str] | None = None) -> int:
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
