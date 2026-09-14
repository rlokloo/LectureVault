from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
import math
import re
import unicodedata
from typing import Iterable

from .models import LexiconEvidenceData, LexiconSource, LexiconTermData
from .acronyms import definition_candidates

EXTRACTOR_IMPLEMENTATION_VERSION = "stage611-v3"


_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[-_][A-Za-z0-9]+)*|[가-힣]{2,}")
_ACRONYM_RE = re.compile(r"\b[A-Z][A-Z0-9]{1,9}\b")
_CODE_RE = re.compile(r"\b(?:[A-Za-z]+_[A-Za-z0-9_]+|[a-z]+[A-Z][A-Za-z0-9]*)\b")
_PRESENTATION_PREFIX_RE = re.compile(r"(?i)^(?:example|examples)\s*[-–—:]\s*(?=\S)")

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have",
    "in", "into", "is", "it", "its", "of", "on", "or", "that", "the", "their", "this",
    "to", "was", "we", "with", "you", "your", "using", "use", "used", "can", "may",
    "will", "which", "when", "where", "what", "why", "how", "these", "those", "than",
    "then", "also", "not", "all", "one", "two", "three", "example", "examples", "figure",
    "table", "slide", "lecture", "chapter", "introduction", "summary", "note", "notes",
    "assignment", "assignments", "component", "components", "participant", "participants",
    "participation", "presentation", "presentations", "understanding", "understand", "historical",
}

_ACRONYM_STOP = {
    "THE", "AND", "FOR", "WITH", "FROM", "THIS", "THAT", "TABLE", "FIGURE", "NOTE",
    "DATA", "TIME", "PART", "WEEK", "LAB", "HOMEWORK", "NO", "FINAL", "TEAM", "SERIES",
}

# Generic statistical / ML / time-series anchors.  They are used only as cheap
# noun-phrase filters; the actual term must still occur in the course corpus.
_TECH_SINGLE = {
    "stationarity", "stationary", "nonstationary", "autocorrelation", "autocovariance",
    "correlation", "covariance", "variance", "residual", "residuals", "trend", "seasonality",
    "forecast", "forecasting", "differencing", "lag", "lags", "likelihood", "estimator",
    "estimation", "regression", "heteroscedasticity", "heteroskedasticity", "homoscedasticity",
    "smoothing", "decomposition", "innovation", "innovations", "outlier", "outliers",
    "ergodicity", "ergodic", "bootstrap", "spectral", "frequency", "periodicity",
    "정상성", "시계열", "자기상관", "자기공분산", "회귀", "잔차", "추세", "계절성",
    "예측", "차분", "시차", "분산", "공분산", "상관", "백색잡음",
}

_TECH_SUFFIX = {
    "analysis", "model", "models", "process", "processes", "function", "functions", "test",
    "tests", "regression", "series", "correlation", "covariance", "stationarity", "variance",
    "mean", "residual", "residuals", "trend", "seasonality", "forecast", "forecasting",
    "decomposition", "estimator", "estimation", "likelihood", "noise", "root", "roots",
    "operator", "filter", "smoothing", "distribution", "interval", "intervals", "coefficient",
    "coefficients", "parameter", "parameters", "statistic", "statistics", "criterion",
    "error", "errors", "matrix", "matrices", "vector", "vectors", "equation", "equations",
    "average", "averages", "squares", "walk", "window", "windows",
    "method", "methods", "algorithm", "algorithms", "transform", "transformation",
    "검정", "모형", "함수", "회귀", "과정", "분해", "분포", "오차", "추정", "추정량",
}

_RESOURCE_WEIGHTS = {
    "LECTURE_SLIDE": 3.0,
    "LECTURE_ATTACHMENT": 2.8,
    "SYLLABUS": 2.4,
    "LAB_PRACTICE": 2.1,
    "ASSIGNMENT": 1.7,
    "REFERENCE": 1.2,
    "REFERENCE_LINK": 0.8,
}


@dataclass
class _MutableCandidate:
    variants: Counter[str] = field(default_factory=Counter)
    occurrence_count: int = 0
    resource_pks: set[str] = field(default_factory=set)
    visual_support: set[str] = field(default_factory=set)
    evidence: list[LexiconEvidenceData] = field(default_factory=list)
    aliases: set[str] = field(default_factory=set)
    explicit_acronym_pair: bool = False
    code_identifier: bool = False
    reviewed_term: bool = False
    weighted_occurrence: float = 0.0
    source_counts: dict[str, int] = field(default_factory=dict)
    source_weights: dict[str, float] = field(default_factory=dict)
    evidence_keys: set[str] = field(default_factory=set)


def normalize_term(text: str) -> str:
    value = unicodedata.normalize("NFKC", str(text)).strip().lower()
    value = re.sub(r"[_\-]+", " ", value)
    value = re.sub(r"[^0-9a-z가-힣 ]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def compact_key(text: str) -> str:
    return normalize_term(text)  # Spaces are semantic boundaries, not an alias rule.


def _clean_phrase(text: str, *, max_words: int = 6) -> str:
    text = re.sub(r"\s+", " ", text.strip(" \t\n\r:;,.–—-"))
    # Slide-title presentation labels are provenance, not part of the acoustic term.
    # Only strip an attached explicit label (e.g. ``Example-Trigonometric Models``);
    # ordinary uses of the word "example" remain governed by token boundaries.
    text = _PRESENTATION_PREFIX_RE.sub("", text).strip()
    words = text.split()
    while words and normalize_term(words[0]) in _STOPWORDS:
        words.pop(0)
    if len(words) > max_words:
        words = words[-max_words:]
        while words and normalize_term(words[0]) in _STOPWORDS:
            words.pop(0)
    while words and normalize_term(words[-1]) in _STOPWORDS:
        words.pop()
    return " ".join(words).strip()


def _term_type(term: str, *, code_identifier: bool = False) -> str:
    if code_identifier:
        return "CODE_IDENTIFIER"
    if re.fullmatch(r"[A-Z][A-Z0-9]{1,9}", term):
        return "ACRONYM"
    if " " in term or "-" in term:
        return "PHRASE"
    if re.search(r"[가-힣]", term):
        return "KOREAN_TERM"
    return "TERM"


def _valid_phrase(words: list[str]) -> bool:
    if not words:
        return False
    normalized = [normalize_term(w) for w in words]
    if any(not item for item in normalized):
        return False
    if normalized[0] in _STOPWORDS or normalized[-1] in _STOPWORDS:
        return False
    if len(words) == 1:
        token = normalized[0]
        if token in _TECH_SINGLE:
            return True
        if len(token) >= 10 and token.isalpha():
            return True
        return False
    # Avoid sentence fragments such as "important for stationarity" or
    # "analysis Partial Autocorrelation Function".  Stage 6 deliberately
    # favors precision over extracting every possible noun phrase.
    if any(token in _STOPWORDS for token in normalized[1:-1]):
        return False
    if normalized[0] in _TECH_SUFFIX:
        return False
    acronym_positions = [idx for idx, raw in enumerate(words) if raw.isupper() and 2 <= len(raw) <= 10]
    if any(0 < idx < len(words) - 1 for idx in acronym_positions):
        return False
    if acronym_positions and acronym_positions[0] == 0:
        allowed_after_acronym = {"model", "models", "test", "tests", "process", "function", "regression", "plot", "filter"}
        if len(words) > 2 or normalized[-1] not in allowed_after_acronym:
            return False
    if normalized[-1] in _TECH_SUFFIX or normalized[-1] in _TECH_SINGLE:
        return True
    return False


def _display_variant(raw: str) -> str:
    raw = re.sub(r"\s+", " ", raw.strip())
    if raw.isupper() or re.search(r"[가-힣]", raw):
        return raw
    # Keep conventional mixed/camel case. Lowercase-only phrases become title-ish
    # only at presentation time; preserving corpus spelling is safer.
    return raw


def _source_weight(source: LexiconSource) -> float:
    if source.source_type == "VISUAL_ANALYSIS":
        return source.weight
    return source.weight * _RESOURCE_WEIGHTS.get(source.resource_type or "", 1.0)


def _source_identity(source: LexiconSource) -> str:
    local = source.block_pk or source.analysis_pk or source.visual_pk or ""
    return "|".join([source.source_type, source.resource_pk or "", source.version_pk or "", local, str(source.locator)])


class TechnicalTermExtractor:
    def __init__(
        self,
        *,
        max_ngram: int = 5,
        min_score: float = 4.0,
        min_occurrences: int = 2,
        max_terms: int = 500,
        reviewed_terms: Iterable[str] = (),
    ):
        self.max_ngram = max(1, int(max_ngram))
        self.min_score = float(min_score)
        self.min_occurrences = max(1, int(min_occurrences))
        self.max_terms = max(1, int(max_terms))
        self.alias_audit: list[dict] = []
        self.reviewed_terms = tuple(reviewed_terms)

    @staticmethod
    def _add(
        candidates: dict[str, _MutableCandidate],
        *,
        raw_term: str,
        source: LexiconSource,
        occurrence_count: int = 1,
        alias: str | None = None,
        explicit_acronym_pair: bool = False,
        code_identifier: bool = False,
        definition_excerpt: str | None = None,
        reviewed_term: bool = False,
    ) -> str | None:
        cleaned = (re.sub(r"\s+", " ", raw_term).strip()
                   if explicit_acronym_pair or reviewed_term else _clean_phrase(raw_term))
        normalized = normalize_term(cleaned)
        if not cleaned or len(normalized) < 2:
            return None
        if normalized in _STOPWORDS:
            return None
        key = compact_key(cleaned)
        if len(key) < 2:
            return None
        item = candidates.setdefault(key, _MutableCandidate())
        count = max(1, int(occurrence_count))
        item.variants[_display_variant(cleaned)] += count
        weight = _source_weight(source)
        source_id = _source_identity(source)
        previous = item.source_counts.get(source_id, 0)
        if count > previous:
            delta = count - previous
            item.occurrence_count += delta
            item.weighted_occurrence += weight * delta
            item.source_counts[source_id] = count
            item.source_weights[source_id] = weight
        if source.resource_pk:
            item.resource_pks.add(source.resource_pk)
        if source.source_type == "VISUAL_ANALYSIS" and source.analysis_pk:
            item.visual_support.add(source.analysis_pk)
        if alias:
            item.aliases.add(alias.strip())
        item.explicit_acronym_pair = item.explicit_acronym_pair or explicit_acronym_pair
        item.code_identifier = item.code_identifier or code_identifier
        item.reviewed_term = item.reviewed_term or reviewed_term
        evidence_key = source_id + (f"|definition={alias}" if definition_excerpt else "")
        if evidence_key not in item.evidence_keys:
            item.evidence_keys.add(evidence_key)
            item.evidence.append(
                LexiconEvidenceData(
                    source_type=source.source_type,
                    matched_text=definition_excerpt or cleaned,
                    weight=weight,
                    resource_pk=source.resource_pk,
                    version_pk=source.version_pk,
                    block_pk=source.block_pk,
                    visual_pk=source.visual_pk,
                    analysis_pk=source.analysis_pk,
                    resource_type=source.resource_type,
                    resource_name=source.resource_name,
                    locator=source.locator,
                )
            )
        return key

    def _extract_text_sources(
        self,
        sources: Iterable[LexiconSource],
    ) -> tuple[dict[str, _MutableCandidate], dict[str, str]]:
        candidates: dict[str, _MutableCandidate] = {}
        acronym_targets: dict[str, set[str]] = defaultdict(set)
        self.alias_audit = []

        for source in sources:
            if source.source_type == "VISUAL_ANALYSIS":
                continue
            text = source.text or ""
            if not text.strip():
                continue

            for reviewed in self.reviewed_terms:
                if not reviewed.strip():
                    continue
                pattern = re.escape(reviewed.strip()).replace(r"\ ", r"\s+")
                matches = list(re.finditer(rf"(?<![0-9a-z가-힣]){pattern}(?![0-9a-z가-힣])",
                                           text, re.IGNORECASE))
                if matches:
                    self._add(candidates, raw_term=matches[0].group(), source=source,
                              occurrence_count=len(matches), reviewed_term=True)

            # Parentheses alone do not establish a valid alias relationship.
            for definition in definition_candidates(text):
                phrase, acronym = definition.long_form, definition.short_form
                audit = {
                    "short_form": acronym, "long_form": phrase,
                    "excerpt": definition.excerpt, "reason": definition.reason,
                    "status": "ACCEPTED" if phrase else "REJECTED",
                    "resource_pk": source.resource_pk, "version_pk": source.version_pk,
                    "block_pk": source.block_pk, "resource_name": source.resource_name,
                    "locator": source.locator,
                }
                self.alias_audit.append(audit)
                if not phrase or acronym in _ACRONYM_STOP:
                    if acronym in _ACRONYM_STOP:
                        audit.update(status="REJECTED", reason="layout_or_stopword_acronym")
                    continue
                key = self._add(
                    candidates, raw_term=phrase, source=source, alias=acronym,
                    explicit_acronym_pair=True, definition_excerpt=definition.excerpt,
                )
                if key:
                    acronym_targets[acronym].add(key)

            for acronym, count in Counter(_ACRONYM_RE.findall(text)).items():
                if acronym in _ACRONYM_STOP:
                    continue
                self._add(
                    candidates,
                    raw_term=acronym,
                    source=source,
                    occurrence_count=count,
                )

            if source.resource_type in {"LAB_PRACTICE", "ASSIGNMENT"}:
                for identifier, count in Counter(_CODE_RE.findall(text)).items():
                    if len(identifier) < 4:
                        continue
                    self._add(
                        candidates,
                        raw_term=identifier,
                        source=source,
                        occurrence_count=count,
                        code_identifier=True,
                    )

            # Never form a noun phrase by deleting punctuation or crossing a
            # sentence, line, slide-shape or table-cell boundary.
            runs = re.split(r"[,.!?;:=/\n\r\v()\[\]{}\t•]+", text)
            for n in range(1, self.max_ngram + 1):
                ngrams: Counter[str] = Counter()
                for run in runs:
                    tokens = [match.group(0) for match in _WORD_RE.finditer(run)]
                    for idx in range(0, len(tokens) - n + 1):
                        words = tokens[idx:idx + n]
                        if _valid_phrase(words):
                            ngrams[" ".join(words)] += 1
                for phrase, count in ngrams.items():
                    self._add(candidates, raw_term=phrase, source=source, occurrence_count=count)

        # An ambiguous acronym is not assigned to whichever definition was
        # encountered last. Keep both long forms and the standalone candidate.
        acronym_to_key: dict[str, str] = {}
        for acronym, targets in acronym_targets.items():
            if len(targets) == 1:
                acronym_to_key[acronym] = next(iter(targets))
            else:
                for key in targets:
                    candidates[key].aliases.discard(acronym)
                    candidates[key].explicit_acronym_pair = bool(candidates[key].aliases)
                for row in self.alias_audit:
                    if row["short_form"] == acronym and row["status"] == "ACCEPTED":
                        row.update(status="WITHHELD", reason="conflicting_long_forms")

        # Merge standalone acronym evidence into its explicit long-form term.
        for acronym, target_key in acronym_to_key.items():
            acronym_key = compact_key(acronym)
            if acronym_key == target_key or acronym_key not in candidates or target_key not in candidates:
                continue
            src = candidates.pop(acronym_key)
            dst = candidates[target_key]
            for source_id, count in src.source_counts.items():
                previous = dst.source_counts.get(source_id, 0)
                if count > previous:
                    delta = count - previous
                    weight = src.source_weights.get(source_id, 1.0)
                    dst.occurrence_count += delta
                    dst.weighted_occurrence += weight * delta
                    dst.source_counts[source_id] = count
                    dst.source_weights[source_id] = weight
            dst.resource_pks.update(src.resource_pks)
            dst.visual_support.update(src.visual_support)
            for evidence in src.evidence:
                source_id = "|".join([evidence.source_type, evidence.resource_pk or "", evidence.version_pk or "", evidence.block_pk or evidence.analysis_pk or evidence.visual_pk or "", str(evidence.locator)])
                if source_id not in dst.evidence_keys:
                    dst.evidence_keys.add(source_id)
                    dst.evidence.append(evidence)
            dst.aliases.add(acronym)
            dst.aliases.update(src.aliases)
        return candidates, acronym_to_key

    @staticmethod
    def _choose_canonical(item: _MutableCandidate) -> str:
        variants = sorted(
            item.variants.items(),
            key=lambda pair: (
                pair[1],
                1 if " " in pair[0] else 0,
                len(pair[0]),
                pair[0].casefold(),
            ),
            reverse=True,
        )
        return variants[0][0]

    @staticmethod
    def _visual_attach(item: _MutableCandidate, canonical: str, sources: Iterable[LexiconSource]) -> None:
        needles = {normalize_term(canonical)}
        needles.update(normalize_term(alias) for alias in item.aliases)
        needles.discard("")
        if not needles:
            return
        for source in sources:
            if source.source_type != "VISUAL_ANALYSIS" or not source.text:
                continue
            haystack = normalize_term(source.text)
            if not any(re.search(rf"(?<![0-9a-z가-힣]){re.escape(needle)}(?![0-9a-z가-힣])", haystack) for needle in needles):
                continue
            weight = _source_weight(source)
            if source.resource_pk:
                item.resource_pks.add(source.resource_pk)
            if source.analysis_pk:
                item.visual_support.add(source.analysis_pk)
            item.weighted_occurrence += weight
            item.evidence.append(
                LexiconEvidenceData(
                    source_type=source.source_type,
                    matched_text=canonical,
                    weight=weight,
                    resource_pk=source.resource_pk,
                    version_pk=source.version_pk,
                    block_pk=source.block_pk,
                    visual_pk=source.visual_pk,
                    analysis_pk=source.analysis_pk,
                    resource_type=source.resource_type,
                    resource_name=source.resource_name,
                    locator=source.locator,
                )
            )

    @staticmethod
    def _score(item: _MutableCandidate, canonical: str) -> float:
        resource_count = len(item.resource_pks)
        visual_count = len(item.visual_support)
        score = 1.75 * math.log1p(max(item.weighted_occurrence, 0.0))
        score += 1.15 * resource_count
        score += 0.55 * visual_count
        if item.explicit_acronym_pair:
            score += 1.75
        if item.code_identifier:
            score += 0.45
        if " " in canonical:
            score += 0.35
        if canonical.isupper() and len(canonical) <= 8:
            score += 0.45
        return round(score, 6)

    def extract(self, sources: Iterable[LexiconSource]) -> list[LexiconTermData]:
        source_list = list(sources)
        candidates, _ = self._extract_text_sources(source_list)
        terms: list[LexiconTermData] = []

        for item in candidates.values():
            canonical = self._choose_canonical(item)
            self._visual_attach(item, canonical, source_list)
            score = self._score(item, canonical)
            resource_count = len(item.resource_pks)
            is_strong = item.explicit_acronym_pair or canonical.isupper() or item.code_identifier or item.reviewed_term
            if not is_strong and item.occurrence_count < self.min_occurrences:
                continue
            if not is_strong and score < self.min_score:
                continue

            aliases = set(item.aliases)
            aliases.update(variant for variant in item.variants if variant != canonical)
            aliases = {alias for alias in aliases if normalize_term(alias) != normalize_term(canonical)}
            evidence = sorted(
                item.evidence,
                key=lambda ev: (-ev.weight, ev.resource_name or "", str(ev.locator), ev.source_type),
            )
            terms.append(
                LexiconTermData(
                    canonical_term=canonical,
                    normalized_term=normalize_term(canonical),
                    term_type=_term_type(canonical, code_identifier=item.code_identifier),
                    score=score,
                    occurrence_count=item.occurrence_count,
                    resource_count=resource_count,
                    visual_support_count=len(item.visual_support),
                    aliases=tuple(sorted(aliases, key=lambda value: (len(value), value.casefold()))),
                    evidence=tuple(evidence),
                )
            )

        terms.sort(
            key=lambda term: (
                -term.score,
                -term.resource_count,
                -term.occurrence_count,
                term.canonical_term.casefold(),
            )
        )
        return terms[: self.max_terms]
