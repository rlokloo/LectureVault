from __future__ import annotations

from enum import StrEnum


class ClaimType(StrEnum):
    LECTURE_CLAIM = "LECTURE_CLAIM"


class ClaimCategory(StrEnum):
    DEFINITION = "DEFINITION"
    EXPLANATION = "EXPLANATION"
    EXAMPLE = "EXAMPLE"
    PROCEDURE = "PROCEDURE"
    RESULT = "RESULT"
    ADMINISTRATIVE = "ADMINISTRATIVE"
    OTHER = "OTHER"


class ClaimStatus(StrEnum):
    EXTRACTED = "EXTRACTED"
    UNCERTAIN = "UNCERTAIN"
    BLOCKED = "BLOCKED"


class EvidenceSourceType(StrEnum):
    CANONICAL_TRANSCRIPT = "CANONICAL_TRANSCRIPT"
    PRIMARY_RESOURCE = "PRIMARY_RESOURCE"
    COURSE_CONTEXT = "COURSE_CONTEXT"


class EvidenceRole(StrEnum):
    CLAIM_SUPPORT = "CLAIM_SUPPORT"
    RESOURCE_CONTEXT = "RESOURCE_CONTEXT"
    CONFLICT_CONTEXT = "CONFLICT_CONTEXT"


CLAIM_TYPE_LECTURE = ClaimType.LECTURE_CLAIM.value
CLAIM_CATEGORIES = frozenset(item.value for item in ClaimCategory)
CLAIM_STATUSES = frozenset(item.value for item in ClaimStatus)
EVIDENCE_SOURCE_TYPES = frozenset(item.value for item in EvidenceSourceType)
EVIDENCE_ROLES = frozenset(item.value for item in EvidenceRole)


def normalize_enum_value(value: str | StrEnum, *, allowed: frozenset[str], field: str) -> str:
    normalized = str(value).strip().upper()
    if normalized not in allowed:
        raise ValueError(f"Unsupported {field}: {value}")
    return normalized
