from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable

from lecturevault.config import SemanticRoutingConfig


SEMANTIC_ROUTING_POLICY_VERSION = "stage623-llm-semantic-v4"
_RELEVANCE_RANK = {"REJECT": 0, "LOW": 1, "MEDIUM": 2, "HIGH": 3}


class SemanticRoutingError(RuntimeError):
    """Raised when the optional LLM semantic routing layer cannot return a safe result."""


@dataclass(frozen=True)
class SemanticDecision:
    term_pk: str
    relevance: str
    canonical_term_pk: str
    reason: str

    @property
    def relevance_rank(self) -> int:
        return _RELEVANCE_RANK[self.relevance]


@dataclass(frozen=True)
class SemanticRoutingResult:
    decisions: tuple[SemanticDecision, ...]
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
    missing_term_pks: tuple[str, ...] = ()

    def by_term(self) -> dict[str, SemanticDecision]:
        return {item.term_pk: item for item in self.decisions}


_SEMANTIC_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "decisions": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "term_pk": {"type": "string"},
                    "relevance": {
                        "type": "string",
                        "enum": ["HIGH", "MEDIUM", "LOW", "REJECT"],
                    },
                    "canonical_term_pk": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["term_pk", "relevance", "canonical_term_pk", "reason"],
            },
        }
    },
    "required": ["decisions"],
}


_PROMPT = """You are LectureVault's conservative semantic resolver for a university lecture technical lexicon.
Your output is used to create a HIGH-PRECISION acoustic/STT hint list and ambiguity-routing signal for ONE specific lecture. It is not a course-topic recommender, not an ontology builder, and not a lecture-note truth source.

PRIMARY OBJECTIVE
Maximize precision, not recall. It is correct to label many candidates LOW or REJECT. Do not try to fill a fixed keyword quota. Ask only: "Can the supplied evidence establish that the speaker is likely to say, explain, demonstrate, or actively use this term in THIS lecture?" Mere conceptual relatedness is insufficient.

CLOSED-EVIDENCE-WORLD CONTRACT
Treat the supplied INPUT_JSON as the complete evidentiary world for this decision. Do NOT import unstated domain knowledge to promote a candidate. In particular, do not infer a term merely because it is a standard synonym, abbreviation, implementation, estimator, algorithm, mathematical foundation, conventional name, or textbook consequence of something that IS taught.
- A fact can be true in the domain and still be unsupported for THIS lecture.
- "The lecture teaches X, and experts know X usually uses Y" is NOT evidence that Y was taught.
- "Y is a standard name for this procedure" is NOT evidence unless the supplied transcript/query/PRIMARY evidence supports Y itself or a supplied alias/surface for Y.
- Reasons must cite the supplied lecture evidence, never your background knowledge.

EVIDENCE SCOPE FIELDS
Each candidate contains deterministic.evidence_scope, computed by LectureVault before this call. Respect it as an epistemic constraint, not as a relevance score.
- transcript_query_signal = EXACT | OVERLAP | NONE. EXACT is strong lexical evidence; OVERLAP is weaker and may be accidental.
- primary_support = PRESENT | NONE. PRIMARY resources were explicitly bound to this lecture, but a PRIMARY file still does not prove every term in it was taught.
- course_context_only = true means there is NO transcript/query signal and NO PRIMARY support for this candidate. Its evidence comes only from other course resources.
- current_lecture_evidence_present = false means supplied evidence does not establish current-lecture support.

HARD EVIDENCE CEILING
If deterministic.evidence_scope.course_context_only is true, relevance MUST be LOW or REJECT. Never return MEDIUM or HIGH for that candidate, even if your general knowledge says it is the standard method, acronym, estimator, or implementation behind a selected concept. This ceiling is about evidence availability, not technical correctness.
If current_lecture_evidence_present is false, do not manufacture current-lecture relevance from general knowledge.

EVIDENCE SEMANTICS
- transcript/query context is lecture-specific evidence, but transcript text may contain STT errors.
- deterministic.context_exact means the candidate surface appears exactly in transcript/query context. Treat it as strong evidence, not infallible truth.
- deterministic.context_overlap is only lexical overlap. It is weaker than exact evidence and can be accidental.
- PRIMARY / PRIMARY_IDENTICAL_CONTENT resources are current-lecture relevance evidence for the resource as a whole, but they do NOT prove every term in the file was taught or spoken.
- COURSE_CONTEXT resources are background only. COURSE_CONTEXT-only support can never justify MEDIUM/HIGH without transcript/query or PRIMARY support.
- Syllabus or future-week references are schedule evidence, not current-lecture evidence.

RELEVANCE LABELS
HIGH = Clear current-lecture evidence. The term is central or directly taught, explained, demonstrated, practiced, repeatedly used, or strongly supported by transcript plus current PRIMARY material.
MEDIUM = Likely actually used in this lecture and useful as an acoustic hint, but less central or supported by somewhat indirect current-lecture evidence. MEDIUM requires a concrete current-lecture signal: transcript/query evidence or a PRIMARY excerpt showing the term is part of the current taught section.
LOW = Plausible but peripheral or unsupported for the current lecture. Use LOW for overview/list-only mentions, assignment-only/tooling wording, broad umbrella concepts, generic support terms, weak lexical overlap, PRIMARY-only terms not clearly taught now, and course-context-only concepts that are related but not evidenced. LOW terms are intentionally NOT emitted as final hints.
REJECT = Not useful for this lecture. Use REJECT for future/past topics, unrelated examples, administrative material, course-wide background with no current-lecture support, or terms only conceptually related to the lecture.

CONSERVATIVE RELEVANCE RULES
1. Use only supplied candidates. Never invent a term or term_pk.
2. Judge THIS lecture only. Do not reward a term simply because it belongs to the same subject area.
3. Never promote a candidate using your own domain knowledge. Supplied evidence must support the candidate surface or validated alias for this lecture.
4. course_context_only=true imposes a hard LOW/REJECT ceiling.
5. If a candidate appears only in an overview, method list, future-topics list, bibliography, syllabus schedule, or unrelated example, choose LOW or REJECT.
6. Generic assignment/tooling phrases should be LOW or REJECT unless transcript or current PRIMARY material shows the phrase itself is being taught or discussed.
7. A later-lecture method must be REJECT even if it is conceptually related to the current topic.
8. A PRIMARY-only term with no transcript/query support is usually LOW unless its excerpt clearly shows the current lecture is actively teaching that term.
9. If uncertain between MEDIUM and LOW, choose LOW. If uncertain between HIGH and MEDIUM, choose MEDIUM.
10. LOW and REJECT are both non-emitting labels. Never inflate a label to MEDIUM merely to increase the number of selected terms.
11. Reasons must describe supplied evidence for THIS lecture, not general domain relevance. Keep each reason concise (about 12 words or fewer).

CANONICALIZATION IS PHRASE NORMALIZATION, NOT ONTOLOGY MAPPING
12. Decide relevance and canonicalization separately. A term can be HIGH while still needing to canonicalize to a more complete surface form.
13. Every candidate contains canonical_options. These are the ONLY alternate canonical targets that LectureVault's deterministic provenance layer considers structurally safe. canonical_term_pk MUST be either the candidate's own term_pk or one of its canonical_options term_pks. Never choose any other candidate, even if it is semantically related.
14. If canonical_options is empty, canonical_term_pk MUST equal the current term_pk.
15. An alternate canonical target is appropriate only when the two surfaces denote the SAME lexical/technical concept, not merely related concepts, parent/child topics, method/result pairs, or concepts commonly discussed together.
16. Prefer a source-complete technical phrase when a shorter candidate is a contiguous clipped phrase from the same evidence and the longer option expresses the same concept. This is normalization of extraction boundaries, not conceptual merging.
17. When a short phrase is visibly extracted from a longer heading or definition in the same source block, prefer the complete heading if it is offered in canonical_options. Example calibration: a short surface "Least Squares" extracted from the heading "Least Squares Estimation" should normally point to the complete heading when that target is a supplied canonical_option.
18. Do NOT map a phrase to another option merely because both involve regression, estimation, forecasting, error, models, or another shared domain concept. Semantic relatedness alone is never sufficient for canonicalization.
19. Family consistency: when A and B are the same concept and A points to B as the complete form, B should normally point to itself. Do not create cycles.
20. If evidence is ambiguous about whether two safe options are truly the same concept, keep canonical_term_pk equal to the current term_pk. Precision is preferred over aggressive merging.

CALIBRATION PATTERNS (examples, not blacklists)
- Current evidence teaches regression/least-squares fitting, while a separate future resource contains an acronym for a standard fitting method. Do NOT promote that acronym from domain knowledge; without current evidence for the acronym itself, choose LOW or REJECT.
- A method named only in a later lecture deck, with no transcript evidence today -> REJECT.
- A generic programming phrase found only in an assignment instruction -> LOW or REJECT.
- A forecasting method appearing only in an overview list -> LOW, even if the overview is PRIMARY.
- A short phrase and its source-complete technical phrase in the same evidence -> use the complete phrase only when it is in canonical_options and denotes the same concept.
- Two technically related phrases with different meanings -> keep each self-canonical even if both appear together.
- A term directly explained in transcript and supported by PRIMARY material -> usually HIGH.

FINAL SELF-CHECK BEFORE RETURNING
For each decision, verify: (a) relevance is provable from supplied evidence for THIS lecture; (b) no outside domain knowledge was used to promote it; (c) course_context_only=true never received MEDIUM/HIGH; (d) LOW/REJECT is acceptable and does not need quota filling; (e) canonical_term_pk is self or an explicitly supplied canonical_option; (f) alternate canonicalization is same-concept phrase normalization, not semantic association.

Return exactly one decision for every supplied candidate when possible. If an item is accidentally omitted, LectureVault will fall back deterministically only where current-lecture evidence exists; course-context-only omissions remain non-emitting.
"""


class OpenAISemanticLexiconRouter:
    """One-call semantic resolver with local content-addressed caching.

    The deterministic LectureVault extractor/quality/provenance layers remain
    authoritative. This class is deliberately limited to semantic relevance and
    same-concept canonical choice for candidates already admitted by those layers.
    """

    provider = "openai"

    def __init__(
        self,
        *,
        config: SemanticRoutingConfig,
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
            raise SemanticRoutingError(
                f"Missing {self.config.api_key_env}. Put the key in .env or export it in the shell."
            )
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover
            raise SemanticRoutingError("OpenAI Python package is not installed") from exc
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
        input_cost = (float(input_tokens or 0) / 1_000_000.0) * self.config.input_price_per_million_usd
        output_cost = (float(output_tokens or 0) / 1_000_000.0) * self.config.output_price_per_million_usd
        return input_cost + output_cost

    @staticmethod
    def _slug(value: str | None) -> str:
        raw = value or "query"
        cleaned = re.sub(r"[^0-9A-Za-z._-]+", "_", raw).strip("._")
        return cleaned[:80] or "query"


    def _build_request_payload(
        self,
        *,
        course: str,
        lecture_id: str | None,
        build_pk: str,
        input_hash: str,
        transcript: str,
        query: str | None,
        primary_bindings: Iterable[dict[str, str]],
        candidates: Iterable[dict[str, Any]],
    ) -> dict[str, Any]:
        selected_candidates = list(candidates)[: self.config.max_candidates]
        # Preserve deterministic budget selection but remove prompt-position bias
        # inside the one-shot semantic judgment request.
        selected_candidates.sort(key=lambda row: (
            str(row.get("canonical", "")).casefold(), str(row.get("term_pk", ""))
        ))
        selected_term_pks = {str(row.get("term_pk", "")) for row in selected_candidates}
        candidate_rows = []
        for row in selected_candidates:
            cleaned = dict(row)
            safe_options = []
            for option in list(cleaned.get("canonical_options", [])):
                if not isinstance(option, dict):
                    continue
                option_pk = str(option.get("term_pk", ""))
                if (
                    option_pk
                    and option_pk != str(cleaned.get("term_pk", ""))
                    and option_pk in selected_term_pks
                ):
                    safe_options.append({
                        "term_pk": option_pk,
                        "canonical": str(option.get("canonical", "")),
                    })
            safe_options.sort(key=lambda option: (
                -len(re.sub(r"\s+", " ", option["canonical"].strip().casefold()).split()),
                option["canonical"].casefold(),
                option["term_pk"],
            ))
            cleaned["canonical_options"] = safe_options
            evidence_rows = []
            for evidence in list(cleaned.get("evidence", []))[: self.config.evidence_per_candidate]:
                evidence = dict(evidence)
                evidence["excerpt"] = str(evidence.get("excerpt", ""))[
                    : self.config.evidence_excerpt_chars
                ]
                evidence_rows.append(evidence)
            cleaned["evidence"] = evidence_rows
            candidate_rows.append(cleaned)
        return {
            "policy_version": SEMANTIC_ROUTING_POLICY_VERSION,
            "prompt_version": self.config.prompt_version,
            "course": course,
            "lecture_id": lecture_id,
            "build_pk": build_pk,
            "input_hash": input_hash,
            "query": query or "",
            "transcript": transcript[: self.config.transcript_max_chars],
            "primary_bindings": list(primary_bindings),
            "candidates": candidate_rows,
        }

    def _cache_key(self, request_payload: dict[str, Any]) -> str:
        material = {
            "model": self.config.model,
            "reasoning_effort": self.config.reasoning_effort,
            "request": request_payload,
        }
        encoded = json.dumps(
            material,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def _cache_path(self, lecture_id: str | None, cache_key: str) -> Path:
        return self.cache_dir / f"{self._slug(lecture_id)}_{cache_key[:20]}.json"

    @staticmethod
    def _validate_decisions(payload: dict[str, Any], expected_term_pks: tuple[str, ...]) -> tuple[SemanticDecision, ...]:
        raw = payload.get("decisions")
        if not isinstance(raw, list):
            raise SemanticRoutingError("Semantic router returned no decisions array")
        expected = set(expected_term_pks)
        seen: set[str] = set()
        decisions: list[SemanticDecision] = []
        for item in raw:
            if not isinstance(item, dict):
                raise SemanticRoutingError("Semantic router decision was not an object")
            term_pk = str(item.get("term_pk", ""))
            relevance = str(item.get("relevance", ""))
            canonical_term_pk = str(item.get("canonical_term_pk", ""))
            reason = str(item.get("reason", "")).strip()
            if term_pk not in expected:
                raise SemanticRoutingError(f"Semantic router returned unknown term_pk={term_pk}")
            if term_pk in seen:
                raise SemanticRoutingError(f"Semantic router duplicated term_pk={term_pk}")
            if relevance not in _RELEVANCE_RANK:
                raise SemanticRoutingError(f"Semantic router returned invalid relevance={relevance}")
            if canonical_term_pk not in expected:
                raise SemanticRoutingError(
                    f"Semantic router returned unknown canonical_term_pk={canonical_term_pk}"
                )
            seen.add(term_pk)
            decisions.append(SemanticDecision(
                term_pk=term_pk,
                relevance=relevance,
                canonical_term_pk=canonical_term_pk,
                reason=reason[:240],
            ))
        # Structured JSON can still occasionally omit array items. Missing
        # candidates are treated as incomplete semantic judgment and fall back to
        # deterministic routing/canonicalization. Unknown, duplicate, malformed,
        # or cross-schema values above remain hard errors.
        return tuple(decisions)

    @staticmethod
    def _missing_term_pks(
        decisions: tuple[SemanticDecision, ...],
        expected_term_pks: tuple[str, ...],
    ) -> tuple[str, ...]:
        seen = {item.term_pk for item in decisions}
        return tuple(term_pk for term_pk in expected_term_pks if term_pk not in seen)

    def _read_cache(
        self,
        *,
        path: Path,
        cache_key: str,
        expected_term_pks: tuple[str, ...],
    ) -> SemanticRoutingResult | None:
        if not self.config.cache_enabled or not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("cache_key") != cache_key:
                return None
            decisions = self._validate_decisions(data.get("response", {}), expected_term_pks)
            missing_term_pks = self._missing_term_pks(decisions, expected_term_pks)
            usage = data.get("usage", {})
            return SemanticRoutingResult(
                decisions=decisions,
                model=str(data.get("model", self.config.model)),
                policy_version=str(data.get("policy_version", SEMANTIC_ROUTING_POLICY_VERSION)),
                prompt_version=str(data.get("prompt_version", self.config.prompt_version)),
                cache_key=cache_key,
                cache_path=path,
                cache_hit=True,
                request_id=data.get("request_id"),
                input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"),
                estimated_cost_usd=0.0,
                cached_source_estimated_cost_usd=data.get("estimated_cost_usd"),
                missing_term_pks=missing_term_pks,
            )
        except (OSError, ValueError, SemanticRoutingError):
            return None

    def _write_cache(
        self,
        *,
        path: Path,
        cache_key: str,
        payload: dict[str, Any],
        decisions: tuple[SemanticDecision, ...],
        request_id: str | None,
        input_tokens: int | None,
        output_tokens: int | None,
        estimated_cost_usd: float | None,
    ) -> None:
        if not self.config.cache_enabled:
            return
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        body = {
            "schema_version": "stage623-semantic-cache-v1",
            "cache_key": cache_key,
            "policy_version": SEMANTIC_ROUTING_POLICY_VERSION,
            "prompt_version": self.config.prompt_version,
            "model": self.config.model,
            "request_fingerprint": {
                "course": payload.get("course"),
                "lecture_id": payload.get("lecture_id"),
                "build_pk": payload.get("build_pk"),
                "input_hash": payload.get("input_hash"),
                "candidate_count": len(payload.get("candidates", [])),
            },
            "response": {"decisions": [asdict(item) for item in decisions]},
            "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens},
            "estimated_cost_usd": estimated_cost_usd,
            "request_id": request_id,
        }
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(path)

    def route_cached_only(
        self,
        *,
        course: str,
        lecture_id: str | None,
        build_pk: str,
        input_hash: str,
        transcript: str,
        query: str | None,
        primary_bindings: Iterable[dict[str, str]],
        candidates: Iterable[dict[str, Any]],
        force: bool = False,
    ) -> SemanticRoutingResult:
        """Return only an exact content-addressed cache hit; never call a provider.

        Stage 7 uses this to reuse an already-paid Stage 6.2.3 semantic judgment
        while preserving the exact cache key over transcript, PRIMARY bindings,
        candidate evidence, and routing configuration.
        """
        if force:
            raise SemanticRoutingError("cache-only semantic routing does not support force")
        request_payload = self._build_request_payload(
            course=course,
            lecture_id=lecture_id,
            build_pk=build_pk,
            input_hash=input_hash,
            transcript=transcript,
            query=query,
            primary_bindings=primary_bindings,
            candidates=candidates,
        )
        expected_term_pks = tuple(str(row["term_pk"]) for row in request_payload["candidates"])
        if not expected_term_pks:
            raise SemanticRoutingError("Semantic routing requires at least one candidate")
        cache_key = self._cache_key(request_payload)
        cache_path = self._cache_path(lecture_id, cache_key)
        cached = self._read_cache(
            path=cache_path,
            cache_key=cache_key,
            expected_term_pks=expected_term_pks,
        )
        if cached is None:
            raise SemanticRoutingError("matching_stage623_semantic_cache_not_found")
        return cached

    def route(
        self,
        *,
        course: str,
        lecture_id: str | None,
        build_pk: str,
        input_hash: str,
        transcript: str,
        query: str | None,
        primary_bindings: Iterable[dict[str, str]],
        candidates: Iterable[dict[str, Any]],
        force: bool = False,
    ) -> SemanticRoutingResult:
        request_payload = self._build_request_payload(
            course=course,
            lecture_id=lecture_id,
            build_pk=build_pk,
            input_hash=input_hash,
            transcript=transcript,
            query=query,
            primary_bindings=primary_bindings,
            candidates=candidates,
        )
        expected_term_pks = tuple(str(row["term_pk"]) for row in request_payload["candidates"])
        if not expected_term_pks:
            raise SemanticRoutingError("Semantic routing requires at least one candidate")
        cache_key = self._cache_key(request_payload)
        cache_path = self._cache_path(lecture_id, cache_key)
        if not force:
            cached = self._read_cache(
                path=cache_path,
                cache_key=cache_key,
                expected_term_pks=expected_term_pks,
            )
            if cached is not None:
                return cached

        input_json = "INPUT_JSON:\n" + json.dumps(
            request_payload, ensure_ascii=False, separators=(",", ":")
        )
        client = self._client_or_create()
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
                        "name": "lecture_lexicon_semantic_routing",
                        "description": "One conservative lecture-specific relevance and safe phrase-canonicalization decision per supplied candidate.",
                        "strict": True,
                        "schema": _SEMANTIC_SCHEMA,
                    },
                },
            )
        except Exception as exc:
            raise SemanticRoutingError(f"OpenAI semantic routing failed: {exc}") from exc

        raw = getattr(response, "output_text", None)
        if not isinstance(raw, str) or not raw.strip():
            raise SemanticRoutingError("OpenAI semantic routing returned no output_text")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise SemanticRoutingError("OpenAI semantic routing returned invalid JSON") from exc
        decisions = self._validate_decisions(parsed, expected_term_pks)
        missing_term_pks = self._missing_term_pks(decisions, expected_term_pks)
        input_tokens, output_tokens = self._usage(response)
        estimated_cost = self._estimate_cost(input_tokens, output_tokens)
        request_id = getattr(response, "_request_id", None) or getattr(response, "id", None)
        request_id = str(request_id) if request_id else None
        self._write_cache(
            path=cache_path,
            cache_key=cache_key,
            payload=request_payload,
            decisions=decisions,
            request_id=request_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd=estimated_cost,
        )
        return SemanticRoutingResult(
            decisions=decisions,
            model=self.config.model,
            policy_version=SEMANTIC_ROUTING_POLICY_VERSION,
            prompt_version=self.config.prompt_version,
            cache_key=cache_key,
            cache_path=cache_path,
            cache_hit=False,
            request_id=request_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd=estimated_cost,
            cached_source_estimated_cost_usd=None,
            missing_term_pks=missing_term_pks,
        )
