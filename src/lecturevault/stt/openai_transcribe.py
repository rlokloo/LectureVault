from __future__ import annotations

import os
from pathlib import Path

from .base import STTRequest, STTResponse, TimedTextSegment


class OpenAITranscribeError(RuntimeError):
    pass


class OpenAITranscribeBackend:
    provider = "openai"

    def __init__(
        self,
        *,
        model: str = "gpt-transcribe",
        api_key_env: str = "OPENAI_API_KEY",
        timeout_sec: float = 180.0,
        max_retries: int = 2,
        client=None,
    ):
        self.model = model
        self.api_key_env = api_key_env
        self.timeout_sec = float(timeout_sec)
        self.max_retries = int(max_retries)
        self._client = client

    def _client_or_create(self):
        if self._client is not None:
            return self._client
        api_key = os.getenv(self.api_key_env)
        if not api_key:
            raise OpenAITranscribeError(
                f"Missing {self.api_key_env}. Put the key in .env or export it in the shell."
            )
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise OpenAITranscribeError(
                "The OpenAI Python package is not installed. Run pip install -e \".[dev]\"."
            ) from exc
        self._client = OpenAI(
            api_key=api_key,
            timeout=self.timeout_sec,
            max_retries=self.max_retries,
        )
        return self._client

    @staticmethod
    def _language_code(item) -> str | None:
        if item is None:
            return None
        if isinstance(item, str):
            code = item
        elif isinstance(item, dict):
            code = item.get("code") or item.get("language")
        else:
            code = getattr(item, "code", None) or getattr(item, "language", None)
        if code is None:
            return None
        value = str(code).strip().lower()
        return value or None

    @classmethod
    def _extract_languages(cls, response) -> tuple[str, ...]:
        raw = getattr(response, "languages", None)
        if raw is None and isinstance(response, dict):
            raw = response.get("languages")
        if raw is None:
            single = getattr(response, "language", None)
            if single is None and isinstance(response, dict):
                single = response.get("language")
            raw = [single] if single else []
        if isinstance(raw, (str, dict)):
            raw = [raw]
        result: list[str] = []
        for item in raw or []:
            code = cls._language_code(item)
            if code and code not in result:
                result.append(code)
        return tuple(result)

    @classmethod
    def _json_safe(cls, value):
        """Convert OpenAI SDK/Pydantic response values into JSON-native data.

        The SDK may expose nested model objects (for example
        ``TranscriptionLanguage``) even when ``response_format='json'``.
        Stage 4 cache artifacts must never retain provider-specific Python
        objects.
        """
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        if isinstance(value, dict):
            return {str(key): cls._json_safe(item) for key, item in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [cls._json_safe(item) for item in value]

        model_dump = getattr(value, "model_dump", None)
        if callable(model_dump):
            try:
                return cls._json_safe(model_dump(mode="json"))
            except TypeError:
                return cls._json_safe(model_dump())

        # Small compatibility fallback for enum-like SDK values.
        enum_value = getattr(value, "value", None)
        if isinstance(enum_value, (str, int, float, bool)):
            return enum_value

        code = cls._language_code(value)
        if code is not None:
            payload = {"code": code}
            logprob = getattr(value, "logprob", None)
            if isinstance(logprob, (int, float)):
                payload["logprob"] = float(logprob)
            return payload

        raise TypeError(f"Unsupported non-JSON OpenAI response value: {type(value).__name__}")

    @staticmethod
    def _extract_timed_segments(response) -> tuple[TimedTextSegment, ...]:
        raw = getattr(response, "segments", None)
        if raw is None and isinstance(response, dict):
            raw = response.get("segments")
        result: list[TimedTextSegment] = []
        for item in raw or []:
            if isinstance(item, dict):
                start = item.get("start")
                end = item.get("end")
                text = item.get("text")
            else:
                start = getattr(item, "start", None)
                end = getattr(item, "end", None)
                text = getattr(item, "text", None)
            if start is None or end is None or not isinstance(text, str) or not text.strip():
                continue
            result.append(TimedTextSegment(float(start), float(end), text.strip()))
        return tuple(result)

    @staticmethod
    def _extract_text(response) -> str:
        text = getattr(response, "text", None)
        if text is None and isinstance(response, dict):
            text = response.get("text")
        if not isinstance(text, str) or not text.strip():
            raise OpenAITranscribeError("OpenAI transcription response contained no text")
        return text.strip()

    def transcribe(self, request: STTRequest) -> STTResponse:
        path = Path(request.audio_path).resolve()
        if not path.exists():
            raise FileNotFoundError(path)

        client = self._client_or_create()
        # Current GPT-Transcribe file API accepts json/text output.
        # Do not request Whisper-style verbose_json/timestamp granularities here.
        # Stage 3 chunk boundaries remain the authoritative timing envelope;
        # downstream code falls back to those bounds when the API returns no
        # timed segments.
        kwargs: dict = {
            "model": self.model,
            "response_format": "json",
        }
        if request.prompt:
            kwargs["prompt"] = request.prompt
        if request.keywords:
            kwargs["keywords"] = list(request.keywords)
        if request.language_hints:
            kwargs["languages"] = list(request.language_hints)

        try:
            with path.open("rb") as handle:
                response = client.audio.transcriptions.create(file=handle, **kwargs)
        except Exception as exc:
            raise OpenAITranscribeError(f"OpenAI transcription failed for {path.name}: {exc}") from exc

        request_id = getattr(response, "_request_id", None)
        raw_meta: dict = {}
        for name in ("duration", "language", "languages", "usage"):
            value = getattr(response, name, None)
            if value is not None:
                raw_meta[name] = self._json_safe(value)

        return STTResponse(
            text=self._extract_text(response),
            detected_languages=self._extract_languages(response),
            timed_segments=self._extract_timed_segments(response),
            request_id=str(request_id) if request_id else None,
            raw_metadata=raw_meta or None,
        )
