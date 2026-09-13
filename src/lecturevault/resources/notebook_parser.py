from __future__ import annotations

import json

from .base import ResourceParser, extension, truncate_text
from .models import ParsedResourceData, ResourceBlockData, ResourceCandidate


class NotebookResourceParser(ResourceParser):
    name = "lecturevault-ipynb"
    version = "stage5-v1"

    def supports(self, candidate: ResourceCandidate) -> bool:
        return extension(candidate) == ".ipynb"

    def parse(self, candidate: ResourceCandidate, *, max_block_chars: int) -> ParsedResourceData:
        notebook = json.loads(candidate.source_path.read_text(encoding="utf-8"))
        blocks: list[ResourceBlockData] = []
        warnings: list[str] = []
        cells = notebook.get("cells", [])

        for cell_index, cell in enumerate(cells):
            cell_type = str(cell.get("cell_type", "unknown"))
            source = cell.get("source", [])
            text = "".join(source) if isinstance(source, list) else str(source or "")
            text, truncated = truncate_text(text, max_block_chars)
            if truncated:
                warnings.append(f"CELL_{cell_index}_TRUNCATED")
            if not text:
                continue
            block_type = {
                "markdown": "NOTEBOOK_MARKDOWN",
                "code": "NOTEBOOK_CODE",
                "raw": "NOTEBOOK_RAW",
            }.get(cell_type, "NOTEBOOK_CELL")
            blocks.append(
                ResourceBlockData(
                    block_id=f"C{cell_index:04d}",
                    ordinal=len(blocks),
                    block_type=block_type,
                    text=text,
                    locator={"cell_index": cell_index, "cell_type": cell_type},
                    metadata={
                        "execution_count": cell.get("execution_count"),
                        "output_count": len(cell.get("outputs", []) or []),
                    },
                )
            )

        return ParsedResourceData(
            parser_name=self.name,
            parser_version=self.version,
            metadata={
                "cell_count": len(cells),
                "nbformat": notebook.get("nbformat"),
                "kernel": ((notebook.get("metadata") or {}).get("kernelspec") or {}).get("name"),
            },
            blocks=tuple(blocks),
            warnings=tuple(warnings),
        )
