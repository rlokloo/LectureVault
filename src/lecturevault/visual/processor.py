from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
from typing import Any

from lecturevault.config import AppConfig, CourseConfig
from lecturevault.db.repository import LectureVaultRepository

from .models import RenderedVisual, VisualGroundingItem, VisualGroundingResult
from .pdf_renderer import PDFVisualRenderer
from .pptx_renderer import PPTXVisualRenderer


class VisualGroundingError(RuntimeError):
    pass


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    temp.replace(path)


def _visual_payload(visual: RenderedVisual) -> dict[str, Any]:
    return {
        "visual_id": visual.visual_id,
        "ordinal": visual.ordinal,
        "locator": visual.locator,
        "image_path": str(visual.image_path.resolve()),
        "image_sha256": visual.image_sha256,
        "width_px": visual.width_px,
        "height_px": visual.height_px,
        "importance": visual.importance.value,
        "features": visual.features.to_dict(),
        "renderer": visual.renderer,
        "render_status": "RENDERED",
    }


class VisualGroundingProcessor:
    SUPPORTED_SUFFIXES = {".pdf", ".pptx"}

    def __init__(
        self,
        *,
        app_config: AppConfig,
        repository: LectureVaultRepository,
        courses: list[CourseConfig],
    ):
        self.app_config = app_config
        self.repository = repository
        self.courses = courses
        self.config = app_config.visual_grounding

    def _course(self, course_code: str, term: str):
        course = self.repository.get_course(course_code, term)
        if course is None:
            raise VisualGroundingError(f"Course not found: {course_code}/{term}")
        return course

    def _source_path(self, resource, version) -> Path:
        if version.preserved_path:
            path = Path(version.preserved_path)
        else:
            path = Path(resource.file_path_or_url)
        if not path.exists():
            raise VisualGroundingError(f"Visual source file not found: {path}")
        return path.resolve()

    def _output_dir(self, *, course_code: str, term: str, resource_pk: str, version_pk: str) -> Path:
        return (
            self.app_config.paths.data_dir
            / "resources"
            / "visuals"
            / f"{course_code}-{term}"
            / resource_pk
            / version_pk
        )

    def _manifest_path(self, course_code: str, term: str) -> Path:
        return (
            self.app_config.paths.data_dir
            / "resources"
            / "visual_manifests"
            / f"{course_code}-{term}"
            / "visual_grounding_manifest.json"
        )

    def _render_resource(self, source: Path, output_dir: Path) -> list[RenderedVisual]:
        suffix = source.suffix.lower()
        if suffix == ".pdf":
            return PDFVisualRenderer(dpi=self.config.render_pdf_dpi).render(source, output_dir)
        if suffix == ".pptx":
            return PPTXVisualRenderer(
                width_px=self.config.render_pptx_width_px,
                fallback_dpi=self.config.render_pdf_dpi,
            ).render(source, output_dir)
        raise VisualGroundingError(f"Unsupported visual resource type: {source.suffix}")

    @staticmethod
    def _is_reusable(visuals) -> bool:
        return bool(visuals) and all(
            item.render_status == "RENDERED" and Path(item.image_path).exists()
            for item in visuals
        )

    def ground(
        self,
        *,
        course_code: str,
        term: str,
        resource_pk: str | None = None,
        force: bool = False,
        fail_fast: bool = False,
    ) -> VisualGroundingResult:
        course = self._course(course_code, term)
        resources = self.repository.list_resources_for_course(course.course_pk)
        if resource_pk:
            resources = [r for r in resources if r.resource_pk == resource_pk]
            if not resources:
                raise VisualGroundingError(f"Resource not found in course: {resource_pk}")

        items: list[VisualGroundingItem] = []
        all_visuals = 0
        all_critical = 0
        all_relevant = 0
        reused_count = 0
        failed_count = 0

        for resource in resources:
            suffix = Path(resource.file_name or resource.file_path_or_url).suffix.lower()
            if suffix not in self.SUPPORTED_SUFFIXES:
                continue
            version = self.repository.get_latest_resource_version(resource.resource_pk)
            if version is None or version.parse_status not in {"PARSED", "PARSED_WITH_WARNING"}:
                continue

            existing = self.repository.list_resource_visuals(version_pk=version.version_pk)
            if not force and self._is_reusable(existing):
                critical = sum(v.importance == "VISUAL_CRITICAL" for v in existing)
                relevant = sum(v.importance in {"VISUAL_RELEVANT", "VISUAL_CRITICAL"} for v in existing)
                items.append(
                    VisualGroundingItem(
                        resource_pk=resource.resource_pk,
                        version_pk=version.version_pk,
                        display_name=resource.file_name or resource.file_path_or_url,
                        resource_type=resource.resource_type,
                        visual_count=len(existing),
                        critical_count=critical,
                        relevant_count=relevant,
                        reused=True,
                        status="GROUNDED",
                        renderer=existing[0].renderer if existing else None,
                    )
                )
                all_visuals += len(existing)
                all_critical += critical
                all_relevant += relevant
                reused_count += 1
                continue

            source = self._source_path(resource, version)
            output_dir = self._output_dir(
                course_code=course.course_code,
                term=course.term,
                resource_pk=resource.resource_pk,
                version_pk=version.version_pk,
            )
            if force and output_dir.exists():
                shutil.rmtree(output_dir)
            try:
                rendered = self._render_resource(source, output_dir)
                payloads = [_visual_payload(item) for item in rendered]
                rows = self.repository.replace_resource_visuals(
                    version_pk=version.version_pk,
                    resource_pk=resource.resource_pk,
                    visuals=payloads,
                )
                critical = sum(v.importance.value == "VISUAL_CRITICAL" for v in rendered)
                relevant = sum(v.importance.value in {"VISUAL_RELEVANT", "VISUAL_CRITICAL"} for v in rendered)
                items.append(
                    VisualGroundingItem(
                        resource_pk=resource.resource_pk,
                        version_pk=version.version_pk,
                        display_name=resource.file_name or resource.file_path_or_url,
                        resource_type=resource.resource_type,
                        visual_count=len(rows),
                        critical_count=critical,
                        relevant_count=relevant,
                        reused=False,
                        status="GROUNDED",
                        renderer=rendered[0].renderer if rendered else None,
                    )
                )
                all_visuals += len(rows)
                all_critical += critical
                all_relevant += relevant
            except Exception as exc:
                failed_count += 1
                items.append(
                    VisualGroundingItem(
                        resource_pk=resource.resource_pk,
                        version_pk=version.version_pk,
                        display_name=resource.file_name or resource.file_path_or_url,
                        resource_type=resource.resource_type,
                        visual_count=0,
                        critical_count=0,
                        relevant_count=0,
                        reused=False,
                        status="FAILED",
                        renderer=None,
                        warnings=(str(exc),),
                    )
                )
                if fail_fast:
                    raise VisualGroundingError(str(exc)) from exc

        manifest = self._manifest_path(course.course_code, course.term)
        _atomic_json(
            manifest,
            {
                "schema_version": "1.0",
                "course": {"code": course.course_code, "term": course.term},
                "resource_count": len(items),
                "visual_count": all_visuals,
                "critical_count": all_critical,
                "relevant_count": all_relevant,
                "reused_count": reused_count,
                "failed_count": failed_count,
                "items": [asdict(item) for item in items],
                "generated_at": _utc_now(),
            },
        )
        return VisualGroundingResult(
            course_code=course.course_code,
            term=course.term,
            resource_count=len(items),
            visual_count=all_visuals,
            critical_count=all_critical,
            relevant_count=all_relevant,
            reused_count=reused_count,
            failed_count=failed_count,
            manifest_path=manifest,
            items=tuple(items),
        )
