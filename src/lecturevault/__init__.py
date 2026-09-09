"""LectureVault package."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("lecturevault")
except PackageNotFoundError:  # source tree before editable/install metadata exists
    __version__ = "0+unknown"
