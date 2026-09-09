from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


class ConfigError(ValueError):
    """Raised when a LectureVault configuration file is invalid."""


@dataclass(frozen=True)
class AppPaths:
    project_root: Path
    data_dir: Path
    courses_dir: Path
    logs_dir: Path
    db_path: Path


@dataclass(frozen=True)
class LoggingConfig:
    level: str = "INFO"
    file_name: str = "lecturevault.log"


@dataclass(frozen=True)
class AppConfig:
    name: str
    environment: str
    paths: AppPaths
    logging: LoggingConfig


@dataclass(frozen=True)
class CourseConfig:
    code: str
    slug: str
    term: str
    name_ko: str
    name_en: str
    professor_id: str
    lectures_per_week: int
    default_duration_min: int
    total_weeks: int
    current_week: int | None = None


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ConfigError(f"Configuration file not found: {path}")
    try:
        content = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {path}: {exc}") from exc
    if not isinstance(content, dict):
        raise ConfigError(f"Top-level YAML value must be a mapping: {path}")
    return content


def _resolve(project_root: Path, value: str) -> Path:
    candidate = Path(value)
    return candidate if candidate.is_absolute() else (project_root / candidate).resolve()


def load_app_config(path: str | Path = "config/app.yaml") -> AppConfig:
    config_path = Path(path).resolve()
    raw = _read_yaml(config_path)

    app_raw = raw.get("app", {})
    paths_raw = raw.get("paths", {})
    logging_raw = raw.get("logging", {})

    # app.yaml is expected under <project_root>/config/app.yaml.
    project_root = config_path.parent.parent.resolve()

    required_paths = ("data_dir", "courses_dir", "logs_dir", "db_path")
    missing = [key for key in required_paths if not paths_raw.get(key)]
    if missing:
        raise ConfigError(f"Missing path settings in {config_path}: {', '.join(missing)}")

    paths = AppPaths(
        project_root=project_root,
        data_dir=_resolve(project_root, str(paths_raw["data_dir"])),
        courses_dir=_resolve(project_root, str(paths_raw["courses_dir"])),
        logs_dir=_resolve(project_root, str(paths_raw["logs_dir"])),
        db_path=_resolve(project_root, str(paths_raw["db_path"])),
    )

    return AppConfig(
        name=str(app_raw.get("name", "LectureVault")),
        environment=str(app_raw.get("environment", "development")),
        paths=paths,
        logging=LoggingConfig(
            level=str(logging_raw.get("level", "INFO")).upper(),
            file_name=str(logging_raw.get("file_name", "lecturevault.log")),
        ),
    )


def load_courses_config(path: str | Path = "config/courses.yaml") -> list[CourseConfig]:
    config_path = Path(path).resolve()
    raw = _read_yaml(config_path)
    items = raw.get("courses")
    if not isinstance(items, list) or not items:
        raise ConfigError(f"'courses' must be a non-empty list: {config_path}")

    courses: list[CourseConfig] = []
    required = {
        "code",
        "slug",
        "term",
        "name_ko",
        "name_en",
        "professor_id",
        "lectures_per_week",
        "default_duration_min",
        "total_weeks",
    }

    seen: set[tuple[str, str]] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ConfigError(f"Course entry #{index + 1} must be a mapping")
        missing = sorted(required - set(item))
        if missing:
            raise ConfigError(
                f"Course entry #{index + 1} missing required fields: {', '.join(missing)}"
            )

        course = CourseConfig(
            code=str(item["code"]).strip().upper(),
            slug=str(item["slug"]).strip(),
            term=str(item["term"]).strip().upper(),
            name_ko=str(item["name_ko"]).strip(),
            name_en=str(item["name_en"]).strip(),
            professor_id=str(item["professor_id"]).strip(),
            lectures_per_week=int(item["lectures_per_week"]),
            default_duration_min=int(item["default_duration_min"]),
            total_weeks=int(item["total_weeks"]),
            current_week=(
                int(item["current_week"]) if item.get("current_week") is not None else None
            ),
        )

        key = (course.code, course.term)
        if key in seen:
            raise ConfigError(f"Duplicate course code/term pair: {key}")
        seen.add(key)
        courses.append(course)

    return courses


def ensure_runtime_directories(config: AppConfig, courses: list[CourseConfig]) -> None:
    for path in (config.paths.data_dir, config.paths.courses_dir, config.paths.logs_dir):
        path.mkdir(parents=True, exist_ok=True)

    (config.paths.data_dir / "audio" / "master").mkdir(parents=True, exist_ok=True)
    (config.paths.data_dir / "audio" / "temp").mkdir(parents=True, exist_ok=True)
    for level in ("raw", "reviewed", "normalized"):
        (config.paths.data_dir / "transcripts" / level).mkdir(parents=True, exist_ok=True)
    (config.paths.data_dir / "jobs").mkdir(parents=True, exist_ok=True)
    (config.paths.data_dir / "evaluation").mkdir(parents=True, exist_ok=True)

    for course in courses:
        root = config.paths.courses_dir / course.slug
        for resource in (
            "syllabus",
            "lecture_slide",
            "lab_practice",
            "reference",
            "assignment",
        ):
            (root / "resources" / resource).mkdir(parents=True, exist_ok=True)
        (root / "vault").mkdir(parents=True, exist_ok=True)
