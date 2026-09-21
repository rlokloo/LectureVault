from __future__ import annotations

from pathlib import Path

from lecturevault.config import AppConfig, CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.pipeline.orchestrator import DefaultPipelineExecutor


def create_default_pipeline_executor(
    *,
    app_config: AppConfig,
    course_configs: tuple[CourseConfig, ...],
    repository: LectureVaultRepository,
    lecture_id: str,
    vault_path: Path | None,
    lecture_notes_dir: str,
    concepts_dir: str,
    no_publish: bool = False,
) -> DefaultPipelineExecutor:
    """Shared construction path for CLI and GUI orchestration clients."""
    return DefaultPipelineExecutor(
        app_config=app_config,
        course_configs=course_configs,
        repository=repository,
        lecture_id=lecture_id,
        vault_path=vault_path,
        lecture_notes_dir=lecture_notes_dir,
        concepts_dir=concepts_dir,
        no_publish=no_publish,
    )
