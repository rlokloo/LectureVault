from pathlib import Path

from lecturevault.config import load_app_config, load_courses_config


def test_load_repository_configs():
    root = Path(__file__).resolve().parents[1]
    app = load_app_config(root / "config" / "app.yaml")
    courses = load_courses_config(root / "config" / "courses.yaml")

    assert app.name == "LectureVault"
    assert app.paths.project_root == root
    assert courses[0].code == "TSDA"
    assert courses[0].default_duration_min == 120
