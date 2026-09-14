"""Managed active-build pointer, separate from immutable build history.

No schema migration is required. The pointer may change when an earlier
fingerprint is reused; the old artifacts and their SQLite term IDs do not.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile

HEAD_SCHEMA = "lecturevault-lexicon-head-v1"


def head_path(artifact_path: str | Path, course_pk: str) -> Path:
    suffix = hashlib.sha256(course_pk.encode("utf-8")).hexdigest()[:16]
    return Path(artifact_path).parent / f".active_lexicon_{suffix}.json"


def active_build_key(artifact_path: str | Path, course_pk: str) -> str | None:
    path = head_path(artifact_path, course_pk)
    if path.is_symlink():
        raise RuntimeError(f"Refusing symlinked lexicon head: {path}")
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if (payload.get("schema") != HEAD_SCHEMA or payload.get("course_pk") != course_pk
                or not isinstance(payload.get("build_pk"), str) or not payload["build_pk"]):
            raise ValueError("unrecognized head metadata")
        return payload["build_pk"]
    except (OSError, ValueError, AttributeError, KeyError) as exc:
        raise RuntimeError(f"Invalid managed lexicon head (preserved): {path}") from exc


def activate_build(*, artifact_path: str | Path, course_pk: str, build_pk: str) -> None:
    path = head_path(artifact_path, course_pk)
    if active_build_key(artifact_path, course_pk) == build_pk:
        return
    payload = {"schema": HEAD_SCHEMA, "course_pk": course_pk, "build_pk": build_pk}
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
