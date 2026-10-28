"""Optional, non-destructive local word timing for Review Console playback.

Stage 4 RAW transcripts have chunk-level timing, not authoritative word timing.
This module runs a second, optional local ASR pass *only for playback cues*.
It never changes the RAW transcript or decisions. Short unmatched gaps can
receive a visibly approximate, anchor-bounded playback cue; long gaps remain unlit.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Callable, Iterable

SYNC_VERSION = "review-word-follow-v1"
DEFAULT_MODEL = "base"
_WORD_RE = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", flags=re.UNICODE)


@dataclass(frozen=True)
class AudioWord:
    """Word timing produced by the *secondary* local recognizer, clip-relative."""

    text: str
    start_sec: float
    end_sec: float


@dataclass(frozen=True)
class SyncedWord:
    """Exact RAW text offsets with *estimated* master-audio timings."""

    raw_start_char: int
    raw_end_char: int
    start_ms: int
    end_ms: int


@dataclass(frozen=True)
class WordSync:
    words: tuple[SyncedWord, ...]
    raw_token_count: int
    matched_token_count: int
    cache_used: bool

    @property
    def coverage(self) -> float:
        return self.matched_token_count / self.raw_token_count if self.raw_token_count else 0.0


def _normalized_word(value: str) -> str:
    return "".join(c for c in value.casefold() if c.isalnum())


def align_recognized_words(
    raw_text: str, recognized: Iterable[AudioWord], *, segment_start_sec: float,
    segment_end_sec: float,
) -> WordSync:
    """Conservatively map secondary ASR tokens onto immutable RAW text.

    No proportional/interpolated timestamps are invented. Only identical
    normalized words in an ordered text alignment receive a timestamp.
    """
    raw_tokens = [
        (match.start(), match.end(), _normalized_word(match.group()))
        for match in _WORD_RE.finditer(raw_text)
    ]
    raw_tokens = [t for t in raw_tokens if t[2]]
    recognized_tokens: list[AudioWord] = []
    recognized_keys: list[str] = []
    max_sec = float(segment_end_sec) - float(segment_start_sec)
    if max_sec <= 0:
        raise ValueError("Segment audio range must have positive duration")
    for word in recognized:
        key = _normalized_word(word.text)
        if (
            key and 0 <= word.start_sec < word.end_sec
            and word.start_sec < max_sec + 0.2
            and word.end_sec <= max_sec + 0.3
        ):
            recognized_tokens.append(word)
            recognized_keys.append(key)
    matcher = SequenceMatcher(
        a=[t[2] for t in raw_tokens], b=recognized_keys, autojunk=False,
    )
    output: list[SyncedWord] = []
    last_start = -1
    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            raw_i = block.a + offset
            rec_i = block.b + offset
            rec = recognized_tokens[rec_i]
            start_ms = max(0, round((float(segment_start_sec) + rec.start_sec) * 1000))
            end_ms = round((float(segment_start_sec) + rec.end_sec) * 1000)
            if start_ms < last_start or end_ms <= start_ms:
                continue
            raw_start, raw_end, _ = raw_tokens[raw_i]
            output.append(SyncedWord(raw_start, raw_end, start_ms, end_ms))
            last_start = start_ms
    return WordSync(
        words=tuple(output),
        raw_token_count=len(raw_tokens),
        matched_token_count=len(output),
        cache_used=False,
    )


def active_word(words: tuple[SyncedWord, ...], position_ms: int) -> SyncedWord | None:
    """Find the currently pronounced word; return None during gaps."""
    if not words:
        return None
    starts = [w.start_ms for w in words]
    index = bisect_right(starts, position_ms) - 1
    if index < 0:
        return None
    word = words[index]
    return word if word.start_ms <= position_ms < word.end_ms else None


@dataclass(frozen=True)
class PlaybackCue:
    """A playback marker, either directly timed or visibly estimated.

    Exact means matched RAW/secondary-ASR tokens with local-ASR timestamps,
    *not* authoritative forced alignment. Estimated cues are used only
    between nearby ordered anchors or just after a confirmed word.
    """

    word: SyncedWord
    estimated: bool


def playback_cue(
    words: tuple[SyncedWord, ...],
    position_ms: int,
    raw_text: str,
    *,
    max_bridge_ms: int = 6000,
    max_bridge_tokens: int = 12,
    carry_ms: int = 400,
) -> PlaybackCue | None:
    """Smooth short unaligned gaps without pretending timing is exact.

    A paired-anchor bridge displays a *pale* visual estimate in otherwise
    blank RAW words; the original ASR and cached word timestamps are untouched.
    A short trailing carry prevents visible flashing on timing boundaries.
    Long gaps, silence and ambiguous stretches remain unmarked rather than
    inventing exact word timestamps.
    """
    if position_ms < 0 or not words:
        return None
    exact = active_word(words, position_ms)
    if exact is not None:
        return PlaybackCue(exact, estimated=False)
    index = bisect_right([w.start_ms for w in words], position_ms) - 1
    if index < 0:
        return None
    previous = words[index]
    if position_ms < previous.end_ms:
        return None
    following = words[index + 1] if index + 1 < len(words) else None
    if following is not None and previous.end_ms < following.start_ms:
        gap = following.start_ms - previous.end_ms
        if (
            previous.raw_end_char <= following.raw_start_char
            and following.raw_start_char <= len(raw_text)
            and gap <= max_bridge_ms
            and previous.raw_end_char >= 0
        ):
            unaligned = raw_text[previous.raw_end_char:following.raw_start_char]
            tokens = tuple(_WORD_RE.finditer(unaligned))
            count = len(tokens)
            # Avoid bridging long silences or implausibly rapid word sequences.
            if (
                1 <= count <= max_bridge_tokens
                and count * 80 <= gap <= 800 + count * 1200
            ):
                proportion = (position_ms - previous.end_ms) / gap
                token_index = min(count - 1, max(0, int(proportion * count)))
                token = tokens[token_index]
                start = previous.raw_end_char + token.start()
                end = previous.raw_end_char + token.end()
                if 0 <= start < end <= len(raw_text):
                    return PlaybackCue(
                        SyncedWord(start, end, previous.end_ms, following.start_ms),
                        estimated=True,
                    )
    # A tiny carry is a UI continuity cue, not a claim of current speech.
    if (
        previous.end_ms <= position_ms < previous.end_ms + carry_ms
        and (following is None or position_ms < following.start_ms)
    ):
        return PlaybackCue(previous, estimated=True)
    return None


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for data in iter(lambda: handle.read(1 << 20), b""):
            digest.update(data)
    return digest.hexdigest()


def _cache_key(audio_path: Path, *, raw_text: str, start_sec: float,
               end_sec: float, model: str) -> str:
    payload = {
        "schema": SYNC_VERSION,
        "audio_sha256": _sha256_file(audio_path),
        "text_sha256": hashlib.sha256(raw_text.encode("utf-8")).hexdigest(),
        "start": float(start_sec),
        "end": float(end_sec),
        "model": model,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _extract_clip(source: Path, destination: Path, start_sec: float, end_sec: float) -> None:
    try:
        import imageio_ffmpeg
    except ImportError as exc:
        raise RuntimeError("imageio-ffmpeg is required to prepare playback alignment") from exc
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error",
        "-ss", f"{start_sec:.6f}", "-i", str(source),
        "-t", f"{(end_sec - start_sec):.6f}", "-ac", "1", "-ar", "16000",
        "-c:a", "pcm_s16le", "-y", str(destination),
    ]
    completed = subprocess.run(
        command, capture_output=True, text=True, timeout=180, check=False,
    )
    if completed.returncode != 0 or not destination.is_file():
        raise RuntimeError(
            "Could not prepare audio for word timing: " + (completed.stderr.strip()[:400] or "ffmpeg failed")
        )


@lru_cache(maxsize=2)
def _whisper_model(model: str, download_root: str):
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError(
            "Local word timing requires faster-whisper. Install it in the "
            "LectureVault environment with: pip install faster-whisper"
        ) from exc
    # CPU/int8 is a portable Windows default; no OpenAI API is called.
    return WhisperModel(model, device="cpu", compute_type="int8", download_root=download_root)


def _recognize_words(clip: Path, model: str, cache_dir: Path) -> tuple[AudioWord, ...]:
    backend = _whisper_model(model, str(cache_dir / "models"))
    segments, _ = backend.transcribe(
        str(clip), word_timestamps=True, vad_filter=False,
        condition_on_previous_text=False,
    )
    output = []
    for segment in segments:
        for word in segment.words or ():
            if word.start is not None and word.end is not None:
                output.append(AudioWord(str(word.word), float(word.start), float(word.end)))
    return tuple(output)


def prepare_word_sync(
    *, audio_path: str | Path, raw_text: str, start_sec: float, end_sec: float,
    cache_dir: str | Path, model: str | None = None,
    recognizer: Callable[[Path, str, Path], Iterable[AudioWord]] | None = None,
    clip_extractor: Callable[[Path, Path, float, float], None] | None = None,
) -> WordSync:
    """Prepare word cues for one RAW segment without modifying any source.

    The cached word times are playback hints, *not* forced alignment or
    authoritative linguistic evidence. Low-coverage alignments are rejected.
    """
    source = Path(audio_path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    if end_sec <= start_sec or start_sec < 0:
        raise ValueError("Invalid audio segment range")
    model_name = (model or os.getenv("LECTUREVAULT_WORD_SYNC_MODEL") or DEFAULT_MODEL).strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,60}", model_name):
        raise ValueError("Invalid word timing model name")
    root = Path(cache_dir).expanduser().resolve()
    key = _cache_key(source, raw_text=raw_text, start_sec=start_sec,
                     end_sec=end_sec, model=model_name)
    cache_path = root / f"{key}.json"
    if cache_path.is_file():
        try:
            value = json.loads(cache_path.read_text(encoding="utf-8"))
            if value.get("schema") != SYNC_VERSION or value.get("cache_key") != key:
                raise ValueError("Cache schema or identity mismatch")
            words = tuple(SyncedWord(**item) for item in value["words"])
            token_count = int(value["raw_token_count"])
            matched_count = int(value["matched_token_count"])
            if (
                token_count < 0 or matched_count != len(words)
                or matched_count > token_count
                or any(
                    not (
                        0 <= w.raw_start_char < w.raw_end_char <= len(raw_text)
                        and round(start_sec * 1000) - 250 <= w.start_ms < w.end_ms
                        and w.end_ms <= round(end_sec * 1000) + 350
                    )
                    for w in words
                )
            ):
                raise ValueError("Cache word offsets or timings are invalid")
            return WordSync(words, token_count, matched_count, True)
        except (ValueError, TypeError, KeyError, json.JSONDecodeError):
            # Never trust broken or stale cached timing cues.
            pass
    recognizer = recognizer or _recognize_words
    extractor = clip_extractor or _extract_clip
    with tempfile.TemporaryDirectory(prefix="lecturevault-word-follow-") as temp:
        clip = Path(temp) / "segment.wav"
        extractor(source, clip, float(start_sec), float(end_sec))
        result = align_recognized_words(
            raw_text,
            recognizer(clip, model_name, root),
            segment_start_sec=start_sec,
            segment_end_sec=end_sec,
        )
    # Most of a transcript must align; otherwise a moving cue would mislead.
    if result.raw_token_count and result.coverage < 0.35:
        raise RuntimeError(
            f"Word timing confidence too low ({result.coverage:.0%} text matches). "
            "Only the selected ambiguity highlight will be shown."
        )
    root.mkdir(parents=True, exist_ok=True)
    value = {
        "schema": SYNC_VERSION,
        "cache_key": key,
        "raw_token_count": result.raw_token_count,
        "matched_token_count": result.matched_token_count,
        "words": [asdict(w) for w in result.words],
    }
    cache_tmp = root / f"{key}.tmp-{os.getpid()}"
    try:
        cache_tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        cache_tmp.replace(cache_path)
    finally:
        cache_tmp.unlink(missing_ok=True)
    return result
