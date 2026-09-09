from __future__ import annotations

import logging
from pathlib import Path

from .config import AppConfig


def configure_logging(config: AppConfig) -> None:
    config.paths.logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = config.paths.logs_dir / config.logging.file_name

    level = getattr(logging, config.logging.level, logging.INFO)
    formatter = logging.Formatter(
        fmt="%(asctime)s %(levelname)s %(name)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )

    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()

    stream = logging.StreamHandler()
    stream.setFormatter(formatter)
    root.addHandler(stream)

    file_handler = logging.FileHandler(Path(log_path), encoding="utf-8")
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)
