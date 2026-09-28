from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path

from lecturevault.db.connection import open_connection, transaction
from lecturevault.db.repository import new_pk, utc_now_iso

from .models import (
    AnswerUnit,
    ComparisonAssessment,
    GroundedContext,
    GroundedEvidenceItem,
    GroundedQAResult,
)
from .planning import RetrievalPlan


@dataclass(frozen=True)
class StoredQARun:
    qa_run_pk: str
    search_corpus_run_pk: str
    question: str
    lecture_id: str | None
    contract_version: str
    selector_version: str
    packer_version: str
    answer_prompt_version: str
    verifier_prompt_version: str
    provider: str
    model: str
    reasoning_effort: str
    cache_key_hash: str
    context_hash: str
    context_json: str
    status: str
    outcome: str | None
    answer_text: str | None
    reason: str | None
    reused_from_qa_run_pk: str | None
    provider_call_count: int
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    request_ids_json: str
    error_code: str | None
    error_message: str | None
    created_at: str
    completed_at: str | None


@dataclass(frozen=True)
class StoredQAPlan:
    qa_plan_pk: str
    qa_run_pk: str
    plan_version: str
    planner_mode: str
    planner_prompt_version: str
    request_key_hash: str
    validation_status: str
    plan_json: str | None
    planner_output_json: str | None
    validation_error: str | None
    provider_call_count: int
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    request_ids_json: str
    created_at: str


@dataclass(frozen=True)
class StoredQASubquestion:
    qa_subquestion_pk: str
    qa_run_pk: str
    qa_plan_pk: str
    subquestion_id: str
    position: int
    kind: str
    text: str
    anchor_ids_json: str
    operations_json: str
    relation_types_json: str
    status: str
    coverage_state: str | None
    created_at: str


@dataclass(frozen=True)
class StoredQARetrievalStep:
    qa_retrieval_step_pk: str
    qa_run_pk: str
    qa_subquestion_pk: str | None
    position: int
    operation_type: str
    hop_depth: int
    graph_run_pk: str | None
    input_json: str
    result_json: str
    created_at: str


@dataclass(frozen=True)
class StoredQAComparison:
    qa_comparison_pk: str
    qa_run_pk: str
    scope_type: str
    variation_class: str
    scope_json: str
    rationale: str
    created_at: str


@dataclass(frozen=True)
class StoredQAComparisonEvidence:
    qa_comparison_evidence_pk: str
    qa_comparison_pk: str
    qa_evidence_pk: str
    side_label: str
    created_at: str
    citation_id: str


@dataclass(frozen=True)
class QACoverageMetrics:
    coverage: str
    subquestion_count: int
    covered_subquestion_count: int
    subquestion_coverage: float
    factual_answer_unit_count: int
    supported_answer_unit_count: int
    citation_coverage: float


class GroundedQAStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)

    @staticmethod
    def _run(row) -> StoredQARun:
        return StoredQARun(**dict(row))

    @staticmethod
    def _plan(row) -> StoredQAPlan:
        return StoredQAPlan(**dict(row))

    @staticmethod
    def _subquestion(row) -> StoredQASubquestion:
        return StoredQASubquestion(**dict(row))

    @staticmethod
    def _retrieval_step(row) -> StoredQARetrievalStep:
        return StoredQARetrievalStep(**dict(row))

    @staticmethod
    def _comparison(row) -> StoredQAComparison:
        return StoredQAComparison(**dict(row))

    def find_reusable_request(self, request_key_hash: str) -> StoredQARun | None:
        with open_connection(self.db_path) as conn:
            row = conn.execute(
                """SELECT q.* FROM grounded_qa_runs q
                   JOIN grounded_qa_plans p ON p.qa_run_pk=q.qa_run_pk
                   WHERE p.request_key_hash=? AND p.validation_status='VALID' AND q.status='COMPLETED'
                   ORDER BY q.created_at DESC, q.qa_run_pk DESC LIMIT 1""",
                (request_key_hash,),
            ).fetchone()
        return None if row is None else self._run(row)

    def create_reuse_run_from_source(self, source: StoredQARun) -> StoredQARun:
        if source.status != "COMPLETED":
            raise ValueError(f"Reusable Q&A source is not completed: {source.qa_run_pk}")
        now = utc_now_iso()
        pk = new_pk("qarun")
        with transaction(self.db_path) as conn:
            conn.execute(
                """INSERT INTO grounded_qa_runs(
                       qa_run_pk, search_corpus_run_pk, question, lecture_id,
                       contract_version, selector_version, packer_version,
                       answer_prompt_version, verifier_prompt_version,
                       provider, model, reasoning_effort, cache_key_hash, context_hash, context_json,
                       status, outcome, answer_text, reason, reused_from_qa_run_pk,
                       provider_call_count, input_tokens, output_tokens, estimated_cost_usd,
                       request_ids_json, error_code, error_message, created_at, completed_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                             'PREPARED', NULL, NULL, NULL, ?, 0, NULL, NULL, NULL, '[]', NULL, NULL, ?, NULL)""",
                (
                    pk, source.search_corpus_run_pk, source.question, source.lecture_id,
                    source.contract_version, source.selector_version, source.packer_version,
                    source.answer_prompt_version, source.verifier_prompt_version,
                    source.provider, source.model, source.reasoning_effort, source.cache_key_hash,
                    source.context_hash, source.context_json, source.qa_run_pk, now,
                ),
            )
            row = conn.execute("SELECT * FROM grounded_qa_runs WHERE qa_run_pk=?", (pk,)).fetchone()
        return self._run(row)

    def find_reusable(self, cache_key_hash: str) -> StoredQARun | None:
        with open_connection(self.db_path) as conn:
            row = conn.execute(
                """SELECT * FROM grounded_qa_runs
                   WHERE cache_key_hash=? AND status='COMPLETED'
                   ORDER BY created_at DESC, qa_run_pk DESC LIMIT 1""",
                (cache_key_hash,),
            ).fetchone()
        return None if row is None else self._run(row)

    def create_run(
        self, *, search_corpus_run_pk: str, question: str, lecture_id: str | None,
        contract_version: str, selector_version: str, packer_version: str,
        answer_prompt_version: str, verifier_prompt_version: str,
        provider: str, model: str, reasoning_effort: str,
        cache_key_hash: str, context: GroundedContext,
        reused_from_qa_run_pk: str | None = None,
    ) -> StoredQARun:
        now = utc_now_iso()
        pk = new_pk("qarun")
        context_json = json.dumps(context.prompt_payload(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        with transaction(self.db_path) as conn:
            conn.execute(
                """INSERT INTO grounded_qa_runs(
                       qa_run_pk, search_corpus_run_pk, question, lecture_id,
                       contract_version, selector_version, packer_version,
                       answer_prompt_version, verifier_prompt_version,
                       provider, model, reasoning_effort, cache_key_hash, context_hash, context_json,
                       status, outcome, answer_text, reason, reused_from_qa_run_pk,
                       provider_call_count, input_tokens, output_tokens, estimated_cost_usd,
                       request_ids_json, error_code, error_message, created_at, completed_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PREPARED', NULL, NULL, NULL, ?, 0, NULL, NULL, NULL, '[]', NULL, NULL, ?, NULL)""",
                (
                    pk, search_corpus_run_pk, question, lecture_id,
                    contract_version, selector_version, packer_version,
                    answer_prompt_version, verifier_prompt_version,
                    provider, model, reasoning_effort, cache_key_hash, context.context_hash, context_json,
                    reused_from_qa_run_pk, now,
                ),
            )
            row = conn.execute("SELECT * FROM grounded_qa_runs WHERE qa_run_pk=?", (pk,)).fetchone()
        return self._run(row)

    def update_prepared_identity(
        self, qa_run_pk: str, *, cache_key_hash: str, context_hash: str, context_payload: dict,
    ) -> None:
        context_json = json.dumps(
            context_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        with transaction(self.db_path) as conn:
            row = conn.execute("SELECT status FROM grounded_qa_runs WHERE qa_run_pk=?", (qa_run_pk,)).fetchone()
            if row is None:
                raise KeyError(f"Grounded Q&A run not found: {qa_run_pk}")
            if row["status"] != "PREPARED":
                raise RuntimeError(f"Grounded Q&A run identity is immutable after PREPARED: {qa_run_pk}")
            conn.execute(
                "UPDATE grounded_qa_runs SET cache_key_hash=?, context_hash=?, context_json=? WHERE qa_run_pk=?",
                (cache_key_hash, context_hash, context_json, qa_run_pk),
            )

    def save_plan(
        self, qa_run_pk: str, *, request_key_hash: str, plan: RetrievalPlan,
        provider_call_count: int = 0, input_tokens: int | None = None,
        output_tokens: int | None = None, estimated_cost_usd: float | None = 0.0,
        request_ids: tuple[str, ...] = (), planner_output: dict | None = None,
    ) -> StoredQAPlan:
        now = utc_now_iso()
        plan_pk = new_pk("qaplan")
        plan_json = json.dumps(plan.prompt_payload(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        output_json = None if planner_output is None else json.dumps(
            planner_output, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        with transaction(self.db_path) as conn:
            row = conn.execute("SELECT status FROM grounded_qa_runs WHERE qa_run_pk=?", (qa_run_pk,)).fetchone()
            if row is None:
                raise KeyError(f"Grounded Q&A run not found: {qa_run_pk}")
            if row["status"] != "PREPARED":
                raise RuntimeError(f"Grounded Q&A plan is immutable after PREPARED: {qa_run_pk}")
            conn.execute(
                """INSERT INTO grounded_qa_plans(
                       qa_plan_pk, qa_run_pk, plan_version, planner_mode, planner_prompt_version,
                       request_key_hash, validation_status, plan_json, planner_output_json, validation_error,
                       provider_call_count, input_tokens, output_tokens, estimated_cost_usd, request_ids_json, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?, 'VALID', ?, ?, NULL, ?, ?, ?, ?, ?, ?)""",
                (
                    plan_pk, qa_run_pk, plan.plan_version, plan.planner_mode, plan.planner_prompt_version,
                    request_key_hash, plan_json, output_json, provider_call_count, input_tokens, output_tokens,
                    estimated_cost_usd, json.dumps(list(request_ids), separators=(",", ":")), now,
                ),
            )
            for item in plan.subquestions:
                conn.execute(
                    """INSERT INTO grounded_qa_subquestions(
                           qa_subquestion_pk, qa_run_pk, qa_plan_pk, subquestion_id, position, kind, text,
                           anchor_ids_json, operations_json, relation_types_json, status, coverage_state, created_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PLANNED', NULL, ?)""",
                    (
                        new_pk("qasubq"), qa_run_pk, plan_pk, item.subquestion_id, item.position, item.kind, item.text,
                        json.dumps(list(item.anchor_ids), separators=(",", ":")),
                        json.dumps(list(item.operations), separators=(",", ":")),
                        json.dumps(list(item.relation_types), separators=(",", ":")), now,
                    ),
                )
            stored = conn.execute("SELECT * FROM grounded_qa_plans WHERE qa_plan_pk=?", (plan_pk,)).fetchone()
        return self._plan(stored)

    def save_invalid_plan(
        self, qa_run_pk: str, *, request_key_hash: str, plan_version: str, planner_mode: str,
        planner_prompt_version: str, planner_output: dict | None, validation_error: str,
        provider_call_count: int, input_tokens: int | None, output_tokens: int | None,
        estimated_cost_usd: float | None, request_ids: tuple[str, ...],
    ) -> StoredQAPlan:
        now = utc_now_iso()
        plan_pk = new_pk("qaplan")
        output_json = None if planner_output is None else json.dumps(
            planner_output, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        with transaction(self.db_path) as conn:
            row = conn.execute("SELECT status FROM grounded_qa_runs WHERE qa_run_pk=?", (qa_run_pk,)).fetchone()
            if row is None:
                raise KeyError(f"Grounded Q&A run not found: {qa_run_pk}")
            if row["status"] != "PREPARED":
                raise RuntimeError(f"Grounded Q&A plan is immutable after PREPARED: {qa_run_pk}")
            conn.execute(
                """INSERT INTO grounded_qa_plans(
                       qa_plan_pk, qa_run_pk, plan_version, planner_mode, planner_prompt_version,
                       request_key_hash, validation_status, plan_json, planner_output_json, validation_error,
                       provider_call_count, input_tokens, output_tokens, estimated_cost_usd, request_ids_json, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?, 'INVALID', NULL, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    plan_pk, qa_run_pk, plan_version, planner_mode, planner_prompt_version, request_key_hash,
                    output_json, validation_error[:4000], provider_call_count, input_tokens, output_tokens,
                    estimated_cost_usd, json.dumps(list(request_ids), separators=(",", ":")), now,
                ),
            )
            stored = conn.execute("SELECT * FROM grounded_qa_plans WHERE qa_plan_pk=?", (plan_pk,)).fetchone()
        return self._plan(stored)

    def load_plan(self, qa_run_pk: str) -> StoredQAPlan | None:
        with open_connection(self.db_path) as conn:
            row = conn.execute("SELECT * FROM grounded_qa_plans WHERE qa_run_pk=?", (qa_run_pk,)).fetchone()
        return None if row is None else self._plan(row)

    def load_subquestions(self, qa_run_pk: str) -> tuple[StoredQASubquestion, ...]:
        with open_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM grounded_qa_subquestions WHERE qa_run_pk=? ORDER BY position", (qa_run_pk,)
            ).fetchall()
        return tuple(self._subquestion(row) for row in rows)

    def save_retrieval_execution(self, qa_run_pk: str, execution) -> None:
        now = utc_now_iso()
        status_by_id = dict(execution.subquestion_statuses)
        with transaction(self.db_path) as conn:
            run = conn.execute(
                "SELECT status FROM grounded_qa_runs WHERE qa_run_pk=?", (qa_run_pk,)
            ).fetchone()
            if run is None:
                raise KeyError(f"Grounded Q&A run not found: {qa_run_pk}")
            if run["status"] != "PREPARED":
                raise RuntimeError(f"Grounded Q&A retrieval is immutable after PREPARED: {qa_run_pk}")
            sub_rows = conn.execute(
                "SELECT qa_subquestion_pk, subquestion_id FROM grounded_qa_subquestions WHERE qa_run_pk=?",
                (qa_run_pk,),
            ).fetchall()
            sub_pk_by_id = {row["subquestion_id"]: row["qa_subquestion_pk"] for row in sub_rows}
            for subquestion_id, value in status_by_id.items():
                if subquestion_id not in sub_pk_by_id:
                    raise RuntimeError(f"Retrieval execution referenced unknown subquestion: {subquestion_id}")
                conn.execute(
                    "UPDATE grounded_qa_subquestions SET status=? WHERE qa_run_pk=? AND subquestion_id=?",
                    (value, qa_run_pk, subquestion_id),
                )
            for step in execution.steps:
                sub_pk = sub_pk_by_id.get(step.subquestion_id)
                if sub_pk is None:
                    raise RuntimeError(f"Retrieval step referenced unknown subquestion: {step.subquestion_id}")
                conn.execute(
                    """INSERT INTO grounded_qa_retrieval_steps(
                           qa_retrieval_step_pk, qa_run_pk, qa_subquestion_pk, position, operation_type,
                           hop_depth, graph_run_pk, input_json, result_json, created_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        new_pk("qaretrieval"), qa_run_pk, sub_pk, step.position, step.operation_type,
                        step.hop_depth, step.graph_run_pk,
                        json.dumps(step.input_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                        json.dumps(step.result_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                        now,
                    ),
                )

    def load_retrieval_steps(self, qa_run_pk: str) -> tuple[StoredQARetrievalStep, ...]:
        with open_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM grounded_qa_retrieval_steps WHERE qa_run_pk=? ORDER BY position",
                (qa_run_pk,),
            ).fetchall()
        return tuple(self._retrieval_step(row) for row in rows)

    def save_evidence(self, qa_run_pk: str, items: tuple[GroundedEvidenceItem, ...]) -> None:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            status = conn.execute(
                "SELECT status FROM grounded_qa_runs WHERE qa_run_pk=?",
                (qa_run_pk,),
            ).fetchone()
            if status is None:
                raise KeyError(f"Grounded Q&A run not found: {qa_run_pk}")
            if status["status"] != "PREPARED":
                raise RuntimeError(f"Grounded Q&A evidence is immutable after PREPARED: {qa_run_pk}")
            for position, item in enumerate(items, start=1):
                snapshot = json.dumps(asdict(item), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                conn.execute(
                    """INSERT INTO grounded_qa_evidence(
                           qa_evidence_pk, qa_run_pk, position, citation_id, item_type, channel,
                           lecture_pk, lecture_id, graph_run_pk, resolution_run_pk, verification_run_pk,
                           section_pk, concept_id, accepted_warning, claim_pk, claim_id, override_pk,
                           effective_claim_text, evidence_pk, evidence_role, source_type, source_sha256,
                           relation_pk, relation_evidence_pk, relation_type, excerpt, locator_json,
                           snapshot_json, created_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        new_pk("qaevidence"), qa_run_pk, position, item.citation_id, item.item_type, item.channel,
                        item.lecture_pk, item.lecture_id, item.graph_run_pk, item.resolution_run_pk, item.verification_run_pk,
                        item.section_pk, item.concept_id, int(item.accepted_warning), item.claim_pk, item.claim_id, item.override_pk,
                        item.effective_claim_text, item.evidence_pk, item.evidence_role, item.source_type, item.source_sha256,
                        item.relation_pk, item.relation_evidence_pk, item.relation_type, item.excerpt, item.locator_json,
                        snapshot, now,
                    ),
                )

    def save_comparisons(
        self, qa_run_pk: str, assessments: tuple[ComparisonAssessment, ...],
    ) -> None:
        if not assessments:
            return
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            status = conn.execute(
                "SELECT status FROM grounded_qa_runs WHERE qa_run_pk=?", (qa_run_pk,)
            ).fetchone()
            if status is None:
                raise KeyError(f"Grounded Q&A run not found: {qa_run_pk}")
            if status["status"] != "PREPARED":
                raise RuntimeError(f"Grounded Q&A comparison is immutable after PREPARED: {qa_run_pk}")
            evidence_rows = conn.execute(
                "SELECT qa_evidence_pk, citation_id FROM grounded_qa_evidence WHERE qa_run_pk=?",
                (qa_run_pk,),
            ).fetchall()
            evidence_pk_by_citation = {row["citation_id"]: row["qa_evidence_pk"] for row in evidence_rows}
            for assessment in assessments:
                comparison_pk = new_pk("qacomparison")
                scope_payload = {
                    "subquestion_id": assessment.subquestion_id,
                    "sides": [
                        {"side_label": label, "citation_ids": list(citations)}
                        for label, citations in assessment.sides
                    ],
                    "analyzer_prompt_version": assessment.analyzer_prompt_version,
                    "provider_call_count": assessment.provider_call_count,
                    "input_tokens": assessment.input_tokens,
                    "output_tokens": assessment.output_tokens,
                    "estimated_cost_usd": assessment.estimated_cost_usd,
                    "request_ids": list(assessment.request_ids),
                }
                conn.execute(
                    """INSERT INTO grounded_qa_comparisons(
                           qa_comparison_pk, qa_run_pk, scope_type, variation_class,
                           scope_json, rationale, created_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        comparison_pk, qa_run_pk, assessment.scope_type,
                        assessment.variation_class,
                        json.dumps(scope_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                        assessment.rationale, now,
                    ),
                )
                for side_label, citation_ids in assessment.sides:
                    for citation_id in citation_ids:
                        evidence_pk = evidence_pk_by_citation.get(citation_id)
                        if evidence_pk is None:
                            raise RuntimeError(
                                f"Comparison referenced unstored evidence: {qa_run_pk}/{citation_id}"
                            )
                        conn.execute(
                            """INSERT INTO grounded_qa_comparison_evidence(
                                   qa_comparison_evidence_pk, qa_comparison_pk,
                                   qa_evidence_pk, side_label, created_at
                               ) VALUES (?, ?, ?, ?, ?)""",
                            (new_pk("qacompev"), comparison_pk, evidence_pk, side_label, now),
                        )

    def load_comparisons(self, qa_run_pk: str) -> tuple[StoredQAComparison, ...]:
        with open_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM grounded_qa_comparisons WHERE qa_run_pk=? ORDER BY created_at, qa_comparison_pk",
                (qa_run_pk,),
            ).fetchall()
        return tuple(self._comparison(row) for row in rows)

    def load_comparison_evidence(
        self, qa_comparison_pk: str,
    ) -> tuple[StoredQAComparisonEvidence, ...]:
        with open_connection(self.db_path) as conn:
            rows = conn.execute(
                """SELECT ce.*, e.citation_id
                   FROM grounded_qa_comparison_evidence ce
                   JOIN grounded_qa_evidence e ON e.qa_evidence_pk=ce.qa_evidence_pk
                   WHERE ce.qa_comparison_pk=?
                   ORDER BY ce.side_label, e.position, ce.qa_comparison_evidence_pk""",
                (qa_comparison_pk,),
            ).fetchall()
        return tuple(StoredQAComparisonEvidence(**dict(row)) for row in rows)

    def complete_run(
        self, qa_run_pk: str, *, outcome: str, answer_text: str, reason: str | None,
        answer_units: tuple[AnswerUnit, ...], provider_call_count: int,
        input_tokens: int | None, output_tokens: int | None, estimated_cost_usd: float | None,
        request_ids: tuple[str, ...], coverage_states: dict[str, str] | None = None,
    ) -> StoredQARun:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            status = conn.execute(
                "SELECT status FROM grounded_qa_runs WHERE qa_run_pk=?",
                (qa_run_pk,),
            ).fetchone()
            if status is None:
                raise KeyError(f"Grounded Q&A run not found: {qa_run_pk}")
            if status["status"] != "PREPARED":
                raise RuntimeError(f"Grounded Q&A run is already terminal: {qa_run_pk}")
            conn.execute("DELETE FROM grounded_qa_answer_units WHERE qa_run_pk=?", (qa_run_pk,))
            sub_rows = conn.execute(
                "SELECT qa_subquestion_pk, subquestion_id FROM grounded_qa_subquestions WHERE qa_run_pk=?",
                (qa_run_pk,),
            ).fetchall()
            sub_pk_by_id = {row["subquestion_id"]: row["qa_subquestion_pk"] for row in sub_rows}
            if coverage_states is not None:
                for subquestion_id, coverage_state in coverage_states.items():
                    if subquestion_id not in sub_pk_by_id:
                        raise RuntimeError(f"Coverage referenced unknown subquestion: {subquestion_id}")
                    if coverage_state not in {"COMPLETE", "PARTIAL", "NONE"}:
                        raise RuntimeError(f"Invalid subquestion coverage state: {coverage_state}")
                    conn.execute(
                        "UPDATE grounded_qa_subquestions SET coverage_state=? WHERE qa_run_pk=? AND subquestion_id=?",
                        (coverage_state, qa_run_pk, subquestion_id),
                    )
            for position, unit in enumerate(answer_units, start=1):
                unit_pk = new_pk("qaunit")
                conn.execute(
                    """INSERT INTO grounded_qa_answer_units(
                           qa_answer_unit_pk, qa_run_pk, position, text, citations_json,
                           grounding_verdict, grounding_rationale, created_at
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (unit_pk, qa_run_pk, position, unit.text,
                     json.dumps(list(unit.citations), ensure_ascii=False, separators=(",", ":")),
                     unit.grounding_verdict, unit.grounding_rationale, now),
                )
                for subquestion_id in unit.subquestion_ids:
                    sub_pk = sub_pk_by_id.get(subquestion_id)
                    if sub_pk is None:
                        raise RuntimeError(f"Answer unit referenced unknown subquestion: {subquestion_id}")
                    conn.execute(
                        """INSERT INTO grounded_qa_answer_unit_subquestions(
                               qa_answer_unit_subquestion_pk, qa_answer_unit_pk,
                               qa_subquestion_pk, created_at
                           ) VALUES (?, ?, ?, ?)""",
                        (new_pk("qaunitbind"), unit_pk, sub_pk, now),
                    )
            conn.execute(
                """UPDATE grounded_qa_runs
                   SET status='COMPLETED', outcome=?, answer_text=?, reason=?, provider_call_count=?,
                       input_tokens=?, output_tokens=?, estimated_cost_usd=?, request_ids_json=?,
                       error_code=NULL, error_message=NULL, completed_at=?
                   WHERE qa_run_pk=?""",
                (outcome, answer_text, reason, provider_call_count, input_tokens, output_tokens,
                 estimated_cost_usd, json.dumps(list(request_ids), separators=(",", ":")), now, qa_run_pk),
            )
            row = conn.execute("SELECT * FROM grounded_qa_runs WHERE qa_run_pk=?", (qa_run_pk,)).fetchone()
        return self._run(row)

    def fail_run(
        self, qa_run_pk: str, *, error_code: str, error_message: str,
        provider_call_count: int = 0, input_tokens: int | None = None,
        output_tokens: int | None = None, estimated_cost_usd: float | None = None,
        request_ids: tuple[str, ...] = (),
    ) -> None:
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            status = conn.execute(
                "SELECT status FROM grounded_qa_runs WHERE qa_run_pk=?",
                (qa_run_pk,),
            ).fetchone()
            if status is None:
                raise KeyError(f"Grounded Q&A run not found: {qa_run_pk}")
            if status["status"] != "PREPARED":
                raise RuntimeError(f"Grounded Q&A run is already terminal: {qa_run_pk}")
            conn.execute(
                """UPDATE grounded_qa_runs
                   SET status='FAILED', error_code=?, error_message=?, provider_call_count=?,
                       input_tokens=?, output_tokens=?, estimated_cost_usd=?, request_ids_json=?, completed_at=?
                   WHERE qa_run_pk=?""",
                (
                    error_code, error_message[:4000], provider_call_count,
                    input_tokens, output_tokens, estimated_cost_usd,
                    json.dumps(list(request_ids), separators=(",", ":")), now, qa_run_pk,
                ),
            )

    def copy_completed(self, source: StoredQARun, target_qa_run_pk: str) -> StoredQARun:
        if source.status != "COMPLETED":
            raise ValueError(f"Reusable Q&A source is not completed: {source.qa_run_pk}")
        now = utc_now_iso()
        with transaction(self.db_path) as conn:
            target = conn.execute(
                "SELECT status FROM grounded_qa_runs WHERE qa_run_pk=?",
                (target_qa_run_pk,),
            ).fetchone()
            if target is None:
                raise KeyError(f"Grounded Q&A run not found: {target_qa_run_pk}")
            if target["status"] != "PREPARED":
                raise RuntimeError(f"Grounded Q&A run is already terminal: {target_qa_run_pk}")
            ev = conn.execute(
                "SELECT * FROM grounded_qa_evidence WHERE qa_run_pk=? ORDER BY position",
                (source.qa_run_pk,),
            ).fetchall()
            evidence_pk_map: dict[str, str] = {}
            for row in ev:
                data = dict(row)
                source_evidence_pk = data["qa_evidence_pk"]
                target_evidence_pk = new_pk("qaevidence")
                evidence_pk_map[source_evidence_pk] = target_evidence_pk
                data["qa_evidence_pk"] = target_evidence_pk
                data["qa_run_pk"] = target_qa_run_pk
                data["created_at"] = now
                cols = list(data)
                conn.execute(
                    f"INSERT INTO grounded_qa_evidence({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
                    tuple(data[c] for c in cols),
                )
            units = conn.execute(
                "SELECT * FROM grounded_qa_answer_units WHERE qa_run_pk=? ORDER BY position",
                (source.qa_run_pk,),
            ).fetchall()
            unit_pk_map: dict[str, str] = {}
            for row in units:
                data = dict(row)
                source_unit_pk = data["qa_answer_unit_pk"]
                target_unit_pk = new_pk("qaunit")
                unit_pk_map[source_unit_pk] = target_unit_pk
                data["qa_answer_unit_pk"] = target_unit_pk
                data["qa_run_pk"] = target_qa_run_pk
                data["created_at"] = now
                cols = list(data)
                conn.execute(
                    f"INSERT INTO grounded_qa_answer_units({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
                    tuple(data[c] for c in cols),
                )
            plan_row = conn.execute(
                "SELECT * FROM grounded_qa_plans WHERE qa_run_pk=?",
                (source.qa_run_pk,),
            ).fetchone()
            if plan_row is not None:
                plan_data = dict(plan_row)
                source_plan_pk = plan_data["qa_plan_pk"]
                target_plan_pk = new_pk("qaplan")
                plan_data["qa_plan_pk"] = target_plan_pk
                plan_data["qa_run_pk"] = target_qa_run_pk
                plan_data["provider_call_count"] = 0
                plan_data["input_tokens"] = 0
                plan_data["output_tokens"] = 0
                plan_data["estimated_cost_usd"] = 0.0
                plan_data["request_ids_json"] = "[]"
                plan_data["created_at"] = now
                cols = list(plan_data)
                conn.execute(
                    f"INSERT INTO grounded_qa_plans({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
                    tuple(plan_data[c] for c in cols),
                )
                sub_rows = conn.execute(
                    "SELECT * FROM grounded_qa_subquestions WHERE qa_run_pk=? ORDER BY position",
                    (source.qa_run_pk,),
                ).fetchall()
                sub_pk_map: dict[str, str] = {}
                for sub_row in sub_rows:
                    sub_data = dict(sub_row)
                    source_sub_pk = sub_data["qa_subquestion_pk"]
                    target_sub_pk = new_pk("qasubq")
                    sub_pk_map[source_sub_pk] = target_sub_pk
                    sub_data["qa_subquestion_pk"] = target_sub_pk
                    sub_data["qa_run_pk"] = target_qa_run_pk
                    sub_data["qa_plan_pk"] = target_plan_pk
                    sub_data["created_at"] = now
                    cols = list(sub_data)
                    conn.execute(
                        f"INSERT INTO grounded_qa_subquestions({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
                        tuple(sub_data[c] for c in cols),
                    )
                retrieval_rows = conn.execute(
                    "SELECT * FROM grounded_qa_retrieval_steps WHERE qa_run_pk=? ORDER BY position",
                    (source.qa_run_pk,),
                ).fetchall()
                for retrieval_row in retrieval_rows:
                    data = dict(retrieval_row)
                    data["qa_retrieval_step_pk"] = new_pk("qaretrieval")
                    data["qa_run_pk"] = target_qa_run_pk
                    source_sub_pk = data.get("qa_subquestion_pk")
                    data["qa_subquestion_pk"] = sub_pk_map.get(source_sub_pk) if source_sub_pk else None
                    data["created_at"] = now
                    cols = list(data)
                    conn.execute(
                        f"INSERT INTO grounded_qa_retrieval_steps({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
                        tuple(data[c] for c in cols),
                    )

                comparison_rows = conn.execute(
                    "SELECT * FROM grounded_qa_comparisons WHERE qa_run_pk=? ORDER BY created_at, qa_comparison_pk",
                    (source.qa_run_pk,),
                ).fetchall()
                comparison_pk_map: dict[str, str] = {}
                for comparison_row in comparison_rows:
                    data = dict(comparison_row)
                    source_comparison_pk = data["qa_comparison_pk"]
                    target_comparison_pk = new_pk("qacomparison")
                    comparison_pk_map[source_comparison_pk] = target_comparison_pk
                    data["qa_comparison_pk"] = target_comparison_pk
                    data["qa_run_pk"] = target_qa_run_pk
                    scope_payload = json.loads(data["scope_json"])
                    scope_payload["provider_call_count"] = 0
                    scope_payload["input_tokens"] = 0
                    scope_payload["output_tokens"] = 0
                    scope_payload["estimated_cost_usd"] = 0.0
                    scope_payload["request_ids"] = []
                    data["scope_json"] = json.dumps(
                        scope_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                    )
                    data["created_at"] = now
                    cols = list(data)
                    conn.execute(
                        f"INSERT INTO grounded_qa_comparisons({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
                        tuple(data[c] for c in cols),
                    )
                comparison_evidence_rows = conn.execute(
                    """SELECT ce.* FROM grounded_qa_comparison_evidence ce
                       JOIN grounded_qa_comparisons c ON c.qa_comparison_pk=ce.qa_comparison_pk
                       WHERE c.qa_run_pk=?""",
                    (source.qa_run_pk,),
                ).fetchall()
                for comparison_evidence_row in comparison_evidence_rows:
                    data = dict(comparison_evidence_row)
                    data["qa_comparison_evidence_pk"] = new_pk("qacompev")
                    data["qa_comparison_pk"] = comparison_pk_map[data["qa_comparison_pk"]]
                    data["qa_evidence_pk"] = evidence_pk_map[data["qa_evidence_pk"]]
                    data["created_at"] = now
                    cols = list(data)
                    conn.execute(
                        f"INSERT INTO grounded_qa_comparison_evidence({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
                        tuple(data[c] for c in cols),
                    )

                answer_bind_rows = conn.execute(
                    """SELECT b.* FROM grounded_qa_answer_unit_subquestions b
                       JOIN grounded_qa_answer_units u ON u.qa_answer_unit_pk=b.qa_answer_unit_pk
                       WHERE u.qa_run_pk=?""",
                    (source.qa_run_pk,),
                ).fetchall()
                for bind_row in answer_bind_rows:
                    data = dict(bind_row)
                    data["qa_answer_unit_subquestion_pk"] = new_pk("qaunitbind")
                    data["qa_answer_unit_pk"] = unit_pk_map[data["qa_answer_unit_pk"]]
                    data["qa_subquestion_pk"] = sub_pk_map[data["qa_subquestion_pk"]]
                    data["created_at"] = now
                    cols = list(data)
                    conn.execute(
                        f"INSERT INTO grounded_qa_answer_unit_subquestions({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
                        tuple(data[c] for c in cols),
                    )

            conn.execute(
                """UPDATE grounded_qa_runs
                   SET status='COMPLETED', outcome=?, answer_text=?, reason=?, provider_call_count=0,
                       input_tokens=0, output_tokens=0, estimated_cost_usd=0.0, request_ids_json='[]', completed_at=?
                   WHERE qa_run_pk=?""",
                (source.outcome, source.answer_text, source.reason, now, target_qa_run_pk),
            )
            row = conn.execute("SELECT * FROM grounded_qa_runs WHERE qa_run_pk=?", (target_qa_run_pk,)).fetchone()
        return self._run(row)

    def get_run(self, qa_run_pk: str) -> StoredQARun | None:
        with open_connection(self.db_path) as conn:
            row = conn.execute("SELECT * FROM grounded_qa_runs WHERE qa_run_pk=?", (qa_run_pk,)).fetchone()
        return None if row is None else self._run(row)

    def list_runs(self, *, course_pk: str | None = None, limit: int = 50) -> list[StoredQARun]:
        if limit <= 0:
            raise ValueError("limit must be positive")
        with open_connection(self.db_path) as conn:
            if course_pk is None:
                rows = conn.execute(
                    "SELECT * FROM grounded_qa_runs ORDER BY created_at DESC, qa_run_pk DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT q.* FROM grounded_qa_runs q
                       JOIN search_corpus_runs s ON s.search_corpus_run_pk=q.search_corpus_run_pk
                       WHERE s.course_pk=? ORDER BY q.created_at DESC, q.qa_run_pk DESC LIMIT ?""",
                    (course_pk, limit),
                ).fetchall()
        return [self._run(r) for r in rows]

    def load_evidence(self, qa_run_pk: str) -> tuple[GroundedEvidenceItem, ...]:
        with open_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT citation_id, snapshot_json FROM grounded_qa_evidence WHERE qa_run_pk=? ORDER BY position",
                (qa_run_pk,),
            ).fetchall()
        items: list[GroundedEvidenceItem] = []
        for row in rows:
            payload = json.loads(row["snapshot_json"])
            item = GroundedEvidenceItem(**payload)
            if item.citation_id != row["citation_id"]:
                raise RuntimeError(f"Grounded Q&A evidence snapshot citation mismatch: {qa_run_pk}/{row['citation_id']}")
            items.append(item)
        return tuple(items)

    def load_result(
        self, qa_run_pk: str, *,
        evidence_items: tuple[GroundedEvidenceItem, ...] | None = None,
    ) -> GroundedQAResult:
        run = self.get_run(qa_run_pk)
        if run is None:
            raise KeyError(f"Grounded Q&A run not found: {qa_run_pk}")
        with open_connection(self.db_path) as conn:
            rows = conn.execute(
                """SELECT qa_answer_unit_pk, text, citations_json, grounding_verdict, grounding_rationale
                   FROM grounded_qa_answer_units WHERE qa_run_pk=? ORDER BY position""",
                (qa_run_pk,),
            ).fetchall()
            binding_rows = conn.execute(
                """SELECT b.qa_answer_unit_pk, s.subquestion_id, s.kind
                   FROM grounded_qa_answer_unit_subquestions b
                   JOIN grounded_qa_subquestions s ON s.qa_subquestion_pk=b.qa_subquestion_pk
                   JOIN grounded_qa_answer_units u ON u.qa_answer_unit_pk=b.qa_answer_unit_pk
                   WHERE u.qa_run_pk=?
                   ORDER BY u.position, s.position""",
                (qa_run_pk,),
            ).fetchall()
        subquestions_by_unit: dict[str, list[str]] = {}
        comparative_by_unit: dict[str, bool] = {}
        for row in binding_rows:
            unit_pk = row["qa_answer_unit_pk"]
            subquestions_by_unit.setdefault(unit_pk, []).append(row["subquestion_id"])
            if row["kind"] in {"COMPARE_LECTURES", "COMPARE_CONCEPTS"}:
                comparative_by_unit[unit_pk] = True
        units = tuple(
            AnswerUnit(
                text=r["text"],
                citations=tuple(json.loads(r["citations_json"])),
                subquestion_ids=tuple(subquestions_by_unit.get(r["qa_answer_unit_pk"], ())),
                is_comparative=comparative_by_unit.get(r["qa_answer_unit_pk"], False),
                grounding_verdict=r["grounding_verdict"],
                grounding_rationale=r["grounding_rationale"],
            )
            for r in rows
        )
        if evidence_items is None:
            evidence_items = self.load_evidence(qa_run_pk)
        return GroundedQAResult(
            qa_run_pk=run.qa_run_pk,
            search_corpus_run_pk=run.search_corpus_run_pk,
            question=run.question,
            outcome=run.outcome or "",
            answer_text=run.answer_text or "",
            reason=run.reason,
            answer_units=units,
            evidence_items=evidence_items,
            reused=run.reused_from_qa_run_pk is not None,
            reused_from_qa_run_pk=run.reused_from_qa_run_pk,
            provider_call_count=run.provider_call_count,
            input_tokens=run.input_tokens,
            output_tokens=run.output_tokens,
            estimated_cost_usd=run.estimated_cost_usd,
        )

    def coverage_metrics(self, qa_run_pk: str) -> QACoverageMetrics:
        with open_connection(self.db_path) as conn:
            sub_rows = conn.execute(
                "SELECT coverage_state FROM grounded_qa_subquestions WHERE qa_run_pk=? ORDER BY position",
                (qa_run_pk,),
            ).fetchall()
            unit_rows = conn.execute(
                """SELECT grounding_verdict, citations_json
                   FROM grounded_qa_answer_units WHERE qa_run_pk=? ORDER BY position""",
                (qa_run_pk,),
            ).fetchall()
        subquestion_count = len(sub_rows)
        covered = sum(1 for row in sub_rows if row["coverage_state"] in {"COMPLETE", "PARTIAL"})
        if subquestion_count == 0:
            coverage = "NONE"
            subquestion_coverage = 0.0
        else:
            subquestion_coverage = covered / subquestion_count
            if covered == subquestion_count:
                coverage = "COMPLETE"
            elif covered:
                coverage = "PARTIAL"
            else:
                coverage = "NONE"
        factual_count = len(unit_rows)
        supported_count = sum(1 for row in unit_rows if row["grounding_verdict"] == "SUPPORTED")
        citation_supported = sum(
            1 for row in unit_rows
            if row["grounding_verdict"] == "SUPPORTED" and bool(json.loads(row["citations_json"]))
        )
        citation_coverage = citation_supported / factual_count if factual_count else 0.0
        return QACoverageMetrics(
            coverage=coverage,
            subquestion_count=subquestion_count,
            covered_subquestion_count=covered,
            subquestion_coverage=subquestion_coverage,
            factual_answer_unit_count=factual_count,
            supported_answer_unit_count=supported_count,
            citation_coverage=citation_coverage,
        )
