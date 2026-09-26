from __future__ import annotations

from pathlib import Path
import sqlite3
from types import SimpleNamespace

import lecturevault.app as app


def _logical_fingerprint(db_path: Path) -> tuple[str, ...]:
    with sqlite3.connect(db_path) as conn:
        return tuple(conn.iterdump())


def test_stage131_search_cli_uses_read_only_bootstrap(monkeypatch, tmp_path: Path):
    db_path = tmp_path / "lecturevault.sqlite3"
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE marker(value TEXT)")
        conn.execute("INSERT INTO marker(value) VALUES ('unchanged')")
        conn.commit()

    config = SimpleNamespace(
        paths=SimpleNamespace(
            project_root=tmp_path,
            db_path=db_path,
        )
    )

    monkeypatch.setattr(app, "load_app_config", lambda _: config)
    monkeypatch.setattr(app, "load_courses_config", lambda _: [])
    monkeypatch.setattr(app, "configure_logging", lambda _: None)

    def forbidden_initialize(*args, **kwargs):
        raise AssertionError("read-only bootstrap must not initialize/migrate the DB")

    monkeypatch.setattr(app, "initialize_database", forbidden_initialize)
    before = _logical_fingerprint(db_path)
    _, courses, repo = app.bootstrap_read_only("unused", "unused")
    after = _logical_fingerprint(db_path)

    assert courses == []
    assert repo.db_path == db_path
    assert after == before
