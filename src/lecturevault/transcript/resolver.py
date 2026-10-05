from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Iterable

from lecturevault.config import AmbiguityDetectionConfig, AmbiguityResolutionConfig
from lecturevault.db.models import (
    AmbiguityCandidate,
    AmbiguityEvidence,
    AmbiguityResolution,
    TranscriptAmbiguity,
    TranscriptSegment,
)
from lecturevault.db.repository import LectureVaultRepository


RESOLUTION_SCHEMA_VERSION = "stage77-resolution-cache-v3-batched"

LOGGER = logging.getLogger(__name__)

_RESOLUTION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "decisions": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "ambiguity_pk": {"type": "string"},
                    "judgment": {
                        "type": "string",
                        "enum": [
                            "SUPPORTED_CORRECTION",
                            "REVIEW_REQUIRED",
                            "NO_SAFE_RESOLUTION",
                        ],
                    },
                    "selected_candidate_pk": {"type": ["string", "null"]},
                    "current_lecture_support": {
                        "type": "string",
                        "enum": ["STRONG", "PARTIAL", "WEAK", "NONE"],
                    },
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    "unverified_suggestion": {"type": ["string", "null"]},
                    "reason": {"type": "string"},
                },
                "required": [
                    "ambiguity_pk",
                    "judgment",
                    "selected_candidate_pk",
                    "current_lecture_support",
                    "confidence",
                    "unverified_suggestion",
                    "reason",
                ],
            },
        }
    },
    "required": ["decisions"],
}

_PROMPT = r"""
You are the Stage 7.3 semantic ambiguity resolver for LectureVault.

GOAL
Judge whether each supplied RAW transcript span is actually an ASR corruption of one supplied VERIFIED candidate. Precision is more important than recall. A false automatic correction is worse than leaving a span for review.

CLOSED-EVIDENCE-WORLD RULES
1. Use only the supplied transcript context, PRIMARY/course evidence, detector scores, and supplied candidates.
2. Do not promote a correction because it is generally plausible in the subject area.
3. Do not rewrite grammar, style, morphology, or phrasing. This stage is only for technical-term or explicitly flagged CODE_IDENTIFIER ASR ambiguity.
4. Treat the RAW transcript as immutable evidence. Never propose rewriting beyond the supplied ambiguity span.
5. A candidate can be selected only by its supplied candidate_pk.
6. If no verified candidate safely fits, do not force one.
7. PRIMARY support is evidence that the term exists in the lecture material, not proof that the professor spoke it at this exact span.
8. An exact or near-exact ordinary-language phrase must not be converted to a technical term merely because the technical term is related.
9. If two candidates are close or the evidence is mixed, choose REVIEW_REQUIRED.
10. For ambiguity_family=CODE_IDENTIFIER, require exact PRIMARY notebook-code evidence plus local transcript context that ties the identifier to the current code/data operation. Identifier shape or edit distance alone is never enough.
11. A code identifier may be a ticker, acronym-like literal, package/module token, column token, function name, or variable-like surface. Treat supplied PRIMARY code as evidence of existence, not proof of speech.
12. If none of the supplied candidates is safe, choose NO_SAFE_RESOLUTION.

JUDGMENT LABELS
SUPPORTED_CORRECTION: the RAW span is strongly consistent with an ASR corruption of exactly one supplied candidate in this lecture context.
REVIEW_REQUIRED: one candidate may fit, but evidence, lexical form, context, or competition is not strong enough for automatic correction.
NO_SAFE_RESOLUTION: no supplied candidate is sufficiently supported.

CURRENT_LECTURE_SUPPORT
STRONG: current transcript context and exact/near-exact PRIMARY evidence directly support the selected technical term or code identifier here. For CODE_IDENTIFIER, both local context and exact PRIMARY notebook-code evidence should be present.
PARTIAL: some current-lecture support exists but is not decisive.
WEAK: mostly lexical or course-level plausibility.
NONE: no meaningful current-lecture support.

UNVERIFIED SUGGESTION
Only when no supplied candidate fits and the local transcript context strongly suggests a specific technical term may you put that term in unverified_suggestion. This is audit-only: LectureVault will never auto-resolve it. Otherwise return null.

CONFIDENCE
Use confidence conservatively as strength of this semantic judgment, not as a calibrated probability. Do not inflate confidence to trigger automation.

FINAL CHECK
Before marking SUPPORTED_CORRECTION, verify that the correction is about what was spoken, not a cleaner wording, synonym, broader concept, related method, or grammatical normalization. For CODE_IDENTIFIER, verify that the surrounding transcript refers to the same code/data object as the PRIMARY notebook evidence.
""".strip()


class AmbiguityResolutionError(RuntimeError):
    pass


@dataclass(frozen=True)
class SemanticResolutionDecision:
    ambiguity_pk: str
    judgment: str
    selected_candidate_pk: str | None
    current_lecture_support: str
    confidence: float
    unverified_suggestion: str | None
    reason: str


@dataclass(frozen=True)
class SemanticResolutionResult:
    decisions: tuple[SemanticResolutionDecision, ...]
    model: str
    policy_version: str
    prompt_version: str
    cache_key: str
    cache_path: Path
    cache_hit: bool
    request_id: str | None
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    cached_source_estimated_cost_usd: float | None = None
    batch_count: int = 1
    provider_call_count: int = 0
    batch_cache_hit_count: int = 0
    request_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class ResolutionDecisionRecord:
    ambiguity_pk: str
    raw_text: str
    selected_candidate_pk: str | None
    selected_candidate_text: str | None
    llm_judgment: str
    current_lecture_support: str
    confidence: float
    resolution_status: str
    resolution_pk: str
    resolution_reused: bool
    auto_gate_passed: bool
    auto_gate_reasons: tuple[str, ...]
    unverified_candidate_pk: str | None
    unverified_suggestion: str | None
    reason: str


@dataclass(frozen=True)
class AmbiguityResolutionReport:
    lecture_id: str
    detector_version: str
    generator_version_prefix: str
    resolver_version: str
    policy_version: str
    prompt_version: str
    model: str
    ambiguity_count: int
    auto_resolved_count: int
    review_required_count: int
    unresolved_count: int
    reused_resolution_count: int
    cache_hit: bool
    cache_key: str
    cache_path: str
    request_id: str | None
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    cached_source_estimated_cost_usd: float | None
    batch_count: int
    provider_call_count: int
    batch_cache_hit_count: int
    request_ids: tuple[str, ...]
    decisions: tuple[ResolutionDecisionRecord, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class OpenAIAmbiguityResolver:
    provider = "openai"

    def __init__(
        self,
        *,
        config: AmbiguityResolutionConfig,
        cache_dir: Path,
        client=None,
    ):
        self.config = config
        self.cache_dir = Path(cache_dir)
        self._client = client

    def _client_or_create(self):
        if self._client is not None:
            return self._client
        api_key = os.getenv(self.config.api_key_env)
        if not api_key:
            raise AmbiguityResolutionError(
                f"Missing {self.config.api_key_env}. Put the key in .env or export it in the shell."
            )
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover
            raise AmbiguityResolutionError("OpenAI Python package is not installed") from exc
        self._client = OpenAI(
            api_key=api_key,
            timeout=self.config.timeout_sec,
            max_retries=self.config.max_retries,
        )
        return self._client

    @staticmethod
    def _usage(response) -> tuple[int | None, int | None]:
        usage = getattr(response, "usage", None)
        if usage is None:
            return None, None
        if isinstance(usage, dict):
            return usage.get("input_tokens"), usage.get("output_tokens")
        return getattr(usage, "input_tokens", None), getattr(usage, "output_tokens", None)

    def _estimate_cost(self, input_tokens: int | None, output_tokens: int | None) -> float | None:
        if input_tokens is None and output_tokens is None:
            return None
        return (
            (float(input_tokens or 0) / 1_000_000.0) * self.config.input_price_per_million_usd
            + (float(output_tokens or 0) / 1_000_000.0) * self.config.output_price_per_million_usd
        )

    @staticmethod
    def _slug(value: str) -> str:
        safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in value).strip("._")
        return safe[:100] or "lecture"

    def _cache_key(self, payload: dict[str, Any]) -> str:
        material = {
            "cache_schema_version": RESOLUTION_SCHEMA_VERSION,
            "resolver_version": self.config.resolver_version,
            "policy_version": self.config.policy_version,
            "prompt_version": self.config.prompt_version,
            "model": self.config.model,
            "reasoning_effort": self.config.reasoning_effort,
            "max_ambiguities_per_request": self.config.max_ambiguities_per_request,
            "request": payload,
        }
        raw = json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def _cache_path(self, lecture_id: str, cache_key: str) -> Path:
        return self.cache_dir / f"{self._slug(lecture_id)}_{cache_key[:20]}.json"

    @staticmethod
    def _validate_decisions(
        payload: dict[str, Any],
        *,
        expected: dict[str, set[str]],
    ) -> tuple[SemanticResolutionDecision, ...]:
        raw = payload.get("decisions")
        if not isinstance(raw, list):
            raise AmbiguityResolutionError("Resolver returned no decisions array")
        seen: set[str] = set()
        decisions: list[SemanticResolutionDecision] = []
        for item in raw:
            if not isinstance(item, dict):
                raise AmbiguityResolutionError("Resolver decision was not an object")
            ambiguity_pk = str(item.get("ambiguity_pk", ""))
            if ambiguity_pk not in expected:
                raise AmbiguityResolutionError(f"Resolver returned unknown ambiguity_pk={ambiguity_pk}")
            if ambiguity_pk in seen:
                raise AmbiguityResolutionError(f"Resolver duplicated ambiguity_pk={ambiguity_pk}")
            judgment = str(item.get("judgment", ""))
            if judgment not in {"SUPPORTED_CORRECTION", "REVIEW_REQUIRED", "NO_SAFE_RESOLUTION"}:
                raise AmbiguityResolutionError(f"Resolver returned invalid judgment={judgment}")
            support = str(item.get("current_lecture_support", ""))
            if support not in {"STRONG", "PARTIAL", "WEAK", "NONE"}:
                raise AmbiguityResolutionError(f"Resolver returned invalid support={support}")
            candidate_pk = item.get("selected_candidate_pk")
            candidate_pk = None if candidate_pk is None else str(candidate_pk)
            if candidate_pk is not None and candidate_pk not in expected[ambiguity_pk]:
                raise AmbiguityResolutionError(
                    f"Resolver selected unknown candidate_pk={candidate_pk} for ambiguity={ambiguity_pk}"
                )
            if judgment == "SUPPORTED_CORRECTION" and candidate_pk is None:
                raise AmbiguityResolutionError("SUPPORTED_CORRECTION requires selected_candidate_pk")
            if judgment == "NO_SAFE_RESOLUTION" and candidate_pk is not None:
                raise AmbiguityResolutionError("NO_SAFE_RESOLUTION must not select a verified candidate")
            confidence = float(item.get("confidence", -1))
            if not 0 <= confidence <= 1:
                raise AmbiguityResolutionError("Resolver confidence must be between 0 and 1")
            suggestion = item.get("unverified_suggestion")
            if suggestion is not None:
                suggestion = str(suggestion).strip()[:120] or None
            reason = str(item.get("reason", "")).strip()[:240]
            seen.add(ambiguity_pk)
            decisions.append(SemanticResolutionDecision(
                ambiguity_pk=ambiguity_pk,
                judgment=judgment,
                selected_candidate_pk=candidate_pk,
                current_lecture_support=support,
                confidence=confidence,
                unverified_suggestion=suggestion,
                reason=reason,
            ))
        missing = set(expected) - seen
        if missing:
            raise AmbiguityResolutionError(
                "Resolver omitted ambiguities: " + ", ".join(sorted(missing))
            )
        return tuple(decisions)

    def _read_cache(
        self,
        *,
        path: Path,
        cache_key: str,
        expected: dict[str, set[str]],
    ) -> SemanticResolutionResult | None:
        if not self.config.cache_enabled or not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("schema_version") != RESOLUTION_SCHEMA_VERSION:
                return None
            if data.get("cache_key") != cache_key:
                return None
            decisions = self._validate_decisions(data.get("response", {}), expected=expected)
            usage = data.get("usage", {})
            request_ids = tuple(str(item) for item in data.get("request_ids", []) if item)
            request_id = data.get("request_id")
            if not request_ids and request_id:
                request_ids = (str(request_id),)
            return SemanticResolutionResult(
                decisions=decisions,
                model=str(data.get("model", self.config.model)),
                policy_version=str(data.get("policy_version", self.config.policy_version)),
                prompt_version=str(data.get("prompt_version", self.config.prompt_version)),
                cache_key=cache_key,
                cache_path=path,
                cache_hit=True,
                request_id=str(request_id) if request_id else None,
                input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"),
                estimated_cost_usd=0.0,
                cached_source_estimated_cost_usd=data.get("estimated_cost_usd"),
                batch_count=1,
                provider_call_count=0,
                batch_cache_hit_count=1,
                request_ids=(),
            )
        except (OSError, ValueError, TypeError, AmbiguityResolutionError):
            return None

    def _write_cache(
        self,
        *,
        path: Path,
        cache_key: str,
        payload: dict[str, Any],
        decisions: tuple[SemanticResolutionDecision, ...],
        request_id: str | None,
        request_ids: tuple[str, ...],
        provider_call_count: int,
        input_tokens: int | None,
        output_tokens: int | None,
        estimated_cost_usd: float | None,
    ) -> None:
        if not self.config.cache_enabled:
            return
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        body = {
            "schema_version": RESOLUTION_SCHEMA_VERSION,
            "cache_key": cache_key,
            "policy_version": self.config.policy_version,
            "prompt_version": self.config.prompt_version,
            "resolver_version": self.config.resolver_version,
            "model": self.config.model,
            "request_fingerprint": {
                "lecture_id": payload.get("lecture_id"),
                "detector_version": payload.get("detector_version"),
                "generator_version_prefix": payload.get("generator_version_prefix"),
                "ambiguity_count": len(payload.get("ambiguities", [])),
                "batching": payload.get("batching"),
            },
            "response": {"decisions": [asdict(item) for item in decisions]},
            "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens},
            "estimated_cost_usd": estimated_cost_usd,
            "provider_call_count": provider_call_count,
            "request_id": request_id,
            "request_ids": list(request_ids),
        }
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(path)

    @staticmethod
    def _sum_optional(values: Iterable[int | float | None]) -> int | float | None:
        material = [value for value in values if value is not None]
        if not material:
            return None
        return sum(material)

    def _request_once(
        self,
        *,
        payload: dict[str, Any],
        expected: dict[str, set[str]],
    ) -> tuple[
        tuple[SemanticResolutionDecision, ...] | None,
        str | None,
        int | None,
        int | None,
        float | None,
        str | None,
    ]:
        input_text = "INPUT_JSON:\n" + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        client = self._client_or_create()
        try:
            response = client.responses.create(
                model=self.config.model,
                store=False,
                reasoning={"effort": self.config.reasoning_effort},
                instructions=_PROMPT,
                input=[{
                    "role": "user",
                    "content": [{"type": "input_text", "text": input_text}],
                }],
                text={
                    "verbosity": "low",
                    "format": {
                        "type": "json_schema",
                        "name": "lecturevault_stage73_ambiguity_resolution",
                        "description": "Conservative semantic judgment for supplied Stage 7 technical-term ambiguities.",
                        "strict": True,
                        "schema": _RESOLUTION_SCHEMA,
                    },
                },
            )
        except Exception as exc:
            raise AmbiguityResolutionError(f"OpenAI ambiguity resolution failed: {exc}") from exc

        input_tokens, output_tokens = self._usage(response)
        estimated_cost = self._estimate_cost(input_tokens, output_tokens)
        request_id = getattr(response, "_request_id", None) or getattr(response, "id", None)
        request_id = str(request_id) if request_id else None
        raw = getattr(response, "output_text", None)
        if not isinstance(raw, str) or not raw.strip():
            return None, request_id, input_tokens, output_tokens, estimated_cost, (
                "OpenAI ambiguity resolution returned no output_text"
            )
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return None, request_id, input_tokens, output_tokens, estimated_cost, (
                "OpenAI ambiguity resolution returned invalid JSON"
            )
        try:
            decisions = self._validate_decisions(parsed, expected=expected)
        except AmbiguityResolutionError as exc:
            return None, request_id, input_tokens, output_tokens, estimated_cost, str(exc)
        return decisions, request_id, input_tokens, output_tokens, estimated_cost, None

    def _resolve_batch(
        self,
        *,
        lecture_id: str,
        payload: dict[str, Any],
        expected: dict[str, set[str]],
        batch_index: int,
        batch_count: int,
        force: bool,
    ) -> SemanticResolutionResult:
        cache_key = self._cache_key(payload)
        cache_path = self._cache_path(lecture_id, cache_key)
        if not force:
            cached = self._read_cache(path=cache_path, cache_key=cache_key, expected=expected)
            if cached is not None:
                LOGGER.info(
                    "Stage 7.3 ambiguity batch cache hit | lecture_id=%s | batch=%d/%d | ambiguities=%d",
                    lecture_id,
                    batch_index,
                    batch_count,
                    len(expected),
                )
                return cached

        max_attempts = 1 + int(self.config.validation_retries)
        request_ids: list[str] = []
        input_tokens_seen: list[int | None] = []
        output_tokens_seen: list[int | None] = []
        costs_seen: list[float | None] = []
        last_error = "unknown validation failure"
        for attempt in range(1, max_attempts + 1):
            LOGGER.info(
                "Stage 7.3 ambiguity batch request | lecture_id=%s | batch=%d/%d | attempt=%d/%d | ambiguities=%d",
                lecture_id,
                batch_index,
                batch_count,
                attempt,
                max_attempts,
                len(expected),
            )
            decisions, request_id, input_tokens, output_tokens, cost, validation_error = self._request_once(
                payload=payload,
                expected=expected,
            )
            if request_id:
                request_ids.append(request_id)
            input_tokens_seen.append(input_tokens)
            output_tokens_seen.append(output_tokens)
            costs_seen.append(cost)
            if decisions is not None:
                total_input = self._sum_optional(input_tokens_seen)
                total_output = self._sum_optional(output_tokens_seen)
                total_cost = self._sum_optional(costs_seen)
                total_input = int(total_input) if total_input is not None else None
                total_output = int(total_output) if total_output is not None else None
                total_cost = float(total_cost) if total_cost is not None else None
                final_request_id = request_ids[-1] if request_ids else None
                request_ids_tuple = tuple(request_ids)
                self._write_cache(
                    path=cache_path,
                    cache_key=cache_key,
                    payload=payload,
                    decisions=decisions,
                    request_id=final_request_id,
                    request_ids=request_ids_tuple,
                    provider_call_count=attempt,
                    input_tokens=total_input,
                    output_tokens=total_output,
                    estimated_cost_usd=total_cost,
                )
                LOGGER.info(
                    "Stage 7.3 ambiguity batch completed | lecture_id=%s | batch=%d/%d | attempts=%d | ambiguities=%d",
                    lecture_id,
                    batch_index,
                    batch_count,
                    attempt,
                    len(expected),
                )
                return SemanticResolutionResult(
                    decisions=decisions,
                    model=self.config.model,
                    policy_version=self.config.policy_version,
                    prompt_version=self.config.prompt_version,
                    cache_key=cache_key,
                    cache_path=cache_path,
                    cache_hit=False,
                    request_id=final_request_id,
                    input_tokens=total_input,
                    output_tokens=total_output,
                    estimated_cost_usd=total_cost,
                    cached_source_estimated_cost_usd=None,
                    batch_count=1,
                    provider_call_count=attempt,
                    batch_cache_hit_count=0,
                    request_ids=request_ids_tuple,
                )
            last_error = validation_error or "unknown validation failure"
            if attempt < max_attempts:
                LOGGER.warning(
                    "Stage 7.3 ambiguity batch validation failed; retrying batch only | lecture_id=%s | batch=%d/%d | attempt=%d/%d | error=%s",
                    lecture_id,
                    batch_index,
                    batch_count,
                    attempt,
                    max_attempts,
                    last_error,
                )

        raise AmbiguityResolutionError(
            f"Resolver batch {batch_index}/{batch_count} failed strict validation after {max_attempts} attempt(s): {last_error}"
        )

    def _write_batch_manifest(
        self,
        *,
        path: Path,
        aggregate_cache_key: str,
        lecture_id: str,
        batch_results: list[SemanticResolutionResult],
        ambiguity_count: int,
    ) -> None:
        if not self.config.cache_enabled:
            return
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        body = {
            "schema_version": RESOLUTION_SCHEMA_VERSION,
            "kind": "BATCH_MANIFEST",
            "aggregate_cache_key": aggregate_cache_key,
            "lecture_id": lecture_id,
            "ambiguity_count": ambiguity_count,
            "batch_size": self.config.max_ambiguities_per_request,
            "batch_count": len(batch_results),
            "provider_call_count": sum(item.provider_call_count for item in batch_results),
            "batch_cache_hit_count": sum(item.cache_hit for item in batch_results),
            "batch_cache_keys": [item.cache_key for item in batch_results],
            "batch_cache_paths": [str(item.cache_path) for item in batch_results],
            "request_ids": [rid for item in batch_results for rid in item.request_ids],
        }
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(path)

    def resolve(
        self,
        *,
        lecture_id: str,
        payload: dict[str, Any],
        force: bool = False,
    ) -> SemanticResolutionResult:
        ambiguity_rows = list(payload.get("ambiguities", []))
        expected = {
            str(row["ambiguity_pk"]): {
                str(candidate["candidate_pk"]) for candidate in row.get("candidates", [])
            }
            for row in ambiguity_rows
        }
        if not expected:
            raise AmbiguityResolutionError("Semantic resolution requires at least one ambiguity")

        batch_size = max(1, int(self.config.max_ambiguities_per_request))
        batches = [
            ambiguity_rows[offset:offset + batch_size]
            for offset in range(0, len(ambiguity_rows), batch_size)
        ]
        batch_count = len(batches)
        aggregate_cache_key = self._cache_key(payload)
        manifest_path = self.cache_dir / f"{self._slug(lecture_id)}_{aggregate_cache_key[:20]}_manifest.json"
        results: list[SemanticResolutionResult] = []

        for index, batch_rows in enumerate(batches, start=1):
            batch_payload = dict(payload)
            batch_payload["ambiguities"] = batch_rows
            batch_payload["batching"] = {
                "batch_index": index,
                "batch_count": batch_count,
                "batch_size": batch_size,
                "full_ambiguity_count": len(ambiguity_rows),
            }
            batch_expected = {
                str(row["ambiguity_pk"]): {
                    str(candidate["candidate_pk"]) for candidate in row.get("candidates", [])
                }
                for row in batch_rows
            }
            results.append(self._resolve_batch(
                lecture_id=lecture_id,
                payload=batch_payload,
                expected=batch_expected,
                batch_index=index,
                batch_count=batch_count,
                force=force,
            ))

        merged_decisions = tuple(
            decision
            for result in results
            for decision in result.decisions
        )
        # Final full-set validation is intentionally redundant. It guarantees
        # that batch partitioning cannot create a missing or duplicate decision
        # before AmbiguityResolutionProcessor persists any resolution rows.
        merged_decisions = self._validate_decisions(
            {"decisions": [asdict(item) for item in merged_decisions]},
            expected=expected,
        )

        provider_call_count = sum(item.provider_call_count for item in results)
        batch_cache_hit_count = sum(1 for item in results if item.cache_hit)
        request_ids = tuple(rid for item in results for rid in item.request_ids)
        input_tokens = self._sum_optional(item.input_tokens for item in results)
        output_tokens = self._sum_optional(item.output_tokens for item in results)
        estimated_cost = self._sum_optional(item.estimated_cost_usd for item in results)
        cached_source_cost = self._sum_optional(
            item.cached_source_estimated_cost_usd for item in results
        )
        input_tokens = int(input_tokens) if input_tokens is not None else None
        output_tokens = int(output_tokens) if output_tokens is not None else None
        estimated_cost = float(estimated_cost) if estimated_cost is not None else None
        cached_source_cost = float(cached_source_cost) if cached_source_cost is not None else None
        cache_hit = batch_cache_hit_count == batch_count
        final_request_id = request_ids[-1] if request_ids else None

        self._write_batch_manifest(
            path=manifest_path,
            aggregate_cache_key=aggregate_cache_key,
            lecture_id=lecture_id,
            batch_results=results,
            ambiguity_count=len(ambiguity_rows),
        )
        LOGGER.info(
            "Stage 7.3 ambiguity resolution batches complete | lecture_id=%s | batches=%d | provider_calls=%d | batch_cache_hits=%d | ambiguities=%d",
            lecture_id,
            batch_count,
            provider_call_count,
            batch_cache_hit_count,
            len(ambiguity_rows),
        )
        return SemanticResolutionResult(
            decisions=merged_decisions,
            model=self.config.model,
            policy_version=self.config.policy_version,
            prompt_version=self.config.prompt_version,
            cache_key=aggregate_cache_key,
            cache_path=manifest_path,
            cache_hit=cache_hit,
            request_id=final_request_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd=estimated_cost,
            cached_source_estimated_cost_usd=cached_source_cost,
            batch_count=batch_count,
            provider_call_count=provider_call_count,
            batch_cache_hit_count=batch_cache_hit_count,
            request_ids=request_ids,
        )


class AmbiguityResolutionProcessor:
    """Stage 7.3 semantic resolver with a deterministic precision-first AUTO gate."""

    def __init__(
        self,
        *,
        repository: LectureVaultRepository,
        detection_config: AmbiguityDetectionConfig,
        resolution_config: AmbiguityResolutionConfig,
        resolver: OpenAIAmbiguityResolver,
    ):
        self.repository = repository
        self.detection_config = detection_config
        self.config = resolution_config
        self.resolver = resolver
        self._validate_config()

    def _validate_config(self) -> None:
        for name in (
            "auto_confidence_threshold",
            "auto_detection_score_threshold",
            "auto_lexical_score_threshold",
            "auto_final_score_threshold",
            "auto_candidate_margin",
            "code_identifier_auto_confidence_threshold",
            "code_identifier_auto_detection_score_threshold",
            "code_identifier_auto_lexical_score_threshold",
            "code_identifier_auto_context_score_threshold",
            "code_identifier_auto_final_score_threshold",
            "code_identifier_auto_candidate_margin",
        ):
            value = float(getattr(self.config, name))
            if not 0 <= value <= 1:
                raise ValueError(f"ambiguity_resolution.{name} must be between 0 and 1")
        if self.config.context_window_segments < 0:
            raise ValueError("ambiguity_resolution.context_window_segments must be >= 0")
        if self.config.evidence_per_candidate < 1:
            raise ValueError("ambiguity_resolution.evidence_per_candidate must be >= 1")
        if self.config.max_ambiguities_per_request < 1:
            raise ValueError("ambiguity_resolution.max_ambiguities_per_request must be >= 1")
        if self.config.validation_retries < 0:
            raise ValueError("ambiguity_resolution.validation_retries must be >= 0")

    def _current_ambiguities(self, lecture_pk: str) -> list[TranscriptAmbiguity]:
        return [
            item for item in self.repository.list_transcript_ambiguities(lecture_pk)
            if item.detector_version == self.detection_config.detector_version
            and item.status not in {"MANUALLY_ACCEPTED", "MANUALLY_REJECTED"}
        ]

    def _verified_candidates(self, ambiguity_pk: str) -> list[AmbiguityCandidate]:
        prefix = self.detection_config.generator_version + ":"
        return [
            item for item in self.repository.list_ambiguity_candidates(ambiguity_pk)
            if item.candidate_source != "LLM_UNVERIFIED"
            and (
                item.generator_version == self.detection_config.generator_version
                or item.generator_version.startswith(prefix)
            )
        ]

    def _context_for_segment(
        self,
        *,
        segments: list[TranscriptSegment],
        segment_pk: str,
    ) -> dict[str, Any]:
        index_by_pk = {segment.segment_pk: idx for idx, segment in enumerate(segments)}
        idx = index_by_pk[segment_pk]
        radius = self.config.context_window_segments
        lo = max(0, idx - radius)
        hi = min(len(segments), idx + radius + 1)
        rows = []
        for pos in range(lo, hi):
            segment = segments[pos]
            rows.append({
                "segment_pk": segment.segment_pk,
                "segment_id": segment.segment_id,
                "start_sec": segment.start_sec,
                "end_sec": segment.end_sec,
                "text": segment.text,
                "is_target_segment": segment.segment_pk == segment_pk,
            })
        return {"segments": rows}

    def _payload(
        self,
        *,
        lecture_id: str,
        lecture_pk: str,
        course_code: str,
        term: str,
        ambiguities: list[TranscriptAmbiguity],
        candidate_map: dict[str, list[AmbiguityCandidate]],
        segments: list[TranscriptSegment],
    ) -> dict[str, Any]:
        primary_bindings = [
            {
                "resource_pk": binding.resource_pk,
                "version_pk": binding.version_pk,
                "role": binding.role,
            }
            for binding in self.repository.list_lecture_resource_bindings(lecture_pk)
            if binding.role == "PRIMARY"
        ]
        ambiguity_rows: list[dict[str, Any]] = []
        for ambiguity in ambiguities:
            candidates = []
            for candidate in candidate_map[ambiguity.ambiguity_pk]:
                evidence = self.repository.list_ambiguity_evidence(candidate.candidate_pk)
                evidence_rows = []
                for item in evidence[: self.config.evidence_per_candidate]:
                    evidence_rows.append({
                        "evidence_type": item.evidence_type,
                        "resource_pk": item.resource_pk,
                        "version_pk": item.version_pk,
                        "block_pk": item.block_pk,
                        "transcript_segment_pk": item.transcript_segment_pk,
                        "marker_pk": item.marker_pk,
                        "excerpt": item.excerpt[: self.config.evidence_excerpt_chars],
                        "strength": item.strength,
                    })
                candidates.append({
                    "candidate_pk": candidate.candidate_pk,
                    "candidate_text": candidate.candidate_text,
                    "candidate_source": candidate.candidate_source,
                    "term_pk": candidate.term_pk,
                    "alias_pk": candidate.alias_pk,
                    "rank": candidate.rank,
                    "lexical_score": candidate.lexical_score,
                    "context_score": candidate.context_score,
                    "final_score": candidate.final_score,
                    "eligible_for_auto_resolution": bool(candidate.eligible_for_auto_resolution),
                    "evidence": evidence_rows,
                })
            ambiguity_rows.append({
                "ambiguity_pk": ambiguity.ambiguity_pk,
                "segment_pk": ambiguity.segment_pk,
                "raw_start_char": ambiguity.raw_start_char,
                "raw_end_char": ambiguity.raw_end_char,
                "raw_text": ambiguity.raw_text,
                "ambiguity_type": ambiguity.ambiguity_type,
                "ambiguity_family": (
                    "CODE_IDENTIFIER"
                    if ambiguity.detection_method == "DETERMINISTIC_PRIMARY_CODE_IDENTIFIER_EDIT"
                    else ambiguity.ambiguity_type
                ),
                "detection_method": ambiguity.detection_method,
                "detection_score": ambiguity.detection_score,
                "context": self._context_for_segment(segments=segments, segment_pk=ambiguity.segment_pk),
                "candidates": candidates,
            })
        return {
            "policy_version": self.config.policy_version,
            "prompt_version": self.config.prompt_version,
            "lecture_id": lecture_id,
            "course": f"{course_code}/{term}",
            "detector_version": self.detection_config.detector_version,
            "generator_version_prefix": self.detection_config.generator_version,
            "primary_bindings": primary_bindings,
            "ambiguities": ambiguity_rows,
        }

    def _has_exact_primary_notebook_code_evidence(
        self,
        *,
        lecture_pk: str,
        candidate: AmbiguityCandidate,
        evidence: list[AmbiguityEvidence],
    ) -> bool:
        """Fail closed unless the selected surface exists exactly in PRIMARY code.

        A NOTEBOOK_CODE block is not enough by itself: the selected candidate must
        appear in that exact referenced block using the same case and token
        boundary. This prevents related lowercase variables or nearby code from
        authorizing an uppercase identifier correction.
        """

        surface = str(candidate.candidate_text).strip()
        if not surface:
            return False
        current_primary = {
            (binding.resource_pk, binding.version_pk)
            for binding in self.repository.list_lecture_resource_bindings(lecture_pk)
            if binding.role == "PRIMARY"
        }
        if not current_primary:
            return False
        token = re.compile(
            rf"(?<![A-Za-z0-9_]){re.escape(surface)}(?![A-Za-z0-9_])"
        )
        for item in evidence:
            if (
                item.evidence_type != "PRIMARY_RESOURCE"
                or not item.resource_pk
                or not item.version_pk
                or not item.block_pk
                or (item.resource_pk, item.version_pk) not in current_primary
            ):
                continue
            for block in self.repository.list_resource_blocks(version_pk=item.version_pk):
                if block.block_pk != item.block_pk or block.block_type != "NOTEBOOK_CODE":
                    continue
                if token.search(block.text):
                    return True
        return False

    def _auto_gate(
        self,
        *,
        lecture_pk: str,
        ambiguity: TranscriptAmbiguity,
        candidate: AmbiguityCandidate,
        all_candidates: list[AmbiguityCandidate],
        evidence: list[AmbiguityEvidence],
        decision: SemanticResolutionDecision,
    ) -> tuple[bool, tuple[str, ...]]:
        failures: list[str] = []
        code_identifier = ambiguity.detection_method == "DETERMINISTIC_PRIMARY_CODE_IDENTIFIER_EDIT"

        if decision.judgment != "SUPPORTED_CORRECTION":
            failures.append("llm_not_supported_correction")
        if decision.current_lecture_support != "STRONG":
            failures.append("llm_support_not_strong")
        confidence_threshold = (
            self.config.code_identifier_auto_confidence_threshold
            if code_identifier else self.config.auto_confidence_threshold
        )
        if decision.confidence < confidence_threshold:
            failures.append("llm_confidence_below_threshold")
        if not bool(candidate.eligible_for_auto_resolution):
            failures.append("detector_candidate_not_auto_eligible")
        if candidate.candidate_source == "LLM_UNVERIFIED":
            failures.append("unverified_candidate")
        if candidate.rank != 1:
            failures.append("selected_candidate_not_rank1")

        if code_identifier:
            if candidate.candidate_source != "PRIMARY_RESOURCE":
                failures.append("code_identifier_requires_primary_resource_candidate")
            if float(ambiguity.detection_score or 0.0) < self.config.code_identifier_auto_detection_score_threshold:
                failures.append("code_identifier_detection_score_below_threshold")
            if float(candidate.lexical_score or 0.0) < self.config.code_identifier_auto_lexical_score_threshold:
                failures.append("code_identifier_lexical_score_below_threshold")
            if float(candidate.context_score or 0.0) < self.config.code_identifier_auto_context_score_threshold:
                failures.append("code_identifier_context_score_below_threshold")
            if float(candidate.final_score or 0.0) < self.config.code_identifier_auto_final_score_threshold:
                failures.append("code_identifier_final_score_below_threshold")
            if not self._has_exact_primary_notebook_code_evidence(
                lecture_pk=lecture_pk, candidate=candidate, evidence=evidence
            ):
                failures.append("exact_primary_notebook_code_evidence_required")
            margin_threshold = self.config.code_identifier_auto_candidate_margin
        else:
            if float(ambiguity.detection_score or 0.0) < self.config.auto_detection_score_threshold:
                failures.append("detection_score_below_threshold")
            if float(candidate.lexical_score or 0.0) < self.config.auto_lexical_score_threshold:
                failures.append("lexical_score_below_threshold")
            if float(candidate.final_score or 0.0) < self.config.auto_final_score_threshold:
                failures.append("candidate_final_score_below_threshold")
            if self.config.require_primary_for_auto and not any(
                item.evidence_type == "PRIMARY_RESOURCE" for item in evidence
            ):
                failures.append("primary_evidence_required")
            margin_threshold = self.config.auto_candidate_margin

        competitors = [
            item for item in all_candidates
            if item.candidate_pk != candidate.candidate_pk and item.final_score is not None
        ]
        if competitors:
            best_other = max(float(item.final_score or 0.0) for item in competitors)
            margin = float(candidate.final_score or 0.0) - best_other
            if margin < margin_threshold:
                failures.append("candidate_margin_below_threshold")
        return (not failures, tuple(failures))

    def _persist_unverified(
        self,
        *,
        ambiguity: TranscriptAmbiguity,
        decision: SemanticResolutionDecision,
        cache_key: str,
        existing_candidates: list[AmbiguityCandidate],
        segment: TranscriptSegment,
    ) -> str | None:
        suggestion = (decision.unverified_suggestion or "").strip()
        if not suggestion:
            return None
        if any(item.candidate_text.casefold() == suggestion.casefold() for item in existing_candidates):
            return None
        generator_version = f"stage73-unverified-v1:{cache_key[:12]}"
        all_stored = self.repository.list_ambiguity_candidates(ambiguity.ambiguity_pk)
        prior = next((
            item for item in all_stored
            if item.candidate_source == "LLM_UNVERIFIED"
            and item.generator_version == generator_version
            and item.candidate_text.casefold() == suggestion.casefold()
        ), None)
        if prior is not None:
            return prior.candidate_pk
        candidate = self.repository.create_ambiguity_candidate(
            ambiguity_pk=ambiguity.ambiguity_pk,
            candidate_text=suggestion,
            candidate_source="LLM_UNVERIFIED",
            generator_version=generator_version,
            rank=max((item.rank for item in existing_candidates), default=0) + 1,
            semantic_score=decision.confidence,
            final_score=None,
            eligible_for_auto_resolution=False,
        )
        self.repository.create_ambiguity_evidence(
            candidate_pk=candidate.candidate_pk,
            evidence_type="TRANSCRIPT_CONTEXT",
            transcript_segment_pk=segment.segment_pk,
            excerpt=segment.text,
            strength=min(1.0, max(0.0, decision.confidence)),
        )
        return candidate.candidate_pk

    @staticmethod
    def _resolution_signature(
        resolution: AmbiguityResolution,
        *,
        status: str,
        candidate_pk: str | None,
        resolved_text: str | None,
        resolver_version: str,
        confidence: float,
        reason: str,
    ) -> bool:
        return (
            resolution.resolution_status == status
            and resolution.selected_candidate_pk == candidate_pk
            and resolution.resolved_text == resolved_text
            and resolution.resolver_version == resolver_version
            and resolution.confidence == confidence
            and (resolution.reason or "") == reason
        )

    def resolve(self, *, lecture_id: str, force: bool = False) -> AmbiguityResolutionReport:
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise KeyError(f"Lecture not found: {lecture_id}")
        course = self.repository.get_course_by_pk(lecture.course_pk)
        if course is None:
            raise KeyError(f"Course not found for lecture: {lecture_id}")
        segments = self.repository.list_transcript_segments(
            lecture_pk=lecture.lecture_pk,
            transcript_level="RAW",
        )
        if not segments:
            raise RuntimeError("RAW transcript not found")

        ambiguities = self._current_ambiguities(lecture.lecture_pk)
        if not ambiguities:
            return AmbiguityResolutionReport(
                lecture_id=lecture_id,
                detector_version=self.detection_config.detector_version,
                generator_version_prefix=self.detection_config.generator_version,
                resolver_version=self.config.resolver_version,
                policy_version=self.config.policy_version,
                prompt_version=self.config.prompt_version,
                model=self.config.model,
                ambiguity_count=0,
                auto_resolved_count=0,
                review_required_count=0,
                unresolved_count=0,
                reused_resolution_count=0,
                cache_hit=False,
                cache_key="",
                cache_path="",
                request_id=None,
                input_tokens=None,
                output_tokens=None,
                estimated_cost_usd=0.0,
                cached_source_estimated_cost_usd=None,
                batch_count=0,
                provider_call_count=0,
                batch_cache_hit_count=0,
                request_ids=(),
                decisions=(),
            )
        segment_by_pk = {segment.segment_pk: segment for segment in segments}
        candidate_map: dict[str, list[AmbiguityCandidate]] = {
            ambiguity.ambiguity_pk: self._verified_candidates(ambiguity.ambiguity_pk)
            for ambiguity in ambiguities
        }
        with_candidates = [
            ambiguity for ambiguity in ambiguities if candidate_map[ambiguity.ambiguity_pk]
        ]
        if not with_candidates:
            raise RuntimeError("Current ambiguities have no verified Stage 7.2.1 candidates")

        payload = self._payload(
            lecture_id=lecture_id,
            lecture_pk=lecture.lecture_pk,
            course_code=course.course_code,
            term=course.term,
            ambiguities=with_candidates,
            candidate_map=candidate_map,
            segments=segments,
        )
        semantic = self.resolver.resolve(
            lecture_id=lecture_id,
            payload=payload,
            force=force,
        )
        decision_by_pk = {item.ambiguity_pk: item for item in semantic.decisions}
        resolver_instance_version = f"{self.config.resolver_version}:{semantic.cache_key[:12]}"
        records: list[ResolutionDecisionRecord] = []
        reused = 0

        for ambiguity in with_candidates:
            candidates = candidate_map[ambiguity.ambiguity_pk]
            candidate_by_pk = {item.candidate_pk: item for item in candidates}
            decision = decision_by_pk[ambiguity.ambiguity_pk]
            selected = (
                candidate_by_pk.get(decision.selected_candidate_pk)
                if decision.selected_candidate_pk is not None else None
            )
            selected_evidence = (
                self.repository.list_ambiguity_evidence(selected.candidate_pk)
                if selected is not None else []
            )
            if selected is not None:
                auto_pass, gate_reasons = self._auto_gate(
                    lecture_pk=lecture.lecture_pk,
                    ambiguity=ambiguity,
                    candidate=selected,
                    all_candidates=candidates,
                    evidence=selected_evidence,
                    decision=decision,
                )
            else:
                auto_pass = False
                gate_reasons = ("no_verified_candidate_selected",)

            if selected is not None and auto_pass:
                status = "AUTO_RESOLVED"
                resolved_text = selected.candidate_text
                candidate_pk = selected.candidate_pk
            elif decision.judgment == "NO_SAFE_RESOLUTION" and selected is None:
                status = "UNRESOLVED"
                resolved_text = None
                candidate_pk = None
            else:
                status = "REVIEW_REQUIRED"
                resolved_text = None
                candidate_pk = selected.candidate_pk if selected is not None else None

            gate_note = "auto_gate=PASS" if auto_pass else "auto_gate=FAIL:" + ",".join(gate_reasons)
            reason = f"{decision.reason} | {gate_note}"[:1000]
            unverified_pk = self._persist_unverified(
                ambiguity=ambiguity,
                decision=decision,
                cache_key=semantic.cache_key,
                existing_candidates=candidates,
                segment=segment_by_pk[ambiguity.segment_pk],
            )

            existing = self.repository.list_ambiguity_resolutions(ambiguity.ambiguity_pk)
            matching = next((
                item for item in reversed(existing)
                if self._resolution_signature(
                    item,
                    status=status,
                    candidate_pk=candidate_pk,
                    resolved_text=resolved_text,
                    resolver_version=resolver_instance_version,
                    confidence=decision.confidence,
                    reason=reason,
                )
            ), None)
            if matching is not None:
                resolution = matching
                resolution_reused = True
                reused += 1
            else:
                resolution = self.repository.create_ambiguity_resolution(
                    ambiguity_pk=ambiguity.ambiguity_pk,
                    selected_candidate_pk=candidate_pk,
                    resolved_text=resolved_text,
                    resolution_status=status,
                    resolution_method="LLM",
                    resolver_version=resolver_instance_version,
                    confidence=decision.confidence,
                    auto_resolution_eligible=auto_pass,
                    reason=reason,
                )
                resolution_reused = False

            records.append(ResolutionDecisionRecord(
                ambiguity_pk=ambiguity.ambiguity_pk,
                raw_text=ambiguity.raw_text,
                selected_candidate_pk=candidate_pk,
                selected_candidate_text=selected.candidate_text if selected is not None else None,
                llm_judgment=decision.judgment,
                current_lecture_support=decision.current_lecture_support,
                confidence=decision.confidence,
                resolution_status=status,
                resolution_pk=resolution.resolution_pk,
                resolution_reused=resolution_reused,
                auto_gate_passed=auto_pass,
                auto_gate_reasons=gate_reasons,
                unverified_candidate_pk=unverified_pk,
                unverified_suggestion=decision.unverified_suggestion,
                reason=reason,
            ))

        return AmbiguityResolutionReport(
            lecture_id=lecture_id,
            detector_version=self.detection_config.detector_version,
            generator_version_prefix=self.detection_config.generator_version,
            resolver_version=resolver_instance_version,
            policy_version=semantic.policy_version,
            prompt_version=semantic.prompt_version,
            model=semantic.model,
            ambiguity_count=len(records),
            auto_resolved_count=sum(item.resolution_status == "AUTO_RESOLVED" for item in records),
            review_required_count=sum(item.resolution_status == "REVIEW_REQUIRED" for item in records),
            unresolved_count=sum(item.resolution_status == "UNRESOLVED" for item in records),
            reused_resolution_count=reused,
            cache_hit=semantic.cache_hit,
            cache_key=semantic.cache_key,
            cache_path=str(semantic.cache_path),
            request_id=semantic.request_id,
            input_tokens=semantic.input_tokens,
            output_tokens=semantic.output_tokens,
            estimated_cost_usd=semantic.estimated_cost_usd,
            cached_source_estimated_cost_usd=semantic.cached_source_estimated_cost_usd,
            batch_count=semantic.batch_count,
            provider_call_count=semantic.provider_call_count,
            batch_cache_hit_count=semantic.batch_cache_hit_count,
            request_ids=semantic.request_ids,
            decisions=tuple(records),
        )
