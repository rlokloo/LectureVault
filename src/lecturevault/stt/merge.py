from __future__ import annotations

import re
from dataclasses import dataclass

_TOKEN_RE = re.compile(r"\S+")
_EDGE_PUNCT = " \t\r\n.,!?;:'\"()[]{}<>“”‘’…—-"


@dataclass(frozen=True)
class MergeStep:
    left_chunk_id: str
    right_chunk_id: str
    removed_prefix_tokens: int

    def to_dict(self) -> dict:
        return {
            "left_chunk_id": self.left_chunk_id,
            "right_chunk_id": self.right_chunk_id,
            "removed_prefix_tokens": self.removed_prefix_tokens,
        }


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(text)


def _norm(token: str) -> str:
    return token.casefold().strip(_EDGE_PUNCT)


def conservative_overlap_token_count(
    left: str,
    right: str,
    *,
    min_tokens: int = 5,
    max_tokens: int = 80,
) -> int:
    """Find only exact lexical suffix/prefix overlaps.

    Anything approximate is intentionally preserved in the raw transcript.
    False de-duplication is more harmful than repeated boundary text.
    """
    left_tokens = _tokens(left)
    right_tokens = _tokens(right)
    limit = min(max_tokens, len(left_tokens), len(right_tokens))
    for size in range(limit, min_tokens - 1, -1):
        left_norm = [_norm(x) for x in left_tokens[-size:]]
        right_norm = [_norm(x) for x in right_tokens[:size]]
        if left_norm == right_norm and all(left_norm):
            return size
    return 0


def merge_chunk_texts(
    chunks: list[tuple[str, str]],
    *,
    min_overlap_tokens: int = 5,
) -> tuple[str, tuple[MergeStep, ...]]:
    if not chunks:
        return "", ()

    merged_tokens = _tokens(chunks[0][1])
    steps: list[MergeStep] = []
    previous_id, previous_text = chunks[0]

    for chunk_id, text in chunks[1:]:
        right_tokens = _tokens(text)
        overlap = conservative_overlap_token_count(
            previous_text,
            text,
            min_tokens=min_overlap_tokens,
        )
        steps.append(
            MergeStep(
                left_chunk_id=previous_id,
                right_chunk_id=chunk_id,
                removed_prefix_tokens=overlap,
            )
        )
        merged_tokens.extend(right_tokens[overlap:])
        previous_id, previous_text = chunk_id, text

    return " ".join(merged_tokens).strip(), tuple(steps)
