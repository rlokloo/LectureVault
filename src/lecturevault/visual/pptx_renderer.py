from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from PIL import Image

from .models import RenderedVisual
from .pdf_renderer import PDFVisualRenderer
from .pptx_inspector import PPTXVisualInspector


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _find_soffice() -> str | None:
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    candidates = [
        Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "LibreOffice/program/soffice.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)")) / "LibreOffice/program/soffice.exe",
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return None


class PowerPointCOMRenderer:
    name = "powerpoint-com"
    version = "stage55-v1"

    def available(self) -> bool:
        if os.name != "nt":
            return False
        try:
            import win32com.client  # noqa: F401
        except Exception:
            return False
        return True

    def render(self, source_path: Path, output_dir: Path, *, width_px: int) -> list[Path]:
        if not self.available():
            raise RuntimeError("PowerPoint COM renderer is unavailable")
        import win32com.client

        output_dir.mkdir(parents=True, exist_ok=True)
        app = None
        presentation = None
        paths: list[Path] = []
        try:
            app = win32com.client.DispatchEx("PowerPoint.Application")
            presentation = app.Presentations.Open(str(source_path.resolve()), True, False, False)
            sw = float(presentation.PageSetup.SlideWidth)
            sh = float(presentation.PageSetup.SlideHeight)
            height_px = max(1, int(round(width_px * sh / sw)))
            for index in range(1, presentation.Slides.Count + 1):
                target = output_dir / f"slide_{index:04d}.png"
                presentation.Slides(index).Export(str(target.resolve()), "PNG", int(width_px), int(height_px))
                if not target.exists():
                    raise RuntimeError(f"PowerPoint did not create {target.name}")
                paths.append(target)
            return paths
        finally:
            if presentation is not None:
                try:
                    presentation.Close()
                except Exception:
                    pass
            if app is not None:
                try:
                    app.Quit()
                except Exception:
                    pass


class LibreOfficeRenderer:
    name = "libreoffice"
    version = "stage55-v1"

    def available(self) -> bool:
        return _find_soffice() is not None

    def render(self, source_path: Path, output_dir: Path, *, dpi: int) -> list[Path]:
        soffice = _find_soffice()
        if not soffice:
            raise RuntimeError("LibreOffice renderer is unavailable")
        output_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="lecturevault_pptx_") as tmp:
            tmp_dir = Path(tmp)
            completed = subprocess.run(
                [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(tmp_dir), str(source_path)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=180,
                check=False,
            )
            pdf = tmp_dir / f"{source_path.stem}.pdf"
            if completed.returncode != 0 or not pdf.exists():
                raise RuntimeError(
                    "LibreOffice PPTX conversion failed: "
                    + (completed.stderr.strip() or completed.stdout.strip() or f"exit={completed.returncode}")
                )
            rendered = PDFVisualRenderer(dpi=dpi).render(pdf, output_dir)
            # PDF renderer names files page_XXXX.png; normalize to slide_XXXX.png.
            paths: list[Path] = []
            for index, item in enumerate(rendered, start=1):
                target = output_dir / f"slide_{index:04d}.png"
                if item.image_path != target:
                    item.image_path.replace(target)
                paths.append(target)
            return paths


class PPTXVisualRenderer:
    def __init__(self, *, width_px: int = 1600, fallback_dpi: int = 160):
        self.width_px = int(width_px)
        self.fallback_dpi = int(fallback_dpi)
        self.inspector = PPTXVisualInspector()
        self.backends = (PowerPointCOMRenderer(), LibreOfficeRenderer())

    def render(self, source_path: Path, output_dir: Path) -> list[RenderedVisual]:
        inspected = self.inspector.inspect(source_path)
        errors: list[str] = []
        paths: list[Path] | None = None
        renderer_name = None
        for backend in self.backends:
            if not backend.available():
                continue
            try:
                if isinstance(backend, PowerPointCOMRenderer):
                    paths = backend.render(source_path, output_dir, width_px=self.width_px)
                else:
                    paths = backend.render(source_path, output_dir, dpi=self.fallback_dpi)
                renderer_name = f"{backend.name}/{backend.version}"
                break
            except Exception as exc:
                errors.append(f"{backend.name}: {exc}")
        if paths is None:
            raise RuntimeError(
                "No PPTX renderer succeeded. Install Microsoft PowerPoint (preferred) or LibreOffice. "
                + "; ".join(errors)
            )
        if len(paths) != len(inspected):
            raise RuntimeError(
                f"Rendered slide count mismatch: images={len(paths)} structure={len(inspected)}"
            )

        result: list[RenderedVisual] = []
        for index, (path, pair) in enumerate(zip(paths, inspected, strict=True), start=1):
            features, importance = pair
            with Image.open(path) as image:
                width, height = image.size
            result.append(
                RenderedVisual(
                    visual_id=f"S{index:04d}",
                    ordinal=index - 1,
                    locator={"slide": index},
                    image_path=path,
                    renderer=renderer_name or "unknown",
                    width_px=width,
                    height_px=height,
                    image_sha256=_sha256(path),
                    importance=importance,
                    features=features,
                )
            )
        return result
