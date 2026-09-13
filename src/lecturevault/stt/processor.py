from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import time
from typing import Iterable

from lecturevault import __version__
from lecturevault.audio.validator import sha256_file
from lecturevault.config import AppConfig, CourseConfig
from lecturevault.db.models import Artifact, Job, TranscriptSegment
from lecturevault.db.repository import LectureVaultRepository, utc_now_iso
from lecturevault.pipeline.states import JobState

from .base import STTBackend, STTRequest, STTResponse
from .language import classify_text_language, normalize_languages, summarize_chunk_languages
from .merge import merge_chunk_texts


class TranscriptionError(RuntimeError):
    pass


@dataclass(frozen=True)
class TranscriptionResult:
    lecture_id: str
    job: Job
    json_path: str
    text_path: str
    artifact: Artifact
    segments: tuple[TranscriptSegment, ...]
    language_summary: dict
    chunk_count: int
    api_chunk_count: int
    cached_chunk_count: int
    estimated_cost_usd: float
    reused: bool = False


class TranscriptionProcessor:
    RAW_SCHEMA_VERSION = "1.0"
    RAW_ARTIFACT_TYPE = "RAW_TRANSCRIPT_JSON"
    TEXT_ARTIFACT_TYPE = "RAW_TRANSCRIPT_TEXT"
    CHUNK_CACHE_SCHEMA_VERSION = "1.0"

    def __init__(
        self,
        *,
        app_config: AppConfig,
        repository: LectureVaultRepository,
        backend: STTBackend,
        course_configs: Iterable[CourseConfig] = (),
    ):
        self.app_config = app_config
        self.repository = repository
        self.backend = backend
        self.course_configs = tuple(course_configs)

    def _root(self, lecture_id: str) -> Path:
        return self.app_config.paths.data_dir / "transcripts" / "raw" / lecture_id

    def _json_path(self, lecture_id: str) -> Path:
        return self._root(lecture_id) / "raw_transcript.json"

    def _text_path(self, lecture_id: str) -> Path:
        return self._root(lecture_id) / "raw_transcript.txt"

    def _chunk_cache_path(self, lecture_id: str, chunk_id: str) -> Path:
        return self._root(lecture_id) / "chunks" / f"{chunk_id}.json"

    def _course_config(self, code: str, term: str) -> CourseConfig | None:
        for course in self.course_configs:
            if course.code.upper() == code.upper() and course.term.upper() == term.upper():
                return course
        return None

    @staticmethod
    def _sha_text(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    @staticmethod
    def _stable_hash(payload: dict) -> str:
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @staticmethod
    def _atomic_json(path: Path, payload: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        temp.replace(path)

    @staticmethod
    def _atomic_text(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(text, encoding="utf-8")
        temp.replace(path)

    def _load_audio_manifest(self, lecture_pk: str) -> tuple[dict, Artifact]:
        artifact = self.repository.get_latest_artifact(
            lecture_pk=lecture_pk,
            artifact_type="AUDIO_PROCESSING_MANIFEST",
        )
        if artifact is None:
            raise TranscriptionError("Stage 3 audio-processing manifest is missing")
        path = Path(artifact.file_path)
        if not path.exists():
            raise TranscriptionError(f"Audio-processing manifest file is missing: {path}")
        if artifact.sha256 and sha256_file(path) != artifact.sha256:
            raise TranscriptionError("Audio-processing manifest hash mismatch")
        return json.loads(path.read_text(encoding="utf-8")), artifact

    def _build_context(
        self,
        *,
        course_name: str,
        professor_id: str,
        expected_languages: tuple[str, ...],
    ) -> str:
        language_text = ", ".join(expected_languages) if expected_languages else "unknown"
        if expected_languages == ("ko",):
            return (
                f"'{course_name}' 대학 강의이며 강의자는 {professor_id}입니다. "
                "실제로 발화된 한국어를 충실히 전사하고, 전문용어·약어·숫자·부정 표현을 보존하세요. "
                "번역하지 마세요."
            )
        if expected_languages == ("en",):
            return (
                f"University lecture for the course '{course_name}', taught by {professor_id}. "
                "Transcribe the spoken English faithfully. Preserve technical terminology, acronyms, "
                "numbers, and negation. Do not translate."
            )
        return (
            f"University lecture for the course '{course_name}', taught by {professor_id}. "
            f"Expected spoken languages: {language_text}; English/Korean code-switching may occur. "
            "Transcribe the language actually spoken and do not translate. / "
            "영어와 한국어가 섞일 수 있는 대학 강의입니다. 실제 발화를 그대로 전사하고 번역하지 마세요. "
            "Preserve technical terminology, acronyms, numbers, and negation. "
            "전문용어·약어·숫자·부정 표현을 보존하세요."
        )

    def _fingerprint(
        self,
        *,
        audio_manifest_sha: str | None,
        prompt: str,
        expected_languages: tuple[str, ...],
        keywords: tuple[str, ...],
    ) -> str:
        return self._stable_hash(
            {
                "audio_manifest_sha256": audio_manifest_sha,
                "provider": self.backend.provider,
                "model": self.backend.model,
                "prompt_version": self.app_config.transcription.prompt_version,
                "prompt": prompt,
                "expected_languages": list(expected_languages),
                "keywords": list(keywords),
            }
        )

    def _reuse_final_if_valid(
        self,
        *,
        lecture_pk: str,
        lecture_id: str,
        fingerprint: str,
        job: Job,
    ) -> TranscriptionResult | None:
        artifact = self.repository.get_latest_artifact(
            lecture_pk=lecture_pk,
            artifact_type=self.RAW_ARTIFACT_TYPE,
        )
        if artifact is None:
            return None
        path = Path(artifact.file_path)
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None
        if payload.get("input_fingerprint") != fingerprint:
            return None
        if artifact.sha256 and sha256_file(path) != artifact.sha256:
            return None
        segments = self.repository.list_transcript_segments(
            lecture_pk=lecture_pk,
            transcript_level="RAW",
        )
        return TranscriptionResult(
            lecture_id=lecture_id,
            job=job,
            json_path=str(path.resolve()),
            text_path=str(Path(payload["text_artifact"]["path"]).resolve()),
            artifact=artifact,
            segments=tuple(segments),
            language_summary=payload.get("language_summary", {}),
            chunk_count=len(payload.get("chunks", [])),
            api_chunk_count=0,
            cached_chunk_count=len(payload.get("chunks", [])),
            estimated_cost_usd=float(payload.get("cost", {}).get("estimated_cost_usd", 0.0)),
            reused=True,
        )

    def _load_chunk_cache(self, path: Path, *, input_hash: str) -> dict | None:
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None
        if payload.get("input_hash") != input_hash:
            return None
        if payload.get("provider") != self.backend.provider or payload.get("model") != self.backend.model:
            return None
        if not str(payload.get("text", "")).strip():
            return None
        return payload

    def _transcribe_one(
        self,
        *,
        lecture_pk: str,
        lecture_id: str,
        chunk: dict,
        prompt: str,
        expected_languages: tuple[str, ...],
        keywords: tuple[str, ...],
        context_hash: str,
    ) -> tuple[dict, bool, float]:
        chunk_id = str(chunk["chunk_id"])
        audio_path = Path(chunk.get("file_path") or "")
        if not audio_path.exists():
            raise TranscriptionError(
                f"Materialized Stage 3 chunk is missing for {chunk_id}: {audio_path}"
            )
        audio_hash = str(chunk.get("sha256") or sha256_file(audio_path))
        input_hash = self._stable_hash(
            {
                "chunk_sha256": audio_hash,
                "context_hash": context_hash,
                "provider": self.backend.provider,
                "model": self.backend.model,
            }
        )
        cache_path = self._chunk_cache_path(lecture_id, chunk_id)
        cached = self._load_chunk_cache(cache_path, input_hash=input_hash)
        if cached is not None:
            return cached, True, 0.0

        request = STTRequest(
            audio_path=audio_path,
            prompt=prompt,
            keywords=keywords,
            language_hints=expected_languages,
        )
        start = time.perf_counter()
        try:
            response: STTResponse = self.backend.transcribe(request)
        except Exception as exc:
            latency_ms = int((time.perf_counter() - start) * 1000)
            self.repository.create_model_run(
                lecture_pk=lecture_pk,
                stage=f"STT_CHUNK:{chunk_id}",
                provider=self.backend.provider,
                model=self.backend.model,
                prompt_version=self.app_config.transcription.prompt_version,
                input_hash=input_hash,
                output_hash=None,
                latency_ms=latency_ms,
                status="FAILED",
            )
            raise
        latency_ms = int((time.perf_counter() - start) * 1000)
        language = classify_text_language(
            response.text,
            detected_languages=response.detected_languages,
        )
        output_hash = self._sha_text(response.text)
        model_run = self.repository.create_model_run(
            lecture_pk=lecture_pk,
            stage=f"STT_CHUNK:{chunk_id}",
            provider=self.backend.provider,
            model=self.backend.model,
            prompt_version=self.app_config.transcription.prompt_version,
            input_hash=input_hash,
            output_hash=output_hash,
            latency_ms=latency_ms,
            status="COMPLETED",
        )
        duration_sec = float(chunk["duration_sec"])
        cost = (duration_sec / 60.0) * self.app_config.transcription.price_per_audio_minute_usd
        self.repository.create_cost_usage(
            lecture_pk=lecture_pk,
            model_run_pk=model_run.model_run_pk,
            provider=self.backend.provider,
            model=self.backend.model,
            audio_minutes=duration_sec / 60.0,
            estimated_cost=cost,
            currency="USD",
            pricing_version=self.app_config.transcription.pricing_version,
        )
        payload = {
            "schema_version": self.CHUNK_CACHE_SCHEMA_VERSION,
            "generated_at": utc_now_iso(),
            "lecture_id": lecture_id,
            "chunk_id": chunk_id,
            "source_start_sec": float(chunk["source_start_sec"]),
            "source_end_sec": float(chunk["source_end_sec"]),
            "duration_sec": duration_sec,
            "audio_path": str(audio_path.resolve()),
            "audio_sha256": audio_hash,
            "input_hash": input_hash,
            "provider": self.backend.provider,
            "model": self.backend.model,
            "request_id": response.request_id,
            "detected_languages": list(normalize_languages(response.detected_languages)),
            "language": language,
            "text": response.text.strip(),
            "text_sha256": output_hash,
            "latency_ms": latency_ms,
            "estimated_cost_usd": cost,
            "raw_metadata": response.raw_metadata,
            "timed_segments": [
                {
                    "start_sec": segment.start_sec,
                    "end_sec": segment.end_sec,
                    "text": segment.text,
                }
                for segment in response.timed_segments
            ],
        }
        self._atomic_json(cache_path, payload)
        return payload, False, cost

    def process(
        self,
        *,
        lecture_id: str,
        retry: bool = False,
        keywords: Iterable[str] = (),
    ) -> TranscriptionResult:
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise KeyError(f"Lecture not found: {lecture_id}")
        job = self.repository.get_pipeline_job_for_lecture(lecture.lecture_pk)
        if job is None:
            raise TranscriptionError(f"Pipeline job not found for {lecture_id}")
        recording = self.repository.get_recording_for_lecture(lecture.lecture_pk)
        if recording is None:
            raise TranscriptionError(f"Recording not found for {lecture_id}")
        course = self.repository.get_course_by_pk(lecture.course_pk)
        if course is None:
            raise TranscriptionError(f"Course not found for lecture {lecture_id}")
        course_config = self._course_config(course.course_code, course.term)
        expected_languages = normalize_languages(
            course_config.expected_languages if course_config else ("en", "ko")
        )
        prompt = self._build_context(
            course_name=course.name_en,
            professor_id=course.professor_id,
            expected_languages=expected_languages,
        )
        keywords_tuple = tuple(dict.fromkeys(str(k).strip() for k in keywords if str(k).strip()))
        manifest, manifest_artifact = self._load_audio_manifest(lecture.lecture_pk)
        fingerprint = self._fingerprint(
            audio_manifest_sha=manifest_artifact.sha256,
            prompt=prompt,
            expected_languages=expected_languages,
            keywords=keywords_tuple,
        )

        reusable = self._reuse_final_if_valid(
            lecture_pk=lecture.lecture_pk,
            lecture_id=lecture_id,
            fingerprint=fingerprint,
            job=job,
        )
        if reusable is not None:
            return reusable

        if job.state == JobState.FAILED_STT:
            if not retry:
                raise TranscriptionError(
                    "Job is FAILED_STT. Re-run with --retry to resume from cached chunks."
                )
            job = self.repository.retry_job(
                job.job_pk,
                JobState.TRANSCRIBING,
                reason="stage4_stt_retry",
            )
        elif job.state == JobState.AUDIO_VALIDATED:
            job = self.repository.transition_job(
                job.job_pk,
                JobState.TRANSCRIBING,
                reason="stage4_stt_started",
            )
        elif job.state == JobState.TRANSCRIBING:
            pass  # resumable after an interrupted local process
        else:
            raise TranscriptionError(
                f"Stage 4 requires AUDIO_VALIDATED, TRANSCRIBING, or FAILED_STT; got {job.state}"
            )

        context_hash = self._stable_hash(
            {
                "prompt": prompt,
                "expected_languages": list(expected_languages),
                "keywords": list(keywords_tuple),
                "prompt_version": self.app_config.transcription.prompt_version,
            }
        )
        chunks = list(manifest.get("chunks", {}).get("chunks", []))
        if not chunks:
            raise TranscriptionError("Audio-processing manifest contains no chunks")

        chunk_payloads: list[dict] = []
        api_count = 0
        cached_count = 0
        newly_billed_cost = 0.0
        try:
            for chunk in chunks:
                payload, was_cached, cost = self._transcribe_one(
                    lecture_pk=lecture.lecture_pk,
                    lecture_id=lecture_id,
                    chunk=chunk,
                    prompt=prompt,
                    expected_languages=expected_languages,
                    keywords=keywords_tuple,
                    context_hash=context_hash,
                )
                chunk_payloads.append(payload)
                if was_cached:
                    cached_count += 1
                else:
                    api_count += 1
                    newly_billed_cost += cost

            merge_input = [(item["chunk_id"], item["text"]) for item in chunk_payloads]
            merged_text, merge_steps = merge_chunk_texts(merge_input)

            raw_segments: list[dict] = []
            for item in chunk_payloads:
                timed = item.get("timed_segments") or []
                if timed:
                    for seg_index, segment in enumerate(timed, start=1):
                        start_sec = float(item["source_start_sec"]) + float(segment["start_sec"])
                        end_sec = float(item["source_start_sec"]) + float(segment["end_sec"])
                        segment_text = str(segment["text"]).strip()
                        raw_segments.append(
                            {
                                "segment_id": f"{item['chunk_id']}-S{seg_index:03d}",
                                "start_sec": start_sec,
                                "end_sec": min(end_sec, float(item["source_end_sec"])),
                                "text": segment_text,
                                "language": classify_text_language(
                                    segment_text,
                                    detected_languages=tuple(item.get("detected_languages", [])),
                                ),
                            }
                        )
                else:
                    raw_segments.append(
                        {
                            "segment_id": item["chunk_id"],
                            "start_sec": item["source_start_sec"],
                            "end_sec": item["source_end_sec"],
                            "text": item["text"],
                            "language": item["language"],
                        }
                    )

            # Stage 3 chunks overlap. Keep all raw API chunk payloads, but avoid inserting
            # exact duplicate timestamped segments into the query table when both text and
            # time substantially overlap. Approximate matches are deliberately retained.
            deduped_segments: list[dict] = []
            for candidate in sorted(raw_segments, key=lambda x: (float(x["start_sec"]), str(x["segment_id"]))):
                normalized = " ".join(str(candidate["text"]).casefold().split())
                duplicate = False
                for existing in deduped_segments[-8:]:
                    existing_norm = " ".join(str(existing["text"]).casefold().split())
                    if normalized != existing_norm:
                        continue
                    overlap = max(
                        0.0,
                        min(float(candidate["end_sec"]), float(existing["end_sec"]))
                        - max(float(candidate["start_sec"]), float(existing["start_sec"])),
                    )
                    shortest = min(
                        max(1e-9, float(candidate["end_sec"]) - float(candidate["start_sec"])),
                        max(1e-9, float(existing["end_sec"]) - float(existing["start_sec"])),
                    )
                    if overlap / shortest >= 0.5:
                        duplicate = True
                        break
                if not duplicate:
                    deduped_segments.append(candidate)

            labels = [str(segment.get("language", "unknown")) for segment in deduped_segments]
            language_summary = summarize_chunk_languages(labels)

            segment_rows = self.repository.replace_transcript_segments(
                lecture_pk=lecture.lecture_pk,
                transcript_level="RAW",
                segments=deduped_segments,
            )

            root = self._root(lecture_id)
            json_path = self._json_path(lecture_id)
            text_path = self._text_path(lecture_id)
            text_lines = [
                f"# LectureVault Raw Transcript — {lecture_id}",
                "",
                "# Timestamp policy: API segment timestamps mapped to the immutable master WAV; chunk ranges are fallback only.",
                "",
            ]
            text_lines.extend(["## Timestamped segments", ""])
            for segment in deduped_segments:
                text_lines.extend(
                    [
                        f"[{float(segment['start_sec']):.3f}s–{float(segment['end_sec']):.3f}s] "
                        f"language={segment.get('language', 'unknown')}",
                        str(segment["text"]),
                        "",
                    ]
                )
            text_lines.extend(["## Conservative merged chunk view", merged_text, ""])
            self._atomic_text(text_path, "\n".join(text_lines))
            text_sha = sha256_file(text_path)

            total_estimated_cost = sum(float(item.get("estimated_cost_usd", 0.0)) for item in chunk_payloads)
            payload = {
                "schema_version": self.RAW_SCHEMA_VERSION,
                "generated_at": utc_now_iso(),
                "producer": "lecturevault.stt.processor",
                "producer_version": __version__,
                "lecture_id": lecture_id,
                "transcript_level": "RAW",
                "provider": self.backend.provider,
                "model": self.backend.model,
                "prompt_version": self.app_config.transcription.prompt_version,
                "input_fingerprint": fingerprint,
                "source_audio": {
                    "master_path": recording.master_audio_path,
                    "master_sha256": recording.sha256,
                    "audio_processing_manifest_path": manifest_artifact.file_path,
                    "audio_processing_manifest_sha256": manifest_artifact.sha256,
                },
                "context": {
                    "expected_languages": list(expected_languages),
                    "keywords": list(keywords_tuple),
                    "prompt": prompt,
                },
                "timestamp_policy": {
                    "granularity": "segment_when_available_else_chunk",
                    "source": "openai_segment_timestamps_plus_stage3_chunk_offset",
                    "note": "Model-returned segment timestamps are offset to the immutable master WAV; chunk boundaries are used only as fallback.",
                },
                "chunks": chunk_payloads,
                "segments": deduped_segments,
                "merge": {
                    "method": "conservative_exact_token_overlap_v1",
                    "text": merged_text,
                    "steps": [step.to_dict() for step in merge_steps],
                },
                "language_summary": language_summary,
                "cost": {
                    "price_per_audio_minute_usd": self.app_config.transcription.price_per_audio_minute_usd,
                    "pricing_version": self.app_config.transcription.pricing_version,
                    "estimated_cost_usd": total_estimated_cost,
                    "newly_billed_this_run_usd": newly_billed_cost,
                },
                "text_artifact": {
                    "path": str(text_path.resolve()),
                    "sha256": text_sha,
                },
            }
            self._atomic_json(json_path, payload)
            json_sha = sha256_file(json_path)
            artifact = self.repository.create_artifact(
                lecture_pk=lecture.lecture_pk,
                artifact_type=self.RAW_ARTIFACT_TYPE,
                file_path=json_path,
                schema_version=self.RAW_SCHEMA_VERSION,
                sha256=json_sha,
                producer="lecturevault.stt.processor",
                producer_version=__version__,
            )
            self.repository.create_artifact(
                lecture_pk=lecture.lecture_pk,
                artifact_type=self.TEXT_ARTIFACT_TYPE,
                file_path=text_path,
                schema_version=self.RAW_SCHEMA_VERSION,
                sha256=text_sha,
                producer="lecturevault.stt.processor",
                producer_version=__version__,
            )
            job = self.repository.transition_job(
                job.job_pk,
                JobState.TRANSCRIBED,
                reason="stage4_stt_completed",
            )
            return TranscriptionResult(
                lecture_id=lecture_id,
                job=job,
                json_path=str(json_path.resolve()),
                text_path=str(text_path.resolve()),
                artifact=artifact,
                segments=tuple(segment_rows),
                language_summary=language_summary,
                chunk_count=len(chunk_payloads),
                api_chunk_count=api_count,
                cached_chunk_count=cached_count,
                estimated_cost_usd=total_estimated_cost,
            )
        except Exception as exc:
            current = self.repository.get_job(job.job_pk)
            if current is not None and current.state == JobState.TRANSCRIBING:
                self.repository.transition_job(
                    job.job_pk,
                    JobState.FAILED_STT,
                    reason="stage4_stt_failed",
                    error_code="STT_FAILED",
                    error_message=str(exc),
                )
            if isinstance(exc, TranscriptionError):
                raise
            raise TranscriptionError(str(exc)) from exc
