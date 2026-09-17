from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any, Iterable

from lecturevault.config import ClaimExtractionConfig
from lecturevault.db.models import AtomicClaim, ClaimExtractionRun, ClaimEvidenceSpan
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.knowledge.claims import CLAIM_CATEGORIES
from lecturevault.knowledge.evidence import (
    CanonicalEvidenceLocation,
    CanonicalEvidenceLocationError,
    CanonicalEvidenceLocator,
    load_canonical_evidence_document,
)


CLAIM_EXTRACTION_CONTRACT_VERSION = "stage82-claim-extraction-v1"
CLAIM_EXTRACTOR_VERSION = "stage821-atomic-claim-extractor-v1"
CLAIM_ARTIFACT_SCHEMA = "stage82-atomic-claims-artifact-v1"
CLAIM_ARTIFACT_TYPE = "ATOMIC_CLAIMS"


class ClaimExtractionError(RuntimeError):
    """Raised when Stage 8.2 cannot safely produce a grounded claim artifact."""


@dataclass(frozen=True)
class ResourceContextCandidate:
    resource_pk: str
    version_pk: str
    block_pk: str
    source_sha256: str
    resource_type: str
    resource_name: str
    block_type: str
    locator_json: str
    prompt_excerpt: str
    score: int

    def prompt_payload(self) -> dict[str, Any]:
        return {
            "resource_pk": self.resource_pk,
            "version_pk": self.version_pk,
            "block_pk": self.block_pk,
            "resource_type": self.resource_type,
            "resource_name": self.resource_name,
            "block_type": self.block_type,
            "locator_json": self.locator_json,
            "excerpt": self.prompt_excerpt,
        }


@dataclass(frozen=True)
class ResourceContextReference:
    block_pk: str
    excerpt: str


@dataclass(frozen=True)
class AtomicClaimCandidate:
    claim_text: str
    claim_category: str
    evidence_excerpt: str
    source_language: str
    concept_key: str
    resource_context: tuple[ResourceContextReference, ...]


@dataclass(frozen=True)
class SegmentExtractionResult:
    segment_id: str
    candidates: tuple[AtomicClaimCandidate, ...]
    model: str
    prompt_version: str
    cache_key: str
    cache_path: Path
    cache_hit: bool
    request_id: str | None
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    cached_source_estimated_cost_usd: float | None = None


@dataclass(frozen=True)
class StoredClaimResult:
    claim: AtomicClaim
    transcript_evidence: ClaimEvidenceSpan
    resource_evidence: tuple[ClaimEvidenceSpan, ...]
    ambiguity_dependencies: tuple[str, ...]
    overlap_duplicate_of: str | None


@dataclass(frozen=True)
class RejectedClaimCandidate:
    segment_id: str
    ordinal: int
    claim_text: str
    evidence_excerpt: str
    reason: str


@dataclass(frozen=True)
class ClaimExtractionReport:
    lecture_id: str
    lecture_pk: str
    canonical_pk: str
    run_pk: str
    model: str
    prompt_version: str
    contract_version: str
    extractor_version: str
    input_hash: str
    artifact_path: Path
    artifact_sha256: str
    claim_count: int
    extracted_count: int
    uncertain_count: int
    overlap_duplicate_count: int
    rejected_count: int
    cache_hit_count: int
    provider_call_count: int
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    reused: bool
    source_cache_hit_count: int | None = None
    source_provider_call_count: int | None = None
    source_input_tokens: int | None = None
    source_output_tokens: int | None = None
    source_estimated_cost_usd: float | None = None


_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "claim_text": {"type": "string"},
                    "claim_category": {
                        "type": "string",
                        "enum": sorted(CLAIM_CATEGORIES),
                    },
                    "evidence_excerpt": {
                        "type": "string",
                        "description": (
                            "A character-for-character contiguous substring copied directly from "
                            "CANONICAL_TRANSCRIPT_SEGMENT. It must satisfy Python membership "
                            "evidence_excerpt in CANONICAL_TRANSCRIPT_SEGMENT without normalization."
                        ),
                    },
                    "source_language": {
                        "type": "string",
                        "enum": ["en", "ko", "mixed", "unknown"],
                    },
                    "concept_key": {"type": "string"},
                    "resource_context": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                "block_pk": {"type": "string"},
                                "excerpt": {"type": "string"},
                            },
                            "required": ["block_pk", "excerpt"],
                        },
                    },
                },
                "required": [
                    "claim_text",
                    "claim_category",
                    "evidence_excerpt",
                    "source_language",
                    "concept_key",
                    "resource_context",
                ],
            },
        }
    },
    "required": ["claims"],
}


_PROMPT = """You are LectureVault's conservative atomic-claim extractor for ONE university lecture segment.

MISSION
Extract only claims that are explicitly supported by the supplied CANONICAL_TRANSCRIPT_SEGMENT. Each output item must be one atomic proposition that can be independently checked. Do not summarize the entire segment. Do not add background knowledge.

EVIDENCE RULES
1. CANONICAL_TRANSCRIPT_SEGMENT is the only source allowed to establish that the speaker said a claim.
2. PRIMARY_RESOURCE_CONTEXT may help with terminology, symbols, names, or interpretation, but it must NEVER create a claim that is absent from the transcript segment.
3. evidence_excerpt is a literal COPY operation, not a reconstruction. It MUST be one contiguous character-for-character substring of CANONICAL_TRANSCRIPT_SEGMENT and must satisfy the exact Python check `evidence_excerpt in CANONICAL_TRANSCRIPT_SEGMENT`. Preserve every selected character exactly: capitalization, punctuation, apostrophes, contractions, spacing, symbols, discourse words, and wording. Never paraphrase, normalize, autocorrect, expand contractions, contract words, change case, drop a leading word such as "So", or use ellipses. For example, if the transcript says "we are", evidence_excerpt must not say "we're"; if it says "So you'll", do not return "You'll".
4. Before returning each item, re-check the proposed evidence_excerpt against CANONICAL_TRANSCRIPT_SEGMENT character-for-character. If it would fail the exact membership check, copy it again directly from the segment or omit that claim. If the same short phrase appears more than once, expand the excerpt with enough surrounding VERBATIM characters to identify exactly one occurrence.
5. Do NOT output character offsets, timestamps, or segment coordinates. LectureVault computes those deterministically after your response.
6. If an adequate exact verbatim transcript excerpt cannot be supplied, omit the claim.
7. If a resource conflicts with the transcript, preserve the transcript meaning. Do not silently correct the speaker.
8. Do not use outside/general knowledge to repair, strengthen, or complete a claim.

ATOMICITY
9. One item = one independently checkable proposition. Split independent clauses when one could be true and another false.
10. Keep claim_text faithful to the evidence. It may normalize grammar/disfluency into a clear proposition, but must not change meaning or add facts. Technical terms, names, numbers, identifiers, and symbols in claim_text must be supported by the transcript evidence itself; do not substitute a resource-only term for the speaker's wording.
11. Keep claim_text in the language of the evidence. Do not translate. Use source_language=en, ko, mixed, or unknown.

CATEGORIES
DEFINITION = defines what something is or means.
EXPLANATION = explains a property, relationship, reason, interpretation, or mechanism.
EXAMPLE = presents a concrete example or illustration.
PROCEDURE = tells how to perform a step, method, computation, or workflow.
RESULT = states an observed/calculated result, output, or conclusion from the lecture activity.
ADMINISTRATIVE = logistics, deadlines, grading, navigation, setup, or class management.
OTHER = supported lecture claim that does not fit the categories above.

CONCEPT KEY
concept_key is a short grouping label for later organization. It is not evidence and must not add factual content. Use an empty string if no stable concept label is clear.

PRIMARY RESOURCE CONTEXT
12. You may cite zero or more supplied PRIMARY_RESOURCE_CONTEXT blocks only when that exact block helped interpret the transcript claim.
13. A resource_context excerpt must be copied verbatim from the supplied resource block excerpt and block_pk must be one of the supplied block_pks.
14. Resource context is contextual evidence only, never the primary proof that the speaker made the claim.

OVERLAP
Adjacent recording chunks can overlap. Extract normally from this segment; LectureVault performs deterministic duplicate marking across overlapping segment envelopes later.

Return no claims when the segment contains no safely grounded atomic claims.
"""


def _json_hash(payload: Any) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


CLAIM_PROMPT_SHA256 = hashlib.sha256(_PROMPT.encode("utf-8")).hexdigest()
CLAIM_OUTPUT_SCHEMA_SHA256 = _json_hash(_OUTPUT_SCHEMA)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z._-]+", "_", value).strip("._")
    return cleaned[:100] or "lecture"


def _claim_key(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().casefold())


_CONTEXT_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
    "in", "is", "it", "of", "on", "or", "that", "the", "this", "to",
    "was", "we", "were", "with", "you", "그리고", "하지만", "또는", "입니다", "있는",
}


def _tokens(text: str) -> set[str]:
    return {
        token.casefold()
        for token in re.findall(r"[0-9A-Za-z_]+|[가-힣]{2,}", text)
        if len(token) >= 2 and token.casefold() not in _CONTEXT_STOPWORDS
    }


class OpenAIAtomicClaimExtractor:
    provider = "openai"

    def __init__(
        self,
        *,
        config: ClaimExtractionConfig,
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
            raise ClaimExtractionError(
                f"Missing {self.config.api_key_env}. Put the key in .env or export it in the shell."
            )
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover
            raise ClaimExtractionError("OpenAI Python package is not installed") from exc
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
            float(input_tokens or 0) / 1_000_000.0 * self.config.input_price_per_million_usd
            + float(output_tokens or 0) / 1_000_000.0 * self.config.output_price_per_million_usd
        )

    def _cache_path(self, *, lecture_id: str, segment_id: str, key: str) -> Path:
        return self.cache_dir / f"{_slug(lecture_id)}_{_slug(segment_id)}_{key[:20]}.json"

    def _validate_payload(
        self,
        payload: dict[str, Any],
        *,
        allowed_resource_blocks: set[str],
    ) -> tuple[AtomicClaimCandidate, ...]:
        raw_claims = payload.get("claims")
        if not isinstance(raw_claims, list):
            raise ClaimExtractionError("Atomic claim extractor returned no claims array")
        if len(raw_claims) > self.config.max_claims_per_segment:
            raise ClaimExtractionError(
                f"Atomic claim extractor returned too many claims: {len(raw_claims)} > {self.config.max_claims_per_segment}"
            )
        result: list[AtomicClaimCandidate] = []
        for index, item in enumerate(raw_claims, start=1):
            if not isinstance(item, dict):
                raise ClaimExtractionError(f"Claim #{index} is not an object")
            claim_text = str(item.get("claim_text", "")).strip()
            category = str(item.get("claim_category", "")).strip().upper()
            evidence_excerpt = str(item.get("evidence_excerpt", ""))
            source_language = str(item.get("source_language", "unknown")).strip().lower()
            concept_key = str(item.get("concept_key", "")).strip()[:160]
            if not claim_text:
                raise ClaimExtractionError(f"Claim #{index} has empty claim_text")
            if category not in CLAIM_CATEGORIES:
                raise ClaimExtractionError(f"Claim #{index} has invalid category={category}")
            if not evidence_excerpt.strip():
                raise ClaimExtractionError(f"Claim #{index} has empty evidence_excerpt")
            if source_language not in {"en", "ko", "mixed", "unknown"}:
                raise ClaimExtractionError(f"Claim #{index} has invalid source_language={source_language}")
            refs_raw = item.get("resource_context")
            if not isinstance(refs_raw, list):
                raise ClaimExtractionError(f"Claim #{index} resource_context is not an array")
            refs: list[ResourceContextReference] = []
            for ref in refs_raw:
                if not isinstance(ref, dict):
                    raise ClaimExtractionError(f"Claim #{index} resource_context item is not an object")
                block_pk = str(ref.get("block_pk", "")).strip()
                excerpt = str(ref.get("excerpt", ""))
                if not block_pk or block_pk not in allowed_resource_blocks:
                    raise ClaimExtractionError(
                        f"Claim #{index} referenced resource block not supplied to model: {block_pk}"
                    )
                if not excerpt.strip():
                    raise ClaimExtractionError(f"Claim #{index} has empty resource excerpt")
                refs.append(ResourceContextReference(block_pk=block_pk, excerpt=excerpt))
            result.append(
                AtomicClaimCandidate(
                    claim_text=claim_text,
                    claim_category=category,
                    evidence_excerpt=evidence_excerpt,
                    source_language=source_language,
                    concept_key=concept_key,
                    resource_context=tuple(refs),
                )
            )
        return tuple(result)

    def _read_cache(
        self,
        *,
        path: Path,
        cache_key: str,
        segment_id: str,
        allowed_resource_blocks: set[str],
    ) -> SegmentExtractionResult | None:
        if not self.config.cache_enabled or not path.is_file():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if payload.get("cache_key") != cache_key:
                return None
            candidates = self._validate_payload(
                payload.get("response", {}),
                allowed_resource_blocks=allowed_resource_blocks,
            )
            usage = payload.get("usage") or {}
            return SegmentExtractionResult(
                segment_id=segment_id,
                candidates=candidates,
                model=str(payload.get("model", self.config.model)),
                prompt_version=str(payload.get("prompt_version", self.config.prompt_version)),
                cache_key=cache_key,
                cache_path=path,
                cache_hit=True,
                request_id=payload.get("request_id"),
                input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"),
                estimated_cost_usd=0.0,
                cached_source_estimated_cost_usd=payload.get("estimated_cost_usd"),
            )
        except (OSError, ValueError, ClaimExtractionError, json.JSONDecodeError):
            return None

    def _write_cache(
        self,
        *,
        path: Path,
        cache_key: str,
        request_payload: dict[str, Any],
        raw_response: dict[str, Any],
        request_id: str | None,
        input_tokens: int | None,
        output_tokens: int | None,
        estimated_cost_usd: float | None,
    ) -> None:
        if not self.config.cache_enabled:
            return
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        body = {
            "schema_version": "stage82-claim-cache-v1",
            "cache_key": cache_key,
            "contract_version": CLAIM_EXTRACTION_CONTRACT_VERSION,
            "extractor_version": CLAIM_EXTRACTOR_VERSION,
            "prompt_version": self.config.prompt_version,
            "prompt_sha256": CLAIM_PROMPT_SHA256,
            "output_schema_sha256": CLAIM_OUTPUT_SCHEMA_SHA256,
            "model": self.config.model,
            "request_fingerprint": {
                "lecture_id": request_payload.get("lecture_id"),
                "canonical_pk": request_payload.get("canonical_pk"),
                "canonical_text_sha256": request_payload.get("canonical_text_sha256"),
                "segment_id": request_payload.get("segment_id"),
                "resource_context_count": len(request_payload.get("primary_resource_context", [])),
            },
            "response": raw_response,
            "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens},
            "estimated_cost_usd": estimated_cost_usd,
            "request_id": request_id,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(path)

    def extract_segment(
        self,
        *,
        lecture_id: str,
        canonical_pk: str,
        canonical_text_sha256: str,
        segment_id: str,
        segment_language: str | None,
        transcript_text: str,
        speaker_role: str | None,
        speaker_label: str | None,
        pending_ambiguities: Iterable[dict[str, Any]],
        primary_resource_context: Iterable[ResourceContextCandidate],
    ) -> SegmentExtractionResult:
        resources = list(primary_resource_context)
        request_payload = {
            "contract_version": CLAIM_EXTRACTION_CONTRACT_VERSION,
            "extractor_version": CLAIM_EXTRACTOR_VERSION,
            "prompt_version": self.config.prompt_version,
            "lecture_id": lecture_id,
            "canonical_pk": canonical_pk,
            "canonical_text_sha256": canonical_text_sha256,
            "segment_id": segment_id,
            "segment_language": segment_language or "unknown",
            "speaker_role": speaker_role or "UNKNOWN",
            "speaker_label": speaker_label or "",
            "canonical_transcript_segment": transcript_text,
            "pending_ambiguities": list(pending_ambiguities),
            "primary_resource_context": [item.prompt_payload() for item in resources],
        }
        key_material = {
            "model": self.config.model,
            "reasoning_effort": self.config.reasoning_effort,
            "prompt_sha256": CLAIM_PROMPT_SHA256,
            "output_schema_sha256": CLAIM_OUTPUT_SCHEMA_SHA256,
            "request": request_payload,
        }
        cache_key = _json_hash(key_material)
        cache_path = self._cache_path(lecture_id=lecture_id, segment_id=segment_id, key=cache_key)
        allowed_blocks = {item.block_pk for item in resources}
        cached = self._read_cache(
            path=cache_path,
            cache_key=cache_key,
            segment_id=segment_id,
            allowed_resource_blocks=allowed_blocks,
        )
        if cached is not None:
            return cached

        client = self._client_or_create()
        input_json = "INPUT_JSON:\n" + json.dumps(
            request_payload, ensure_ascii=False, separators=(",", ":")
        )
        try:
            response = client.responses.create(
                model=self.config.model,
                store=False,
                reasoning={"effort": self.config.reasoning_effort},
                instructions=_PROMPT,
                input=[{
                    "role": "user",
                    "content": [{"type": "input_text", "text": input_json}],
                }],
                text={
                    "verbosity": "low",
                    "format": {
                        "type": "json_schema",
                        "name": "lecture_atomic_claim_extraction",
                        "description": "Atomic lecture claims grounded by exact verbatim transcript excerpts.",
                        "strict": True,
                        "schema": _OUTPUT_SCHEMA,
                    },
                },
            )
        except Exception as exc:
            raise ClaimExtractionError(f"OpenAI atomic claim extraction failed for {segment_id}: {exc}") from exc
        raw = getattr(response, "output_text", None)
        if not isinstance(raw, str) or not raw.strip():
            raise ClaimExtractionError(f"OpenAI atomic claim extraction returned no output_text for {segment_id}")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ClaimExtractionError(f"OpenAI atomic claim extraction returned invalid JSON for {segment_id}") from exc
        candidates = self._validate_payload(parsed, allowed_resource_blocks=allowed_blocks)
        input_tokens, output_tokens = self._usage(response)
        estimated_cost = self._estimate_cost(input_tokens, output_tokens)
        request_id = getattr(response, "_request_id", None) or getattr(response, "id", None)
        request_id = str(request_id) if request_id else None
        self._write_cache(
            path=cache_path,
            cache_key=cache_key,
            request_payload=request_payload,
            raw_response=parsed,
            request_id=request_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd=estimated_cost,
        )
        return SegmentExtractionResult(
            segment_id=segment_id,
            candidates=candidates,
            model=self.config.model,
            prompt_version=self.config.prompt_version,
            cache_key=cache_key,
            cache_path=cache_path,
            cache_hit=False,
            request_id=request_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd=estimated_cost,
            cached_source_estimated_cost_usd=None,
        )


class AtomicClaimExtractionProcessor:
    def __init__(
        self,
        *,
        repository: LectureVaultRepository,
        config: ClaimExtractionConfig,
        backend: OpenAIAtomicClaimExtractor,
        output_root: Path,
    ):
        self.repository = repository
        self.config = config
        self.backend = backend
        self.output_root = Path(output_root)

    def _primary_bindings_snapshot(self, lecture_pk: str) -> list[dict[str, str]]:
        rows: list[dict[str, str]] = []
        for binding in self.repository.list_lecture_resource_bindings(lecture_pk):
            if binding.role.upper() != "PRIMARY":
                continue
            resource = self.repository.get_resource(binding.resource_pk)
            version = self.repository.get_resource_version(binding.version_pk)
            if resource is None or version is None:
                raise ClaimExtractionError(
                    f"PRIMARY binding provenance is incomplete: {binding.binding_pk}"
                )
            if version.resource_pk != resource.resource_pk:
                raise ClaimExtractionError(
                    f"PRIMARY binding version/resource mismatch: {binding.binding_pk}"
                )
            rows.append({
                "binding_pk": binding.binding_pk,
                "resource_pk": resource.resource_pk,
                "version_pk": version.version_pk,
                "sha256": version.sha256,
                "resource_type": resource.resource_type,
                "resource_name": resource.file_name or resource.file_path_or_url,
            })
        rows.sort(key=lambda row: (row["resource_pk"], row["version_pk"]))
        return rows

    def _input_hash(
        self,
        *,
        lecture_id: str,
        canonical_pk: str,
        canonical_sha256: str,
        canonical_text_sha256: str,
        speaker_role: str | None,
        speaker_label: str | None,
        primary_snapshot: list[dict[str, str]],
        ambiguity_snapshot: list[dict[str, str]],
    ) -> str:
        return _json_hash({
            "contract_version": CLAIM_EXTRACTION_CONTRACT_VERSION,
            "extractor_version": CLAIM_EXTRACTOR_VERSION,
            "prompt_version": self.config.prompt_version,
            "prompt_sha256": CLAIM_PROMPT_SHA256,
            "output_schema_sha256": CLAIM_OUTPUT_SCHEMA_SHA256,
            "provider": self.config.provider,
            "model": self.config.model,
            "reasoning_effort": self.config.reasoning_effort,
            "lecture_id": lecture_id,
            "canonical_pk": canonical_pk,
            "canonical_sha256": canonical_sha256,
            "canonical_text_sha256": canonical_text_sha256,
            "speaker_role": speaker_role or "UNKNOWN",
            "speaker_label": speaker_label or "",
            "primary_bindings": primary_snapshot,
            "ambiguity_snapshot": ambiguity_snapshot,
            "primary_context_blocks": self.config.primary_context_blocks,
            "primary_context_excerpt_chars": self.config.primary_context_excerpt_chars,
            "max_claims_per_segment": self.config.max_claims_per_segment,
        })

    def _ambiguity_snapshot(self, document) -> list[dict[str, str]]:
        rows: list[dict[str, str]] = []
        seen: set[str] = set()
        for segment in document.segments:
            for ambiguity_pk in segment.pending_ambiguity_pks:
                if ambiguity_pk in seen:
                    continue
                seen.add(ambiguity_pk)
                ambiguity = self.repository.get_transcript_ambiguity(ambiguity_pk)
                if ambiguity is None:
                    raise ClaimExtractionError(
                        f"Canonical pending ambiguity is missing from DB: {ambiguity_pk}"
                    )
                rows.append({
                    "ambiguity_pk": ambiguity.ambiguity_pk,
                    "status": ambiguity.status,
                    "raw_text": ambiguity.raw_text,
                    "detector_version": ambiguity.detector_version,
                })
        rows.sort(key=lambda row: row["ambiguity_pk"])
        return rows

    def _resource_context_for_segment(
        self,
        *,
        lecture_pk: str,
        segment_text: str,
    ) -> list[ResourceContextCandidate]:
        segment_tokens = _tokens(segment_text)
        candidates: list[ResourceContextCandidate] = []
        for binding in self.repository.list_lecture_resource_bindings(lecture_pk):
            if binding.role.upper() != "PRIMARY":
                continue
            resource = self.repository.get_resource(binding.resource_pk)
            version = self.repository.get_resource_version(binding.version_pk)
            if resource is None or version is None:
                continue
            for block in self.repository.list_resource_blocks(version_pk=binding.version_pk):
                block_tokens = _tokens(block.text)
                score = len(segment_tokens & block_tokens)
                if score <= 0:
                    continue
                excerpt = block.text[: self.config.primary_context_excerpt_chars]
                candidates.append(ResourceContextCandidate(
                    resource_pk=resource.resource_pk,
                    version_pk=version.version_pk,
                    block_pk=block.block_pk,
                    source_sha256=version.sha256,
                    resource_type=resource.resource_type,
                    resource_name=resource.file_name or resource.file_path_or_url,
                    block_type=block.block_type,
                    locator_json=block.locator_json,
                    prompt_excerpt=excerpt,
                    score=score,
                ))
        candidates.sort(key=lambda item: (-item.score, item.resource_name.casefold(), item.block_pk))
        return candidates[: self.config.primary_context_blocks]

    def _pending_ambiguity_payloads(self, segment) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for ambiguity_pk in segment.pending_ambiguity_pks:
            ambiguity = self.repository.get_transcript_ambiguity(ambiguity_pk)
            if ambiguity is None:
                raise ClaimExtractionError(
                    f"Canonical pending ambiguity is missing from DB: {ambiguity_pk}"
                )
            result.append({
                "ambiguity_pk": ambiguity.ambiguity_pk,
                "raw_text": ambiguity.raw_text,
                "status": ambiguity.status,
                "ambiguity_type": ambiguity.ambiguity_type,
            })
        return result

    @staticmethod
    def _sum_optional(values: Iterable[int | None]) -> int | None:
        items = [value for value in values if value is not None]
        return sum(items) if items else None

    @staticmethod
    def _sum_float_optional(values: Iterable[float | None]) -> float | None:
        items = [value for value in values if value is not None]
        return sum(items) if items else None

    def _validate_candidate_location(
        self,
        *,
        locator: CanonicalEvidenceLocator,
        segment_id: str,
        candidate: AtomicClaimCandidate,
    ) -> CanonicalEvidenceLocation:
        return locator.find_exact(
            excerpt=candidate.evidence_excerpt,
            segment_id=segment_id,
        )

    def _validated_resource_refs(
        self,
        *,
        candidate: AtomicClaimCandidate,
        supplied_context: list[ResourceContextCandidate],
    ) -> list[tuple[ResourceContextCandidate, str]]:
        by_pk = {item.block_pk: item for item in supplied_context}
        result: list[tuple[ResourceContextCandidate, str]] = []
        seen: set[tuple[str, str]] = set()
        for ref in candidate.resource_context:
            context = by_pk.get(ref.block_pk)
            if context is None:
                continue
            if ref.excerpt not in context.prompt_excerpt:
                continue
            key = (context.block_pk, ref.excerpt)
            if key in seen:
                continue
            seen.add(key)
            result.append((context, ref.excerpt))
        return result

    def _critical_ambiguities(self, *, segment, excerpt: str) -> list[str]:
        result: list[str] = []
        for ambiguity_pk in segment.pending_ambiguity_pks:
            ambiguity = self.repository.get_transcript_ambiguity(ambiguity_pk)
            if ambiguity is None:
                continue
            raw = (ambiguity.raw_text or "").strip()
            if raw and raw in excerpt:
                result.append(ambiguity_pk)
        return result

    def _load_reused_report(
        self,
        *,
        run: ClaimExtractionRun,
        lecture_id: str,
        artifact_path: Path,
    ) -> ClaimExtractionReport:
        if run.status != "COMPLETED" or not artifact_path.is_file():
            raise ClaimExtractionError(
                "Matching Stage 8 extraction run exists but is not a reusable completed artifact"
            )
        payload = json.loads(artifact_path.read_text(encoding="utf-8"))
        if payload.get("run_pk") != run.run_pk or payload.get("input_hash") != run.input_hash:
            raise ClaimExtractionError("Existing Stage 8 claim artifact does not match extraction-run identity")
        sha = _sha256_file(artifact_path)
        artifact_row = self.repository.get_artifact_by_path(
            lecture_pk=run.lecture_pk,
            artifact_type=CLAIM_ARTIFACT_TYPE,
            file_path=artifact_path,
        )
        if artifact_row is None or not artifact_row.sha256:
            raise ClaimExtractionError("Reusable Stage 8 claim artifact is not registered with a pinned SHA-256")
        if artifact_row.sha256.lower() != sha:
            raise ClaimExtractionError("Reusable Stage 8 claim artifact SHA-256 no longer matches DB provenance")
        if artifact_row.schema_version != CLAIM_ARTIFACT_SCHEMA:
            raise ClaimExtractionError("Reusable Stage 8 claim artifact schema does not match Stage 8.2")
        summary = payload.get("summary") or {}
        usage = payload.get("usage") or {}
        return ClaimExtractionReport(
            lecture_id=lecture_id,
            lecture_pk=run.lecture_pk,
            canonical_pk=run.canonical_pk,
            run_pk=run.run_pk,
            model=str(payload.get("model", self.config.model)),
            prompt_version=str(payload.get("prompt_version", self.config.prompt_version)),
            contract_version=run.contract_version,
            extractor_version=run.extractor_version,
            input_hash=run.input_hash,
            artifact_path=artifact_path,
            artifact_sha256=sha,
            claim_count=int(summary.get("claim_count", 0)),
            extracted_count=int(summary.get("extracted_count", 0)),
            uncertain_count=int(summary.get("uncertain_count", 0)),
            overlap_duplicate_count=int(summary.get("overlap_duplicate_count", 0)),
            rejected_count=int(summary.get("rejected_count", 0)),
            # Invocation-level accounting: artifact reuse performs no segment cache reads
            # and no provider calls. Source artifact creation statistics are exposed
            # separately so CLI output cannot imply that reused runs incurred new cost.
            cache_hit_count=0,
            provider_call_count=0,
            input_tokens=0,
            output_tokens=0,
            estimated_cost_usd=0.0,
            reused=True,
            source_cache_hit_count=int(summary.get("cache_hit_count", 0)),
            source_provider_call_count=int(summary.get("provider_call_count", 0)),
            source_input_tokens=usage.get("input_tokens"),
            source_output_tokens=usage.get("output_tokens"),
            source_estimated_cost_usd=usage.get("estimated_cost_usd"),
        )

    def extract(
        self,
        *,
        lecture_id: str,
        canonical_pk: str | None = None,
        speaker_role: str | None = None,
        speaker_label: str | None = None,
    ) -> ClaimExtractionReport:
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise KeyError(f"Lecture not found: {lecture_id}")
        if canonical_pk is None:
            versions = self.repository.list_golden_transcript_versions(lecture.lecture_pk)
            if not versions:
                raise ClaimExtractionError(f"No Canonical Transcript exists for {lecture_id}")
            canonical = versions[-1]
        else:
            canonical = self.repository.get_golden_transcript_version(canonical_pk)
            if canonical is None:
                raise KeyError(f"Canonical transcript not found: {canonical_pk}")
        if canonical.lecture_pk != lecture.lecture_pk:
            raise ClaimExtractionError("Selected Canonical Transcript belongs to a different lecture")

        document = load_canonical_evidence_document(canonical)
        primary_snapshot = self._primary_bindings_snapshot(lecture.lecture_pk)
        ambiguity_snapshot = self._ambiguity_snapshot(document)
        input_hash = self._input_hash(
            lecture_id=lecture_id,
            canonical_pk=canonical.golden_pk,
            canonical_sha256=canonical.sha256,
            canonical_text_sha256=document.text_sha256,
            speaker_role=speaker_role,
            speaker_label=speaker_label,
            primary_snapshot=primary_snapshot,
            ambiguity_snapshot=ambiguity_snapshot,
        )
        run, reused = self.repository.create_claim_extraction_run(
            lecture_pk=lecture.lecture_pk,
            canonical_pk=canonical.golden_pk,
            canonical_sha256=canonical.sha256,
            canonical_text_sha256=document.text_sha256,
            contract_version=CLAIM_EXTRACTION_CONTRACT_VERSION,
            extractor_version=CLAIM_EXTRACTOR_VERSION,
            input_hash=input_hash,
        )
        run_dir = self.output_root / _slug(lecture_id) / run.run_pk
        artifact_path = run_dir / "atomic_claims.json"
        if reused:
            if run.status == "COMPLETED":
                return self._load_reused_report(
                    run=run, lecture_id=lecture_id, artifact_path=artifact_path
                )
            if self.repository.list_atomic_claims(run.run_pk):
                raise ClaimExtractionError(
                    "Matching PREPARED extraction run already has partial claims; automatic resume is not safe yet"
                )

        locator = CanonicalEvidenceLocator(document)
        segment_results: list[SegmentExtractionResult] = []
        contexts_by_segment: dict[str, list[ResourceContextCandidate]] = {}
        for segment in document.segments:
            contexts = self._resource_context_for_segment(
                lecture_pk=lecture.lecture_pk,
                segment_text=segment.text,
            )
            contexts_by_segment[segment.segment_id] = contexts
            result = self.backend.extract_segment(
                lecture_id=lecture_id,
                canonical_pk=canonical.golden_pk,
                canonical_text_sha256=document.text_sha256,
                segment_id=segment.segment_id,
                segment_language=segment.language,
                transcript_text=segment.text,
                speaker_role=speaker_role,
                speaker_label=speaker_label,
                pending_ambiguities=self._pending_ambiguity_payloads(segment),
                primary_resource_context=contexts,
            )
            segment_results.append(result)

        # Validate every LLM excerpt before mutating claim tables.
        accepted: list[tuple[Any, int, AtomicClaimCandidate, CanonicalEvidenceLocation, list[tuple[ResourceContextCandidate, str]], list[str]]] = []
        rejected: list[RejectedClaimCandidate] = []
        for segment, result in zip(document.segments, segment_results, strict=True):
            seen_segment_claims: set[tuple[str, int, int]] = set()
            for ordinal, candidate in enumerate(result.candidates, start=1):
                try:
                    location = self._validate_candidate_location(
                        locator=locator,
                        segment_id=segment.segment_id,
                        candidate=candidate,
                    )
                except CanonicalEvidenceLocationError as exc:
                    rejected.append(RejectedClaimCandidate(
                        segment_id=segment.segment_id,
                        ordinal=ordinal,
                        claim_text=candidate.claim_text,
                        evidence_excerpt=candidate.evidence_excerpt,
                        reason=f"UNLOCATABLE_TRANSCRIPT_EXCERPT:{exc}",
                    ))
                    continue
                key = (_claim_key(candidate.claim_text), location.start_char, location.end_char)
                if key in seen_segment_claims:
                    rejected.append(RejectedClaimCandidate(
                        segment_id=segment.segment_id,
                        ordinal=ordinal,
                        claim_text=candidate.claim_text,
                        evidence_excerpt=candidate.evidence_excerpt,
                        reason="DUPLICATE_WITHIN_SEGMENT",
                    ))
                    continue
                seen_segment_claims.add(key)
                resource_refs = self._validated_resource_refs(
                    candidate=candidate,
                    supplied_context=contexts_by_segment[segment.segment_id],
                )
                critical = self._critical_ambiguities(segment=segment, excerpt=location.excerpt)
                accepted.append((segment, ordinal, candidate, location, resource_refs, critical))

        stored: list[StoredClaimResult] = []
        latest_by_claim_key: dict[str, tuple[AtomicClaim, CanonicalEvidenceLocation]] = {}
        latest_by_evidence_key: dict[str, tuple[AtomicClaim, CanonicalEvidenceLocation]] = {}
        duplicate_count = 0
        for segment, ordinal, candidate, location, resource_refs, critical in accepted:
            status = "UNCERTAIN" if critical else "EXTRACTED"
            uncertainty_reason = (
                "Evidence excerpt contains unresolved/raw-preserving ambiguity: " + ",".join(critical)
                if critical else None
            )
            claim_id = f"{segment.segment_id}-{ordinal:03d}"
            claim = self.repository.create_atomic_claim(
                run_pk=run.run_pk,
                claim_id=claim_id,
                claim_category=candidate.claim_category,
                claim_text=candidate.claim_text,
                claim_status=status,
                source_language=candidate.source_language,
                concept_key=candidate.concept_key or None,
                speaker_role=(speaker_role or "UNKNOWN").strip().upper(),
                speaker_label=(speaker_label or "").strip() or None,
                uncertainty_reason=uncertainty_reason,
            )
            transcript_evidence = self.repository.add_claim_evidence_span(
                claim_pk=claim.claim_pk,
                evidence_role="CLAIM_SUPPORT",
                source_type="CANONICAL_TRANSCRIPT",
                canonical_pk=canonical.golden_pk,
                canonical_text_sha256=document.text_sha256,
                segment_id=location.segment_id,
                start_char=location.start_char,
                end_char=location.end_char,
                segment_start_char=location.segment_start_char,
                segment_end_char=location.segment_end_char,
                excerpt=location.excerpt,
                start_sec=location.start_sec,
                end_sec=location.end_sec,
                source_sha256=document.text_sha256,
                locator_json=location.locator_json(),
            )
            resource_evidence: list[ClaimEvidenceSpan] = []
            for context, excerpt in resource_refs:
                resource_evidence.append(self.repository.add_claim_evidence_span(
                    claim_pk=claim.claim_pk,
                    evidence_role="RESOURCE_CONTEXT",
                    source_type="PRIMARY_RESOURCE",
                    excerpt=excerpt,
                    source_sha256=context.source_sha256,
                    resource_pk=context.resource_pk,
                    version_pk=context.version_pk,
                    block_pk=context.block_pk,
                    locator_json=context.locator_json,
                ))
            for ambiguity_pk in critical:
                self.repository.add_claim_ambiguity_dependency(
                    claim_pk=claim.claim_pk,
                    ambiguity_pk=ambiguity_pk,
                    dependency_type="MEANING_CRITICAL",
                )

            overlap_duplicate_of: str | None = None
            normalized_claim = _claim_key(claim.claim_text)
            normalized_evidence = _claim_key(location.excerpt)
            # Exact repeated transcript evidence is the strongest deterministic overlap signal.
            # Exact normalized claim text is a secondary signal when the excerpt was expanded
            # differently to make occurrences unique. No semantic/fuzzy deduplication is done here.
            prior = (
                latest_by_evidence_key.get(normalized_evidence)
                or latest_by_claim_key.get(normalized_claim)
            )
            if prior is not None:
                prior_claim, prior_location = prior
                # Chunk envelopes overlap iff each starts before the other ends.
                if location.start_sec < prior_location.end_sec and prior_location.start_sec < location.end_sec:
                    self.repository.add_claim_relation(
                        run_pk=run.run_pk,
                        source_claim_pk=claim.claim_pk,
                        target_claim_pk=prior_claim.claim_pk,
                        relation_type="OVERLAP_DUPLICATE_OF",
                    )
                    overlap_duplicate_of = prior_claim.claim_pk
                    duplicate_count += 1
            latest_by_claim_key[normalized_claim] = (claim, location)
            latest_by_evidence_key[normalized_evidence] = (claim, location)

            stored.append(StoredClaimResult(
                claim=claim,
                transcript_evidence=transcript_evidence,
                resource_evidence=tuple(resource_evidence),
                ambiguity_dependencies=tuple(critical),
                overlap_duplicate_of=overlap_duplicate_of,
            ))

        input_tokens = self._sum_optional(item.input_tokens for item in segment_results)
        output_tokens = self._sum_optional(item.output_tokens for item in segment_results)
        estimated_cost = self._sum_float_optional(item.estimated_cost_usd for item in segment_results)
        model_output_hash = _json_hash([
            {
                "segment_id": item.segment_id,
                "candidates": [asdict(candidate) for candidate in item.candidates],
            }
            for item in segment_results
        ])
        model_run = self.repository.create_model_run(
            lecture_pk=lecture.lecture_pk,
            stage="STAGE8_ATOMIC_CLAIM_EXTRACTION",
            provider=self.config.provider,
            model=self.config.model,
            prompt_version=self.config.prompt_version,
            input_hash=input_hash,
            output_hash=model_output_hash,
            latency_ms=None,
            status="COMPLETED",
        )
        self.repository.create_cost_usage(
            lecture_pk=lecture.lecture_pk,
            model_run_pk=model_run.model_run_pk,
            provider=self.config.provider,
            model=self.config.model,
            audio_minutes=None,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost=float(estimated_cost or 0.0),
            pricing_version=self.config.pricing_version,
        )

        run_dir.mkdir(parents=True, exist_ok=True)
        artifact_payload = {
            "schema_version": CLAIM_ARTIFACT_SCHEMA,
            "artifact_kind": CLAIM_ARTIFACT_TYPE,
            "lecture_id": lecture_id,
            "lecture_pk": lecture.lecture_pk,
            "canonical_pk": canonical.golden_pk,
            "canonical_artifact_sha256": canonical.sha256,
            "canonical_text_sha256": document.text_sha256,
            "run_pk": run.run_pk,
            "contract_version": CLAIM_EXTRACTION_CONTRACT_VERSION,
            "extractor_version": CLAIM_EXTRACTOR_VERSION,
            "prompt_version": self.config.prompt_version,
            "prompt_sha256": CLAIM_PROMPT_SHA256,
            "output_schema_sha256": CLAIM_OUTPUT_SCHEMA_SHA256,
            "provider": self.config.provider,
            "model": self.config.model,
            "reasoning_effort": self.config.reasoning_effort,
            "input_hash": input_hash,
            "model_output_hash": model_output_hash,
            "model_run_pk": model_run.model_run_pk,
            "speaker_role": (speaker_role or "UNKNOWN").strip().upper(),
            "speaker_label": (speaker_label or "").strip() or None,
            "primary_bindings": primary_snapshot,
            "ambiguity_snapshot": ambiguity_snapshot,
            "summary": {
                "segment_count": len(document.segments),
                "claim_count": len(stored),
                "extracted_count": sum(item.claim.claim_status == "EXTRACTED" for item in stored),
                "uncertain_count": sum(item.claim.claim_status == "UNCERTAIN" for item in stored),
                "overlap_duplicate_count": duplicate_count,
                "rejected_count": len(rejected),
                "cache_hit_count": sum(item.cache_hit for item in segment_results),
                "provider_call_count": sum(not item.cache_hit for item in segment_results),
            },
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "estimated_cost_usd": estimated_cost,
                "pricing_version": self.config.pricing_version,
            },
            "segments": [
                {
                    "segment_id": result.segment_id,
                    "cache_hit": result.cache_hit,
                    "cache_key": result.cache_key,
                    "cache_path": str(result.cache_path),
                    "request_id": result.request_id,
                    "input_tokens": result.input_tokens,
                    "output_tokens": result.output_tokens,
                    "estimated_cost_usd": result.estimated_cost_usd,
                    "cached_source_estimated_cost_usd": result.cached_source_estimated_cost_usd,
                }
                for result in segment_results
            ],
            "claims": [
                {
                    "claim": asdict(item.claim),
                    "transcript_evidence": asdict(item.transcript_evidence),
                    "resource_evidence": [asdict(evidence) for evidence in item.resource_evidence],
                    "ambiguity_dependencies": list(item.ambiguity_dependencies),
                    "overlap_duplicate_of": item.overlap_duplicate_of,
                }
                for item in stored
            ],
            "rejected_candidates": [asdict(item) for item in rejected],
        }
        temp_path = artifact_path.with_suffix(".json.tmp")
        temp_path.write_text(
            json.dumps(artifact_payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temp_path.replace(artifact_path)
        artifact_sha = _sha256_file(artifact_path)
        self.repository.create_artifact(
            lecture_pk=lecture.lecture_pk,
            artifact_type=CLAIM_ARTIFACT_TYPE,
            file_path=artifact_path,
            schema_version=CLAIM_ARTIFACT_SCHEMA,
            sha256=artifact_sha,
            producer="LectureVault",
            producer_version=CLAIM_EXTRACTOR_VERSION,
        )
        run = self.repository.finalize_claim_extraction_run(
            run_pk=run.run_pk,
            model_run_pk=model_run.model_run_pk,
        )

        return ClaimExtractionReport(
            lecture_id=lecture_id,
            lecture_pk=lecture.lecture_pk,
            canonical_pk=canonical.golden_pk,
            run_pk=run.run_pk,
            model=self.config.model,
            prompt_version=self.config.prompt_version,
            contract_version=CLAIM_EXTRACTION_CONTRACT_VERSION,
            extractor_version=CLAIM_EXTRACTOR_VERSION,
            input_hash=input_hash,
            artifact_path=artifact_path,
            artifact_sha256=artifact_sha,
            claim_count=len(stored),
            extracted_count=sum(item.claim.claim_status == "EXTRACTED" for item in stored),
            uncertain_count=sum(item.claim.claim_status == "UNCERTAIN" for item in stored),
            overlap_duplicate_count=duplicate_count,
            rejected_count=len(rejected),
            cache_hit_count=sum(item.cache_hit for item in segment_results),
            provider_call_count=sum(not item.cache_hit for item in segment_results),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd=estimated_cost,
            reused=False,
        )
