from __future__ import annotations

from .base import ResourceParser, extension, truncate_text
from .models import ParsedResourceData, ResourceBlockData, ResourceCandidate


class DOCXResourceParser(ResourceParser):
    name = "python-docx"
    version = "stage5-v1"

    def supports(self, candidate: ResourceCandidate) -> bool:
        return extension(candidate) == ".docx"

    def parse(self, candidate: ResourceCandidate, *, max_block_chars: int) -> ParsedResourceData:
        from docx import Document

        document = Document(candidate.source)
        blocks: list[ResourceBlockData] = []
        warnings: list[str] = []

        for paragraph_index, paragraph in enumerate(document.paragraphs):
            text, truncated = truncate_text(paragraph.text, max_block_chars)
            if truncated:
                warnings.append(f"PARAGRAPH_{paragraph_index}_TRUNCATED")
            if not text:
                continue
            blocks.append(
                ResourceBlockData(
                    block_id=f"P{paragraph_index:04d}",
                    ordinal=len(blocks),
                    block_type="DOCX_PARAGRAPH",
                    text=text,
                    locator={"paragraph": paragraph_index},
                    metadata={"style": paragraph.style.name if paragraph.style else None},
                )
            )

        for table_index, table in enumerate(document.tables):
            rows = ["\t".join(cell.text.strip() for cell in row.cells) for row in table.rows]
            text, truncated = truncate_text("\n".join(rows), max_block_chars)
            if truncated:
                warnings.append(f"TABLE_{table_index}_TRUNCATED")
            if not text:
                continue
            blocks.append(
                ResourceBlockData(
                    block_id=f"T{table_index:04d}",
                    ordinal=len(blocks),
                    block_type="DOCX_TABLE",
                    text=text,
                    locator={"table": table_index},
                    metadata={"row_count": len(table.rows), "column_count": len(table.columns)},
                )
            )

        return ParsedResourceData(
            parser_name=self.name,
            parser_version=self.version,
            metadata={"paragraph_count": len(document.paragraphs), "table_count": len(document.tables)},
            blocks=tuple(blocks),
            warnings=tuple(warnings),
        )
