from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
import hashlib
import json
import os
import re
import tempfile
import unicodedata

from lecturevault.config import ConceptGraphConfig
from lecturevault.db.repository import LectureVaultRepository

GRAPH_CONTRACT_VERSION = "stage1121-concept-knowledge-graph-v2"
GRAPH_EXTRACTOR_VERSION = "stage1121-grounded-relations-v2"
GRAPH_PROMPT_VERSION = "stage1121-grounded-relations-v2"
GRAPH_CACHE_SCHEMA = "stage1121-concept-graph-cache-v2"
GRAPH_ARTIFACT_SCHEMA = "stage1121-concept-graph-v2"

RELATION_TYPES = ("PART_OF", "EXAMPLE_OF", "USED_FOR", "EVALUATES", "CONTRASTS_WITH")


class ConceptGraphError(RuntimeError):
    pass


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _json_hash(value: Any) -> str:
    return _sha256_bytes(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def _write_json(path: Path, payload: Any) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush(); os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return _sha256_bytes(data)


def _write_text(path: Path, text: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (text.rstrip() + "\n").encode("utf-8")
    path.write_bytes(data)
    return _sha256_bytes(data)


def normalize_concept_name(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold().strip()
    text = re.sub(r"[^0-9a-z가-힣]+", " ", text)
    return " ".join(text.split())


def concept_note_slug(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).strip()
    text = re.sub(r'[<>:"/\\|?*]+', " - ", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    return text[:120] or "Concept"


@dataclass(frozen=True)
class GraphClaimInput:
    alias: str
    claim_pk: str
    claim_id: str
    claim_text: str
    concept_alias: str
    evidence_pks: tuple[str, ...]
    evidence_excerpts: tuple[str, ...]

    def prompt_payload(self) -> dict[str, Any]:
        return {
            "claim_id": self.alias,
            "concept_id": self.concept_alias,
            "claim_text": self.claim_text,
            "canonical_evidence": list(self.evidence_excerpts),
        }


@dataclass(frozen=True)
class GraphConceptInput:
    alias: str
    section_pk: str
    concept_pk: str
    concept_id: str
    canonical_name_en: str
    canonical_name_ko: str
    knowledge_concept_pk: str

    def prompt_payload(self) -> dict[str, str]:
        return {
            "concept_id": self.alias,
            "name_en": self.canonical_name_en,
            "name_ko": self.canonical_name_ko,
        }


@dataclass(frozen=True)
class RelationDecision:
    source_alias: str
    relation_type: str
    target_alias: str
    evidence_claim_aliases: tuple[str, ...]
    rationale: str


@dataclass(frozen=True)
class RelationBackendResult:
    relations: tuple[RelationDecision, ...]
    model: str
    prompt_version: str
    cache_hit: bool
    provider_call_count: int
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    request_ids: tuple[str, ...] = ()
    cached_source_provider_call_count: int | None = None
    cached_source_input_tokens: int | None = None
    cached_source_output_tokens: int | None = None
    cached_source_estimated_cost_usd: float | None = None


class RelationBackend(Protocol):
    def extract(self, *, lecture_id: str, concepts: tuple[GraphConceptInput, ...], claims: tuple[GraphClaimInput, ...]) -> RelationBackendResult: ...


_COMPARISON_META_TOPIC_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bcomparison(?:s)?\b",
        r"\bcompare(?:d|s|ing)?\b",
        r"\bversus\b",
        r"\bvs\.?\b",
        r"\bcontrast(?:s|ed|ing)?\b",
        r"\bdifference(?:s)?\b",
        r"\bsimilarit(?:y|ies)\b",
    )
)


def _is_comparison_meta_topic(concept: GraphConceptInput) -> bool:
    """Return True for a topic node that names a comparison rather than an operand.

    This intentionally targets only obvious meta-comparison labels. It must not reject
    legitimate domain entities such as "Apple Stock Decomposition" or example nodes.
    """
    text = unicodedata.normalize("NFKC", concept.canonical_name_en).strip()
    return any(pattern.search(text) for pattern in _COMPARISON_META_TOPIC_PATTERNS)


def _endpoint_semantics_allow(*, relation_type: str, source: GraphConceptInput, target: GraphConceptInput) -> bool:
    """Precision-first deterministic endpoint guard.

    A meta-topic like "Quadratic and Linear Model Comparison" cannot itself be one
    side of CONTRASTS_WITH; the operands must be the compared entities. If the proper
    operand concept is absent from the supplied registry, the edge is omitted rather
    than inventing a new concept.
    """
    if relation_type == "CONTRASTS_WITH":
        return not (_is_comparison_meta_topic(source) or _is_comparison_meta_topic(target))
    return True


_OUTPUT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "relations": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "source_id": {"type": "string"},
                    "relation_type": {"type": "string", "enum": list(RELATION_TYPES)},
                    "target_id": {"type": "string"},
                    "evidence_claim_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                    "rationale": {"type": "string"},
                },
                "required": ["source_id", "relation_type", "target_id", "evidence_claim_ids", "rationale"],
            },
        }
    },
    "required": ["relations"],
}

_PROMPT = """You extract a SMALL, HIGH-PRECISION concept knowledge graph from ONE verified university lecture.

RULES
1. Use only the supplied verified concepts and SUPPORTED lecture claims/canonical evidence.
2. Every relation must be directly supported by at least one supplied claim. General world knowledge is not evidence.
3. Never create a relation just because two concepts occur in the same lecture.
4. Do not output generic RELATED_TO. The only allowed relation types are:
   PART_OF: source is a component/subpart of target.
   EXAMPLE_OF: source is an example/instance of target.
   USED_FOR: source is explicitly used for target purpose/task.
   EVALUATES: source explicitly evaluates/measures target.
   CONTRASTS_WITH: the lecture explicitly compares/contrasts source and target.
5. Prefer no edge over a weak or inferred edge. Precision is more important than recall.
6. HOLD/non-academic concepts are not supplied and must not be invented.
7. evidence_claim_ids must contain only supplied claim aliases and must genuinely support the edge.
8. The supporting claim must belong to the source or target concept.
9. Relation endpoints must be the actual semantic subject/object of the supported proposition, not a topic that merely discusses them.
   In particular, a node named like "X and Y Comparison", "X vs Y", or another comparison/contrast topic MUST NOT be used as one operand of CONTRASTS_WITH.
   CONTRASTS_WITH requires the two compared entities themselves as endpoints.
   If a proper endpoint concept is not supplied, OMIT the edge; never invent a concept.
10. Do not infer transitive edges. If A PART_OF B and B PART_OF C, do not add A PART_OF C unless explicitly supported.
11. Keep rationale short and evidence-focused. Do not expose chain-of-thought.
12. Return only the structured response.
"""
PROMPT_SHA256 = _sha256_bytes(_PROMPT.encode("utf-8"))
OUTPUT_SCHEMA_SHA256 = _json_hash(_OUTPUT_SCHEMA)


def validate_relation_payload(payload: dict[str, Any], *, concepts: tuple[GraphConceptInput, ...], claims: tuple[GraphClaimInput, ...], max_relations: int) -> tuple[RelationDecision, ...]:
    if not isinstance(payload, dict) or not isinstance(payload.get("relations"), list):
        raise ConceptGraphError("Relation response must contain a relations array")
    concept_by_alias = {x.alias: x for x in concepts}
    claim_by_alias = {x.alias: x for x in claims}
    raw = payload["relations"]
    if len(raw) > max_relations:
        raise ConceptGraphError(f"Relation response exceeds max_relations={max_relations}")
    out: list[RelationDecision] = []
    seen: set[tuple[str, str, str]] = set()
    for i, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise ConceptGraphError(f"relations[{i}] must be an object")
        source = str(item.get("source_id", "")).strip()
        target = str(item.get("target_id", "")).strip()
        relation = str(item.get("relation_type", "")).strip().upper()
        if source not in concept_by_alias or target not in concept_by_alias:
            raise ConceptGraphError(f"relations[{i}] references unknown concept")
        if source == target:
            raise ConceptGraphError("Self-relations are not allowed")
        if relation not in RELATION_TYPES:
            raise ConceptGraphError(f"Unsupported relation_type={relation}")
        if not _endpoint_semantics_allow(
            relation_type=relation,
            source=concept_by_alias[source],
            target=concept_by_alias[target],
        ):
            # Precision-first policy: an obvious meta-topic endpoint is not a valid
            # relation operand. Drop only this edge instead of failing the graph run.
            continue
        evidence = item.get("evidence_claim_ids")
        if not isinstance(evidence, list) or not evidence:
            raise ConceptGraphError("Every relation requires evidence_claim_ids")
        clean: list[str] = []
        invalid_evidence: list[str] = []
        allowed_sections = {
            concept_by_alias[source].section_pk,
            concept_by_alias[target].section_pk,
        }

        for alias in evidence:
            alias = str(alias).strip()
            claim = claim_by_alias.get(alias)
            if claim is None:
                raise ConceptGraphError(
                    f"Unknown evidence claim alias={alias}"
                )

            claim_concept = concept_by_alias[claim.concept_alias]

            if claim_concept.section_pk not in allowed_sections:
                invalid_evidence.append(alias)
                continue

            if alias not in clean:
                clean.append(alias)

        if invalid_evidence:
            import logging

            logging.getLogger(__name__).warning(
                "Rejected ungrounded concept relation: "
                "source=%s relation=%s target=%s "
                "invalid_evidence=%s",
                source,
                relation,
                target,
                invalid_evidence,
            )
            continue
        key = (source, relation, target)
        if key in seen:
            raise ConceptGraphError(f"Duplicate relation={key}")
        seen.add(key)
        rationale = " ".join(str(item.get("rationale", "")).split())
        if not rationale:
            raise ConceptGraphError("Every relation requires a rationale")
        if len(rationale) > 500:
            raise ConceptGraphError("Relation rationale exceeds 500 characters")
        out.append(RelationDecision(source, relation, target, tuple(clean), rationale))
    return tuple(out)


class OpenAIRelationExtractor:
    provider = "openai"

    def __init__(self, *, config: ConceptGraphConfig, cache_dir: Path, client=None):
        self.config = config
        self.cache_dir = Path(cache_dir)
        self._client = client

    def _client_or_create(self):
        if self._client is not None:
            return self._client
        api_key = os.getenv(self.config.api_key_env)
        if not api_key:
            raise ConceptGraphError(f"Missing {self.config.api_key_env}")
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise ConceptGraphError("OpenAI Python package is not installed") from exc
        self._client = OpenAI(api_key=api_key, timeout=self.config.timeout_sec, max_retries=self.config.max_retries)
        return self._client

    @staticmethod
    def _usage(response):
        usage = getattr(response, "usage", None)
        if usage is None:
            return None, None
        return getattr(usage, "input_tokens", None), getattr(usage, "output_tokens", None)

    def extract(self, *, lecture_id: str, concepts: tuple[GraphConceptInput, ...], claims: tuple[GraphClaimInput, ...]) -> RelationBackendResult:
        request_payload = {
            "cache_schema": GRAPH_CACHE_SCHEMA,
            "model": self.config.model,
            "reasoning_effort": self.config.reasoning_effort,
            "prompt_version": GRAPH_PROMPT_VERSION,
            "prompt_sha256": PROMPT_SHA256,
            "output_schema_sha256": OUTPUT_SCHEMA_SHA256,
            "lecture_id": lecture_id,
            "concepts": [x.prompt_payload() for x in concepts],
            "claims": [x.prompt_payload() for x in claims],
        }
        cache_key = _json_hash(request_payload)
        cache_path = self.cache_dir / f"{cache_key}.json"
        if self.config.cache_enabled and cache_path.is_file():
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            relations = validate_relation_payload(cached["response"], concepts=concepts, claims=claims, max_relations=self.config.max_relations)
            src = cached.get("usage", {})
            return RelationBackendResult(relations, self.config.model, GRAPH_PROMPT_VERSION, True, 0, 0, 0, 0.0, (), src.get("provider_call_count"), src.get("input_tokens"), src.get("output_tokens"), src.get("estimated_cost_usd"))

        client = self._client_or_create()
        user = json.dumps({"LECTURE_ID": lecture_id, "CONCEPTS": request_payload["concepts"], "CLAIMS": request_payload["claims"]}, ensure_ascii=False)
        try:
            response = client.responses.create(
                model=self.config.model,
                reasoning={"effort": self.config.reasoning_effort},
                input=[{"role": "system", "content": _PROMPT}, {"role": "user", "content": user}],
                text={"format": {"type": "json_schema", "name": "concept_relations", "strict": True, "schema": _OUTPUT_SCHEMA}},
            )
        except Exception as exc:
            raise ConceptGraphError(f"OpenAI concept relation request failed: {exc}") from exc
        text = getattr(response, "output_text", None)
        if not isinstance(text, str) or not text.strip():
            raise ConceptGraphError("OpenAI concept relation response contained no output_text")
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ConceptGraphError("OpenAI concept relation output was not valid JSON") from exc
        relations = validate_relation_payload(payload, concepts=concepts, claims=claims, max_relations=self.config.max_relations)
        input_tokens, output_tokens = self._usage(response)
        cost = ((input_tokens or 0) * self.config.input_price_per_million_usd + (output_tokens or 0) * self.config.output_price_per_million_usd) / 1_000_000
        req_id = getattr(response, "id", None)
        if self.config.cache_enabled:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            _write_json(cache_path, {"request": request_payload, "response": payload, "usage": {"provider_call_count": 1, "input_tokens": input_tokens, "output_tokens": output_tokens, "estimated_cost_usd": cost}})
        return RelationBackendResult(relations, self.config.model, GRAPH_PROMPT_VERSION, False, 1, input_tokens, output_tokens, cost, (str(req_id),) if req_id else ())


@dataclass(frozen=True)
class ConceptGraphReport:
    graph_run_pk: str
    lecture_id: str
    knowledge_concept_count: int
    mention_count: int
    relation_count: int
    provider_call_count: int
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    reused: bool
    artifact_path: Path
    artifact_sha256: str
    report_path: Path
    report_sha256: str


class ConceptGraphBuilder:
    def __init__(self, *, repository: LectureVaultRepository, config: ConceptGraphConfig, backend: RelationBackend | None = None, output_root: Path = Path("data/concept_graph"), cache_root: Path = Path("data/cache/concept_graph")):
        self.repository = repository
        self.config = config
        self.backend = backend or OpenAIRelationExtractor(config=config, cache_dir=cache_root)
        self.output_root = Path(output_root)

    def _claim_overrides(self, resolution_run_pk: str) -> dict[str, str]:
        resolutions = {r.resolution_pk: r for r in self.repository.list_verification_resolutions(resolution_run_pk) if r.approval_state == "APPLIED" and r.action == "REVISE_CLAIM_TO_EVIDENCE"}
        out: dict[str, str] = {}
        for ov in self.repository.list_verification_resolution_overrides(resolution_run_pk):
            if ov.resolution_pk in resolutions and ov.replacement_text:
                out[ov.original_target_pk] = ov.replacement_text
        return out

    def build(self, *, lecture_id: str, resolution_run_pk: str) -> ConceptGraphReport:
        rr = self.repository.get_verification_resolution_run(resolution_run_pk)
        if rr is None or rr.status != "COMPLETED" or not rr.resolved_note_run_pk or not rr.targeted_verification_run_pk:
            raise ConceptGraphError("Stage 11.2 requires a completed Stage 10.3 resolution run")
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None or lecture.lecture_pk != rr.lecture_pk:
            raise ConceptGraphError("Lecture does not match resolution run")
        note_run = self.repository.get_note_generation_run(rr.resolved_note_run_pk)
        verification_run = self.repository.get_verification_run(rr.targeted_verification_run_pk)
        if note_run is None or verification_run is None:
            raise ConceptGraphError("Resolved note / targeted verification provenance is missing")
        if verification_run.note_run_pk != note_run.note_run_pk:
            raise ConceptGraphError("Targeted verification does not verify resolved note")
        if not rr.artifact_path or not rr.artifact_sha256 or _sha256_file(Path(rr.artifact_path)).lower() != rr.artifact_sha256.lower():
            raise ConceptGraphError("Resolution artifact provenance mismatch")
        resolution_payload = json.loads(Path(rr.artifact_path).read_text(encoding="utf-8"))
        held = set(resolution_payload.get("effective_held_section_pks") or [])

        sections = [s for s in self.repository.list_note_concept_sections(note_run.note_run_pk) if s.concept_class == "ACADEMIC" and s.section_pk not in held]
        results = self.repository.list_verification_results(verification_run.verification_run_pk)
        supported_claim_pks = {r.target_pk for r in results if r.dimension == "CLAIM_GROUNDING" and r.verdict == "SUPPORTED" and r.target_type == "ATOMIC_CLAIM"}
        memberships = self.repository.list_concept_group_memberships(note_run.grouping_run_pk)
        claims = {c.claim_pk: c for c in self.repository.list_atomic_claims(note_run.claim_run_pk)}
        evidence_by_claim: dict[str, list[Any]] = {}
        for claim_pk in supported_claim_pks:
            evidence_by_claim[claim_pk] = [e for e in self.repository.list_claim_evidence_spans(claim_pk) if e.source_type == "CANONICAL_TRANSCRIPT" and e.evidence_role == "CLAIM_SUPPORT"]
        members_by_concept: dict[str, list[str]] = {}
        for m in memberships:
            members_by_concept.setdefault(m.concept_pk, []).append(m.claim_pk)

        source_snapshot = {
            "resolution_run_pk": resolution_run_pk,
            "resolution_artifact_sha256": rr.artifact_sha256,
            "resolved_note_run_pk": note_run.note_run_pk,
            "resolved_note_artifact_sha256": note_run.artifact_sha256,
            "verification_run_pk": verification_run.verification_run_pk,
            "verification_report_sha256": verification_run.report_sha256,
            "academic_ready_sections": [(s.concept_id, s.display_name_en, s.display_name_ko) for s in sections],
            "contract_version": GRAPH_CONTRACT_VERSION,
            "extractor_version": GRAPH_EXTRACTOR_VERSION,
            "prompt_version": GRAPH_PROMPT_VERSION,
        }
        input_hash = _json_hash(source_snapshot)
        graph_run, reused = self.repository.create_concept_graph_run(
            lecture_pk=lecture.lecture_pk, resolution_run_pk=resolution_run_pk, resolved_note_run_pk=note_run.note_run_pk,
            verification_run_pk=verification_run.verification_run_pk, contract_version=GRAPH_CONTRACT_VERSION,
            extractor_version=GRAPH_EXTRACTOR_VERSION, input_hash=input_hash, provider=self.config.provider,
            model=self.config.model, reasoning_effort=self.config.reasoning_effort, prompt_version=GRAPH_PROMPT_VERSION,
            prompt_sha256=PROMPT_SHA256, output_schema_sha256=OUTPUT_SCHEMA_SHA256,
        )
        if reused and graph_run.status == "COMPLETED":
            return ConceptGraphReport(graph_run.graph_run_pk, lecture_id, len(self.repository.list_knowledge_concept_mentions(graph_run_pk=graph_run.graph_run_pk)), len(self.repository.list_knowledge_concept_mentions(graph_run_pk=graph_run.graph_run_pk)), len(self.repository.list_knowledge_relations(graph_run.graph_run_pk)), 0, 0, 0, 0.0, True, Path(graph_run.artifact_path), graph_run.artifact_sha256, Path(graph_run.report_path), graph_run.report_sha256)

        graph_concepts: list[GraphConceptInput] = []
        for i, section in enumerate(sorted(sections, key=lambda s: s.section_order), start=1):
            stable = self.repository.get_or_create_knowledge_concept(
                canonical_name_en=section.display_name_en,
                canonical_name_ko=section.display_name_ko,
                normalized_name=normalize_concept_name(section.display_name_en),
                concept_kind="ACADEMIC",
                preferred_slug=concept_note_slug(section.display_name_en),
            )
            self.repository.add_knowledge_concept_alias(stable.knowledge_concept_pk, section.display_name_en, "en")
            self.repository.add_knowledge_concept_alias(stable.knowledge_concept_pk, section.display_name_ko, "ko")
            self.repository.add_knowledge_concept_mention(
                graph_run_pk=graph_run.graph_run_pk, knowledge_concept_pk=stable.knowledge_concept_pk,
                lecture_pk=lecture.lecture_pk, concept_pk=section.concept_pk, section_pk=section.section_pk,
                concept_id=section.concept_id, publication_state="READY",
            )
            graph_concepts.append(GraphConceptInput(f"K{i:03d}", section.section_pk, section.concept_pk, section.concept_id, section.display_name_en, section.display_name_ko, stable.knowledge_concept_pk))
        concept_alias_by_pk = {x.concept_pk: x.alias for x in graph_concepts}
        overrides = self._claim_overrides(resolution_run_pk)
        graph_claims: list[GraphClaimInput] = []
        cidx = 1
        for concept in graph_concepts:
            for claim_pk in members_by_concept.get(concept.concept_pk, []):
                if claim_pk not in supported_claim_pks or claim_pk not in claims:
                    continue
                evs = evidence_by_claim.get(claim_pk) or []
                if not evs:
                    continue
                claim = claims[claim_pk]
                graph_claims.append(GraphClaimInput(
                    alias=f"C{cidx:03d}", claim_pk=claim_pk, claim_id=claim.claim_id,
                    claim_text=overrides.get(claim_pk, claim.claim_text), concept_alias=concept.alias,
                    evidence_pks=tuple(e.evidence_pk for e in evs), evidence_excerpts=tuple(e.excerpt for e in evs),
                ))
                cidx += 1

        backend_result = self.backend.extract(lecture_id=lecture_id, concepts=tuple(graph_concepts), claims=tuple(graph_claims))
        concept_by_alias = {x.alias: x for x in graph_concepts}
        claim_by_alias = {x.alias: x for x in graph_claims}
        for decision in backend_result.relations:
            src = concept_by_alias[decision.source_alias]
            dst = concept_by_alias[decision.target_alias]
            # Enforce endpoint semantics again at the persistence boundary so the
            # invariant holds for custom/test backends as well as OpenAI/cache paths.
            if not _endpoint_semantics_allow(
                relation_type=decision.relation_type,
                source=src,
                target=dst,
            ):
                continue
            relation = self.repository.add_knowledge_relation(
                graph_run_pk=graph_run.graph_run_pk, source_knowledge_concept_pk=src.knowledge_concept_pk,
                relation_type=decision.relation_type, target_knowledge_concept_pk=dst.knowledge_concept_pk,
                rationale=decision.rationale,
            )
            for alias in decision.evidence_claim_aliases:
                claim = claim_by_alias[alias]
                for evidence_pk in claim.evidence_pks:
                    self.repository.add_knowledge_relation_evidence(relation_pk=relation.relation_pk, claim_pk=claim.claim_pk, evidence_pk=evidence_pk)

        root = self.output_root / lecture_id / graph_run.graph_run_pk
        artifact_path = root / "concept_graph.json"
        report_path = root / "concept_graph_report.md"
        mentions = self.repository.list_knowledge_concept_mentions(graph_run_pk=graph_run.graph_run_pk)
        relations = self.repository.list_knowledge_relations(graph_run.graph_run_pk)
        payload = {
            "schema_version": GRAPH_ARTIFACT_SCHEMA,
            "graph_run_pk": graph_run.graph_run_pk,
            "lecture_id": lecture_id,
            "resolution_run_pk": resolution_run_pk,
            "concepts": [{"knowledge_concept_pk": m.knowledge_concept_pk, "concept_id": m.concept_id, "section_pk": m.section_pk} for m in mentions],
            "relations": [{"relation_pk": r.relation_pk, "source_knowledge_concept_pk": r.source_knowledge_concept_pk, "relation_type": r.relation_type, "target_knowledge_concept_pk": r.target_knowledge_concept_pk, "rationale": r.rationale} for r in relations],
            "run_metadata": {"provider_call_count": backend_result.provider_call_count, "input_tokens": backend_result.input_tokens, "output_tokens": backend_result.output_tokens, "estimated_cost_usd": backend_result.estimated_cost_usd},
        }
        artifact_sha = _write_json(artifact_path, payload)
        report_sha = _write_text(report_path, f"# Concept Graph Report\n\n- Lecture: `{lecture_id}`\n- Concepts: {len(mentions)}\n- Relations: {len(relations)}\n- Provider calls: {backend_result.provider_call_count}\n")
        self.repository.finalize_concept_graph_run(graph_run.graph_run_pk, artifact_path=artifact_path, artifact_sha256=artifact_sha, report_path=report_path, report_sha256=report_sha)
        return ConceptGraphReport(graph_run.graph_run_pk, lecture_id, len(mentions), len(mentions), len(relations), backend_result.provider_call_count, backend_result.input_tokens, backend_result.output_tokens, backend_result.estimated_cost_usd, False, artifact_path, artifact_sha, report_path, report_sha)
