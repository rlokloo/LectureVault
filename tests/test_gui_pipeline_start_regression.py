from types import SimpleNamespace

import pytest

from lecturevault.recorder.recorder_gui import (
    LecturePipelineThread,
    RecorderWindow,
)


class FakeButton:
    def __init__(self):
        self.enabled = False

    def setEnabled(self, value):
        self.enabled = bool(value)

    def isEnabled(self):
        return self.enabled


class FakeLabel:
    def __init__(self):
        self.text = ""

    def setText(self, value):
        self.text = value


class FakeThread:
    def isRunning(self):
        return True


def ready_window():
    return SimpleNamespace(
        controller=SimpleNamespace(is_active=False),
        pipeline_config=object(),
        pipeline_repository=object(),
        _ready_lecture_id="TEST-L03",
        _resources_bound_for_lecture=True,
        _stage3_failed=False,
        _pipeline_started_lectures=set(),
        _processing_thread=None,
        _import_thread=None,
        _resource_thread=None,
        _pipeline_thread=None,
        process_lecture_button=FakeButton(),
        pipeline_status_label=FakeLabel(),
    )


def update(window):
    RecorderWindow._update_pipeline_button(window)
    return window.process_lecture_button.isEnabled()


def test_ready_lecture_enables_pipeline():
    window = ready_window()

    assert update(window) is True
    assert "TEST-L03" in window.pipeline_status_label.text


@pytest.mark.parametrize(
    "field,value",
    [
        ("_ready_lecture_id", None),
        ("_resources_bound_for_lecture", False),
        ("_stage3_failed", True),
        ("pipeline_config", None),
        ("pipeline_repository", None),
    ],
)
def test_incomplete_lecture_blocks_pipeline(field, value):
    window = ready_window()
    setattr(window, field, value)

    assert update(window) is False


def test_active_recording_blocks_pipeline():
    window = ready_window()
    window.controller.is_active = True

    assert update(window) is False


@pytest.mark.parametrize(
    "field",
    [
        "_processing_thread",
        "_import_thread",
        "_resource_thread",
        "_pipeline_thread",
    ],
)
def test_running_worker_blocks_pipeline(field):
    window = ready_window()
    setattr(window, field, FakeThread())

    assert update(window) is False


def test_already_started_lecture_blocks_duplicate_start():
    window = ready_window()
    window._pipeline_started_lectures.add("TEST-L03")

    assert update(window) is False


def test_pipeline_worker_reports_success():
    expected = SimpleNamespace(
        pipeline_run_pk="test_pipeline",
        status="COMPLETED",
    )

    received = []

    service = SimpleNamespace(
        start_pipeline=lambda lecture_id: expected
    )

    worker = LecturePipelineThread(
        service=service,
        lecture_id="TEST-L03",
    )

    worker.succeeded.connect(received.append)
    worker.run()

    assert received == [expected]


def test_pipeline_worker_reports_failure():
    received = []

    def fail(lecture_id):
        raise RuntimeError("simulated pipeline failure")

    service = SimpleNamespace(start_pipeline=fail)

    worker = LecturePipelineThread(
        service=service,
        lecture_id="TEST-L03",
    )

    worker.failed.connect(received.append)
    worker.run()

    assert len(received) == 1
    assert "simulated pipeline failure" in received[0]
