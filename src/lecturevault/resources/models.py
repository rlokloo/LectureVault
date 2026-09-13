from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ResourceCandidate:
    resource_type: str
    source: str
    display_name: str
    mime_type: str | None
    is_url: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def source_path(self) -> Path | None:
        return None if self.is_url else Path(self.source)


@dataclass(frozen=True)
class ResourceBlockData:
    block_id: str
    ordinal: int
    block_type: str
    text: str
    locator: dict[str, Any]
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ParsedResourceData:
    parser_name: str
    parser_version: str
    metadata: dict[str, Any]
    blocks: tuple[ResourceBlockData, ...]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ResourceIngestionItem:
    resource_pk: str
    version_pk: str
    resource_type: str
    display_name: str
    source: str
    sha256: str
    parse_status: str
    block_count: int
    reused: bool
    parsed_artifact_path: str | None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ResourceIngestionResult:
    course_code: str
    term: str
    item_count: int
    parsed_count: int
    reused_count: int
    failed_count: int
    skipped_count: int
    manifest_path: Path
    items: tuple[ResourceIngestionItem, ...]
