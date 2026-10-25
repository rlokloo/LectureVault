from __future__ import annotations

import hashlib
import json
from pathlib import Path

from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.connection import open_connection


CONTRACT_VERSION = "stage131-search-corpus-v1"
SELECTOR_VERSION = "stage131-completed-pipeline-graph-selector-v1-projection-aware-v1"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _input_hash(course_pk: str, memberships: list[dict[str, str]]) -> str:
    payload = {
        "contract_version": CONTRACT_VERSION,
        "selector_version": SELECTOR_VERSION,
        "course_pk": course_pk,
        "memberships": [
            {k: item[k] for k in (
                "lecture_pk", "graph_run_pk", "resolution_run_pk",
                "resolved_note_run_pk", "verification_run_pk", "graph_artifact_sha256",
            )}
            for item in sorted(memberships, key=lambda x: x["lecture_pk"])
        ],
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class SearchCorpusBuilder:
    """Build an immutable snapshot of graph lineages selected by completed pipelines."""

    def __init__(self, repository: LectureVaultRepository):
        self.repository = repository

    def build(self, *, course_code: str, term: str):
        course = self.repository.get_course(course_code, term)
        if course is None:
            raise KeyError(f"Course not found: {course_code}/{term}")

        memberships: list[dict[str, str]] = []
        lectures = [x for x in self.repository.list_lectures() if x.course_pk == course.course_pk]
        for lecture in sorted(lectures, key=lambda x: (x.lecture_date, x.lecture_sequence, x.lecture_pk)):
            # Prefer an unambiguous published graph projection.
            # Different vaults must not silently select different graphs.
            with open_connection(self.repository.db_path) as conn:
                projections = conn.execute(
                    """SELECT DISTINCT graph_run_pk
                       FROM concept_graph_projection_selections
                       WHERE lecture_pk = ?""",
                    (lecture.lecture_pk,),
                ).fetchall()

                if len(projections) > 1:
                    raise RuntimeError(
                        f"Conflicting published graph selections for "
                        f"lecture {lecture.lecture_id}"
                    )

                selected_by_projection = bool(projections)

                if selected_by_projection:
                    graph_pk = projections[0]["graph_run_pk"]
                else:
                    # Existing completed-pipeline fallback.
                    graph_step = conn.execute(
                        """SELECT ps.output_pk
                           FROM pipeline_runs pr
                           JOIN pipeline_step_runs ps
                             ON ps.pipeline_run_pk = pr.pipeline_run_pk
                           WHERE pr.lecture_pk = ?
                             AND pr.status IN (
                                 'COMPLETED',
                                 'COMPLETED_WITH_HELD_SECTIONS'
                             )
                             AND ps.step_name = 'CONCEPT_GRAPH_BUILD'
                             AND ps.status IN ('COMPLETED', 'REUSED')
                             AND ps.output_pk IS NOT NULL
                           ORDER BY pr.created_at DESC, pr.rowid DESC
                           LIMIT 1""",
                        (lecture.lecture_pk,),
                    ).fetchone()

                    graph_pk = (
                        graph_step["output_pk"]
                        if graph_step is not None
                        else None
                    )

            if graph_pk is None:
                continue

            graph = self.repository.get_concept_graph_run(graph_pk)

            if selected_by_projection and (
                graph is None
                or graph.status != "COMPLETED"
                or not graph.artifact_sha256
                or not graph.artifact_path
            ):
                raise RuntimeError(
                    f"Published graph selection is invalid: {graph_pk}"
                )
            if graph is None or graph.status != "COMPLETED" or not graph.artifact_sha256 or not graph.artifact_path:
                continue
            artifact_path = Path(graph.artifact_path)
            if not artifact_path.is_file():
                raise RuntimeError(f"Concept graph artifact missing: {artifact_path}")
            actual = _sha256_file(artifact_path)
            if actual != graph.artifact_sha256:
                raise RuntimeError(f"Concept graph artifact hash mismatch: {graph.graph_run_pk}")
            memberships.append({
                "lecture_pk": lecture.lecture_pk,
                "graph_run_pk": graph.graph_run_pk,
                "resolution_run_pk": graph.resolution_run_pk,
                "resolved_note_run_pk": graph.resolved_note_run_pk,
                "verification_run_pk": graph.verification_run_pk,
                "graph_artifact_sha256": graph.artifact_sha256,
            })

        if not memberships:
            raise RuntimeError(f"No completed pipeline concept graphs found for {course_code}/{term}")
        input_hash = _input_hash(course.course_pk, memberships)
        run, reused = self.repository.create_search_corpus(
            course_pk=course.course_pk,
            contract_version=CONTRACT_VERSION,
            selector_version=SELECTOR_VERSION,
            input_hash=input_hash,
            memberships=memberships,
        )
        return run, reused
