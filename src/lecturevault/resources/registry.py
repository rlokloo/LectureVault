from __future__ import annotations

from lecturevault.config import ResourceIngestionConfig

from .base import ResourceParser
from .docx_parser import DOCXResourceParser
from .link_parser import LinkResourceParser
from .models import ResourceCandidate
from .notebook_parser import NotebookResourceParser
from .pdf_parser import PDFResourceParser
from .pptx_parser import PPTXResourceParser
from .tabular_parser import CSVResourceParser, XLSXResourceParser


class ResourceParserRegistry:
    def __init__(self, config: ResourceIngestionConfig):
        self.parsers: tuple[ResourceParser, ...] = (
            LinkResourceParser(),
            PDFResourceParser(),
            PPTXResourceParser(),
            NotebookResourceParser(),
            DOCXResourceParser(),
            CSVResourceParser(
                preview_rows=config.tabular_preview_rows,
                max_scan_rows=config.tabular_max_scan_rows,
            ),
            XLSXResourceParser(
                preview_rows=config.tabular_preview_rows,
                max_scan_rows=config.tabular_max_scan_rows,
            ),
        )

    def resolve(self, candidate: ResourceCandidate) -> ResourceParser | None:
        return next((parser for parser in self.parsers if parser.supports(candidate)), None)
