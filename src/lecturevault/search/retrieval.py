from __future__ import annotations

from collections import defaultdict
import re
import unicodedata

from lecturevault.db.connection import open_connection
from lecturevault.db.repository import LectureVaultRepository

from .models import (
    SearchClaim,
    SearchEvidence,
    SearchHit,
    SearchRelation,
    SearchRelationEvidence,
    SearchResponse,
    SearchSummary,
)

_WORD_RE = re.compile(r"[0-9A-Za-z_β₀₁₂₃₄₅₆₇₈₉가-힣]+", re.UNICODE)
_EN_STOP = {
    "a", "an", "the", "is", "are", "was", "were", "what", "why", "how", "of", "to", "for",
    "in", "on", "and", "or", "with", "about", "did", "does", "do", "lecture", "say", "said",
}
_KO_SUFFIXES = ("에서", "으로", "에게", "처럼", "까지", "부터", "와", "과", "은", "는", "이", "가", "을", "를", "의", "에", "도", "만")


def _norm(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _tokens(text: str) -> tuple[str, ...]:
    values: list[str] = []
    for raw in _WORD_RE.findall(_norm(text)):
        if raw in _EN_STOP:
            continue
        token = raw
        if re.fullmatch(r"[가-힣]+", token):
            for suffix in _KO_SUFFIXES:
                if token.endswith(suffix) and len(token) > len(suffix) + 1:
                    token = token[: -len(suffix)]
                    break
        if len(token) > 1 or token.isdigit():
            values.append(token)
    return tuple(dict.fromkeys(values))


def _lexical_score(query: str, text: str, *, phrase_bonus: float, token_weight: float) -> float:
    qn, tn = _norm(query), _norm(text)
    if not qn or not tn:
        return 0.0
    score = phrase_bonus if qn in tn else 0.0
    q_tokens = set(_tokens(query))
    if not q_tokens:
        return score
    t_tokens = set(_tokens(text))
    overlap = len(q_tokens & t_tokens)
    return score + token_weight * overlap / len(q_tokens)


def _concept_score(query: str, names: list[str], aliases: list[str]) -> tuple[float, list[str]]:
    qn = _norm(query)
    score = 0.0
    matches: list[str] = []
    for name in names:
        nn = _norm(name)
        if not nn:
            continue
        if qn == nn:
            score = max(score, 130.0)
            matches.append("EXACT_CONCEPT")
        elif nn in qn:
            score = max(score, 110.0)
            matches.append("CONCEPT_IN_QUERY")
        elif qn in nn and len(qn) >= 2:
            score = max(score, 90.0)
            matches.append("QUERY_IN_CONCEPT")
        score = max(score, _lexical_score(query, name, phrase_bonus=45.0, token_weight=45.0))
    for alias in aliases:
        an = _norm(alias)
        if not an:
            continue
        if qn == an:
            score = max(score, 125.0)
            matches.append("EXACT_ALIAS")
        elif an in qn:
            score = max(score, 105.0)
            matches.append("ALIAS_IN_QUERY")
    return score, list(dict.fromkeys(matches))


def _effective_claim_overrides_for_resolution(
    repository: LectureVaultRepository,
    resolution_run_pk: str,
) -> dict[str, tuple[str, str]]:
    """Return claim PK -> (winning override PK, effective text)."""
    resolution = repository.get_verification_resolution_run(
        resolution_run_pk
    )
    if resolution is None or resolution.status != "COMPLETED":
        raise RuntimeError(
            f"Invalid corpus resolution: {resolution_run_pk}"
        )

    ancestors = repository.list_completed_resolution_ancestors(
        source_note_run_pk=resolution.source_note_run_pk
    )
    lineage = [
        ancestor.resolution_run_pk
        for ancestor in ancestors
    ] + [resolution_run_pk]

    effective: dict[str, tuple[str, str]] = {}

    for run_pk in lineage:
        approved = {
            item.resolution_pk
            for item in repository.list_verification_resolutions(run_pk)
            if item.action == "REVISE_CLAIM_TO_EVIDENCE"
            and item.approval_state in {"APPLIED", "HUMAN_APPROVED"}
        }

        for override in repository.list_verification_resolution_overrides(
            run_pk
        ):
            if (
                override.resolution_pk in approved
                and override.replacement_text
            ):
                effective[override.original_target_pk] = (
                    override.override_pk,
                    override.replacement_text,
                )

    return effective


def _effective_claim_text_for_resolution(
    repository: LectureVaultRepository,
    resolution_run_pk: str,
) -> dict[str, str]:
    """Return the effective claim texts for search scoring."""
    overrides = _effective_claim_overrides_for_resolution(
        repository, resolution_run_pk
    )
    return {
        claim_pk: text
        for claim_pk, (_, text) in overrides.items()
    }


class SearchRetriever:
    def __init__(self, repository: LectureVaultRepository):
        self.repository = repository

    def search(
        self,
        *,
        search_corpus_run_pk: str,
        query: str,
        lecture_id: str | None = None,
        limit: int = 10,
    ) -> SearchResponse:
        if not query.strip():
            raise ValueError("Search query must not be blank")
        if limit <= 0:
            raise ValueError("limit must be positive")
        run = self.repository.get_search_corpus_run(search_corpus_run_pk)
        if run is None or run.status != "COMPLETED":
            raise KeyError(f"Completed search corpus not found: {search_corpus_run_pk}")
        memberships = self.repository.list_search_corpus_memberships(search_corpus_run_pk)
        if not memberships:
            return SearchResponse(search_corpus_run_pk, query, 0, ())

        candidates: dict[tuple[str, str], dict] = {}
        with open_connection(self.repository.db_path) as conn:
            for member in memberships:
                lecture = conn.execute("SELECT * FROM lectures WHERE lecture_pk=?", (member.lecture_pk,)).fetchone()
                if lecture is None or (lecture_id is not None and lecture["lecture_id"] != lecture_id):
                    continue

                effective_claim_text = _effective_claim_text_for_resolution(
                    self.repository, member.resolution_run_pk
                )

                sections = conn.execute(
                    """SELECT * FROM note_concept_sections WHERE note_run_pk=? ORDER BY section_order""",
                    (member.resolved_note_run_pk,),
                ).fetchall()
                for section in sections:
                    gate = conn.execute(
                        """SELECT gate_status FROM publication_gates
                           WHERE verification_run_pk=? AND target_type='CONCEPT_SECTION' AND target_pk=?""",
                        (member.verification_run_pk, section["section_pk"]),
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
                        (member.graph_run_pk, section["section_pk"]),
                    ).fetchone()
                    knowledge_pk = mention["knowledge_concept_pk"] if mention else None
                    names = [section["display_name_en"], section["display_name_ko"]]
                    aliases: list[str] = []
                    if mention:
                        names += [mention["canonical_name_en"], mention["canonical_name_ko"]]
                        aliases = [r["alias_text"] for r in conn.execute(
                            "SELECT alias_text FROM knowledge_concept_aliases WHERE knowledge_concept_pk=?",
                            (knowledge_pk,),
                        ).fetchall()]

                    summaries = tuple(SearchSummary(**dict(r)) for r in conn.execute(
                        """SELECT summary_unit_pk, pair_id, language, text FROM note_summary_units
                           WHERE note_run_pk=? AND section_pk=? ORDER BY position, language""",
                        (member.resolved_note_run_pk, section["section_pk"]),
                    ).fetchall())
                    claim_rows = conn.execute(
                        """SELECT c.claim_pk, c.claim_id, c.claim_text, c.source_language, c.claim_category
                           FROM concept_group_memberships gm
                           JOIN atomic_claims c ON c.claim_pk=gm.claim_pk
                           WHERE gm.concept_pk=? ORDER BY gm.member_order, c.claim_id""",
                        (section["concept_pk"],),
                    ).fetchall()
                    claims: list[SearchClaim] = []
                    for cr in claim_rows:
                        evidence = tuple(SearchEvidence(**dict(er)) for er in conn.execute(
                            """SELECT evidence_pk, claim_pk, source_type, segment_id, excerpt, start_sec, end_sec,
                                      resource_pk, version_pk, block_pk, locator_json
                               FROM claim_evidence_spans WHERE claim_pk=? ORDER BY created_at, evidence_pk""",
                            (cr["claim_pk"],),
                        ).fetchall())
                        claims.append(SearchClaim(
                            claim_pk=cr["claim_pk"], claim_id=cr["claim_id"],
                            claim_text=effective_claim_text.get(
                                cr["claim_pk"], cr["claim_text"]
                            ),
                            source_language=cr["source_language"], claim_category=cr["claim_category"], evidence=evidence,
                        ))

                    relations: list[SearchRelation] = []
                    if knowledge_pk and channel == "ACADEMIC_VERIFIED":
                        rel_rows = conn.execute(
                            """SELECT r.*, sk.canonical_name_en AS source_name, tk.canonical_name_en AS target_name
                               FROM knowledge_relations r
                               JOIN knowledge_concepts sk ON sk.knowledge_concept_pk=r.source_knowledge_concept_pk
                               JOIN knowledge_concepts tk ON tk.knowledge_concept_pk=r.target_knowledge_concept_pk
                               WHERE r.graph_run_pk=? AND (r.source_knowledge_concept_pk=? OR r.target_knowledge_concept_pk=?)
                               ORDER BY r.created_at, r.relation_pk""",
                            (member.graph_run_pk, knowledge_pk, knowledge_pk),
                        ).fetchall()
                        for rr in rel_rows:
                            rev = tuple(SearchRelationEvidence(**dict(er)) for er in conn.execute(
                                """SELECT relation_evidence_pk, claim_pk, evidence_pk
                                   FROM knowledge_relation_evidence WHERE relation_pk=? ORDER BY relation_evidence_pk""",
                                (rr["relation_pk"],),
                            ).fetchall())
                            relations.append(SearchRelation(
                                relation_pk=rr["relation_pk"], relation_type=rr["relation_type"],
                                source_concept_pk=rr["source_knowledge_concept_pk"], source_name=rr["source_name"],
                                target_concept_pk=rr["target_knowledge_concept_pk"], target_name=rr["target_name"],
                                rationale=rr["rationale"],
                                direction="OUT" if rr["source_knowledge_concept_pk"] == knowledge_pk else "IN",
                                evidence=rev,
                            ))

                    score, match_types = _concept_score(query, names, aliases)
                    claim_score = max((_lexical_score(query, c.claim_text, phrase_bonus=50.0, token_weight=40.0) for c in claims), default=0.0)
                    if claim_score > 0:
                        score += claim_score
                        match_types.append("CLAIM")
                    summary_score = max((_lexical_score(query, s.text, phrase_bonus=35.0, token_weight=30.0) for s in summaries), default=0.0)
                    if summary_score > 0:
                        score += summary_score
                        match_types.append("SUMMARY")
                    relation_score = max((
                        max(_lexical_score(query, r.rationale, phrase_bonus=20.0, token_weight=15.0),
                            _lexical_score(query, f"{r.source_name} {r.relation_type} {r.target_name}", phrase_bonus=20.0, token_weight=18.0))
                        for r in relations
                    ), default=0.0)
                    if relation_score > 0:
                        score += relation_score
                        match_types.append("RELATION")
                    if score <= 0:
                        continue
                    key = (member.graph_run_pk, section["section_pk"])
                    candidates[key] = {
                        "score": score, "channel": channel, "lecture": lecture, "member": member, "section": section,
                        "knowledge_pk": knowledge_pk, "matches": list(dict.fromkeys(match_types)), "claims": tuple(claims),
                        "summaries": summaries, "relations": tuple(relations),
                    }

            # Conservative one-hop expansion only from strong concept-name/alias roots.
            roots = [c for c in candidates.values() if c["knowledge_pk"] and c["score"] >= 90 and c["channel"] == "ACADEMIC_VERIFIED"]
            for root in roots:
                for rel in root["relations"]:
                    neighbor_pk = rel.target_concept_pk if rel.source_concept_pk == root["knowledge_pk"] else rel.source_concept_pk
                    row = conn.execute(
                        """SELECT m.section_pk FROM knowledge_concept_mentions m
                           WHERE m.graph_run_pk=? AND m.knowledge_concept_pk=?""",
                        (root["member"].graph_run_pk, neighbor_pk),
                    ).fetchone()
                    if row is None:
                        continue
                    key = (root["member"].graph_run_pk, row["section_pk"])
                    if key in candidates:
                        candidates[key]["score"] += 12.0
                        candidates[key]["matches"] = list(dict.fromkeys(candidates[key]["matches"] + ["GRAPH_1_HOP"]))
                        continue
                    section = conn.execute("SELECT * FROM note_concept_sections WHERE section_pk=?", (row["section_pk"],)).fetchone()
                    if section is None:
                        continue
                    # Reuse the same loader by allowing only already-direct hits for full bundles in v1.
                    # Neighbor-only results are lightweight but remain provenance-scoped to the selected graph.
                    k = conn.execute("SELECT * FROM knowledge_concepts WHERE knowledge_concept_pk=?", (neighbor_pk,)).fetchone()
                    candidates[key] = {
                        "score": 25.0, "channel": "ACADEMIC_VERIFIED", "lecture": root["lecture"], "member": root["member"],
                        "section": section, "knowledge_pk": neighbor_pk, "matches": ["GRAPH_1_HOP"], "claims": (), "summaries": (),
                        "relations": (), "neighbor_names": (k["canonical_name_en"], k["canonical_name_ko"]) if k else None,
                    }

        ordered = sorted(candidates.values(), key=lambda c: (-c["score"], c["lecture"]["lecture_date"], c["section"]["section_order"], c["section"]["section_pk"]))[:limit]
        hits: list[SearchHit] = []
        for rank, c in enumerate(ordered, start=1):
            section = c["section"]
            hits.append(SearchHit(
                rank=rank, score=round(c["score"], 4), channel=c["channel"], lecture_id=c["lecture"]["lecture_id"],
                lecture_date=c["lecture"]["lecture_date"], graph_run_pk=c["member"].graph_run_pk,
                section_pk=section["section_pk"], concept_id=section["concept_id"], concept_class=section["concept_class"],
                display_name_en=section["display_name_en"], display_name_ko=section["display_name_ko"],
                knowledge_concept_pk=c["knowledge_pk"], gate_status=("READY" if c["channel"] == "ACADEMIC_VERIFIED" else "HOLD" if c["channel"] == "ACADEMIC_HELD" else None),
                match_types=tuple(c["matches"]), claims=c["claims"], summaries=c["summaries"], relations=c["relations"],
            ))
        return SearchResponse(search_corpus_run_pk=search_corpus_run_pk, query=query, result_count=len(hits), hits=tuple(hits))
