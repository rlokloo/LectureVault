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

from .models import ResourceCandidate, ResourceIngestionItem, ResourceIngestionResult
from .registry import ResourceParserRegistry
from .scanner import scan_course_resources


class ResourceIngestionError(RuntimeError):
    pass


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    temp.replace(path)


class ResourceIngestionProcessor:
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
        self.config = app_config.resource_ingestion
        self.registry = ResourceParserRegistry(self.config)

    def _course_config(self, code: str, term: str) -> CourseConfig:
        code_u = code.strip().upper()
        term_u = term.strip().upper()
        for course in self.courses:
            if course.code == code_u and course.term == term_u:
                return course
        raise ResourceIngestionError(f"Configured course not found: {code_u}/{term_u}")

    def _preserve_file(
        self,
        *,
        candidate: ResourceCandidate,
        resource_pk: str,
        sha256: str,
    ) -> Path | None:
        if candidate.is_url or not self.config.preserve_source_copies:
            return None
        source = Path(candidate.source)
        target_dir = (
            self.app_config.paths.data_dir
            / "resources"
            / "source"
            / resource_pk
            / sha256[:12]
        )
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / source.name
        if not target.exists() or _sha256_file(target) != sha256:
            temp = target.with_suffix(target.suffix + ".tmp")
            shutil.copy2(source, temp)
            if _sha256_file(temp) != sha256:
                temp.unlink(missing_ok=True)
                raise ResourceIngestionError(f"Preserved copy hash mismatch: {source}")
            temp.replace(target)
        return target

    def _parsed_artifact_path(
        self,
        *,
        course_code: str,
        term: str,
        resource_pk: str,
        sha256: str,
        parser_version: str,
    ) -> Path:
        safe_version = parser_version.replace("/", "_").replace("\\", "_")
        return (
            self.app_config.paths.data_dir
            / "resources"
            / "parsed"
            / f"{course_code}-{term}"
            / resource_pk
            / f"{sha256[:12]}_{safe_version}.json"
        )

    def _resource_payload(
        self,
        *,
        course: CourseConfig,
        resource_pk: str,
        version_pk: str,
        candidate: ResourceCandidate,
        sha256: str,
        file_size: int | None,
        preserved_path: Path | None,
        parsed,
        parse_status: str,
    ) -> dict[str, Any]:
        return {
            "schema_version": "1.0",
            "resource_pk": resource_pk,
            "version_pk": version_pk,
            "course": {
                "code": course.code,
                "term": course.term,
                "name_en": course.name_en,
                "name_ko": course.name_ko,
            },
            "resource_type": candidate.resource_type,
            "source": {
                "source_path_or_url": candidate.source,
                "display_name": candidate.display_name,
                "mime_type": candidate.mime_type,
                "is_url": candidate.is_url,
                "sha256": sha256,
                "file_size": file_size,
                "preserved_path": str(preserved_path.resolve()) if preserved_path else None,
                "metadata": candidate.metadata,
            },
            "parser": {
                "name": parsed.parser_name,
                "version": parsed.parser_version,
            },
            "parse_status": parse_status,
            "warnings": list(parsed.warnings),
            "metadata": parsed.metadata,
            "blocks": [asdict(block) for block in parsed.blocks],
            "parsed_at": _utc_now(),
        }

    def _ingest_one(
        self,
        *,
        course_cfg: CourseConfig,
        course_pk: str,
        candidate: ResourceCandidate,
        force: bool,
    ) -> ResourceIngestionItem:
        source_path = candidate.source_path
        if candidate.is_url:
            signature = json.dumps(
                {
                    "url": candidate.source,
                    "display_name": candidate.display_name,
                    "metadata": candidate.metadata,
                },
                ensure_ascii=False,
                sort_keys=True,
                default=str,
            )
            sha256 = _sha256_text(signature)
            file_size = None
        else:
            if source_path is None or not source_path.exists():
                raise ResourceIngestionError(f"Resource file not found: {candidate.source}")
            sha256 = _sha256_file(source_path)
            file_size = source_path.stat().st_size

        parser = self.registry.resolve(candidate)
        if parser is None:
            resource = self.repository.ensure_resource(
                course_pk=course_pk,
                resource_type=candidate.resource_type,
                file_path_or_url=candidate.source,
                file_name=candidate.display_name,
                mime_type=candidate.mime_type,
                sha256=sha256,
                parse_status="UNSUPPORTED",
            )
            return ResourceIngestionItem(
                resource_pk=resource.resource_pk,
                version_pk="",
                resource_type=candidate.resource_type,
                display_name=candidate.display_name,
                source=candidate.source,
                sha256=sha256,
                parse_status="UNSUPPORTED",
                block_count=0,
                reused=False,
                parsed_artifact_path=None,
                warnings=("NO_PARSER",),
            )

        resource = self.repository.ensure_resource(
            course_pk=course_pk,
            resource_type=candidate.resource_type,
            file_path_or_url=candidate.source,
            file_name=candidate.display_name,
            mime_type=candidate.mime_type,
            sha256=sha256,
            parse_status="DISCOVERED",
        )

        existing = self.repository.get_resource_version_by_hash(
            resource.resource_pk,
            sha256,
            parser_version=parser.version,
        )
        if (
            not force
            and existing is not None
            and existing.parse_status in {"PARSED", "PARSED_WITH_WARNING"}
            and existing.parsed_artifact_path
            and Path(existing.parsed_artifact_path).exists()
        ):
            self.repository.update_resource_status(
                resource.resource_pk,
                sha256=sha256,
                parse_status=existing.parse_status,
                indexed_at=existing.indexed_at,
            )
            block_count = len(
                self.repository.list_resource_blocks(version_pk=existing.version_pk)
            )
            return ResourceIngestionItem(
                resource_pk=resource.resource_pk,
                version_pk=existing.version_pk,
                resource_type=candidate.resource_type,
                display_name=candidate.display_name,
                source=candidate.source,
                sha256=sha256,
                parse_status=existing.parse_status,
                block_count=block_count,
                reused=True,
                parsed_artifact_path=existing.parsed_artifact_path,
                warnings=(),
            )

        preserved = self._preserve_file(
            candidate=candidate,
            resource_pk=resource.resource_pk,
            sha256=sha256,
        )

        try:
            parsed = parser.parse(candidate, max_block_chars=self.config.max_block_chars)
            parse_status = "PARSED_WITH_WARNING" if parsed.warnings else "PARSED"
            indexed_at = _utc_now()
            artifact_path = self._parsed_artifact_path(
                course_code=course_cfg.code,
                term=course_cfg.term,
                resource_pk=resource.resource_pk,
                sha256=sha256,
                parser_version=parsed.parser_version,
            )
            version = self.repository.create_resource_version(
                resource_pk=resource.resource_pk,
                sha256=sha256,
                preserved_path=preserved,
                file_size=file_size,
                parser_name=parsed.parser_name,
                parser_version=parsed.parser_version,
                parse_status=parse_status,
                parsed_artifact_path=artifact_path,
                warning_count=len(parsed.warnings),
                indexed_at=indexed_at,
            )
            payload = self._resource_payload(
                course=course_cfg,
                resource_pk=resource.resource_pk,
                version_pk=version.version_pk,
                candidate=candidate,
                sha256=sha256,
                file_size=file_size,
                preserved_path=preserved,
                parsed=parsed,
                parse_status=parse_status,
            )
            _atomic_json(artifact_path, payload)
            self.repository.replace_resource_blocks(
                version_pk=version.version_pk,
                resource_pk=resource.resource_pk,
                blocks=[asdict(block) for block in parsed.blocks],
            )
            version = self.repository.create_resource_version(
                resource_pk=resource.resource_pk,
                sha256=sha256,
                preserved_path=preserved,
                file_size=file_size,
                parser_name=parsed.parser_name,
                parser_version=parsed.parser_version,
                parse_status=parse_status,
                parsed_artifact_path=artifact_path,
                warning_count=len(parsed.warnings),
                indexed_at=indexed_at,
            )
            self.repository.update_resource_status(
                resource.resource_pk,
                sha256=sha256,
                parse_status=parse_status,
                indexed_at=indexed_at,
            )
            return ResourceIngestionItem(
                resource_pk=resource.resource_pk,
                version_pk=version.version_pk,
                resource_type=candidate.resource_type,
                display_name=candidate.display_name,
                source=candidate.source,
                sha256=sha256,
                parse_status=parse_status,
                block_count=len(parsed.blocks),
                reused=False,
                parsed_artifact_path=str(artifact_path.resolve()),
                warnings=parsed.warnings,
            )
        except Exception as exc:
            failed_at = _utc_now()
            self.repository.create_resource_version(
                resource_pk=resource.resource_pk,
                sha256=sha256,
                preserved_path=preserved,
                file_size=file_size,
                parser_name=parser.name,
                parser_version=parser.version,
                parse_status="FAILED",
                parsed_artifact_path=None,
                warning_count=1,
                indexed_at=failed_at,
            )
            self.repository.update_resource_status(
                resource.resource_pk,
                sha256=sha256,
                parse_status="FAILED",
                indexed_at=failed_at,
            )
            raise ResourceIngestionError(
                f"Failed to parse {candidate.display_name} with {parser.name}: {exc}"
            ) from exc

    def ingest_candidate(
        self,
        *,
        course_code: str,
        term: str,
        candidate: ResourceCandidate,
        force: bool = False,
    ) -> ResourceIngestionItem:
        """Ingest one explicitly selected resource outside the course folder scan.

        Stage 6.1 uses this for ChatGPT-like file attachments in the recorder GUI.
        The same Stage 5 parser, source snapshot, versioning, and provenance
        contracts are reused instead of creating a second import path.
        """

        course_cfg = self._course_config(course_code, term)
        course = self.repository.get_course(course_cfg.code, course_cfg.term)
        if course is None:
            course = self.repository.ensure_course(course_cfg)
        return self._ingest_one(
            course_cfg=course_cfg,
            course_pk=course.course_pk,
            candidate=candidate,
            force=force,
        )

    def ingest(
        self,
        *,
        course_code: str,
        term: str,
        force: bool = False,
        fail_fast: bool = False,
    ) -> ResourceIngestionResult:
        course_cfg = self._course_config(course_code, term)
        course = self.repository.get_course(course_cfg.code, course_cfg.term)
        if course is None:
            course = self.repository.ensure_course(course_cfg)

        scan = scan_course_resources(self.app_config.paths.courses_dir / course_cfg.slug)
        items: list[ResourceIngestionItem] = []
        failed = 0

        for candidate in scan.candidates:
            try:
                items.append(
                    self._ingest_one(
                        course_cfg=course_cfg,
                        course_pk=course.course_pk,
                        candidate=candidate,
                        force=force,
                    )
                )
            except Exception as exc:
                failed += 1
                items.append(
                    ResourceIngestionItem(
                        resource_pk="",
                        version_pk="",
                        resource_type=candidate.resource_type,
                        display_name=candidate.display_name,
                        source=candidate.source,
                        sha256="",
                        parse_status="FAILED",
                        block_count=0,
                        reused=False,
                        parsed_artifact_path=None,
                        warnings=(str(exc),),
                    )
                )
                if fail_fast:
                    raise

        manifest_path = (
            self.app_config.paths.data_dir
            / "resources"
            / "manifests"
            / f"{course_cfg.code}-{course_cfg.term}"
            / "resource_ingestion_manifest.json"
        )
        payload = {
            "schema_version": "1.0",
            "course": course_cfg.code,
            "term": course_cfg.term,
            "parser_version": self.config.parser_version,
            "created_at": _utc_now(),
            "scan_skipped": list(scan.skipped),
            "items": [asdict(item) for item in items],
        }
        _atomic_json(manifest_path, payload)

        reused_count = sum(1 for item in items if item.reused)
        parsed_count = sum(
            1 for item in items if item.parse_status in {"PARSED", "PARSED_WITH_WARNING"}
        )
        return ResourceIngestionResult(
            course_code=course_cfg.code,
            term=course_cfg.term,
            item_count=len(items),
            parsed_count=parsed_count,
            reused_count=reused_count,
            failed_count=failed,
            skipped_count=len(scan.skipped),
            manifest_path=manifest_path,
            items=tuple(items),
        )
