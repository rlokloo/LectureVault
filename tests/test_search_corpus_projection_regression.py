import hashlib
import sqlite3
from types import SimpleNamespace

import pytest

from lecturevault.search.corpus import SearchCorpusBuilder


@pytest.fixture
def corpus_env(tmp_path):
    db_path = tmp_path / "corpus.sqlite3"

    with sqlite3.connect(db_path) as conn:
        conn.executescript("""
            CREATE TABLE concept_graph_projection_selections (
                lecture_pk TEXT,
                graph_run_pk TEXT,
                vault_path TEXT
            );

            CREATE TABLE pipeline_runs (
                pipeline_run_pk TEXT PRIMARY KEY,
                lecture_pk TEXT,
                status TEXT,
                created_at TEXT
            );

            CREATE TABLE pipeline_step_runs (
                pipeline_run_pk TEXT,
                step_name TEXT,
                status TEXT,
                output_pk TEXT
            );
        """)

    lectures = [
        SimpleNamespace(
            lecture_pk="lecture_1",
            lecture_id="L01",
            course_pk="course_1",
            lecture_date="2026-09-10",
            lecture_sequence=1,
        ),
        SimpleNamespace(
            lecture_pk="lecture_2",
            lecture_id="L02",
            course_pk="course_1",
            lecture_date="2026-09-15",
            lecture_sequence=2,
        ),
    ]

    graphs = {}
    captured = {}

    def create_corpus(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            search_corpus_run_pk="test_corpus",
            status="COMPLETED",
        ), False

    repo = SimpleNamespace(
        db_path=db_path,
        get_course=lambda code, term: SimpleNamespace(
            course_pk="course_1"
        ),
        list_lectures=lambda: lectures,
        get_concept_graph_run=lambda pk: graphs.get(pk),
        create_search_corpus=create_corpus,
    )

    def add_graph(pk, *, status="COMPLETED", corrupt=False):
        path = tmp_path / f"{pk}.json"
        path.write_text('{"test":true}', encoding="utf-8")

        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if corrupt:
            digest = "0" * 64

        graphs[pk] = SimpleNamespace(
            graph_run_pk=pk,
            resolution_run_pk=f"resolution_{pk}",
            resolved_note_run_pk=f"note_{pk}",
            verification_run_pk=f"verification_{pk}",
            status=status,
            artifact_path=str(path),
            artifact_sha256=digest,
        )

    def add_projection(lecture_pk, graph_pk, vault="vault_a"):
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                """INSERT INTO concept_graph_projection_selections
                   VALUES (?, ?, ?)""",
                (lecture_pk, graph_pk, vault),
            )

    def add_pipeline(lecture_pk, graph_pk, status="COMPLETED"):
        pipeline_pk = f"pipeline_{lecture_pk}"

        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "INSERT INTO pipeline_runs VALUES (?, ?, ?, ?)",
                (pipeline_pk, lecture_pk, status, "2026-10-26"),
            )
            conn.execute(
                "INSERT INTO pipeline_step_runs VALUES (?, ?, ?, ?)",
                (
                    pipeline_pk,
                    "CONCEPT_GRAPH_BUILD",
                    "COMPLETED",
                    graph_pk,
                ),
            )

    return SimpleNamespace(
        builder=SearchCorpusBuilder(repo),
        captured=captured,
        add_graph=add_graph,
        add_projection=add_projection,
        add_pipeline=add_pipeline,
    )


def test_pipeline_fallback_and_published_projection(corpus_env):
    env = corpus_env

    env.add_graph("graph_l01")
    env.add_graph("graph_l02")

    env.add_pipeline("lecture_1", "graph_l01")
    env.add_pipeline(
        "lecture_2",
        "graph_l02",
        status="RUNNING",
    )
    env.add_projection("lecture_2", "graph_l02")

    env.builder.build(course_code="TSDA", term="2026F")

    members = env.captured["memberships"]

    assert len(members) == 2
    assert [m["graph_run_pk"] for m in members] == [
        "graph_l01",
        "graph_l02",
    ]
    assert len({m["lecture_pk"] for m in members}) == 2


def test_same_graph_selected_by_multiple_vaults(corpus_env):
    env = corpus_env

    env.add_graph("graph_l02")
    env.add_projection("lecture_2", "graph_l02", "vault_a")
    env.add_projection("lecture_2", "graph_l02", "vault_b")

    env.builder.build(course_code="TSDA", term="2026F")

    members = env.captured["memberships"]

    assert len(members) == 1
    assert members[0]["graph_run_pk"] == "graph_l02"


def test_conflicting_vault_selections_fail_closed(corpus_env):
    env = corpus_env

    env.add_graph("graph_old")
    env.add_graph("graph_new")

    env.add_projection("lecture_2", "graph_old", "vault_a")
    env.add_projection("lecture_2", "graph_new", "vault_b")

    with pytest.raises(
        RuntimeError,
        match="Conflicting published graph selections",
    ):
        env.builder.build(course_code="TSDA", term="2026F")

    assert "memberships" not in env.captured


def test_incomplete_projection_does_not_fallback(corpus_env):
    env = corpus_env

    env.add_graph("graph_incomplete", status="PREPARED")
    env.add_graph("graph_pipeline")

    env.add_projection("lecture_2", "graph_incomplete")
    env.add_pipeline("lecture_2", "graph_pipeline")

    with pytest.raises(
        RuntimeError,
        match="Published graph selection is invalid",
    ):
        env.builder.build(course_code="TSDA", term="2026F")


def test_graph_artifact_hash_mismatch_fails(corpus_env):
    env = corpus_env

    env.add_graph("graph_corrupt", corrupt=True)
    env.add_projection("lecture_2", "graph_corrupt")

    with pytest.raises(
        RuntimeError,
        match="Concept graph artifact hash mismatch",
    ):
        env.builder.build(course_code="TSDA", term="2026F")
