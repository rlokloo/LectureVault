from __future__ import annotations

from .base import ResourceParser, extension, truncate_text
from .models import ParsedResourceData, ResourceBlockData, ResourceCandidate


class PDFResourceParser(ResourceParser):
    name = "pypdf"
    version = "stage5-v1"

    def supports(self, candidate: ResourceCandidate) -> bool:
        return extension(candidate) == ".pdf"

    def parse(self, candidate: ResourceCandidate, *, max_block_chars: int) -> ParsedResourceData:
        from pypdf import PdfReader

        reader = PdfReader(candidate.source)
        warnings: list[str] = []
        blocks: list[ResourceBlockData] = []
        empty_pages = 0

        for index, page in enumerate(reader.pages, start=1):
            try:
                text = page.extract_text() or ""
            except Exception as exc:  # page-level resilience
                warnings.append(f"PAGE_{index}_EXTRACTION_FAILED:{type(exc).__name__}")
                continue
            text, truncated = truncate_text(text, max_block_chars)
            if truncated:
                warnings.append(f"PAGE_{index}_TRUNCATED")
            if not text:
                empty_pages += 1
                continue
            blocks.append(
                ResourceBlockData(
                    block_id=f"P{index:04d}",
                    ordinal=len(blocks),
                    block_type="PDF_PAGE",
                    text=text,
                    locator={"page": index},
                )
            )

        if empty_pages:
            warnings.append(f"EMPTY_TEXT_PAGES:{empty_pages}")

        metadata_obj = reader.metadata or {}
        metadata = {
            "page_count": len(reader.pages),
            "text_page_count": len(blocks),
            "title": str(getattr(metadata_obj, "title", "") or ""),
            "author": str(getattr(metadata_obj, "author", "") or ""),
        }
        return ParsedResourceData(
            parser_name=self.name,
            parser_version=self.version,
            metadata=metadata,
            blocks=tuple(blocks),
            warnings=tuple(warnings),
        )
