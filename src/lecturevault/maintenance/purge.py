from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import shutil
import sqlite3
from typing import Iterable

from lecturevault.db.connection import open_connection


_FOLLOW_DELETE_ACTIONS = {"CASCADE", "RESTRICT", "NO ACTION"}
_PATH_COLUMNS = {
    "master_audio_path",
    "preserved_path",
    "file_path",
    "artifact_path",
    "report_path",
    "output_path",
    "image_path",
    "parsed_artifact_path",
}


@dataclass(frozen=True)
class LecturePurgePlan:
    course_code: str
    term: str
    keep_lecture_ids: tuple[str, ...]
    purge_lecture_ids: tuple[str, ...]
    purge_lecture_pks: tuple[str, ...]
    contaminated_search_corpus_run_pks: tuple[str, ...]
    selected_row_pks: dict[str, tuple[str, ...]]
    row_counts: dict[str, int]
    managed_paths: tuple[Path, ...]
    external_paths: tuple[Path, ...]

    @property
    def total_rows(self) -> int:
        return sum(self.row_counts.values())


@dataclass(frozen=True)
class LecturePurgeResult:
    plan: LecturePurgePlan
    backup_path: Path
    quarantine_dir: Path
    moved_paths: tuple[tuple[Path, Path], ...]


@dataclass(frozen=True)
class _ForeignKey:
    child_table: str
    child_column: str
    parent_table: str
    parent_column: str
    on_delete: str


class LecturePurgeService:
    """Safely purge selected lecture provenance while preserving shared course data.

    The service is deliberately conservative:
    - planning is read-only;
    - immutable search-corpus runs contaminated by a purged lecture are removed whole;
    - SET NULL dependencies are preserved rather than recursively deleted;
    - only project-managed files under ``data_dir`` are quarantined automatically;
    - external publication paths are reported but never deleted automatically.
    """

    def __init__(self, *, db_path: str | Path, data_dir: str | Path):
        self.db_path = Path(db_path).resolve()
        self.data_dir = Path(data_dir).resolve()

    def plan(
        self,
        *,
        course_code: str,
        term: str,
        keep_lecture_ids: Iterable[str],
    ) -> LecturePurgePlan:
        keep = tuple(dict.fromkeys(str(x).strip() for x in keep_lecture_ids if str(x).strip()))
        if not keep:
            raise ValueError("At least one --keep-lecture-id is required")

        conn = open_connection(self.db_path)
        try:
            course = conn.execute(
                "SELECT course_pk, course_code, term FROM courses WHERE course_code=? AND term=?",
                (course_code.upper(), term),
            ).fetchone()
            if course is None:
                raise KeyError(f"Course not found: {course_code}/{term}")

            lecture_rows = conn.execute(
                "SELECT lecture_pk, lecture_id FROM lectures WHERE course_pk=? ORDER BY lecture_date, lecture_sequence, lecture_id",
                (course["course_pk"],),
            ).fetchall()
            by_id = {str(r["lecture_id"]): str(r["lecture_pk"]) for r in lecture_rows}
            missing_keep = [lecture_id for lecture_id in keep if lecture_id not in by_id]
            if missing_keep:
                raise KeyError("Keep lecture not found: " + ", ".join(missing_keep))

            purge_rows = [r for r in lecture_rows if str(r["lecture_id"]) not in set(keep)]
            purge_ids = tuple(str(r["lecture_id"]) for r in purge_rows)
            purge_pks = tuple(str(r["lecture_pk"]) for r in purge_rows)

            contaminated_corpora: tuple[str, ...] = ()
            if purge_pks:
                placeholders = ",".join("?" for _ in purge_pks)
                contaminated_corpora = tuple(
                    str(r[0])
                    for r in conn.execute(
                        f"""
                        SELECT DISTINCT search_corpus_run_pk
                        FROM search_corpus_memberships
                        WHERE lecture_pk IN ({placeholders})
                        ORDER BY search_corpus_run_pk
                        """,
                        purge_pks,
                    ).fetchall()
                )

            selected = self._dependency_closure(
                conn,
                seed_rows={
                    "lectures": set(purge_pks),
                    "search_corpus_runs": set(contaminated_corpora),
                },
            )
            row_counts = {table: len(pks) for table, pks in sorted(selected.items()) if pks}
            managed_paths, external_paths = self._collect_paths(conn, selected, purge_ids)

            return LecturePurgePlan(
                course_code=str(course["course_code"]),
                term=str(course["term"]),
                keep_lecture_ids=keep,
                purge_lecture_ids=purge_ids,
                purge_lecture_pks=purge_pks,
                contaminated_search_corpus_run_pks=contaminated_corpora,
                selected_row_pks={table: tuple(sorted(pks)) for table, pks in sorted(selected.items()) if pks},
                row_counts=row_counts,
                managed_paths=managed_paths,
                external_paths=external_paths,
            )
        finally:
            conn.close()

    def execute(self, plan: LecturePurgePlan) -> LecturePurgeResult:
        if not plan.purge_lecture_pks:
            raise ValueError("Purge plan contains no target lectures")

        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_dir = self.data_dir / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup_path = backup_dir / f"lecture_purge_{stamp}.sqlite3"
        self._backup_database(backup_path)

        quarantine_dir = self.data_dir / "purge_archive" / stamp
        moved: list[tuple[Path, Path]] = []
        try:
            for source in self._minimal_move_set(plan.managed_paths):
                if not source.exists():
                    continue
                relative = source.relative_to(self.data_dir)
                destination = quarantine_dir / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(source), str(destination))
                moved.append((source, destination))

            conn = open_connection(self.db_path)
            try:
                conn.execute("BEGIN IMMEDIATE")
                self._delete_selected_rows(conn, plan.selected_row_pks)
                violations = conn.execute("PRAGMA foreign_key_check").fetchall()
                if violations:
                    rendered = "; ".join(str(tuple(row)) for row in violations[:10])
                    raise RuntimeError(f"Foreign-key violations after purge: {rendered}")
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
        except Exception:
            for source, destination in reversed(moved):
                if destination.exists() and not source.exists():
                    source.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(destination), str(source))
            raise

        return LecturePurgeResult(
            plan=plan,
            backup_path=backup_path,
            quarantine_dir=quarantine_dir,
            moved_paths=tuple(moved),
        )

    def _backup_database(self, destination: Path) -> None:
        source = sqlite3.connect(self.db_path)
        target = sqlite3.connect(destination)
        try:
            source.backup(target)
            target.commit()
        finally:
            target.close()
            source.close()

    def _dependency_closure(
        self,
        conn: sqlite3.Connection,
        *,
        seed_rows: dict[str, set[str]],
    ) -> dict[str, set[str]]:
        selected: dict[str, set[str]] = defaultdict(set)
        for table, pks in seed_rows.items():
            selected[table].update(pks)

        pk_columns = self._pk_columns(conn)
        foreign_keys = self._foreign_keys(conn)
        by_parent: dict[str, list[_ForeignKey]] = defaultdict(list)
        for fk in foreign_keys:
            if fk.on_delete.upper() in _FOLLOW_DELETE_ACTIONS:
                by_parent[fk.parent_table].append(fk)

        queue = deque(table for table, pks in selected.items() if pks)
        queued = set(queue)
        while queue:
            parent_table = queue.popleft()
            queued.discard(parent_table)
            parent_pks = selected.get(parent_table, set())
            if not parent_pks:
                continue
            for fk in by_parent.get(parent_table, ()):
                if fk.child_table == fk.parent_table:
                    # Self references are handled by selecting all matching children;
                    # deletion code nulls the known nullable QA reuse link first.
                    pass
                child_pk = pk_columns[fk.child_table]
                parent_pk = pk_columns[fk.parent_table]
                if fk.parent_column != parent_pk:
                    raise RuntimeError(
                        f"Unsupported non-PK foreign key: {fk.child_table}.{fk.child_column} -> "
                        f"{fk.parent_table}.{fk.parent_column}"
                    )
                values = sorted(parent_pks)
                for batch in self._batches(values):
                    placeholders = ",".join("?" for _ in batch)
                    rows = conn.execute(
                        f'SELECT "{child_pk}" FROM "{fk.child_table}" '
                        f'WHERE "{fk.child_column}" IN ({placeholders})',
                        batch,
                    ).fetchall()
                    before = len(selected[fk.child_table])
                    selected[fk.child_table].update(str(r[0]) for r in rows)
                    if len(selected[fk.child_table]) > before and fk.child_table not in queued:
                        queue.append(fk.child_table)
                        queued.add(fk.child_table)
        return selected

    def _delete_selected_rows(self, conn: sqlite3.Connection, selected: dict[str, tuple[str, ...]]) -> None:
        selected_sets = {table: set(pks) for table, pks in selected.items() if pks}
        pk_columns = self._pk_columns(conn)
        foreign_keys = self._foreign_keys(conn)

        # Stage 13 exact-repeat history is a nullable self reference with RESTRICT.
        qa_pks = selected_sets.get("grounded_qa_runs", set())
        if qa_pks:
            for batch in self._batches(sorted(qa_pks)):
                placeholders = ",".join("?" for _ in batch)
                conn.execute(
                    f"UPDATE grounded_qa_runs SET reused_from_qa_run_pk=NULL "
                    f"WHERE qa_run_pk IN ({placeholders})",
                    batch,
                )

        tables = set(selected_sets)
        parent_to_child: dict[str, set[str]] = defaultdict(set)
        indegree: dict[str, int] = {table: 0 for table in tables}
        for fk in foreign_keys:
            if fk.on_delete.upper() not in _FOLLOW_DELETE_ACTIONS:
                continue
            if fk.parent_table == fk.child_table:
                continue
            if fk.parent_table in tables and fk.child_table in tables:
                if fk.child_table not in parent_to_child[fk.parent_table]:
                    parent_to_child[fk.parent_table].add(fk.child_table)
                    indegree[fk.child_table] += 1

        queue = deque(sorted(table for table, degree in indegree.items() if degree == 0))
        parent_first: list[str] = []
        while queue:
            table = queue.popleft()
            parent_first.append(table)
            for child in sorted(parent_to_child.get(table, ())):
                indegree[child] -= 1
                if indegree[child] == 0:
                    queue.append(child)
        if len(parent_first) != len(tables):
            unresolved = sorted(tables - set(parent_first))
            raise RuntimeError("Foreign-key dependency cycle prevents safe purge: " + ", ".join(unresolved))

        for table in reversed(parent_first):
            pk = pk_columns[table]
            values = sorted(selected_sets[table])
            for batch in self._batches(values):
                placeholders = ",".join("?" for _ in batch)
                conn.execute(
                    f'DELETE FROM "{table}" WHERE "{pk}" IN ({placeholders})',
                    batch,
                )

    def _collect_paths(
        self,
        conn: sqlite3.Connection,
        selected: dict[str, set[str]],
        purge_lecture_ids: tuple[str, ...],
    ) -> tuple[tuple[Path, ...], tuple[Path, ...]]:
        pk_columns = self._pk_columns(conn)
        managed: set[Path] = set()
        external: set[Path] = set()

        for table, pks in selected.items():
            if not pks:
                continue
            columns = [str(r[1]) for r in conn.execute(f'PRAGMA table_info("{table}")').fetchall()]
            path_columns = [c for c in columns if c in _PATH_COLUMNS]
            if not path_columns:
                continue
            pk = pk_columns[table]
            for batch in self._batches(sorted(pks)):
                placeholders = ",".join("?" for _ in batch)
                projection = ", ".join(f'"{c}"' for c in path_columns)
                rows = conn.execute(
                    f'SELECT {projection} FROM "{table}" WHERE "{pk}" IN ({placeholders})',
                    batch,
                ).fetchall()
                for row in rows:
                    for value in row:
                        if not value:
                            continue
                        path = Path(str(value)).expanduser()
                        if not path.is_absolute():
                            path = (self.data_dir.parent / path).resolve()
                        else:
                            path = path.resolve()
                        if self._is_under(path, self.data_dir):
                            if path != self.db_path:
                                managed.add(path)
                        else:
                            external.add(path)

        archive_root = self.data_dir / "purge_archive"
        if self.data_dir.exists():
            for path in self.data_dir.rglob("*"):
                if self._is_under(path, archive_root):
                    continue
                if any(lecture_id in path.name for lecture_id in purge_lecture_ids):
                    managed.add(path.resolve())

        return tuple(sorted(managed, key=lambda p: str(p))), tuple(sorted(external, key=lambda p: str(p)))

    @staticmethod
    def _is_under(path: Path, root: Path) -> bool:
        try:
            path.relative_to(root)
            return True
        except ValueError:
            return False

    @staticmethod
    def _minimal_move_set(paths: Iterable[Path]) -> tuple[Path, ...]:
        ordered = sorted({Path(p).resolve() for p in paths}, key=lambda p: (len(p.parts), str(p)))
        kept: list[Path] = []
        for path in ordered:
            if any(LecturePurgeService._is_under(path, parent) for parent in kept):
                continue
            kept.append(path)
        return tuple(kept)

    @staticmethod
    def _batches(values: list[str], size: int = 400) -> Iterable[list[str]]:
        for index in range(0, len(values), size):
            yield values[index:index + size]

    @staticmethod
    def _pk_columns(conn: sqlite3.Connection) -> dict[str, str]:
        tables = [
            str(r[0])
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        ]
        result: dict[str, str] = {}
        for table in tables:
            pks = [str(r[1]) for r in conn.execute(f'PRAGMA table_info("{table}")').fetchall() if int(r[5]) > 0]
            if len(pks) != 1:
                raise RuntimeError(f"Purge requires exactly one primary-key column for {table}; found {pks}")
            result[table] = pks[0]
        return result

    @staticmethod
    def _foreign_keys(conn: sqlite3.Connection) -> tuple[_ForeignKey, ...]:
        tables = [
            str(r[0])
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        ]
        result: list[_ForeignKey] = []
        for table in tables:
            for row in conn.execute(f'PRAGMA foreign_key_list("{table}")').fetchall():
                result.append(
                    _ForeignKey(
                        child_table=table,
                        child_column=str(row[3]),
                        parent_table=str(row[2]),
                        parent_column=str(row[4]),
                        on_delete=str(row[6]).upper(),
                    )
                )
        return tuple(result)
