from __future__ import annotations

from .models import VisualFeatures, VisualImportance


def classify_visual(features: VisualFeatures) -> VisualImportance:
    """Conservative heuristic visual-importance classifier.

    It intentionally errs toward VISUAL_RELEVANT for charts/diagrams and large
    pictures, while avoiding small logos/icons turning every slide into a vision
    request.
    """
    if features.chart_count > 0 or features.diagram_count > 0:
        return VisualImportance.VISUAL_CRITICAL
    if features.chart_area_ratio >= 0.10:
        return VisualImportance.VISUAL_CRITICAL
    if features.image_area_ratio >= 0.35:
        return VisualImportance.VISUAL_CRITICAL
    if features.drawing_count >= 24 and features.text_char_count < 1400:
        return VisualImportance.VISUAL_CRITICAL

    if features.image_area_ratio >= 0.08:
        return VisualImportance.VISUAL_RELEVANT
    if features.picture_count >= 2:
        return VisualImportance.VISUAL_RELEVANT
    if features.drawing_count >= 7:
        return VisualImportance.VISUAL_RELEVANT
    if features.connector_count >= 3 or features.non_text_shape_count >= 6:
        return VisualImportance.VISUAL_RELEVANT

    if features.text_char_count >= 450:
        return VisualImportance.TEXT_HEAVY
    return VisualImportance.TEXT_ONLY
