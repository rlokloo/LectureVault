from __future__ import annotations

import json
from pathlib import Path

from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
from pptx import Presentation
from docx import Document
from openpyxl import Workbook

from lecturevault.resources.models import ResourceCandidate
from lecturevault.resources.pdf_parser import PDFResourceParser
from lecturevault.resources.pptx_parser import PPTXResourceParser
from lecturevault.resources.notebook_parser import NotebookResourceParser
from lecturevault.resources.docx_parser import DOCXResourceParser
from lecturevault.resources.tabular_parser import CSVResourceParser, XLSXResourceParser


def _write_text_pdf(path: Path, text: str) -> None:
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({
        NameObject('/Type'): NameObject('/Font'),
        NameObject('/Subtype'): NameObject('/Type1'),
        NameObject('/BaseFont'): NameObject('/Helvetica'),
    })
    font_ref = writer._add_object(font)
    resources = DictionaryObject({
        NameObject('/Font'): DictionaryObject({NameObject('/F1'): font_ref})
    })
    page[NameObject('/Resources')] = resources
    stream = DecodedStreamObject()
    safe = text.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')
    stream.set_data(f"BT /F1 14 Tf 72 720 Td ({safe}) Tj ET".encode('latin-1'))
    page[NameObject('/Contents')] = writer._add_object(stream)
    with path.open('wb') as handle:
        writer.write(handle)


def _candidate(path: Path, resource_type: str = 'LECTURE_SLIDE') -> ResourceCandidate:
    return ResourceCandidate(
        resource_type=resource_type,
        source=str(path),
        display_name=path.name,
        mime_type=None,
    )


def test_pdf_parser_preserves_page_locator(tmp_path: Path):
    path = tmp_path / 'slides.pdf'
    _write_text_pdf(path, 'Weak stationarity and autocorrelation')
    parsed = PDFResourceParser().parse(_candidate(path), max_block_chars=20000)
    assert parsed.metadata['page_count'] == 1
    assert len(parsed.blocks) == 1
    assert parsed.blocks[0].locator == {'page': 1}
    assert 'stationarity' in parsed.blocks[0].text.lower()


def test_pptx_parser_preserves_slide_locator(tmp_path: Path):
    path = tmp_path / 'slides.pptx'
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    textbox = slide.shapes.add_textbox(10, 10, 300, 100)
    textbox.text = 'ARIMA and differencing'
    prs.save(path)
    parsed = PPTXResourceParser().parse(_candidate(path), max_block_chars=20000)
    assert len(parsed.blocks) == 1
    assert parsed.blocks[0].locator == {'slide': 1}
    assert 'ARIMA' in parsed.blocks[0].text


def test_notebook_parser_keeps_markdown_and_code(tmp_path: Path):
    path = tmp_path / 'lab.ipynb'
    path.write_text(json.dumps({
        'nbformat': 4,
        'nbformat_minor': 5,
        'metadata': {'kernelspec': {'name': 'python3'}},
        'cells': [
            {'cell_type': 'markdown', 'metadata': {}, 'source': ['# ADF test'], 'outputs': []},
            {'cell_type': 'code', 'metadata': {}, 'source': ['result = adfuller(x)'], 'outputs': [], 'execution_count': 1},
        ],
    }), encoding='utf-8')
    parsed = NotebookResourceParser().parse(_candidate(path, 'LAB_PRACTICE'), max_block_chars=20000)
    assert [b.block_type for b in parsed.blocks] == ['NOTEBOOK_MARKDOWN', 'NOTEBOOK_CODE']
    assert parsed.blocks[1].locator['cell_index'] == 1


def test_docx_parser_paragraph_and_table(tmp_path: Path):
    path = tmp_path / 'assignment.docx'
    doc = Document()
    doc.add_paragraph('Forecast the next 12 observations.')
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = 'metric'
    table.cell(0, 1).text = 'value'
    table.cell(1, 0).text = 'RMSE'
    table.cell(1, 1).text = '0.2'
    doc.save(path)
    parsed = DOCXResourceParser().parse(_candidate(path, 'ASSIGNMENT_DATA'), max_block_chars=20000)
    assert any(b.block_type == 'DOCX_PARAGRAPH' for b in parsed.blocks)
    assert any(b.block_type == 'DOCX_TABLE' for b in parsed.blocks)


def test_csv_parser_profiles_instead_of_dumping_all_rows(tmp_path: Path):
    path = tmp_path / 'data.csv'
    path.write_text('date,value\n2026-01-01,1\n2026-01-02,2\n2026-01-03,3\n', encoding='utf-8')
    parsed = CSVResourceParser(preview_rows=2, max_scan_rows=100).parse(
        _candidate(path, 'ASSIGNMENT_DATA'), max_block_chars=20000
    )
    assert parsed.metadata['data_row_count'] == 3
    assert parsed.blocks[0].block_type == 'TABLE_SCHEMA'
    assert parsed.blocks[1].metadata['preview_rows'] == 2


def test_xlsx_parser_profiles_each_sheet(tmp_path: Path):
    path = tmp_path / 'data.xlsx'
    wb = Workbook()
    ws = wb.active
    ws.title = 'train'
    ws.append(['date', 'value'])
    ws.append(['2026-01-01', 1])
    wb.save(path)
    parsed = XLSXResourceParser(preview_rows=5, max_scan_rows=100).parse(
        _candidate(path, 'ASSIGNMENT_DATA'), max_block_chars=20000
    )
    assert parsed.metadata['sheet_count'] == 1
    assert parsed.blocks[0].locator == {'sheet': 'train'}
    assert parsed.blocks[0].block_type == 'TABLE_SCHEMA'
