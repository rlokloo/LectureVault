from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable
import hashlib
import json
import os
import re
import time
import unicodedata

from lecturevault.config import ConceptGroupingConfig
from lecturevault.db.models import AtomicClaim, ClaimRelation
from lecturevault.db.repository import LectureVaultRepository


CONCEPT_GROUPING_CONTRACT_VERSION = "stage831-concept-grouping-v2"
CONCEPT_GROUPER_VERSION = "stage831-concept-grouper-v2"
CONCEPT_ARTIFACT_TYPE = "CONCEPT_GROUPING"
CONCEPT_ARTIFACT_SCHEMA = "stage831-concept-groups-v2"
CONCEPT_CLASSES = ("ACADEMIC", "LAB_PROCEDURE", "ADMINISTRATIVE", "OTHER")


class ConceptGroupingError(RuntimeError):
    pass


@dataclass(frozen=True)
class ConceptSeed:
    seed_id: str
    normalized_key: str
    claim_ids: tuple[str, ...]
    claim_pks: tuple[str, ...]
    claim_categories: tuple[str, ...]
    concept_keys: tuple[str, ...]
    claims: tuple[dict[str, Any], ...]
    category_counts: tuple[tuple[str, int], ...]
    all_administrative: bool

    def prompt_payload(self) -> dict[str, Any]:
        return {
            "seed_id": self.seed_id,
            "normalized_key": self.normalized_key,
            "claim_count": len(self.claims),
            "category_counts": {key: value for key, value in self.category_counts},
            "all_administrative": self.all_administrative,
            "claims": list(self.claims),
        }


@dataclass(frozen=True)
class ConceptGroupCandidate:
    display_name: str
    concept_class: str
    seed_ids: tuple[str, ...]


@dataclass(frozen=True)
class ConceptGroupingBackendResult:
    groups: tuple[ConceptGroupCandidate, ...]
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
class StoredConceptGroup:
    concept_pk: str
    concept_id: str
    display_name: str
    concept_class: str
    sort_order: int
    claim_ids: tuple[str, ...]


@dataclass(frozen=True)
class ConceptGroupingReport:
    lecture_id: str
    lecture_pk: str
    claim_run_pk: str
    grouping_run_pk: str
    contract_version: str
    grouper_version: str
    model: str
    prompt_version: str
    input_hash: str
    claim_snapshot_sha256: str
    group_count: int
    membership_count: int
    academic_count: int
    lab_procedure_count: int
    administrative_count: int
    other_count: int
    provider_call_count: int
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    reused: bool
    artifact_path: Path
    artifact_sha256: str
    source_provider_call_count: int | None = None
    source_input_tokens: int | None = None
    source_output_tokens: int | None = None
    source_estimated_cost_usd: float | None = None


_PROMPT = """You are LectureVault's conservative concept-grouping engine.

Task: partition ALL supplied deterministic seed clusters into coherent concept groups for a university lecture note. You are grouping already-grounded atomic claims; you are NOT rewriting, correcting, verifying, translating, or adding lecture content.

Hard rules:
1. Every seed_id in INPUT_JSON.seed_clusters MUST appear exactly once across output groups. Never invent a seed_id and never omit one.
2. Seed clusters are deterministic exact-key clusters and MUST NOT be split. You may merge multiple seeds only when they belong under the same useful Stage-9 note heading.
3. Preserve semantic boundaries. Related concepts are not automatically the same concept. Apply this heading test: if the seeds would reasonably deserve separate English/Korean summary sections in a study note, keep them separate.
4. Use these classes only:
   - ACADEMIC: substantive course concepts, definitions, explanations, examples, methods, models, results, or academic applications.
   - LAB_PROCEDURE: software/tool concepts and operational lab/data-access/notebook steps whose primary purpose is carrying out the lab.
   - ADMINISTRATIVE: teams, assignments, deadlines, submissions, attendance, logistics, communication, or class management.
   - OTHER: only when none of the above fits.
5. concept_class describes the semantic purpose of the WHOLE concept group. claim_category describes the local rhetorical role of an individual atomic claim. They are separate axes.
6. An ADMINISTRATIVE claim inside an otherwise substantive academic/tool concept does NOT make the whole concept ADMINISTRATIVE. For example, 'today we will cover decomposition' may remain inside an ACADEMIC Decomposition group when the same group contains substantive decomposition definitions/explanations.
7. Conversely, a group made only of administrative/logistical claims must be ADMINISTRATIVE. Team management, deadlines, submissions, and class logistics remain ADMINISTRATIVE even if some member claims were extracted as PROCEDURE or EXPLANATION.
8. Software/tool topics used mainly to execute the lab (for example Drive mounting or YFinance data retrieval) should usually be LAB_PROCEDURE unless the lecture treats them as substantive academic concepts.
9. Avoid over-merging. Do NOT merge independent teachable concepts merely because they are used together. In particular, Linear Trend Model, Ordinary Least Squares, and Prediction/Confidence Intervals should normally be separate headings; additive/multiplicative decomposition and the concept of level should remain separate when each is independently explained.
10. Preserve parent/child boundaries when useful for notes. Do not collapse Trend, Seasonality, and Residuals into a generic 'Time Series Components' group merely because they share a parent topic.
11. overlap_duplicate_seed_pairs MUST resolve to the same output group.
12. display_name must be concise, human-readable English suitable as a note section heading. It may normalize naming but must not assert new facts.
13. Merge cross-segment synonyms such as 'time series decomposition' and 'decomposing time series' when they are genuinely the same concept at the same note-heading granularity.
14. Do not use PRIMARY resources or outside knowledge here. Group only the supplied atomic claims and concept-key hints.

Return only the structured JSON required by the schema.
"""

_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["groups"],
    "properties": {
        "groups": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["display_name", "concept_class", "seed_ids"],
                "properties": {
                    "display_name": {"type": "string", "minLength": 1, "maxLength": 160},
                    "concept_class": {"type": "string", "enum": list(CONCEPT_CLASSES)},
                    "seed_ids": {
                        "type": "array",
                        "minItems": 1,
                        "items": {"type": "string", "minLength": 1},
                    },
                },
            },
        }
    },
}


def _json_hash(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


PROMPT_SHA256 = hashlib.sha256(_PROMPT.encode("utf-8")).hexdigest()
OUTPUT_SCHEMA_SHA256 = _json_hash(_OUTPUT_SCHEMA)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def normalize_concept_key(value: str | None) -> str:
    text = unicodedata.normalize("NFKC", value or "").lower().strip()
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def _slug_upper(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).upper()
    slug = re.sub(r"[^A-Z0-9]+", "_", normalized).strip("_")
    return slug or "CONCEPT"


def _claim_order_key(claim: AtomicClaim) -> tuple[str, str]:
    return claim.claim_id, claim.claim_pk


def build_concept_seeds(claims: Iterable[AtomicClaim]) -> tuple[ConceptSeed, ...]:
    ordered = sorted(claims, key=_claim_order_key)
    buckets: dict[str, list[AtomicClaim]] = {}
    order: list[str] = []
    for claim in ordered:
        key = normalize_concept_key(claim.concept_key)
        if not key:
            key = f"__claim__ {claim.claim_id.lower()}"
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(claim)

    seeds: list[ConceptSeed] = []
    for idx, key in enumerate(order, start=1):
        members = buckets[key]
        categories = tuple(sorted({c.claim_category for c in members}))
        counts: dict[str, int] = {}
        for member in members:
            counts[member.claim_category] = counts.get(member.claim_category, 0) + 1
        category_counts = tuple(sorted(counts.items()))
        all_administrative = all(c.claim_category == "ADMINISTRATIVE" for c in members)
        seeds.append(
            ConceptSeed(
                seed_id=f"S{idx:03d}",
                normalized_key=key,
                claim_ids=tuple(c.claim_id for c in members),
                claim_pks=tuple(c.claim_pk for c in members),
                claim_categories=categories,
                concept_keys=tuple(c.concept_key or "" for c in members),
                claims=tuple(
                    {
                        "claim_id": c.claim_id,
                        "claim_category": c.claim_category,
                        "claim_text": c.claim_text,
                        "concept_key": c.concept_key or "",
                        "source_language": c.source_language or "unknown",
                    }
                    for c in members
                ),
                category_counts=category_counts,
                all_administrative=all_administrative,
            )
        )
    return tuple(seeds)


def build_claim_snapshot(
    claims: Iterable[AtomicClaim],
    *,
    transcript_evidence: dict[str, list[dict[str, Any]]],
    relations: Iterable[ClaimRelation],
) -> tuple[dict[str, Any], str]:
    claim_rows = []
    for claim in sorted(claims, key=_claim_order_key):
        evidence = sorted(
            transcript_evidence.get(claim.claim_pk, []),
            key=lambda row: (row.get("segment_id") or "", int(row.get("start_char") or 0)),
        )
        claim_rows.append(
            {
                "claim_pk": claim.claim_pk,
                "claim_id": claim.claim_id,
                "claim_type": claim.claim_type,
                "claim_category": claim.claim_category,
                "claim_text": claim.claim_text,
                "source_language": claim.source_language,
                "concept_key": claim.concept_key,
                "claim_status": claim.claim_status,
                "speaker_role": claim.speaker_role,
                "speaker_label": claim.speaker_label,
                "evidence": evidence,
            }
        )
    relation_rows = [
        {
            "source_claim_pk": r.source_claim_pk,
            "target_claim_pk": r.target_claim_pk,
            "relation_type": r.relation_type,
        }
        for r in sorted(relations, key=lambda r: (r.source_claim_pk, r.target_claim_pk, r.relation_type))
    ]
    payload = {"claims": claim_rows, "relations": relation_rows}
    return payload, _json_hash(payload)


class OpenAIConceptGrouper:
    provider = "openai"

    def __init__(self, *, config: ConceptGroupingConfig, cache_dir: Path, client=None):
        self.config = config
        self.cache_dir = Path(cache_dir)
        self._client = client

    def _client_or_create(self):
        if self._client is not None:
            return self._client
        api_key = os.getenv(self.config.api_key_env)
        if not api_key:
            raise ConceptGroupingError(
                f"Missing {self.config.api_key_env}. Put the key in .env or export it in the shell."
            )
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover
            raise ConceptGroupingError("OpenAI Python package is not installed") from exc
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

    def _cache_path(self, lecture_id: str, key: str) -> Path:
        slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", lecture_id).strip("_") or "lecture"
        return self.cache_dir / f"{slug}_{key[:20]}.json"

    def _validate_payload(
        self,
        payload: dict[str, Any],
        *,
        seeds: tuple[ConceptSeed, ...],
        overlap_seed_pairs: tuple[tuple[str, str], ...],
    ) -> tuple[ConceptGroupCandidate, ...]:
        groups = payload.get("groups")
        if not isinstance(groups, list) or not groups:
            raise ConceptGroupingError("Concept grouper returned no groups")
        if len(groups) > self.config.max_groups:
            raise ConceptGroupingError(
                f"Concept grouper returned too many groups: {len(groups)} > {self.config.max_groups}"
            )
        seed_map = {seed.seed_id: seed for seed in seeds}
        seen: dict[str, int] = {}
        parsed: list[ConceptGroupCandidate] = []
        for idx, raw in enumerate(groups, start=1):
            if not isinstance(raw, dict):
                raise ConceptGroupingError(f"Concept group #{idx} is not an object")
            display = " ".join(str(raw.get("display_name", "")).split())
            klass = str(raw.get("concept_class", "")).strip().upper()
            seed_ids_raw = raw.get("seed_ids")
            if not display:
                raise ConceptGroupingError(f"Concept group #{idx} has empty display_name")
            if klass not in CONCEPT_CLASSES:
                raise ConceptGroupingError(f"Concept group #{idx} has invalid class={klass}")
            if not isinstance(seed_ids_raw, list) or not seed_ids_raw:
                raise ConceptGroupingError(f"Concept group #{idx} has no seed_ids")
            seed_ids: list[str] = []
            for seed_id in seed_ids_raw:
                sid = str(seed_id).strip()
                if sid not in seed_map:
                    raise ConceptGroupingError(f"Concept group #{idx} invented seed_id={sid}")
                if sid in seen:
                    raise ConceptGroupingError(f"Seed {sid} appears in multiple groups")
                seen[sid] = idx
                seed_ids.append(sid)
            group_seeds = [seed_map[sid] for sid in seed_ids]
            if group_seeds and all(seed.all_administrative for seed in group_seeds):
                if klass != "ADMINISTRATIVE":
                    raise ConceptGroupingError(
                        f"Purely administrative group #{idx} must be ADMINISTRATIVE, got {klass}"
                    )
            parsed.append(ConceptGroupCandidate(display, klass, tuple(seed_ids)))
        missing = sorted(set(seed_map) - set(seen))
        if missing:
            raise ConceptGroupingError(f"Concept grouper omitted seeds: {', '.join(missing)}")

        group_by_seed = {sid: i for i, group in enumerate(parsed) for sid in group.seed_ids}
        for left, right in overlap_seed_pairs:
            if group_by_seed[left] != group_by_seed[right]:
                raise ConceptGroupingError(
                    f"Overlap-duplicate seeds must be grouped together: {left}, {right}"
                )

        # Deterministic post-pass: exact duplicate normalized headings within the same
        # class are coalesced. This never changes membership semantics.
        merged: list[ConceptGroupCandidate] = []
        index_by_key: dict[tuple[str, str], int] = {}
        for group in parsed:
            key = (group.concept_class, normalize_concept_key(group.display_name))
            if key in index_by_key:
                i = index_by_key[key]
                prior = merged[i]
                merged[i] = ConceptGroupCandidate(
                    prior.display_name,
                    prior.concept_class,
                    prior.seed_ids + group.seed_ids,
                )
            else:
                index_by_key[key] = len(merged)
                merged.append(group)
        return tuple(merged)

    def group(
        self,
        *,
        lecture_id: str,
        claim_run_pk: str,
        claim_snapshot_sha256: str,
        seeds: tuple[ConceptSeed, ...],
        overlap_seed_pairs: tuple[tuple[str, str], ...],
    ) -> ConceptGroupingBackendResult:
        request_payload = {
            "contract_version": CONCEPT_GROUPING_CONTRACT_VERSION,
            "grouper_version": CONCEPT_GROUPER_VERSION,
            "prompt_version": self.config.prompt_version,
            "lecture_id": lecture_id,
            "claim_run_pk": claim_run_pk,
            "claim_snapshot_sha256": claim_snapshot_sha256,
            "seed_clusters": [seed.prompt_payload() for seed in seeds],
            "overlap_duplicate_seed_pairs": [list(pair) for pair in overlap_seed_pairs],
        }
        key_material = {
            "model": self.config.model,
            "reasoning_effort": self.config.reasoning_effort,
            "prompt_sha256": PROMPT_SHA256,
            "output_schema_sha256": OUTPUT_SCHEMA_SHA256,
            "request": request_payload,
        }
        cache_key = _json_hash(key_material)
        cache_path = self._cache_path(lecture_id, cache_key)
        if self.config.cache_enabled and cache_path.is_file():
            try:
                body = json.loads(cache_path.read_text(encoding="utf-8"))
                if body.get("cache_key") == cache_key:
                    groups = self._validate_payload(
                        body.get("response", {}), seeds=seeds, overlap_seed_pairs=overlap_seed_pairs
                    )
                    usage = body.get("usage") or {}
                    return ConceptGroupingBackendResult(
                        groups=groups,
                        model=str(body.get("model", self.config.model)),
                        prompt_version=str(body.get("prompt_version", self.config.prompt_version)),
                        cache_key=cache_key,
                        cache_path=cache_path,
                        cache_hit=True,
                        request_id=body.get("request_id"),
                        input_tokens=usage.get("input_tokens"),
                        output_tokens=usage.get("output_tokens"),
                        estimated_cost_usd=0.0,
                        cached_source_estimated_cost_usd=body.get("estimated_cost_usd"),
                    )
            except (OSError, ValueError, json.JSONDecodeError, ConceptGroupingError):
                pass

        client = self._client_or_create()
        input_json = "INPUT_JSON:\n" + json.dumps(request_payload, ensure_ascii=False, separators=(",", ":"))
        started = time.monotonic()
        try:
            response = client.responses.create(
                model=self.config.model,
                store=False,
                reasoning={"effort": self.config.reasoning_effort},
                instructions=_PROMPT,
                input=[{"role": "user", "content": [{"type": "input_text", "text": input_json}]}],
                text={
                    "verbosity": "low",
                    "format": {
                        "type": "json_schema",
                        "name": "lecture_concept_grouping",
                        "description": "A complete partition of deterministic claim seeds into normalized note concepts.",
                        "strict": True,
                        "schema": _OUTPUT_SCHEMA,
                    },
                },
            )
        except Exception as exc:
            raise ConceptGroupingError(f"OpenAI concept grouping failed: {exc}") from exc
        _ = time.monotonic() - started
        raw = getattr(response, "output_text", None)
        if not isinstance(raw, str) or not raw.strip():
            raise ConceptGroupingError("OpenAI concept grouping returned no output_text")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ConceptGroupingError("OpenAI concept grouping returned invalid JSON") from exc
        groups = self._validate_payload(parsed, seeds=seeds, overlap_seed_pairs=overlap_seed_pairs)
        input_tokens, output_tokens = self._usage(response)
        estimated_cost = self._estimate_cost(input_tokens, output_tokens)
        request_id = getattr(response, "_request_id", None) or getattr(response, "id", None)
        request_id = str(request_id) if request_id else None
        if self.config.cache_enabled:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            body = {
                "schema_version": "stage831-concept-group-cache-v2",
                "cache_key": cache_key,
                "contract_version": CONCEPT_GROUPING_CONTRACT_VERSION,
                "grouper_version": CONCEPT_GROUPER_VERSION,
                "prompt_version": self.config.prompt_version,
                "prompt_sha256": PROMPT_SHA256,
                "output_schema_sha256": OUTPUT_SCHEMA_SHA256,
                "model": self.config.model,
                "response": parsed,
                "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens},
                "estimated_cost_usd": estimated_cost,
                "request_id": request_id,
            }
            temp = cache_path.with_suffix(cache_path.suffix + ".tmp")
            temp.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            temp.replace(cache_path)
        return ConceptGroupingBackendResult(
            groups=groups,
            model=self.config.model,
            prompt_version=self.config.prompt_version,
            cache_key=cache_key,
            cache_path=cache_path,
            cache_hit=False,
            request_id=request_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd=estimated_cost,
        )


class ConceptGroupingProcessor:
    def __init__(
        self,
        *,
        repository: LectureVaultRepository,
        config: ConceptGroupingConfig,
        backend: OpenAIConceptGrouper,
        output_root: Path,
    ):
        self.repository = repository
        self.config = config
        self.backend = backend
        self.output_root = Path(output_root)

    def _transcript_evidence_snapshot(self, claims: Iterable[AtomicClaim]) -> dict[str, list[dict[str, Any]]]:
        result: dict[str, list[dict[str, Any]]] = {}
        for claim in claims:
            rows = []
            for ev in self.repository.list_claim_evidence_spans(claim.claim_pk):
                if ev.source_type != "CANONICAL_TRANSCRIPT" or ev.evidence_role != "CLAIM_SUPPORT":
                    continue
                rows.append(
                    {
                        "segment_id": ev.segment_id,
                        "start_char": ev.start_char,
                        "end_char": ev.end_char,
                        "excerpt": ev.excerpt,
                        "source_sha256": ev.source_sha256,
                    }
                )
            if not rows:
                raise ConceptGroupingError(f"Claim has no Canonical CLAIM_SUPPORT: {claim.claim_id}")
            result[claim.claim_pk] = rows
        return result

    @staticmethod
    def _seed_pairs_for_overlap(
        seeds: tuple[ConceptSeed, ...], relations: Iterable[ClaimRelation]
    ) -> tuple[tuple[str, str], ...]:
        seed_by_claim = {pk: seed.seed_id for seed in seeds for pk in seed.claim_pks}
        pairs: set[tuple[str, str]] = set()
        for relation in relations:
            if relation.relation_type != "OVERLAP_DUPLICATE_OF":
                continue
            left = seed_by_claim[relation.source_claim_pk]
            right = seed_by_claim[relation.target_claim_pk]
            if left == right:
                continue
            pairs.add(tuple(sorted((left, right))))
        return tuple(sorted(pairs))

    @staticmethod
    def _concept_ids(groups: list[tuple[ConceptGroupCandidate, list[AtomicClaim]]]) -> list[str]:
        counts: dict[str, int] = {}
        ids: list[str] = []
        for group, _ in groups:
            base = f"{group.concept_class}_{_slug_upper(group.display_name)}"[:120].rstrip("_")
            n = counts.get(base, 0) + 1
            counts[base] = n
            ids.append(base if n == 1 else f"{base}_{n}")
        return ids

    def _artifact_path(self, lecture_id: str, grouping_run_pk: str) -> Path:
        return self.output_root / lecture_id / grouping_run_pk / "concept_groups.json"

    def _reuse_report(self, *, lecture_id: str, run, artifact_path: Path) -> ConceptGroupingReport:
        if not artifact_path.is_file():
            raise ConceptGroupingError(f"Completed grouping artifact is missing: {artifact_path}")
        actual_sha = _sha256_file(artifact_path)
        if not run.artifact_sha256 or actual_sha != run.artifact_sha256:
            raise ConceptGroupingError("Completed grouping artifact SHA-256 mismatch")
        payload = json.loads(artifact_path.read_text(encoding="utf-8"))
        summary = payload.get("summary") or {}
        usage = payload.get("usage") or {}
        return ConceptGroupingReport(
            lecture_id=lecture_id,
            lecture_pk=run.lecture_pk,
            claim_run_pk=run.claim_run_pk,
            grouping_run_pk=run.grouping_run_pk,
            contract_version=run.contract_version,
            grouper_version=run.grouper_version,
            model=str(payload.get("model", self.config.model)),
            prompt_version=str(payload.get("prompt_version", self.config.prompt_version)),
            input_hash=run.input_hash,
            claim_snapshot_sha256=run.claim_snapshot_sha256,
            group_count=int(summary.get("group_count", 0)),
            membership_count=int(summary.get("membership_count", 0)),
            academic_count=int(summary.get("academic_count", 0)),
            lab_procedure_count=int(summary.get("lab_procedure_count", 0)),
            administrative_count=int(summary.get("administrative_count", 0)),
            other_count=int(summary.get("other_count", 0)),
            provider_call_count=0,
            input_tokens=0,
            output_tokens=0,
            estimated_cost_usd=0.0,
            reused=True,
            artifact_path=artifact_path,
            artifact_sha256=actual_sha,
            source_provider_call_count=int(summary.get("provider_call_count", 0)),
            source_input_tokens=usage.get("input_tokens"),
            source_output_tokens=usage.get("output_tokens"),
            source_estimated_cost_usd=usage.get("estimated_cost_usd"),
        )

    def group(self, *, lecture_id: str, claim_run_pk: str) -> ConceptGroupingReport:
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise ConceptGroupingError(f"Lecture not found: {lecture_id}")
        claim_run = self.repository.get_claim_extraction_run(claim_run_pk)
        if claim_run is None:
            raise ConceptGroupingError(f"Claim extraction run not found: {claim_run_pk}")
        if claim_run.lecture_pk != lecture.lecture_pk:
            raise ConceptGroupingError("Claim extraction run belongs to a different lecture")
        if claim_run.status != "COMPLETED":
            raise ConceptGroupingError("Concept grouping requires a COMPLETED claim extraction run")
        claims = tuple(self.repository.list_atomic_claims(claim_run_pk))
        if not claims:
            raise ConceptGroupingError("Claim extraction run contains no atomic claims")
        relations = tuple(self.repository.list_claim_relations(claim_run_pk))
        evidence = self._transcript_evidence_snapshot(claims)
        snapshot_payload, snapshot_sha = build_claim_snapshot(
            claims, transcript_evidence=evidence, relations=relations
        )
        seeds = build_concept_seeds(claims)
        overlap_pairs = self._seed_pairs_for_overlap(seeds, relations)
        input_payload = {
            "claim_run_pk": claim_run_pk,
            "claim_snapshot_sha256": snapshot_sha,
            "model": self.config.model,
            "reasoning_effort": self.config.reasoning_effort,
            "prompt_version": self.config.prompt_version,
            "prompt_sha256": PROMPT_SHA256,
            "output_schema_sha256": OUTPUT_SCHEMA_SHA256,
            "seed_algorithm": CONCEPT_GROUPER_VERSION,
            "seeds": [seed.prompt_payload() for seed in seeds],
            "overlap_seed_pairs": [list(p) for p in overlap_pairs],
        }
        input_hash = _json_hash(input_payload)
        run, reused = self.repository.create_concept_grouping_run(
            lecture_pk=lecture.lecture_pk,
            claim_run_pk=claim_run_pk,
            claim_snapshot_sha256=snapshot_sha,
            contract_version=CONCEPT_GROUPING_CONTRACT_VERSION,
            grouper_version=CONCEPT_GROUPER_VERSION,
            prompt_version=self.config.prompt_version,
            input_hash=input_hash,
        )
        artifact_path = self._artifact_path(lecture_id, run.grouping_run_pk)
        if reused and run.status == "COMPLETED":
            return self._reuse_report(lecture_id=lecture_id, run=run, artifact_path=artifact_path)
        if reused and run.status != "PREPARED":
            raise ConceptGroupingError(f"Existing grouping run is not reusable: status={run.status}")

        backend_result = self.backend.group(
            lecture_id=lecture_id,
            claim_run_pk=claim_run_pk,
            claim_snapshot_sha256=snapshot_sha,
            seeds=seeds,
            overlap_seed_pairs=overlap_pairs,
        )
        seed_by_id = {seed.seed_id: seed for seed in seeds}
        claim_by_pk = {claim.claim_pk: claim for claim in claims}
        materialized: list[tuple[ConceptGroupCandidate, list[AtomicClaim]]] = []
        for candidate in backend_result.groups:
            members = [
                claim_by_pk[pk]
                for sid in candidate.seed_ids
                for pk in seed_by_id[sid].claim_pks
            ]
            members.sort(key=_claim_order_key)
            materialized.append((candidate, members))
        materialized.sort(key=lambda item: min(_claim_order_key(c) for c in item[1]))
        concept_ids = self._concept_ids(materialized)

        stored_groups: list[StoredConceptGroup] = []
        for sort_order, ((candidate, members), concept_id) in enumerate(zip(materialized, concept_ids), start=1):
            group_row = self.repository.create_concept_group(
                grouping_run_pk=run.grouping_run_pk,
                concept_id=concept_id,
                display_name=candidate.display_name,
                normalized_name=normalize_concept_key(candidate.display_name),
                concept_class=candidate.concept_class,
                sort_order=sort_order,
            )
            for member_order, claim in enumerate(members, start=1):
                self.repository.add_concept_group_membership(
                    grouping_run_pk=run.grouping_run_pk,
                    concept_pk=group_row.concept_pk,
                    claim_pk=claim.claim_pk,
                    member_order=member_order,
                )
            stored_groups.append(
                StoredConceptGroup(
                    concept_pk=group_row.concept_pk,
                    concept_id=group_row.concept_id,
                    display_name=group_row.display_name,
                    concept_class=group_row.concept_class,
                    sort_order=group_row.sort_order,
                    claim_ids=tuple(c.claim_id for c in members),
                )
            )

        model_output_hash = _json_hash([asdict(group) for group in backend_result.groups])
        model_run = self.repository.create_model_run(
            lecture_pk=lecture.lecture_pk,
            stage="STAGE8_CONCEPT_GROUPING",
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
            input_tokens=backend_result.input_tokens,
            output_tokens=backend_result.output_tokens,
            estimated_cost=float(backend_result.estimated_cost_usd or 0.0),
            pricing_version=self.config.pricing_version,
        )

        counts = {klass: sum(g.concept_class == klass for g in stored_groups) for klass in CONCEPT_CLASSES}
        artifact_payload = {
            "schema_version": CONCEPT_ARTIFACT_SCHEMA,
            "artifact_kind": CONCEPT_ARTIFACT_TYPE,
            "lecture_id": lecture_id,
            "lecture_pk": lecture.lecture_pk,
            "claim_run_pk": claim_run_pk,
            "grouping_run_pk": run.grouping_run_pk,
            "claim_snapshot_sha256": snapshot_sha,
            "contract_version": CONCEPT_GROUPING_CONTRACT_VERSION,
            "grouper_version": CONCEPT_GROUPER_VERSION,
            "prompt_version": self.config.prompt_version,
            "prompt_sha256": PROMPT_SHA256,
            "output_schema_sha256": OUTPUT_SCHEMA_SHA256,
            "model": self.config.model,
            "input_hash": input_hash,
            "summary": {
                "claim_count": len(claims),
                "seed_count": len(seeds),
                "group_count": len(stored_groups),
                "membership_count": sum(len(g.claim_ids) for g in stored_groups),
                "academic_count": counts["ACADEMIC"],
                "lab_procedure_count": counts["LAB_PROCEDURE"],
                "administrative_count": counts["ADMINISTRATIVE"],
                "other_count": counts["OTHER"],
                "provider_call_count": 0 if backend_result.cache_hit else 1,
                "cache_hit": backend_result.cache_hit,
            },
            "usage": {
                "input_tokens": backend_result.input_tokens,
                "output_tokens": backend_result.output_tokens,
                "estimated_cost_usd": backend_result.estimated_cost_usd,
                "cached_source_estimated_cost_usd": backend_result.cached_source_estimated_cost_usd,
                "pricing_version": self.config.pricing_version,
            },
            "claim_snapshot": snapshot_payload,
            "seeds": [asdict(seed) for seed in seeds],
            "overlap_duplicate_seed_pairs": [list(pair) for pair in overlap_pairs],
            "groups": [asdict(group) for group in stored_groups],
        }
        artifact_path.parent.mkdir(parents=True, exist_ok=True)
        temp = artifact_path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(artifact_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(artifact_path)
        artifact_sha = _sha256_file(artifact_path)
        self.repository.create_artifact(
            lecture_pk=lecture.lecture_pk,
            artifact_type=CONCEPT_ARTIFACT_TYPE,
            file_path=artifact_path,
            schema_version=CONCEPT_ARTIFACT_SCHEMA,
            sha256=artifact_sha,
            producer="LectureVault",
            producer_version=CONCEPT_GROUPER_VERSION,
        )
        run = self.repository.finalize_concept_grouping_run(
            grouping_run_pk=run.grouping_run_pk,
            model_run_pk=model_run.model_run_pk,
            artifact_path=artifact_path,
            artifact_sha256=artifact_sha,
        )
        return ConceptGroupingReport(
            lecture_id=lecture_id,
            lecture_pk=lecture.lecture_pk,
            claim_run_pk=claim_run_pk,
            grouping_run_pk=run.grouping_run_pk,
            contract_version=run.contract_version,
            grouper_version=run.grouper_version,
            model=self.config.model,
            prompt_version=self.config.prompt_version,
            input_hash=input_hash,
            claim_snapshot_sha256=snapshot_sha,
            group_count=len(stored_groups),
            membership_count=sum(len(g.claim_ids) for g in stored_groups),
            academic_count=counts["ACADEMIC"],
            lab_procedure_count=counts["LAB_PROCEDURE"],
            administrative_count=counts["ADMINISTRATIVE"],
            other_count=counts["OTHER"],
            provider_call_count=0 if backend_result.cache_hit else 1,
            input_tokens=backend_result.input_tokens,
            output_tokens=backend_result.output_tokens,
            estimated_cost_usd=backend_result.estimated_cost_usd,
            reused=False,
            artifact_path=artifact_path,
            artifact_sha256=artifact_sha,
        )
