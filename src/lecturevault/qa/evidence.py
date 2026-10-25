from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import unicodedata

from lecturevault.config import GroundedQAConfig
from lecturevault.db.connection import open_connection
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.search.models import SearchHit, SearchResponse
from lecturevault.search.retrieval import _effective_claim_overrides_for_resolution

from .backend import GroundedQAError
from .models import GroundedContext, GroundedEvidenceItem, HeldSection


SELECTOR_VERSION = "stage1332-evidence-selector-v2"
PACKER_VERSION = "stage132-context-packer-v1"
_WORD_RE = re.compile(r"[0-9A-Za-z_β₀₁₂₃₄₅₆₇₈₉가-힣]+", re.UNICODE)


def _json_hash(value) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _tokens(text: str) -> set[str]:
    return {x for x in _WORD_RE.findall(_norm(text)) if len(x) > 1 or x.isdigit()}


def _text_score(query: str, text: str) -> float:
    q, t = _norm(query), _norm(text)
    if not q or not t:
        return 0.0
    score = 60.0 if q in t else 0.0
    qt = _tokens(q)
    if qt:
        score += 40.0 * len(qt & _tokens(t)) / len(qt)
    return score


class GroundedEvidenceSelector:
    def __init__(self, repository: LectureVaultRepository, config: GroundedQAConfig):
        self.repository = repository
        self.config = config

    def _resolution_payload(self, conn, resolution_run_pk: str) -> dict:
        row = conn.execute(
            "SELECT status, artifact_path, artifact_sha256 FROM verification_resolution_runs WHERE resolution_run_pk=?",
            (resolution_run_pk,),
        ).fetchone()
        if row is None or row["status"] != "COMPLETED":
            raise GroundedQAError(f"Completed resolution run not found: {resolution_run_pk}")
        if not row["artifact_path"] or not row["artifact_sha256"]:
            raise GroundedQAError(f"Resolution artifact provenance missing: {resolution_run_pk}")
        path = Path(row["artifact_path"])
        if not path.is_file():
            raise GroundedQAError(f"Resolution artifact missing: {path}")
        if _sha256_file(path) != row["artifact_sha256"]:
            raise GroundedQAError(f"Resolution artifact hash mismatch: {resolution_run_pk}")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise GroundedQAError(f"Resolution artifact is not valid JSON: {resolution_run_pk}") from exc
        if payload.get("resolution_run_pk") != resolution_run_pk:
            raise GroundedQAError(f"Resolution artifact lineage mismatch: {resolution_run_pk}")
        return payload

    @staticmethod
    def _override(conn, resolution_run_pk: str, claim_pk: str) -> tuple[str | None, str | None]:
        row = conn.execute(
            """SELECT o.override_pk, o.replacement_text
               FROM verification_resolution_overrides o
               JOIN verification_resolutions r ON r.resolution_pk=o.resolution_pk
               WHERE o.resolution_run_pk=? AND o.target_type='ATOMIC_CLAIM'
                 AND o.original_target_pk=? AND o.omit_flag=0
                 AND r.action='REVISE_CLAIM_TO_EVIDENCE' AND r.approval_state='APPLIED'
               ORDER BY o.created_at DESC, o.override_pk DESC LIMIT 1""",
            (resolution_run_pk, claim_pk),
        ).fetchone()
        if row is None or not row["replacement_text"]:
            return None, None
        return row["override_pk"], row["replacement_text"]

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

    @staticmethod
    def _held_reason(conn, *, resolution_run_pk: str, resolved_section_pk: str, concept_id: str, verification_run_pk: str) -> str:
        reasons: list[str] = []
        blockers = conn.execute(
            """SELECT dimension, verdict, rationale FROM verification_results
               WHERE verification_run_pk=? AND section_pk=?
                 AND dimension <> 'AI_ENRICHMENT_VERIFICATION'
                 AND verdict <> 'SUPPORTED'
               ORDER BY dimension, result_pk""",
            (verification_run_pk, resolved_section_pk),
        ).fetchall()
        for row in blockers:
            if row["dimension"] == "RESOURCE_CONSISTENCY" and row["verdict"] == "INSUFFICIENT_EVIDENCE":
                continue
            reasons.append(f"{row['dimension']}={row['verdict']}: {row['rationale']}")
        rr = conn.execute(
            "SELECT source_note_run_pk FROM verification_resolution_runs WHERE resolution_run_pk=?",
            (resolution_run_pk,),
        ).fetchone()
        if rr:
            source_section = conn.execute(
                "SELECT section_pk FROM note_concept_sections WHERE note_run_pk=? AND concept_id=?",
                (rr["source_note_run_pk"], concept_id),
            ).fetchone()
            if source_section:
                rows = conn.execute(
                    """SELECT r.rationale FROM verification_resolutions r
                       WHERE r.resolution_run_pk=? AND r.section_pk=?
                         AND r.action='KEEP_HOLD' AND r.approval_state IN ('APPLIED', 'HUMAN_APPROVED')""",
                    (resolution_run_pk, source_section["section_pk"]),
                ).fetchall()
                reasons.extend(f"KEEP_HOLD: {r['rationale']}" for r in rows)
        return " | ".join(dict.fromkeys(reasons)) or "Final verification resolution keeps this section on HOLD."

    def select(
        self, *, response: SearchResponse, lecture_id: str | None = None,
        allowed_relation_pks: set[str] | None = None,
    ) -> GroundedContext:
        memberships = {m.graph_run_pk: m for m in self.repository.list_search_corpus_memberships(response.search_corpus_run_pk)}
        candidates: list[tuple[float, dict]] = []
        held: dict[tuple[str, str], HeldSection] = {}
        seen: set[tuple] = set()
        with open_connection(self.repository.db_path) as conn:
            resolution_cache: dict[str, dict] = {}
            override_cache: dict[str, dict[str, tuple[str, str]]] = {}
            for hit in response.hits:
                member = memberships.get(hit.graph_run_pk)
                if member is None:
                    raise GroundedQAError(f"Search hit escaped corpus graph lineage: {hit.graph_run_pk}")
                if member.resolution_run_pk not in override_cache:
                    override_cache[member.resolution_run_pk] = (
                        _effective_claim_overrides_for_resolution(
                            self.repository,
                            member.resolution_run_pk,
                        )
                    )
                effective_overrides = override_cache[
                    member.resolution_run_pk
                ]
                lecture = conn.execute("SELECT lecture_pk FROM lectures WHERE lecture_id=?", (hit.lecture_id,)).fetchone()
                if lecture is None or lecture["lecture_pk"] != member.lecture_pk:
                    raise GroundedQAError(f"Search hit lecture lineage mismatch: {hit.lecture_id}")
                payload = resolution_cache.setdefault(
                    member.resolution_run_pk,
                    self._resolution_payload(conn, member.resolution_run_pk),
                )
                held_set = set(payload.get("effective_held_section_pks") or ())
                warning_set = set(payload.get("accepted_warning_section_pks") or ())
                is_held = hit.section_pk in held_set
                if is_held:
                    held[(hit.graph_run_pk, hit.section_pk)] = HeldSection(
                        lecture_id=hit.lecture_id,
                        graph_run_pk=hit.graph_run_pk,
                        resolution_run_pk=member.resolution_run_pk,
                        section_pk=hit.section_pk,
                        concept_id=hit.concept_id,
                        display_name_en=hit.display_name_en,
                        display_name_ko=hit.display_name_ko,
                        reason=self._held_reason(
                            conn,
                            resolution_run_pk=member.resolution_run_pk,
                            resolved_section_pk=hit.section_pk,
                            concept_id=hit.concept_id,
                            verification_run_pk=member.verification_run_pk,
                        ),
                    )
                    continue
                if hit.concept_class not in {"ACADEMIC", "LAB_PROCEDURE", "ADMINISTRATIVE"}:
                    continue
                accepted_warning = hit.section_pk in warning_set

                for claim in hit.claims:
                    if not self._claim_supported(conn, member.verification_run_pk, claim.claim_pk):
                        continue
                    override_pk, replacement = effective_overrides.get(
                        claim.claim_pk, (None, None)
                    )
                    effective = replacement or claim.claim_text
                    original_row = conn.execute(
                        "SELECT claim_text FROM atomic_claims WHERE claim_pk=?",
                        (claim.claim_pk,),
                    ).fetchone()
                    if original_row is None:
                        raise GroundedQAError(
                            f"Original claim not found: {claim.claim_pk}"
                        )
                    for ev in claim.evidence:
                        row = conn.execute("SELECT * FROM claim_evidence_spans WHERE evidence_pk=? AND claim_pk=?", (ev.evidence_pk, claim.claim_pk)).fetchone()
                        if row is None or row["evidence_role"] != "CLAIM_SUPPORT":
                            continue
                        key = ("CLAIM", hit.graph_run_pk, claim.claim_pk, row["evidence_pk"])
                        if key in seen:
                            continue
                        seen.add(key)
                        excerpt = row["excerpt"][: self.config.evidence_excerpt_chars]
                        candidates.append((
                            hit.score + _text_score(response.query, effective),
                            dict(
                                item_type="CLAIM", channel=hit.channel, lecture_pk=member.lecture_pk,
                                lecture_id=hit.lecture_id, lecture_date=hit.lecture_date,
                                graph_run_pk=hit.graph_run_pk, resolution_run_pk=member.resolution_run_pk,
                                verification_run_pk=member.verification_run_pk, section_pk=hit.section_pk,
                                concept_id=hit.concept_id, display_name_en=hit.display_name_en,
                                display_name_ko=hit.display_name_ko, accepted_warning=accepted_warning,
                                claim_pk=claim.claim_pk, claim_id=claim.claim_id,
                                original_claim_text=original_row['claim_text'], effective_claim_text=effective,
                                override_pk=override_pk, evidence_pk=row["evidence_pk"], evidence_role=row["evidence_role"],
                                source_type=row["source_type"], canonical_pk=row["canonical_pk"],
                                canonical_text_sha256=row["canonical_text_sha256"], segment_id=row["segment_id"],
                                start_char=row["start_char"], end_char=row["end_char"],
                                segment_start_char=row["segment_start_char"], segment_end_char=row["segment_end_char"],
                                excerpt=excerpt, start_sec=row["start_sec"], end_sec=row["end_sec"],
                                resource_pk=row["resource_pk"], version_pk=row["version_pk"], block_pk=row["block_pk"],
                                locator_json=row["locator_json"], source_sha256=row["source_sha256"],
                            ),
                        ))

                if hit.concept_class == "ACADEMIC" and hit.knowledge_concept_pk:
                    rel_rows = conn.execute(
                        """SELECT r.*, sk.canonical_name_en AS source_name, tk.canonical_name_en AS target_name
                           FROM knowledge_relations r
                           JOIN knowledge_concepts sk ON sk.knowledge_concept_pk=r.source_knowledge_concept_pk
                           JOIN knowledge_concepts tk ON tk.knowledge_concept_pk=r.target_knowledge_concept_pk
                           WHERE r.graph_run_pk=?
                             AND (r.source_knowledge_concept_pk=? OR r.target_knowledge_concept_pk=?)
                           ORDER BY r.created_at, r.relation_pk""",
                        (hit.graph_run_pk, hit.knowledge_concept_pk, hit.knowledge_concept_pk),
                    ).fetchall()
                    for relation in rel_rows:
                        if allowed_relation_pks is not None and relation["relation_pk"] not in allowed_relation_pks:
                            continue
                        rev_rows = conn.execute(
                            """SELECT relation_evidence_pk, claim_pk, evidence_pk
                               FROM knowledge_relation_evidence
                               WHERE relation_pk=? ORDER BY relation_evidence_pk""",
                            (relation["relation_pk"],),
                        ).fetchall()
                        for rev in rev_rows:
                            exact = conn.execute(
                                """SELECT re.*, e.*, c.claim_id, c.claim_text
                                   FROM knowledge_relation_evidence re
                                   JOIN claim_evidence_spans e ON e.evidence_pk=re.evidence_pk AND e.claim_pk=re.claim_pk
                                   JOIN atomic_claims c ON c.claim_pk=re.claim_pk
                                   WHERE re.relation_evidence_pk=? AND re.relation_pk=?
                                     AND re.claim_pk=? AND re.evidence_pk=?""",
                                (rev["relation_evidence_pk"], relation["relation_pk"], rev["claim_pk"], rev["evidence_pk"]),
                            ).fetchone()
                            if exact is None or exact["evidence_role"] != "CLAIM_SUPPORT":
                                raise GroundedQAError(f"Invalid relation evidence binding: {rev['relation_evidence_pk']}")
                            if not self._claim_supported(conn, member.verification_run_pk, rev["claim_pk"]):
                                continue
                            evidence_sections = conn.execute(
                                """SELECT s.section_pk, s.concept_id, s.display_name_en, s.display_name_ko
                                   FROM note_concept_sections s
                                   JOIN concept_group_memberships gm ON gm.concept_pk=s.concept_pk
                                   WHERE s.note_run_pk=? AND gm.claim_pk=?
                                   ORDER BY s.section_order, s.section_pk""",
                                (member.resolved_note_run_pk, rev["claim_pk"]),
                            ).fetchall()
                            if len(evidence_sections) != 1:
                                raise GroundedQAError(
                                    f"Relation evidence claim does not map to exactly one resolved section: {rev['claim_pk']}"
                                )
                            evidence_section = evidence_sections[0]
                            evidence_section_pk = evidence_section["section_pk"]
                            if evidence_section_pk in held_set:
                                held[(hit.graph_run_pk, evidence_section_pk)] = HeldSection(
                                    lecture_id=hit.lecture_id,
                                    graph_run_pk=hit.graph_run_pk,
                                    resolution_run_pk=member.resolution_run_pk,
                                    section_pk=evidence_section_pk,
                                    concept_id=evidence_section["concept_id"],
                                    display_name_en=evidence_section["display_name_en"],
                                    display_name_ko=evidence_section["display_name_ko"],
                                    reason=self._held_reason(
                                        conn,
                                        resolution_run_pk=member.resolution_run_pk,
                                        resolved_section_pk=evidence_section_pk,
                                        concept_id=evidence_section["concept_id"],
                                        verification_run_pk=member.verification_run_pk,
                                    ),
                                )
                                continue
                            override_pk, replacement = effective_overrides.get(
                                rev["claim_pk"], (None, None)
                            )
                            effective = replacement or exact["claim_text"]
                            key = ("RELATION", hit.graph_run_pk, relation["relation_pk"], rev["relation_evidence_pk"])
                            if key in seen:
                                continue
                            seen.add(key)
                            relation_text = f"{relation['source_name']} {relation['relation_type']} {relation['target_name']} {relation['rationale']}"
                            candidates.append((
                                hit.score + _text_score(response.query, relation_text),
                                dict(
                                    item_type="RELATION", channel=hit.channel, lecture_pk=member.lecture_pk,
                                    lecture_id=hit.lecture_id, lecture_date=hit.lecture_date,
                                    graph_run_pk=hit.graph_run_pk, resolution_run_pk=member.resolution_run_pk,
                                    verification_run_pk=member.verification_run_pk, section_pk=evidence_section_pk,
                                    concept_id=evidence_section["concept_id"], display_name_en=evidence_section["display_name_en"],
                                    display_name_ko=evidence_section["display_name_ko"],
                                    accepted_warning=(accepted_warning or evidence_section_pk in warning_set),
                                    claim_pk=rev["claim_pk"], claim_id=exact["claim_id"], original_claim_text=exact["claim_text"],
                                    effective_claim_text=effective, override_pk=override_pk,
                                    evidence_pk=rev["evidence_pk"], evidence_role=exact["evidence_role"], source_type=exact["source_type"],
                                    canonical_pk=exact["canonical_pk"], canonical_text_sha256=exact["canonical_text_sha256"],
                                    segment_id=exact["segment_id"], start_char=exact["start_char"], end_char=exact["end_char"],
                                    segment_start_char=exact["segment_start_char"], segment_end_char=exact["segment_end_char"],
                                    excerpt=exact["excerpt"][: self.config.evidence_excerpt_chars], start_sec=exact["start_sec"], end_sec=exact["end_sec"],
                                    resource_pk=exact["resource_pk"], version_pk=exact["version_pk"], block_pk=exact["block_pk"],
                                    locator_json=exact["locator_json"], source_sha256=exact["source_sha256"],
                                    relation_pk=relation["relation_pk"], relation_evidence_pk=rev["relation_evidence_pk"],
                                    relation_type=relation["relation_type"], source_concept_name=relation["source_name"],
                                    target_concept_name=relation["target_name"], relation_rationale=relation["rationale"],
                                ),
                            ))

        candidates.sort(key=lambda x: (-x[0], x[1]["lecture_date"], x[1]["section_pk"], x[1]["claim_id"], x[1].get("relation_pk") or ""))
        items: list[GroundedEvidenceItem] = []
        used_chars = 0
        for _, values in candidates:
            if len(items) >= self.config.max_evidence_items:
                break
            citation_id = f"E{len(items) + 1:03d}"
            item = GroundedEvidenceItem(citation_id=citation_id, **values)
            payload_chars = len(json.dumps(item.prompt_payload(), ensure_ascii=False, separators=(",", ":")))
            if items and used_chars + payload_chars > self.config.max_context_chars:
                continue
            if payload_chars > self.config.max_context_chars and not items:
                continue
            items.append(item)
            used_chars += payload_chars

        held_sections = tuple(sorted(held.values(), key=lambda x: (x.lecture_id, x.section_pk)))
        inferred_lecture_id = (
            response.hits[0].lecture_id
            if response.hits and len({h.lecture_id for h in response.hits}) == 1
            else None
        )
        effective_lecture_id = lecture_id if lecture_id is not None else inferred_lecture_id
        base = {
            "search_corpus_run_pk": response.search_corpus_run_pk,
            "question": response.query,
            "lecture_filter": effective_lecture_id,
            "evidence_items": [x.prompt_payload() for x in items],
            "held_sections": [x.prompt_payload() for x in held_sections],
            "selector_version": SELECTOR_VERSION,
            "packer_version": PACKER_VERSION,
        }
        return GroundedContext(
            search_corpus_run_pk=response.search_corpus_run_pk,
            question=response.query,
            lecture_id=effective_lecture_id,
            evidence_items=tuple(items),
            held_sections=held_sections,
            context_hash=_json_hash(base),
        )
