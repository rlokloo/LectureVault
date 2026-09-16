from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata
from typing import Iterable, Sequence


METRICS_VERSION = "stage76-metrics-v1"
NORMALIZATION_VERSION = "stage76-normalize-v1"
ERROR_ALIGNMENT_VERSION = "stage761-error-alignment-v1"
ERROR_TAXONOMY_VERSION = "stage761-error-taxonomy-v1"
_TOKEN_RE = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)


@dataclass(frozen=True)
class Token:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class WordErrorAlignment:
    edit_type: str
    reference_token_index: int | None
    hypothesis_token_index: int | None
    reference_boundary_index: int
    hypothesis_boundary_index: int
    reference_text: str
    hypothesis_text: str
    normalized_reference: str
    normalized_hypothesis: str
    reference_start_char: int | None
    reference_end_char: int | None
    hypothesis_start_char: int | None
    hypothesis_end_char: int | None


@dataclass(frozen=True)
class ErrorTaxonomy:
    label: str
    reason: str


@dataclass(frozen=True)
class ErrorEvent:
    raw_start_char: int
    raw_end_char: int
    reference_start_token: int | None
    reference_end_token: int | None
    reference_text: str
    target_terms: tuple[str, ...]


def _norm_piece(value: str) -> str:
    return unicodedata.normalize("NFKC", value).replace("’", "'").casefold()


def word_tokens(text: str) -> list[Token]:
    tokens: list[Token] = []
    for match in _TOKEN_RE.finditer(text):
        normalized = _norm_piece(match.group(0)).strip("'")
        if normalized:
            tokens.append(Token(normalized, match.start(), match.end()))
    return tokens


def normalize_words(text: str) -> str:
    return " ".join(token.text for token in word_tokens(text))


def normalize_chars(text: str) -> str:
    # CER is computed after the same Unicode/case/punctuation normalization as WER,
    # with inter-token whitespace removed so formatting does not dominate the score.
    return normalize_words(text).replace(" ", "")


def levenshtein_distance(a: Sequence[str] | str, b: Sequence[str] | str) -> int:
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, left in enumerate(a, start=1):
        current = [i]
        for j, right in enumerate(b, start=1):
            substitution = previous[j - 1] + (0 if left == right else 1)
            insertion = current[j - 1] + 1
            deletion = previous[j] + 1
            current.append(min(substitution, insertion, deletion))
        previous = current
    return previous[-1]


@dataclass(frozen=True)
class TextErrorMetrics:
    word_errors: int
    reference_words: int
    char_errors: int
    reference_chars: int

    @property
    def wer(self) -> float:
        return self.word_errors / self.reference_words if self.reference_words else 0.0

    @property
    def cer(self) -> float:
        return self.char_errors / self.reference_chars if self.reference_chars else 0.0


def text_error_metrics(reference: str, hypothesis: str) -> TextErrorMetrics:
    ref_words = [item.text for item in word_tokens(reference)]
    hyp_words = [item.text for item in word_tokens(hypothesis)]
    ref_chars = normalize_chars(reference)
    hyp_chars = normalize_chars(hypothesis)
    return TextErrorMetrics(
        word_errors=levenshtein_distance(ref_words, hyp_words),
        reference_words=len(ref_words),
        char_errors=levenshtein_distance(ref_chars, hyp_chars),
        reference_chars=len(ref_chars),
    )


def _count_phrase(tokens: Sequence[str], phrase: Sequence[str]) -> int:
    if not phrase or len(phrase) > len(tokens):
        return 0
    return sum(1 for i in range(len(tokens) - len(phrase) + 1) if list(tokens[i:i + len(phrase)]) == list(phrase))


@dataclass(frozen=True)
class TechnicalTermMetrics:
    reference_occurrences: int
    hypothesis_occurrences: int
    matched_occurrences: int

    @property
    def recall(self) -> float | None:
        if self.reference_occurrences == 0:
            return None
        return self.matched_occurrences / self.reference_occurrences

    @property
    def precision(self) -> float | None:
        if self.hypothesis_occurrences == 0:
            return 1.0 if self.reference_occurrences == 0 else 0.0
        return self.matched_occurrences / self.hypothesis_occurrences

    @property
    def error_rate(self) -> float | None:
        value = self.recall
        return None if value is None else 1.0 - value


def technical_term_metrics(
    reference: str,
    hypothesis: str,
    technical_terms: Iterable[str],
) -> TechnicalTermMetrics:
    ref = [item.text for item in word_tokens(reference)]
    hyp = [item.text for item in word_tokens(hypothesis)]
    ref_total = 0
    hyp_total = 0
    matched = 0
    seen: set[tuple[str, ...]] = set()
    for raw_term in technical_terms:
        phrase = tuple(item.text for item in word_tokens(raw_term))
        if not phrase or phrase in seen:
            continue
        seen.add(phrase)
        ref_count = _count_phrase(ref, phrase)
        hyp_count = _count_phrase(hyp, phrase)
        ref_total += ref_count
        hyp_total += hyp_count
        matched += min(ref_count, hyp_count)
    return TechnicalTermMetrics(ref_total, hyp_total, matched)


def _alignment_ops(raw: Sequence[str], reference: Sequence[str]) -> list[tuple[str, int | None, int | None]]:
    n, m = len(raw), len(reference)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        dp[i][0] = i
    for j in range(m + 1):
        dp[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            cost = 0 if raw[i - 1] == reference[j - 1] else 1
            dp[i][j] = min(
                dp[i - 1][j] + 1,
                dp[i][j - 1] + 1,
                dp[i - 1][j - 1] + cost,
            )

    ops: list[tuple[str, int | None, int | None]] = []
    i, j = n, m
    while i or j:
        if i and j and raw[i - 1] == reference[j - 1] and dp[i][j] == dp[i - 1][j - 1]:
            ops.append(("equal", i - 1, j - 1))
            i -= 1
            j -= 1
            continue
        if i and j and dp[i][j] == dp[i - 1][j - 1] + 1:
            ops.append(("sub", i - 1, j - 1))
            i -= 1
            j -= 1
            continue
        if i and dp[i][j] == dp[i - 1][j] + 1:
            ops.append(("del", i - 1, None))
            i -= 1
            continue
        if j:
            ops.append(("ins", None, j - 1))
            j -= 1
            continue
        raise RuntimeError("Failed to backtrace token alignment")
    ops.reverse()
    return ops


def _term_occurrences(reference_tokens: Sequence[str], technical_terms: Iterable[str]) -> list[tuple[int, int, str]]:
    result: list[tuple[int, int, str]] = []
    seen: set[tuple[str, ...]] = set()
    for raw_term in technical_terms:
        phrase = tuple(item.text for item in word_tokens(raw_term))
        if not phrase or phrase in seen:
            continue
        seen.add(phrase)
        canonical = " ".join(phrase)
        for i in range(len(reference_tokens) - len(phrase) + 1):
            if tuple(reference_tokens[i:i + len(phrase)]) == phrase:
                result.append((i, i + len(phrase), canonical))
    return result


def technical_error_events(
    raw_text: str,
    reference_text: str,
    technical_terms: Iterable[str],
) -> list[ErrorEvent]:
    raw_tokens = word_tokens(raw_text)
    ref_tokens = word_tokens(reference_text)
    raw_words = [item.text for item in raw_tokens]
    ref_words = [item.text for item in ref_tokens]
    term_occurrences = _term_occurrences(ref_words, technical_terms)
    ops = _alignment_ops(raw_words, ref_words)

    grouped: list[tuple[int, list[tuple[str, int | None, int | None]]]] = []
    current: list[tuple[str, int | None, int | None]] = []
    current_start = 0
    for op_index, op in enumerate(ops):
        if op[0] == "equal":
            if current:
                grouped.append((current_start, current))
                current = []
        else:
            if not current:
                current_start = op_index
            current.append(op)
    if current:
        grouped.append((current_start, current))

    events: list[ErrorEvent] = []
    for group_start, group in grouped:
        raw_indices = [idx for _, idx, _ in group if idx is not None]
        ref_indices = [idx for _, _, idx in group if idx is not None]
        targets: list[str] = []
        if ref_indices:
            r0, r1 = min(ref_indices), max(ref_indices) + 1
            for t0, t1, term in term_occurrences:
                if t0 < r1 and r0 < t1 and term not in targets:
                    targets.append(term)
        if not targets:
            continue

        if raw_indices:
            raw_start = raw_tokens[min(raw_indices)].start
            raw_end = raw_tokens[max(raw_indices)].end
        else:
            # Pure insertion in the reference: pin the expected error to the nearest
            # raw boundary. A span detector cannot normally recover this, so recall
            # correctly remains zero unless a nearby predicted span covers the point.
            previous = [ri for _, ri, _ in ops[:group_start] if ri is not None]
            if previous:
                point = raw_tokens[max(previous)].end
            else:
                point = raw_tokens[0].start if raw_tokens else 0
            raw_start = raw_end = point

        ref_start = min(ref_indices) if ref_indices else None
        ref_end = max(ref_indices) + 1 if ref_indices else None
        replacement = " ".join(ref_words[ref_start:ref_end]) if ref_start is not None else ""
        events.append(
            ErrorEvent(
                raw_start_char=raw_start,
                raw_end_char=raw_end,
                reference_start_token=ref_start,
                reference_end_token=ref_end,
                reference_text=replacement,
                target_terms=tuple(targets),
            )
        )
    return events


def spans_overlap(start: int, end: int, event: ErrorEvent) -> bool:
    if event.raw_start_char == event.raw_end_char:
        return start <= event.raw_start_char <= end
    return start < event.raw_end_char and event.raw_start_char < end


def word_error_alignment(reference_text: str, hypothesis_text: str) -> list[WordErrorAlignment]:
    """Return deterministic token-level WER edit operations with source offsets.

    Edit names follow the standard reference -> hypothesis interpretation:
    SUBSTITUTION: one reference token became another hypothesis token.
    INSERTION: hypothesis contains an extra token.
    DELETION: a reference token is missing from the hypothesis.
    """
    reference_tokens = word_tokens(reference_text)
    hypothesis_tokens = word_tokens(hypothesis_text)
    reference_words = [item.text for item in reference_tokens]
    hypothesis_words = [item.text for item in hypothesis_tokens]
    # _alignment_ops is parameterized as (hypothesis/raw, reference).
    ops = _alignment_ops(hypothesis_words, reference_words)
    result: list[WordErrorAlignment] = []
    ref_cursor = 0
    hyp_cursor = 0
    for op, hyp_idx, ref_idx in ops:
        if op == "equal":
            ref_cursor += 1
            hyp_cursor += 1
            continue

        if ref_idx is not None:
            ref_token = reference_tokens[ref_idx]
            ref_surface = reference_text[ref_token.start:ref_token.end]
            ref_start = ref_token.start
            ref_end = ref_token.end
            ref_norm = ref_token.text
        else:
            ref_surface = ""
            ref_start = ref_end = None
            ref_norm = ""

        if hyp_idx is not None:
            hyp_token = hypothesis_tokens[hyp_idx]
            hyp_surface = hypothesis_text[hyp_token.start:hyp_token.end]
            hyp_start = hyp_token.start
            hyp_end = hyp_token.end
            hyp_norm = hyp_token.text
        else:
            hyp_surface = ""
            hyp_start = hyp_end = None
            hyp_norm = ""

        if op == "sub":
            edit_type = "SUBSTITUTION"
            ref_boundary = ref_idx if ref_idx is not None else ref_cursor
            hyp_boundary = hyp_idx if hyp_idx is not None else hyp_cursor
            ref_cursor += 1
            hyp_cursor += 1
        elif op == "del":
            # _alignment_ops calls this a deletion from its first (hypothesis)
            # sequence; relative to the reference, it is an insertion.
            edit_type = "INSERTION"
            ref_boundary = ref_cursor
            hyp_boundary = hyp_idx if hyp_idx is not None else hyp_cursor
            hyp_cursor += 1
        elif op == "ins":
            edit_type = "DELETION"
            ref_boundary = ref_idx if ref_idx is not None else ref_cursor
            hyp_boundary = hyp_cursor
            ref_cursor += 1
        else:  # pragma: no cover - protected by _alignment_ops contract
            raise RuntimeError(f"Unknown alignment op: {op}")

        result.append(
            WordErrorAlignment(
                edit_type=edit_type,
                reference_token_index=ref_idx,
                hypothesis_token_index=hyp_idx,
                reference_boundary_index=int(ref_boundary),
                hypothesis_boundary_index=int(hyp_boundary),
                reference_text=ref_surface,
                hypothesis_text=hyp_surface,
                normalized_reference=ref_norm,
                normalized_hypothesis=hyp_norm,
                reference_start_char=ref_start,
                reference_end_char=ref_end,
                hypothesis_start_char=hyp_start,
                hypothesis_end_char=hyp_end,
            )
        )
    return result


def _looks_code_identifier_like(surface: str) -> bool:
    value = surface.strip()
    if not value:
        return False
    if "_" in value or "." in value:
        return True
    # Acronym/ticker/function-like surfaces are intentionally only heuristics.
    # The label says *_LIKE so it cannot be mistaken for human ground truth.
    if len(value) >= 2 and value.upper() == value and any(ch.isalpha() for ch in value):
        return True
    if any(ch.isdigit() for ch in value) and any(ch.isalpha() for ch in value):
        return True
    if len(value) >= 3 and value[0].islower() and any(ch.isupper() for ch in value[1:]):
        return True
    return False


def classify_word_error(
    error: WordErrorAlignment,
    *,
    reference_text: str,
    hypothesis_text: str,
    technical_terms: Iterable[str] = (),
) -> ErrorTaxonomy:
    """Classify one alignment error without pretending heuristics are ground truth."""
    ref_tokens = word_tokens(reference_text)
    ref_words = [item.text for item in ref_tokens]
    occurrences = _term_occurrences(ref_words, technical_terms)
    ref_index = error.reference_token_index
    if ref_index is not None:
        for start, end, term in occurrences:
            if start <= ref_index < end:
                return ErrorTaxonomy("TECHNICAL_TERM", f"human_labeled_term:{term}")

    # An extra hypothesis token can itself be a human-labeled one-word term.
    hyp_norm = error.normalized_hypothesis
    if hyp_norm:
        for raw_term in technical_terms:
            pieces = tuple(item.text for item in word_tokens(raw_term))
            if len(pieces) == 1 and pieces[0] == hyp_norm:
                return ErrorTaxonomy("TECHNICAL_TERM", f"human_labeled_term:{pieces[0]}")

    if _looks_code_identifier_like(error.reference_text) or _looks_code_identifier_like(error.hypothesis_text):
        return ErrorTaxonomy("CODE_IDENTIFIER_LIKE", "surface_shape_heuristic")

    ref_num = bool(error.reference_text) and error.reference_text.isdigit()
    hyp_num = bool(error.hypothesis_text) and error.hypothesis_text.isdigit()
    if ref_num or hyp_num:
        return ErrorTaxonomy("NUMBER", "numeric_surface")

    return ErrorTaxonomy("GENERAL_TEXT", "no_human_technical_label_or_code_like_shape")
