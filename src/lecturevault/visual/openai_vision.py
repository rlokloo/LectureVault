from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any


class OpenAIVisualAnalysisError(RuntimeError):
    pass


VISUAL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "visual_type": {
            "type": "string",
            "enum": ["photo", "plot", "chart", "diagram", "table", "equation", "screenshot", "mixed", "other"],
        },
        "summary": {"type": "string"},
        "qualitative_observations": {"type": "array", "items": {"type": "string"}},
        "labels": {"type": "array", "items": {"type": "string"}},
        "exact_values": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "label": {"type": "string"},
                    "value": {"type": "string"},
                    "confidence": {"type": "string", "enum": ["HIGH", "MEDIUM", "LOW"]},
                },
                "required": ["label", "value", "confidence"],
            },
        },
        "lecture_relevance": {"type": "string"},
        "uncertainty_notes": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "visual_type", "summary", "qualitative_observations", "labels",
        "exact_values", "lecture_relevance", "uncertainty_notes",
    ],
}


class OpenAIVisualAnalyzer:
    provider = "openai"

    def __init__(
        self,
        *,
        model: str,
        api_key_env: str,
        timeout_sec: float,
        max_retries: int,
        image_detail: str = "high",
        client=None,
    ):
        self.model = model
        self.api_key_env = api_key_env
        self.timeout_sec = float(timeout_sec)
        self.max_retries = int(max_retries)
        self.image_detail = image_detail
        self._client = client

    def _client_or_create(self):
        if self._client is not None:
            return self._client
        api_key = os.getenv(self.api_key_env)
        if not api_key:
            raise OpenAIVisualAnalysisError(
                f"Missing {self.api_key_env}. Put the key in .env or export it in the shell."
            )
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover
            raise OpenAIVisualAnalysisError("OpenAI Python package is not installed") from exc
        self._client = OpenAI(
            api_key=api_key,
            timeout=self.timeout_sec,
            max_retries=self.max_retries,
        )
        return self._client

    @staticmethod
    def _data_url(path: Path) -> str:
        suffix = path.suffix.lower()
        mime = "image/png" if suffix == ".png" else "image/jpeg"
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        return f"data:{mime};base64,{encoded}"

    @staticmethod
    def _usage(response) -> tuple[int | None, int | None]:
        usage = getattr(response, "usage", None)
        if usage is None:
            return None, None
        if isinstance(usage, dict):
            return usage.get("input_tokens"), usage.get("output_tokens")
        return getattr(usage, "input_tokens", None), getattr(usage, "output_tokens", None)

    def analyze(
        self,
        *,
        image_path: Path,
        context_text: str,
        resource_name: str,
        locator: dict[str, Any],
    ) -> tuple[dict[str, Any], int | None, int | None, str | None]:
        prompt = (
            "Analyze this university lecture visual as evidence, not as decoration. "
            "Describe only what is visibly supported. Prefer qualitative patterns over guessed numbers. "
            "Only include exact numeric values when clearly readable; otherwise omit them or mark LOW confidence. "
            "Do not infer what the professor said. Identify plots, charts, diagrams, equations, labels, and their "
            "pedagogical relevance.\n\n"
            f"Resource: {resource_name}\nLocator: {json.dumps(locator, ensure_ascii=False)}\n"
            f"Extracted slide/page text (may be incomplete):\n{context_text[:12000]}"
        )
        client = self._client_or_create()
        try:
            response = client.responses.create(
                model=self.model,
                store=False,
                input=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "input_text", "text": prompt},
                            {
                                "type": "input_image",
                                "image_url": self._data_url(image_path),
                                "detail": self.image_detail,
                            },
                        ],
                    }
                ],
                text={
                    "verbosity": "low",
                    "format": {
                        "type": "json_schema",
                        "name": "lecture_visual_analysis",
                        "strict": True,
                        "schema": VISUAL_SCHEMA,
                    },
                },
            )
        except Exception as exc:
            raise OpenAIVisualAnalysisError(f"OpenAI visual analysis failed: {exc}") from exc
        raw = getattr(response, "output_text", None)
        if not isinstance(raw, str) or not raw.strip():
            raise OpenAIVisualAnalysisError("OpenAI visual analysis returned no output_text")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise OpenAIVisualAnalysisError("OpenAI visual analysis returned invalid JSON") from exc
        input_tokens, output_tokens = self._usage(response)
        request_id = getattr(response, "_request_id", None) or getattr(response, "id", None)
        return payload, input_tokens, output_tokens, str(request_id) if request_id else None
