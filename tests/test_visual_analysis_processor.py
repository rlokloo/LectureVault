from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from lecturevault.config import CourseConfig, load_app_config, ensure_runtime_directories
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.visual.analysis_processor import VisualAnalysisProcessor


class FakeAnalyzer:
    provider = "openai"
    model = "gpt-5.6-terra"

    def __init__(self):
        self.calls = 0

    def analyze(self, **kwargs):
        self.calls += 1
        return ({
            "visual_type": "plot",
            "summary": "Visible decreasing bars.",
            "qualitative_observations": ["Bars decrease."],
            "labels": ["Lag"],
            "exact_values": [],
            "lecture_relevance": "Shows decay.",
            "uncertainty_notes": [],
        }, 200, 50, "req_fake")


def test_visual_analysis_processor_caches_and_writes_artifact(tmp_path: Path):
    (tmp_path / "config").mkdir()
    app_path = tmp_path / "config/app.yaml"
    app_path.write_text('''
app: {name: LectureVault, environment: test}
paths: {data_dir: data, courses_dir: courses, logs_dir: logs, db_path: data/lecturevault.sqlite3}
logging: {level: INFO, file_name: test.log}
visual_grounding:
  ai_min_importance: VISUAL_RELEVANT
  ai_model: gpt-5.6-terra
  prompt_version: stage55-visual-v1
  input_price_per_million_usd: 2.0
  output_price_per_million_usd: 12.0
''', encoding="utf-8")
    app = load_app_config(app_path)
    ensure_runtime_directories(app, [])
    initialize_database(app.paths.db_path)
    repo = LectureVaultRepository(app.paths.db_path)
    course = repo.ensure_course(CourseConfig(
        code="TSDA", slug="tsda", term="2026F", name_ko="시계열", name_en="TS",
        professor_id="N", lectures_per_week=2, default_duration_min=120, total_weeks=15,
    ))
    resource = repo.ensure_resource(
        course_pk=course.course_pk, resource_type="LECTURE_SLIDE", file_path_or_url="slides.pdf",
        file_name="slides.pdf", mime_type="application/pdf", sha256="a"*64, parse_status="PARSED",
    )
    version = repo.create_resource_version(
        resource_pk=resource.resource_pk, sha256="a"*64, preserved_path=None, file_size=1,
        parser_name="pdf", parser_version="1", parse_status="PARSED", parsed_artifact_path=None,
        warning_count=0, indexed_at=None,
    )
    repo.replace_resource_blocks(
        version_pk=version.version_pk, resource_pk=resource.resource_pk,
        blocks=[{"block_id":"P0001","ordinal":0,"block_type":"PDF_PAGE","locator":{"page":1},"text":"ACF plot","metadata":{}}],
    )
    img = tmp_path / "plot.png"
    Image.new("RGB", (800, 450), "white").save(img)
    visual = repo.replace_resource_visuals(
        version_pk=version.version_pk, resource_pk=resource.resource_pk,
        visuals=[{"visual_id":"P0001","ordinal":0,"locator":{"page":1},"image_path":img,
                  "image_sha256":"b"*64,"width_px":800,"height_px":450,
                  "importance":"VISUAL_RELEVANT","features":{},"renderer":"test","render_status":"RENDERED"}],
    )[0]

    fake = FakeAnalyzer()
    processor = VisualAnalysisProcessor(app_config=app, repository=repo, analyzer=fake)
    first = processor.analyze_resource(resource_pk=resource.resource_pk)
    assert fake.calls == 1
    assert first[0].reused is False
    analyses = repo.list_resource_visual_analyses(visual.visual_pk)
    assert len(analyses) == 1
    assert Path(analyses[0].output_path).exists()
    payload = json.loads(Path(analyses[0].output_path).read_text(encoding="utf-8"))
    assert payload["analysis"]["visual_type"] == "plot"

    second = processor.analyze_resource(resource_pk=resource.resource_pk)
    assert fake.calls == 1
    assert second[0].reused is True
