from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any


class VisualImportance(StrEnum):
    TEXT_ONLY = "TEXT_ONLY"
    TEXT_HEAVY = "TEXT_HEAVY"
    VISUAL_RELEVANT = "VISUAL_RELEVANT"
    VISUAL_CRITICAL = "VISUAL_CRITICAL"

    @property
    def rank(self) -> int:
        return {
            VisualImportance.TEXT_ONLY: 0,
            VisualImportance.TEXT_HEAVY: 1,
            VisualImportance.VISUAL_RELEVANT: 2,
            VisualImportance.VISUAL_CRITICAL: 3,
        }[self]

    @classmethod
    def parse(cls, value: str | "VisualImportance") -> "VisualImportance":
        if isinstance(value, cls):
            return value
        return cls(str(value).strip().upper())


@dataclass(frozen=True)
class VisualFeatures:
    text_char_count: int = 0
    picture_count: int = 0
    chart_count: int = 0
    table_count: int = 0
    diagram_count: int = 0
    drawing_count: int = 0
    connector_count: int = 0
    media_count: int = 0
    group_count: int = 0
    image_area_ratio: float = 0.0
    chart_area_ratio: float = 0.0
    non_text_shape_count: int = 0
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "text_char_count": self.text_char_count,
            "picture_count": self.picture_count,
            "chart_count": self.chart_count,
            "table_count": self.table_count,
            "diagram_count": self.diagram_count,
            "drawing_count": self.drawing_count,
            "connector_count": self.connector_count,
            "media_count": self.media_count,
            "group_count": self.group_count,
            "image_area_ratio": round(self.image_area_ratio, 6),
            "chart_area_ratio": round(self.chart_area_ratio, 6),
            "non_text_shape_count": self.non_text_shape_count,
            **self.extra,
        }


@dataclass(frozen=True)
class RenderedVisual:
    visual_id: str
    ordinal: int
    locator: dict[str, Any]
    image_path: Path
    renderer: str
    width_px: int
    height_px: int
    image_sha256: str
    importance: VisualImportance
    features: VisualFeatures


@dataclass(frozen=True)
class VisualGroundingItem:
    resource_pk: str
    version_pk: str
    display_name: str
    resource_type: str
    visual_count: int
    critical_count: int
    relevant_count: int
    reused: bool
    status: str
    renderer: str | None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class VisualGroundingResult:
    course_code: str
    term: str
    resource_count: int
    visual_count: int
    critical_count: int
    relevant_count: int
    reused_count: int
    failed_count: int
    manifest_path: Path
    items: tuple[VisualGroundingItem, ...]


@dataclass(frozen=True)
class VisualAnalysisResult:
    visual_pk: str
    analysis_pk: str
    resource_pk: str
    visual_id: str
    model: str
    reused: bool
    output: dict[str, Any]
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float
