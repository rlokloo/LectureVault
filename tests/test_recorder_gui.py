import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication

from lecturevault.config import CourseConfig
from lecturevault.recorder.device_manager import DeviceProbeResult, InputDevice
from lecturevault.recorder.recorder_gui import RecorderWindow


class FakeController:
    is_active = False
    position_sec = 0.0
    input_level = 0.0

    def next_sequence(self, course_code, term):
        return 8

    def probe_devices(self):
        return [
            DeviceProbeResult(
                device=InputDevice(
                    device_id=9,
                    name="Microphone Array",
                    hostapi="Windows WASAPI",
                    max_input_channels=2,
                    default_sample_rate=48000.0,
                ),
                usable=True,
                sample_rate=48000,
                recommended=True,
            )
        ]


def test_recorder_window_constructs_with_recommended_device():
    app = QApplication.instance() or QApplication([])
    course = CourseConfig(
        code="TSDA",
        slug="time_series_data_analysis",
        term="2026F",
        name_ko="시계열데이터분석및실습",
        name_en="Time Series Data Analysis and Practice",
        professor_id="Professor N",
        lectures_per_week=2,
        default_duration_min=120,
        total_weeks=15,
    )
    window = RecorderWindow(controller=FakeController(), courses=[course])
    assert window.windowTitle() == "LectureVault Recorder"
    assert window.sequence_spin.value() == 8
    assert window.device_combo.currentData() == 9
    assert "USABLE" in window.device_details.text()
    assert window.resource_list.count() == 0
    assert window.add_resource_button.text().startswith("+")
    assert "Manage Existing Lecture" in window.manage_existing_resources_button.text()
    window.close()
    app.processEvents()


def test_resource_picker_accumulates_cancel_preserves_deduplicates_tooltips_remove_and_clear(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    app = QApplication.instance() or QApplication([])
    course = CourseConfig(
        code="TSDA",
        slug="time_series_data_analysis",
        term="2026F",
        name_ko="시계열데이터분석및실습",
        name_en="Time Series Data Analysis and Practice",
        professor_id="Professor N",
        lectures_per_week=2,
        default_duration_min=120,
        total_weeks=15,
    )
    window = RecorderWindow(controller=FakeController(), courses=[course])

    first = tmp_path / "dir_a" / "slide.pdf"
    second = tmp_path / "dir_b" / "lab.ipynb"
    first.parent.mkdir()
    second.parent.mkdir()
    first.write_bytes(b"pdf")
    second.write_text("{}", encoding="utf-8")

    prepared_batches = []
    monkeypatch.setattr(
        window,
        "_prepare_resource_paths",
        lambda paths: prepared_batches.append(tuple(paths)),
    )

    responses = iter([
        ([str(first)], ""),
        ([str(second)], ""),
        ([str(first)], ""),
        ([], ""),
    ])
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileNames",
        lambda *args, **kwargs: next(responses),
    )

    window.add_resource_files()
    window.add_resource_files()
    window.add_resource_files()
    before_cancel = window.resource_list.count()
    window.add_resource_files()

    assert before_cancel == 2
    assert window.resource_list.count() == 2
    assert window._resource_selection.paths() == (str(first.resolve()), str(second.resolve()))
    assert prepared_batches == [(str(first.resolve()),), (str(second.resolve()),)]
    assert window.resource_list.item(0).text().endswith("slide.pdf")
    assert window.resource_list.item(1).text().endswith("lab.ipynb")
    assert str(first.resolve()) in window.resource_list.item(0).toolTip()
    assert str(second.resolve()) in window.resource_list.item(1).toolTip()

    window.resource_list.item(0).setSelected(True)
    window.remove_selected_resources()
    assert window._resource_selection.paths() == (str(second.resolve()),)

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    window.clear_resources()
    assert window.resource_list.count() == 0
    assert window._resource_selection.paths() == ()

    window.close()
    app.processEvents()


def test_existing_lecture_dialog_clear_all_is_relation_only(monkeypatch):
    from types import SimpleNamespace
    from PySide6.QtWidgets import QMessageBox
    from lecturevault.recorder.recorder_gui import ExistingLectureResourceDialog

    app = QApplication.instance() or QApplication([])

    class FakeService:
        def __init__(self):
            self.items = [
                SimpleNamespace(
                    binding=SimpleNamespace(binding_pk="binding_1"),
                    resource=SimpleNamespace(
                        resource_pk="resource_1",
                        resource_type="LECTURE_SLIDE",
                        file_name="slide.pptx",
                        file_path_or_url="C:/course/slide.pptx",
                    ),
                    version=SimpleNamespace(version_pk="resourcever_1"),
                ),
                SimpleNamespace(
                    binding=SimpleNamespace(binding_pk="binding_2"),
                    resource=SimpleNamespace(
                        resource_pk="resource_2",
                        resource_type="LAB_PRACTICE",
                        file_name="lab.ipynb",
                        file_path_or_url="C:/course/lab.ipynb",
                    ),
                    version=SimpleNamespace(version_pk="resourcever_2"),
                ),
            ]
            self.unbind_all_calls = 0

        def list_bound(self, lecture_id):
            return tuple(self.items)

        def unbind_all(self, *, lecture_id):
            self.unbind_all_calls += 1
            count = len(self.items)
            self.items.clear()
            return count

    service = FakeService()
    dialog = ExistingLectureResourceDialog(
        service=service,
        lecture_id="TSDA-2026F-20260910-L01",
    )
    assert dialog.list_widget.count() == 2
    assert dialog.clear_all_button.text() == "Clear All"
    assert "resourcever_1" in dialog.list_widget.item(0).toolTip()

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    dialog._clear_all()
    assert service.unbind_all_calls == 1
    assert dialog.list_widget.count() == 0
    dialog.close()
    app.processEvents()
