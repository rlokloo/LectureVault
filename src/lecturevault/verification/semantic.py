from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
import hashlib
import json
import os
import re
import time
import unicodedata

from lecturevault.config import VerificationConfig
from lecturevault.db.models import (
    AtomicClaim,
    ClaimEvidenceSpan,
    NoteAIEnrichment,
    NoteConceptSection,
    NoteSummaryUnit,
    ResourceBlock,
)
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.knowledge.evidence import load_canonical_evidence_document
from lecturevault.verification.foundation import (
    VerificationFoundationError,
    VerificationFoundationMaterializer,
    build_verification_source_snapshot,
    summary_pair_target_pk,
)


SEMANTIC_VERIFICATION_CONTRACT_VERSION = "stage1022-context-aware-grounding-v3"
SEMANTIC_VERIFIER_VERSION = "stage1022-context-aware-concept-verifier-v3"
SEMANTIC_PROMPT_VERSION = "stage1022-context-aware-grounding-v3"
SEMANTIC_CACHE_SCHEMA = "stage1022-concept-verification-cache-v3"

VERDICTS = (
    "SUPPORTED",
    "PARTIALLY_SUPPORTED",
    "CONTRADICTED",
    "INSUFFICIENT_EVIDENCE",
)

RESOURCE_RELATIONS = (
    "DIRECT_AGREEMENT",
    "SILENT_OR_INCOMPLETE",
    "MATERIAL_QUALIFICATION_MISMATCH",
    "SCOPE_OR_TAXONOMY_DIFFERENCE",
    "DIRECT_CONFLICT",
)

RESOURCE_RELATION_TO_VERDICT = {
    "DIRECT_AGREEMENT": "SUPPORTED",
    "SILENT_OR_INCOMPLETE": "INSUFFICIENT_EVIDENCE",
    "MATERIAL_QUALIFICATION_MISMATCH": "PARTIALLY_SUPPORTED",
    "SCOPE_OR_TAXONOMY_DIFFERENCE": "INSUFFICIENT_EVIDENCE",
    "DIRECT_CONFLICT": "CONTRADICTED",
}


class SemanticVerificationError(RuntimeError):
    pass


@dataclass(frozen=True)
class ClaimVerificationInput:
    claim_pk: str
    claim_id: str
    claim_category: str
    claim_text: str
    source_language: str
    evidence: tuple[ClaimEvidenceSpan, ...]
    verification_context: tuple[dict[str, str], ...]
    speaker_role: str | None
    speaker_label: str | None

    def prompt_payload(self) -> dict[str, Any]:
        metadata: dict[str, str] = {}
        if self.speaker_role and self.speaker_role != "UNKNOWN":
            metadata["speaker_role"] = self.speaker_role
        if self.speaker_label:
            metadata["speaker_label"] = self.speaker_label
        return {
            "claim_id": self.claim_id,
            "claim_category": self.claim_category,
            "source_language": self.source_language,
            "claim_text": self.claim_text,
            "canonical_evidence": [
                {
                    "segment_id": item.segment_id,
                    "excerpt": item.excerpt,
                }
                for item in self.evidence
            ],
            "verification_context": list(self.verification_context),
            "lecture_metadata_evidence": metadata,
        }


@dataclass(frozen=True)
class SummaryPairVerificationInput:
    pair_id: str
    en_unit_pk: str
    ko_unit_pk: str
    unit_type: str
    en_text: str
    ko_text: str
    supporting_claim_pks: tuple[str, ...]
    supporting_claim_ids: tuple[str, ...]

    def prompt_payload(self) -> dict[str, Any]:
        return {
            "pair_id": self.pair_id,
            "unit_type": self.unit_type,
            "en_text": self.en_text,
            "ko_text": self.ko_text,
            "supporting_claim_ids": list(self.supporting_claim_ids),
        }


@dataclass(frozen=True)
class AIEnrichmentVerificationInput:
    alias: str
    enrichment_pk: str
    text: str

    def prompt_payload(self) -> dict[str, Any]:
        return {"enrichment_id": self.alias, "language": "ko", "text": self.text}


@dataclass(frozen=True)
class PrimaryResourceBlockInput:
    alias: str
    resource_pk: str
    version_pk: str
    block_pk: str
    source_sha256: str
    resource_type: str
    resource_name: str
    block_type: str
    locator_json: str
    excerpt: str
    score: int

    def prompt_payload(self) -> dict[str, Any]:
        return {
            "resource_block_id": self.alias,
            "resource_type": self.resource_type,
            "resource_name": self.resource_name,
            "block_type": self.block_type,
            "locator_json": self.locator_json,
            "excerpt": self.excerpt,
        }


@dataclass(frozen=True)
class ConceptVerificationInput:
    section_pk: str
    concept_pk: str
    concept_id: str
    concept_class: str
    display_name_en: str
    display_name_ko: str
    sort_order: int
    claims: tuple[ClaimVerificationInput, ...]
    summary_pairs: tuple[SummaryPairVerificationInput, ...]
    ai_enrichments: tuple[AIEnrichmentVerificationInput, ...]
    resource_blocks: tuple[PrimaryResourceBlockInput, ...]
    snapshot_sha256: str

    def prompt_payload(self) -> dict[str, Any]:
        return {
            "concept_id": self.concept_id,
            "concept_class": self.concept_class,
            "display_name_en": self.display_name_en,
            "display_name_ko": self.display_name_ko,
            "claims": [item.prompt_payload() for item in self.claims],
            "summary_pairs": [item.prompt_payload() for item in self.summary_pairs],
            "ai_enrichments": [item.prompt_payload() for item in self.ai_enrichments],
            "primary_resource_blocks": [item.prompt_payload() for item in self.resource_blocks],
        }


@dataclass(frozen=True)
class VerificationDecision:
    target_id: str
    verdict: str
    rationale: str


@dataclass(frozen=True)
class ResourceConsistencyDecision:
    relation_type: str
    rationale: str
    resource_block_ids: tuple[str, ...]

    @property
    def verdict(self) -> str:
        try:
            return RESOURCE_RELATION_TO_VERDICT[self.relation_type]
        except KeyError as exc:
            raise SemanticVerificationError(
                f"Unsupported resource relation_type: {self.relation_type}"
            ) from exc


@dataclass(frozen=True)
class ConceptVerificationCandidate:
    claim_verifications: tuple[VerificationDecision, ...]
    summary_verifications: tuple[VerificationDecision, ...]
    translation_verifications: tuple[VerificationDecision, ...]
    ai_enrichment_verifications: tuple[VerificationDecision, ...]
    resource_consistency: ResourceConsistencyDecision | None


@dataclass(frozen=True)
class ConceptVerificationBackendResult:
    candidate: ConceptVerificationCandidate
    model: str
    prompt_version: str
    cache_key: str
    cache_path: Path
    cache_hit: bool
    request_ids: tuple[str, ...]
    provider_call_count: int
    repair_call_count: int
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    cached_source_provider_call_count: int | None = None
    cached_source_repair_call_count: int | None = None
    cached_source_input_tokens: int | None = None
    cached_source_output_tokens: int | None = None
    cached_source_estimated_cost_usd: float | None = None


@dataclass(frozen=True)
class SemanticVerificationReport:
    lecture_id: str
    note_run_pk: str
    verification_run_pk: str
    contract_version: str
    verifier_version: str
    model: str
    prompt_version: str
    input_hash: str
    concept_count: int
    claim_verification_count: int
    summary_verification_count: int
    translation_verification_count: int
    resource_consistency_count: int
    ai_enrichment_verification_count: int
    supported_count: int
    partially_supported_count: int
    contradicted_count: int
    insufficient_evidence_count: int
    held_section_count: int
    omitted_ai_enrichment_count: int
    note_gate_status: str
    cache_hit_count: int
    provider_call_count: int
    repair_call_count: int
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    reused: bool
    report_path: Path
    report_sha256: str
    preview_path: Path
    preview_sha256: str
    gate_path: Path
    gate_sha256: str
    source_provider_call_count: int | None = None
    source_repair_call_count: int | None = None
    source_input_tokens: int | None = None
    source_output_tokens: int | None = None
    source_estimated_cost_usd: float | None = None


class ConceptVerificationBackend(Protocol):
    def verify(
        self,
        *,
        lecture_id: str,
        concept: ConceptVerificationInput,
    ) -> ConceptVerificationBackendResult:
        ...


def _json_hash(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z._-]+", "_", value).strip("._")
    return cleaned[:100] or "item"


def _tokens(text: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return set(re.findall(r"[a-z0-9_]+|[가-힣]+", normalized))


def _short_rationale(value: Any, *, limit: int) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        raise SemanticVerificationError("Every verification decision requires a rationale")
    if len(text) > limit:
        raise SemanticVerificationError(f"Verification rationale exceeds {limit} characters")
    return text


def _verdict(value: Any) -> str:
    verdict = str(value or "").strip().upper()
    if verdict not in VERDICTS:
        raise SemanticVerificationError(f"Unsupported verification verdict: {value}")
    return verdict


_DECISION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "target_id": {"type": "string"},
        "verdict": {"type": "string", "enum": list(VERDICTS)},
        "rationale": {"type": "string"},
    },
    "required": ["target_id", "verdict", "rationale"],
}

_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "claim_verifications": {"type": "array", "items": _DECISION_SCHEMA},
        "summary_verifications": {"type": "array", "items": _DECISION_SCHEMA},
        "translation_verifications": {"type": "array", "items": _DECISION_SCHEMA},
        "ai_enrichment_verifications": {"type": "array", "items": _DECISION_SCHEMA},
        "resource_consistency": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "relation_type": {"type": "string", "enum": list(RESOURCE_RELATIONS)},
                    "rationale": {"type": "string"},
                    "resource_block_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["relation_type", "rationale", "resource_block_ids"],
            },
        },
    },
    "required": [
        "claim_verifications",
        "summary_verifications",
        "translation_verifications",
        "ai_enrichment_verifications",
        "resource_consistency",
    ],
}


_PROMPT = """You are LectureVault's INDEPENDENT semantic verifier for ONE concept section from a university lecture.

INDEPENDENCE
1. You are NOT the Stage 9 generator. You are not given its prompt or reasoning. Judge only the candidate text and the evidence supplied here.
2. Do not defend, explain, or imitate how the draft may have been generated. Re-evaluate from the evidence.
3. Never rewrite or silently correct the lecture, claim, summary, translation, or AI enrichment. Return verdicts only.

DIMENSION A — CLAIM_GROUNDING
4. For every atomic claim, judge its semantic content primarily against canonical_evidence. canonical_evidence is the immutable exact provenance span.
5. verification_context is neighboring Canonical transcript text supplied only to resolve local pronouns/coreference such as it, this, that model, these values, or an immediately preceding subject. It is NOT a replacement evidence span and must not be used to introduce unrelated facts from elsewhere in the lecture.
6. lecture_metadata_evidence is an independent metadata channel. It may support speaker attribution such as TA/professor when explicitly supplied. Do not pretend that this attribution came from canonical_evidence.
7. SUPPORTED means the claim is entailed by canonical_evidence plus only the minimum local coreference and explicit lecture metadata needed to interpret it. This does NOT mean the lecturer is academically correct.
8. If the lecturer says something inaccurate but the claim faithfully represents that utterance, CLAIM_GROUNDING can still be SUPPORTED.
9. Be strict about added actor/context that is supported by neither exact evidence, local coreference context, nor explicit metadata. For example, do not infer a shared-drive issue merely from a generic remaining issue.
10. Context may resolve what a pronoun refers to, but may not supply a separate proposition that the exact evidence never asserts.

DIMENSION B — SUMMARY_GROUNDING
11. For every bilingual summary pair, verify the ENGLISH summary against ONLY its listed supporting atomic claims.
12. SUPPORTED includes faithful paraphrases and conservative logical entailments that add no new actor, object, condition, quantity, modality, technical identity, causal claim, or scope. Do not downgrade a summary merely because it makes a direct semantic or mathematical implication explicit.
13. Example of acceptable entailment: if a supporting claim says squaring errors penalizes larger deviations increasingly, "larger misses receive a larger squared-error penalty" is still supported.
14. Example of unsupported specificity: if a supporting claim only says "the model has two coefficients", calling it "the linear model" is not fully supported unless the supporting claims identify that model as linear.
15. Reject strengthening, invented facts, hidden corrections, or content not entailed by the listed supporting claims.
16. summary_verifications target_id is the supplied pair_id.

DIMENSION C — TRANSLATION_ALIGNMENT
17. Verify the KOREAN summary against the English summary AND the original supporting claims.
18. When any supporting claim has source_language=ko or mixed, compare the Korean summary directly against that original Korean/mixed claim. Do not treat the English summary as the sole source.
19. Preserve modality, negation, uncertainty, quantities, technical terms, and speaker meaning.
20. translation_verifications target_id is the supplied pair_id.

DIMENSION D — RESOURCE_CONSISTENCY
21. PRIMARY resource blocks are contextual course materials, NOT proof that the lecturer said something.
22. If PRIMARY_RESOURCE_BLOCKS are supplied, compare the lecture-derived concept content against them for meaningful agreement, silence/incompleteness, scope/taxonomy difference, qualification mismatch, or direct conflict.
23. Return exactly one resource_consistency item when one or more resource blocks are supplied; return an empty array when none are supplied.
24. Use resource_block_ids only from the supplied PRIMARY_RESOURCE_BLOCKS.
25. Choose exactly one relation_type:
    - DIRECT_AGREEMENT: the selected PRIMARY blocks directly support the material lecture-derived propositions they address, with no material mismatch. This maps deterministically to SUPPORTED.
    - SILENT_OR_INCOMPLETE: the PRIMARY blocks omit the relevant detail, cover only a subset/general context, or do not directly establish the lecture-specific proposition, while not disagreeing with it. This maps deterministically to INSUFFICIENT_EVIDENCE and is informational, not a publication blocker.
    - SCOPE_OR_TAXONOMY_DIFFERENCE: both sides can reasonably be true because they use different scope, decomposition convention, taxonomy, granularity, or level of abstraction. This is NOT a contradiction and maps deterministically to INSUFFICIENT_EVIDENCE.
    - MATERIAL_QUALIFICATION_MISMATCH: the PRIMARY blocks address the SAME proposition under the SAME material scope but differ in frequency, condition, exception, modality, or another qualification that changes meaning. This maps deterministically to PARTIALLY_SUPPORTED and is blocking.
    - DIRECT_CONFLICT: under the SAME target, scope, and conditions, the PRIMARY blocks assert a proposition that cannot be true together with the lecture-derived proposition. This maps deterministically to CONTRADICTED and is blocking.
26. Resource silence is NOT partial support. If a slide/notebook confirms only the broad topic but does not mention a lecture-specific detail, choose SILENT_OR_INCOMPLETE.
27. A broader taxonomy is NOT a direct conflict with a narrower instructional decomposition unless both sides explicitly claim exclusivity under the same scope. Example: one source listing trend/seasonality/residual and another also discussing cycle or level may be SCOPE_OR_TAXONOMY_DIFFERENCE rather than DIRECT_CONFLICT.
28. Do not use MATERIAL_QUALIFICATION_MISMATCH merely because the resource is less detailed. Use it only when both sides address the same proposition and the difference changes meaning.
29. Do not rewrite the lecture to match a resource.

DIMENSION E — AI_ENRICHMENT_VERIFICATION
30. AI enrichments are explicitly non-lecture general-knowledge additions. Check each independently for factual/technical soundness using your independent model knowledge.
31. This is an INDEPENDENT_MODEL_CHECK, not authoritative external-source verification.
32. ai_enrichment_verifications target_id is the supplied enrichment_id.

GENERAL VERDICTS FOR CLAIM/SUMMARY/TRANSLATION/AI
SUPPORTED = adequately supported/aligned for the dimension.
PARTIALLY_SUPPORTED = contains a meaningful supported core but also a genuinely unsupported or misaligned semantic part.
CONTRADICTED = materially conflicts with the evidence or paired text.
INSUFFICIENT_EVIDENCE = the supplied evidence is not enough to determine the dimension safely.

OUTPUT DISCIPLINE
33. Return every supplied claim_id exactly once in claim_verifications.
34. Return every supplied pair_id exactly once in summary_verifications and exactly once in translation_verifications.
35. Return every supplied enrichment_id exactly once in ai_enrichment_verifications.
36. For resource_consistency return relation_type, not a verdict; LectureVault derives the resource verdict deterministically.
37. Keep rationales short, concrete, and evidence-focused. Do not expose chain-of-thought.
38. Do not output timestamps, database primary keys, or resource identifiers other than the provided target/resource aliases.

Return only the structured response.
"""

PROMPT_SHA256 = hashlib.sha256(_PROMPT.encode("utf-8")).hexdigest()
OUTPUT_SCHEMA_SHA256 = _json_hash(_OUTPUT_SCHEMA)


def _candidate_payload(candidate: ConceptVerificationCandidate) -> dict[str, Any]:
    def decisions(items: tuple[VerificationDecision, ...]) -> list[dict[str, str]]:
        return [
            {"target_id": item.target_id, "verdict": item.verdict, "rationale": item.rationale}
            for item in items
        ]

    resources: list[dict[str, Any]] = []
    if candidate.resource_consistency is not None:
        resources.append(
            {
                "relation_type": candidate.resource_consistency.relation_type,
                "rationale": candidate.resource_consistency.rationale,
                "resource_block_ids": list(candidate.resource_consistency.resource_block_ids),
            }
        )
    return {
        "claim_verifications": decisions(candidate.claim_verifications),
        "summary_verifications": decisions(candidate.summary_verifications),
        "translation_verifications": decisions(candidate.translation_verifications),
        "ai_enrichment_verifications": decisions(candidate.ai_enrichment_verifications),
        "resource_consistency": resources,
    }


def _validate_decisions(
    raw: Any,
    *,
    expected_ids: tuple[str, ...],
    label: str,
    rationale_limit: int,
) -> tuple[VerificationDecision, ...]:
    if not isinstance(raw, list):
        raise SemanticVerificationError(f"{label} must be an array")
    expected = set(expected_ids)
    found: dict[str, VerificationDecision] = {}
    for idx, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise SemanticVerificationError(f"{label}[{idx}] must be an object")
        target_id = str(item.get("target_id", "")).strip()
        if target_id not in expected:
            raise SemanticVerificationError(f"{label}[{idx}] references unknown target_id={target_id}")
        if target_id in found:
            raise SemanticVerificationError(f"{label} duplicates target_id={target_id}")
        found[target_id] = VerificationDecision(
            target_id=target_id,
            verdict=_verdict(item.get("verdict")),
            rationale=_short_rationale(item.get("rationale"), limit=rationale_limit),
        )
    if set(found) != expected:
        missing = sorted(expected - set(found))
        raise SemanticVerificationError(f"{label} coverage incomplete; missing={missing}")
    return tuple(found[target_id] for target_id in expected_ids)


def validate_concept_verification_payload(
    payload: dict[str, Any],
    *,
    concept: ConceptVerificationInput,
    max_rationale_chars: int,
) -> ConceptVerificationCandidate:
    if not isinstance(payload, dict):
        raise SemanticVerificationError("Verification response must be an object")
    claim_ids = tuple(item.claim_id for item in concept.claims)
    pair_ids = tuple(item.pair_id for item in concept.summary_pairs)
    enrichment_ids = tuple(item.alias for item in concept.ai_enrichments)

    claim_results = _validate_decisions(
        payload.get("claim_verifications"),
        expected_ids=claim_ids,
        label="claim_verifications",
        rationale_limit=max_rationale_chars,
    )
    summary_results = _validate_decisions(
        payload.get("summary_verifications"),
        expected_ids=pair_ids,
        label="summary_verifications",
        rationale_limit=max_rationale_chars,
    )
    translation_results = _validate_decisions(
        payload.get("translation_verifications"),
        expected_ids=pair_ids,
        label="translation_verifications",
        rationale_limit=max_rationale_chars,
    )
    ai_results = _validate_decisions(
        payload.get("ai_enrichment_verifications"),
        expected_ids=enrichment_ids,
        label="ai_enrichment_verifications",
        rationale_limit=max_rationale_chars,
    )

    raw_resource = payload.get("resource_consistency")
    if not isinstance(raw_resource, list):
        raise SemanticVerificationError("resource_consistency must be an array")
    resource_decision: ResourceConsistencyDecision | None = None
    if concept.resource_blocks:
        if len(raw_resource) != 1 or not isinstance(raw_resource[0], dict):
            raise SemanticVerificationError(
                "Exactly one resource_consistency result is required when PRIMARY blocks are supplied"
            )
        item = raw_resource[0]
        aliases = {row.alias for row in concept.resource_blocks}
        raw_ids = item.get("resource_block_ids")
        if not isinstance(raw_ids, list) or not raw_ids:
            raise SemanticVerificationError("resource_consistency requires resource_block_ids")
        selected: list[str] = []
        for value in raw_ids:
            alias = str(value).strip()
            if alias not in aliases:
                raise SemanticVerificationError(f"Unknown resource_block_id={alias}")
            if alias not in selected:
                selected.append(alias)
        relation_type = str(item.get("relation_type", "")).strip().upper()
        if relation_type not in RESOURCE_RELATIONS:
            raise SemanticVerificationError(
                f"Unsupported resource relation_type: {item.get('relation_type')}"
            )
        resource_decision = ResourceConsistencyDecision(
            relation_type=relation_type,
            rationale=_short_rationale(item.get("rationale"), limit=max_rationale_chars),
            resource_block_ids=tuple(selected),
        )
    elif raw_resource:
        raise SemanticVerificationError(
            "resource_consistency must be empty when no PRIMARY resource blocks are supplied"
        )

    return ConceptVerificationCandidate(
        claim_verifications=claim_results,
        summary_verifications=summary_results,
        translation_verifications=translation_results,
        ai_enrichment_verifications=ai_results,
        resource_consistency=resource_decision,
    )


class OpenAIConceptVerifier:
    provider = "openai"

    def __init__(self, *, config: VerificationConfig, cache_dir: Path, client=None):
        self.config = config
        self.cache_dir = Path(cache_dir)
        self._client = client

    def _client_or_create(self):
        if self._client is not None:
            return self._client
        api_key = os.getenv(self.config.api_key_env)
        if not api_key:
            raise SemanticVerificationError(
                f"Missing {self.config.api_key_env}. Put the key in .env or export it in the shell."
            )
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover
            raise SemanticVerificationError("OpenAI Python package is not installed") from exc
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

    @staticmethod
    def _response_text(response) -> str:
        text = getattr(response, "output_text", None)
        if isinstance(text, str) and text.strip():
            return text
        if isinstance(response, dict):
            value = response.get("output_text")
            if isinstance(value, str) and value.strip():
                return value
        raise SemanticVerificationError("OpenAI verification response contained no output_text")

    def _estimate_cost(self, input_tokens: int | None, output_tokens: int | None) -> float | None:
        if input_tokens is None and output_tokens is None:
            return None
        return (
            float(input_tokens or 0) / 1_000_000.0 * self.config.input_price_per_million_usd
            + float(output_tokens or 0) / 1_000_000.0 * self.config.output_price_per_million_usd
        )

    def _cache_path(self, *, lecture_id: str, concept_id: str, key: str) -> Path:
        return self.cache_dir / f"{_slug(lecture_id)}_{_slug(concept_id)}_{key[:20]}.json"

    def _invoke(self, *, input_payload: dict[str, Any], repair_context: dict[str, Any] | None = None):
        content = "INPUT_JSON:\n" + json.dumps(input_payload, ensure_ascii=False, separators=(",", ":"))
        if repair_context is not None:
            content += (
                "\n\nREPAIR_REQUIRED:\nThe previous structured response failed deterministic validation. "
                "Return a complete corrected response, not a patch.\n"
                + json.dumps(repair_context, ensure_ascii=False, separators=(",", ":"))
            )
        client = self._client_or_create()
        started = time.monotonic()
        try:
            response = client.responses.create(
                model=self.config.model,
                store=False,
                reasoning={"effort": self.config.reasoning_effort},
                input=[
                    {"role": "system", "content": _PROMPT},
                    {"role": "user", "content": content},
                ],
                text={
                    "format": {
                        "type": "json_schema",
                        "name": "lecturevault_stage102_concept_verification",
                        "strict": True,
                        "schema": _OUTPUT_SCHEMA,
                    }
                },
            )
        except Exception as exc:
            raise SemanticVerificationError(f"OpenAI semantic verification request failed: {exc}") from exc
        latency_ms = int((time.monotonic() - started) * 1000)
        try:
            payload = json.loads(self._response_text(response))
        except Exception as exc:
            raise SemanticVerificationError("OpenAI semantic verification output was not valid JSON") from exc
        in_tokens, out_tokens = self._usage(response)
        request_id = getattr(response, "id", None) or getattr(response, "_request_id", None)
        return payload, (str(request_id) if request_id else None), in_tokens, out_tokens, latency_ms

    def verify(
        self,
        *,
        lecture_id: str,
        concept: ConceptVerificationInput,
    ) -> ConceptVerificationBackendResult:
        request_payload = {
            "contract_version": SEMANTIC_VERIFICATION_CONTRACT_VERSION,
            "verifier_version": SEMANTIC_VERIFIER_VERSION,
            "prompt_version": self.config.prompt_version,
            "concept_snapshot_sha256": concept.snapshot_sha256,
            "concept": concept.prompt_payload(),
        }
        key_material = {
            "model": self.config.model,
            "reasoning_effort": self.config.reasoning_effort,
            "prompt_sha256": PROMPT_SHA256,
            "output_schema_sha256": OUTPUT_SCHEMA_SHA256,
            "request": request_payload,
        }
        cache_key = _json_hash(key_material)
        cache_path = self._cache_path(
            lecture_id=lecture_id, concept_id=concept.concept_id, key=cache_key
        )
        if self.config.cache_enabled and cache_path.is_file():
            try:
                body = json.loads(cache_path.read_text(encoding="utf-8"))
                if body.get("cache_key") == cache_key:
                    candidate = validate_concept_verification_payload(
                        body.get("response", {}),
                        concept=concept,
                        max_rationale_chars=self.config.max_rationale_chars,
                    )
                    usage = body.get("usage") or {}
                    return ConceptVerificationBackendResult(
                        candidate=candidate,
                        model=str(body.get("model", self.config.model)),
                        prompt_version=str(body.get("prompt_version", self.config.prompt_version)),
                        cache_key=cache_key,
                        cache_path=cache_path,
                        cache_hit=True,
                        request_ids=tuple(body.get("request_ids") or ()),
                        provider_call_count=0,
                        repair_call_count=0,
                        input_tokens=0,
                        output_tokens=0,
                        estimated_cost_usd=0.0,
                        cached_source_provider_call_count=int(body.get("provider_call_count", 1)),
                        cached_source_repair_call_count=int(body.get("repair_call_count", 0)),
                        cached_source_input_tokens=usage.get("input_tokens"),
                        cached_source_output_tokens=usage.get("output_tokens"),
                        cached_source_estimated_cost_usd=body.get("estimated_cost_usd"),
                    )
            except (OSError, ValueError, json.JSONDecodeError, SemanticVerificationError):
                pass

        payload, request_id, in1, out1, _ = self._invoke(input_payload=request_payload)
        provider_calls = 1
        repair_calls = 0
        request_ids = [request_id] if request_id else []
        total_in = int(in1 or 0)
        total_out = int(out1 or 0)
        try:
            candidate = validate_concept_verification_payload(
                payload,
                concept=concept,
                max_rationale_chars=self.config.max_rationale_chars,
            )
        except SemanticVerificationError as exc:
            if self.config.repair_attempts <= 0:
                raise
            repair_calls = 1
            repair_payload, repair_request_id, in2, out2, _ = self._invoke(
                input_payload=request_payload,
                repair_context={
                    "validation_error": str(exc),
                    "previous_response": payload,
                },
            )
            provider_calls += 1
            if repair_request_id:
                request_ids.append(repair_request_id)
            total_in += int(in2 or 0)
            total_out += int(out2 or 0)
            candidate = validate_concept_verification_payload(
                repair_payload,
                concept=concept,
                max_rationale_chars=self.config.max_rationale_chars,
            )
            payload = repair_payload

        estimated_cost = self._estimate_cost(total_in, total_out)
        if self.config.cache_enabled:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            body = {
                "schema_version": SEMANTIC_CACHE_SCHEMA,
                "cache_key": cache_key,
                "model": self.config.model,
                "prompt_version": self.config.prompt_version,
                "prompt_sha256": PROMPT_SHA256,
                "output_schema_sha256": OUTPUT_SCHEMA_SHA256,
                "concept_snapshot_sha256": concept.snapshot_sha256,
                "request_ids": request_ids,
                "provider_call_count": provider_calls,
                "repair_call_count": repair_calls,
                "usage": {"input_tokens": total_in, "output_tokens": total_out},
                "estimated_cost_usd": estimated_cost,
                "response": _candidate_payload(candidate),
            }
            temp = cache_path.with_suffix(cache_path.suffix + ".tmp")
            temp.write_bytes((json.dumps(body, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            temp.replace(cache_path)

        return ConceptVerificationBackendResult(
            candidate=candidate,
            model=self.config.model,
            prompt_version=self.config.prompt_version,
            cache_key=cache_key,
            cache_path=cache_path,
            cache_hit=False,
            request_ids=tuple(request_ids),
            provider_call_count=provider_calls,
            repair_call_count=repair_calls,
            input_tokens=total_in,
            output_tokens=total_out,
            estimated_cost_usd=estimated_cost,
        )


def _resource_candidates(
    repository: LectureVaultRepository,
    *,
    lecture_pk: str,
    query_parts: list[str],
    max_blocks: int,
    excerpt_chars: int,
) -> tuple[PrimaryResourceBlockInput, ...]:
    if max_blocks <= 0:
        return ()
    concept_tokens = _tokens(query_parts[0] if query_parts else "")
    claim_tokens = _tokens(" ".join(query_parts[1:]))
    query_tokens = concept_tokens | claim_tokens
    if not query_tokens:
        return ()

    ranked: list[tuple[int, str, str, Any, Any, Any]] = []
    for binding in repository.list_lecture_resource_bindings(lecture_pk):
        if binding.role.upper() != "PRIMARY":
            continue
        resource = repository.get_resource(binding.resource_pk)
        version = repository.get_resource_version(binding.version_pk)
        if resource is None or version is None or version.resource_pk != binding.resource_pk:
            raise SemanticVerificationError(
                f"PRIMARY binding provenance is incomplete or inconsistent: {binding.binding_pk}"
            )
        for block in repository.list_resource_blocks(version_pk=binding.version_pk):
            block_tokens = _tokens(block.text)
            overlap_all = len(query_tokens & block_tokens)
            if overlap_all <= 0:
                continue
            concept_overlap = len(concept_tokens & block_tokens)
            score = overlap_all + 2 * concept_overlap
            name = resource.file_name or resource.file_path_or_url
            ranked.append((score, name.casefold(), block.block_pk, resource, version, block))

    ranked.sort(key=lambda item: (-item[0], item[1], item[2]))
    selected = ranked[:max_blocks]
    result: list[PrimaryResourceBlockInput] = []
    for idx, (score, _, _, resource, version, block) in enumerate(selected, start=1):
        result.append(
            PrimaryResourceBlockInput(
                alias=f"R{idx:03d}",
                resource_pk=resource.resource_pk,
                version_pk=version.version_pk,
                block_pk=block.block_pk,
                source_sha256=version.sha256,
                resource_type=resource.resource_type,
                resource_name=resource.file_name or resource.file_path_or_url,
                block_type=block.block_type,
                locator_json=block.locator_json,
                excerpt=block.text[:excerpt_chars],
                score=score,
            )
        )
    return tuple(result)


def build_concept_verification_inputs(
    repository: LectureVaultRepository,
    *,
    note_run_pk: str,
    primary_context_blocks: int,
    primary_context_excerpt_chars: int,
    claim_context_chars: int = 320,
) -> tuple[ConceptVerificationInput, ...]:
    note_run = repository.get_note_generation_run(note_run_pk)
    if note_run is None or note_run.status != "COMPLETED":
        raise SemanticVerificationError("Stage 10.2 requires a COMPLETED Stage 9 note run")
    sections = tuple(repository.list_note_concept_sections(note_run_pk))
    units = tuple(repository.list_note_summary_units(note_run_pk))
    links = tuple(repository.list_note_summary_unit_claims(note_run_pk))
    enrichments = tuple(repository.list_note_ai_enrichments(note_run_pk))
    memberships = tuple(repository.list_concept_group_memberships(note_run.grouping_run_pk))
    claims = {item.claim_pk: item for item in repository.list_atomic_claims(note_run.claim_run_pk)}
    canonical_version = repository.get_golden_transcript_version(note_run.canonical_pk)
    if canonical_version is None:
        raise SemanticVerificationError(f"Canonical transcript not found: {note_run.canonical_pk}")
    canonical_document = load_canonical_evidence_document(canonical_version)
    context_chars = max(0, int(claim_context_chars))

    members_by_concept: dict[str, list[Any]] = {}
    for item in memberships:
        members_by_concept.setdefault(item.concept_pk, []).append(item)
    units_by_section: dict[str, list[NoteSummaryUnit]] = {}
    for item in units:
        units_by_section.setdefault(item.section_pk, []).append(item)
    support_by_unit: dict[str, list[str]] = {}
    for link in links:
        support_by_unit.setdefault(link.summary_unit_pk, []).append(link.claim_pk)
    enrich_by_section: dict[str, list[NoteAIEnrichment]] = {}
    for item in enrichments:
        enrich_by_section.setdefault(item.section_pk, []).append(item)

    result: list[ConceptVerificationInput] = []
    for section in sorted(sections, key=lambda item: item.section_order):
        members = sorted(members_by_concept.get(section.concept_pk, []), key=lambda item: item.member_order)
        if not members:
            raise SemanticVerificationError(f"Concept section has no Stage 8 members: {section.concept_id}")
        claim_inputs: list[ClaimVerificationInput] = []
        claim_id_by_pk: dict[str, str] = {}
        for membership in members:
            claim = claims.get(membership.claim_pk)
            if claim is None:
                raise SemanticVerificationError("Concept membership references missing atomic claim")
            canonical_evidence = tuple(
                item
                for item in repository.list_claim_evidence_spans(claim.claim_pk)
                if item.source_type == "CANONICAL_TRANSCRIPT" and item.evidence_role == "CLAIM_SUPPORT"
            )
            if not canonical_evidence:
                raise SemanticVerificationError(f"Atomic claim lacks Canonical CLAIM_SUPPORT: {claim.claim_id}")
            verification_context: list[dict[str, str]] = []
            for evidence in canonical_evidence:
                if evidence.segment_id is None or evidence.start_char is None or evidence.end_char is None:
                    raise SemanticVerificationError(
                        f"Canonical CLAIM_SUPPORT lacks coordinates: {claim.claim_id}"
                    )
                segment = canonical_document.segment(evidence.segment_id)
                before_start = max(segment.start_char, int(evidence.start_char) - context_chars)
                after_end = min(segment.end_char, int(evidence.end_char) + context_chars)
                before = canonical_document.text[before_start:int(evidence.start_char)]
                after = canonical_document.text[int(evidence.end_char):after_end]
                verification_context.append(
                    {
                        "segment_id": evidence.segment_id,
                        "before": before,
                        "after": after,
                    }
                )
            claim_id_by_pk[claim.claim_pk] = claim.claim_id
            claim_inputs.append(
                ClaimVerificationInput(
                    claim_pk=claim.claim_pk,
                    claim_id=claim.claim_id,
                    claim_category=claim.claim_category,
                    claim_text=claim.claim_text,
                    source_language=(claim.source_language or "unknown").strip().lower() or "unknown",
                    evidence=canonical_evidence,
                    verification_context=tuple(verification_context),
                    speaker_role=(claim.speaker_role or "").strip().upper() or None,
                    speaker_label=(claim.speaker_label or "").strip() or None,
                )
            )

        pair_map: dict[str, dict[str, NoteSummaryUnit]] = {}
        for unit in units_by_section.get(section.section_pk, []):
            pair_map.setdefault(unit.pair_id, {})[unit.language] = unit
        summary_inputs: list[SummaryPairVerificationInput] = []
        for pair_id in sorted(pair_map, key=lambda value: min(u.position for u in pair_map[value].values())):
            pair = pair_map[pair_id]
            if set(pair) != {"EN", "KO"}:
                raise SemanticVerificationError(f"Bilingual pair is incomplete: {section.concept_id}/{pair_id}")
            en, ko = pair["EN"], pair["KO"]
            support_pks = tuple(sorted(set(support_by_unit.get(en.summary_unit_pk, ()))))
            ko_support = tuple(sorted(set(support_by_unit.get(ko.summary_unit_pk, ()))))
            if not support_pks or support_pks != ko_support:
                raise SemanticVerificationError(f"EN/KO pair has inconsistent supporting claims: {pair_id}")
            try:
                support_ids = tuple(claim_id_by_pk[pk] for pk in support_pks)
            except KeyError as exc:
                raise SemanticVerificationError("Summary pair references claim outside concept") from exc
            summary_inputs.append(
                SummaryPairVerificationInput(
                    pair_id=pair_id,
                    en_unit_pk=en.summary_unit_pk,
                    ko_unit_pk=ko.summary_unit_pk,
                    unit_type=en.unit_type,
                    en_text=en.text,
                    ko_text=ko.text,
                    supporting_claim_pks=support_pks,
                    supporting_claim_ids=support_ids,
                )
            )

        ai_inputs = tuple(
            AIEnrichmentVerificationInput(
                alias=f"A{idx:03d}",
                enrichment_pk=item.enrichment_pk,
                text=item.text,
            )
            for idx, item in enumerate(
                sorted(enrich_by_section.get(section.section_pk, []), key=lambda row: row.position),
                start=1,
            )
        )
        query_parts = [
            section.display_name_en,
            *(item.claim_text for item in claim_inputs),
            *(item.en_text for item in summary_inputs),
            *(item.ko_text for item in summary_inputs),
        ]
        resources = _resource_candidates(
            repository,
            lecture_pk=note_run.lecture_pk,
            query_parts=query_parts,
            max_blocks=primary_context_blocks,
            excerpt_chars=primary_context_excerpt_chars,
        )
        snapshot_payload = {
            "section_pk": section.section_pk,
            "concept_pk": section.concept_pk,
            "concept_id": section.concept_id,
            "concept_class": section.concept_class,
            "display_name_en": section.display_name_en,
            "display_name_ko": section.display_name_ko,
            "claims": [item.prompt_payload() for item in claim_inputs],
            "summary_pairs": [item.prompt_payload() for item in summary_inputs],
            "ai_enrichments": [item.prompt_payload() for item in ai_inputs],
            "resource_blocks": [
                {
                    **item.prompt_payload(),
                    "resource_pk": item.resource_pk,
                    "version_pk": item.version_pk,
                    "block_pk": item.block_pk,
                    "source_sha256": item.source_sha256,
                    "score": item.score,
                }
                for item in resources
            ],
        }
        result.append(
            ConceptVerificationInput(
                section_pk=section.section_pk,
                concept_pk=section.concept_pk,
                concept_id=section.concept_id,
                concept_class=section.concept_class,
                display_name_en=section.display_name_en,
                display_name_ko=section.display_name_ko,
                sort_order=section.section_order,
                claims=tuple(claim_inputs),
                summary_pairs=tuple(summary_inputs),
                ai_enrichments=ai_inputs,
                resource_blocks=resources,
                snapshot_sha256=_json_hash(snapshot_payload),
            )
        )
    return tuple(result)


class IndependentSemanticVerificationProcessor:
    def __init__(
        self,
        *,
        repository: LectureVaultRepository,
        config: VerificationConfig,
        backend: ConceptVerificationBackend,
        output_root: str | Path,
    ):
        self.repository = repository
        self.config = config
        self.backend = backend
        self.output_root = Path(output_root)

    @staticmethod
    def _sum_optional(values: list[int | None]) -> int | None:
        present = [value for value in values if value is not None]
        return sum(present) if present else None

    @staticmethod
    def _sum_float_optional(values: list[float | None]) -> float | None:
        present = [value for value in values if value is not None]
        return sum(present) if present else None

    def _completed_report(self, *, lecture_id: str, run) -> SemanticVerificationReport:
        materialized = VerificationFoundationMaterializer(
            repository=self.repository,
            output_root=self.output_root,
        ).materialize(run.verification_run_pk)
        source_provider = source_repair = source_in = source_out = None
        source_cost = None
        try:
            payload = json.loads(Path(materialized.report_path).read_text(encoding="utf-8"))
            meta = ((payload.get("run_metadata") or {}).get("semantic_verification") or {})
            source_provider = meta.get("provider_call_count")
            source_repair = meta.get("repair_call_count")
            source_in = meta.get("input_tokens")
            source_out = meta.get("output_tokens")
            source_cost = meta.get("estimated_cost_usd")
        except Exception:
            pass
        results = self.repository.list_verification_results(run.verification_run_pk)
        counts = {verdict: sum(item.verdict == verdict for item in results) for verdict in VERDICTS}
        return SemanticVerificationReport(
            lecture_id=lecture_id,
            note_run_pk=run.note_run_pk,
            verification_run_pk=run.verification_run_pk,
            contract_version=run.contract_version,
            verifier_version=run.verifier_version,
            model=run.model or self.config.model,
            prompt_version=run.prompt_version or self.config.prompt_version,
            input_hash=run.input_hash,
            concept_count=len(self.repository.list_note_concept_sections(run.note_run_pk)),
            claim_verification_count=sum(item.dimension == "CLAIM_GROUNDING" for item in results),
            summary_verification_count=sum(item.dimension == "SUMMARY_GROUNDING" for item in results),
            translation_verification_count=sum(item.dimension == "TRANSLATION_ALIGNMENT" for item in results),
            resource_consistency_count=sum(item.dimension == "RESOURCE_CONSISTENCY" for item in results),
            ai_enrichment_verification_count=sum(item.dimension == "AI_ENRICHMENT_VERIFICATION" for item in results),
            supported_count=counts["SUPPORTED"],
            partially_supported_count=counts["PARTIALLY_SUPPORTED"],
            contradicted_count=counts["CONTRADICTED"],
            insufficient_evidence_count=counts["INSUFFICIENT_EVIDENCE"],
            held_section_count=materialized.held_section_count,
            omitted_ai_enrichment_count=materialized.omitted_ai_enrichment_count,
            note_gate_status=materialized.note_gate_status,
            cache_hit_count=0,
            provider_call_count=0,
            repair_call_count=0,
            input_tokens=0,
            output_tokens=0,
            estimated_cost_usd=0.0,
            reused=True,
            report_path=materialized.report_path,
            report_sha256=materialized.report_sha256,
            preview_path=materialized.preview_path,
            preview_sha256=materialized.preview_sha256,
            gate_path=materialized.gate_path,
            gate_sha256=materialized.gate_sha256,
            source_provider_call_count=source_provider,
            source_repair_call_count=source_repair,
            source_input_tokens=source_in,
            source_output_tokens=source_out,
            source_estimated_cost_usd=source_cost,
        )

    def verify(self, *, lecture_id: str, note_run_pk: str) -> SemanticVerificationReport:
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise SemanticVerificationError(f"Lecture not found: {lecture_id}")
        source = build_verification_source_snapshot(self.repository, note_run_pk=note_run_pk)
        if source.lecture_pk != lecture.lecture_pk:
            raise SemanticVerificationError("Pinned note run belongs to a different lecture")
        concepts = build_concept_verification_inputs(
            self.repository,
            note_run_pk=note_run_pk,
            primary_context_blocks=self.config.primary_context_blocks,
            primary_context_excerpt_chars=self.config.primary_context_excerpt_chars,
            claim_context_chars=self.config.claim_context_chars,
        )
        input_hash = _json_hash(
            {
                "contract_version": SEMANTIC_VERIFICATION_CONTRACT_VERSION,
                "verifier_version": SEMANTIC_VERIFIER_VERSION,
                "model": self.config.model,
                "reasoning_effort": self.config.reasoning_effort,
                "prompt_version": self.config.prompt_version,
                "prompt_sha256": PROMPT_SHA256,
                "output_schema_sha256": OUTPUT_SCHEMA_SHA256,
                "source_hash": source.source_hash,
                "primary_context_blocks": self.config.primary_context_blocks,
                "primary_context_excerpt_chars": self.config.primary_context_excerpt_chars,
                "claim_context_chars": self.config.claim_context_chars,
                "concept_snapshots": [item.snapshot_sha256 for item in concepts],
            }
        )
        run, reused = self.repository.create_verification_run(
            lecture_pk=source.lecture_pk,
            canonical_pk=source.canonical_pk,
            claim_run_pk=source.claim_run_pk,
            grouping_run_pk=source.grouping_run_pk,
            note_run_pk=source.note_run_pk,
            canonical_sha256=source.canonical_sha256,
            claim_snapshot_sha256=source.claim_snapshot_sha256,
            grouping_artifact_sha256=source.grouping_artifact_sha256,
            note_artifact_sha256=source.note_artifact_sha256,
            note_preview_sha256=source.note_preview_sha256,
            contract_version=SEMANTIC_VERIFICATION_CONTRACT_VERSION,
            verifier_version=SEMANTIC_VERIFIER_VERSION,
            input_hash=input_hash,
            provider=self.config.provider,
            model=self.config.model,
            reasoning_effort=self.config.reasoning_effort,
            prompt_version=self.config.prompt_version,
            prompt_sha256=PROMPT_SHA256,
            output_schema_sha256=OUTPUT_SCHEMA_SHA256,
        )
        if reused and run.status == "COMPLETED":
            return self._completed_report(lecture_id=lecture_id, run=run)
        if run.status != "PREPARED":
            raise SemanticVerificationError(f"Cannot verify from status={run.status}")
        if self.repository.list_verification_results(run.verification_run_pk):
            raise SemanticVerificationError(
                "PREPARED semantic verification run already contains persisted results; manual audit required"
            )

        backend_results: list[tuple[ConceptVerificationInput, ConceptVerificationBackendResult]] = []
        for concept in concepts:
            result = self.backend.verify(lecture_id=lecture_id, concept=concept)
            candidate = validate_concept_verification_payload(
                _candidate_payload(result.candidate),
                concept=concept,
                max_rationale_chars=self.config.max_rationale_chars,
            )
            if candidate != result.candidate:
                result = ConceptVerificationBackendResult(
                    candidate=candidate,
                    model=result.model,
                    prompt_version=result.prompt_version,
                    cache_key=result.cache_key,
                    cache_path=result.cache_path,
                    cache_hit=result.cache_hit,
                    request_ids=result.request_ids,
                    provider_call_count=result.provider_call_count,
                    repair_call_count=result.repair_call_count,
                    input_tokens=result.input_tokens,
                    output_tokens=result.output_tokens,
                    estimated_cost_usd=result.estimated_cost_usd,
                    cached_source_provider_call_count=result.cached_source_provider_call_count,
                    cached_source_repair_call_count=result.cached_source_repair_call_count,
                    cached_source_input_tokens=result.cached_source_input_tokens,
                    cached_source_output_tokens=result.cached_source_output_tokens,
                    cached_source_estimated_cost_usd=result.cached_source_estimated_cost_usd,
                )
            backend_results.append((concept, result))

        # All provider calls and deterministic validation complete before any verification rows are persisted.
        verdict_counts = {value: 0 for value in VERDICTS}
        for concept, backend_result in backend_results:
            candidate = backend_result.candidate
            claims_by_id = {item.claim_id: item for item in concept.claims}
            pairs_by_id = {item.pair_id: item for item in concept.summary_pairs}
            ai_by_alias = {item.alias: item for item in concept.ai_enrichments}
            resource_by_alias = {item.alias: item for item in concept.resource_blocks}

            for decision in candidate.claim_verifications:
                target = claims_by_id[decision.target_id]
                result = self.repository.add_verification_result(
                    verification_run_pk=run.verification_run_pk,
                    target_type="ATOMIC_CLAIM",
                    target_pk=target.claim_pk,
                    dimension="CLAIM_GROUNDING",
                    verdict=decision.verdict,
                    rationale=decision.rationale,
                    verification_basis="CANONICAL_TRANSCRIPT",
                )
                role = "SUPPORTING" if decision.verdict == "SUPPORTED" else "CONFLICTING"
                for ev in target.evidence:
                    self.repository.add_verification_evidence(
                        verification_run_pk=run.verification_run_pk,
                        result_pk=result.result_pk,
                        evidence_role=role,
                        source_type="CANONICAL_TRANSCRIPT",
                        claim_evidence_pk=ev.evidence_pk,
                    )
                verdict_counts[decision.verdict] += 1

            for decision in candidate.summary_verifications:
                pair = pairs_by_id[decision.target_id]
                result = self.repository.add_verification_result(
                    verification_run_pk=run.verification_run_pk,
                    target_type="SUMMARY_UNIT",
                    target_pk=pair.en_unit_pk,
                    dimension="SUMMARY_GROUNDING",
                    verdict=decision.verdict,
                    rationale=decision.rationale,
                    verification_basis="ATOMIC_CLAIMS",
                )
                role = "SUPPORTING" if decision.verdict == "SUPPORTED" else "CONFLICTING"
                for claim_pk in pair.supporting_claim_pks:
                    self.repository.add_verification_evidence(
                        verification_run_pk=run.verification_run_pk,
                        result_pk=result.result_pk,
                        evidence_role=role,
                        source_type="ATOMIC_CLAIM",
                        claim_pk=claim_pk,
                    )
                verdict_counts[decision.verdict] += 1

            for decision in candidate.translation_verifications:
                pair = pairs_by_id[decision.target_id]
                result = self.repository.add_verification_result(
                    verification_run_pk=run.verification_run_pk,
                    target_type="SUMMARY_PAIR",
                    target_pk=summary_pair_target_pk(concept.section_pk, pair.pair_id),
                    dimension="TRANSLATION_ALIGNMENT",
                    verdict=decision.verdict,
                    rationale=decision.rationale,
                    verification_basis="BILINGUAL_ALIGNMENT",
                )
                role = "SUPPORTING" if decision.verdict == "SUPPORTED" else "CONFLICTING"
                for unit_pk in (pair.en_unit_pk, pair.ko_unit_pk):
                    self.repository.add_verification_evidence(
                        verification_run_pk=run.verification_run_pk,
                        result_pk=result.result_pk,
                        evidence_role=role,
                        source_type="NOTE_SUMMARY_UNIT",
                        summary_unit_pk=unit_pk,
                    )
                verdict_counts[decision.verdict] += 1

            for decision in candidate.ai_enrichment_verifications:
                target = ai_by_alias[decision.target_id]
                result = self.repository.add_verification_result(
                    verification_run_pk=run.verification_run_pk,
                    target_type="AI_ENRICHMENT",
                    target_pk=target.enrichment_pk,
                    dimension="AI_ENRICHMENT_VERIFICATION",
                    verdict=decision.verdict,
                    rationale=decision.rationale,
                    verification_basis="INDEPENDENT_MODEL_CHECK",
                )
                role = "SUPPORTING" if decision.verdict == "SUPPORTED" else "CONFLICTING"
                self.repository.add_verification_evidence(
                    verification_run_pk=run.verification_run_pk,
                    result_pk=result.result_pk,
                    evidence_role=role,
                    source_type="AI_ENRICHMENT",
                    enrichment_pk=target.enrichment_pk,
                )
                verdict_counts[decision.verdict] += 1

            if candidate.resource_consistency is not None:
                decision = candidate.resource_consistency
                result = self.repository.add_verification_result(
                    verification_run_pk=run.verification_run_pk,
                    target_type="CONCEPT_SECTION",
                    target_pk=concept.section_pk,
                    dimension="RESOURCE_CONSISTENCY",
                    verdict=decision.verdict,
                    rationale=decision.rationale,
                    verification_basis="PRIMARY_RESOURCE",
                )
                # Preserve the lecture-derived side of the comparison as context.
                for claim in concept.claims:
                    self.repository.add_verification_evidence(
                        verification_run_pk=run.verification_run_pk,
                        result_pk=result.result_pk,
                        evidence_role="CONTEXT",
                        source_type="ATOMIC_CLAIM",
                        claim_pk=claim.claim_pk,
                    )
                resource_role = (
                    "SUPPORTING"
                    if decision.verdict == "SUPPORTED"
                    else "CONTEXT"
                    if decision.verdict == "INSUFFICIENT_EVIDENCE"
                    else "CONFLICTING"
                )
                for alias in decision.resource_block_ids:
                    block = resource_by_alias[alias]
                    self.repository.add_verification_evidence(
                        verification_run_pk=run.verification_run_pk,
                        result_pk=result.result_pk,
                        evidence_role=resource_role,
                        source_type="PRIMARY_RESOURCE_BLOCK",
                        resource_pk=block.resource_pk,
                        version_pk=block.version_pk,
                        block_pk=block.block_pk,
                        source_sha256=block.source_sha256,
                        locator_json=block.locator_json,
                    )
                verdict_counts[decision.verdict] += 1

        self.repository.validate_verification_run(run.verification_run_pk)
        cache_hit_count = sum(item.cache_hit for _, item in backend_results)
        provider_calls = sum(item.provider_call_count for _, item in backend_results)
        repair_calls = sum(item.repair_call_count for _, item in backend_results)
        input_tokens = self._sum_optional([item.input_tokens for _, item in backend_results])
        output_tokens = self._sum_optional([item.output_tokens for _, item in backend_results])
        estimated_cost = self._sum_float_optional([item.estimated_cost_usd for _, item in backend_results])
        metadata = {
            "semantic_verification": {
                "contract_version": SEMANTIC_VERIFICATION_CONTRACT_VERSION,
                "verifier_version": SEMANTIC_VERIFIER_VERSION,
                "model": self.config.model,
                "prompt_version": self.config.prompt_version,
                "prompt_sha256": PROMPT_SHA256,
                "output_schema_sha256": OUTPUT_SCHEMA_SHA256,
                "concept_count": len(concepts),
                "cache_hit_count": cache_hit_count,
                "provider_call_count": provider_calls,
                "repair_call_count": repair_calls,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "estimated_cost_usd": estimated_cost,
                "concepts": [
                    {
                        "concept_id": concept.concept_id,
                        "snapshot_sha256": concept.snapshot_sha256,
                        "cache_key": item.cache_key,
                        "cache_path": str(item.cache_path),
                        "cache_hit": item.cache_hit,
                    }
                    for concept, item in backend_results
                ],
            }
        }
        materialized = VerificationFoundationMaterializer(
            repository=self.repository,
            output_root=self.output_root,
        ).materialize(run.verification_run_pk, run_metadata=metadata)
        results = self.repository.list_verification_results(run.verification_run_pk)
        return SemanticVerificationReport(
            lecture_id=lecture_id,
            note_run_pk=run.note_run_pk,
            verification_run_pk=run.verification_run_pk,
            contract_version=run.contract_version,
            verifier_version=run.verifier_version,
            model=self.config.model,
            prompt_version=self.config.prompt_version,
            input_hash=run.input_hash,
            concept_count=len(concepts),
            claim_verification_count=sum(item.dimension == "CLAIM_GROUNDING" for item in results),
            summary_verification_count=sum(item.dimension == "SUMMARY_GROUNDING" for item in results),
            translation_verification_count=sum(item.dimension == "TRANSLATION_ALIGNMENT" for item in results),
            resource_consistency_count=sum(item.dimension == "RESOURCE_CONSISTENCY" for item in results),
            ai_enrichment_verification_count=sum(item.dimension == "AI_ENRICHMENT_VERIFICATION" for item in results),
            supported_count=verdict_counts["SUPPORTED"],
            partially_supported_count=verdict_counts["PARTIALLY_SUPPORTED"],
            contradicted_count=verdict_counts["CONTRADICTED"],
            insufficient_evidence_count=verdict_counts["INSUFFICIENT_EVIDENCE"],
            held_section_count=materialized.held_section_count,
            omitted_ai_enrichment_count=materialized.omitted_ai_enrichment_count,
            note_gate_status=materialized.note_gate_status,
            cache_hit_count=cache_hit_count,
            provider_call_count=provider_calls,
            repair_call_count=repair_calls,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd=estimated_cost,
            reused=False,
            report_path=materialized.report_path,
            report_sha256=materialized.report_sha256,
            preview_path=materialized.preview_path,
            preview_sha256=materialized.preview_sha256,
            gate_path=materialized.gate_path,
            gate_sha256=materialized.gate_sha256,
        )
