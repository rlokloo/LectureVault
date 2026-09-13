from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from .base import ResourceParser, extension, truncate_text
from .models import ParsedResourceData, ResourceBlockData, ResourceCandidate


def _stringify(value: Any) -> str:
    if value is None:
        return ""
    return str(value).replace("\n", " ").replace("\r", " ")


class CSVResourceParser(ResourceParser):
    name = "python-csv"
    version = "stage5-v1"

    def __init__(self, *, preview_rows: int, max_scan_rows: int):
        self.preview_rows = preview_rows
        self.max_scan_rows = max_scan_rows

    def supports(self, candidate: ResourceCandidate) -> bool:
        return extension(candidate) == ".csv"

    def parse(self, candidate: ResourceCandidate, *, max_block_chars: int) -> ParsedResourceData:
        path = Path(candidate.source)
        warnings: list[str] = []
        preview: list[list[str]] = []
        row_count = 0
        max_columns = 0
        header: list[str] = []
        exact = True

        with path.open("r", encoding="utf-8-sig", newline="", errors="replace") as handle:
            sample = handle.read(65536)
            handle.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
            except csv.Error:
                dialect = csv.excel
            reader = csv.reader(handle, dialect)
            for index, row in enumerate(reader):
                values = [_stringify(value) for value in row]
                if index == 0:
                    header = values
                row_count += 1
                max_columns = max(max_columns, len(values))
                if len(preview) < self.preview_rows:
                    preview.append(values)
                if row_count >= self.max_scan_rows:
                    next_row = next(reader, None)
                    if next_row is not None:
                        exact = False
                        warnings.append(f"ROW_SCAN_LIMIT_REACHED:{self.max_scan_rows}")
                    break

        schema_text = (
            f"data_rows={'=' if exact else '>='}{max(row_count - 1, 0)}\n"
            f"columns={max_columns}\n"
            f"header=" + "\t".join(header)
        )
        preview_text = "\n".join("\t".join(row) for row in preview)
        preview_text, truncated = truncate_text(preview_text, max_block_chars)
        if truncated:
            warnings.append("PREVIEW_TRUNCATED")

        blocks = [
            ResourceBlockData(
                block_id="SCHEMA",
                ordinal=0,
                block_type="TABLE_SCHEMA",
                text=schema_text,
                locator={"table": "csv"},
                metadata={"data_row_count": max(row_count - 1, 0), "row_count_exact": exact, "column_count": max_columns},
            )
        ]
        if preview_text:
            blocks.append(
                ResourceBlockData(
                    block_id="PREVIEW",
                    ordinal=1,
                    block_type="TABLE_PREVIEW",
                    text=preview_text,
                    locator={"rows": f"1-{len(preview)}"},
                    metadata={"preview_rows": len(preview)},
                )
            )
        return ParsedResourceData(
            parser_name=self.name,
            parser_version=self.version,
            metadata={"data_row_count": max(row_count - 1, 0), "row_count_exact": exact, "column_count": max_columns},
            blocks=tuple(blocks),
            warnings=tuple(warnings),
        )


class XLSXResourceParser(ResourceParser):
    name = "openpyxl"
    version = "stage5-v1"

    def __init__(self, *, preview_rows: int, max_scan_rows: int):
        self.preview_rows = preview_rows
        self.max_scan_rows = max_scan_rows

    def supports(self, candidate: ResourceCandidate) -> bool:
        return extension(candidate) == ".xlsx"

    def parse(self, candidate: ResourceCandidate, *, max_block_chars: int) -> ParsedResourceData:
        from openpyxl import load_workbook

        workbook = load_workbook(candidate.source, read_only=True, data_only=False)
        blocks: list[ResourceBlockData] = []
        warnings: list[str] = []
        sheet_meta: list[dict[str, Any]] = []
        try:
            for sheet_index, sheet in enumerate(workbook.worksheets):
                preview: list[list[str]] = []
                row_count = 0
                max_columns = 0
                header: list[str] = []
                exact = True
                iterator = sheet.iter_rows(values_only=True)
                for index, row in enumerate(iterator):
                    values = [_stringify(value) for value in row]
                    if index == 0:
                        header = values
                    row_count += 1
                    max_columns = max(max_columns, len(values))
                    if len(preview) < self.preview_rows:
                        preview.append(values)
                    if row_count >= self.max_scan_rows:
                        try:
                            next(iterator)
                        except StopIteration:
                            pass
                        else:
                            exact = False
                            warnings.append(f"SHEET_{sheet_index}_ROW_SCAN_LIMIT_REACHED:{self.max_scan_rows}")
                        break

                schema_text = (
                    f"sheet={sheet.title}\n"
                    f"data_rows={'=' if exact else '>='}{max(row_count - 1, 0)}\n"
                    f"columns={max_columns}\n"
                    f"header=" + "\t".join(header)
                )
                blocks.append(
                    ResourceBlockData(
                        block_id=f"S{sheet_index:03d}-SCHEMA",
                        ordinal=len(blocks),
                        block_type="TABLE_SCHEMA",
                        text=schema_text,
                        locator={"sheet": sheet.title},
                        metadata={"data_row_count": max(row_count - 1, 0), "row_count_exact": exact, "column_count": max_columns},
                    )
                )
                preview_text = "\n".join("\t".join(row) for row in preview)
                preview_text, truncated = truncate_text(preview_text, max_block_chars)
                if truncated:
                    warnings.append(f"SHEET_{sheet_index}_PREVIEW_TRUNCATED")
                if preview_text:
                    blocks.append(
                        ResourceBlockData(
                            block_id=f"S{sheet_index:03d}-PREVIEW",
                            ordinal=len(blocks),
                            block_type="TABLE_PREVIEW",
                            text=preview_text,
                            locator={"sheet": sheet.title, "rows": f"1-{len(preview)}"},
                            metadata={"preview_rows": len(preview)},
                        )
                    )
                sheet_meta.append({
                    "sheet": sheet.title,
                    "data_row_count": max(row_count - 1, 0),
                    "row_count_exact": exact,
                    "column_count": max_columns,
                })
        finally:
            workbook.close()

        return ParsedResourceData(
            parser_name=self.name,
            parser_version=self.version,
            metadata={"sheet_count": len(sheet_meta), "sheets": sheet_meta},
            blocks=tuple(blocks),
            warnings=tuple(warnings),
        )
