from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image

from .classify import classify_visual
from .models import RenderedVisual, VisualFeatures


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _union_area_ratio(rects, page_rect) -> float:
    # A simple summed-area proxy is enough for ranking. Cap at 1.0 because
    # overlapping images can otherwise exceed the page area.
    page_area = max(1.0, float(page_rect.width * page_rect.height))
    area = 0.0
    for rect in rects:
        try:
            area += max(0.0, float(rect.width * rect.height))
        except Exception:
            continue
    return min(1.0, area / page_area)


class PDFVisualRenderer:
    name = "pymupdf"
    version = "stage55-v1"

    def __init__(self, *, dpi: int = 160):
        self.dpi = int(dpi)

    def render(self, source_path: Path, output_dir: Path) -> list[RenderedVisual]:
        try:
            import pymupdf
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("PyMuPDF is required for PDF visual grounding") from exc

        output_dir.mkdir(parents=True, exist_ok=True)
        document = pymupdf.open(str(source_path))
        results: list[RenderedVisual] = []
        try:
            for index, page in enumerate(document):
                number = index + 1
                out = output_dir / f"page_{number:04d}.png"
                pix = page.get_pixmap(dpi=self.dpi, colorspace=pymupdf.csRGB, alpha=False)
                pix.save(str(out))

                text = page.get_text("text") or ""
                image_rects = []
                try:
                    for info in page.get_image_info(xrefs=True):
                        bbox = info.get("bbox")
                        if bbox:
                            image_rects.append(pymupdf.Rect(bbox))
                except Exception:
                    pass
                try:
                    drawing_count = len(page.get_drawings())
                except Exception:
                    drawing_count = 0

                image_area_ratio = _union_area_ratio(image_rects, page.rect)
                features = VisualFeatures(
                    text_char_count=len(text.strip()),
                    picture_count=len(image_rects),
                    drawing_count=drawing_count,
                    image_area_ratio=image_area_ratio,
                    non_text_shape_count=len(image_rects) + drawing_count,
                    extra={"page": number},
                )
                importance = classify_visual(features)
                with Image.open(out) as image:
                    width, height = image.size
                results.append(
                    RenderedVisual(
                        visual_id=f"P{number:04d}",
                        ordinal=index,
                        locator={"page": number},
                        image_path=out,
                        renderer=f"{self.name}/{self.version}",
                        width_px=width,
                        height_px=height,
                        image_sha256=_sha256(out),
                        importance=importance,
                        features=features,
                    )
                )
        finally:
            document.close()
        return results
