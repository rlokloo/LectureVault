"""Grounded knowledge extraction contracts and evidence utilities."""

from .claims import (
    CLAIM_CATEGORIES,
    CLAIM_STATUSES,
    CLAIM_TYPE_LECTURE,
    EVIDENCE_ROLES,
    EVIDENCE_SOURCE_TYPES,
    ClaimCategory,
    ClaimStatus,
    ClaimType,
    EvidenceRole,
    EvidenceSourceType,
)
from .evidence import (
    EVIDENCE_LOCATOR_VERSION,
    CanonicalEvidenceDocument,
    CanonicalEvidenceIntegrityError,
    CanonicalEvidenceLocation,
    CanonicalEvidenceLocationError,
    CanonicalEvidenceLocator,
    CanonicalSegmentEvidence,
    load_canonical_evidence_document,
)

__all__ = [
    "CLAIM_CATEGORIES",
    "CLAIM_STATUSES",
    "CLAIM_TYPE_LECTURE",
    "EVIDENCE_ROLES",
    "EVIDENCE_SOURCE_TYPES",
    "ClaimCategory",
    "ClaimStatus",
    "ClaimType",
    "EvidenceRole",
    "EvidenceSourceType",
    "EVIDENCE_LOCATOR_VERSION",
    "CanonicalEvidenceDocument",
    "CanonicalEvidenceIntegrityError",
    "CanonicalEvidenceLocation",
    "CanonicalEvidenceLocationError",
    "CanonicalEvidenceLocator",
    "CanonicalSegmentEvidence",
    "load_canonical_evidence_document",
]

from .grouping import (
    CONCEPT_CLASSES,
    CONCEPT_GROUPER_VERSION,
    CONCEPT_GROUPING_CONTRACT_VERSION,
    ConceptGroupingError,
    ConceptGroupingProcessor,
    OpenAIConceptGrouper,
    normalize_concept_key,
)

__all__ += [
    "CONCEPT_CLASSES",
    "CONCEPT_GROUPER_VERSION",
    "CONCEPT_GROUPING_CONTRACT_VERSION",
    "ConceptGroupingError",
    "ConceptGroupingProcessor",
    "OpenAIConceptGrouper",
    "normalize_concept_key",
]
