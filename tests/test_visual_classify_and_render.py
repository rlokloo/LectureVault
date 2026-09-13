from __future__ import annotations

from pathlib import Path

import pymupdf
from PIL import Image
from pptx import Presentation
from pptx.util import Inches

from lecturevault.visual.classify import classify_visual
from lecturevault.visual.models import VisualFeatures, VisualImportance
from lecturevault.visual.pdf_renderer import PDFVisualRenderer
from lecturevault.visual.pptx_inspector import PPTXVisualInspector


def test_visual_classifier_prioritizes_charts_and_large_images():
    assert classify_visual(VisualFeatures(chart_count=1, text_char_count=100)) == VisualImportance.VISUAL_CRITICAL
    assert classify_visual(VisualFeatures(picture_count=1, image_area_ratio=0.15)) == VisualImportance.VISUAL_RELEVANT
    assert classify_visual(VisualFeatures(text_char_count=900)) == VisualImportance.TEXT_HEAVY


def test_pdf_renderer_renders_page_and_keeps_locator(tmp_path: Path):
    pdf = tmp_path / "visual.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=800, height=450)
    page.insert_text((50, 50), "Autocorrelation plot")
    page.draw_rect(pymupdf.Rect(100, 100, 700, 350), color=(0, 0, 0), width=2)
    for x in range(120, 680, 40):
        page.draw_line((x, 330), (x, 170 + ((x // 40) % 4) * 20), color=(0, 0, 0), width=1)
    doc.save(pdf)
    doc.close()

    out = tmp_path / "rendered"
    visuals = PDFVisualRenderer(dpi=120).render(pdf, out)
    assert len(visuals) == 1
    item = visuals[0]
    assert item.locator == {"page": 1}
    assert item.image_path.exists()
    assert item.width_px > 0 and item.height_px > 0
    assert item.features.drawing_count > 0


def test_pptx_inspector_detects_large_picture(tmp_path: Path):
    image = tmp_path / "plot.png"
    Image.new("RGB", (1200, 700), "white").save(image)
    path = tmp_path / "slides.pptx"
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.shapes.add_picture(str(image), Inches(1), Inches(1), width=Inches(11), height=Inches(5.5))
    prs.save(path)

    inspected = PPTXVisualInspector().inspect(path)
    assert len(inspected) == 1
    features, importance = inspected[0]
    assert features.picture_count == 1
    assert features.image_area_ratio > 0.3
    assert importance == VisualImportance.VISUAL_CRITICAL
