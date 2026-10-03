from __future__ import annotations

from dataclasses import dataclass
import json
import os
import time
from typing import Any, Protocol

from lecturevault.config import GroundedQAConfig

from .models import AnswerUnit, GroundedContext
from .comparison import COMPARISON_PROMPT_VERSION, VARIATION_CLASSES, ComparisonRequest
from .planning import (
    MAX_GRAPH_HOPS, MAX_SUBQUESTIONS, PLANNER_PROMPT_VERSION, RELATION_TYPES,
    RETRIEVAL_OPERATIONS, SUBQUESTION_KINDS, SeedAnchor, planner_input_payload,
)


ANSWER_PROMPT_VERSION = "stage1333-grounded-answer-v2"
VERIFY_PROMPT_VERSION = "stage1333-grounding-verifier-v2"

_ANSWER_SYSTEM = """You are LectureVault's grounded lecture Q&A engine.
Use ONLY EVIDENCE_ITEMS supplied in INPUT_JSON. Never add outside knowledge, even if you know the answer.
Citations must be exact citation_id values from EVIDENCE_ITEMS. Never cite HELD_SECTIONS.
Do not treat AI enrichment as lecture evidence; it is intentionally absent from the allowed context.
If different lectures describe a topic differently, preserve the lecture attribution and describe the difference instead of silently merging them.
An accepted_warning is not a HOLD. If it materially affects the requested answer, state that it is an accepted resource-consistency warning.
Return ANSWERED only when every answer unit is directly supported by its cited evidence.
Return HELD only when a relevant HELD_SECTION prevents the requested claim from being safely answered.
Return ABSTAINED when the allowed evidence is insufficient and no relevant HOLD is the reason.
Keep answer units atomic enough that their citations clearly support them. Every answer unit must bind to one or more exact subquestion_ids from INPUT_JSON. Mark is_comparative=true only for a unit that directly compares multiple sides; such a unit must cite evidence from every compared side. Match the language of the user's question when practical."""

_VERIFY_SYSTEM = """You are LectureVault's grounding verifier.
Judge each answer unit ONLY against the exact cited evidence supplied in INPUT_JSON. Do not use outside knowledge.
SUPPORTED means the cited evidence directly supports the entire answer unit, including qualifications and lecture attribution.
UNSUPPORTED means any material part is absent, stronger than the evidence, contradicts the evidence, or improperly merges different lectures.
For comparative units, verify that the cited evidence covers every compared side identified in INPUT_JSON. Return one verdict for every unit position and no others."""

_COMPARISON_SYSTEM = """You are LectureVault's grounded comparison analyzer.
Classify ONLY the relationship between the supplied evidence sides. Do not use outside knowledge and do not decide which lecture or concept is globally correct.
Use exactly one allowed variation class. Every side in INPUT_JSON must appear once in the output and must cite one or more citation_id values that belong to that same side.
NO_MATERIAL_DIFFERENCE means the supplied evidence makes materially the same point.
COMPATIBLE_VARIATION means wording/detail differs but the supplied claims can jointly hold without material tension.
DIFFERENT_EMPHASIS means the sides emphasize different aspects and should remain separately attributed, without evidence of direct contradiction.
UNRESOLVED_CONFLICT means the supplied evidence materially conflicts and the corpus does not resolve the tension.
The classification is analytical metadata, not answer evidence."""

_COMPARISON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["variation_class", "rationale", "sides"],
    "properties": {
        "variation_class": {"type": "string", "enum": list(VARIATION_CLASSES)},
        "rationale": {"type": "string", "minLength": 1},
        "sides": {
            "type": "array",
            "minItems": 2,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["side_label", "citation_ids"],
                "properties": {
                    "side_label": {"type": "string", "minLength": 1},
                    "citation_ids": {
                        "type": "array", "minItems": 1,
                        "items": {"type": "string", "minLength": 1},
                    },
                },
            },
        },
    },
}


FOLLOWUP_RESOLVER_PROMPT_VERSION = "stage1342-followup-resolver-v1"

_FOLLOWUP_RESOLVER_SYSTEM = """You are LectureVault's bounded conversational follow-up resolver.
Your only job is to rewrite the CURRENT_MESSAGE into a standalone question when prior turn metadata is required.
Prior assistant answers are deliberately absent and MUST NOT be invented, reconstructed, or treated as evidence.
Use only CURRENT_MESSAGE plus PRIOR_TURNS supplied in INPUT_JSON. Do not add factual answers or outside knowledge.
If CURRENT_MESSAGE is already self-contained, it should not normally be sent to you.
For a resolvable follow-up, return RESOLVED with one standalone resolved_question and context_refs pointing only to prior turn numbers that were actually needed.
context_refs are ONLY for information borrowed from PRIOR_TURNS. Do not create a context_ref for a lecture/topic already supplied in CURRENT_MESSAGE.
For an ambiguous fragment such as a bare pronoun with no recoverable topic or operation, return UNRESOLVED and a concise clarification_question.
Never invent a lecture identifier, topic, comparison target, or relation that is absent from CURRENT_MESSAGE or PRIOR_TURNS.
"""

_FOLLOWUP_RESOLVER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["status", "resolved_question", "rationale", "clarification_question", "context_refs"],
    "properties": {
        "status": {"type": "string", "enum": ["RESOLVED", "UNRESOLVED"]},
        "resolved_question": {"type": ["string", "null"]},
        "rationale": {"type": "string", "minLength": 1},
        "clarification_question": {"type": ["string", "null"]},
        "context_refs": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["source_turn_number", "context_role", "referent"],
                "properties": {
                    "source_turn_number": {"type": "integer", "minimum": 1},
                    "context_role": {
                        "type": "string",
                        "enum": ["USER_MESSAGE", "LECTURE_REFERENT", "CONCEPT_REFERENT", "RELATION_REFERENT"],
                    },
                    "referent": {"type": "string", "minLength": 1},
                },
            },
        },
    },
}

_PLANNER_SYSTEM = """You are LectureVault's retrieval query planner.
Plan where LectureVault should look; do NOT answer the user's question and do NOT add facts.
You may use only anchor_id values supplied in seed_anchor_catalog and only the allowed operation/relation vocabularies.
Preserve any explicit lecture filter. Decompose only when necessary and keep the plan bounded.
Planner text is retrieval-only and is never evidence."""

_PLANNER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["is_multi_part", "max_graph_hops", "subquestions"],
    "properties": {
        "is_multi_part": {"type": "boolean"},
        "max_graph_hops": {"type": "integer", "minimum": 0, "maximum": MAX_GRAPH_HOPS},
        "subquestions": {
            "type": "array",
            "minItems": 1,
            "maxItems": MAX_SUBQUESTIONS,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["kind", "text", "anchor_ids", "operations", "relation_types"],
                "properties": {
                    "kind": {"type": "string", "enum": list(SUBQUESTION_KINDS)},
                    "text": {"type": "string", "minLength": 1},
                    "anchor_ids": {"type": "array", "items": {"type": "string"}},
                    "operations": {
                        "type": "array", "minItems": 1,
                        "items": {"type": "string", "enum": list(RETRIEVAL_OPERATIONS)},
                    },
                    "relation_types": {
                        "type": "array",
                        "items": {"type": "string", "enum": list(RELATION_TYPES)},
                    },
                },
            },
        },
    },
}

_ANSWER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["outcome", "reason", "answer_units"],
    "properties": {
        "outcome": {"type": "string", "enum": ["ANSWERED", "HELD", "ABSTAINED"]},
        "reason": {"type": ["string", "null"]},
        "answer_units": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["text", "citations", "subquestion_ids", "is_comparative"],
                "properties": {
                    "text": {"type": "string"},
                    "citations": {"type": "array", "items": {"type": "string"}},
                    "subquestion_ids": {"type": "array", "minItems": 1, "items": {"type": "string"}},
                    "is_comparative": {"type": "boolean"},
                },
            },
        },
    },
}

_VERIFY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["units"],
    "properties": {
        "units": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["position", "verdict", "rationale"],
                "properties": {
                    "position": {"type": "integer", "minimum": 1},
                    "verdict": {"type": "string", "enum": ["SUPPORTED", "UNSUPPORTED"]},
                    "rationale": {"type": "string"},
                },
            },
        }
    },
}


class GroundedQAError(RuntimeError):
    pass


@dataclass(frozen=True)
class BackendCall:
    payload: dict[str, Any]
    provider_call_count: int
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    request_ids: tuple[str, ...]
    latency_ms: int


class GroundedQABackend(Protocol):
    def resolve_followup(
        self, *, current_message: str, prior_turns: tuple[dict[str, Any], ...],
        allowed_lecture_ids: tuple[str, ...],
    ) -> BackendCall: ...

    def plan(
        self, *, question: str, lecture_id: str | None, seed_catalog: tuple[SeedAnchor, ...],
    ) -> BackendCall: ...

    def compare(self, *, request: ComparisonRequest) -> BackendCall: ...

    def generate(
        self, *, question: str, context: GroundedContext,
        repair_feedback: tuple[dict[str, Any], ...] | None = None,
    ) -> BackendCall: ...

    def verify(self, *, units: tuple[AnswerUnit, ...], context: GroundedContext) -> BackendCall: ...


class OpenAIGroundedQABackend:
    provider = "openai"

    def __init__(self, *, config: GroundedQAConfig, client=None):
        self.config = config
        self._client = client

    def _client_or_create(self):
        if self._client is not None:
            return self._client
        api_key = os.getenv(self.config.api_key_env)
        if not api_key:
            raise GroundedQAError(f"Missing {self.config.api_key_env}. Put the key in .env or export it in the shell.")
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover
            raise GroundedQAError("OpenAI Python package is not installed") from exc
        self._client = OpenAI(api_key=api_key, timeout=self.config.timeout_sec, max_retries=self.config.max_retries)
        return self._client

    @staticmethod
    def _response_text(response) -> str:
        text = getattr(response, "output_text", None)
        if isinstance(text, str) and text.strip():
            return text
        if isinstance(response, dict) and isinstance(response.get("output_text"), str):
            return response["output_text"]
        raise GroundedQAError("OpenAI grounded Q&A response contained no output_text")

    @staticmethod
    def _usage(response) -> tuple[int | None, int | None]:
        usage = getattr(response, "usage", None)
        if usage is None:
            return None, None
        if isinstance(usage, dict):
            return usage.get("input_tokens"), usage.get("output_tokens")
        return getattr(usage, "input_tokens", None), getattr(usage, "output_tokens", None)

    def _cost(self, input_tokens: int | None, output_tokens: int | None) -> float | None:
        if input_tokens is None and output_tokens is None:
            return None
        return (
            float(input_tokens or 0) / 1_000_000.0 * self.config.input_price_per_million_usd
            + float(output_tokens or 0) / 1_000_000.0 * self.config.output_price_per_million_usd
        )

    def _call(self, *, system: str, payload: dict[str, Any], schema_name: str, schema: dict[str, Any]) -> BackendCall:
        client = self._client_or_create()
        started = time.monotonic()
        try:
            response = client.responses.create(
                model=self.config.model,
                store=False,
                reasoning={"effort": self.config.reasoning_effort},
                input=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": "INPUT_JSON:\n" + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
                ],
                text={"format": {"type": "json_schema", "name": schema_name, "strict": True, "schema": schema}},
            )
        except Exception as exc:
            raise GroundedQAError(f"OpenAI grounded Q&A request failed: {exc}") from exc
        latency_ms = int((time.monotonic() - started) * 1000)
        try:
            parsed = json.loads(self._response_text(response))
        except Exception as exc:
            raise GroundedQAError("OpenAI grounded Q&A output was not valid JSON") from exc
        inp, out = self._usage(response)
        req_id = getattr(response, "id", None)
        return BackendCall(
            payload=parsed,
            provider_call_count=1,
            input_tokens=inp,
            output_tokens=out,
            estimated_cost_usd=self._cost(inp, out),
            request_ids=(str(req_id),) if req_id else (),
            latency_ms=latency_ms,
        )

    def resolve_followup(
        self, *, current_message: str, prior_turns: tuple[dict[str, Any], ...],
        allowed_lecture_ids: tuple[str, ...],
    ) -> BackendCall:
        return self._call(
            system=_FOLLOWUP_RESOLVER_SYSTEM,
            payload={
                "current_message": current_message,
                "prior_turns": list(prior_turns),
                "allowed_lecture_ids": list(allowed_lecture_ids),
                "resolver_prompt_version": FOLLOWUP_RESOLVER_PROMPT_VERSION,
            },
            schema_name="lecturevault_stage1342_followup_resolution",
            schema=_FOLLOWUP_RESOLVER_SCHEMA,
        )

    def plan(
        self, *, question: str, lecture_id: str | None, seed_catalog: tuple[SeedAnchor, ...],
    ) -> BackendCall:
        return self._call(
            system=_PLANNER_SYSTEM,
            payload=planner_input_payload(question=question, lecture_id=lecture_id, catalog=seed_catalog),
            schema_name="lecturevault_stage1331_query_plan",
            schema=_PLANNER_SCHEMA,
        )

    def compare(self, *, request: ComparisonRequest) -> BackendCall:
        return self._call(
            system=_COMPARISON_SYSTEM,
            payload=request.prompt_payload(),
            schema_name="lecturevault_stage1333_comparison",
            schema=_COMPARISON_SCHEMA,
        )

    def generate(
        self, *, question: str, context: GroundedContext,
        repair_feedback: tuple[dict[str, Any], ...] | None = None,
    ) -> BackendCall:
        payload = context.prompt_payload()
        payload["answer_contract"] = {
            "answer_prompt_version": ANSWER_PROMPT_VERSION,
            "citation_rule": "Every ANSWERED answer unit must cite one or more exact EVIDENCE_ITEMS citation_id values.",
            "subquestion_rule": "Every factual answer unit must bind to exact subquestion_ids supplied in INPUT_JSON.",
            "comparison_rule": "A comparative unit must set is_comparative=true and cite evidence from every compared side.",
        }
        if repair_feedback:
            payload["repair_feedback"] = list(repair_feedback)
        return self._call(
            system=_ANSWER_SYSTEM,
            payload=payload,
            schema_name="lecturevault_stage132_grounded_answer",
            schema=_ANSWER_SCHEMA,
        )

    def verify(self, *, units: tuple[AnswerUnit, ...], context: GroundedContext) -> BackendCall:
        by_id = {x.citation_id: x for x in context.evidence_items}
        unit_payload = []
        for pos, unit in enumerate(units, start=1):
            unit_payload.append({
                "position": pos,
                "text": unit.text,
                "subquestion_ids": list(unit.subquestion_ids),
                "is_comparative": unit.is_comparative,
                "citations": [by_id[c].prompt_payload() for c in unit.citations],
            })
        return self._call(
            system=_VERIFY_SYSTEM,
            payload={
                "question": context.question,
                "units": unit_payload,
                "comparison_assessments": [x.prompt_payload() for x in context.comparisons],
                "verifier_version": VERIFY_PROMPT_VERSION,
            },
            schema_name="lecturevault_stage132_grounding_verification",
            schema=_VERIFY_SCHEMA,
        )
