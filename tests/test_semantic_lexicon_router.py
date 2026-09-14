from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from lecturevault.config import CourseConfig, SemanticRoutingConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.lexicon.router import LexiconRouter
from lecturevault.lexicon.semantic_router import (
    OpenAISemanticLexiconRouter,
    SemanticDecision,
    SemanticRoutingResult,
    SEMANTIC_ROUTING_POLICY_VERSION,
)


class FakeResponses:
    def __init__(self, payload):
        self.payload = payload
        self.calls = 0
        self.kwargs = None

    def create(self, **kwargs):
        self.calls += 1
        self.kwargs = kwargs
        return SimpleNamespace(
            output_text=json.dumps(self.payload),
            usage=SimpleNamespace(input_tokens=1000, output_tokens=500),
            id="resp_semantic_test",
        )


class FakeClient:
    def __init__(self, payload):
        self.responses = FakeResponses(payload)


def test_openai_semantic_router_uses_one_structured_call_and_local_cache(tmp_path: Path):
    payload = {
        "decisions": [
            {
                "term_pk": "t1",
                "relevance": "HIGH",
                "canonical_term_pk": "t1",
                "reason": "Direct lecture topic",
            },
            {
                "term_pk": "t2",
                "relevance": "LOW",
                "canonical_term_pk": "t2",
                "reason": "Overview only",
            },
        ]
    }
    client = FakeClient(payload)
    config = SemanticRoutingConfig(cache_enabled=True)
    router = OpenAISemanticLexiconRouter(
        config=config, cache_dir=tmp_path / "cache", client=client
    )
    kwargs = dict(
        course="TSDA/2026F",
        lecture_id="TSDA-2026F-20260910-L01",
        build_pk="b1",
        input_hash="h1",
        transcript="We discuss decomposition and trend.",
        query=None,
        primary_bindings=[{"resource_pk": "r1", "version_pk": "v1"}],
        candidates=[
            {
                "term_pk": "t1",
                "canonical": "decomposition",
                "aliases": [],
                "base_score": 8.0,
                "deterministic": {"context_exact": True},
                "canonical_options": [
                    {"term_pk": "t2", "canonical": "Hidden Markov models"},
                    {"term_pk": "outside", "canonical": "Outside semantic budget"},
                ],
                "evidence": [],
            },
            {
                "term_pk": "t2",
                "canonical": "Hidden Markov models",
                "aliases": [],
                "base_score": 7.0,
                "deterministic": {"context_exact": False},
                "canonical_options": [],
                "evidence": [],
            },
        ],
    )

    first = router.route(**kwargs)
    assert not first.cache_hit
    assert client.responses.calls == 1
    assert first.input_tokens == 1000 and first.output_tokens == 500
    assert abs(first.estimated_cost_usd - 0.0008) < 1e-12
    assert client.responses.kwargs["model"] == "gpt-5.6-luna"
    assert client.responses.kwargs["store"] is False
    assert client.responses.kwargs["reasoning"] == {"effort": "low"}
    assert client.responses.kwargs["text"]["format"]["type"] == "json_schema"
    assert "Maximize precision, not recall" in client.responses.kwargs["instructions"]
    assert "If uncertain between MEDIUM and LOW, choose LOW" in client.responses.kwargs["instructions"]
    assert "LOW and REJECT are both non-emitting labels" in client.responses.kwargs["instructions"]
    assert "ONLY alternate canonical targets" in client.responses.kwargs["instructions"]
    assert "phrase normalization, not ontology mapping" in client.responses.kwargs["instructions"].lower()
    assert "Least Squares Estimation" in client.responses.kwargs["instructions"]
    assert "CLOSED-EVIDENCE-WORLD CONTRACT" in client.responses.kwargs["instructions"]
    assert "Never promote a candidate using your own domain knowledge" in client.responses.kwargs["instructions"]
    assert "course_context_only is true, relevance MUST be LOW or REJECT" in client.responses.kwargs["instructions"]
    assert client.responses.kwargs["text"]["format"]["description"].startswith("One conservative")
    input_text = client.responses.kwargs["input"][0]["content"][0]["text"]
    assert input_text.startswith("INPUT_JSON:\n")
    assert "Maximize precision, not recall" not in input_text
    request_payload = json.loads(input_text.split("\n", 1)[1])
    by_pk = {row["term_pk"]: row for row in request_payload["candidates"]}
    assert by_pk["t1"]["canonical_options"] == [
        {"term_pk": "t2", "canonical": "Hidden Markov models"}
    ]
    assert by_pk["t2"]["canonical_options"] == []

    second = router.route(**kwargs)
    assert second.cache_hit
    assert client.responses.calls == 1
    assert second.estimated_cost_usd == 0.0
    assert abs(second.cached_source_estimated_cost_usd - 0.0008) < 1e-12
    assert second.by_term()["t2"].relevance == "LOW"


class FakeSemanticBackend:
    provider = "fake"

    def __init__(self, decisions):
        self.decisions = tuple(decisions)
        self.calls = 0
        self.kwargs = None

    def route(self, **kwargs):
        self.calls += 1
        self.kwargs = kwargs
        return SemanticRoutingResult(
            decisions=self.decisions,
            model="fake-model",
            policy_version=SEMANTIC_ROUTING_POLICY_VERSION,
            prompt_version="test-prompt",
            cache_key="k" * 64,
            cache_path=Path("fake-cache.json"),
            cache_hit=False,
            request_id="fake-request",
            input_tokens=10,
            output_tokens=5,
            estimated_cost_usd=0.0,
        )


def _project(tmp_path: Path):
    db = tmp_path / "lv.sqlite3"
    initialize_database(db)
    repo = LectureVaultRepository(db)
    cfg = CourseConfig(
        code="TSDA", slug="ts", term="2026F", name_ko="시계열", name_en="TS",
        professor_id="N", lectures_per_week=2, default_duration_min=120, total_weeks=15,
    )
    course = repo.ensure_course(cfg)
    return repo, cfg, course


def _resource(repo, course, tmp_path: Path, *, text: str, name: str, sha: str):
    resource = repo.ensure_resource(
        course_pk=course.course_pk,
        resource_type="LECTURE_SLIDE",
        file_path_or_url=str(tmp_path / name),
        file_name=name,
        mime_type=None,
        sha256=sha * 64,
        parse_status="PARSED",
    )
    version = repo.create_resource_version(
        resource_pk=resource.resource_pk,
        sha256=sha * 64,
        preserved_path=None,
        file_size=10,
        parser_name="test",
        parser_version="stage5-v1",
        parse_status="PARSED",
        parsed_artifact_path=None,
        warning_count=0,
        indexed_at=None,
    )
    repo.replace_resource_blocks(
        resource_pk=resource.resource_pk,
        version_pk=version.version_pk,
        blocks=[{
            "block_id": "S0001",
            "ordinal": 0,
            "block_type": "PPTX_SLIDE",
            "locator": {"slide": 1},
            "text": text,
            "metadata": {},
        }],
    )
    block = repo.list_resource_blocks(version_pk=version.version_pk)[0]
    return resource, version, block


def _install(repo, course, tmp_path: Path, rows):
    artifact = tmp_path / "lex.json"
    artifact.write_text("{}", encoding="utf-8")
    build = repo.upsert_course_lexicon_build(
        course_pk=course.course_pk,
        input_hash="f" * 64,
        extractor_version="stage611-v3",
        artifact_path=artifact,
        term_count=len(rows),
        alias_count=0,
        evidence_count=len(rows),
        visual_analysis_count=0,
    )
    for row in rows:
        row.setdefault("normalized_term", row["canonical_term"].lower())
        row.setdefault("term_type", "PHRASE")
        row.setdefault("score", 8.0)
        row.setdefault("occurrence_count", 3)
        row.setdefault("resource_count", 1)
        row.setdefault("visual_support_count", 0)
        row.setdefault("aliases", [])
    repo.replace_course_lexicon_terms(
        course_pk=course.course_pk, build_pk=build.build_pk, terms=rows
    )


def test_llm_canonical_choice_resolves_same_evidence_subphrase(tmp_path: Path):
    repo, cfg, course = _project(tmp_path)
    resource, version, block = _resource(
        repo, course, tmp_path,
        text="Example - Binary Variable Models",
        name="W5_models.pptx",
        sha="a",
    )
    evidence = [{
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
    _install(repo, course, tmp_path, [
        {"canonical_term": "Variable Models", "evidence": evidence},
        {"canonical_term": "Binary Variable Models", "evidence": evidence},
    ])
    terms = repo.list_course_lexicon_terms(course_pk=course.course_pk)
    by_name = {t.canonical_term: t.term_pk for t in terms}
    backend = FakeSemanticBackend([
        SemanticDecision(
            by_name["Variable Models"], "MEDIUM", by_name["Binary Variable Models"],
            "Short fragment of the full technical phrase",
        ),
        SemanticDecision(
            by_name["Binary Variable Models"], "MEDIUM", by_name["Binary Variable Models"],
            "Source-complete technical phrase",
        ),
    ])
    router = LexiconRouter(
        repository=repo, course_configs=[cfg], semantic_router=backend
    )
    selected = router.select(
        course_code="TSDA", term="2026F", query="binary variable models",
        limit=10, semantic=True, semantic_strict=True,
    )
    names = {item.canonical_term for item in selected}
    assert "Binary Variable Models" in names
    assert "Variable Models" not in names
    decisions = {row["canonical"]: row for row in router.last_report["decisions"]}
    assert decisions["Variable Models"]["status"] == "DEDUPLICATED"
    assert decisions["Variable Models"]["dedup_reason"] == "llm_canonical_same_evidence"
    assert router.last_report["semantic_router"]["used"] is True


def test_llm_cannot_merge_unrelated_terms_across_provenance(tmp_path: Path):
    repo, cfg, course = _project(tmp_path)
    r1, v1, b1 = _resource(
        repo, course, tmp_path, text="Hidden Markov models", name="W2_overview.pptx", sha="b"
    )
    r2, v2, b2 = _resource(
        repo, course, tmp_path, text="Least Squares", name="W2_method.pptx", sha="c"
    )
    rows = []
    for canonical, resource, version, block in [
        ("Hidden Markov models", r1, v1, b1),
        ("Least Squares", r2, v2, b2),
    ]:
        rows.append({
            "canonical_term": canonical,
            "evidence": [{
                "source_type": "RESOURCE_BLOCK", "matched_text": canonical, "weight": 3.0,
                "resource_pk": resource.resource_pk, "version_pk": version.version_pk,
                "block_pk": block.block_pk, "resource_type": "LECTURE_SLIDE",
                "resource_name": resource.file_name, "locator": {"slide": 1},
            }],
        })
    _install(repo, course, tmp_path, rows)
    terms = repo.list_course_lexicon_terms(course_pk=course.course_pk)
    by_name = {t.canonical_term: t.term_pk for t in terms}
    backend = FakeSemanticBackend([
        SemanticDecision(
            by_name["Hidden Markov models"], "LOW", by_name["Least Squares"],
            "Incorrect merge attempt",
        ),
        SemanticDecision(
            by_name["Least Squares"], "HIGH", by_name["Least Squares"],
            "Direct lecture concept",
        ),
    ])
    router = LexiconRouter(repository=repo, course_configs=[cfg], semantic_router=backend)
    selected = router.select(
        course_code="TSDA", term="2026F", query="least squares",
        limit=10, semantic=True, semantic_strict=True,
    )
    names = {item.canonical_term for item in selected}
    assert names == {"Least Squares"}
    decisions = {row["canonical"]: row for row in router.last_report["decisions"]}
    assert decisions["Hidden Markov models"]["status"] == "REJECTED_SEMANTIC"
    assert decisions["Hidden Markov models"]["semantic_gate"] == "LOW_NOT_EMITTED"
    # LOW is gated before canonical merge application, so an unrelated merge attempt
    # cannot pull the term back into the selectable set.
    assert router.last_report["semantic_emission_policy"] == "HIGH_MEDIUM_ONLY"


def test_semantic_reject_removes_peripheral_candidate(tmp_path: Path):
    repo, cfg, course = _project(tmp_path)
    r1, v1, b1 = _resource(
        repo, course, tmp_path, text="Hidden Markov models", name="W2_overview.pptx", sha="d"
    )
    r2, v2, b2 = _resource(
        repo, course, tmp_path, text="Least Squares", name="W2_method.pptx", sha="e"
    )
    rows = []
    for canonical, resource, version, block in [
        ("Hidden Markov models", r1, v1, b1),
        ("Least Squares", r2, v2, b2),
    ]:
        rows.append({
            "canonical_term": canonical,
            "evidence": [{
                "source_type": "RESOURCE_BLOCK", "matched_text": canonical, "weight": 3.0,
                "resource_pk": resource.resource_pk, "version_pk": version.version_pk,
                "block_pk": block.block_pk, "resource_type": "LECTURE_SLIDE",
                "resource_name": resource.file_name, "locator": {"slide": 1},
            }],
        })
    _install(repo, course, tmp_path, rows)
    terms = repo.list_course_lexicon_terms(course_pk=course.course_pk)
    by_name = {t.canonical_term: t.term_pk for t in terms}
    backend = FakeSemanticBackend([
        SemanticDecision(
            by_name["Hidden Markov models"], "REJECT", by_name["Hidden Markov models"],
            "Overview-only future method",
        ),
        SemanticDecision(
            by_name["Least Squares"], "HIGH", by_name["Least Squares"],
            "Direct lecture concept",
        ),
    ])
    router = LexiconRouter(repository=repo, course_configs=[cfg], semantic_router=backend)
    selected = router.select(
        course_code="TSDA", term="2026F", query="least squares",
        limit=10, semantic=True, semantic_strict=True,
    )
    assert [item.canonical_term for item in selected] == ["Least Squares"]
    decisions = {row["canonical"]: row for row in router.last_report["decisions"]}
    assert decisions["Hidden Markov models"]["status"] == "REJECTED_SEMANTIC"

def test_low_is_non_emitting_and_semantic_selection_can_finish_below_limit(tmp_path: Path):
    repo, cfg, course = _project(tmp_path)
    specs = [
        ("decomposition", "HIGH", "a"),
        ("Prediction error", "MEDIUM", "b"),
        ("Smoothing", "LOW", "c"),
        ("ARIMA", "REJECT", "d"),
    ]
    rows = []
    for canonical, _, sha in specs:
        resource, version, block = _resource(
            repo, course, tmp_path, text=canonical, name=f"{canonical}.pptx", sha=sha
        )
        rows.append({
            "canonical_term": canonical,
            "evidence": [{
                "source_type": "RESOURCE_BLOCK", "matched_text": canonical, "weight": 3.0,
                "resource_pk": resource.resource_pk, "version_pk": version.version_pk,
                "block_pk": block.block_pk, "resource_type": "LECTURE_SLIDE",
                "resource_name": resource.file_name, "locator": {"slide": 1},
            }],
        })
    _install(repo, course, tmp_path, rows)
    terms = repo.list_course_lexicon_terms(course_pk=course.course_pk)
    by_name = {t.canonical_term: t.term_pk for t in terms}
    backend = FakeSemanticBackend([
        SemanticDecision(by_name[canonical], relevance, by_name[canonical], relevance.lower())
        for canonical, relevance, _ in specs
    ])
    router = LexiconRouter(repository=repo, course_configs=[cfg], semantic_router=backend)
    selected = router.select(
        course_code="TSDA", term="2026F",
        query="decomposition and Prediction error",
        limit=40, semantic=True, semantic_strict=True,
    )
    assert [item.canonical_term for item in selected] == ["decomposition", "Prediction error"]
    assert len(selected) == 2
    decisions = {row["canonical"]: row for row in router.last_report["decisions"]}
    assert decisions["Smoothing"]["semantic_gate"] == "LOW_NOT_EMITTED"
    assert decisions["ARIMA"]["semantic_gate"] == "REJECT"
    assert router.last_report["semantic_emission_policy"] == "HIGH_MEDIUM_ONLY"
    assert router.last_report["selection_limit"] == 40



def test_router_exposes_only_provenance_safe_canonical_options(tmp_path: Path):
    repo, cfg, course = _project(tmp_path)
    shared_resource, shared_version, shared_block = _resource(
        repo, course, tmp_path,
        text="Least Squares Estimation",
        name="W2_least_squares.pptx",
        sha="g",
    )
    unrelated_resource, unrelated_version, unrelated_block = _resource(
        repo, course, tmp_path,
        text="Ordinary Regression Analysis",
        name="W3_ordinary_regression.pptx",
        sha="h",
    )
    shared_evidence = [{
        "source_type": "RESOURCE_BLOCK",
        "matched_text": "Least Squares Estimation",
        "weight": 3.0,
        "resource_pk": shared_resource.resource_pk,
        "version_pk": shared_version.version_pk,
        "block_pk": shared_block.block_pk,
        "resource_type": "LECTURE_SLIDE",
        "resource_name": shared_resource.file_name,
        "locator": {"slide": 1},
    }]
    unrelated_evidence = [{
        "source_type": "RESOURCE_BLOCK",
        "matched_text": "Ordinary Regression Analysis",
        "weight": 3.0,
        "resource_pk": unrelated_resource.resource_pk,
        "version_pk": unrelated_version.version_pk,
        "block_pk": unrelated_block.block_pk,
        "resource_type": "LECTURE_SLIDE",
        "resource_name": unrelated_resource.file_name,
        "locator": {"slide": 1},
    }]
    _install(repo, course, tmp_path, [
        {"canonical_term": "Least Squares", "evidence": shared_evidence},
        {"canonical_term": "Least Squares Estimation", "evidence": shared_evidence},
        {"canonical_term": "Ordinary Regression Analysis", "evidence": unrelated_evidence},
    ])
    terms = repo.list_course_lexicon_terms(course_pk=course.course_pk)
    by_name = {t.canonical_term: t.term_pk for t in terms}
    backend = FakeSemanticBackend([
        SemanticDecision(pk, "HIGH", pk, "self") for pk in by_name.values()
    ])
    router = LexiconRouter(repository=repo, course_configs=[cfg], semantic_router=backend)
    router.select(
        course_code="TSDA", term="2026F", query="least squares",
        limit=10, semantic=True, semantic_strict=True,
    )
    candidates = {row["canonical"]: row for row in backend.kwargs["candidates"]}
    ls_options = {row["canonical"] for row in candidates["Least Squares"]["canonical_options"]}
    assert "Least Squares Estimation" in ls_options
    assert "Ordinary Regression Analysis" not in ls_options
    ora_options = {row["canonical"] for row in candidates["Ordinary Regression Analysis"]["canonical_options"]}
    assert "Least Squares" not in ora_options
    assert "Least Squares Estimation" not in ora_options


def test_llm_family_choice_merges_least_squares_to_source_complete_phrase(tmp_path: Path):
    repo, cfg, course = _project(tmp_path)
    resource, version, block = _resource(
        repo, course, tmp_path,
        text="Least Squares Estimation",
        name="W2_least_squares.pptx",
        sha="i",
    )
    evidence = [{
        "source_type": "RESOURCE_BLOCK",
        "matched_text": "Least Squares Estimation",
        "weight": 3.0,
        "resource_pk": resource.resource_pk,
        "version_pk": version.version_pk,
        "block_pk": block.block_pk,
        "resource_type": "LECTURE_SLIDE",
        "resource_name": resource.file_name,
        "locator": {"slide": 1},
    }]
    _install(repo, course, tmp_path, [
        {"canonical_term": "Least Squares", "evidence": evidence},
        {"canonical_term": "Least Squares Estimation", "evidence": evidence},
    ])
    terms = repo.list_course_lexicon_terms(course_pk=course.course_pk)
    by_name = {t.canonical_term: t.term_pk for t in terms}
    backend = FakeSemanticBackend([
        SemanticDecision(
            by_name["Least Squares"], "HIGH", by_name["Least Squares Estimation"],
            "Clipped phrase; use complete heading",
        ),
        SemanticDecision(
            by_name["Least Squares Estimation"], "HIGH", by_name["Least Squares Estimation"],
            "Source-complete heading",
        ),
    ])
    router = LexiconRouter(repository=repo, course_configs=[cfg], semantic_router=backend)
    selected = router.select(
        course_code="TSDA", term="2026F", query="least squares",
        limit=10, semantic=True, semantic_strict=True,
    )
    assert [item.canonical_term for item in selected] == ["Least Squares Estimation"]
    decisions = {row["canonical"]: row for row in router.last_report["decisions"]}
    assert decisions["Least Squares"]["status"] == "DEDUPLICATED"
    assert decisions["Least Squares"]["duplicate_of"] == by_name["Least Squares Estimation"]
    assert decisions["Least Squares"]["dedup_reason"] == "llm_canonical_same_evidence"


class FailingSemanticBackend:
    provider = "fake"

    def route(self, **kwargs):
        from lecturevault.lexicon.semantic_router import SemanticRoutingError
        raise SemanticRoutingError("simulated semantic outage")


def test_semantic_failure_falls_back_to_deterministic_with_audit_warning(tmp_path: Path):
    repo, cfg, course = _project(tmp_path)
    resource, version, block = _resource(
        repo, course, tmp_path, text="Least Squares", name="W2_method.pptx", sha="f"
    )
    _install(repo, course, tmp_path, [{
        "canonical_term": "Least Squares",
        "evidence": [{
            "source_type": "RESOURCE_BLOCK", "matched_text": "Least Squares", "weight": 3.0,
            "resource_pk": resource.resource_pk, "version_pk": version.version_pk,
            "block_pk": block.block_pk, "resource_type": "LECTURE_SLIDE",
            "resource_name": resource.file_name, "locator": {"slide": 1},
        }],
    }])
    router = LexiconRouter(
        repository=repo, course_configs=[cfg], semantic_router=FailingSemanticBackend()
    )
    selected = router.select(
        course_code="TSDA", term="2026F", query="least squares",
        limit=10, semantic=True, semantic_strict=False,
    )
    assert [item.canonical_term for item in selected] == ["Least Squares"]
    assert router.last_report["semantic_router"]["requested"] is True
    assert router.last_report["semantic_router"]["used"] is False
    assert any("semantic_router_fallback=simulated semantic outage" == warning
               for warning in router.last_report["warnings"])


def test_openai_semantic_router_tolerates_omitted_candidate_with_deterministic_fallback(tmp_path: Path):
    payload = {
        "decisions": [
            {
                "term_pk": "t1",
                "relevance": "HIGH",
                "canonical_term_pk": "t1",
                "reason": "Direct lecture topic",
            }
        ]
    }
    client = FakeClient(payload)
    router = OpenAISemanticLexiconRouter(
        config=SemanticRoutingConfig(cache_enabled=True),
        cache_dir=tmp_path / "cache",
        client=client,
    )
    kwargs = dict(
        course="TSDA/2026F",
        lecture_id="L01",
        build_pk="b1",
        input_hash="h1",
        transcript="decomposition",
        query=None,
        primary_bindings=[],
        candidates=[
            {"term_pk": "t1", "canonical": "decomposition", "aliases": [], "base_score": 8.0,
             "deterministic": {"context_exact": True}, "evidence": []},
            {"term_pk": "t2", "canonical": "Augmented Dickey-Fuller", "aliases": ["ADF"], "base_score": 6.0,
             "deterministic": {"context_exact": False}, "evidence": []},
        ],
    )
    first = router.route(**kwargs)
    assert first.by_term()["t1"].relevance == "HIGH"
    assert first.missing_term_pks == ("t2",)
    assert client.responses.calls == 1

    second = router.route(**kwargs)
    assert second.cache_hit is True
    assert second.missing_term_pks == ("t2",)
    assert client.responses.calls == 1


def test_course_context_only_medium_is_demoted_by_evidence_ceiling(tmp_path: Path):
    """General domain association cannot create current-lecture evidence."""
    repo, cfg, course = _project(tmp_path)
    resource, version, block = _resource(
        repo, course, tmp_path,
        text="Standard Regression Solver",
        name="W5_future_method.pptx",
        sha="j",
    )
    _install(repo, course, tmp_path, [{
        "canonical_term": "Standard Regression Solver",
        "evidence": [{
            "source_type": "RESOURCE_BLOCK",
            "matched_text": "Standard Regression Solver",
            "weight": 3.0,
            "resource_pk": resource.resource_pk,
            "version_pk": version.version_pk,
            "block_pk": block.block_pk,
            "resource_type": "LECTURE_SLIDE",
            "resource_name": resource.file_name,
            "locator": {"slide": 1},
        }],
    }])
    term = repo.list_course_lexicon_terms(course_pk=course.course_pk)[0]
    backend = FakeSemanticBackend([
        SemanticDecision(
            term.term_pk,
            "MEDIUM",
            term.term_pk,
            "Standard method associated with regression",
        )
    ])
    router = LexiconRouter(repository=repo, course_configs=[cfg], semantic_router=backend)
    selected = router.select(
        course_code="TSDA", term="2026F", query=None,
        limit=10, semantic=True, semantic_strict=True,
    )
    assert selected == []
    candidate = backend.kwargs["candidates"][0]
    scope = candidate["deterministic"]["evidence_scope"]
    assert scope == {
        "transcript_query_signal": "NONE",
        "primary_support": "NONE",
        "primary_support_count": 0,
        "course_context_only": True,
        "current_lecture_evidence_present": False,
    }
    decision = router.last_report["decisions"][0]
    assert decision["status"] == "REJECTED_SEMANTIC"
    assert decision["semantic_gate"] == "EVIDENCE_CEILING_COURSE_CONTEXT_ONLY"
    assert decision["semantic"]["relevance"] == "LOW"
    assert decision["semantic"]["model_relevance"] == "MEDIUM"
    assert decision["semantic"]["evidence_ceiling_applied"] is True
    assert "llm_relevance_demoted_by_course_context_evidence_ceiling" in decision["semantic_warnings"]
    assert router.last_report["semantic_evidence_policy"] == "CLOSED_EVIDENCE_WORLD_COURSE_CONTEXT_CEILING"


def test_transcript_signal_allows_medium_without_primary_support(tmp_path: Path):
    """The evidence ceiling targets course-only inference, not transcript evidence."""
    repo, cfg, course = _project(tmp_path)
    resource, version, block = _resource(
        repo, course, tmp_path,
        text="Lecture Specific Estimator",
        name="W5_reference.pptx",
        sha="k",
    )
    _install(repo, course, tmp_path, [{
        "canonical_term": "Lecture Specific Estimator",
        "evidence": [{
            "source_type": "RESOURCE_BLOCK",
            "matched_text": "Lecture Specific Estimator",
            "weight": 3.0,
            "resource_pk": resource.resource_pk,
            "version_pk": version.version_pk,
            "block_pk": block.block_pk,
            "resource_type": "LECTURE_SLIDE",
            "resource_name": resource.file_name,
            "locator": {"slide": 1},
        }],
    }])
    term = repo.list_course_lexicon_terms(course_pk=course.course_pk)[0]
    backend = FakeSemanticBackend([
        SemanticDecision(term.term_pk, "MEDIUM", term.term_pk, "Named in transcript context")
    ])
    router = LexiconRouter(repository=repo, course_configs=[cfg], semantic_router=backend)
    selected = router.select(
        course_code="TSDA", term="2026F",
        query="Today we use the Lecture Specific Estimator",
        limit=10, semantic=True, semantic_strict=True,
    )
    assert [item.canonical_term for item in selected] == ["Lecture Specific Estimator"]
    scope = backend.kwargs["candidates"][0]["deterministic"]["evidence_scope"]
    assert scope["transcript_query_signal"] == "EXACT"
    assert scope["course_context_only"] is False
    decision = router.last_report["decisions"][0]
    assert decision["semantic"]["relevance"] == "MEDIUM"
    assert decision["semantic"]["evidence_ceiling_applied"] is False
