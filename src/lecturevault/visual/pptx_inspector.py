from __future__ import annotations

from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from .classify import classify_visual
from .models import VisualFeatures, VisualImportance


def _area(shape) -> float:
    try:
        return max(0.0, float(shape.width) * float(shape.height))
    except Exception:
        return 0.0


def _text_chars(shape) -> int:
    total = 0
    try:
        if getattr(shape, "has_text_frame", False):
            total += len((shape.text or "").strip())
    except Exception:
        pass
    try:
        if getattr(shape, "has_table", False):
            table = shape.table
            for row in table.rows:
                for cell in row.cells:
                    total += len((cell.text or "").strip())
    except Exception:
        pass
    return total


def _shape_metrics(shapes, slide_area: float) -> dict:
    metrics = {
        "text_char_count": 0,
        "picture_count": 0,
        "chart_count": 0,
        "table_count": 0,
        "diagram_count": 0,
        "connector_count": 0,
        "media_count": 0,
        "group_count": 0,
        "non_text_shape_count": 0,
        "picture_area": 0.0,
        "chart_area": 0.0,
    }
    for shape in shapes:
        metrics["text_char_count"] += _text_chars(shape)
        shape_type = getattr(shape, "shape_type", None)
        has_chart = bool(getattr(shape, "has_chart", False))
        has_table = bool(getattr(shape, "has_table", False))
        if has_chart:
            metrics["chart_count"] += 1
            metrics["chart_area"] += _area(shape)
            metrics["non_text_shape_count"] += 1
        if has_table:
            metrics["table_count"] += 1
        if shape_type in {MSO_SHAPE_TYPE.PICTURE, MSO_SHAPE_TYPE.LINKED_PICTURE}:
            metrics["picture_count"] += 1
            metrics["picture_area"] += _area(shape)
            metrics["non_text_shape_count"] += 1
        elif shape_type == MSO_SHAPE_TYPE.GROUP:
            metrics["group_count"] += 1
            child = _shape_metrics(shape.shapes, slide_area)
            for key in (
                "text_char_count", "picture_count", "chart_count", "table_count",
                "diagram_count", "connector_count", "media_count", "group_count",
                "non_text_shape_count",
            ):
                metrics[key] += child[key]
            metrics["picture_area"] += child["picture_area"]
            metrics["chart_area"] += child["chart_area"]
        elif shape_type in {MSO_SHAPE_TYPE.DIAGRAM, MSO_SHAPE_TYPE.IGX_GRAPHIC}:
            metrics["diagram_count"] += 1
            metrics["non_text_shape_count"] += 1
        elif shape_type == MSO_SHAPE_TYPE.LINE:
            metrics["connector_count"] += 1
            metrics["non_text_shape_count"] += 1
        elif shape_type == MSO_SHAPE_TYPE.MEDIA:
            metrics["media_count"] += 1
            metrics["non_text_shape_count"] += 1
        elif shape_type in {
            MSO_SHAPE_TYPE.AUTO_SHAPE,
            MSO_SHAPE_TYPE.FREEFORM,
            MSO_SHAPE_TYPE.CANVAS,
        }:
            if _text_chars(shape) == 0:
                metrics["non_text_shape_count"] += 1
    return metrics


class PPTXVisualInspector:
    name = "python-pptx"
    version = "stage55-v1"

    def inspect(self, source_path: Path) -> list[tuple[VisualFeatures, VisualImportance]]:
        prs = Presentation(str(source_path))
        slide_area = max(1.0, float(prs.slide_width) * float(prs.slide_height))
        results: list[tuple[VisualFeatures, VisualImportance]] = []
        for index, slide in enumerate(prs.slides):
            m = _shape_metrics(slide.shapes, slide_area)
            features = VisualFeatures(
                text_char_count=int(m["text_char_count"]),
                picture_count=int(m["picture_count"]),
                chart_count=int(m["chart_count"]),
                table_count=int(m["table_count"]),
                diagram_count=int(m["diagram_count"]),
                connector_count=int(m["connector_count"]),
                media_count=int(m["media_count"]),
                group_count=int(m["group_count"]),
                image_area_ratio=min(1.0, m["picture_area"] / slide_area),
                chart_area_ratio=min(1.0, m["chart_area"] / slide_area),
                non_text_shape_count=int(m["non_text_shape_count"]),
                extra={"slide": index + 1},
            )
            results.append((features, classify_visual(features)))
        return results
