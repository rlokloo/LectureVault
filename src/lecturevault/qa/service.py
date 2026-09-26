from __future__ import annotations

import hashlib
import json
import re

from lecturevault.config import GroundedQAConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.search.retrieval import SearchRetriever

from .backend import (
    ANSWER_PROMPT_VERSION,
    VERIFY_PROMPT_VERSION,
    GroundedQABackend,
    GroundedQAError,
)
from .evidence import GroundedEvidenceSelector, PACKER_VERSION, SELECTOR_VERSION
from .models import AnswerUnit, GroundedContext, GroundedQAResult
from .store import GroundedQAStore


CONTRACT_VERSION = "stage132-grounded-qa-v1"


def _hash(value) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _is_korean(text: str) -> bool:
    return bool(re.search(r"[가-힣]", text))


def _sum_optional(*values: int | None) -> int | None:
    vals = [v for v in values if v is not None]
    return sum(vals) if vals else None


class GroundedQAService:
    def __init__(
        self, *, repository: LectureVaultRepository, config: GroundedQAConfig,
        backend: GroundedQABackend,
    ):
        self.repository = repository
        self.config = config
        self.backend = backend
        self.retriever = SearchRetriever(repository)
        self.selector = GroundedEvidenceSelector(repository, config)
        self.store = GroundedQAStore(repository.db_path)

    def _cache_key(self, *, context: GroundedContext, lecture_id: str | None) -> str:
        return _hash({
            "contract_version": CONTRACT_VERSION,
            "selector_version": SELECTOR_VERSION,
            "packer_version": PACKER_VERSION,
            "answer_prompt_version": ANSWER_PROMPT_VERSION,
            "verifier_prompt_version": VERIFY_PROMPT_VERSION,
            "provider": self.config.provider,
            "model": self.config.model,
            "reasoning_effort": self.config.reasoning_effort,
            "search_corpus_run_pk": context.search_corpus_run_pk,
            "question": " ".join(context.question.split()),
            "lecture_id": lecture_id,
            "context_hash": context.context_hash,
        })

    def _create_run(self, *, context: GroundedContext, lecture_id: str | None, cache_key: str, reused_from: str | None = None):
        return self.store.create_run(
            search_corpus_run_pk=context.search_corpus_run_pk,
            question=context.question,
            lecture_id=lecture_id,
            contract_version=CONTRACT_VERSION,
            selector_version=SELECTOR_VERSION,
            packer_version=PACKER_VERSION,
            answer_prompt_version=ANSWER_PROMPT_VERSION,
            verifier_prompt_version=VERIFY_PROMPT_VERSION,
            provider=self.config.provider,
            model=self.config.model,
            reasoning_effort=self.config.reasoning_effort,
            cache_key_hash=cache_key,
            context=context,
            reused_from_qa_run_pk=reused_from,
        )

    @staticmethod
    def _validate_answer_payload(payload: dict, context: GroundedContext) -> tuple[str, str | None, tuple[AnswerUnit, ...]]:
        if not isinstance(payload, dict):
            raise GroundedQAError("Grounded answer payload must be an object")
        outcome = str(payload.get("outcome", "")).strip().upper()
        if outcome not in {"ANSWERED", "HELD", "ABSTAINED"}:
            raise GroundedQAError(f"Unsupported grounded answer outcome: {outcome or '<blank>'}")
        reason_raw = payload.get("reason")
        reason = None if reason_raw is None else str(reason_raw).strip() or None
        raw_units = payload.get("answer_units")
        if not isinstance(raw_units, list):
            raise GroundedQAError("answer_units must be an array")
        allowed = {x.citation_id for x in context.evidence_items}
        units: list[AnswerUnit] = []
        for raw in raw_units:
            if not isinstance(raw, dict):
                raise GroundedQAError("Each answer unit must be an object")
            text = str(raw.get("text", "")).strip()
            citations = raw.get("citations")
            if not text or not isinstance(citations, list):
                raise GroundedQAError("Each answer unit requires text and citations")
            ids = tuple(dict.fromkeys(str(x).strip() for x in citations if str(x).strip()))
            if any(x not in allowed for x in ids):
                raise GroundedQAError("Answer contains a citation outside the packed evidence context")
            units.append(AnswerUnit(text=text, citations=ids))
        if outcome == "ANSWERED":
            if not units or any(not x.citations for x in units):
                raise GroundedQAError("ANSWERED requires at least one fully cited answer unit")
            if reason:
                reason = None
        elif outcome == "HELD":
            if not context.held_sections:
                raise GroundedQAError("HELD is invalid when the packed context contains no held section")
            if not reason:
                raise GroundedQAError("HELD requires a reason")
            if any(not x.citations for x in units):
                raise GroundedQAError("Any factual unit in a HELD response must still be cited")
        else:
            if not reason:
                raise GroundedQAError("ABSTAINED requires a reason")
            if units:
                raise GroundedQAError("ABSTAINED must not contain factual answer units")
        return outcome, reason, tuple(units)

    @staticmethod
    def _validate_verification(payload: dict, units: tuple[AnswerUnit, ...]) -> tuple[dict, ...]:
        raw = payload.get("units") if isinstance(payload, dict) else None
        if not isinstance(raw, list) or len(raw) != len(units):
            raise GroundedQAError("Grounding verifier returned incomplete unit coverage")
        by_pos = {}
        for item in raw:
            if not isinstance(item, dict):
                raise GroundedQAError("Grounding verifier unit must be an object")
            pos = item.get("position")
            verdict = str(item.get("verdict", "")).strip().upper()
            rationale = str(item.get("rationale", "")).strip()
            if not isinstance(pos, int) or pos < 1 or pos > len(units) or pos in by_pos:
                raise GroundedQAError("Grounding verifier returned invalid unit positions")
            if verdict not in {"SUPPORTED", "UNSUPPORTED"} or not rationale:
                raise GroundedQAError("Grounding verifier returned invalid verdict data")
            by_pos[pos] = {"position": pos, "verdict": verdict, "rationale": rationale}
        return tuple(by_pos[i] for i in range(1, len(units) + 1))

    @staticmethod
    def _answer_text(units: tuple[AnswerUnit, ...], *, outcome: str, reason: str | None, korean: bool) -> str:
        if units:
            return "\n".join(
                f"{u.text} " + " ".join(f"[{c}]" for c in u.citations)
                for u in units
            )
        if outcome == "HELD":
            return ("관련 강의 근거가 HOLD 상태이므로 현재 근거만으로는 답변을 확정하지 않습니다."
                    if korean else "Relevant lecture evidence is on HOLD, so the answer is not asserted from the current evidence.")
        return ("제공된 강의 근거만으로는 이 질문에 답할 수 없습니다."
                if korean else "The provided lecture evidence is insufficient to answer this question.")

    def ask(
        self, *, search_corpus_run_pk: str, question: str,
        lecture_id: str | None = None, reuse: bool = True,
    ) -> GroundedQAResult:
        question = question.strip()
        if not question:
            raise ValueError("Question must not be blank")
        response = self.retriever.search(
            search_corpus_run_pk=search_corpus_run_pk,
            query=question,
            lecture_id=lecture_id,
            limit=self.config.retrieval_limit,
        )
        context = self.selector.select(response=response, lecture_id=lecture_id)
        cache_key = self._cache_key(context=context, lecture_id=lecture_id)
        if reuse:
            existing = self.store.find_reusable(cache_key)
            if existing is not None:
                run = self._create_run(context=context, lecture_id=lecture_id, cache_key=cache_key, reused_from=existing.qa_run_pk)
                self.store.copy_completed(existing, run.qa_run_pk)
                return self.store.load_result(run.qa_run_pk)

        run = self._create_run(context=context, lecture_id=lecture_id, cache_key=cache_key)
        self.store.save_evidence(run.qa_run_pk, context.evidence_items)
        korean = _is_korean(question)

        if not context.evidence_items:
            outcome = "HELD" if context.held_sections else "ABSTAINED"
            reason = (
                "; ".join(f"{x.lecture_id}/{x.display_name_en}: {x.reason}" for x in context.held_sections)
                if context.held_sections
                else "No citation-eligible lecture claim or relation evidence was retrieved."
            )
            text = self._answer_text((), outcome=outcome, reason=reason, korean=korean)
            self.store.complete_run(
                run.qa_run_pk, outcome=outcome, answer_text=text, reason=reason, answer_units=(),
                provider_call_count=0, input_tokens=0, output_tokens=0, estimated_cost_usd=0.0, request_ids=(),
            )
            return self.store.load_result(run.qa_run_pk)

        calls = 0
        in_tokens: int | None = None
        out_tokens: int | None = None
        cost: float | None = 0.0
        request_ids: tuple[str, ...] = ()
        feedback = None
        try:
            for attempt in range(self.config.repair_attempts + 1):
                generated = self.backend.generate(question=question, context=context, repair_feedback=feedback)
                calls += generated.provider_call_count
                in_tokens = _sum_optional(in_tokens, generated.input_tokens)
                out_tokens = _sum_optional(out_tokens, generated.output_tokens)
                if generated.estimated_cost_usd is not None:
                    cost = float(cost or 0.0) + generated.estimated_cost_usd
                request_ids += generated.request_ids
                outcome, reason, units = self._validate_answer_payload(generated.payload, context)
                if not units:
                    text = self._answer_text(units, outcome=outcome, reason=reason, korean=korean)
                    self.store.complete_run(
                        run.qa_run_pk, outcome=outcome, answer_text=text, reason=reason, answer_units=units,
                        provider_call_count=calls, input_tokens=in_tokens, output_tokens=out_tokens,
                        estimated_cost_usd=cost, request_ids=request_ids,
                    )
                    return self.store.load_result(run.qa_run_pk)

                checked = self.backend.verify(units=units, context=context)
                calls += checked.provider_call_count
                in_tokens = _sum_optional(in_tokens, checked.input_tokens)
                out_tokens = _sum_optional(out_tokens, checked.output_tokens)
                if checked.estimated_cost_usd is not None:
                    cost = float(cost or 0.0) + checked.estimated_cost_usd
                request_ids += checked.request_ids
                verdicts = self._validate_verification(checked.payload, units)
                unsupported = tuple(v for v in verdicts if v["verdict"] != "SUPPORTED")
                if not unsupported:
                    verified_units = tuple(
                        AnswerUnit(
                            text=unit.text,
                            citations=unit.citations,
                            grounding_verdict=verdict["verdict"],
                            grounding_rationale=verdict["rationale"],
                        )
                        for unit, verdict in zip(units, verdicts, strict=True)
                    )
                    text = self._answer_text(units, outcome=outcome, reason=reason, korean=korean)
                    self.store.complete_run(
                        run.qa_run_pk, outcome=outcome, answer_text=text, reason=reason, answer_units=verified_units,
                        provider_call_count=calls, input_tokens=in_tokens, output_tokens=out_tokens,
                        estimated_cost_usd=cost, request_ids=request_ids,
                    )
                    return self.store.load_result(run.qa_run_pk)
                feedback = tuple(
                    {
                        **verdict,
                        "text": units[verdict["position"] - 1].text,
                        "citations": list(units[verdict["position"] - 1].citations),
                    }
                    for verdict in unsupported
                )
                if attempt >= self.config.repair_attempts:
                    raise GroundedQAError("Grounding verification failed after the allowed repair attempts")
        except Exception as exc:
            self.store.fail_run(
                run.qa_run_pk,
                error_code="GROUNDED_QA_FAILED",
                error_message=str(exc),
                provider_call_count=calls,
                input_tokens=in_tokens,
                output_tokens=out_tokens,
                estimated_cost_usd=cost,
                request_ids=request_ids,
            )
            raise
        raise AssertionError("unreachable")
