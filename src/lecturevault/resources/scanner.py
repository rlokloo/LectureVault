from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import configparser
import mimetypes

import yaml

from .models import ResourceCandidate


RESOURCE_DIR_TYPES = {
    "syllabus": "SYLLABUS",
    "lecture_slide": "LECTURE_SLIDE",
    "lab_practice": "LAB_PRACTICE",
    "reference": "REFERENCE",
    "assignment": "ASSIGNMENT",
}

SUPPORTED_EXTENSIONS = {".pdf", ".pptx", ".ipynb", ".csv", ".xlsx", ".docx", ".url"}


@dataclass(frozen=True)
class ResourceScanResult:
    candidates: tuple[ResourceCandidate, ...]
    skipped: tuple[str, ...]


def _classify(parent_name: str, suffix: str) -> str:
    base = RESOURCE_DIR_TYPES[parent_name]
    if parent_name == "assignment" and suffix in {".csv", ".xlsx", ".docx"}:
        return "ASSIGNMENT_DATA"
    if parent_name == "reference" and suffix == ".url":
        return "REFERENCE_LINK"
    return base


def _read_windows_url(path: Path) -> str | None:
    parser = configparser.ConfigParser()
    try:
        parser.read(path, encoding="utf-8")
    except UnicodeDecodeError:
        parser.read(path, encoding="cp949")
    if parser.has_option("InternetShortcut", "URL"):
        return parser.get("InternetShortcut", "URL").strip()
    return None


def _links_from_yaml(path: Path) -> list[ResourceCandidate]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    items = raw.get("links", []) if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return []
    result: list[ResourceCandidate] = []
    for index, item in enumerate(items):
        if isinstance(item, str):
            url = item.strip()
            title = url
            metadata = {"registry_path": str(path.resolve()), "registry_index": index}
        elif isinstance(item, dict):
            url = str(item.get("url", "")).strip()
            title = str(item.get("title") or url).strip()
            metadata = {k: v for k, v in item.items() if k != "url"}
            metadata.update({"registry_path": str(path.resolve()), "registry_index": index})
        else:
            continue
        if not url:
            continue
        result.append(
            ResourceCandidate(
                resource_type="REFERENCE_LINK",
                source=url,
                display_name=title,
                mime_type="text/uri-list",
                is_url=True,
                metadata=metadata,
            )
        )
    return result


def scan_course_resources(course_root: Path) -> ResourceScanResult:
    resources_root = course_root / "resources"
    candidates: list[ResourceCandidate] = []
    skipped: list[str] = []

    for directory_name, _ in RESOURCE_DIR_TYPES.items():
        directory = resources_root / directory_name
        if not directory.exists():
            continue
        for path in sorted(p for p in directory.rglob("*") if p.is_file()):
            if path.name.startswith("."):
                continue
            if directory_name == "reference" and path.name.lower() in {"links.yaml", "links.yml"}:
                try:
                    candidates.extend(_links_from_yaml(path))
                except Exception as exc:
                    skipped.append(f"{path}:LINK_REGISTRY_ERROR:{type(exc).__name__}")
                continue

            suffix = path.suffix.lower()
            if suffix not in SUPPORTED_EXTENSIONS:
                skipped.append(f"{path}:UNSUPPORTED_EXTENSION")
                continue
            if suffix == ".url":
                url = _read_windows_url(path)
                if not url:
                    skipped.append(f"{path}:INVALID_URL_SHORTCUT")
                    continue
                candidates.append(
                    ResourceCandidate(
                        resource_type="REFERENCE_LINK",
                        source=url,
                        display_name=path.stem,
                        mime_type="text/uri-list",
                        is_url=True,
                        metadata={"shortcut_path": str(path.resolve())},
                    )
                )
                continue

            mime_type, _ = mimetypes.guess_type(path.name)
            candidates.append(
                ResourceCandidate(
                    resource_type=_classify(directory_name, suffix),
                    source=str(path.resolve()),
                    display_name=path.name,
                    mime_type=mime_type,
                    is_url=False,
                    metadata={"resource_directory": directory_name},
                )
            )

    unique: dict[tuple[str, str], ResourceCandidate] = {}
    for candidate in candidates:
        unique[(candidate.resource_type, candidate.source)] = candidate
    return ResourceScanResult(candidates=tuple(unique.values()), skipped=tuple(skipped))
