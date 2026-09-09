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
    window.close()
    app.processEvents()
