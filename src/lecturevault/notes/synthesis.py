from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol
import hashlib
import json
import os
import re
import time

from lecturevault.config import NoteSynthesisConfig
from lecturevault.db.models import AtomicClaim, ConceptGroup, ConceptGroupMembership
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.notes.foundation import (
    NOTE_ARTIFACT_SCHEMA,
    NoteDraftMaterializer,
    NoteFoundationError,
    build_note_source_snapshot,
)


NOTE_SYNTHESIS_CONTRACT_VERSION = "stage92-grounded-bilingual-note-v1"
NOTE_SYNTHESIS_GENERATOR_VERSION = "stage92-grounded-bilingual-synthesizer-v1"
NOTE_SYNTHESIS_PROMPT_VERSION = "stage92-grounded-bilingual-note-v1"
NOTE_SYNTHESIS_CACHE_SCHEMA = "stage92-note-concept-cache-v1"


class NoteSynthesisError(RuntimeError):
    pass


@dataclass(frozen=True)
class ConceptClaimInput:
    claim_pk: str
    claim_id: str
    claim_category: str
    claim_text: str
    source_language: str
    evidence_excerpt: str

    def prompt_payload(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "claim_category": self.claim_category,
            "source_language": self.source_language,
            "claim_text": self.claim_text,
            "canonical_evidence_excerpt": self.evidence_excerpt,
        }


@dataclass(frozen=True)
class ConceptSynthesisInput:
    concept_pk: str
    concept_id: str
    concept_class: str
    display_name_en: str
    sort_order: int
    claims: tuple[ConceptClaimInput, ...]
    source_languages: tuple[str, ...]
    snapshot_sha256: str

    def prompt_payload(self) -> dict[str, Any]:
        return {
            "concept_id": self.concept_id,
            "concept_class": self.concept_class,
            "display_name_en": self.display_name_en,
            "source_languages": list(self.source_languages),
            "claims": [claim.prompt_payload() for claim in self.claims],
        }


@dataclass(frozen=True)
class SummaryPairCandidate:
    unit_type: str
    en_text: str
    ko_text: str
    supporting_claim_ids: tuple[str, ...]


@dataclass(frozen=True)
class ClaimCoverageCandidate:
    claim_id: str
    status: str


@dataclass(frozen=True)
class ConceptSynthesisCandidate:
    display_name_ko: str
    summary_pairs: tuple[SummaryPairCandidate, ...]
    claim_coverage: tuple[ClaimCoverageCandidate, ...]
    ai_enrichments_ko: tuple[str, ...]


@dataclass(frozen=True)
class ConceptSynthesisBackendResult:
    candidate: ConceptSynthesisCandidate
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
class NoteSynthesisReport:
    lecture_id: str
    canonical_pk: str
    claim_run_pk: str
    grouping_run_pk: str
    note_run_pk: str
    contract_version: str
    generator_version: str
    model: str
    prompt_version: str
    input_hash: str
    section_count: int
    claim_count: int
    summary_pair_count: int
    academic_count: int
    lab_procedure_count: int
    administrative_count: int
    other_count: int
    cache_hit_count: int
    provider_call_count: int
    repair_call_count: int
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    reused: bool
    artifact_path: Path
    artifact_sha256: str
    preview_path: Path
    preview_sha256: str
    source_provider_call_count: int | None = None
    source_repair_call_count: int | None = None
    source_input_tokens: int | None = None
    source_output_tokens: int | None = None
    source_estimated_cost_usd: float | None = None


class ConceptSynthesisBackend(Protocol):
    def synthesize(self, *, lecture_id: str, concept: ConceptSynthesisInput) -> ConceptSynthesisBackendResult:
        ...


def _json_hash(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z._-]+", "_", value).strip("._")
    return cleaned[:100] or "lecture"


_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "display_name_ko": {"type": "string"},
        "summary_pairs": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "unit_type": {"type": "string", "enum": ["BULLET", "STEP"]},
                    "en_text": {"type": "string"},
                    "ko_text": {"type": "string"},
                    "supporting_claim_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                },
                "required": ["unit_type", "en_text", "ko_text", "supporting_claim_ids"],
            },
        },
        "claim_coverage": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "claim_id": {"type": "string"},
                    "status": {
                        "type": "string",
                        "enum": ["USED_IN_SUMMARY", "SUPPORTING_ONLY", "REDUNDANT"],
                    },
                },
                "required": ["claim_id", "status"],
            },
        },
        "ai_enrichments_ko": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
    "required": ["display_name_ko", "summary_pairs", "claim_coverage", "ai_enrichments_ko"],
}


_PROMPT = """You are LectureVault's grounded bilingual note synthesizer for ONE concept group from a university lecture.

GOAL
Create a concise, readable bilingual draft section from the supplied grounded atomic claims. The section will later be independently verified before publication.

SOURCE BOUNDARY
1. The supplied claims and their Canonical evidence excerpts are the ONLY source for LECTURE SUMMARY content.
2. Do not use outside knowledge in English or Korean lecture-summary text.
3. Do not silently correct a speaker, strengthen a claim, add missing facts, or turn a resource/general fact into something the lecturer said.
4. AI general knowledge is allowed ONLY in ai_enrichments_ko and is always separate from lecture-summary content.

MULTILINGUAL POLICY
5. Source claims may be English, Korean, mixed, or unknown. NEVER ignore a claim because its source language is not English.
6. First synthesize the grounded meaning into clear English summary units.
7. Then produce an aligned Korean unit for each English unit using the SAME supporting_claim_ids.
8. For Korean-source or mixed-source claims, the Korean unit must preserve the meaning of the ORIGINAL Korean/mixed claim directly. Do not merely back-translate the English sentence. Compare the Korean output against the original supporting claims before returning it.
9. English and Korean units must communicate equivalent grounded content. The Korean version may be natural Korean rather than literal word-for-word translation.

SUMMARY UNITS
10. Do not list every atomic claim verbatim. Synthesize redundant claims into a smaller number of meaningful units.
11. Every summary unit must cite one or more supporting_claim_ids from THIS concept only.
12. Do not cite a claim unless its meaning is actually represented in the summary unit.
13. ACADEMIC concepts normally use BULLET. LAB_PROCEDURE may use STEP when an ordered procedure is genuinely present. ADMINISTRATIVE normally uses BULLET.
14. Keep the section concise. Prefer 1-4 summary pairs unless the concept genuinely needs more.

CLAIM COVERAGE
15. Return every supplied claim_id exactly once in claim_coverage.
16. USED_IN_SUMMARY means the claim_id appears in at least one summary pair's supporting_claim_ids.
17. SUPPORTING_ONLY means the claim is relevant context but its proposition is not directly represented in a summary unit.
18. REDUNDANT means its proposition is already fully represented by another claim and is intentionally omitted as duplicate information.
19. The set of USED_IN_SUMMARY claim_ids must EXACTLY equal the union of all supporting_claim_ids.

KOREAN SECTION TITLE
20. display_name_ko is a concise natural Korean title corresponding to display_name_en. Do not add new factual content.

AI ADDITIONAL EXPLANATION
21. If concept_class=ACADEMIC, return 1-3 short Korean enrichment bullets. These may use general knowledge, intuition, or a brief clarifying example, but must not pretend to be lecture content.
22. If concept_class is LAB_PROCEDURE, ADMINISTRATIVE, or OTHER, return an EMPTY ai_enrichments_ko array in this version.
23. AI enrichment should complement, not contradict or silently repair, the lecture summary.

Return only the structured response.
"""

PROMPT_SHA256 = hashlib.sha256(_PROMPT.encode("utf-8")).hexdigest()
OUTPUT_SCHEMA_SHA256 = _json_hash(_OUTPUT_SCHEMA)


def _candidate_payload(candidate: ConceptSynthesisCandidate) -> dict[str, Any]:
    return {
        "display_name_ko": candidate.display_name_ko,
        "summary_pairs": [
            {
                "unit_type": item.unit_type,
                "en_text": item.en_text,
                "ko_text": item.ko_text,
                "supporting_claim_ids": list(item.supporting_claim_ids),
            }
            for item in candidate.summary_pairs
        ],
        "claim_coverage": [
            {"claim_id": item.claim_id, "status": item.status}
            for item in candidate.claim_coverage
        ],
        "ai_enrichments_ko": list(candidate.ai_enrichments_ko),
    }


def validate_concept_synthesis_payload(
    payload: dict[str, Any],
    *,
    concept: ConceptSynthesisInput,
    max_summary_pairs: int,
    max_ai_enrichments: int,
) -> ConceptSynthesisCandidate:
    if not isinstance(payload, dict):
        raise NoteSynthesisError("Concept synthesis response must be an object")
    display_name_ko = " ".join(str(payload.get("display_name_ko", "")).split())
    if not display_name_ko:
        raise NoteSynthesisError("display_name_ko is required")

    claim_ids = tuple(claim.claim_id for claim in concept.claims)
    claim_id_set = set(claim_ids)
    raw_pairs = payload.get("summary_pairs")
    if not isinstance(raw_pairs, list) or not raw_pairs:
        raise NoteSynthesisError("Every concept requires at least one bilingual summary pair")
    if len(raw_pairs) > max_summary_pairs:
        raise NoteSynthesisError(
            f"Too many summary pairs for {concept.concept_id}: {len(raw_pairs)} > {max_summary_pairs}"
        )
    pairs: list[SummaryPairCandidate] = []
    used_claim_ids: set[str] = set()
    for idx, raw in enumerate(raw_pairs, start=1):
        if not isinstance(raw, dict):
            raise NoteSynthesisError(f"summary_pairs[{idx}] must be an object")
        unit_type = str(raw.get("unit_type", "")).strip().upper()
        if unit_type not in {"BULLET", "STEP"}:
            raise NoteSynthesisError(f"summary_pairs[{idx}] has invalid unit_type={unit_type}")
        en_text = " ".join(str(raw.get("en_text", "")).split())
        ko_text = " ".join(str(raw.get("ko_text", "")).split())
        if not en_text or not ko_text:
            raise NoteSynthesisError(f"summary_pairs[{idx}] requires non-empty EN and KO text")
        raw_support = raw.get("supporting_claim_ids")
        if not isinstance(raw_support, list) or not raw_support:
            raise NoteSynthesisError(f"summary_pairs[{idx}] requires supporting_claim_ids")
        support: list[str] = []
        for value in raw_support:
            cid = str(value).strip()
            if cid not in claim_id_set:
                raise NoteSynthesisError(
                    f"summary_pairs[{idx}] references claim outside concept: {cid}"
                )
            if cid not in support:
                support.append(cid)
        used_claim_ids.update(support)
        pairs.append(SummaryPairCandidate(unit_type, en_text, ko_text, tuple(support)))

    raw_coverage = payload.get("claim_coverage")
    if not isinstance(raw_coverage, list):
        raise NoteSynthesisError("claim_coverage must be an array")
    coverage: list[ClaimCoverageCandidate] = []
    seen: set[str] = set()
    used_by_coverage: set[str] = set()
    allowed_coverage = {"USED_IN_SUMMARY", "SUPPORTING_ONLY", "REDUNDANT"}
    for idx, raw in enumerate(raw_coverage, start=1):
        if not isinstance(raw, dict):
            raise NoteSynthesisError(f"claim_coverage[{idx}] must be an object")
        cid = str(raw.get("claim_id", "")).strip()
        status = str(raw.get("status", "")).strip().upper()
        if cid not in claim_id_set:
            raise NoteSynthesisError(f"claim_coverage invented claim_id={cid}")
        if cid in seen:
            raise NoteSynthesisError(f"claim_coverage duplicates claim_id={cid}")
        if status not in allowed_coverage:
            raise NoteSynthesisError(f"claim_coverage has invalid status={status}")
        seen.add(cid)
        if status == "USED_IN_SUMMARY":
            used_by_coverage.add(cid)
        coverage.append(ClaimCoverageCandidate(cid, status))
    if seen != claim_id_set:
        missing = sorted(claim_id_set - seen)
        extra = sorted(seen - claim_id_set)
        raise NoteSynthesisError(f"claim_coverage must exactly cover source claims; missing={missing}, extra={extra}")
    if used_by_coverage != used_claim_ids:
        raise NoteSynthesisError(
            "USED_IN_SUMMARY must exactly equal the union of summary supporting_claim_ids"
        )

    raw_enrich = payload.get("ai_enrichments_ko")
    if not isinstance(raw_enrich, list):
        raise NoteSynthesisError("ai_enrichments_ko must be an array")
    enrichments = tuple(" ".join(str(item).split()) for item in raw_enrich if " ".join(str(item).split()))
    if concept.concept_class == "ACADEMIC":
        if not enrichments:
            raise NoteSynthesisError("ACADEMIC concept requires at least one Korean AI enrichment")
        if len(enrichments) > max_ai_enrichments:
            raise NoteSynthesisError(
                f"Too many AI enrichments: {len(enrichments)} > {max_ai_enrichments}"
            )
    elif enrichments:
        raise NoteSynthesisError(
            f"{concept.concept_class} concept must not contain AI enrichment in Stage 9.2"
        )

    return ConceptSynthesisCandidate(
        display_name_ko=display_name_ko,
        summary_pairs=tuple(pairs),
        claim_coverage=tuple(coverage),
        ai_enrichments_ko=enrichments,
    )


class OpenAINoteSynthesizer:
    provider = "openai"

    def __init__(self, *, config: NoteSynthesisConfig, cache_dir: Path, client=None):
        self.config = config
        self.cache_dir = Path(cache_dir)
        self._client = client

    def _client_or_create(self):
        if self._client is not None:
            return self._client
        api_key = os.getenv(self.config.api_key_env)
        if not api_key:
            raise NoteSynthesisError(
                f"Missing {self.config.api_key_env}. Put the key in .env or export it in the shell."
            )
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover
            raise NoteSynthesisError("OpenAI Python package is not installed") from exc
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

    def _cache_path(self, *, lecture_id: str, concept_id: str, key: str) -> Path:
        return self.cache_dir / f"{_slug(lecture_id)}_{_slug(concept_id)}_{key[:20]}.json"

    @staticmethod
    def _response_text(response) -> str:
        text = getattr(response, "output_text", None)
        if isinstance(text, str) and text.strip():
            return text
        if isinstance(response, dict):
            value = response.get("output_text")
            if isinstance(value, str):
                return value
        raise NoteSynthesisError("OpenAI response contained no output_text")

    def _invoke(self, *, input_payload: dict[str, Any], repair_context: dict[str, Any] | None = None):
        client = self._client_or_create()
        content = "INPUT_JSON:\n" + json.dumps(input_payload, ensure_ascii=False, separators=(",", ":"))
        if repair_context is not None:
            content += (
                "\n\nREPAIR_REQUIRED:\nThe previous structured response failed deterministic validation. "
                "Return a fully corrected response, not a patch.\n"
                + json.dumps(repair_context, ensure_ascii=False, separators=(",", ":"))
            )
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
                        "name": "lecturevault_stage92_note_concept",
                        "strict": True,
                        "schema": _OUTPUT_SCHEMA,
                    }
                },
            )
        except Exception as exc:
            raise NoteSynthesisError(f"OpenAI note synthesis request failed: {exc}") from exc
        latency_ms = int((time.monotonic() - started) * 1000)
        try:
            payload = json.loads(self._response_text(response))
        except Exception as exc:
            raise NoteSynthesisError("OpenAI note synthesis output was not valid JSON") from exc
        input_tokens, output_tokens = self._usage(response)
        request_id = getattr(response, "id", None)
        return payload, request_id, input_tokens, output_tokens, latency_ms

    def synthesize(self, *, lecture_id: str, concept: ConceptSynthesisInput) -> ConceptSynthesisBackendResult:
        request_payload = {
            "contract_version": NOTE_SYNTHESIS_CONTRACT_VERSION,
            "generator_version": NOTE_SYNTHESIS_GENERATOR_VERSION,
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
        cache_path = self._cache_path(lecture_id=lecture_id, concept_id=concept.concept_id, key=cache_key)
        if self.config.cache_enabled and cache_path.is_file():
            try:
                body = json.loads(cache_path.read_text(encoding="utf-8"))
                if body.get("cache_key") == cache_key:
                    candidate = validate_concept_synthesis_payload(
                        body.get("response", {}),
                        concept=concept,
                        max_summary_pairs=self.config.max_summary_pairs_per_concept,
                        max_ai_enrichments=self.config.max_ai_enrichments_per_concept,
                    )
                    usage = body.get("usage") or {}
                    return ConceptSynthesisBackendResult(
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
            except (OSError, ValueError, json.JSONDecodeError, NoteSynthesisError):
                pass

        payload, request_id, in1, out1, _ = self._invoke(input_payload=request_payload)
        provider_calls = 1
        repair_calls = 0
        request_ids = [request_id] if request_id else []
        total_in = int(in1 or 0)
        total_out = int(out1 or 0)
        try:
            candidate = validate_concept_synthesis_payload(
                payload,
                concept=concept,
                max_summary_pairs=self.config.max_summary_pairs_per_concept,
                max_ai_enrichments=self.config.max_ai_enrichments_per_concept,
            )
        except NoteSynthesisError as exc:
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
            candidate = validate_concept_synthesis_payload(
                repair_payload,
                concept=concept,
                max_summary_pairs=self.config.max_summary_pairs_per_concept,
                max_ai_enrichments=self.config.max_ai_enrichments_per_concept,
            )
            payload = repair_payload

        estimated_cost = self._estimate_cost(total_in, total_out)
        if self.config.cache_enabled:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            body = {
                "schema_version": NOTE_SYNTHESIS_CACHE_SCHEMA,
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
            temp.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            temp.replace(cache_path)

        return ConceptSynthesisBackendResult(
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


def build_concept_synthesis_inputs(
    repository: LectureVaultRepository,
    *,
    grouping_run_pk: str,
) -> tuple[ConceptSynthesisInput, ...]:
    grouping_run = repository.get_concept_grouping_run(grouping_run_pk)
    if grouping_run is None:
        raise NoteSynthesisError(f"Concept grouping run not found: {grouping_run_pk}")
    claims = {claim.claim_pk: claim for claim in repository.list_atomic_claims(grouping_run.claim_run_pk)}
    groups = repository.list_concept_groups(grouping_run_pk)
    memberships = repository.list_concept_group_memberships(grouping_run_pk)
    members_by_group: dict[str, list[ConceptGroupMembership]] = {}
    for membership in memberships:
        members_by_group.setdefault(membership.concept_pk, []).append(membership)
    result: list[ConceptSynthesisInput] = []
    for group in groups:
        group_members = sorted(members_by_group.get(group.concept_pk, []), key=lambda row: row.member_order)
        if not group_members:
            raise NoteSynthesisError(f"Concept group has no members: {group.concept_id}")
        concept_claims: list[ConceptClaimInput] = []
        for membership in group_members:
            claim = claims.get(membership.claim_pk)
            if claim is None:
                raise NoteSynthesisError(f"Concept membership references missing claim: {membership.claim_pk}")
            evidence_rows = [
                ev
                for ev in repository.list_claim_evidence_spans(claim.claim_pk)
                if ev.source_type == "CANONICAL_TRANSCRIPT" and ev.evidence_role == "CLAIM_SUPPORT"
            ]
            if len(evidence_rows) != 1:
                raise NoteSynthesisError(
                    f"Stage 9.2 requires exactly one Canonical CLAIM_SUPPORT per claim: {claim.claim_id}"
                )
            concept_claims.append(
                ConceptClaimInput(
                    claim_pk=claim.claim_pk,
                    claim_id=claim.claim_id,
                    claim_category=claim.claim_category,
                    claim_text=claim.claim_text,
                    source_language=(claim.source_language or "unknown").strip().lower() or "unknown",
                    evidence_excerpt=evidence_rows[0].excerpt,
                )
            )
        snapshot_payload = {
            "concept_pk": group.concept_pk,
            "concept_id": group.concept_id,
            "concept_class": group.concept_class,
            "display_name_en": group.display_name,
            "sort_order": group.sort_order,
            "claims": [claim.prompt_payload() for claim in concept_claims],
        }
        result.append(
            ConceptSynthesisInput(
                concept_pk=group.concept_pk,
                concept_id=group.concept_id,
                concept_class=group.concept_class,
                display_name_en=group.display_name,
                sort_order=group.sort_order,
                claims=tuple(concept_claims),
                source_languages=tuple(sorted({claim.source_language for claim in concept_claims})),
                snapshot_sha256=_json_hash(snapshot_payload),
            )
        )
    result.sort(key=lambda item: item.sort_order)
    return tuple(result)


class BilingualNoteSynthesisProcessor:
    def __init__(
        self,
        *,
        repository: LectureVaultRepository,
        config: NoteSynthesisConfig,
        backend: ConceptSynthesisBackend,
        output_root: str | Path,
    ):
        self.repository = repository
        self.config = config
        self.backend = backend
        self.output_root = Path(output_root)

    def _completed_report(self, *, lecture_id: str, run, materialized) -> NoteSynthesisReport:
        groups = self.repository.list_concept_groups(run.grouping_run_pk)
        counts = {klass: sum(group.concept_class == klass for group in groups) for klass in ("ACADEMIC", "LAB_PROCEDURE", "ADMINISTRATIVE", "OTHER")}
        return NoteSynthesisReport(
            lecture_id=lecture_id,
            canonical_pk=run.canonical_pk,
            claim_run_pk=run.claim_run_pk,
            grouping_run_pk=run.grouping_run_pk,
            note_run_pk=run.note_run_pk,
            contract_version=run.contract_version,
            generator_version=run.generator_version,
            model=run.model or self.config.model,
            prompt_version=run.prompt_version or self.config.prompt_version,
            input_hash=run.input_hash,
            section_count=materialized.section_count,
            claim_count=materialized.claim_count,
            summary_pair_count=materialized.summary_pair_count,
            academic_count=counts["ACADEMIC"],
            lab_procedure_count=counts["LAB_PROCEDURE"],
            administrative_count=counts["ADMINISTRATIVE"],
            other_count=counts["OTHER"],
            cache_hit_count=0,
            provider_call_count=0,
            repair_call_count=0,
            input_tokens=0,
            output_tokens=0,
            estimated_cost_usd=0.0,
            reused=True,
            artifact_path=materialized.artifact_path,
            artifact_sha256=materialized.artifact_sha256,
            preview_path=materialized.preview_path,
            preview_sha256=materialized.preview_sha256,
        )

    def generate(
        self,
        *,
        lecture_id: str,
        claim_run_pk: str,
        grouping_run_pk: str,
    ) -> NoteSynthesisReport:
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise NoteSynthesisError(f"Lecture not found: {lecture_id}")
        source = build_note_source_snapshot(
            self.repository,
            claim_run_pk=claim_run_pk,
            grouping_run_pk=grouping_run_pk,
        )
        if source.lecture_pk != lecture.lecture_pk:
            raise NoteSynthesisError("Pinned Stage 8 runs belong to a different lecture")
        concepts = build_concept_synthesis_inputs(self.repository, grouping_run_pk=grouping_run_pk)
        input_payload = {
            "contract_version": NOTE_SYNTHESIS_CONTRACT_VERSION,
            "generator_version": NOTE_SYNTHESIS_GENERATOR_VERSION,
            "model": self.config.model,
            "reasoning_effort": self.config.reasoning_effort,
            "prompt_version": self.config.prompt_version,
            "prompt_sha256": PROMPT_SHA256,
            "output_schema_sha256": OUTPUT_SCHEMA_SHA256,
            "source_hash": source.source_hash,
            "concept_snapshots": [concept.snapshot_sha256 for concept in concepts],
        }
        input_hash = _json_hash(input_payload)
        run, run_reused = self.repository.create_note_generation_run(
            lecture_pk=lecture.lecture_pk,
            canonical_pk=source.canonical_pk,
            claim_run_pk=claim_run_pk,
            grouping_run_pk=grouping_run_pk,
            canonical_sha256=source.canonical_sha256,
            claim_snapshot_sha256=source.claim_snapshot_sha256,
            grouping_artifact_sha256=source.grouping_artifact_sha256,
            contract_version=NOTE_SYNTHESIS_CONTRACT_VERSION,
            generator_version=NOTE_SYNTHESIS_GENERATOR_VERSION,
            input_hash=input_hash,
            provider=self.config.provider,
            model=self.config.model,
            reasoning_effort=self.config.reasoning_effort,
            prompt_version=self.config.prompt_version,
            prompt_sha256=PROMPT_SHA256,
            output_schema_sha256=OUTPUT_SCHEMA_SHA256,
        )
        materializer = NoteDraftMaterializer(repository=self.repository, output_root=self.output_root)
        if run_reused and run.status == "COMPLETED":
            materialized = materializer.materialize(run.note_run_pk)
            return self._completed_report(lecture_id=lecture_id, run=run, materialized=materialized)
        if run.status != "PREPARED":
            raise NoteSynthesisError(f"Cannot synthesize note run from status={run.status}")
        if self.repository.list_note_concept_sections(run.note_run_pk):
            raise NoteSynthesisError("PREPARED note run already contains persisted sections; manual audit required")

        backend_results: list[tuple[ConceptSynthesisInput, ConceptSynthesisBackendResult]] = []
        for concept in concepts:
            result = self.backend.synthesize(lecture_id=lecture_id, concept=concept)
            # Always revalidate custom/fake backends before persistence.
            candidate = validate_concept_synthesis_payload(
                _candidate_payload(result.candidate),
                concept=concept,
                max_summary_pairs=self.config.max_summary_pairs_per_concept,
                max_ai_enrichments=self.config.max_ai_enrichments_per_concept,
            )
            if candidate != result.candidate:
                result = ConceptSynthesisBackendResult(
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

        # Persist only after every concept has a validated result. This prevents API failures
        # from leaving a partially written draft in production note tables.
        claim_by_id: dict[str, AtomicClaim] = {
            claim.claim_id: claim for claim in self.repository.list_atomic_claims(claim_run_pk)
        }
        for concept, result in backend_results:
            candidate = result.candidate
            section = self.repository.create_note_concept_section(
                note_run_pk=run.note_run_pk,
                concept_pk=concept.concept_pk,
                display_name_ko=candidate.display_name_ko,
                section_order=concept.sort_order,
            )
            for position, pair in enumerate(candidate.summary_pairs, start=1):
                pair_id = f"P{position:03d}"
                en = self.repository.add_note_summary_unit(
                    note_run_pk=run.note_run_pk,
                    section_pk=section.section_pk,
                    pair_id=pair_id,
                    language="EN",
                    unit_type=pair.unit_type,
                    position=position,
                    text=pair.en_text,
                )
                ko = self.repository.add_note_summary_unit(
                    note_run_pk=run.note_run_pk,
                    section_pk=section.section_pk,
                    pair_id=pair_id,
                    language="KO",
                    unit_type=pair.unit_type,
                    position=position,
                    text=pair.ko_text,
                )
                for claim_id in pair.supporting_claim_ids:
                    claim = claim_by_id[claim_id]
                    self.repository.add_note_summary_unit_claim(
                        note_run_pk=run.note_run_pk,
                        summary_unit_pk=en.summary_unit_pk,
                        claim_pk=claim.claim_pk,
                    )
                    self.repository.add_note_summary_unit_claim(
                        note_run_pk=run.note_run_pk,
                        summary_unit_pk=ko.summary_unit_pk,
                        claim_pk=claim.claim_pk,
                    )
            for coverage in candidate.claim_coverage:
                claim = claim_by_id[coverage.claim_id]
                self.repository.add_note_claim_coverage(
                    note_run_pk=run.note_run_pk,
                    section_pk=section.section_pk,
                    claim_pk=claim.claim_pk,
                    coverage_status=coverage.status,
                    reason=None,
                )
            for position, text in enumerate(candidate.ai_enrichments_ko, start=1):
                self.repository.add_note_ai_enrichment(
                    note_run_pk=run.note_run_pk,
                    section_pk=section.section_pk,
                    position=position,
                    text=text,
                )

        total_provider_calls = sum(item.provider_call_count for _, item in backend_results)
        total_repair_calls = sum(item.repair_call_count for _, item in backend_results)
        cache_hits = sum(item.cache_hit for _, item in backend_results)
        total_input = sum(int(item.input_tokens or 0) for _, item in backend_results)
        total_output = sum(int(item.output_tokens or 0) for _, item in backend_results)
        total_cost = sum(float(item.estimated_cost_usd or 0.0) for _, item in backend_results)
        model_output_hash = _json_hash(
            [
                {
                    "concept_id": concept.concept_id,
                    "candidate": _candidate_payload(result.candidate),
                }
                for concept, result in backend_results
            ]
        )
        model_run = self.repository.create_model_run(
            lecture_pk=lecture.lecture_pk,
            stage="STAGE9_BILINGUAL_NOTE_SYNTHESIS",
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
            input_tokens=total_input,
            output_tokens=total_output,
            estimated_cost=total_cost,
            pricing_version=self.config.pricing_version,
        )
        materialized = materializer.materialize(run.note_run_pk, model_run_pk=model_run.model_run_pk)
        counts = {klass: sum(concept.concept_class == klass for concept in concepts) for klass in ("ACADEMIC", "LAB_PROCEDURE", "ADMINISTRATIVE", "OTHER")}
        return NoteSynthesisReport(
            lecture_id=lecture_id,
            canonical_pk=source.canonical_pk,
            claim_run_pk=claim_run_pk,
            grouping_run_pk=grouping_run_pk,
            note_run_pk=run.note_run_pk,
            contract_version=NOTE_SYNTHESIS_CONTRACT_VERSION,
            generator_version=NOTE_SYNTHESIS_GENERATOR_VERSION,
            model=self.config.model,
            prompt_version=self.config.prompt_version,
            input_hash=input_hash,
            section_count=materialized.section_count,
            claim_count=materialized.claim_count,
            summary_pair_count=materialized.summary_pair_count,
            academic_count=counts["ACADEMIC"],
            lab_procedure_count=counts["LAB_PROCEDURE"],
            administrative_count=counts["ADMINISTRATIVE"],
            other_count=counts["OTHER"],
            cache_hit_count=cache_hits,
            provider_call_count=total_provider_calls,
            repair_call_count=total_repair_calls,
            input_tokens=total_input,
            output_tokens=total_output,
            estimated_cost_usd=total_cost,
            reused=False,
            artifact_path=materialized.artifact_path,
            artifact_sha256=materialized.artifact_sha256,
            preview_path=materialized.preview_path,
            preview_sha256=materialized.preview_sha256,
        )
