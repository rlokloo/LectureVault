from __future__ import annotations

import hashlib
import json
from typing import Iterable

from lecturevault.db.models import AmbiguityResolution, TranscriptSegment


def _sha256_json(payload: object) -> str:
    blob = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def raw_transcript_snapshot_hash(segments: Iterable[TranscriptSegment]) -> str:
    ordered = sorted(segments, key=lambda item: (item.start_sec, item.segment_id, item.segment_pk))
    return _sha256_json(
        [
            {
                "segment_pk": item.segment_pk,
                "segment_id": item.segment_id,
                "transcript_level": item.transcript_level,
                "start_sec": item.start_sec,
                "end_sec": item.end_sec,
                "text": item.text,
                "language": item.language,
            }
            for item in ordered
        ]
    )


def resolution_snapshot_hash(resolutions: Iterable[AmbiguityResolution]) -> str:
    """Hash the exact resolution decisions frozen into a downstream snapshot."""
    ordered = sorted(resolutions, key=lambda item: (item.ambiguity_pk, item.created_at, item.resolution_pk))
    return _sha256_json(
        [
            {
                "resolution_pk": item.resolution_pk,
                "ambiguity_pk": item.ambiguity_pk,
                "selected_candidate_pk": item.selected_candidate_pk,
                "resolved_text": item.resolved_text,
                "resolution_status": item.resolution_status,
                "resolution_method": item.resolution_method,
                "resolver_version": item.resolver_version,
                "confidence": item.confidence,
                "auto_resolution_eligible": item.auto_resolution_eligible,
            }
            for item in ordered
        ]
    )
