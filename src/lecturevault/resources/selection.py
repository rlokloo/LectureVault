from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os


SUPPORTED_LECTURE_RESOURCE_EXTENSIONS = {
    ".pdf", ".pptx", ".ipynb", ".docx", ".csv", ".xlsx"
}


def normalized_path_key(path: str | Path) -> str:
    resolved = Path(path).expanduser().resolve()
    return os.path.normcase(str(resolved))


@dataclass(frozen=True)
class SelectedResourcePath:
    path: str
    display_name: str


class ResourceSelectionModel:
    """Accumulative, order-preserving file selection for the recorder GUI.

    Adding a new batch never clears previous selections. Duplicate paths are
    ignored using Windows-friendly normalized absolute path semantics.
    """

    def __init__(self) -> None:
        self._items: list[SelectedResourcePath] = []
        self._keys: set[str] = set()

    def add_paths(self, paths: list[str] | tuple[str, ...]) -> tuple[SelectedResourcePath, ...]:
        added: list[SelectedResourcePath] = []
        for raw in paths:
            path = Path(raw).expanduser().resolve()
            if path.suffix.lower() not in SUPPORTED_LECTURE_RESOURCE_EXTENSIONS:
                continue
            key = normalized_path_key(path)
            if key in self._keys:
                continue
            item = SelectedResourcePath(path=str(path), display_name=path.name)
            self._items.append(item)
            self._keys.add(key)
            added.append(item)
        return tuple(added)

    def remove_paths(self, paths: list[str] | tuple[str, ...]) -> None:
        remove = {normalized_path_key(path) for path in paths}
        self._items = [item for item in self._items if normalized_path_key(item.path) not in remove]
        self._keys = {normalized_path_key(item.path) for item in self._items}

    def clear(self) -> None:
        self._items.clear()
        self._keys.clear()

    def paths(self) -> tuple[str, ...]:
        return tuple(item.path for item in self._items)

    def items(self) -> tuple[SelectedResourcePath, ...]:
        return tuple(self._items)

    def __len__(self) -> int:
        return len(self._items)
