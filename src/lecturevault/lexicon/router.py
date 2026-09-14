from __future__ import annotations

import math
import json
from dataclasses import asdict, replace
from pathlib import Path
import re
from typing import Iterable

from lecturevault.config import CourseConfig
from lecturevault.db.repository import LectureVaultRepository

from .extract import normalize_term, EXTRACTOR_IMPLEMENTATION_VERSION
from .models import KeywordSelection, KeywordEmission
from .quality import STTTermQualityGate, morphology_family
from .acronyms import is_acronym_shape
from .semantic_router import SemanticRoutingError


_WEEK_RE = re.compile(r"(?i)(?:week|w)\s*0*(\d+)(?:\s*([+\-])\s*0*(\d+))?")

ROUTING_POLICY_VERSION = "stage612-context-primary-v1"
HYBRID_ROUTING_POLICY_VERSION = "stage623-hybrid-semantic-v4"
PRIMARY_EXACT_BONUS = 6.0
PRIMARY_OVERLAP_BONUS = 4.0
PRIMARY_ONLY_BONUS = 2.0
PRIMARY_SUPPORT_STEP = 0.5
PRIMARY_SUPPORT_EXTRA_CAP = 1.5


def _priority_tier(*, exact: bool, overlap: float, primary: bool, week: bool) -> tuple[int, int, int, int]:
    """Build the context-aware routing tier.

    Context relevance is the hard ordering axis. PRIMARY is the next tie-break,
    ahead of filename/week heuristics. A resource-only PRIMARY term therefore
    beats a pure week hint, but can never jump over any transcript/query exact
    or overlap match merely because it appears somewhere in an attached deck.
    """
    if exact:
        context_level = 2
        context_strength = 1000
    elif overlap > 0.0:
        context_level = 1
        context_strength = max(1, min(999, int(round(overlap * 1000))))
    else:
        context_level = 0
        context_strength = 0
    primary_tiebreak = int(primary)
    return (context_level, context_strength, primary_tiebreak, int(week))


def resource_weeks(name: str | None) -> set[int]:
    result: set[int] = set()
    for match in _WEEK_RE.finditer(name or ""):
        start = int(match.group(1))
        op = match.group(2)
        end_raw = match.group(3)
        if op and end_raw:
            end = int(end_raw)
            if op == "-" and end >= start and end - start <= 12:
                result.update(range(start, end + 1))
            else:
                result.update({start, end})
        else:
            result.add(start)
    return result


def _contains_phrase(context: str, phrase: str) -> bool:
    needle = normalize_term(phrase)
    if not needle:
        return False
    return re.search(
        rf"(?<![0-9a-z가-힣]){re.escape(needle)}(?![0-9a-z가-힣])",
        context,
    ) is not None


def _token_overlap(context_tokens: set[str], term: str) -> float:
    tokens = {token for token in normalize_term(term).split() if len(token) > 1}
    if not tokens:
        return 0.0
    return len(tokens & context_tokens) / len(tokens)


def _block_support(evidence) -> frozenset[tuple[str, str, str]]:
    """Return exact resource-block support used for conservative phrase dedup."""
    return frozenset(
        (ev.resource_pk, ev.version_pk, ev.block_pk)
        for ev in evidence
        if ev.source_type == "RESOURCE_BLOCK" and ev.resource_pk and ev.version_pk and ev.block_pk
    )


_GENERIC_INSTRUCTION_HEADS = frozenset({
    "function", "functions", "code", "codes", "task", "tasks",
    "operation", "operations", "step", "steps",
})
_INSTRUCTION_RESOURCE_TYPES = frozenset({"ASSIGNMENT", "LAB_PRACTICE"})


def _instructional_generic_phrase(canonical: str, evidence) -> bool:
    """Identify generic assignment/lab wording without blacklisting the phrase.

    This is deliberately narrow: the phrase must end in a generic instructional
    head *and* all of its written RESOURCE_BLOCK evidence must come from
    assignment/lab material.  A lecture-slide occurrence or an exact transcript
    match can therefore still promote the term normally.
    """
    tokens = normalize_term(canonical).split()
    if not tokens or tokens[-1] not in _GENERIC_INSTRUCTION_HEADS:
        return False
    written = [ev for ev in evidence if ev.source_type == "RESOURCE_BLOCK"]
    return bool(written and all((ev.resource_type or "") in _INSTRUCTION_RESOURCE_TYPES for ev in written))


def _contiguous_span(shorter: str, longer: str) -> tuple[int, int] | None:
    short = normalize_term(shorter).split()
    long = normalize_term(longer).split()
    if len(short) < 2 or len(long) <= len(short):
        return None
    for start in range(0, len(long) - len(short) + 1):
        if long[start:start + len(short)] == short:
            return start, start + len(short)
    return None


def _same_evidence_phrase_preference(short_sel, long_sel, short_item, long_item, short_ev, long_ev) -> str | None:
    """Return the preferred term_pk for a same-evidence containment pair.

    Suppression requires identical block support *and* identical occurrence count,
    so an independently-observed shorter domain term is retained. Suffix/interior
    fragments prefer the longer source phrase. Prefix variants normally keep the
    higher-ranked surface, except an incomplete ``... series`` prefix completed by
    a technical head (e.g. ``Box-Jenkins time series method``).
    """
    span = _contiguous_span(short_sel.canonical_term, long_sel.canonical_term)
    if span is None:
        return None
    short_support = _block_support(short_ev)
    long_support = _block_support(long_ev)
    if not short_support or short_support != long_support:
        return None
    if int(short_item.occurrence_count) != int(long_item.occurrence_count):
        return None
    short_tokens = normalize_term(short_sel.canonical_term).split()
    long_tokens = normalize_term(long_sel.canonical_term).split()
    start, end = span
    # Never let phrase dedup overrule stronger context-aware routing evidence.
    # Exact transcript/query evidence outranks overlap/resource-only PRIMARY;
    # within equal context strength a contextual PRIMARY match is the tie-break.
    if short_sel.priority_tier != long_sel.priority_tier:
        return (short_sel.term_pk if short_sel.priority_tier > long_sel.priority_tier
                else long_sel.term_pk)
    if start > 0:
        return long_sel.term_pk
    appended = long_tokens[end:]
    completion_heads = {"model", "models", "method", "methods", "process", "processes",
                        "test", "tests", "analysis", "regression"}
    if short_tokens[-1:] == ["series"] and appended and appended[0] in completion_heads:
        return long_sel.term_pk
    # When routing evidence is otherwise tied, prefer a source-complete technical
    # head (e.g. ``No Trend Model`` over the extracted prefix ``No Trend``).
    # A meaningful score advantage still preserves shorter lexicalized terms such
    # as ``Time series forecasting``; exact transcript/query priority was handled
    # above and always wins before this semantic tie-break.
    if appended and appended[0] in completion_heads:
        score_gap = short_sel.selection_score - long_sel.selection_score
        if abs(score_gap) <= 0.125:
            return long_sel.term_pk
    # Prefix near-duplicates otherwise keep the better-ranked surface. On a tie,
    # keep the shorter phrase because it is usually the more reusable acoustic hint.
    if (long_sel.selection_score, long_sel.base_score) > (short_sel.selection_score, short_sel.base_score):
        return long_sel.term_pk
    return short_sel.term_pk


def _semantic_merge_allowed(left_sel, right_sel, left_ev, right_ev) -> bool:
    """Safety guard for LLM canonical choices.

    The model may choose a preferred surface form, but deterministic provenance
    still prevents it from merging unrelated concepts. We only accept a semantic
    canonical mapping for morphology-equivalent variants or same-block phrase
    containment.
    """
    if morphology_family(left_sel.canonical_term) == morphology_family(right_sel.canonical_term):
        return True
    left_support = _block_support(left_ev)
    right_support = _block_support(right_ev)
    if not left_support or left_support != right_support:
        return False
    return (
        _contiguous_span(left_sel.canonical_term, right_sel.canonical_term) is not None
        or _contiguous_span(right_sel.canonical_term, left_sel.canonical_term) is not None
    )


class LexiconRouter:
    def __init__(self, *, repository: LectureVaultRepository,
                 course_configs: Iterable[CourseConfig], semantic_router=None):
        self.repository = repository
        self.course_configs = list(course_configs)
        self.semantic_router = semantic_router
        self.quality_gate = STTTermQualityGate()
        self.last_report: dict = {}

    def _course_config(self, code: str, term: str) -> CourseConfig:
        for course in self.course_configs:
            if course.code == code.strip().upper() and course.term == term.strip().upper():
                return course
        raise KeyError(f"Configured course not found: {code}/{term}")

    def select(self, *, course_code: str, term: str, lecture_id: str | None = None,
               query: str | None = None, limit: int = 40, semantic: bool = False,
               semantic_force: bool = False, semantic_strict: bool = False) -> list[KeywordSelection]:
        self.last_report = {}
        limit = max(0, int(limit))
        cfg = self._course_config(course_code, term)
        course = self.repository.get_course(cfg.code, cfg.term)
        if course is None:
            raise KeyError(f"Course not initialized: {cfg.code}/{cfg.term}")
        build = self.repository.get_latest_course_lexicon_build(course.course_pk)
        if build is None:
            raise RuntimeError("No course lexicon exists. Run build-lexicon first.")
        gate = self.quality_gate = STTTermQualityGate(
            reviewed_terms=cfg.stt_reviewed_terms,
            reviewed_acronyms=cfg.stt_reviewed_acronyms, blocked_terms=cfg.stt_blocked_terms,
        )
        warnings: list[str] = []
        build_payload: dict = {}
        try:
            loaded = json.loads(Path(build.artifact_path).read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                build_payload = loaded
        except (OSError, ValueError):
            warnings.append("build_artifact_unavailable_for_metadata_audit")
        if build.extractor_version != EXTRACTOR_IMPLEMENTATION_VERSION:
            warnings.append("legacy_extractor_build: run build-lexicon before release validation")

        versions: dict = {}
        block_cache: dict = {}
        def version_hash(version_pk: str | None) -> str | None:
            if not version_pk:
                return None
            if version_pk not in versions:
                versions[version_pk] = self.repository.get_resource_version(version_pk)
            version = versions[version_pk]
            return version.sha256 if version else None

        def block_text(ev) -> str:
            if ev.source_type != "RESOURCE_BLOCK":
                return ""
            if ev.version_pk and ev.block_pk:
                if ev.version_pk not in block_cache:
                    block_cache[ev.version_pk] = {
                        b.block_pk: b.text for b in self.repository.list_resource_blocks(version_pk=ev.version_pk)
                    }
                if ev.block_pk in block_cache[ev.version_pk]:
                    return block_cache[ev.version_pk][ev.block_pk]
            # New extractor stores actual written definitions in matched_text;
            # a legacy bare canonical string cannot validate an acronym pair.
            return ev.matched_text

        def diagnostic_evidence(evidence, canonical: str) -> list[dict]:
            rows = []
            for ev in evidence:
                if ev.source_type != "RESOURCE_BLOCK":
                    continue
                text = block_text(ev)
                found = re.search(re.escape(canonical), text, re.IGNORECASE)
                index = found.start() if found else 0
                rows.append({
                    "resource_name": ev.resource_name, "resource_pk": ev.resource_pk,
                    "version_pk": ev.version_pk, "block_pk": ev.block_pk,
                    "locator": json.loads(ev.locator_json or "{}"),
                    "matched_text": ev.matched_text[:400],
                    "source_excerpt": text[max(0, index - 70):index + 180],
                })
                if len(rows) == 3:
                    break
            return rows

        context_parts = [query] if query else []
        transcript_parts: list[str] = []
        target_week = None
        primary_versions: set[tuple[str, str]] = set()
        if lecture_id:
            lecture = self.repository.get_lecture(lecture_id)
            if lecture is None:
                raise KeyError(f"Lecture not found: {lecture_id}")
            if lecture.course_pk != course.course_pk:
                raise ValueError(f"Lecture {lecture_id} does not belong to {cfg.code}/{cfg.term}")
            target_week = int(math.ceil(lecture.lecture_sequence / max(1, cfg.lectures_per_week)))
            transcript_parts = [
                s.text for s in self.repository.list_transcript_segments(
                    lecture_pk=lecture.lecture_pk, transcript_level="RAW"
                ) if s.text.strip()
            ]
            context_parts.extend(transcript_parts)
            primary_versions = {(b.resource_pk, b.version_pk)
                                for b in self.repository.list_lecture_resource_bindings(lecture.lecture_pk)
                                if b.role == "PRIMARY"}
        primary_hashes = {h for _, v in primary_versions if (h := version_hash(v))}
        primary_resources = {r for r, _ in primary_versions}
        recorded_versions = {s["version_pk"] for s in build_payload.get("source_versions", [])}
        if recorded_versions:
            for _, v in sorted(primary_versions):
                if v not in recorded_versions:
                    warnings.append(f"bound_version_not_in_build={v}: run build-lexicon")
        raw_transcript = "\n".join(transcript_parts)
        context = normalize_term("\n".join(context_parts))
        context_tokens = set(context.split())
        terms = self.repository.list_course_lexicon_terms(course_pk=course.course_pk, build_pk=build.build_pk)
        prepared = []
        alias_targets: dict[str, set[str]] = {}
        for item in terms:
            alias_rows = self.repository.list_course_lexicon_aliases(item.term_pk)
            evidence = self.repository.list_course_lexicon_evidence(item.term_pk)
            texts = tuple(dict.fromkeys(block_text(ev) for ev in evidence if ev.source_type == "RESOURCE_BLOCK"))
            decisions = [gate.validate_alias(item.canonical_term, a.alias, texts) for a in alias_rows]
            for decision in decisions:
                if decision.eligible and is_acronym_shape(decision.alias):
                    alias_targets.setdefault(decision.alias, set()).add(normalize_term(item.canonical_term))
            prepared.append((item, evidence, decisions))

        selections: list[KeywordSelection] = []
        audit_rows: dict[str, dict] = {}
        eligible_meta: dict[str, tuple[object, tuple]] = {}
        semantic_candidates: list[dict] = []
        deterministic_context: dict[str, dict] = {}
        for item, evidence, alias_decisions in prepared:
            alias_decisions = [replace(d, eligible=False, reason="conflicting_long_forms")
                               if d.eligible and len(alias_targets.get(d.alias, ())) > 1 else d
                               for d in alias_decisions]
            aliases = tuple(d.alias for d in alias_decisions if d.eligible)
            eligibility = gate.evaluate(item, evidence=evidence, validated_aliases=aliases)
            row = {
                "term_pk": item.term_pk, "canonical": item.canonical_term,
                "status": "REJECTED_QUALITY", "eligible": eligibility.eligible,
                "quality_reasons": list(eligibility.reasons),
                "alias_decisions": [asdict(d) for d in alias_decisions],
                "evidence": diagnostic_evidence(evidence, item.canonical_term),
            }
            audit_rows[item.term_pk] = row
            if not eligibility.eligible:
                continue
            score = float(item.score)
            reasons = [f"base={item.score:.2f}", *eligibility.reasons]
            exact_primary = {(ev.resource_pk, ev.version_pk) for ev in evidence
                             if ev.source_type == "RESOURCE_BLOCK"
                             and (ev.resource_pk, ev.version_pk) in primary_versions}
            identical_primary = {version_hash(ev.version_pk) for ev in evidence
                                 if ev.source_type == "RESOURCE_BLOCK" and ev.version_pk
                                 and version_hash(ev.version_pk) in primary_hashes}
            primary = bool(exact_primary or identical_primary)
            # Deduplicated copies are one source, not independent votes.
            support = max(1, len(identical_primary)) if primary else 0
            exact = bool(context and any(_contains_phrase(context, v) for v in (item.canonical_term, *aliases)))
            overlap = 0.0
            if exact:
                score += 8.0
                reasons.append("context_exact")
            elif context:
                overlap = max((_token_overlap(context_tokens, v) for v in (item.canonical_term, *aliases)), default=0.0)
                if overlap:
                    score += 2.5 * overlap
                    reasons.append(f"context_overlap={overlap:.2f}")

            if primary:
                support_extra = min(PRIMARY_SUPPORT_EXTRA_CAP, PRIMARY_SUPPORT_STEP * max(0, support - 1))
                if exact:
                    primary_bonus = PRIMARY_EXACT_BONUS + support_extra
                    primary_context = "exact"
                elif overlap > 0.0:
                    primary_bonus = PRIMARY_OVERLAP_BONUS + support_extra
                    primary_context = "overlap"
                else:
                    primary_bonus = PRIMARY_ONLY_BONUS + support_extra
                    primary_context = "resource_only"
                score += primary_bonus
                reasons.append(f"primary_resource={support}")
                reasons.append(f"primary_context={primary_context}")
                reasons.append(f"primary_bonus={primary_bonus:.2f}")
                if not exact_primary:
                    reasons.append("primary_identical_content")
            elif any(ev.resource_pk in primary_resources for ev in evidence):
                reasons.append("same_resource_unbound_version_no_primary_boost")
            matched_names = {ev.resource_name for ev in evidence if ev.resource_name
                             and target_week is not None and target_week in resource_weeks(ev.resource_name)}
            instructional_generic = _instructional_generic_phrase(item.canonical_term, evidence)
            effective_week = bool(matched_names)
            if instructional_generic and not exact and not primary:
                # Generic assignment wording remains in the broad lexicon, but it
                # should not outrank lecture-domain terms merely because an
                # assignment filename matches the current week. Exact speech/query
                # evidence or a user PRIMARY binding still overrides this penalty.
                score -= 2.0
                reasons.append("instructional_source_penalty=-2.00")
                if matched_names:
                    effective_week = False
                    reasons.append("week_hint_suppressed=instructional_source")
            if matched_names and effective_week:
                score += min(5.0, 3.0 + 0.5 * len(matched_names))
                reasons.append(f"week={target_week}")
            if any(is_acronym_shape(alias) for alias in aliases):
                score += 0.75
                reasons.append("alias_priority_bonus=0.75")
            priority = _priority_tier(
                exact=exact, overlap=overlap, primary=primary, week=effective_week
            )
            selections.append(KeywordSelection(
                term_pk=item.term_pk, canonical_term=item.canonical_term, aliases=aliases,
                base_score=float(item.score), selection_score=round(score, 6),
                reasons=tuple(dict.fromkeys(reasons)), priority_tier=priority,
            ))
            eligible_meta[item.term_pk] = (item, tuple(evidence))
            evidence_scope = {
                "transcript_query_signal": (
                    "EXACT" if exact else "OVERLAP" if overlap > 0.0 else "NONE"
                ),
                "primary_support": "PRESENT" if primary else "NONE",
                "primary_support_count": support,
                "course_context_only": bool(not exact and overlap <= 0.0 and not primary),
                "current_lecture_evidence_present": bool(exact or overlap > 0.0 or primary),
            }
            deterministic_context[item.term_pk] = {
                "context_exact": exact,
                "context_overlap": round(overlap, 4),
                "primary": primary,
                "primary_support": support,
                "filename_week": effective_week,
                "evidence_scope": evidence_scope,
            }
            semantic_evidence = []
            written_evidence = [ev for ev in evidence if ev.source_type == "RESOURCE_BLOCK"]
            written_evidence.sort(key=lambda ev: (
                0 if (ev.resource_pk, ev.version_pk) in primary_versions else
                1 if (ev.version_pk and version_hash(ev.version_pk) in primary_hashes) else 2,
                ev.resource_name or "",
                ev.block_pk or "",
            ))
            for ev in written_evidence[:6]:
                text = block_text(ev)
                found = None
                for surface in (item.canonical_term, *aliases):
                    found = re.search(re.escape(surface), text, re.IGNORECASE)
                    if found:
                        break
                index = found.start() if found else 0
                role = "COURSE_CONTEXT"
                if (ev.resource_pk, ev.version_pk) in primary_versions:
                    role = "PRIMARY"
                elif ev.version_pk and version_hash(ev.version_pk) in primary_hashes:
                    role = "PRIMARY_IDENTICAL_CONTENT"
                semantic_evidence.append({
                    "resource_name": ev.resource_name,
                    "locator": json.loads(ev.locator_json or "{}"),
                    "role": role,
                    "excerpt": text[max(0, index - 80):index + 260],
                })
            semantic_candidates.append({
                "term_pk": item.term_pk,
                "canonical": item.canonical_term,
                "aliases": list(aliases),
                "base_score": round(float(item.score), 4),
                "deterministic": deterministic_context[item.term_pk],
                "evidence": semantic_evidence,
            })
            row.update(status="RANK_LIMIT", priority_tier=list(priority), selection_score=round(score, 6))

        # Give the LLM only deterministically safe alternate canonical targets.
        # This makes canonicalization a phrase-normalization task instead of an
        # open-ended semantic/ontology mapping problem. The final provenance guard
        # below remains authoritative even when the model ignores these hints.
        selection_by_pk_for_prompt = {item.term_pk: item for item in selections}
        candidate_by_pk = {str(row["term_pk"]): row for row in semantic_candidates}
        for source_pk, candidate in candidate_by_pk.items():
            source = selection_by_pk_for_prompt.get(source_pk)
            source_meta = eligible_meta.get(source_pk)
            if source is None or source_meta is None:
                candidate["canonical_options"] = []
                continue
            options = []
            for target in selections:
                if target.term_pk == source_pk:
                    continue
                target_meta = eligible_meta.get(target.term_pk)
                if target_meta is None:
                    continue
                if not _semantic_merge_allowed(
                    source, target, source_meta[1], target_meta[1]
                ):
                    continue
                options.append({
                    "term_pk": target.term_pk,
                    "canonical": target.canonical_term,
                })
            options.sort(key=lambda option: (
                -len(normalize_term(option["canonical"]).split()),
                option["canonical"].casefold(),
                option["term_pk"],
            ))
            candidate["canonical_options"] = options

        semantic_result = None
        semantic_error: str | None = None
        semantic_evaluated: set[str] = set()
        semantic_subsumed: dict[str, str] = {}
        semantic_subsumed_reason: dict[str, str] = {}
        if semantic:
            if self.semantic_router is None:
                semantic_error = "semantic_router_requested_but_not_configured"
                if semantic_strict:
                    raise SemanticRoutingError(semantic_error)
                warnings.append(semantic_error)
            else:
                try:
                    semantic_result = self.semantic_router.route(
                        course=f"{cfg.code}/{cfg.term}",
                        lecture_id=lecture_id,
                        build_pk=build.build_pk,
                        input_hash=build.input_hash,
                        transcript=raw_transcript,
                        query=query,
                        primary_bindings=[
                            {"resource_pk": r, "version_pk": v}
                            for r, v in sorted(primary_versions)
                        ],
                        candidates=semantic_candidates,
                        force=semantic_force,
                    )
                except SemanticRoutingError as exc:
                    semantic_error = str(exc)
                    if semantic_strict:
                        raise
                    warnings.append(f"semantic_router_fallback={semantic_error}")

        if semantic_result is not None:
            semantic_by_term = semantic_result.by_term()
            semantic_evaluated = set(semantic_by_term)
            for missing_pk in semantic_result.missing_term_pks:
                if missing_pk in audit_rows:
                    audit_rows[missing_pk].setdefault("semantic_warnings", []).append(
                        "semantic_missing_fallback_to_deterministic"
                    )
            if semantic_result.missing_term_pks:
                warnings.append(
                    "semantic_missing_fallback_count="
                    f"{len(semantic_result.missing_term_pks)}"
                )
            updated_selections: list[KeywordSelection] = []
            for selection in selections:
                decision = semantic_by_term.get(selection.term_pk)
                row = audit_rows[selection.term_pk]
                scope = deterministic_context.get(selection.term_pk, {}).get(
                    "evidence_scope", {}
                )
                course_context_only = bool(scope.get("course_context_only"))
                if decision is None:
                    if course_context_only:
                        # Missing/over-budget semantic judgments must not turn a
                        # course-only candidate into a current-lecture hint. This is
                        # an evidence-availability invariant, not a term blacklist.
                        row["semantic"] = {
                            "relevance": "LOW",
                            "relevance_rank": 1,
                            "canonical_term_pk": selection.term_pk,
                            "reason": "No current-lecture evidence; course-context only.",
                            "model_relevance": None,
                            "evidence_ceiling_applied": True,
                        }
                        row.setdefault("semantic_warnings", []).append(
                            "course_context_only_nonemitting_without_semantic_decision"
                        )
                        row.update(
                            status="REJECTED_SEMANTIC",
                            semantic_reject_reason=(
                                "No current-lecture evidence; course-context only."
                            ),
                            semantic_gate="EVIDENCE_CEILING_COURSE_CONTEXT_ONLY",
                        )
                        continue
                    updated_selections.append(selection)
                    continue

                effective_relevance = decision.relevance
                effective_rank = decision.relevance_rank
                effective_reason = decision.reason
                evidence_ceiling_applied = False
                if course_context_only and decision.relevance in {"HIGH", "MEDIUM"}:
                    # The LLM may know that a course-only term is technically
                    # associated with the lecture. That knowledge is explicitly not
                    # evidence that the term was used in this lecture.
                    effective_relevance = "LOW"
                    effective_rank = 1
                    effective_reason = "No current-lecture evidence; course-context only."
                    evidence_ceiling_applied = True
                    row.setdefault("semantic_warnings", []).append(
                        "llm_relevance_demoted_by_course_context_evidence_ceiling"
                    )

                row["semantic"] = {
                    "relevance": effective_relevance,
                    "relevance_rank": effective_rank,
                    "canonical_term_pk": decision.canonical_term_pk,
                    "reason": effective_reason,
                    "model_relevance": decision.relevance,
                    "model_reason": decision.reason,
                    "evidence_ceiling_applied": evidence_ceiling_applied,
                }
                if effective_relevance in {"LOW", "REJECT"}:
                    row.update(
                        status="REJECTED_SEMANTIC",
                        semantic_reject_reason=effective_reason,
                        semantic_gate=(
                            "EVIDENCE_CEILING_COURSE_CONTEXT_ONLY"
                            if evidence_ceiling_applied
                            else "LOW_NOT_EMITTED"
                            if effective_relevance == "LOW"
                            else "REJECT"
                        ),
                    )
                    continue
                updated_selections.append(replace(
                    selection,
                    reasons=tuple(dict.fromkeys((
                        *selection.reasons,
                        f"semantic_relevance={effective_relevance}",
                    ))),
                    semantic_relevance=effective_relevance,
                    semantic_rank=effective_rank,
                    semantic_reason=effective_reason,
                ))
            selections = updated_selections
            selection_by_pk = {item.term_pk: item for item in selections}
            for source_pk, decision in semantic_by_term.items():
                target_pk = decision.canonical_term_pk
                if source_pk == target_pk:
                    continue
                source = selection_by_pk.get(source_pk)
                target = selection_by_pk.get(target_pk)
                source_meta = eligible_meta.get(source_pk)
                target_meta = eligible_meta.get(target_pk)
                if source is None or target is None or source_meta is None or target_meta is None:
                    audit_rows[source_pk].setdefault("semantic_warnings", []).append(
                        "canonical_target_not_available_after_semantic_gate"
                    )
                    continue
                if not _semantic_merge_allowed(
                    source, target, source_meta[1], target_meta[1]
                ):
                    audit_rows[source_pk].setdefault("semantic_warnings", []).append(
                        "canonical_target_rejected_by_provenance_guard"
                    )
                    continue
                semantic_subsumed[source_pk] = target_pk
                semantic_subsumed_reason[source_pk] = "llm_canonical_same_evidence"

            # Refuse cyclic LLM canonical mappings rather than guessing a winner.
            for source_pk in list(semantic_subsumed):
                seen = {source_pk}
                target_pk = semantic_subsumed[source_pk]
                while target_pk in semantic_subsumed:
                    if target_pk in seen:
                        semantic_subsumed.pop(source_pk, None)
                        semantic_subsumed_reason.pop(source_pk, None)
                        audit_rows[source_pk].setdefault("semantic_warnings", []).append(
                            "canonical_cycle_rejected"
                        )
                        break
                    seen.add(target_pk)
                    target_pk = semantic_subsumed[target_pk]

        # Evidence-aware phrase subsumption is intentionally a routing concern:
        # the broad lexicon remains auditable, while STT hints drop mechanical
        # subphrases that have no independent source occurrence.
        winner_candidates: dict[str, list[KeywordSelection]] = {}
        for i, left in enumerate(selections):
            left_tokens = normalize_term(left.canonical_term).split()
            left_meta = eligible_meta.get(left.term_pk)
            if left_meta is None:
                continue
            for right in selections[i + 1:]:
                if (semantic_result is not None and left.term_pk in semantic_evaluated
                        and right.term_pk in semantic_evaluated):
                    # The LLM has already made the ambiguous same-concept canonical
                    # choice for this pair. Deterministic phrase heuristics remain
                    # only as fallback for candidates outside the semantic budget.
                    continue
                right_tokens = normalize_term(right.canonical_term).split()
                right_meta = eligible_meta.get(right.term_pk)
                if right_meta is None or len(left_tokens) == len(right_tokens):
                    continue
                if len(left_tokens) < len(right_tokens):
                    short_sel, long_sel = left, right
                    short_meta, long_meta = left_meta, right_meta
                else:
                    short_sel, long_sel = right, left
                    short_meta, long_meta = right_meta, left_meta
                short_item, short_ev = short_meta
                long_item, long_ev = long_meta
                winner_pk = _same_evidence_phrase_preference(
                    short_sel, long_sel, short_item, long_item, short_ev, long_ev
                )
                if winner_pk is None:
                    continue
                winner = short_sel if winner_pk == short_sel.term_pk else long_sel
                loser = long_sel if winner_pk == short_sel.term_pk else short_sel
                winner_candidates.setdefault(loser.term_pk, []).append(winner)

        subsumed_by: dict[str, str] = dict(semantic_subsumed)
        subsumed_reason: dict[str, str] = dict(semantic_subsumed_reason)
        for loser_pk, winners in winner_candidates.items():
            if loser_pk in subsumed_by:
                continue
            loser = next(s for s in selections if s.term_pk == loser_pk)
            loser_len = len(normalize_term(loser.canonical_term).split())
            # Prefer the closest containment representative, then the stronger route.
            winners.sort(key=lambda item: (
                abs(len(normalize_term(item.canonical_term).split()) - loser_len),
                -item.selection_score, -item.base_score, item.canonical_term.casefold(), item.term_pk,
            ))
            subsumed_by[loser_pk] = winners[0].term_pk
            subsumed_reason[loser_pk] = "same_evidence_subphrase"

        # Exact/overlap/none remains the hard context axis. When the optional
        # semantic layer is active, the LLM judges relevance *within* that axis,
        # then deterministic overlap strength / PRIMARY / week / scores break ties.
        # Thus a resource-only term still cannot leapfrog transcript overlap/exact.
        if semantic_result is not None:
            selections.sort(key=lambda s: (
                -s.priority_tier[0],
                -s.semantic_rank,
                -s.priority_tier[1],
                -s.priority_tier[2],
                -s.priority_tier[3],
                -s.selection_score,
                -s.base_score,
                s.canonical_term.casefold(),
                s.term_pk,
            ))
        else:
            selections.sort(key=lambda s: (*(-v for v in s.priority_tier),
                                           -s.selection_score, -s.base_score,
                                           s.canonical_term.casefold(), s.term_pk))
        selected: list[KeywordSelection] = []
        seen_families: dict[str, str] = {}
        for rank, selection in enumerate(selections, 1):
            row = audit_rows[selection.term_pk]
            row["eligible_rank"] = rank
            if selection.term_pk in subsumed_by:
                duplicate_of = subsumed_by[selection.term_pk]
                visited = {selection.term_pk}
                while duplicate_of in subsumed_by and duplicate_of not in visited:
                    visited.add(duplicate_of)
                    duplicate_of = subsumed_by[duplicate_of]
                row.update(status="DEDUPLICATED", duplicate_of=duplicate_of,
                           dedup_reason=subsumed_reason.get(
                               selection.term_pk, "same_evidence_subphrase"
                           ))
                continue
            family = morphology_family(selection.canonical_term)
            if family in seen_families:
                row.update(status="DEDUPLICATED", duplicate_of=seen_families[family],
                           dedup_reason="morphology_family")
                continue
            seen_families[family] = selection.term_pk
            if len(selected) < limit:
                selected.append(selection)
                row.update(status="SELECTED", selection_rank=len(selected), reasons=list(selection.reasons))
        counts: dict[str, int] = {}
        for row in audit_rows.values():
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        semantic_report = {
            "requested": bool(semantic),
            "used": semantic_result is not None,
            "fallback_error": semantic_error,
        }
        if semantic_result is not None:
            semantic_report.update({
                "provider": getattr(self.semantic_router, "provider", "unknown"),
                "model": semantic_result.model,
                "policy_version": semantic_result.policy_version,
                "prompt_version": semantic_result.prompt_version,
                "cache_hit": semantic_result.cache_hit,
                "cache_key": semantic_result.cache_key,
                "cache_path": str(semantic_result.cache_path),
                "request_id": semantic_result.request_id,
                "input_tokens": semantic_result.input_tokens,
                "output_tokens": semantic_result.output_tokens,
                "estimated_cost_usd": semantic_result.estimated_cost_usd,
                "cached_source_estimated_cost_usd": semantic_result.cached_source_estimated_cost_usd,
                "evaluated_candidate_count": len(semantic_evaluated),
                "missing_candidate_count": len(semantic_result.missing_term_pks),
                "missing_term_pks": list(semantic_result.missing_term_pks),
            })
        semantic_active = semantic_result is not None
        self.last_report = {
            "schema_version": (
                "stage623-routing-audit-v1" if semantic_active else "stage612-routing-audit-v1"
            ),
            "course": f"{cfg.code}/{cfg.term}",
            "lecture_id": lecture_id, "build_pk": build.build_pk, "input_hash": build.input_hash,
            "extractor_version": build.extractor_version, "quality_policy": gate.policy_signature(),
            "primary_bindings": [{"resource_pk": r, "version_pk": v} for r, v in sorted(primary_versions)],
            "routing_policy_version": (
                HYBRID_ROUTING_POLICY_VERSION if semantic_active else ROUTING_POLICY_VERSION
            ),
            "ranking_policy": (
                "semantic_gate=HIGH|MEDIUM_only; course_context_only<=LOW; "
                "context_level > LLM_semantic_relevance > context_overlap_strength > "
                "PRIMARY_tiebreak > filename_week > score; deterministic provenance "
                "guards LLM merges"
                if semantic_active else
                "context_exact > context_overlap_strength > PRIMARY_tiebreak "
                "> filename_week > score; PRIMARY_without_context_cannot_outrank_context"
            ),
            "priority_semantics": [
                "context_level:2=exact,1=overlap,0=none",
                "context_strength_milli:1000=exact,1..999=overlap",
                "primary_tiebreak:1 when term is supported by a bound PRIMARY resource",
                "filename_week:1 when filename/week heuristic matches",
                "semantic_relevance:HIGH=3,MEDIUM=2 are selectable; LOW/REJECT are not emitted when semantic routing is active",
            ],
            "semantic_router": semantic_report,
            "semantic_emission_policy": (
                "HIGH_MEDIUM_ONLY" if semantic_active else "DETERMINISTIC_ELIGIBLE"
            ),
            "semantic_evidence_policy": (
                "CLOSED_EVIDENCE_WORLD_COURSE_CONTEXT_CEILING"
                if semantic_active else "DETERMINISTIC"
            ),
            "keyword_policy": "canonical_first_then_validated_aliases",
            "candidate_count": len(terms), "selection_limit": limit,
            "counts": counts, "warnings": warnings, "decisions": list(audit_rows.values()),
            "extraction_alias_audit": build_payload.get("alias_audit", []),
        }
        return selected

    @staticmethod
    def keyword_emissions(selections: Iterable[KeywordSelection], *, limit: int = 40,
                          include_aliases: bool = True) -> tuple[KeywordEmission, ...]:
        limit = max(0, int(limit))
        if not limit:
            return ()
        selections = tuple(selections)
        candidates = [(s.canonical_term, s.term_pk, "canonical") for s in selections]
        if include_aliases:
            candidates.extend((alias, s.term_pk, "alias") for s in selections
                              for alias in sorted(s.aliases, key=lambda a: (not is_acronym_shape(a), len(a), a.casefold()))
                              if STTTermQualityGate.alias_eligible(alias))
        output: list[KeywordEmission] = []
        seen: set[str] = set()
        for value, term_pk, kind in candidates:
            family = morphology_family(value)
            if not family or family in seen:
                continue
            seen.add(family)
            output.append(KeywordEmission(value, term_pk, kind))
            if len(output) == limit:
                break
        return tuple(output)

    @staticmethod
    def keyword_strings(selections: Iterable[KeywordSelection], *, limit: int = 40,
                        include_aliases: bool = True) -> tuple[str, ...]:
        return tuple(item.value for item in LexiconRouter.keyword_emissions(
            selections, limit=limit, include_aliases=include_aliases))
