from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
from pathlib import Path
from typing import Any

from lecturevault.db.connection import open_connection
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.search.models import (
    SearchClaim,
    SearchEvidence,
    SearchHit,
    SearchRelation,
    SearchRelationEvidence,
    SearchResponse,
    SearchSummary,
)
from lecturevault.search.retrieval import SearchRetriever

from .backend import GroundedQAError
from .planning import RetrievalPlan, SeedAnchor


EXECUTOR_VERSION = "stage1332-retrieval-executor-v1"
_CANONICAL_OPERATION_ORDER = (
    "SEARCH_SUBQUESTION",
    "FETCH_SECTION_EVIDENCE",
    "EXPAND_GRAPH",
    "FETCH_RELATION_PROVENANCE",
    "FETCH_ENDPOINT_EVIDENCE",
    "GROUP_BY_LECTURE",
)


@dataclass(frozen=True)
class RetrievalStep:
    subquestion_id: str
    position: int
    operation_type: str
    hop_depth: int
    graph_run_pk: str | None
    input_payload: dict[str, Any]
    result_payload: dict[str, Any]


@dataclass(frozen=True)
class RetrievalExecution:
    response: SearchResponse
    steps: tuple[RetrievalStep, ...]
    allowed_relation_pks: tuple[str, ...]
    relation_scope_active: bool
    subquestion_statuses: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class _TraversalEdge:
    graph_run_pk: str
    relation_pk: str
    relation_type: str
    source_concept_pk: str
    target_concept_pk: str
    source_name: str
    target_name: str
    from_concept_pk: str
    to_concept_pk: str
    endpoint_section_pk: str
    relation_evidence_pks: tuple[str, ...]

    def payload(self) -> dict[str, Any]:
        return {
            "graph_run_pk": self.graph_run_pk,
            "relation_pk": self.relation_pk,
            "relation_type": self.relation_type,
            "source_concept_pk": self.source_concept_pk,
            "target_concept_pk": self.target_concept_pk,
            "source_name": self.source_name,
            "target_name": self.target_name,
            "from_concept_pk": self.from_concept_pk,
            "to_concept_pk": self.to_concept_pk,
            "endpoint_section_pk": self.endpoint_section_pk,
            "relation_evidence_pks": list(self.relation_evidence_pks),
        }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


class MultiHopRetrievalExecutor:
    """Deterministic Stage 13.3.2 retrieval executor.

    The executor may navigate a validated graph, but it never creates answer
    evidence. It only produces additional provenance-scoped SearchHit bundles;
    the Stage 13.2 GroundedEvidenceSelector remains the authority that turns
    those bundles into citation-eligible evidence.
    """

    def __init__(self, repository: LectureVaultRepository):
        self.repository = repository
        self.retriever = SearchRetriever(repository)

    @staticmethod
    def _merge_hit(existing: SearchHit | None, incoming: SearchHit) -> SearchHit:
        if existing is None:
            return incoming
        # Prefer the richer bundle while retaining the strongest retrieval score
        # and all audit match labels.
        richer = incoming if (
            len(incoming.claims) + len(incoming.summaries) + len(incoming.relations)
            >= len(existing.claims) + len(existing.summaries) + len(existing.relations)
        ) else existing
        return replace(
            richer,
            rank=min(existing.rank, incoming.rank),
            score=max(existing.score, incoming.score),
            match_types=tuple(dict.fromkeys(existing.match_types + incoming.match_types)),
        )

    @staticmethod
    def _resolution_held_sections(conn, member) -> set[str]:
        row = conn.execute(
            "SELECT status, artifact_path, artifact_sha256 FROM verification_resolution_runs WHERE resolution_run_pk=?",
            (member.resolution_run_pk,),
        ).fetchone()
        if row is None or row["status"] != "COMPLETED":
            raise GroundedQAError(f"Completed resolution run not found: {member.resolution_run_pk}")
        if not row["artifact_path"] or not row["artifact_sha256"]:
            raise GroundedQAError(f"Resolution artifact provenance missing: {member.resolution_run_pk}")
        path = Path(row["artifact_path"])
        if not path.is_file():
            raise GroundedQAError(f"Resolution artifact missing: {path}")
        if _sha256_file(path) != row["artifact_sha256"]:
            raise GroundedQAError(f"Resolution artifact hash mismatch: {member.resolution_run_pk}")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # pragma: no cover - defensive corruption guard
            raise GroundedQAError(f"Resolution artifact is not valid JSON: {member.resolution_run_pk}") from exc
        if payload.get("resolution_run_pk") != member.resolution_run_pk:
            raise GroundedQAError(f"Resolution artifact lineage mismatch: {member.resolution_run_pk}")
        return set(payload.get("effective_held_section_pks") or ())

    @staticmethod
    def _claim_supported(conn, verification_run_pk: str, claim_pk: str) -> bool:
        row = conn.execute(
            """SELECT verdict FROM verification_results
               WHERE verification_run_pk=? AND target_type='ATOMIC_CLAIM'
                 AND target_pk=? AND dimension='CLAIM_GROUNDING'
               ORDER BY created_at DESC, result_pk DESC LIMIT 1""",
            (verification_run_pk, claim_pk),
        ).fetchone()
        return row is not None and row["verdict"] == "SUPPORTED"

    def _valid_relation_evidence(self, conn, *, member, relation_pk: str, held_sections: set[str]) -> tuple[str, ...]:
        rows = conn.execute(
            """SELECT re.relation_evidence_pk, re.claim_pk, re.evidence_pk, e.evidence_role
               FROM knowledge_relation_evidence re
               JOIN claim_evidence_spans e
                 ON e.evidence_pk=re.evidence_pk AND e.claim_pk=re.claim_pk
               WHERE re.relation_pk=?
               ORDER BY re.relation_evidence_pk""",
            (relation_pk,),
        ).fetchall()
        valid: list[str] = []
        for row in rows:
            if row["evidence_role"] != "CLAIM_SUPPORT":
                continue
            if not self._claim_supported(conn, member.verification_run_pk, row["claim_pk"]):
                continue
            sections = conn.execute(
                """SELECT s.section_pk
                   FROM note_concept_sections s
                   JOIN concept_group_memberships gm ON gm.concept_pk=s.concept_pk
                   WHERE s.note_run_pk=? AND gm.claim_pk=?
                   ORDER BY s.section_order, s.section_pk""",
                (member.resolved_note_run_pk, row["claim_pk"]),
            ).fetchall()
            if len(sections) != 1 or sections[0]["section_pk"] in held_sections:
                continue
            valid.append(row["relation_evidence_pk"])
        return tuple(valid)

    def _load_full_hit(
        self,
        conn,
        *,
        member,
        section_pk: str,
        score: float,
        match_types: tuple[str, ...],
    ) -> SearchHit:
        lecture = conn.execute("SELECT * FROM lectures WHERE lecture_pk=?", (member.lecture_pk,)).fetchone()
        section = conn.execute(
            "SELECT * FROM note_concept_sections WHERE section_pk=? AND note_run_pk=?",
            (section_pk, member.resolved_note_run_pk),
        ).fetchone()
        if lecture is None or section is None:
            raise GroundedQAError(f"Executor section escaped pinned note lineage: {member.graph_run_pk}/{section_pk}")
        gate = conn.execute(
            """SELECT gate_status FROM publication_gates
               WHERE verification_run_pk=? AND target_type='CONCEPT_SECTION' AND target_pk=?""",
            (member.verification_run_pk, section_pk),
        ).fetchone()
        gate_status = gate["gate_status"] if gate else None
        if section["concept_class"] == "ACADEMIC":
            channel = "ACADEMIC_VERIFIED" if gate_status == "READY" else "ACADEMIC_HELD"
        elif section["concept_class"] == "LAB_PROCEDURE":
            channel = "LAB_PROCEDURE"
        elif section["concept_class"] == "ADMINISTRATIVE":
            channel = "ADMINISTRATIVE"
        else:
            channel = "OTHER"

        mention = conn.execute(
            """SELECT m.*, k.canonical_name_en, k.canonical_name_ko
               FROM knowledge_concept_mentions m
               JOIN knowledge_concepts k ON k.knowledge_concept_pk=m.knowledge_concept_pk
               WHERE m.graph_run_pk=? AND m.section_pk=?""",
            (member.graph_run_pk, section_pk),
        ).fetchone()
        knowledge_pk = mention["knowledge_concept_pk"] if mention else None
        summaries = tuple(
            SearchSummary(**dict(row))
            for row in conn.execute(
                """SELECT summary_unit_pk, pair_id, language, text FROM note_summary_units
                   WHERE note_run_pk=? AND section_pk=? ORDER BY position, language""",
                (member.resolved_note_run_pk, section_pk),
            ).fetchall()
        )
        claim_rows = conn.execute(
            """SELECT c.claim_pk, c.claim_id, c.claim_text, c.source_language, c.claim_category
               FROM concept_group_memberships gm
               JOIN atomic_claims c ON c.claim_pk=gm.claim_pk
               WHERE gm.concept_pk=? ORDER BY gm.member_order, c.claim_id""",
            (section["concept_pk"],),
        ).fetchall()
        claims: list[SearchClaim] = []
        for claim in claim_rows:
            evidence = tuple(
                SearchEvidence(**dict(row))
                for row in conn.execute(
                    """SELECT evidence_pk, claim_pk, source_type, segment_id, excerpt, start_sec, end_sec,
                              resource_pk, version_pk, block_pk, locator_json
                       FROM claim_evidence_spans WHERE claim_pk=? ORDER BY created_at, evidence_pk""",
                    (claim["claim_pk"],),
                ).fetchall()
            )
            claims.append(
                SearchClaim(
                    claim_pk=claim["claim_pk"],
                    claim_id=claim["claim_id"],
                    claim_text=claim["claim_text"],
                    source_language=claim["source_language"],
                    claim_category=claim["claim_category"],
                    evidence=evidence,
                )
            )

        relations: list[SearchRelation] = []
        if knowledge_pk and channel == "ACADEMIC_VERIFIED":
            rel_rows = conn.execute(
                """SELECT r.*, sk.canonical_name_en AS source_name, tk.canonical_name_en AS target_name
                   FROM knowledge_relations r
                   JOIN knowledge_concepts sk ON sk.knowledge_concept_pk=r.source_knowledge_concept_pk
                   JOIN knowledge_concepts tk ON tk.knowledge_concept_pk=r.target_knowledge_concept_pk
                   WHERE r.graph_run_pk=?
                     AND (r.source_knowledge_concept_pk=? OR r.target_knowledge_concept_pk=?)
                   ORDER BY r.created_at, r.relation_pk""",
                (member.graph_run_pk, knowledge_pk, knowledge_pk),
            ).fetchall()
            for relation in rel_rows:
                relation_evidence = tuple(
                    SearchRelationEvidence(**dict(row))
                    for row in conn.execute(
                        """SELECT relation_evidence_pk, claim_pk, evidence_pk
                           FROM knowledge_relation_evidence WHERE relation_pk=? ORDER BY relation_evidence_pk""",
                        (relation["relation_pk"],),
                    ).fetchall()
                )
                relations.append(
                    SearchRelation(
                        relation_pk=relation["relation_pk"],
                        relation_type=relation["relation_type"],
                        source_concept_pk=relation["source_knowledge_concept_pk"],
                        source_name=relation["source_name"],
                        target_concept_pk=relation["target_knowledge_concept_pk"],
                        target_name=relation["target_name"],
                        rationale=relation["rationale"],
                        direction="OUT" if relation["source_knowledge_concept_pk"] == knowledge_pk else "IN",
                        evidence=relation_evidence,
                    )
                )

        return SearchHit(
            rank=9999,
            score=score,
            channel=channel,
            lecture_id=lecture["lecture_id"],
            lecture_date=lecture["lecture_date"],
            graph_run_pk=member.graph_run_pk,
            section_pk=section_pk,
            concept_id=section["concept_id"],
            concept_class=section["concept_class"],
            display_name_en=section["display_name_en"],
            display_name_ko=section["display_name_ko"],
            knowledge_concept_pk=knowledge_pk,
            gate_status=gate_status,
            match_types=match_types,
            claims=tuple(claims),
            summaries=summaries,
            relations=tuple(relations),
        )

    def _expand(
        self,
        conn,
        *,
        member,
        root_concepts: tuple[str, ...],
        max_hops: int,
        relation_types: tuple[str, ...],
        held_sections: set[str],
    ) -> tuple[tuple[_TraversalEdge, ...], dict[int, tuple[str, ...]]]:
        if max_hops <= 0 or not root_concepts:
            return (), {}
        allowed_types = set(relation_types)
        visited = set(root_concepts)
        frontier = set(root_concepts)
        edges: list[_TraversalEdge] = []
        seen_relation_pks: set[str] = set()
        endpoints_by_hop: dict[int, tuple[str, ...]] = {}
        for hop in range(1, max_hops + 1):
            next_frontier: set[str] = set()
            hop_sections: list[str] = []
            for concept_pk in sorted(frontier):
                rel_rows = conn.execute(
                    """SELECT r.*, sk.canonical_name_en AS source_name, tk.canonical_name_en AS target_name
                       FROM knowledge_relations r
                       JOIN knowledge_concepts sk ON sk.knowledge_concept_pk=r.source_knowledge_concept_pk
                       JOIN knowledge_concepts tk ON tk.knowledge_concept_pk=r.target_knowledge_concept_pk
                       WHERE r.graph_run_pk=?
                         AND (r.source_knowledge_concept_pk=? OR r.target_knowledge_concept_pk=?)
                       ORDER BY r.created_at, r.relation_pk""",
                    (member.graph_run_pk, concept_pk, concept_pk),
                ).fetchall()
                for relation in rel_rows:
                    if relation["relation_pk"] in seen_relation_pks:
                        continue
                    if allowed_types and relation["relation_type"] not in allowed_types:
                        continue
                    valid_evidence = self._valid_relation_evidence(
                        conn,
                        member=member,
                        relation_pk=relation["relation_pk"],
                        held_sections=held_sections,
                    )
                    if not valid_evidence:
                        continue
                    neighbor = (
                        relation["target_knowledge_concept_pk"]
                        if relation["source_knowledge_concept_pk"] == concept_pk
                        else relation["source_knowledge_concept_pk"]
                    )
                    mention = conn.execute(
                        """SELECT section_pk FROM knowledge_concept_mentions
                           WHERE graph_run_pk=? AND knowledge_concept_pk=?""",
                        (member.graph_run_pk, neighbor),
                    ).fetchone()
                    if mention is None or mention["section_pk"] in held_sections:
                        continue
                    seen_relation_pks.add(relation["relation_pk"])
                    edge = _TraversalEdge(
                        graph_run_pk=member.graph_run_pk,
                        relation_pk=relation["relation_pk"],
                        relation_type=relation["relation_type"],
                        source_concept_pk=relation["source_knowledge_concept_pk"],
                        target_concept_pk=relation["target_knowledge_concept_pk"],
                        source_name=relation["source_name"],
                        target_name=relation["target_name"],
                        from_concept_pk=concept_pk,
                        to_concept_pk=neighbor,
                        endpoint_section_pk=mention["section_pk"],
                        relation_evidence_pks=valid_evidence,
                    )
                    edges.append(edge)
                    hop_sections.append(mention["section_pk"])
                    if neighbor not in visited:
                        visited.add(neighbor)
                        next_frontier.add(neighbor)
            endpoints_by_hop[hop] = tuple(dict.fromkeys(hop_sections))
            frontier = next_frontier
            if not frontier:
                break
        return tuple(edges), endpoints_by_hop

    def execute(
        self,
        *,
        plan: RetrievalPlan,
        seed_response: SearchResponse,
        seed_catalog: tuple[SeedAnchor, ...],
        lecture_id: str | None,
    ) -> RetrievalExecution:
        memberships = {
            member.graph_run_pk: member
            for member in self.repository.list_search_corpus_memberships(seed_response.search_corpus_run_pk)
        }
        catalog_by_id = {item.anchor_id: item for item in seed_catalog}
        hit_by_anchor = {
            f"S{index:03d}": hit for index, hit in enumerate(seed_response.hits, start=1)
        }
        merged: dict[tuple[str, str], SearchHit] = {
            (hit.graph_run_pk, hit.section_pk): hit for hit in seed_response.hits
        }
        # When graph retrieval is active, only relations that pass the executor's
        # exact provenance checks are eligible for downstream citation. Seed
        # relations are not implicitly trusted.
        allowed_relations: set[str] = set()
        relation_scope_active = False
        steps: list[RetrievalStep] = []
        step_position = 0
        statuses: list[tuple[str, str]] = []

        with open_connection(self.repository.db_path) as conn:
            held_cache = {
                graph_pk: self._resolution_held_sections(conn, member)
                for graph_pk, member in memberships.items()
            }
            for subquestion in plan.subquestions:
                requested = set(subquestion.operations)
                local_hits: list[SearchHit] = []
                traversed_edges: list[_TraversalEdge] = []
                endpoints_by_graph: dict[str, set[str]] = {}
                roots_by_graph: dict[str, set[str]] = {}

                for anchor_id in subquestion.anchor_ids:
                    anchor = catalog_by_id.get(anchor_id)
                    hit = hit_by_anchor.get(anchor_id)
                    if anchor is None or hit is None:
                        raise GroundedQAError(f"Validated plan anchor disappeared before execution: {anchor_id}")
                    member = memberships.get(anchor.graph_run_pk)
                    if member is None:
                        raise GroundedQAError(f"Planner anchor escaped search-corpus lineage: {anchor.graph_run_pk}")
                    if lecture_id is not None and anchor.lecture_id != lecture_id:
                        raise GroundedQAError("Executor would broaden the explicit lecture filter")
                    if anchor.knowledge_concept_pk and anchor.section_pk not in held_cache[anchor.graph_run_pk]:
                        roots_by_graph.setdefault(anchor.graph_run_pk, set()).add(anchor.knowledge_concept_pk)

                if "SEARCH_SUBQUESTION" in requested:
                    searched = self.retriever.search(
                        search_corpus_run_pk=seed_response.search_corpus_run_pk,
                        query=subquestion.text,
                        lecture_id=lecture_id,
                        limit=8,
                    )
                    local_hits.extend(searched.hits)
                    for hit in searched.hits:
                        if hit.knowledge_concept_pk and hit.section_pk not in held_cache.get(hit.graph_run_pk, set()):
                            roots_by_graph.setdefault(hit.graph_run_pk, set()).add(hit.knowledge_concept_pk)
                    step_position += 1
                    steps.append(
                        RetrievalStep(
                            subquestion_id=subquestion.subquestion_id,
                            position=step_position,
                            operation_type="SEARCH_SUBQUESTION",
                            hop_depth=0,
                            graph_run_pk=None,
                            input_payload={"query": subquestion.text, "lecture_filter": lecture_id},
                            result_payload={
                                "hit_count": len(searched.hits),
                                "sections": [
                                    {"graph_run_pk": hit.graph_run_pk, "section_pk": hit.section_pk}
                                    for hit in searched.hits
                                ],
                            },
                        )
                    )

                if "FETCH_SECTION_EVIDENCE" in requested:
                    fetched: list[dict[str, str]] = []
                    for anchor_id in subquestion.anchor_ids:
                        anchor = catalog_by_id[anchor_id]
                        member = memberships[anchor.graph_run_pk]
                        full = self._load_full_hit(
                            conn,
                            member=member,
                            section_pk=anchor.section_pk,
                            score=float(anchor.score),
                            match_types=("PLAN_ANCHOR",),
                        )
                        local_hits.append(full)
                        fetched.append({"anchor_id": anchor_id, "graph_run_pk": anchor.graph_run_pk, "section_pk": anchor.section_pk})
                    step_position += 1
                    steps.append(
                        RetrievalStep(
                            subquestion_id=subquestion.subquestion_id,
                            position=step_position,
                            operation_type="FETCH_SECTION_EVIDENCE",
                            hop_depth=0,
                            graph_run_pk=None,
                            input_payload={"anchor_ids": list(subquestion.anchor_ids)},
                            result_payload={"sections": fetched},
                        )
                    )

                if "EXPAND_GRAPH" in requested:
                    relation_scope_active = True
                    for graph_run_pk in sorted(roots_by_graph):
                        member = memberships.get(graph_run_pk)
                        if member is None:
                            raise GroundedQAError(f"Graph expansion escaped search-corpus lineage: {graph_run_pk}")
                        edges, hop_sections = self._expand(
                            conn,
                            member=member,
                            root_concepts=tuple(sorted(roots_by_graph[graph_run_pk])),
                            max_hops=plan.max_graph_hops,
                            relation_types=subquestion.relation_types,
                            held_sections=held_cache[graph_run_pk],
                        )
                        traversed_edges.extend(edges)
                        for hop, section_pks in hop_sections.items():
                            endpoints_by_graph.setdefault(graph_run_pk, set()).update(section_pks)
                            hop_edges = [edge.payload() for edge in edges if edge.endpoint_section_pk in set(section_pks)]
                            step_position += 1
                            steps.append(
                                RetrievalStep(
                                    subquestion_id=subquestion.subquestion_id,
                                    position=step_position,
                                    operation_type="EXPAND_GRAPH",
                                    hop_depth=hop,
                                    graph_run_pk=graph_run_pk,
                                    input_payload={
                                        "root_concept_pks": sorted(roots_by_graph[graph_run_pk]),
                                        "allowed_relation_types": list(subquestion.relation_types),
                                        "max_graph_hops": plan.max_graph_hops,
                                    },
                                    result_payload={"edges": hop_edges, "endpoint_section_pks": list(section_pks)},
                                )
                            )

                if "FETCH_RELATION_PROVENANCE" in requested or "EXPAND_GRAPH" in requested:
                    relation_scope_active = True
                    for edge in traversed_edges:
                        allowed_relations.add(edge.relation_pk)
                    step_position += 1
                    steps.append(
                        RetrievalStep(
                            subquestion_id=subquestion.subquestion_id,
                            position=step_position,
                            operation_type="FETCH_RELATION_PROVENANCE",
                            hop_depth=0,
                            graph_run_pk=None,
                            input_payload={"relation_pks": sorted({edge.relation_pk for edge in traversed_edges})},
                            result_payload={"relations": [edge.payload() for edge in traversed_edges]},
                        )
                    )

                if "FETCH_ENDPOINT_EVIDENCE" in requested:
                    fetched_endpoints: list[dict[str, str]] = []
                    for graph_run_pk, section_pks in sorted(endpoints_by_graph.items()):
                        member = memberships[graph_run_pk]
                        for section_pk in sorted(section_pks):
                            full = self._load_full_hit(
                                conn,
                                member=member,
                                section_pk=section_pk,
                                score=35.0,
                                match_types=("PLAN_ENDPOINT",),
                            )
                            local_hits.append(full)
                            fetched_endpoints.append({"graph_run_pk": graph_run_pk, "section_pk": section_pk})
                    step_position += 1
                    steps.append(
                        RetrievalStep(
                            subquestion_id=subquestion.subquestion_id,
                            position=step_position,
                            operation_type="FETCH_ENDPOINT_EVIDENCE",
                            hop_depth=0,
                            graph_run_pk=None,
                            input_payload={"endpoint_count": len(fetched_endpoints)},
                            result_payload={"sections": fetched_endpoints},
                        )
                    )

                if "GROUP_BY_LECTURE" in requested:
                    buckets: dict[str, list[str]] = {}
                    for hit in list(seed_response.hits) + local_hits:
                        buckets.setdefault(hit.lecture_id, []).append(hit.section_pk)
                    step_position += 1
                    steps.append(
                        RetrievalStep(
                            subquestion_id=subquestion.subquestion_id,
                            position=step_position,
                            operation_type="GROUP_BY_LECTURE",
                            hop_depth=0,
                            graph_run_pk=None,
                            input_payload={},
                            result_payload={
                                "lecture_sections": {
                                    key: list(dict.fromkeys(value)) for key, value in sorted(buckets.items())
                                }
                            },
                        )
                    )

                for hit in local_hits:
                    key = (hit.graph_run_pk, hit.section_pk)
                    merged[key] = self._merge_hit(merged.get(key), hit)

                sub_has_result = bool(local_hits or traversed_edges or subquestion.anchor_ids)
                statuses.append((subquestion.subquestion_id, "EXECUTED" if sub_has_result else "UNRESOLVED"))

        ordered = sorted(
            merged.values(),
            key=lambda hit: (-hit.score, hit.lecture_date, hit.section_pk),
        )
        hits = tuple(replace(hit, rank=index) for index, hit in enumerate(ordered, start=1))
        response = SearchResponse(
            search_corpus_run_pk=seed_response.search_corpus_run_pk,
            query=seed_response.query,
            result_count=len(hits),
            hits=hits,
        )
        return RetrievalExecution(
            response=response,
            steps=tuple(steps),
            allowed_relation_pks=tuple(sorted(allowed_relations)),
            relation_scope_active=relation_scope_active,
            subquestion_statuses=tuple(statuses),
        )
