from pathlib import Path

from lecturevault.resources.scanner import scan_course_resources


def test_scanner_classifies_folders_and_reference_links(tmp_path: Path):
    root = tmp_path / 'course'
    for name in ['syllabus', 'lecture_slide', 'lab_practice', 'reference', 'assignment']:
        (root / 'resources' / name).mkdir(parents=True, exist_ok=True)
    (root / 'resources' / 'syllabus' / 'syllabus.pdf').write_bytes(b'%PDF-placeholder')
    (root / 'resources' / 'lecture_slide' / 'all.pptx').write_bytes(b'x')
    (root / 'resources' / 'lab_practice' / 'lab.ipynb').write_text('{}', encoding='utf-8')
    (root / 'resources' / 'assignment' / 'data.csv').write_text('x\n1\n', encoding='utf-8')
    (root / 'resources' / 'reference' / 'links.yaml').write_text(
        '- title: Statsmodels\n  url: https://www.statsmodels.org/\n', encoding='utf-8'
    )
    (root / 'resources' / 'reference' / 'ignore.exe').write_bytes(b'x')

    result = scan_course_resources(root)
    pairs = {(c.resource_type, c.display_name) for c in result.candidates}
    assert ('SYLLABUS', 'syllabus.pdf') in pairs
    assert ('LECTURE_SLIDE', 'all.pptx') in pairs
    assert ('LAB_PRACTICE', 'lab.ipynb') in pairs
    assert ('ASSIGNMENT_DATA', 'data.csv') in pairs
    assert any(c.resource_type == 'REFERENCE_LINK' and c.source == 'https://www.statsmodels.org/' for c in result.candidates)
    assert any('UNSUPPORTED_EXTENSION' in item for item in result.skipped)
