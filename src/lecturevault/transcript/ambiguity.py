from __future__ import annotations

from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
import hashlib
import json
from pathlib import Path
import re
from typing import Iterable

from lecturevault.config import AmbiguityDetectionConfig, CourseConfig, SemanticRoutingConfig
from lecturevault.db.models import (
    AmbiguityCandidate,
    CourseLexiconEvidence,
    CourseLexiconTerm,
    Marker,
    TranscriptAmbiguity,
    TranscriptSegment,
)
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.lexicon.acronyms import is_acronym_shape
from lecturevault.lexicon.extract import normalize_term
from lecturevault.lexicon.quality import (
    STTTermQualityGate,
    is_known_domain_acronym,
    morphology_family,
)
from lecturevault.lexicon.router import LexiconRouter
from lecturevault.lexicon.semantic_router import (
    OpenAISemanticLexiconRouter,
    SemanticRoutingError,
)
from lecturevault.transcript.code_identifier import (
    PrimaryCodeEvidence,
    VerifiedCodeIdentifier,
    code_context_overlap,
    extract_verified_code_identifiers,
    is_strict_code_identifier,
)


_TOKEN_RE = re.compile(r"(?u)[^\W_]+(?:[-'][^\W_]+)*")

_STOPWORDS = frozenset({
    "a", "an", "the", "and", "or", "but", "to", "of", "in", "on", "for",
    "with", "by", "from", "as", "is", "are", "was", "were", "be", "been",
    "being", "this", "that", "these", "those", "it", "its", "your", "our",
    "their", "my", "so", "here", "there", "then", "than", "we", "you",
    "they", "i", "he", "she", "do", "does", "did", "using",
})


def _content_words(text: str) -> tuple[str, ...]:
    return tuple(
        token for token in normalize_term(text).split()
        if token and token not in _STOPWORDS
    )


def _root_variants(token: str) -> frozenset[str]:
    value = normalize_term(token)
    if not value or " " in value:
        return frozenset()
    roots = {value}
    suffixes = (
        "ization", "isation", "ition", "ation", "tion", "sion", "ion",
        "ence", "ance", "ment", "ness", "ity", "ing", "ied", "ies",
        "ed", "es", "s", "e",
    )
    for suffix in suffixes:
        if value.endswith(suffix) and len(value) - len(suffix) >= 4:
            stem = value[:-len(suffix)]
            roots.add(stem)
            # squared/square, decomposed/decompose style restoration.
            if suffix in {"ed", "ing"}:
                roots.add(stem + "e")
    return frozenset(root for root in roots if len(root) >= 4)


def _morphology_like_variant(left: str, right: str) -> bool:
    left_norm = normalize_term(left)
    right_norm = normalize_term(right)
    if {left_norm, right_norm} == {"least square", "least squares"}:
        # The fixed technical expression is worth preserving as a correction case.
        return False
    if morphology_family(left) == morphology_family(right):
        return True
    left_words = _content_words(left)
    right_words = _content_words(right)
    if not left_words or len(left_words) != len(right_words):
        return False
    changed = False
    for a, b in zip(left_words, right_words):
        if a == b:
            continue
        changed = True
        if not (_root_variants(a) & _root_variants(b)):
            return False
    return changed


def _token_similarity(left: str, right: str) -> float:
    return SequenceMatcher(None, normalize_term(left), normalize_term(right)).ratio()


def _single_substitution_pair(
    raw_words: tuple[str, ...],
    candidate_words: tuple[str, ...],
) -> tuple[str, str] | None:
    if len(raw_words) != len(candidate_words) or len(raw_words) < 2:
        return None
    mismatches = [
        (a, b) for a, b in zip(raw_words, candidate_words) if a != b
    ]
    if len(mismatches) != 1:
        return None
    return mismatches[0]


def _strong_single_substitution(raw_words: tuple[str, ...], candidate_words: tuple[str, ...]) -> bool:
    mismatch = _single_substitution_pair(raw_words, candidate_words)
    return mismatch is not None and _token_similarity(*mismatch) >= 0.78


def _primary_attested_substitution_conflict(
    raw_words: tuple[str, ...],
    candidate_words: tuple[str, ...],
    primary_attested_surfaces: frozenset[str],
) -> bool:
    """Return True when the would-be corrupted raw token is itself PRIMARY-grounded.

    Precision-first Stage 7.2.2 rule: if a same-length fuzzy replacement differs
    by one token and that raw token is explicitly attested as a lexicon surface
    in a currently bound PRIMARY resource, prefer the raw reading.  This is what
    protects lecture-specific valid words such as ``depression`` from being
    rewritten to a nearby course term such as ``regression``.
    """

    mismatch = _single_substitution_pair(raw_words, candidate_words)
    if mismatch is None:
        return False
    raw_word, candidate_word = mismatch
    if raw_word == candidate_word or len(raw_word) < 4:
        return False
    return raw_word in primary_attested_surfaces


def _structural_fuzzy_allowed(
    raw_text: str,
    candidate_text: str,
    protected_surfaces: frozenset[str],
    primary_attested_surfaces: frozenset[str],
) -> bool:
    raw_norm = normalize_term(raw_text)
    raw_words = _content_words(raw_text)
    candidate_words = _content_words(candidate_text)
    if not raw_words or not candidate_words:
        return False
    if _morphology_like_variant(raw_text, candidate_text):
        return False

    # Never invent an additional technical head from ordinary surrounding prose.
    if len(candidate_words) > len(raw_words):
        return False

    contained_protected = tuple(
        surface for surface in protected_surfaces
        if surface != raw_norm and _phrase_present(raw_norm, surface)
    )
    if contained_protected:
        # If the raw span already contains a protected technical surface that is
        # merely a morphological variant of the candidate, the surrounding prose
        # must not be deleted.  Examples: "just residual" -> Residuals and
        # "residual just" -> Residuals.
        if any(_morphology_like_variant(surface, candidate_text) for surface in contained_protected):
            return False
        if _primary_attested_substitution_conflict(
            raw_words, candidate_words, primary_attested_surfaces
        ):
            return False
        if _strong_single_substitution(raw_words, candidate_words):
            return True
        if len(candidate_words) == 1:
            candidate_compact = _compact(candidate_text)
            if any(
                len(surface.split()) == 1
                and len(_compact(surface)) >= 4
                and _compact(surface) in candidate_compact
                for surface in contained_protected
            ):
                return True
        return False

    if len(raw_words) == len(candidate_words):
        if len(raw_words) == 1:
            raw_all_words = tuple(normalize_term(raw_text).split())
            if len(raw_all_words) > 1:
                # A discourse/grammar fragment such as "probably be" must not
                # become a technical noun such as "Probability".
                if _token_similarity(raw_words[0], candidate_words[0]) < 0.86:
                    return False
            return True
        if _primary_attested_substitution_conflict(
            raw_words, candidate_words, primary_attested_surfaces
        ):
            return False
        # Multi-token corrections require exactly one strong corrupted token.
        # A single exact anchor is not sufficient: that rule produced false
        # positives such as "multiplicative, it means" -> Multiplicative Model
        # and "multiplicative time" -> Multiplicative Model.
        return _strong_single_substitution(raw_words, candidate_words)

    # Phrase -> shorter-term fusion (order correlation -> autocorrelation) is
    # allowed only when one raw token strongly aligns to the resulting term.
    if len(candidate_words) == 1:
        target = candidate_words[0]
        return max((_token_similarity(word, target) for word in raw_words), default=0.0) >= 0.80
    return False


@dataclass(frozen=True)
class _Token:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class _SurfaceCandidate:
    surface: str
    canonical: str
    term_pk: str | None
    alias_pk: str | None
    source: str
    term_type: str
    lecture_selected: bool
    semantic_relevance: str | None
    primary_evidence: tuple[CourseLexiconEvidence | PrimaryCodeEvidence, ...]
    identifier_kind: str | None = None
    code_context_terms: frozenset[str] = frozenset()

    @property
    def normalized(self) -> str:
        return normalize_term(self.surface)

    @property
    def token_count(self) -> int:
        return max(1, len(self.normalized.split()))

    @property
    def acronym(self) -> bool:
        return is_acronym_shape(self.surface)


@dataclass(frozen=True)
class _CandidateMatch:
    surface: _SurfaceCandidate
    lexical_score: float
    context_score: float
    final_score: float
    context_segments: tuple[TranscriptSegment, ...]
    unclear_markers: tuple[Marker, ...]


@dataclass(frozen=True)
class DetectedCandidate:
    candidate_pk: str
    candidate_text: str
    candidate_source: str
    term_pk: str | None
    alias_pk: str | None
    rank: int
    lexical_score: float
    context_score: float
    final_score: float
    eligible_for_auto_resolution: bool
    evidence_types: tuple[str, ...]


@dataclass(frozen=True)
class DetectedAmbiguity:
    ambiguity_pk: str
    segment_pk: str
    segment_id: str
    raw_start_char: int
    raw_end_char: int
    raw_text: str
    ambiguity_type: str
    ambiguity_family: str
    detection_method: str
    detection_score: float
    candidates: tuple[DetectedCandidate, ...]


@dataclass(frozen=True)
class AmbiguityDetectionReport:
    lecture_id: str
    detector_version: str
    generator_version: str
    raw_segment_count: int
    candidate_surface_count: int
    candidate_universe_hash: str
    protected_surface_count: int
    primary_attested_surface_count: int
    code_identifier_candidate_count: int
    code_identifier_detection_count: int
    unclear_marker_count: int
    admission_policy: str
    semantic_cache_used: bool
    semantic_cache_path: str | None
    detected_ambiguity_count: int
    ambiguities: tuple[DetectedAmbiguity, ...]

    def to_dict(self) -> dict:
        return asdict(self)


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", normalize_term(text))


def _levenshtein(left: str, right: str) -> int:
    if left == right:
        return 0
    if not left:
        return len(right)
    if not right:
        return len(left)
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, start=1):
        current = [i]
        for j, b in enumerate(right, start=1):
            current.append(min(
                current[-1] + 1,
                previous[j] + 1,
                previous[j - 1] + (a != b),
            ))
        previous = current
    return previous[-1]


def _simple_single_word_plural(left: str, right: str) -> bool:
    a = normalize_term(left)
    b = normalize_term(right)
    if " " in a or " " in b or not a or not b:
        return False
    pairs = ((a, b), (b, a))
    for short, long in pairs:
        if len(short) < 4:
            continue
        if long == short + "s" or long == short + "es":
            return True
        if short.endswith("y") and long == short[:-1] + "ies":
            return True
    return False


def _phrase_present(text: str, phrase: str) -> bool:
    haystack = normalize_term(text)
    needle = normalize_term(phrase)
    if not haystack or not needle:
        return False
    return re.search(
        rf"(?<![0-9a-z가-힣]){re.escape(needle)}(?![0-9a-z가-힣])",
        haystack,
    ) is not None


def _boundary_extension_completes_protected_surface(
    *,
    text: str,
    tokens: tuple[_Token, ...],
    start_idx: int,
    end_idx: int,
    raw_text: str,
    protected_surfaces: frozenset[str],
) -> bool:
    """Protect a valid technical phrase completed just outside a fuzzy span.

    Span generation intentionally tries nearby token widths, but that can truncate
    a valid phrase and compare the fragment to a different candidate.  Example:
    ``multiplicative time series`` previously yielded the fragment
    ``multiplicative time`` -> ``Multiplicative Model``.  If adding exactly one
    boundary token completes a known multi-token protected surface, the shorter
    span is not a correction target.
    """

    raw_norm = normalize_term(raw_text)
    extensions: list[str] = []
    if start_idx > 0:
        extensions.append(text[tokens[start_idx - 1].start:tokens[end_idx - 1].end])
    if end_idx < len(tokens):
        extensions.append(text[tokens[start_idx].start:tokens[end_idx].end])
    for extended in extensions:
        extended_norm = normalize_term(extended)
        for surface in protected_surfaces:
            if len(surface.split()) < 2:
                continue
            if _phrase_present(raw_norm, surface):
                continue
            if _phrase_present(extended_norm, surface):
                return True
    return False


def _clip_excerpt(text: str, phrase: str, *, max_chars: int = 220) -> str:
    compact_text = re.sub(r"\s+", " ", str(text)).strip()
    if len(compact_text) <= max_chars:
        return compact_text
    idx = compact_text.lower().find(str(phrase).lower())
    if idx < 0:
        return compact_text[: max_chars - 1] + "…"
    half = max_chars // 2
    start = max(0, idx - half)
    end = min(len(compact_text), start + max_chars)
    start = max(0, end - max_chars)
    prefix = "…" if start else ""
    suffix = "…" if end < len(compact_text) else ""
    return prefix + compact_text[start:end] + suffix


class _CacheOnlySemanticRouter:
    provider = "openai"

    def __init__(self, *, config: SemanticRoutingConfig, cache_dir: Path):
        self.backend = OpenAISemanticLexiconRouter(config=config, cache_dir=cache_dir)

    def route(self, **kwargs):
        return self.backend.route_cached_only(**kwargs)


class TechnicalAmbiguityDetector:
    """Stage 7.2 deterministic technical-term ambiguity detector.

    The detector never calls STT or an LLM. It proposes only Stage 6 verified
    surfaces: lecture-routed lexicon terms, exact PRIMARY-resource terms, and
    validated aliases. Exact/known-valid surfaces are protected from fuzzy
    correction so precision is favored over recall.
    """

    def __init__(
        self,
        *,
        repository: LectureVaultRepository,
        course_configs: Iterable[CourseConfig],
        config: AmbiguityDetectionConfig | None = None,
        semantic_config: SemanticRoutingConfig | None = None,
        semantic_cache_dir: str | Path | None = None,
    ):
        self.repository = repository
        self.course_configs = tuple(course_configs)
        self.config = config or AmbiguityDetectionConfig()
        self.semantic_config = semantic_config
        self.semantic_cache_dir = (
            Path(semantic_cache_dir).expanduser().resolve()
            if semantic_cache_dir is not None else None
        )
        self._validate_config()

    def _validate_config(self) -> None:
        for name in (
            "similarity_threshold",
            "single_token_similarity_threshold",
            "min_detection_score",
            "primary_bonus",
            "lecture_lexicon_bonus",
            "validated_alias_bonus",
            "context_bonus",
            "unclear_bonus",
            "code_identifier_min_context_score",
            "code_identifier_min_detection_score",
            "code_identifier_auto_candidate_margin",
        ):
            value = float(getattr(self.config, name))
            if not 0 <= value <= 1:
                raise ValueError(f"ambiguity_detection.{name} must be between 0 and 1")
        if self.config.max_candidates_per_ambiguity < 1:
            raise ValueError("max_candidates_per_ambiguity must be >= 1")
        if self.config.candidate_pool_limit < 1:
            raise ValueError("candidate_pool_limit must be >= 1")
        if self.config.code_identifier_max_edit_distance < 0:
            raise ValueError("ambiguity_detection.code_identifier_max_edit_distance must be >= 0")

    def _course_config(self, code: str, term: str) -> CourseConfig:
        for cfg in self.course_configs:
            if cfg.code.strip().upper() == code.strip().upper() and cfg.term.strip().upper() == term.strip().upper():
                return cfg
        raise KeyError(f"Configured course not found: {code}/{term}")

    def _candidate_universe(
        self,
        *,
        lecture_id: str,
        course_pk: str,
        course_code: str,
        term: str,
        lecture_pk: str,
        cfg: CourseConfig,
    ) -> tuple[
        tuple[_SurfaceCandidate, ...],
        frozenset[str],
        frozenset[str],
        str,
        Path | None,
    ]:
        cache_router = None
        if self.semantic_config is not None and self.semantic_cache_dir is not None:
            cache_router = _CacheOnlySemanticRouter(
                config=self.semantic_config,
                cache_dir=self.semantic_cache_dir,
            )
        router = LexiconRouter(
            repository=self.repository,
            course_configs=self.course_configs,
            semantic_router=cache_router,
        )
        routed = router.select(
            course_code=course_code,
            term=term,
            lecture_id=lecture_id,
            limit=self.config.candidate_pool_limit,
            semantic=cache_router is not None,
            semantic_strict=False,
        )
        routed_by_term = {item.term_pk: item for item in routed}
        semantic_report = router.last_report.get("semantic_router", {})
        semantic_cache_used = bool(
            semantic_report.get("used") and semantic_report.get("cache_hit")
        )
        semantic_cache_path = (
            Path(str(semantic_report["cache_path"]))
            if semantic_cache_used and semantic_report.get("cache_path")
            else None
        )
        admission_policy = (
            "SEMANTIC_CACHE_HIGH_MEDIUM"
            if semantic_cache_used
            else "DETERMINISTIC_ROUTED_AND_PRIMARY"
        )

        build = self.repository.get_latest_course_lexicon_build(course_pk)
        if build is None:
            raise RuntimeError("No course lexicon exists. Run build-lexicon first.")
        terms = self.repository.list_course_lexicon_terms(course_pk=course_pk, build_pk=build.build_pk)
        primary_versions = {
            binding.version_pk
            for binding in self.repository.list_lecture_resource_bindings(lecture_pk)
            if binding.role == "PRIMARY"
        }
        gate = STTTermQualityGate(
            reviewed_terms=cfg.stt_reviewed_terms,
            reviewed_acronyms=cfg.stt_reviewed_acronyms,
            blocked_terms=cfg.stt_blocked_terms,
        )

        prepared: list[tuple[CourseLexiconTerm, tuple[CourseLexiconEvidence, ...], tuple, tuple]] = []
        alias_targets: dict[str, set[str]] = {}
        for term_row in terms:
            evidence = tuple(self.repository.list_course_lexicon_evidence(term_row.term_pk))
            alias_rows = tuple(self.repository.list_course_lexicon_aliases(term_row.term_pk))
            source_texts = tuple(
                ev.matched_text for ev in evidence if ev.source_type == "RESOURCE_BLOCK"
            )
            alias_decisions = tuple(
                gate.validate_alias(term_row.canonical_term, alias.alias, source_texts)
                for alias in alias_rows
            )
            for decision in alias_decisions:
                if decision.eligible:
                    alias_targets.setdefault(normalize_term(decision.alias), set()).add(
                        normalize_term(term_row.canonical_term)
                    )
            prepared.append((term_row, evidence, alias_rows, alias_decisions))

        surfaces: dict[str, _SurfaceCandidate] = {}
        protected: set[str] = set()
        # All canonical lexicon surfaces explicitly supported by the currently
        # bound PRIMARY versions are useful as *raw-reading protection*, even
        # when Stage 6 quality policy correctly excludes them from STT keyword
        # emission.  Example: the lab notebook contains "depression" in the
        # PHQ-9 example; it should protect that raw word without turning it into
        # an STT keyword.
        primary_attested: set[str] = set()
        source_priority = {"LECTURE_LEXICON": 1, "PRIMARY_RESOURCE": 2, "VALIDATED_ALIAS": 3}

        def add_surface(item: _SurfaceCandidate) -> None:
            key = item.normalized
            if not key:
                return
            existing = surfaces.get(key)
            if existing is None or source_priority[item.source] > source_priority[existing.source]:
                surfaces[key] = item

        for term_row, evidence, alias_rows, alias_decisions in prepared:
            all_primary_evidence = tuple(
                ev for ev in evidence
                if ev.source_type == "RESOURCE_BLOCK"
                and ev.version_pk in primary_versions
                and ev.resource_pk and ev.block_pk
            )
            if all_primary_evidence:
                normalized_primary = normalize_term(term_row.canonical_term)
                if normalized_primary:
                    primary_attested.add(normalized_primary)

            valid_alias_names = {
                normalize_term(decision.alias): decision.alias
                for decision in alias_decisions
                if decision.eligible and len(alias_targets.get(normalize_term(decision.alias), ())) == 1
            }
            valid_alias_rows = tuple(
                alias for alias in alias_rows if normalize_term(alias.alias) in valid_alias_names
            )
            eligibility = gate.evaluate(
                term_row,
                aliases=alias_rows,
                evidence=evidence,
                validated_aliases=tuple(alias.alias for alias in valid_alias_rows),
            )
            if not eligibility.eligible:
                continue

            protected.add(normalize_term(term_row.canonical_term))
            protected.update(normalize_term(alias.alias) for alias in valid_alias_rows)

            primary_evidence = all_primary_evidence
            routed_item = routed_by_term.get(term_row.term_pk)
            lecture_selected = routed_item is not None
            semantic_relevance = (
                routed_item.semantic_relevance if routed_item is not None else None
            )
            if semantic_cache_used:
                admitted = (
                    lecture_selected
                    and semantic_relevance in {"HIGH", "MEDIUM"}
                )
            else:
                # Without an exact Stage 6 semantic cache hit, require both the
                # deterministic lecture route and exact PRIMARY-version support.
                admitted = lecture_selected and bool(primary_evidence)
            if not admitted:
                continue

            canonical_source = "PRIMARY_RESOURCE" if primary_evidence else "LECTURE_LEXICON"
            add_surface(_SurfaceCandidate(
                surface=term_row.canonical_term,
                canonical=term_row.canonical_term,
                term_pk=term_row.term_pk,
                alias_pk=None,
                source=canonical_source,
                term_type=term_row.term_type,
                lecture_selected=lecture_selected,
                semantic_relevance=semantic_relevance,
                primary_evidence=primary_evidence,
            ))
            for alias in valid_alias_rows:
                add_surface(_SurfaceCandidate(
                    surface=alias.alias,
                    canonical=term_row.canonical_term,
                    term_pk=term_row.term_pk,
                    alias_pk=alias.alias_pk,
                    source="VALIDATED_ALIAS",
                    term_type=term_row.term_type,
                    lecture_selected=lecture_selected,
                    semantic_relevance=semantic_relevance,
                    primary_evidence=primary_evidence,
                ))

        ordered = tuple(sorted(
            surfaces.values(),
            key=lambda item: (
                -source_priority[item.source],
                -len(item.normalized),
                item.normalized,
                item.term_pk,
            ),
        ))
        return (
            ordered,
            frozenset(value for value in protected if value),
            frozenset(value for value in primary_attested if value),
            admission_policy,
            semantic_cache_path,
        )

    def _code_identifier_universe(
        self,
        *,
        lecture_pk: str,
    ) -> tuple[_SurfaceCandidate, ...]:
        if not self.config.code_identifier_enabled:
            return ()
        verified = extract_verified_code_identifiers(
            self.repository, lecture_pk=lecture_pk
        )
        return tuple(
            _SurfaceCandidate(
                surface=item.surface,
                canonical=item.surface,
                term_pk=None,
                alias_pk=None,
                source="PRIMARY_RESOURCE",
                term_type="CODE_IDENTIFIER",
                lecture_selected=True,
                semantic_relevance=None,
                primary_evidence=tuple(item.evidence),
                identifier_kind=item.identifier_kind,
                code_context_terms=item.context_terms,
            )
            for item in verified
        )

    @staticmethod
    def _candidate_universe_hash(
        candidates: tuple[_SurfaceCandidate, ...],
        protected_surfaces: frozenset[str],
        primary_attested_surfaces: frozenset[str],
        code_candidates: tuple[_SurfaceCandidate, ...] = (),
    ) -> str:
        payload = {
            "candidates": [
                {
                    "surface": item.surface,
                    "canonical": item.canonical,
                    "term_pk": item.term_pk,
                    "alias_pk": item.alias_pk,
                    "source": item.source,
                    "lecture_selected": item.lecture_selected,
                    "semantic_relevance": item.semantic_relevance,
                    "primary_versions": sorted({ev.version_pk for ev in item.primary_evidence if ev.version_pk}),
                }
                for item in candidates
            ],
            "protected_surfaces": sorted(protected_surfaces),
            "primary_attested_surfaces": sorted(primary_attested_surfaces),
            "code_candidates": [
                {
                    "surface": item.surface,
                    "identifier_kind": item.identifier_kind,
                    "primary_versions": sorted({
                        ev.version_pk for ev in item.primary_evidence if ev.version_pk
                    }),
                    "primary_blocks": sorted({
                        ev.block_pk for ev in item.primary_evidence if ev.block_pk
                    }),
                }
                for item in code_candidates
            ],
        }
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _tokens(text: str) -> tuple[_Token, ...]:
        return tuple(_Token(match.group(0), match.start(), match.end()) for match in _TOKEN_RE.finditer(text))

    def _context_segments(
        self,
        segments: tuple[TranscriptSegment, ...],
        segment_index: int,
        start_char: int,
        end_char: int,
        candidate: _SurfaceCandidate,
    ) -> tuple[TranscriptSegment, ...]:
        radius = self.config.context_window_segments
        found: list[TranscriptSegment] = []
        first = max(0, segment_index - radius)
        last = min(len(segments), segment_index + radius + 1)
        for idx in range(first, last):
            segment = segments[idx]
            text = segment.text
            if idx == segment_index:
                text = text[:start_char] + " " + text[end_char:]
            if _phrase_present(text, candidate.surface) or _phrase_present(text, candidate.canonical):
                found.append(segment)
        return tuple(found[:2])

    def _nearby_unclear_markers(
        self,
        *,
        segment: TranscriptSegment,
        raw_start_char: int,
        raw_end_char: int,
        markers: tuple[Marker, ...],
    ) -> tuple[Marker, ...]:
        if not markers or segment.end_sec <= segment.start_sec or not segment.text:
            return ()
        midpoint_char = (raw_start_char + raw_end_char) / 2.0
        midpoint_ratio = min(1.0, max(0.0, midpoint_char / max(1, len(segment.text))))
        estimated_mid_sec = segment.start_sec + midpoint_ratio * (segment.end_sec - segment.start_sec)
        window = self.config.unclear_window_sec
        return tuple(
            marker for marker in markers
            if abs(marker.timestamp_sec - estimated_mid_sec) <= window
        )

    def _lexical_similarity(
        self,
        raw_text: str,
        candidate: _SurfaceCandidate,
        *,
        raw_token_count: int,
    ) -> float | None:
        raw_norm = normalize_term(raw_text)
        candidate_norm = candidate.normalized
        if not raw_norm or not candidate_norm or raw_norm == candidate_norm:
            return None
        if _morphology_like_variant(raw_text, candidate.surface):
            return None
        if _simple_single_word_plural(raw_text, candidate.surface):
            return None

        raw_words = raw_norm.split()
        candidate_words = candidate_norm.split()
        if len(raw_words) > len(candidate_words):
            width = len(candidate_words)
            if any(raw_words[i:i + width] == candidate_words for i in range(len(raw_words) - width + 1)):
                # Do not "correct" a larger phrase by deleting surrounding words
                # when it already contains an exact verified technical term.
                return None

        raw_compact = _compact(raw_text)
        candidate_compact = _compact(candidate.surface)
        if not raw_compact or not candidate_compact:
            return None

        if candidate.acronym:
            raw_surface = str(raw_text).strip()
            if raw_token_count != 1 or len(candidate_compact) < 3:
                return None
            # Ordinary words such as Yes/use/test/add are never acronym edits.
            if not is_acronym_shape(raw_surface):
                return None
            # A known technical acronym (e.g. MAE) is protected from being
            # rewritten to a neighboring acronym solely by edit distance.
            if is_known_domain_acronym(raw_surface):
                return None
            if not raw_compact.isalnum() or abs(len(raw_compact) - len(candidate_compact)) > 1:
                return None
            distance = _levenshtein(raw_compact, candidate_compact)
            if distance == 0 or distance > self.config.acronym_max_edit_distance:
                return None
            return 0.90 if len(raw_compact) == len(candidate_compact) else 0.84

        ratio = SequenceMatcher(None, raw_compact, candidate_compact).ratio()
        threshold = (
            self.config.single_token_similarity_threshold
            if raw_token_count == 1 and candidate.token_count == 1
            else self.config.similarity_threshold
        )
        # Precision-first guard: a legitimate single-word concept such as
        # "correlation" should not be rewritten to "autocorrelation" merely
        # because it is a long substring of another technical term.
        if raw_token_count == 1 and candidate.token_count == 1:
            if (
                (raw_compact in candidate_compact or candidate_compact in raw_compact)
                and abs(len(raw_compact) - len(candidate_compact)) >= 3
                and ratio < 0.92
            ):
                return None
        if ratio < threshold:
            return None
        return ratio

    def _match_candidate(
        self,
        *,
        raw_text: str,
        raw_token_count: int,
        segment: TranscriptSegment,
        segment_index: int,
        segments: tuple[TranscriptSegment, ...],
        start_char: int,
        end_char: int,
        candidate: _SurfaceCandidate,
        unclear_markers: tuple[Marker, ...],
    ) -> _CandidateMatch | None:
        lexical = self._lexical_similarity(
            raw_text, candidate, raw_token_count=raw_token_count
        )
        if lexical is None:
            return None
        context_segments = self._context_segments(
            segments, segment_index, start_char, end_char, candidate
        )
        context_score = 1.0 if context_segments else 0.0
        score = lexical
        if candidate.primary_evidence:
            score += self.config.primary_bonus
        if candidate.lecture_selected:
            score += self.config.lecture_lexicon_bonus
        if candidate.source == "VALIDATED_ALIAS":
            score += self.config.validated_alias_bonus
        if context_segments:
            score += self.config.context_bonus
        if unclear_markers:
            score += self.config.unclear_bonus
        final = min(1.0, score)
        if final < self.config.min_detection_score:
            return None
        return _CandidateMatch(
            surface=candidate,
            lexical_score=round(lexical, 6),
            context_score=context_score,
            final_score=round(final, 6),
            context_segments=context_segments,
            unclear_markers=unclear_markers,
        )

    def _span_matches(
        self,
        *,
        segment: TranscriptSegment,
        segment_index: int,
        segments: tuple[TranscriptSegment, ...],
        candidates: tuple[_SurfaceCandidate, ...],
        protected_surfaces: frozenset[str],
        primary_attested_surfaces: frozenset[str],
        unclear_markers: tuple[Marker, ...],
    ) -> list[tuple[int, int, str, tuple[_CandidateMatch, ...]]]:
        tokens = self._tokens(segment.text)
        if not tokens:
            return []
        max_candidate_tokens = min(
            self.config.max_span_tokens,
            max((candidate.token_count for candidate in candidates), default=1) + 1,
        )
        grouped: list[tuple[int, int, str, tuple[_CandidateMatch, ...]]] = []
        for start_idx in range(len(tokens)):
            max_end = min(len(tokens), start_idx + max_candidate_tokens)
            for end_idx in range(start_idx + 1, max_end + 1):
                span_tokens = tokens[start_idx:end_idx]
                raw_start = span_tokens[0].start
                raw_end = span_tokens[-1].end
                raw = segment.text[raw_start:raw_end]
                raw_norm = normalize_term(raw)
                if not raw_norm or raw_norm in protected_surfaces:
                    continue
                if len(_compact(raw)) < 3:
                    continue
                if _boundary_extension_completes_protected_surface(
                    text=segment.text,
                    tokens=tokens,
                    start_idx=start_idx,
                    end_idx=end_idx,
                    raw_text=raw,
                    protected_surfaces=protected_surfaces,
                ):
                    continue
                nearby = self._nearby_unclear_markers(
                    segment=segment,
                    raw_start_char=raw_start,
                    raw_end_char=raw_end,
                    markers=unclear_markers,
                )
                matches: list[_CandidateMatch] = []
                raw_token_count = len(span_tokens)
                for candidate in candidates:
                    if abs(candidate.token_count - raw_token_count) > 1:
                        continue
                    if (
                        not candidate.acronym
                        and not _structural_fuzzy_allowed(
                            raw,
                            candidate.surface,
                            protected_surfaces,
                            primary_attested_surfaces,
                        )
                    ):
                        continue
                    match = self._match_candidate(
                        raw_text=raw,
                        raw_token_count=raw_token_count,
                        segment=segment,
                        segment_index=segment_index,
                        segments=segments,
                        start_char=raw_start,
                        end_char=raw_end,
                        candidate=candidate,
                        unclear_markers=nearby,
                    )
                    if match is not None:
                        matches.append(match)
                if not matches:
                    continue
                source_priority = {"LECTURE_LEXICON": 1, "PRIMARY_RESOURCE": 2, "VALIDATED_ALIAS": 3}
                matches.sort(key=lambda item: (
                    -item.final_score,
                    -item.lexical_score,
                    -source_priority[item.surface.source],
                    item.surface.normalized,
                ))
                grouped.append((
                    raw_start,
                    raw_end,
                    raw,
                    tuple(matches[: self.config.max_candidates_per_ambiguity]),
                ))
        return grouped

    def _code_identifier_spans(
        self,
        *,
        segment: TranscriptSegment,
        segment_index: int,
        segments: tuple[TranscriptSegment, ...],
        candidates: tuple[_SurfaceCandidate, ...],
        protected_surfaces: frozenset[str],
        primary_attested_surfaces: frozenset[str],
        unclear_markers: tuple[Marker, ...],
    ) -> list[tuple[int, int, str, tuple[_CandidateMatch, ...]]]:
        if not self.config.code_identifier_enabled or not candidates:
            return []
        exact_code_surfaces = {item.surface.casefold() for item in candidates}
        tokens = self._tokens(segment.text)
        grouped: list[tuple[int, int, str, tuple[_CandidateMatch, ...]]] = []
        radius = self.config.context_window_segments
        lo = max(0, segment_index - radius)
        hi = min(len(segments), segment_index + radius + 1)
        context_window = tuple(segments[lo:hi])

        for token in tokens:
            raw = token.text
            if not is_strict_code_identifier(raw):
                continue
            raw_norm = normalize_term(raw)
            if (
                raw.casefold() in exact_code_surfaces
                or raw_norm in protected_surfaces
                or raw_norm in primary_attested_surfaces
            ):
                # Exact PRIMARY code identifiers and independently grounded course
                # terms are valid raw readings, not correction targets.
                continue
            nearby = self._nearby_unclear_markers(
                segment=segment,
                raw_start_char=token.start,
                raw_end_char=token.end,
                markers=unclear_markers,
            )
            matches: list[_CandidateMatch] = []
            for candidate in candidates:
                candidate_text = candidate.surface
                if raw.casefold() == candidate_text.casefold():
                    continue
                distance = _levenshtein(raw.casefold(), candidate_text.casefold())
                if distance <= 0 or distance > self.config.code_identifier_max_edit_distance:
                    continue
                max_len = max(len(raw), len(candidate_text))
                if abs(len(raw) - len(candidate_text)) > self.config.code_identifier_max_edit_distance:
                    continue
                same_ends = (
                    raw[:1].casefold() == candidate_text[:1].casefold()
                    and raw[-1:].casefold() == candidate_text[-1:].casefold()
                )
                # Two-edit code corrections are admitted only when both boundary
                # letters agree. This is the conservative AAPL <- ADL pattern;
                # arbitrary two-edit acronym rewrites are rejected.
                if distance >= 2 and not same_ends:
                    continue
                lexical = max(0.0, 1.0 - (distance / max_len))
                context_score, overlap = code_context_overlap(
                    candidate,
                    (item.text for item in context_window),
                    raw_text=raw,
                )
                if context_score < self.config.code_identifier_min_context_score:
                    continue
                exact_evidence_count = sum(
                    bool(getattr(item, "exact_surface", False))
                    for item in candidate.primary_evidence
                )
                if exact_evidence_count < 1:
                    continue
                structure_score = 1.0 if same_ends else 0.5
                evidence_score = min(1.0, exact_evidence_count / 2.0)
                final = min(1.0, (
                    0.525
                    + 0.20 * lexical
                    + 0.25 * context_score
                    + 0.05 * structure_score
                    + 0.025 * evidence_score
                ))
                if final < self.config.code_identifier_min_detection_score:
                    continue
                overlap_set = set(overlap)
                supported_context = tuple(
                    item for item in context_window
                    if overlap_set & {word.casefold() for word in _TOKEN_RE.findall(item.text)}
                )
                if not supported_context:
                    supported_context = (segment,)
                matches.append(_CandidateMatch(
                    surface=candidate,
                    lexical_score=round(lexical, 6),
                    context_score=round(context_score, 6),
                    final_score=round(final, 6),
                    context_segments=supported_context,
                    unclear_markers=nearby,
                ))
            if not matches:
                continue
            matches.sort(key=lambda item: (
                -item.final_score,
                -item.context_score,
                -item.lexical_score,
                item.surface.normalized,
            ))
            grouped.append((
                token.start,
                token.end,
                raw,
                tuple(matches[: self.config.max_candidates_per_ambiguity]),
            ))
        return grouped

    @staticmethod
    def _select_non_overlapping(
        spans: list[tuple[int, int, str, tuple[_CandidateMatch, ...]]]
    ) -> list[tuple[int, int, str, tuple[_CandidateMatch, ...]]]:
        ordered = sorted(
            spans,
            key=lambda item: (
                -item[3][0].final_score,
                -item[3][0].lexical_score,
                item[1] - item[0],
                item[0],
                item[1],
            ),
        )
        selected: list[tuple[int, int, str, tuple[_CandidateMatch, ...]]] = []
        occupied: list[tuple[int, int]] = []
        for item in ordered:
            start, end = item[0], item[1]
            if any(start < other_end and other_start < end for other_start, other_end in occupied):
                continue
            selected.append(item)
            occupied.append((start, end))
        return sorted(selected, key=lambda item: (item[0], item[1]))

    def _ensure_evidence(
        self,
        *,
        candidate: AmbiguityCandidate,
        evidence_type: str,
        excerpt: str,
        strength: float,
        resource_pk: str | None = None,
        version_pk: str | None = None,
        block_pk: str | None = None,
        transcript_segment_pk: str | None = None,
        marker_pk: str | None = None,
    ) -> None:
        existing = self.repository.list_ambiguity_evidence(candidate.candidate_pk)
        signature = (
            evidence_type,
            resource_pk,
            version_pk,
            block_pk,
            transcript_segment_pk,
            marker_pk,
            str(excerpt),
            round(float(strength), 6),
        )
        for item in existing:
            current = (
                item.evidence_type,
                item.resource_pk,
                item.version_pk,
                item.block_pk,
                item.transcript_segment_pk,
                item.marker_pk,
                item.excerpt,
                round(float(item.strength), 6),
            )
            if current == signature:
                return
        self.repository.create_ambiguity_evidence(
            candidate_pk=candidate.candidate_pk,
            evidence_type=evidence_type,
            excerpt=excerpt,
            strength=strength,
            resource_pk=resource_pk,
            version_pk=version_pk,
            block_pk=block_pk,
            transcript_segment_pk=transcript_segment_pk,
            marker_pk=marker_pk,
        )

    def _persist_candidate_evidence(
        self,
        *,
        candidate_row: AmbiguityCandidate,
        match: _CandidateMatch,
    ) -> tuple[str, ...]:
        candidate = match.surface
        if candidate.term_type != "CODE_IDENTIFIER":
            self._ensure_evidence(
                candidate=candidate_row,
                evidence_type="COURSE_LEXICON",
                excerpt=f"Stage 6 canonical term: {candidate.canonical}",
                strength=0.7,
            )
        if candidate.source == "VALIDATED_ALIAS":
            self._ensure_evidence(
                candidate=candidate_row,
                evidence_type="VALIDATED_ALIAS",
                excerpt=f"Validated alias: {candidate.surface} -> {candidate.canonical}",
                strength=0.9,
            )
        for evidence in candidate.primary_evidence[:3]:
            excerpt = (
                getattr(evidence, "excerpt", None)
                or evidence.matched_text
                or candidate.canonical
            )
            self._ensure_evidence(
                candidate=candidate_row,
                evidence_type="PRIMARY_RESOURCE",
                excerpt=_clip_excerpt(excerpt, candidate.surface),
                strength=min(1.0, max(0.0, float(evidence.weight) / 4.0)),
                resource_pk=evidence.resource_pk,
                version_pk=evidence.version_pk,
                block_pk=evidence.block_pk,
            )
        for segment in match.context_segments:
            self._ensure_evidence(
                candidate=candidate_row,
                evidence_type="TRANSCRIPT_CONTEXT",
                excerpt=_clip_excerpt(segment.text, candidate.surface),
                strength=0.8,
                transcript_segment_pk=segment.segment_pk,
            )
        for marker in match.unclear_markers[:2]:
            self._ensure_evidence(
                candidate=candidate_row,
                evidence_type="UNCLEAR_MARKER",
                excerpt=f"UNCLEAR marker at {marker.timestamp_sec:.3f}s near the estimated transcript span",
                strength=0.5,
                marker_pk=marker.marker_pk,
            )
        return tuple(sorted({
            item.evidence_type
            for item in self.repository.list_ambiguity_evidence(candidate_row.candidate_pk)
        }))

    def detect(self, *, lecture_id: str) -> AmbiguityDetectionReport:
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise KeyError(f"Lecture not found: {lecture_id}")
        course = self.repository.get_course_by_pk(lecture.course_pk)
        if course is None:
            raise KeyError(f"Course not found for lecture: {lecture_id}")
        cfg = self._course_config(course.course_code, course.term)
        raw_segments = tuple(self.repository.list_transcript_segments(
            lecture_pk=lecture.lecture_pk,
            transcript_level="RAW",
        ))
        if not raw_segments:
            raise RuntimeError("Stage 7.2 requires an immutable RAW transcript")

        (
            candidates,
            protected,
            primary_attested,
            admission_policy,
            semantic_cache_path,
        ) = self._candidate_universe(
            lecture_id=lecture_id,
            course_pk=course.course_pk,
            course_code=course.course_code,
            term=course.term,
            lecture_pk=lecture.lecture_pk,
            cfg=cfg,
        )
        code_candidates = self._code_identifier_universe(lecture_pk=lecture.lecture_pk)
        candidate_universe_hash = self._candidate_universe_hash(
            candidates, protected, primary_attested, code_candidates
        )
        if code_candidates:
            admission_policy = admission_policy + "+PRIMARY_NOTEBOOK_CODE"
        run_generator_version = f"{self.config.generator_version}:{candidate_universe_hash[:12]}"
        unclear_markers = tuple(
            marker for marker in self.repository.list_markers(lecture.lecture_pk)
            if marker.marker_type == "UNCLEAR"
        )

        detected: list[DetectedAmbiguity] = []
        for segment_index, segment in enumerate(raw_segments):
            spans = self._span_matches(
                segment=segment,
                segment_index=segment_index,
                segments=raw_segments,
                candidates=candidates,
                protected_surfaces=protected,
                primary_attested_surfaces=primary_attested,
                unclear_markers=unclear_markers,
            )
            spans.extend(self._code_identifier_spans(
                segment=segment,
                segment_index=segment_index,
                segments=raw_segments,
                candidates=code_candidates,
                protected_surfaces=protected,
                primary_attested_surfaces=primary_attested,
                unclear_markers=unclear_markers,
            ))
            for raw_start, raw_end, raw, matches in self._select_non_overlapping(spans):
                top = matches[0]
                is_code_identifier = top.surface.term_type == "CODE_IDENTIFIER"
                ambiguity_family = "CODE_IDENTIFIER" if is_code_identifier else (
                    "ACRONYM" if top.surface.acronym else "TECHNICAL_TERM"
                )
                # Storage remains schema-v8 compatible: CODE_IDENTIFIER uses the
                # existing ACRONYM storage class and is distinguished by the
                # detection_method/family in Stage 7.7 reports and resolver input.
                ambiguity_type = "ACRONYM" if (is_code_identifier or top.surface.acronym) else "TECHNICAL_TERM"
                detection_method = (
                    "DETERMINISTIC_PRIMARY_CODE_IDENTIFIER_EDIT"
                    if is_code_identifier
                    else "DETERMINISTIC_ACRONYM_EDIT"
                    if ambiguity_type == "ACRONYM"
                    else "DETERMINISTIC_FUZZY_TECHNICAL_TERM"
                )
                ambiguity = self.repository.create_transcript_ambiguity(
                    lecture_pk=lecture.lecture_pk,
                    segment_pk=segment.segment_pk,
                    raw_start_char=raw_start,
                    raw_end_char=raw_end,
                    raw_text=raw,
                    ambiguity_type=ambiguity_type,
                    detection_method=detection_method,
                    detector_version=self.config.detector_version,
                    detection_score=top.final_score,
                )

                candidate_results: list[DetectedCandidate] = []
                for rank, match in enumerate(matches, start=1):
                    surface = match.surface
                    if surface.term_type == "CODE_IDENTIFIER":
                        next_score = matches[1].final_score if len(matches) > 1 else 0.0
                        margin = match.final_score - next_score
                        exact_code_evidence = any(
                            bool(getattr(item, "exact_surface", False))
                            for item in surface.primary_evidence
                        )
                        auto_eligible = bool(
                            rank == 1
                            and exact_code_evidence
                            and match.context_score >= self.config.code_identifier_min_context_score
                            and match.final_score >= self.config.code_identifier_min_detection_score
                            and margin >= self.config.code_identifier_auto_candidate_margin
                        )
                    else:
                        auto_eligible = bool(
                            semantic_cache_path is not None
                            and surface.semantic_relevance in {"HIGH", "MEDIUM"}
                            and match.lexical_score >= 0.84
                        )
                    candidate_row = self.repository.create_ambiguity_candidate(
                        ambiguity_pk=ambiguity.ambiguity_pk,
                        candidate_text=surface.surface,
                        candidate_source=surface.source,
                        generator_version=run_generator_version,
                        rank=rank,
                        term_pk=surface.term_pk,
                        alias_pk=surface.alias_pk,
                        lexical_score=match.lexical_score,
                        context_score=match.context_score,
                        semantic_score=(
                            1.0 if surface.semantic_relevance == "HIGH"
                            else 0.75 if surface.semantic_relevance == "MEDIUM"
                            else None
                        ),
                        final_score=match.final_score,
                        eligible_for_auto_resolution=auto_eligible,
                    )
                    evidence_types = self._persist_candidate_evidence(
                        candidate_row=candidate_row,
                        match=match,
                    )
                    candidate_results.append(DetectedCandidate(
                        candidate_pk=candidate_row.candidate_pk,
                        candidate_text=candidate_row.candidate_text,
                        candidate_source=candidate_row.candidate_source,
                        term_pk=candidate_row.term_pk,
                        alias_pk=candidate_row.alias_pk,
                        rank=candidate_row.rank,
                        lexical_score=float(candidate_row.lexical_score or 0.0),
                        context_score=float(candidate_row.context_score or 0.0),
                        final_score=float(candidate_row.final_score or 0.0),
                        eligible_for_auto_resolution=bool(candidate_row.eligible_for_auto_resolution),
                        evidence_types=evidence_types,
                    ))
                detected.append(DetectedAmbiguity(
                    ambiguity_pk=ambiguity.ambiguity_pk,
                    segment_pk=segment.segment_pk,
                    segment_id=segment.segment_id,
                    raw_start_char=raw_start,
                    raw_end_char=raw_end,
                    raw_text=raw,
                    ambiguity_type=ambiguity.ambiguity_type,
                    ambiguity_family=ambiguity_family,
                    detection_method=ambiguity.detection_method,
                    detection_score=float(ambiguity.detection_score or 0.0),
                    candidates=tuple(candidate_results),
                ))

        return AmbiguityDetectionReport(
            lecture_id=lecture_id,
            detector_version=self.config.detector_version,
            generator_version=run_generator_version,
            raw_segment_count=len(raw_segments),
            candidate_surface_count=len(candidates) + len(code_candidates),
            candidate_universe_hash=candidate_universe_hash,
            protected_surface_count=len(protected),
            primary_attested_surface_count=len(primary_attested),
            code_identifier_candidate_count=len(code_candidates),
            code_identifier_detection_count=sum(
                item.ambiguity_family == "CODE_IDENTIFIER" for item in detected
            ),
            unclear_marker_count=len(unclear_markers),
            admission_policy=admission_policy,
            semantic_cache_used=semantic_cache_path is not None,
            semantic_cache_path=(str(semantic_cache_path) if semantic_cache_path is not None else None),
            detected_ambiguity_count=len(detected),
            ambiguities=tuple(detected),
        )
