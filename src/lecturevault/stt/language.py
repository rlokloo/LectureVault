from __future__ import annotations

from collections import Counter


def _normalize_language(value: str) -> str:
    normalized = value.strip().lower().replace("_", "-")
    aliases = {
        "english": "en",
        "en-us": "en",
        "en-gb": "en",
        "korean": "ko",
        "ko-kr": "ko",
        "kr": "ko",
    }
    return aliases.get(normalized, normalized)


def normalize_languages(values: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    seen: list[str] = []
    for value in values:
        normalized = _normalize_language(str(value))
        if normalized and normalized not in seen:
            seen.append(normalized)
    return tuple(seen)


def classify_text_language(
    text: str,
    *,
    detected_languages: tuple[str, ...] = (),
) -> str:
    """Return en/ko/mixed/unknown without inventing language certainty.

    API-detected languages are used when available. Otherwise a transparent
    Unicode heuristic classifies Hangul vs Latin-script text. This is metadata,
    not a translation or semantic rewrite.
    """
    detected = normalize_languages(detected_languages)
    expected = {lang for lang in detected if lang in {"en", "ko"}}
    if len(expected) >= 2:
        return "mixed"
    if len(expected) == 1:
        api_language = next(iter(expected))
    else:
        api_language = None

    hangul = 0
    latin = 0
    for ch in text:
        code = ord(ch)
        if (
            0xAC00 <= code <= 0xD7A3
            or 0x1100 <= code <= 0x11FF
            or 0x3130 <= code <= 0x318F
        ):
            hangul += 1
        elif ("A" <= ch <= "Z") or ("a" <= ch <= "z"):
            latin += 1

    meaningful = hangul + latin
    if meaningful == 0:
        return api_language or "unknown"

    hangul_ratio = hangul / meaningful
    latin_ratio = latin / meaningful
    # A small amount of English terminology inside Korean, or vice versa, should
    # not automatically mark a segment as code-switched. Requiring 15% of each
    # script keeps the baseline conservative.
    if hangul_ratio >= 0.15 and latin_ratio >= 0.15:
        return "mixed"
    if hangul_ratio >= 0.55:
        return "ko"
    if latin_ratio >= 0.55:
        return "en"
    return api_language or "unknown"


def summarize_chunk_languages(labels: list[str]) -> dict[str, int | str]:
    counts = Counter(labels)
    non_unknown = {k: v for k, v in counts.items() if k != "unknown"}
    if counts.get("mixed", 0) > 0 or (counts.get("en", 0) and counts.get("ko", 0)):
        overall = "mixed"
    elif non_unknown:
        overall = max(non_unknown, key=non_unknown.get)
    else:
        overall = "unknown"
    return {
        "overall": overall,
        "en_chunks": counts.get("en", 0),
        "ko_chunks": counts.get("ko", 0),
        "mixed_chunks": counts.get("mixed", 0),
        "unknown_chunks": counts.get("unknown", 0),
    }
