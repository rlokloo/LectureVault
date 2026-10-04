from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

from lecturevault.logging_config import configure_logging


def test_configure_logging_writes_terminal_and_project_log(tmp_path: Path, capsys):
    root = logging.getLogger()
    old_handlers = list(root.handlers)
    old_level = root.level
    try:
        config = SimpleNamespace(
            paths=SimpleNamespace(logs_dir=tmp_path / "logs"),
            logging=SimpleNamespace(level="INFO", file_name="lecturevault.log"),
        )
        configure_logging(config)
        logger = logging.getLogger("lecturevault.recorder.recorder_gui")
        logger.info("GUI_OBSERVABILITY_TEST lecture_id=TEST-L01")
        for handler in logging.getLogger().handlers:
            handler.flush()

        terminal = capsys.readouterr().err
        assert "Logging configured" in terminal
        assert "GUI_OBSERVABILITY_TEST lecture_id=TEST-L01" in terminal

        log_path = tmp_path / "logs" / "lecturevault.log"
        payload = log_path.read_text(encoding="utf-8")
        assert "Logging configured" in payload
        assert "GUI_OBSERVABILITY_TEST lecture_id=TEST-L01" in payload
    finally:
        root.handlers.clear()
        for handler in old_handlers:
            root.addHandler(handler)
        root.setLevel(old_level)
