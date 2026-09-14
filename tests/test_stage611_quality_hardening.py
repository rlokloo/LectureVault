from __future__ import annotations

from dataclasses import replace
from datetime import date
import json
from pathlib import Path

import pytest

from lecturevault.config import load_app_config, load_courses_config, ConfigError
from lecturevault.db.models import CourseLexiconTerm
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.lexicon.acronyms import definition_candidates
from lecturevault.lexicon.extract import TechnicalTermExtractor
from lecturevault.lexicon.models import LexiconSource, KeywordSelection
from lecturevault.lexicon.processor import CourseLexiconProcessor
from lecturevault.lexicon.quality import STTTermQualityGate, morphology_family
from lecturevault.lexicon.router import LexiconRouter


def source(text, index=1, source_type="RESOURCE_BLOCK"):
    return LexiconSource(source_type=source_type, text=text, weight=1.0,
                         resource_pk=f"r{index}", version_pk=f"v{index}", block_pk=f"b{index}",
                         analysis_pk=f"a{index}" if source_type == "VISUAL_ANALYSIS" else None,
                         resource_type="LECTURE_SLIDE", resource_name=f"W1_{index}.pptx", locator={"slide": 1})


def term(name, kind="TERM", **kwargs):
    data = dict(term_pk="t", build_pk="b", course_pk="c", canonical_term=name,
                normalized_term=name.lower(), term_type=kind, score=8., occurrence_count=5,
                resource_count=3, visual_support_count=0, status="ACTIVE", created_at="now")
    data.update(kwargs)
    return CourseLexiconTerm(**data)


def make_project(tmp_path):
    config = tmp_path / "config"; config.mkdir()
    app_path = config / "app.yaml"
    app_path.write_text('''app: {name: LectureVault, environment: test}
paths: {data_dir: data, courses_dir: courses, logs_dir: logs, db_path: data/test.sqlite3}
logging: {level: INFO, file_name: test.log}
course_lexicon: {extractor_version: stage61-v1, min_occurrences: 1, min_score: 1.0, max_terms: 500}
''', encoding="utf-8")
    courses_path = config / "courses.yaml"
    courses_path.write_text('''courses:
  - code: TSDA
    slug: ts
    term: 2026F
    name_ko: 시계열
    name_en: Time Series
    professor_id: N
    lectures_per_week: 2
    default_duration_min: 120
    total_weeks: 15
''', encoding="utf-8")
    app = load_app_config(app_path); cfgs = load_courses_config(courses_path)
    initialize_database(app.paths.db_path)
    repo = LectureVaultRepository(app.paths.db_path); course = repo.ensure_course(cfgs[0])
    return app, cfgs, repo, course


def add_resource(repo, course, tmp_path, text, *, name="W1_original.pptx", sha="a", resource=None,
                 resource_type="LECTURE_SLIDE"):
    resource = resource or repo.ensure_resource(
        course_pk=course.course_pk, resource_type=resource_type, file_path_or_url=str(tmp_path / name),
        file_name=name, mime_type=None, sha256=sha * 64, parse_status="PARSED")
    version = repo.create_resource_version(
        resource_pk=resource.resource_pk, sha256=sha * 64, preserved_path=None, file_size=10,
        parser_name="test", parser_version="stage5-v1", parse_status="PARSED",
        parsed_artifact_path=None, warning_count=0, indexed_at=None)
    repo.replace_resource_blocks(resource_pk=resource.resource_pk, version_pk=version.version_pk, blocks=[{
        "block_id": "S0001", "ordinal": 0, "block_type": "PPTX_SLIDE", "locator": {"slide": 1},
        "text": text, "metadata": {},
    }])
    return resource, version


def lecture(repo):
    return repo.create_lecture(course_code="TSDA", term="2026F", lecture_sequence=1,
                               lecture_date=date(2026, 9, 10))[0]


def build(app, cfgs, repo):
    return CourseLexiconProcessor(app_config=app, repository=repo, courses=cfgs).build(course_code="TSDA", term="2026F")


def install_terms(repo, course, tmp_path, rows):
    artifact = tmp_path / "synthetic_lex.json"; artifact.write_text("{}", encoding="utf-8")
    b = repo.upsert_course_lexicon_build(course_pk=course.course_pk, input_hash="f"*64,
        extractor_version="stage611-v3", artifact_path=artifact, term_count=len(rows), alias_count=0,
        evidence_count=len(rows), visual_analysis_count=0)
    for row in rows:
        name = row["canonical_term"]
        row.setdefault("normalized_term", name.lower())
        row.setdefault("term_type", "PHRASE")
        row.setdefault("occurrence_count", 3); row.setdefault("resource_count", 1)
        row.setdefault("score", 8.0); row.setdefault("visual_support_count", 0)
        row.setdefault("aliases", []); row.setdefault("evidence", [])
    return repo.replace_course_lexicon_terms(course_pk=course.course_pk, build_pk=b.build_pk, terms=rows)


@pytest.mark.parametrize("name", ["ANALYSIS", "CLASS", "VALUES", "NEWWORD", "PLANNING"])
def test_ordinary_uppercase_not_proven_by_repetition_or_score(name):
    result = STTTermQualityGate().evaluate(term(name, "ACRONYM", score=999., occurrence_count=1000, resource_count=50))
    assert not result.eligible
    assert result.reasons == ("unverified_acronym_requires_context_or_review",)


@pytest.mark.parametrize("name", ["ARIMA", "ACF", "PACF", "OLS", "RMSE", "ADF"])
def test_domain_acronyms_need_no_invented_expansion(name):
    assert STTTermQualityGate().evaluate(term(name, "ACRONYM", occurrence_count=1, resource_count=1)).eligible


@pytest.mark.parametrize("name", ["ML", "LMS", "EOD"])
def test_ambiguous_standalone_acronyms_are_reviewable_not_blacklisted(name):
    assert not STTTermQualityGate().evaluate(term(name, "ACRONYM")).eligible
    assert STTTermQualityGate(reviewed_acronyms=[name]).evaluate(term(name, "ACRONYM")).eligible


@pytest.mark.parametrize("name", ["Australian", "Exponential", "Variations"])
def test_unreviewed_single_word_cannot_gain_eligibility_by_frequency(name):
    assert not STTTermQualityGate().evaluate(term(name, resource_count=20, occurrence_count=300)).eligible
    assert STTTermQualityGate(reviewed_terms=[name]).evaluate(term(name)).eligible


@pytest.mark.parametrize("name", ["parameters", "prediction", "estimation", "square root"])
def test_valid_general_statistical_terms_are_not_blanket_removed(name):
    assert STTTermQualityGate().evaluate(term(name)).eligible


@pytest.mark.parametrize("name", ["Any process", "s stock time series", "components Trend", "Part2 Autocorrelation"])
def test_malformed_phrases_rejected_with_audit_reason(name):
    result = STTTermQualityGate().evaluate(term(name, "PHRASE"))
    assert not result.eligible
    assert result.reasons == ("malformed_phrase",)


@pytest.mark.parametrize(("text", "short", "long"), [
    ("Double Exponential\nSmoothing (DES)", "DES", "Double Exponential Smoothing"),
    ("Triple Exponential Smoothing (TES)", "TES", "Triple Exponential Smoothing"),
    ("Autocorrelation Function (ACF)", "ACF", "Autocorrelation Function"),
    ("Partial Autocorrelation Function (PACF)", "PACF", "Partial Autocorrelation Function"),
    ("Mean Square Error (MSE)", "MSE", "Mean Square Error"),
    ("ACF (Autocorrelation Function)", "ACF", "Autocorrelation Function"),
    ("Modified Vector Transform (MVT)", "MVT", "Modified Vector Transform"),
])
def test_aligned_written_definitions(text, short, long):
    candidates = definition_candidates(text)
    assert any(d.short_form == short and d.long_form == long for d in candidates)


@pytest.mark.parametrize("text", ["Smoothing (DES)", "Smoothing (TES)", "Model (RMSE)",
                                   "Double Exponential\n\nSmoothing (DES)"])
def test_incomplete_or_cross_shape_long_form_not_guessed(text):
    assert definition_candidates(text)
    assert all(d.long_form is None for d in definition_candidates(text))


def test_smoothing_variants_do_not_collapse_and_alias_evidence_is_preserved():
    extractor = TechnicalTermExtractor(min_score=1., min_occurrences=1)
    terms = extractor.extract([source("Double Exponential\nSmoothing (DES). Triple Exponential Smoothing (TES). Smoothing (DES).")])
    des = next(t for t in terms if "DES" in t.aliases)
    tes = next(t for t in terms if "TES" in t.aliases)
    assert des.canonical_term == "Double Exponential Smoothing"
    assert tes.canonical_term == "Triple Exponential Smoothing"
    assert des is not tes
    assert not any(t.canonical_term.lower() == "smoothing" and t.aliases for t in terms)
    assert any("(DES)" in e.matched_text for e in des.evidence)
    assert any(row["status"] == "REJECTED" for row in extractor.alias_audit)


def test_conflicting_written_expansions_do_not_last_write_win():
    extractor = TechnicalTermExtractor(min_score=1., min_occurrences=1)
    terms = extractor.extract([source("Machine Learning (ML)."), source("Maximum Likelihood (ML).", 2)])
    assert not any("ML" in t.aliases for t in terms)
    assert any(t.canonical_term == "ML" for t in terms)
    assert sum(row["reason"] == "conflicting_long_forms" for row in extractor.alias_audit) == 2


def test_phrase_extraction_does_not_cross_boundaries():
    terms = TechnicalTermExtractor(min_score=1., min_occurrences=1).extract([
        source("Australian. time series. Gaussian, noise. linear\ntrend. Gaussian noise Gaussian noise.")])
    names = {t.normalized_term for t in terms}
    assert "australian time series" not in names
    assert "linear trend" not in names
    assert "gaussian noise" in names


def test_vision_cannot_create_new_terms_or_aliases():
    terms = TechnicalTermExtractor(min_score=1., min_occurrences=1).extract([
        source("Smoothing smoothing."), source("Double Exponential Smoothing (DES). Moonbeam Operator (MBO).", 2, "VISUAL_ANALYSIS")])
    assert not any("DES" in t.aliases or "MBO" in t.aliases for t in terms)
    assert not any("moonbeam" in t.normalized_term or t.canonical_term == "DES" for t in terms)


def test_reviewed_entity_is_extracted_only_when_actually_observed():
    terms = TechnicalTermExtractor(reviewed_terms=["Tesla", "MissingTerm"]).extract([source("Tesla")])
    assert any(t.canonical_term == "Tesla" for t in terms)
    assert not any(t.canonical_term == "MissingTerm" for t in terms)


def test_safe_morphology_and_no_substring_merging():
    assert morphology_family("residuals") == morphology_family("residual")
    for name in ["bias", "series", "analysis", "statistics", "least squares"]:
        assert morphology_family(name) == name
    assert morphology_family("linear trend") != morphology_family("linear trend model")
    assert morphology_family("time series") != morphology_family("timeseries")


def test_keyword_budget_is_canonical_first_and_zero_is_empty():
    selections = [KeywordSelection("t1", "Mean Square Error", ("MSE",), 8., 8., ()),
                  KeywordSelection("t2", "autocorrelation", (), 7., 7., ())]
    assert LexiconRouter.keyword_strings(selections, limit=2) == ("Mean Square Error", "autocorrelation")
    assert LexiconRouter.keyword_strings(selections, limit=3) == ("Mean Square Error", "autocorrelation", "MSE")
    assert LexiconRouter.keyword_strings(selections, limit=0) == ()
    assert LexiconRouter.keyword_strings(selections, limit=-1) == ()
    assert LexiconRouter.keyword_strings(selections, limit=3, include_aliases=False) == ("Mean Square Error", "autocorrelation")


def test_duplicate_hint_cannot_consume_two_slots():
    selections = [KeywordSelection("t1", "Residuals", ("residual",), 8., 8., ()),
                  KeywordSelection("t2", "Residual", (), 7., 7., ()),
                  KeywordSelection("t3", "variance", (), 6., 6., ())]
    assert LexiconRouter.keyword_strings(selections) == ("Residuals", "variance")


def test_legacy_bad_alias_does_not_affect_context_score_or_hints(tmp_path):
    app, cfgs, repo, course = make_project(tmp_path)
    install_terms(repo, course, tmp_path, [{"canonical_term": "Smoothing", "term_type": "TERM",
        "aliases": [{"alias": "DES", "normalized_alias": "des"}, {"alias": "TES", "normalized_alias": "tes"}],
        "evidence": [{"source_type": "RESOURCE_BLOCK", "matched_text": "Smoothing (DES). Smoothing (TES).", "weight": 3.}]}])
    router = LexiconRouter(repository=repo, course_configs=cfgs)
    selections = router.select(course_code="TSDA", term="2026F", query="DES")
    assert selections[0].aliases == ()
    assert "context_exact" not in selections[0].reasons
    assert LexiconRouter.keyword_strings(selections) == ("Smoothing",)
    assert all(not d["eligible"] for d in router.last_report["decisions"][0]["alias_decisions"])


def test_router_quality_rank_duplicate_and_zero_limit_are_distinct(tmp_path):
    app, cfgs, repo, course = make_project(tmp_path)
    install_terms(repo, course, tmp_path, [
        {"canonical_term": "Residual", "term_type": "TERM", "score": 10.},
        {"canonical_term": "Residuals", "term_type": "TERM", "score": 9.},
        {"canonical_term": "Variance", "term_type": "TERM", "score": 8.},
        {"canonical_term": "Any process"},
    ])
    router = LexiconRouter(repository=repo, course_configs=cfgs)
    selected = router.select(course_code="TSDA", term="2026F", limit=1)
    assert len(selected) == 1
    assert router.last_report["counts"] == {"SELECTED": 1, "DEDUPLICATED": 1, "RANK_LIMIT": 1, "REJECTED_QUALITY": 1}
    assert router.select(course_code="TSDA", term="2026F", limit=0) == []


def test_alias_requires_written_relation_not_just_cooccurrence():
    gate = STTTermQualityGate()
    assert not gate.validate_alias("Mean Square Error", "MSE", ["Mean Square Error discussed alongside MSE."]).eligible
    assert gate.validate_alias("Mean Square Error", "MSE", ["Mean Square Error (MSE)"]).eligible
    assert not gate.validate_alias("Smoothing", "DES", ["Double Exponential Smoothing (DES)"]).eligible


def test_pinned_old_version_and_same_hash_copy_preserve_primary(tmp_path):
    app, cfgs, repo, course = make_project(tmp_path)
    original, old = add_resource(repo, course, tmp_path, "Gaussian noise Gaussian noise.", name="W9_old.pptx", sha="a")
    _, latest = add_resource(repo, course, tmp_path, "White noise White noise.", resource=original, sha="b")
    duplicate, copied = add_resource(repo, course, tmp_path, "Gaussian noise Gaussian noise.", name="W8_copy.pptx", sha="a")
    lec = lecture(repo)
    repo.upsert_lecture_resource_binding(lecture_pk=lec.lecture_pk, resource_pk=original.resource_pk, version_pk=old.version_pk)
    result = build(app, cfgs, repo)
    payload = json.loads(result.artifact_path.read_text(encoding="utf-8"))
    assert {old.version_pk, latest.version_pk, copied.version_pk} <= {v["version_pk"] for v in payload["source_versions"]}
    assert payload["source_summary"]["independent_content_count"] == 2
    router = LexiconRouter(repository=repo, course_configs=cfgs)
    selected = router.select(course_code="TSDA", term="2026F", lecture_id=lec.lecture_id)
    gaussian = next(s for s in selected if s.canonical_term.lower() == "gaussian noise")
    white = next(s for s in selected if s.canonical_term.lower() == "white noise")
    assert gaussian.priority_tier[2] == 1
    assert white.priority_tier[2] == 0
    assert "primary_context=resource_only" in gaussian.reasons
    assert next(t for t in repo.list_course_lexicon_terms(course_pk=course.course_pk, build_pk=result.build_pk)
                if t.canonical_term.lower() == "gaussian noise").resource_count == 1
    assert "primary_identical_content" in gaussian.reasons
    assert not any("not_in_build" in w for w in router.last_report["warnings"])
    repo.delete_lecture_resource_binding(lecture_pk=lec.lecture_pk, resource_pk=original.resource_pk)
    assert not any(s.priority_tier[2] for s in router.select(course_code="TSDA", term="2026F", lecture_id=lec.lecture_id))
    assert repo.get_resource_version(old.version_pk) is not None
    assert repo.list_resource_blocks(version_pk=old.version_pk)


def test_transcript_exact_outranks_resource_only_primary_even_with_primary_binding(tmp_path):
    app, cfgs, repo, course = make_project(tmp_path)
    r, v = add_resource(repo, course, tmp_path, "Hidden Markov models")
    lec = lecture(repo)
    repo.upsert_lecture_resource_binding(lecture_pk=lec.lecture_pk, resource_pk=r.resource_pk, version_pk=v.version_pk)
    install_terms(repo, course, tmp_path, [
        {"canonical_term": "Hidden Markov models", "score": 50.0, "evidence": [{"source_type": "RESOURCE_BLOCK", "matched_text": "Hidden Markov models",
            "resource_pk": r.resource_pk, "version_pk": v.version_pk, "weight": 3.}]},
        {"canonical_term": "Least Squares", "score": 5.5},
    ])
    router = LexiconRouter(repository=repo, course_configs=cfgs)
    selected = router.select(course_code="TSDA", term="2026F", lecture_id=lec.lecture_id, query="Least Squares")
    assert [s.canonical_term for s in selected][:2] == ["Least Squares", "Hidden Markov models"]
    hidden = next(s for s in selected if s.canonical_term == "Hidden Markov models")
    least = next(s for s in selected if s.canonical_term == "Least Squares")
    assert hidden.priority_tier[0] == 0
    assert hidden.priority_tier[2] == 1
    assert least.priority_tier[0] == 2
    assert "primary_context=resource_only" in hidden.reasons


def test_primary_exact_is_tiebreak_within_same_exact_context_level(tmp_path):
    app, cfgs, repo, course = make_project(tmp_path)
    r, v = add_resource(repo, course, tmp_path, "Gaussian noise")
    lec = lecture(repo)
    repo.upsert_lecture_resource_binding(lecture_pk=lec.lecture_pk, resource_pk=r.resource_pk, version_pk=v.version_pk)
    install_terms(repo, course, tmp_path, [
        {"canonical_term": "Gaussian noise", "score": 5.5, "evidence": [{"source_type": "RESOURCE_BLOCK", "matched_text": "Gaussian noise",
            "resource_pk": r.resource_pk, "version_pk": v.version_pk, "weight": 3.}]},
        {"canonical_term": "White noise", "score": 1000.0},
    ])
    router = LexiconRouter(repository=repo, course_configs=cfgs)
    selected = router.select(
        course_code="TSDA", term="2026F", lecture_id=lec.lecture_id,
        query="Gaussian noise and White noise", limit=2,
    )
    assert [s.canonical_term for s in selected] == ["Gaussian noise", "White noise"]
    gaussian = selected[0]
    assert gaussian.priority_tier[:3] == (2, 1000, 1)
    assert "primary_context=exact" in gaussian.reasons


def test_overlap_strength_beats_primary_tiebreak_for_weak_generic_overlap(tmp_path):
    app, cfgs, repo, course = make_project(tmp_path)
    r, v = add_resource(repo, course, tmp_path, "Box Jenkins time series method")
    lec = lecture(repo)
    repo.upsert_lecture_resource_binding(lecture_pk=lec.lecture_pk, resource_pk=r.resource_pk, version_pk=v.version_pk)
    install_terms(repo, course, tmp_path, [
        {"canonical_term": "Box Jenkins time series method", "score": 50.0, "evidence": [{"source_type": "RESOURCE_BLOCK", "matched_text": "Box Jenkins time series method",
            "resource_pk": r.resource_pk, "version_pk": v.version_pk, "weight": 3.}]},
        {"canonical_term": "Time series regression", "score": 5.5},
    ])
    router = LexiconRouter(repository=repo, course_configs=cfgs)
    selected = router.select(
        course_code="TSDA", term="2026F", lecture_id=lec.lecture_id,
        query="today we study time series regression", limit=2,
    )
    assert [s.canonical_term for s in selected] == ["Time series regression", "Box Jenkins time series method"]
    box = selected[1]
    assert box.priority_tier[0] == 1
    assert box.priority_tier[1] < 1000
    assert box.priority_tier[2] == 1


def test_fingerprint_reuse_policy_change_old_build_and_raw_preservation(tmp_path, monkeypatch):
    app, cfgs, repo, course = make_project(tmp_path)
    r, v = add_resource(repo, course, tmp_path, "Mean Square Error (MSE). MSE.")
    raw = app.paths.data_dir / "transcripts" / "raw" / "test.txt"; raw.parent.mkdir(parents=True)
    raw.write_bytes(b"immutable raw transcript")
    first = build(app, cfgs, repo)
    assert first.extractor_version == "stage611-v3"  # YAML label is still stage61-v1.
    before = first.artifact_path.read_bytes()
    ids = {t.term_pk for t in repo.list_course_lexicon_terms(course_pk=course.course_pk, build_pk=first.build_pk)}
    assert build(app, cfgs, repo).build_pk == first.build_pk
    monkeypatch.setattr("lecturevault.lexicon.quality.QUALITY_POLICY_VERSION", "test-policy-next")
    second = build(app, cfgs, repo)
    assert not second.reused and second.input_hash != first.input_hash
    assert repo.get_latest_course_lexicon_build(course.course_pk).build_pk == second.build_pk
    assert first.artifact_path.read_bytes() == before
    assert ids == {t.term_pk for t in repo.list_course_lexicon_terms(course_pk=course.course_pk, build_pk=first.build_pk)}
    assert raw.read_bytes() == b"immutable raw transcript"
    assert repo.get_resource_version(v.version_pk) is not None


def test_extractor_implementation_version_in_fingerprint(tmp_path, monkeypatch):
    app, cfgs, repo, course = make_project(tmp_path)
    add_resource(repo, course, tmp_path, "Gaussian noise Gaussian noise.")
    first = build(app, cfgs, repo)
    monkeypatch.setattr("lecturevault.lexicon.processor.EXTRACTOR_IMPLEMENTATION_VERSION", "stage611-test-next")
    second = build(app, cfgs, repo)
    assert first.input_hash != second.input_hash
    assert second.extractor_version == "stage611-test-next"


def test_force_retains_prior_lexicon_term_ids_and_artifact(tmp_path):
    app, cfgs, repo, course = make_project(tmp_path)
    add_resource(repo, course, tmp_path, "Gaussian noise Gaussian noise.")
    first = build(app, cfgs, repo); before = first.artifact_path.read_bytes()
    ids = {t.term_pk for t in repo.list_course_lexicon_terms(course_pk=course.course_pk, build_pk=first.build_pk)}
    processor = CourseLexiconProcessor(app_config=app, repository=repo, courses=cfgs)
    forced = processor.build(course_code="TSDA", term="2026F", force=True)
    assert forced.build_pk != first.build_pk and forced.artifact_path != first.artifact_path
    assert first.artifact_path.read_bytes() == before
    assert ids == {t.term_pk for t in repo.list_course_lexicon_terms(course_pk=course.course_pk, build_pk=first.build_pk)}


def test_config_review_is_course_scoped_and_validated(tmp_path):
    app, cfgs, repo, course = make_project(tmp_path)
    path = tmp_path / "config" / "courses.yaml"
    path.write_text(path.read_text(encoding="utf-8")+"    stt_lexicon:\n      reviewed_terms: [Australian]\n      reviewed_acronyms: [LMS]\n      blocked_terms: [Any process]\n", encoding="utf-8")
    config = load_courses_config(path)[0]
    assert config.stt_reviewed_terms == ("Australian",)
    assert config.stt_reviewed_acronyms == ("LMS",)
    assert cfgs[0].stt_reviewed_terms == ()
    path.write_text(path.read_text(encoding="utf-8").replace("reviewed_acronyms: [LMS]", "reviewed_acronyms: LMS"), encoding="utf-8")
    with pytest.raises(ConfigError, match="list"):
        load_courses_config(path)


def test_cli_audit_export_counts_emitted_and_never_overwrites(tmp_path, capsys):
    from lecturevault.app import main
    app, cfgs, repo, course = make_project(tmp_path)
    add_resource(repo, course, tmp_path, "Mean Square Error (MSE). MSE. Gaussian noise Gaussian noise.")
    build(app, cfgs, repo)
    output = tmp_path / "audit.json"
    args = ["--config", str(tmp_path / "config/app.yaml"), "--courses", str(tmp_path / "config/courses.yaml"),
            "lexicon-keywords", "--course", "TSDA", "--term", "2026F", "--limit", "1", "--keyword-limit", "3",
            "--audit", "--audit-json", str(output)]
    assert main(args) == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["selection_count"] == 1
    assert payload["keyword_count"] == len(payload["emissions"])
    assert payload["emitted_canonical_count"] + payload["emitted_alias_count"] == payload["keyword_count"]
    stdout = capsys.readouterr().out
    assert "primary_binding_count=0" in stdout
    assert "routing_policy_version=stage612-context-primary-v1" in stdout
    before = output.read_bytes()
    assert main(args) != 0
    assert output.read_bytes() == before


def test_reusing_prior_settings_reactivates_that_build(tmp_path):
    app, cfgs, repo, course = make_project(tmp_path)
    add_resource(repo, course, tmp_path, "Gaussian noise Gaussian noise. Australian Australian.")
    first = build(app, cfgs, repo)
    changed_cfgs = [replace(cfgs[0], stt_reviewed_terms=("Australian",))]
    second = build(app, changed_cfgs, repo)
    assert second.build_pk != first.build_pk
    reused = build(app, cfgs, repo)
    assert reused.reused and reused.build_pk == first.build_pk
    assert repo.get_latest_course_lexicon_build(course.course_pk).build_pk == first.build_pk
    assert second.artifact_path.exists()


def test_long_definition_not_clipped_to_six_words():
    text = "Alpha Beta Gamma Delta Epsilon Zeta Transform (ABGDEZT)"
    terms = TechnicalTermExtractor(min_score=1., min_occurrences=1).extract([source(text)])
    long_form = next(t for t in terms if "ABGDEZT" in t.aliases)
    assert long_form.canonical_term == "Alpha Beta Gamma Delta Epsilon Zeta Transform"


def test_new_domain_alias_works_without_standalone_allowlist(tmp_path):
    app, cfgs, repo, course = make_project(tmp_path)
    add_resource(repo, course, tmp_path, "Modified Vector Transform (MVT).")
    build(app, cfgs, repo)
    router = LexiconRouter(repository=repo, course_configs=cfgs)
    selected = router.select(course_code="TSDA", term="2026F")
    item = next(s for s in selected if "MVT" in s.aliases)
    assert item.canonical_term == "Modified Vector Transform"
    assert len(item.reasons) == len(set(item.reasons))


def test_blocked_policy_overrides_review_and_visual_only_support_never_qualifies():
    gate = STTTermQualityGate(reviewed_terms=["Australian"], blocked_terms=["Australian"])
    assert not gate.evaluate(term("Australian")).eligible
    assert not STTTermQualityGate(reviewed_terms=["Tesla"]).evaluate(term("Tesla", resource_count=0)).eligible
    assert not STTTermQualityGate().evaluate(term("ARIMA", "ACRONYM", status="REJECTED")).eligible


def test_active_head_refuses_unrecognized_metadata(tmp_path):
    from lecturevault.lexicon.cache_head import head_path, activate_build
    path = tmp_path / "lex.json"; path.write_text("{}", encoding="utf-8")
    head = head_path(path, "c"); head.write_text('{"user_note": "keep this"}', encoding="utf-8")
    before = head.read_bytes()
    with pytest.raises(RuntimeError, match="preserved"):
        activate_build(artifact_path=path, course_pk="c", build_pk="b")
    assert head.read_bytes() == before


def test_missing_cached_artifact_recovers_without_deleting_prior_database_terms(tmp_path):
    app, cfgs, repo, course = make_project(tmp_path)
    add_resource(repo, course, tmp_path, "Gaussian noise Gaussian noise.")
    first = build(app, cfgs, repo)
    terms_before = repo.list_course_lexicon_terms(course_pk=course.course_pk, build_pk=first.build_pk)
    first.artifact_path.unlink()
    recovered = build(app, cfgs, repo)
    assert recovered.build_pk != first.build_pk
    assert recovered.artifact_path.exists()
    assert repo.list_course_lexicon_terms(course_pk=course.course_pk, build_pk=first.build_pk) == terms_before
    reused = build(app, cfgs, repo)
    assert reused.reused and reused.build_pk == recovered.build_pk


@pytest.mark.parametrize("name", [
    "both point forecast", "make both point forecast", "compute descriptive statistics",
    "write Python function", "perform data analysis", "implement matrix multiplication",
])
def test_instruction_or_sentence_leading_fragments_are_not_stt_hints(name):
    result = STTTermQualityGate().evaluate(
        term(name, "PHRASE", score=999., occurrence_count=50, resource_count=5)
    )
    assert not result.eligible
    assert result.reasons == ("malformed_phrase",)


def test_sparse_pdf_layout_recovers_des_tes_without_crossing_bullets():
    text = (
        "○\n \nDouble\n \nExponential\n \nSmoothing\n \n(DES)\n \n"
        "○\n \nTriple\n \nExponential\n \nSmoothing\n \n(TES)\n \n○"
    )
    candidates = definition_candidates(text)
    assert any(
        d.short_form == "DES"
        and d.long_form == "Double Exponential Smoothing"
        and d.reason == "aligned_sparse_layout_definition"
        for d in candidates
    )
    assert any(
        d.short_form == "TES"
        and d.long_form == "Triple Exponential Smoothing"
        and d.reason == "aligned_sparse_layout_definition"
        for d in candidates
    )
    # A single ordinary blank line remains a hard boundary: no generic cross-shape guess.
    rejected = definition_candidates("Double Exponential\n\nSmoothing (DES)")
    assert rejected and all(d.long_form is None for d in rejected)


def test_sparse_pdf_aliases_attach_to_specific_smoothing_long_forms():
    text = (
        "○\n \nDouble\n \nExponential\n \nSmoothing\n \n(DES)\n \n"
        "○\n \nTriple\n \nExponential\n \nSmoothing\n \n(TES)\n \n○"
    )
    extractor = TechnicalTermExtractor(min_score=1., min_occurrences=1)
    terms = extractor.extract([source(text)])
    des = next(t for t in terms if "DES" in t.aliases)
    tes = next(t for t in terms if "TES" in t.aliases)
    assert des.canonical_term == "Double Exponential Smoothing"
    assert tes.canonical_term == "Triple Exponential Smoothing"
    assert not any(
        t.canonical_term.lower() == "smoothing" and ({"DES", "TES"} & set(t.aliases))
        for t in terms
    )


def test_router_suppresses_same_evidence_suffix_and_prefix_duplicates(tmp_path):
    app, cfgs, repo, course = make_project(tmp_path)
    resource, version = add_resource(
        repo,
        course,
        tmp_path,
        "Example - Binary Variable Models. Time series forecasting models.",
        name="W2_terms.pptx",
        sha="d",
    )
    block = repo.list_resource_blocks(version_pk=version.version_pk)[0]

    def evidence(matched):
        return [{
            "source_type": "RESOURCE_BLOCK",
            "matched_text": matched,
            "weight": 3.0,
            "resource_pk": resource.resource_pk,
            "version_pk": version.version_pk,
            "block_pk": block.block_pk,
            "resource_type": "LECTURE_SLIDE",
            "resource_name": resource.file_name,
            "locator": {"slide": 1},
        }]

    install_terms(repo, course, tmp_path, [
        {
            "canonical_term": "Variable Models",
            "score": 20.,
            "occurrence_count": 3,
            "resource_count": 1,
            "evidence": evidence("Variable Models"),
        },
        {
            "canonical_term": "Binary Variable Models",
            "score": 8.,
            "occurrence_count": 3,
            "resource_count": 1,
            "evidence": evidence("Binary Variable Models"),
        },
        {
            "canonical_term": "Time series forecasting",
            "score": 12.,
            "occurrence_count": 2,
            "resource_count": 1,
            "evidence": evidence("Time series forecasting"),
        },
        {
            "canonical_term": "Time series forecasting models",
            "score": 9.,
            "occurrence_count": 2,
            "resource_count": 1,
            "evidence": evidence("Time series forecasting models"),
        },
    ])
    router = LexiconRouter(repository=repo, course_configs=cfgs)
    selected = router.select(course_code="TSDA", term="2026F", limit=10)
    names = {item.canonical_term for item in selected}
    assert "Variable Models" not in names
    assert "Binary Variable Models" in names
    assert "Time series forecasting" in names
    assert "Time series forecasting models" not in names
    decisions = {row["canonical"]: row for row in router.last_report["decisions"]}
    assert decisions["Variable Models"]["status"] == "DEDUPLICATED"
    assert decisions["Variable Models"]["dedup_reason"] == "same_evidence_subphrase"
    assert decisions["Time series forecasting models"]["status"] == "DEDUPLICATED"


def test_router_keeps_shorter_phrase_when_it_has_independent_evidence(tmp_path):
    app, cfgs, repo, course = make_project(tmp_path)
    r1, v1 = add_resource(
        repo, course, tmp_path, "Least Squares Estimation", name="W1_a.pptx", sha="e"
    )
    r2, v2 = add_resource(
        repo, course, tmp_path, "Least Squares", name="W1_b.pptx", sha="f"
    )
    b1 = repo.list_resource_blocks(version_pk=v1.version_pk)[0]
    b2 = repo.list_resource_blocks(version_pk=v2.version_pk)[0]
    short_ev = [
        {
            "source_type": "RESOURCE_BLOCK",
            "matched_text": "Least Squares",
            "weight": 3.0,
            "resource_pk": r1.resource_pk,
            "version_pk": v1.version_pk,
            "block_pk": b1.block_pk,
            "resource_type": "LECTURE_SLIDE",
            "resource_name": r1.file_name,
            "locator": {"slide": 1},
        },
        {
            "source_type": "RESOURCE_BLOCK",
            "matched_text": "Least Squares",
            "weight": 3.0,
            "resource_pk": r2.resource_pk,
            "version_pk": v2.version_pk,
            "block_pk": b2.block_pk,
            "resource_type": "LECTURE_SLIDE",
            "resource_name": r2.file_name,
            "locator": {"slide": 1},
        },
    ]
    long_ev = [short_ev[0]]
    install_terms(repo, course, tmp_path, [
        {
            "canonical_term": "Least Squares",
            "score": 10.,
            "occurrence_count": 3,
            "resource_count": 2,
            "evidence": short_ev,
        },
        {
            "canonical_term": "Least Squares Estimation",
            "score": 9.,
            "occurrence_count": 2,
            "resource_count": 1,
            "evidence": long_ev,
        },
    ])
    router = LexiconRouter(repository=repo, course_configs=cfgs)
    names = {
        item.canonical_term
        for item in router.select(course_code="TSDA", term="2026F", limit=10)
    }
    assert {"Least Squares", "Least Squares Estimation"} <= names


def test_subphrase_dedup_does_not_override_exact_transcript_context(tmp_path):
    app, cfgs, repo, course = make_project(tmp_path)
    resource, version = add_resource(
        repo, course, tmp_path, "Example - Binary Variable Models", name="W2_terms.pptx", sha="g"
    )
    block = repo.list_resource_blocks(version_pk=version.version_pk)[0]
    base_ev = [{
        "source_type": "RESOURCE_BLOCK",
        "matched_text": "Binary Variable Models",
        "weight": 3.0,
        "resource_pk": resource.resource_pk,
        "version_pk": version.version_pk,
        "block_pk": block.block_pk,
        "resource_type": "LECTURE_SLIDE",
        "resource_name": resource.file_name,
        "locator": {"slide": 1},
    }]
    install_terms(repo, course, tmp_path, [
        {
            "canonical_term": "Variable Models",
            "score": 8.,
            "occurrence_count": 3,
            "resource_count": 1,
            "evidence": base_ev,
        },
        {
            "canonical_term": "Binary Variable Models",
            "score": 8.,
            "occurrence_count": 3,
            "resource_count": 1,
            "evidence": base_ev,
        },
    ])
    router = LexiconRouter(repository=repo, course_configs=cfgs)
    selected = router.select(
        course_code="TSDA", term="2026F", query="we now discuss variable models", limit=10
    )
    names = {item.canonical_term for item in selected}
    assert "Variable Models" in names
    assert "Binary Variable Models" not in names
    decisions = {row["canonical"]: row for row in router.last_report["decisions"]}
    assert decisions["Binary Variable Models"]["dedup_reason"] == "same_evidence_subphrase"

# --- Stage 6.1.1 v3 finishing regressions ---

def test_presentation_example_prefix_normalizes_to_technical_term():
    terms = TechnicalTermExtractor(min_score=1., min_occurrences=1).extract([
        source("Example-Trigonometric Models. Example-Trigonometric Models.")
    ])
    names = {t.canonical_term for t in terms}
    assert "Trigonometric Models" in names
    assert "Example-Trigonometric Models" not in names


def test_same_evidence_tie_prefers_full_model_head(tmp_path):
    app, cfgs, repo, course = make_project(tmp_path)
    resource, version = add_resource(
        repo, course, tmp_path, "No Trend Model", name="W4_models.pptx", sha="v3a"
    )
    block = repo.list_resource_blocks(version_pk=version.version_pk)[0]
    base_ev = [{
        "source_type": "RESOURCE_BLOCK",
        "matched_text": "No Trend Model",
        "weight": 3.0,
        "resource_pk": resource.resource_pk,
        "version_pk": version.version_pk,
        "block_pk": block.block_pk,
        "resource_type": "LECTURE_SLIDE",
        "resource_name": resource.file_name,
        "locator": {"slide": 1},
    }]
    install_terms(repo, course, tmp_path, [
        {"canonical_term": "No Trend", "score": 8., "occurrence_count": 2,
         "resource_count": 1, "evidence": base_ev},
        {"canonical_term": "No Trend Model", "score": 8., "occurrence_count": 2,
         "resource_count": 1, "evidence": base_ev},
    ])
    router = LexiconRouter(repository=repo, course_configs=cfgs)
    names = {s.canonical_term for s in router.select(course_code="TSDA", term="2026F", limit=10)}
    assert "No Trend Model" in names
    assert "No Trend" not in names
    decisions = {row["canonical"]: row for row in router.last_report["decisions"]}
    assert decisions["No Trend"]["status"] == "DEDUPLICATED"
    assert decisions["No Trend"]["duplicate_of"] == next(
        row["term_pk"] for row in router.last_report["decisions"] if row["canonical"] == "No Trend Model"
    )


def test_semantic_tie_break_still_respects_stronger_context_for_short_term(tmp_path):
    app, cfgs, repo, course = make_project(tmp_path)
    resource, version = add_resource(
        repo, course, tmp_path, "No Trend Model", name="W4_models.pptx", sha="v3b"
    )
    block = repo.list_resource_blocks(version_pk=version.version_pk)[0]
    base_ev = [{
        "source_type": "RESOURCE_BLOCK", "matched_text": "No Trend Model", "weight": 3.0,
        "resource_pk": resource.resource_pk, "version_pk": version.version_pk,
        "block_pk": block.block_pk, "resource_type": "LECTURE_SLIDE",
        "resource_name": resource.file_name, "locator": {"slide": 1},
    }]
    install_terms(repo, course, tmp_path, [
        {"canonical_term": "No Trend", "score": 8., "occurrence_count": 2,
         "resource_count": 1, "evidence": base_ev},
        {"canonical_term": "No Trend Model", "score": 8., "occurrence_count": 2,
         "resource_count": 1, "evidence": base_ev},
    ])
    router = LexiconRouter(repository=repo, course_configs=cfgs)
    names = {s.canonical_term for s in router.select(
        course_code="TSDA", term="2026F", query="today we compare no trend assumptions", limit=10
    )}
    assert "No Trend" in names
    assert "No Trend Model" not in names


def test_generic_assignment_phrase_loses_week_boost_without_being_deleted(tmp_path):
    app, cfgs, repo, course = make_project(tmp_path)
    assignment, av = add_resource(
        repo, course, tmp_path, "Write a Python function", name="W1_Assignment.ipynb",
        resource_type="ASSIGNMENT", sha="v3c"
    )
    slide, sv = add_resource(
        repo, course, tmp_path, "Prediction interval", name="W4_Lecture.pptx",
        resource_type="LECTURE_SLIDE", sha="v3d"
    )
    ab = repo.list_resource_blocks(version_pk=av.version_pk)[0]
    sb = repo.list_resource_blocks(version_pk=sv.version_pk)[0]
    install_terms(repo, course, tmp_path, [
        {
            "canonical_term": "Python function", "score": 5.5, "occurrence_count": 3,
            "resource_count": 1, "evidence": [{
                "source_type": "RESOURCE_BLOCK", "matched_text": "Python function", "weight": 1.7,
                "resource_pk": assignment.resource_pk, "version_pk": av.version_pk,
                "block_pk": ab.block_pk, "resource_type": "ASSIGNMENT",
                "resource_name": assignment.file_name, "locator": {"cell_index": 1},
            }],
        },
        {
            "canonical_term": "Prediction interval", "score": 8., "occurrence_count": 3,
            "resource_count": 1, "evidence": [{
                "source_type": "RESOURCE_BLOCK", "matched_text": "Prediction interval", "weight": 3.0,
                "resource_pk": slide.resource_pk, "version_pk": sv.version_pk,
                "block_pk": sb.block_pk, "resource_type": "LECTURE_SLIDE",
                "resource_name": slide.file_name, "locator": {"slide": 1},
            }],
        },
    ])
    lec = lecture(repo)
    router = LexiconRouter(repository=repo, course_configs=cfgs)
    selected = router.select(course_code="TSDA", term="2026F", lecture_id=lec.lecture_id,
                             query="python prediction", limit=10)
    assert [s.canonical_term for s in selected][:2] == ["Prediction interval", "Python function"]
    python_item = next(s for s in selected if s.canonical_term == "Python function")
    assert "instructional_source_penalty=-2.00" in python_item.reasons
    assert "week_hint_suppressed=instructional_source" in python_item.reasons
    assert python_item.priority_tier[3] == 0


def test_generic_assignment_penalty_is_bypassed_by_exact_query(tmp_path):
    app, cfgs, repo, course = make_project(tmp_path)
    assignment, av = add_resource(
        repo, course, tmp_path, "Write a Python function", name="W1_Assignment.ipynb",
        resource_type="ASSIGNMENT", sha="v3e"
    )
    ab = repo.list_resource_blocks(version_pk=av.version_pk)[0]
    install_terms(repo, course, tmp_path, [{
        "canonical_term": "Python function", "score": 5.5, "occurrence_count": 3,
        "resource_count": 1, "evidence": [{
            "source_type": "RESOURCE_BLOCK", "matched_text": "Python function", "weight": 1.7,
            "resource_pk": assignment.resource_pk, "version_pk": av.version_pk,
            "block_pk": ab.block_pk, "resource_type": "ASSIGNMENT",
            "resource_name": assignment.file_name, "locator": {"cell_index": 1},
        }],
    }])
    router = LexiconRouter(repository=repo, course_configs=cfgs)
    selected = router.select(course_code="TSDA", term="2026F", query="Python function", limit=10)
    item = next(s for s in selected if s.canonical_term == "Python function")
    assert "context_exact" in item.reasons
    assert not any(r.startswith("instructional_source_penalty=") for r in item.reasons)
