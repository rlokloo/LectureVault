from __future__ import annotations

from .base import ResourceParser, extension, truncate_text
from .models import ParsedResourceData, ResourceBlockData, ResourceCandidate


class PPTXResourceParser(ResourceParser):
    name = "python-pptx"
    version = "stage5-v1"

    def supports(self, candidate: ResourceCandidate) -> bool:
        return extension(candidate) == ".pptx"

    def parse(self, candidate: ResourceCandidate, *, max_block_chars: int) -> ParsedResourceData:
        from pptx import Presentation

        presentation = Presentation(candidate.source)
        blocks: list[ResourceBlockData] = []
        warnings: list[str] = []

        for slide_index, slide in enumerate(presentation.slides, start=1):
            parts: list[str] = []
            table_count = 0
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False):
                    text = str(getattr(shape, "text", "") or "").strip()
                    if text:
                        parts.append(text)
                if getattr(shape, "has_table", False):
                    table_count += 1
                    rows: list[str] = []
                    for row in shape.table.rows:
                        values = [cell.text.strip() for cell in row.cells]
                        rows.append("\t".join(values))
                    if rows:
                        parts.append("[TABLE]\n" + "\n".join(rows))
            text, truncated = truncate_text("\n\n".join(parts), max_block_chars)
            if truncated:
                warnings.append(f"SLIDE_{slide_index}_TRUNCATED")
            if not text:
                continue
            blocks.append(
                ResourceBlockData(
                    block_id=f"S{slide_index:04d}",
                    ordinal=len(blocks),
                    block_type="PPTX_SLIDE",
                    text=text,
                    locator={"slide": slide_index},
                    metadata={"table_count": table_count},
                )
            )

        return ParsedResourceData(
            parser_name=self.name,
            parser_version=self.version,
            metadata={
                "slide_count": len(presentation.slides),
                "text_slide_count": len(blocks),
            },
            blocks=tuple(blocks),
            warnings=tuple(warnings),
        )
