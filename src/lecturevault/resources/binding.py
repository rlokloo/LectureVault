from __future__ import annotations

from dataclasses import dataclass
import hashlib
import mimetypes
from pathlib import Path
from typing import Iterable

from lecturevault.config import AppConfig, CourseConfig
from lecturevault.db.models import LectureResourceBinding, Resource, ResourceVersion
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.lexicon.processor import CourseLexiconProcessor
from lecturevault.visual.processor import VisualGroundingProcessor

from .models import ResourceCandidate
from .processor import ResourceIngestionProcessor
from .selection import SUPPORTED_LECTURE_RESOURCE_EXTENSIONS, normalized_path_key


class ResourceBindingError(RuntimeError):
    pass


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class PreparedLectureResource:
    path: str
    resource_pk: str
    version_pk: str
    display_name: str
    resource_type: str
    sha256: str
    reused: bool
    visual_grounded: bool


@dataclass(frozen=True)
class BoundLectureResource:
    binding: LectureResourceBinding
    resource: Resource
    version: ResourceVersion


class LectureResourceBindingService:
    """Resolve arbitrary user-selected files into stable LectureVault resources.

    Existing registered resources are reused by SHA-256. New files are parsed
    through Stage 5 and, for PDF/PPTX, rendered through Stage 5.5A before they
    can be bound as PRIMARY evidence for a lecture.
    """

    def __init__(
        self,
        *,
        app_config: AppConfig,
        repository: LectureVaultRepository,
        courses: Iterable[CourseConfig],
    ) -> None:
        self.app_config = app_config
        self.repository = repository
        self.courses = list(courses)
        self.ingestion = ResourceIngestionProcessor(
            app_config=app_config,
            repository=repository,
            courses=self.courses,
        )
        self.visuals = VisualGroundingProcessor(
            app_config=app_config,
            repository=repository,
            courses=self.courses,
        )
        self.lexicon = CourseLexiconProcessor(
            app_config=app_config,
            repository=repository,
            courses=self.courses,
        )

    def _course_config(self, course_code: str, term: str) -> CourseConfig:
        code_u = course_code.strip().upper()
        term_u = term.strip().upper()
        for course in self.courses:
            if course.code == code_u and course.term == term_u:
                return course
        raise ResourceBindingError(f"Configured course not found: {code_u}/{term_u}")

    def prepare_files(
        self,
        *,
        course_code: str,
        term: str,
        paths: Iterable[str | Path],
    ) -> tuple[PreparedLectureResource, ...]:
        course_cfg = self._course_config(course_code, term)
        course = self.repository.get_course(course_cfg.code, course_cfg.term)
        if course is None:
            course = self.repository.ensure_course(course_cfg)

        prepared: list[PreparedLectureResource] = []
        new_resource_added = False
        seen: set[str] = set()
        for raw in paths:
            path = Path(raw).expanduser().resolve()
            key = normalized_path_key(path)
            if key in seen:
                continue
            seen.add(key)
            if not path.exists() or not path.is_file():
                raise ResourceBindingError(f"Lecture resource file not found: {path}")
            suffix = path.suffix.lower()
            if suffix not in SUPPORTED_LECTURE_RESOURCE_EXTENSIONS:
                raise ResourceBindingError(f"Unsupported lecture resource type: {path.suffix}")
            sha256 = _sha256_file(path)

            existing = self.repository.find_resource_version_by_sha_for_course(
                course_pk=course.course_pk,
                sha256=sha256,
            )
            reused = existing is not None
            if existing is not None:
                resource, version = existing
            else:
                # If this path already belongs to a Stage 5 course resource but
                # its bytes changed since the last ingestion, retain the logical
                # resource type instead of silently converting it into a generic
                # LECTURE_ATTACHMENT.
                existing_path_resource = self.repository.get_resource_by_path(
                    course_pk=course.course_pk,
                    file_path_or_url=str(path),
                )
                resource_type = (
                    existing_path_resource.resource_type
                    if existing_path_resource is not None
                    else "LECTURE_ATTACHMENT"
                )
                mime_type, _ = mimetypes.guess_type(path.name)
                item = self.ingestion.ingest_candidate(
                    course_code=course_cfg.code,
                    term=course_cfg.term,
                    candidate=ResourceCandidate(
                        resource_type=resource_type,
                        source=str(path),
                        display_name=path.name,
                        mime_type=mime_type,
                        is_url=False,
                        metadata={"attached_via": "lecture_resource_picker"},
                    ),
                )
                if item.parse_status not in {"PARSED", "PARSED_WITH_WARNING"}:
                    raise ResourceBindingError(
                        f"Could not parse lecture resource {path.name}: {item.parse_status}"
                    )
                resource = self.repository.get_resource(item.resource_pk)
                version = self.repository.get_resource_version(item.version_pk)
                if resource is None or version is None:
                    raise ResourceBindingError(f"Resource registration failed: {path}")
                new_resource_added = True

            visual_grounded = False
            if suffix in {".pdf", ".pptx"}:
                result = self.visuals.ground(
                    course_code=course_cfg.code,
                    term=course_cfg.term,
                    resource_pk=resource.resource_pk,
                )
                if result.failed_count:
                    raise ResourceBindingError(
                        f"Visual grounding failed for {path.name}. Inspect Stage 5.5 logs."
                    )
                visual_grounded = result.resource_count > 0

            prepared.append(
                PreparedLectureResource(
                    path=str(path),
                    resource_pk=resource.resource_pk,
                    version_pk=version.version_pk,
                    display_name=path.name,
                    resource_type=resource.resource_type,
                    sha256=sha256,
                    reused=reused,
                    visual_grounded=visual_grounded,
                )
            )
        if new_resource_added:
            # A new attachment changes the course corpus. Refresh the lexicon once
            # after the entire picker batch, so PRIMARY routing can immediately use
            # terms from the newly attached material.
            self.lexicon.build(
                course_code=course_cfg.code,
                term=course_cfg.term,
            )
        return tuple(prepared)

    def bind_prepared(
        self,
        *,
        lecture_id: str,
        prepared: Iterable[PreparedLectureResource],
    ) -> tuple[LectureResourceBinding, ...]:
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise ResourceBindingError(f"Lecture not found: {lecture_id}")
        bindings: list[LectureResourceBinding] = []
        for item in prepared:
            resource = self.repository.get_resource(item.resource_pk)
            if resource is None:
                raise ResourceBindingError(f"Prepared resource no longer exists: {item.resource_pk}")
            if resource.course_pk != lecture.course_pk:
                raise ResourceBindingError(
                    f"Resource {item.display_name} belongs to a different course."
                )
            bindings.append(
                self.repository.upsert_lecture_resource_binding(
                    lecture_pk=lecture.lecture_pk,
                    resource_pk=item.resource_pk,
                    version_pk=item.version_pk,
                    role="PRIMARY",
                    selected_by="USER",
                )
            )
        return tuple(bindings)

    def prepare_and_bind(
        self,
        *,
        lecture_id: str,
        paths: Iterable[str | Path],
    ) -> tuple[LectureResourceBinding, ...]:
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise ResourceBindingError(f"Lecture not found: {lecture_id}")
        course = self.repository.get_course_by_pk(lecture.course_pk)
        if course is None:
            raise ResourceBindingError(f"Course missing for lecture: {lecture_id}")
        prepared = self.prepare_files(
            course_code=course.course_code,
            term=course.term,
            paths=paths,
        )
        return self.bind_prepared(lecture_id=lecture_id, prepared=prepared)

    def list_bound(self, lecture_id: str) -> tuple[BoundLectureResource, ...]:
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise ResourceBindingError(f"Lecture not found: {lecture_id}")
        output: list[BoundLectureResource] = []
        for binding in self.repository.list_lecture_resource_bindings(lecture.lecture_pk):
            resource = self.repository.get_resource(binding.resource_pk)
            version = self.repository.get_resource_version(binding.version_pk)
            if resource is None or version is None:
                continue
            output.append(BoundLectureResource(binding=binding, resource=resource, version=version))
        return tuple(output)

    def unbind(self, *, lecture_id: str, resource_pk: str) -> bool:
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise ResourceBindingError(f"Lecture not found: {lecture_id}")
        return self.repository.delete_lecture_resource_binding(
            lecture_pk=lecture.lecture_pk,
            resource_pk=resource_pk,
        )

    def unbind_all(self, *, lecture_id: str) -> int:
        """Remove all explicit PRIMARY bindings without deleting resources or versions."""
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise ResourceBindingError(f"Lecture not found: {lecture_id}")
        bindings = self.repository.list_lecture_resource_bindings(lecture.lecture_pk)
        removed = 0
        for binding in bindings:
            removed += int(
                self.repository.delete_lecture_resource_binding(
                    lecture_pk=lecture.lecture_pk,
                    resource_pk=binding.resource_pk,
                )
            )
        return removed
