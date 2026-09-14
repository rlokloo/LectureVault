from datetime import date
from pathlib import Path

from lecturevault.config import CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.lexicon.router import LexiconRouter


def _lex_term(name, score, resource_pk, version_pk, resource_name):
    return {
        "canonical_term": name,
        "normalized_term": name.lower(),
        "term_type": "PHRASE",
        "score": score,
        "occurrence_count": 3,
        "resource_count": 1,
        "visual_support_count": 0,
        "aliases": [],
        "evidence": [{
            "source_type": "RESOURCE_BLOCK", "matched_text": name, "weight": 3.0,
            "resource_pk": resource_pk, "version_pk": version_pk,
            "resource_name": resource_name, "locator": {"slide": 1},
        }],
    }


def test_primary_binding_outranks_filename_week_heuristic(tmp_path: Path):
    db = tmp_path / "lv.sqlite3"; initialize_database(db); repo = LectureVaultRepository(db)
    cfg = CourseConfig(code="TSDA", slug="ts", term="2026F", name_ko="시계열", name_en="TS", professor_id="N", lectures_per_week=2, default_duration_min=120, total_weeks=15)
    course = repo.ensure_course(cfg)
    primary = repo.ensure_resource(course_pk=course.course_pk, resource_type="LECTURE_SLIDE", file_path_or_url=str(tmp_path / "primary.pptx"), file_name="W4_primary.pptx", mime_type=None, sha256="a"*64)
    other = repo.ensure_resource(course_pk=course.course_pk, resource_type="LECTURE_SLIDE", file_path_or_url=str(tmp_path / "other.pptx"), file_name="W1_other.pptx", mime_type=None, sha256="b"*64)
    pv = repo.create_resource_version(resource_pk=primary.resource_pk, sha256="a"*64, preserved_path=None, file_size=1, parser_name="p", parser_version="v", parse_status="PARSED", parsed_artifact_path=tmp_path / "p.json", warning_count=0, indexed_at="now")
    ov = repo.create_resource_version(resource_pk=other.resource_pk, sha256="b"*64, preserved_path=None, file_size=1, parser_name="p", parser_version="v", parse_status="PARSED", parsed_artifact_path=tmp_path / "o.json", warning_count=0, indexed_at="now")
    artifact = tmp_path / "lex.json"; artifact.write_text("{}")
    build = repo.upsert_course_lexicon_build(course_pk=course.course_pk, input_hash="c"*64, extractor_version="stage6-v1", artifact_path=artifact, term_count=2, alias_count=0, evidence_count=2, visual_analysis_count=0)
    repo.replace_course_lexicon_terms(build_pk=build.build_pk, course_pk=course.course_pk, terms=[
        _lex_term("Primary Resource Concept", 5.5, primary.resource_pk, pv.version_pk, "W4_primary.pptx"),
        _lex_term("Week One Concept", 9.0, other.resource_pk, ov.version_pk, "W1_other.pptx"),
    ])
    lecture, _ = repo.create_lecture(course_code="TSDA", term="2026F", lecture_sequence=1, lecture_date=date(2026, 9, 10))
    repo.upsert_lecture_resource_binding(lecture_pk=lecture.lecture_pk, resource_pk=primary.resource_pk, version_pk=pv.version_pk)

    selected = LexiconRouter(repository=repo, course_configs=[cfg]).select(course_code="TSDA", term="2026F", lecture_id=lecture.lecture_id, limit=2)
    assert selected[0].canonical_term == "Primary Resource Concept"
    assert any(reason.startswith("primary_resource=") for reason in selected[0].reasons)
