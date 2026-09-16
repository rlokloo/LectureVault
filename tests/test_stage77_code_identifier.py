from __future__ import annotations

from datetime import date
import json
from pathlib import Path
from types import SimpleNamespace

from lecturevault.config import (
    AmbiguityDetectionConfig,
    AmbiguityResolutionConfig,
    CourseConfig,
)
from lecturevault.db.connection import open_connection
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.transcript.ambiguity import TechnicalAmbiguityDetector
from lecturevault.transcript.code_identifier import extract_verified_code_identifiers
from lecturevault.transcript.resolver import AmbiguityResolutionProcessor, OpenAIAmbiguityResolver
from lecturevault.transcript.review import TranscriptReviewService


DETECTOR = "stage77-detector-v4"
GENERATOR = "stage77-candidates-v4"


def _course() -> CourseConfig:
    return CourseConfig(
        code="TSDA",
        slug="time_series_data_analysis",
        term="2026F",
        name_ko="시계열",
        name_en="Time Series",
        professor_id="N",
        lectures_per_week=2,
        default_duration_min=120,
        total_weeks=15,
        current_week=2,
    )


def _setup(tmp_path: Path, *, transcript: str, bind_notebook: bool = True):
    db = tmp_path / "lv.sqlite3"
    initialize_database(db)
    repo = LectureVaultRepository(db)
    cfg = _course()
    course = repo.ensure_course(cfg)
    lecture, _ = repo.create_lecture(
        course_code=cfg.code,
        term=cfg.term,
        lecture_sequence=1,
        lecture_date=date(2026, 9, 10),
    )
    raw = repo.replace_transcript_segments(
        lecture_pk=lecture.lecture_pk,
        transcript_level="RAW",
        segments=[{
            "segment_id": "C0004",
            "start_sec": 600.0,
            "end_sec": 810.0,
            "text": transcript,
            "language": "en",
        }],
    )[0]

    notebook = repo.ensure_resource(
        course_pk=course.course_pk,
        resource_type="LECTURE_ATTACHMENT",
        file_path_or_url=str(tmp_path / "week2.ipynb"),
        file_name="TimeSeries-Week2_Practice.ipynb",
        mime_type="application/x-ipynb+json",
        sha256="a" * 64,
    )
    version = repo.create_resource_version(
        resource_pk=notebook.resource_pk,
        sha256="a" * 64,
        preserved_path=None,
        file_size=100,
        parser_name="lecturevault-ipynb",
        parser_version="stage5-v1",
        parse_status="PARSED",
        parsed_artifact_path=tmp_path / "week2.json",
        warning_count=0,
        indexed_at="now",
    )
    blocks = repo.replace_resource_blocks(
        version_pk=version.version_pk,
        resource_pk=notebook.resource_pk,
        blocks=[
            {
                "block_id": "C0005",
                "ordinal": 0,
                "block_type": "NOTEBOOK_CODE",
                "locator": {"cell_index": 5, "cell_type": "code"},
                "text": (
                    "import yfinance as yf\n"
                    "aapl = yf.download('AAPL', start=start_date, end=end_date)\n"
                    "aapl = aapl.reset_index()\n"
                    "print(aapl[['Date', 'Close', 'Open']])\n"
                ),
                "metadata": {},
            },
            {
                "block_id": "C0009",
                "ordinal": 1,
                "block_type": "NOTEBOOK_CODE",
                "locator": {"cell_index": 9, "cell_type": "code"},
                "text": (
                    "plt.plot(aapl['Date'], aapl['Open'])\n"
                    "plt.title('AAPL Stock Open Price Over Time')\n"
                ),
                "metadata": {},
            },
            {
                "block_id": "C0010",
                "ordinal": 2,
                "block_type": "NOTEBOOK_CODE",
                "locator": {"cell_index": 10, "cell_type": "code"},
                "text": (
                    "adf_result = adfuller(series)\n"
                    "print('ADF', adf_result[0])\n"
                ),
                "metadata": {},
            },
        ],
    )
    if bind_notebook:
        repo.upsert_lecture_resource_binding(
            lecture_pk=lecture.lecture_pk,
            resource_pk=notebook.resource_pk,
            version_pk=version.version_pk,
        )

    # Stage 7 requires a Stage 6 build even when the code-identifier universe is
    # the only candidate family used in this fixture.
    artifact = tmp_path / "lexicon.json"
    artifact.write_text("{}", encoding="utf-8")
    repo.upsert_course_lexicon_build(
        course_pk=course.course_pk,
        input_hash="c" * 64,
        extractor_version="stage611-v3",
        artifact_path=artifact,
        term_count=0,
        alias_count=0,
        evidence_count=0,
        visual_analysis_count=0,
    )

    config = AmbiguityDetectionConfig(
        detector_version=DETECTOR,
        generator_version=GENERATOR,
    )
    detector = TechnicalAmbiguityDetector(
        repository=repo,
        course_configs=[cfg],
        config=config,
    )
    return repo, cfg, lecture, raw, notebook, version, blocks, detector, config


def test_stage77_extracts_only_bound_primary_notebook_code_identifiers(tmp_path: Path):
    repo, _, lecture, _, _, _, _, _, _ = _setup(
        tmp_path,
        transcript="We use date close and ADL before plotting open price.",
    )
    identifiers = extract_verified_code_identifiers(repo, lecture_pk=lecture.lecture_pk)
    surfaces = {item.surface for item in identifiers}
    assert "AAPL" in surfaces
    aapl = next(item for item in identifiers if item.surface == "AAPL")
    assert aapl.exact_evidence_count >= 2
    assert {"date", "close", "open"}.issubset(aapl.context_terms)
    assert all(item.block_type == "NOTEBOOK_CODE" for item in aapl.evidence)


def test_stage77_detects_repeated_aapl_to_adl_code_identifier_errors(tmp_path: Path):
    repo, _, lecture, raw, _, _, _, detector, _ = _setup(
        tmp_path,
        transcript=(
            "Here we have the ticker, date, close and ADL. "
            "Use date and close, ADL, then open price for the plot."
        ),
    )
    before = repo.list_transcript_segments(lecture_pk=lecture.lecture_pk, transcript_level="RAW")
    report = detector.detect(lecture_id=lecture.lecture_id)
    after = repo.list_transcript_segments(lecture_pk=lecture.lecture_pk, transcript_level="RAW")

    code = [item for item in report.ambiguities if item.ambiguity_family == "CODE_IDENTIFIER"]
    assert report.code_identifier_candidate_count >= 1
    assert report.code_identifier_detection_count == 2
    assert len(code) == 2
    assert [item.raw_text for item in code] == ["ADL", "ADL"]
    assert all(item.detection_method == "DETERMINISTIC_PRIMARY_CODE_IDENTIFIER_EDIT" for item in code)
    assert all(item.candidates[0].candidate_text == "AAPL" for item in code)
    assert all(item.candidates[0].candidate_source == "PRIMARY_RESOURCE" for item in code)
    assert all(item.candidates[0].eligible_for_auto_resolution for item in code)
    assert all("PRIMARY_RESOURCE" in item.candidates[0].evidence_types for item in code)
    assert [(x.segment_pk, x.text) for x in before] == [(x.segment_pk, x.text) for x in after]
    assert after[0].segment_pk == raw.segment_pk


def test_stage77_exact_aapl_is_protected(tmp_path: Path):
    _, _, lecture, _, _, _, _, detector, _ = _setup(
        tmp_path,
        transcript="Use date, close and AAPL, then plot the open price.",
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    assert report.code_identifier_detection_count == 0


def test_stage77_weak_context_does_not_promote_code_identifier(tmp_path: Path):
    _, _, lecture, _, _, _, _, detector, _ = _setup(
        tmp_path,
        transcript="The ADL test was mentioned during a general discussion.",
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    assert report.code_identifier_detection_count == 0


def test_stage77_unbound_notebook_does_not_enter_candidate_universe(tmp_path: Path):
    _, _, lecture, _, _, _, _, detector, _ = _setup(
        tmp_path,
        transcript="Use date, close and ADL, then plot the open price.",
        bind_notebook=False,
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    assert report.code_identifier_candidate_count == 0
    assert report.code_identifier_detection_count == 0


class _Responses:
    def __init__(self):
        self.calls = 0
        self.last_payload = None

    def create(self, **kwargs):
        self.calls += 1
        input_text = kwargs["input"][0]["content"][0]["text"]
        payload = json.loads(input_text.split("INPUT_JSON:\n", 1)[1])
        self.last_payload = payload
        decisions = []
        for row in payload["ambiguities"]:
            decisions.append({
                "ambiguity_pk": row["ambiguity_pk"],
                "judgment": "SUPPORTED_CORRECTION",
                "selected_candidate_pk": row["candidates"][0]["candidate_pk"],
                "current_lecture_support": "STRONG",
                "confidence": 0.995,
                "unverified_suggestion": None,
                "reason": "PRIMARY notebook code and local Date/Close/Open context identify AAPL.",
            })
        return SimpleNamespace(
            output_text=json.dumps({"decisions": decisions}),
            usage={"input_tokens": 900, "output_tokens": 120},
            id="req-stage77-fixture",
        )


def test_stage77_code_identifier_semantic_gate_can_auto_resolve_and_overlay(tmp_path: Path):
    repo, _, lecture, raw, _, _, _, detector, detection_config = _setup(
        tmp_path,
        transcript="Use date and close, ADL, then open price for the plot.",
    )
    detection = detector.detect(lecture_id=lecture.lecture_id)
    assert detection.code_identifier_detection_count == 1
    ambiguity = next(item for item in detection.ambiguities if item.ambiguity_family == "CODE_IDENTIFIER")
    assert ambiguity.candidates[0].eligible_for_auto_resolution is True

    responses = _Responses()
    resolution_config = AmbiguityResolutionConfig(
        resolver_version="stage77-resolver-v2",
        policy_version="stage77-code-aware-v2",
        prompt_version="stage77-semantic-resolution-v2",
    )
    backend = OpenAIAmbiguityResolver(
        config=resolution_config,
        cache_dir=tmp_path / "resolution_cache",
        client=SimpleNamespace(responses=responses),
    )
    processor = AmbiguityResolutionProcessor(
        repository=repo,
        detection_config=detection_config,
        resolution_config=resolution_config,
        resolver=backend,
    )
    report = processor.resolve(lecture_id=lecture.lecture_id)
    assert report.auto_resolved_count == 1
    assert report.decisions[0].resolution_status == "AUTO_RESOLVED"
    assert report.decisions[0].selected_candidate_text == "AAPL"
    assert report.decisions[0].auto_gate_passed is True
    assert responses.last_payload["ambiguities"][0]["ambiguity_family"] == "CODE_IDENTIFIER"
    assert any(
        ev["evidence_type"] == "PRIMARY_RESOURCE" and "yf.download('AAPL'" in ev["excerpt"]
        for ev in responses.last_payload["ambiguities"][0]["candidates"][0]["evidence"]
    )

    raw_after = repo.list_transcript_segments(lecture_pk=lecture.lecture_pk, transcript_level="RAW")[0]
    assert raw_after.text == raw.text
    view = TranscriptReviewService(
        repository=repo,
        detector_version=DETECTOR,
    ).resolved_view(lecture_id=lecture.lecture_id)
    assert "AAPL" in view.text
    assert "ADL" not in view.text


def test_stage77_code_identifier_auto_gate_requires_notebook_code_evidence(tmp_path: Path):
    repo, _, lecture, _, _, version, blocks, detector, detection_config = _setup(
        tmp_path,
        transcript="Use date and close, ADL, then open price for the plot.",
    )
    detection = detector.detect(lecture_id=lecture.lecture_id)
    ambiguity = next(item for item in detection.ambiguities if item.ambiguity_family == "CODE_IDENTIFIER")
    candidate = repo.list_ambiguity_candidates(ambiguity.ambiguity_pk)[0]

    # Replace the supporting block type after detection to simulate corrupted or
    # non-code provenance. The resolver must fail closed for AUTO.
    conn = open_connection(repo.db_path)
    try:
        conn.execute(
            "UPDATE resource_blocks SET block_type = 'SLIDE' WHERE version_pk = ?",
            (version.version_pk,),
        )
        conn.commit()
    finally:
        conn.close()

    responses = _Responses()
    resolution_config = AmbiguityResolutionConfig()
    backend = OpenAIAmbiguityResolver(
        config=resolution_config,
        cache_dir=tmp_path / "resolution_cache",
        client=SimpleNamespace(responses=responses),
    )
    processor = AmbiguityResolutionProcessor(
        repository=repo,
        detection_config=detection_config,
        resolution_config=resolution_config,
        resolver=backend,
    )
    report = processor.resolve(lecture_id=lecture.lecture_id)
    assert report.auto_resolved_count == 0
    assert report.review_required_count == 1
    assert "exact_primary_notebook_code_evidence_required" in report.decisions[0].auto_gate_reasons
    assert repo.get_current_ambiguity_resolution(ambiguity.ambiguity_pk).resolved_text is None
    assert candidate.candidate_text == "AAPL"



def test_stage77_context_beats_closer_unrelated_code_identifier(tmp_path: Path):
    _, _, lecture, _, _, _, _, detector, _ = _setup(
        tmp_path,
        transcript="Use date and close, ADL, then open price for the stock plot.",
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    code = [item for item in report.ambiguities if item.ambiguity_family == "CODE_IDENTIFIER"]
    assert len(code) == 1
    assert code[0].raw_text == "ADL"
    # ADF is edit-distance 1 from ADL while AAPL is farther away, but ADF has
    # no Date/Close/Open/stock context. Contextual PRIMARY evidence must win.
    assert code[0].candidates[0].candidate_text == "AAPL"
    assert all(item.candidate_text != "ADF" for item in code[0].candidates)


def test_stage77_auto_gate_requires_exact_candidate_surface_in_notebook_code(tmp_path: Path):
    repo, _, lecture, _, _, version, _, detector, detection_config = _setup(
        tmp_path,
        transcript="Use date and close, ADL, then open price for the stock plot.",
    )
    detection = detector.detect(lecture_id=lecture.lecture_id)
    ambiguity = next(item for item in detection.ambiguities if item.ambiguity_family == "CODE_IDENTIFIER")

    # Preserve NOTEBOOK_CODE provenance and related lowercase ``aapl`` context,
    # but remove every exact uppercase AAPL surface after detection. AUTO must
    # fail closed instead of treating a related code block as exact evidence.
    conn = open_connection(repo.db_path)
    try:
        conn.execute(
            "UPDATE resource_blocks SET text = REPLACE(text, 'AAPL', 'aapl') WHERE version_pk = ?",
            (version.version_pk,),
        )
        conn.commit()
    finally:
        conn.close()

    responses = _Responses()
    resolution_config = AmbiguityResolutionConfig()
    backend = OpenAIAmbiguityResolver(
        config=resolution_config,
        cache_dir=tmp_path / "resolution_cache",
        client=SimpleNamespace(responses=responses),
    )
    processor = AmbiguityResolutionProcessor(
        repository=repo,
        detection_config=detection_config,
        resolution_config=resolution_config,
        resolver=backend,
    )
    report = processor.resolve(lecture_id=lecture.lecture_id)
    assert report.auto_resolved_count == 0
    assert report.review_required_count == 1
    assert "exact_primary_notebook_code_evidence_required" in report.decisions[0].auto_gate_reasons
    assert repo.get_current_ambiguity_resolution(ambiguity.ambiguity_pk).resolved_text is None


def test_stage77_review_queue_exposes_code_identifier_family(tmp_path: Path):
    repo, _, lecture, _, _, _, _, detector, _ = _setup(
        tmp_path,
        transcript="Use date and close, ADL, then open price for the stock plot.",
    )
    detector.detect(lecture_id=lecture.lecture_id)
    queue = TranscriptReviewService(repository=repo, detector_version=DETECTOR).list_queue(
        lecture_id=lecture.lecture_id
    )
    assert len(queue) == 1
    assert queue[0].ambiguity_type == "ACRONYM"  # schema-v8 compatibility storage type
    assert queue[0].ambiguity_family == "CODE_IDENTIFIER"



def test_stage77_auto_gate_requires_resource_to_remain_current_primary(tmp_path: Path):
    repo, _, lecture, _, notebook, _, _, detector, detection_config = _setup(
        tmp_path,
        transcript="Use date and close, ADL, then open price for the stock plot.",
    )
    detection = detector.detect(lecture_id=lecture.lecture_id)
    ambiguity = next(item for item in detection.ambiguities if item.ambiguity_family == "CODE_IDENTIFIER")

    # Detection provenance is immutable audit history, but AUTO authority must be
    # rechecked against the *current* PRIMARY binding at resolution time.
    assert repo.delete_lecture_resource_binding(
        lecture_pk=lecture.lecture_pk,
        resource_pk=notebook.resource_pk,
    ) is True

    responses = _Responses()
    resolution_config = AmbiguityResolutionConfig()
    backend = OpenAIAmbiguityResolver(
        config=resolution_config,
        cache_dir=tmp_path / "resolution_cache",
        client=SimpleNamespace(responses=responses),
    )
    processor = AmbiguityResolutionProcessor(
        repository=repo,
        detection_config=detection_config,
        resolution_config=resolution_config,
        resolver=backend,
    )
    report = processor.resolve(lecture_id=lecture.lecture_id)
    assert report.auto_resolved_count == 0
    assert report.review_required_count == 1
    assert "exact_primary_notebook_code_evidence_required" in report.decisions[0].auto_gate_reasons
    assert repo.get_current_ambiguity_resolution(ambiguity.ambiguity_pk).resolved_text is None
