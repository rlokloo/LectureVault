from __future__ import annotations

from datetime import date
import sys

from lecturevault.audio.importer import ExternalAudioImporter, ExternalAudioImportResult
from lecturevault.audio.processor import AudioProcessor, AudioProcessingResult
from lecturevault.config import AppConfig, CourseConfig
from lecturevault.db.repository import LectureVaultRepository

from .controller import RecorderController
from .device_manager import DeviceProbeResult
from .markers import MarkerType

try:
    from PySide6.QtCore import QDate, QThread, QTimer, Qt, Signal
    from PySide6.QtGui import QCloseEvent
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QComboBox,
        QDateEdit,
        QFileDialog,
        QFormLayout,
        QGridLayout,
        QGroupBox,
        QHBoxLayout,
        QLabel,
        QMainWindow,
        QMessageBox,
        QProgressBar,
        QPushButton,
        QSpinBox,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover - runtime dependency path
    raise RuntimeError(
        "PySide6 is required for the Stage 2 GUI. Run `pip install -e \".[dev]\"`."
    ) from exc



class AudioImportThread(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        *,
        importer: ExternalAudioImporter,
        source_path: str,
        course_code: str,
        term: str,
        lecture_sequence: int,
        lecture_date: date,
        process_audio: bool,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.importer = importer
        self.source_path = source_path
        self.course_code = course_code
        self.term = term
        self.lecture_sequence = lecture_sequence
        self.lecture_date = lecture_date
        self.process_audio = process_audio

    def run(self) -> None:
        try:
            result = self.importer.import_audio(
                source_path=self.source_path,
                course_code=self.course_code,
                term=self.term,
                lecture_sequence=self.lecture_sequence,
                lecture_date=self.lecture_date,
                process_audio=self.process_audio,
            )
            self.succeeded.emit(result)
        except Exception as exc:  # pragma: no cover - hardware/UI path
            self.failed.emit(str(exc))


class AudioProcessingThread(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, *, processor: AudioProcessor, lecture_id: str, parent=None) -> None:
        super().__init__(parent)
        self.processor = processor
        self.lecture_id = lecture_id

    def run(self) -> None:
        try:
            result = self.processor.process(lecture_id=self.lecture_id)
            self.succeeded.emit(result)
        except Exception as exc:  # pragma: no cover - exercised in hardware/UI path
            self.failed.emit(str(exc))


def _format_duration(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


class RecorderWindow(QMainWindow):
    def __init__(
        self,
        *,
        controller: RecorderController,
        courses: list[CourseConfig],
        audio_processor: AudioProcessor | None = None,
        audio_importer: ExternalAudioImporter | None = None,
    ) -> None:
        super().__init__()
        self.controller = controller
        self.courses = courses
        self.audio_processor = audio_processor
        self.audio_importer = audio_importer
        self._probes: dict[int, DeviceProbeResult] = {}
        self._paused = False
        self._processing_thread: AudioProcessingThread | None = None
        self._import_thread: AudioImportThread | None = None

        self.setWindowTitle("LectureVault Recorder")
        self.setMinimumWidth(680)

        root = QWidget(self)
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)

        setup_group = QGroupBox("Lecture setup")
        setup_form = QFormLayout(setup_group)

        self.course_combo = QComboBox()
        for course in courses:
            self.course_combo.addItem(
                f"{course.name_en} ({course.code}/{course.term})",
                (course.code, course.term),
            )
        self.course_combo.currentIndexChanged.connect(self._refresh_sequence)
        setup_form.addRow("Course", self.course_combo)

        self.date_edit = QDateEdit(QDate.currentDate())
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("yyyy-MM-dd")
        setup_form.addRow("Date", self.date_edit)

        self.sequence_spin = QSpinBox()
        self.sequence_spin.setRange(1, 9999)
        setup_form.addRow("Lecture sequence", self.sequence_spin)

        device_row = QWidget()
        device_layout = QHBoxLayout(device_row)
        device_layout.setContentsMargins(0, 0, 0, 0)
        self.device_combo = QComboBox()
        self.refresh_devices_button = QPushButton("Refresh / Probe")
        self.refresh_devices_button.clicked.connect(self.refresh_devices)
        self.device_combo.currentIndexChanged.connect(self._update_device_details)
        device_layout.addWidget(self.device_combo, 1)
        device_layout.addWidget(self.refresh_devices_button)
        setup_form.addRow("Microphone", device_row)

        self.device_details = QLabel("Not probed")
        self.device_details.setWordWrap(True)
        setup_form.addRow("Device status", self.device_details)

        self.auto_process_checkbox = QCheckBox(
            "Process audio automatically after recording (Stage 3)"
        )
        self.auto_process_checkbox.setChecked(True)
        self.auto_process_checkbox.setEnabled(audio_processor is not None)
        self.auto_process_checkbox.setToolTip(
            "Run validation, quality analysis, VAD, and chunking after the WAV is finalized."
        )
        setup_form.addRow("Pipeline", self.auto_process_checkbox)

        self.import_audio_button = QPushButton("Import Existing Recording…")
        self.import_audio_button.setEnabled(audio_importer is not None)
        self.import_audio_button.setToolTip(
            "Preserve an existing Windows Recorder/audio file and normalize it into LectureVault."
        )
        self.import_audio_button.clicked.connect(self.import_existing_audio)
        setup_form.addRow("Existing audio", self.import_audio_button)
        layout.addWidget(setup_group)

        monitor_group = QGroupBox("Recording")
        monitor_layout = QVBoxLayout(monitor_group)
        self.timer_label = QLabel("00:00:00")
        self.timer_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = self.timer_label.font()
        font.setPointSize(max(font.pointSize() + 12, 24))
        font.setBold(True)
        self.timer_label.setFont(font)
        monitor_layout.addWidget(self.timer_label)

        meter_row = QHBoxLayout()
        meter_row.addWidget(QLabel("Input level"))
        self.input_meter = QProgressBar()
        self.input_meter.setRange(0, 100)
        self.input_meter.setValue(0)
        self.input_meter.setTextVisible(False)
        meter_row.addWidget(self.input_meter, 1)
        monitor_layout.addLayout(meter_row)

        control_row = QHBoxLayout()
        self.start_button = QPushButton("Start Recording")
        self.pause_button = QPushButton("Pause")
        self.resume_button = QPushButton("Resume")
        self.stop_button = QPushButton("Stop & Save")
        self.start_button.clicked.connect(self.start_recording)
        self.pause_button.clicked.connect(self.pause_recording)
        self.resume_button.clicked.connect(self.resume_recording)
        self.stop_button.clicked.connect(self.stop_recording)
        for button in (
            self.start_button,
            self.pause_button,
            self.resume_button,
            self.stop_button,
        ):
            control_row.addWidget(button)
        monitor_layout.addLayout(control_row)

        marker_grid = QGridLayout()
        self.important_button = QPushButton("★ Important")
        self.unclear_button = QPushButton("? Unclear")
        self.exam_button = QPushButton("! Exam")
        self.important_button.clicked.connect(
            lambda: self.add_marker(MarkerType.IMPORTANT)
        )
        self.unclear_button.clicked.connect(lambda: self.add_marker(MarkerType.UNCLEAR))
        self.exam_button.clicked.connect(lambda: self.add_marker(MarkerType.EXAM))
        marker_grid.addWidget(self.important_button, 0, 0)
        marker_grid.addWidget(self.unclear_button, 0, 1)
        marker_grid.addWidget(self.exam_button, 0, 2)
        monitor_layout.addLayout(marker_grid)

        self.last_event_label = QLabel("Ready")
        self.last_event_label.setWordWrap(True)
        monitor_layout.addWidget(self.last_event_label)
        layout.addWidget(monitor_group)

        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(100)
        self._ui_timer.timeout.connect(self._update_live_metrics)
        self._ui_timer.start()

        self._set_recording_controls(active=False)
        self._refresh_sequence()
        self.refresh_devices()
        self.statusBar().showMessage("Ready")

    def _selected_course(self) -> tuple[str, str]:
        data = self.course_combo.currentData()
        if not data:
            raise RuntimeError("No course is selected.")
        return str(data[0]), str(data[1])

    def _refresh_sequence(self) -> None:
        if self.course_combo.count() == 0:
            return
        try:
            course_code, term = self._selected_course()
            self.sequence_spin.setValue(self.controller.next_sequence(course_code, term))
        except Exception as exc:
            self.statusBar().showMessage(f"Could not determine next sequence: {exc}")

    def refresh_devices(self) -> None:
        if self.controller.is_active:
            return
        self.device_combo.clear()
        self._probes.clear()
        self.refresh_devices_button.setEnabled(False)
        self.statusBar().showMessage("Probing microphone devices...")
        QApplication.processEvents()
        try:
            probes = self.controller.probe_devices()
            usable = [probe for probe in probes if probe.usable]
            usable.sort(key=lambda p: (not p.recommended, p.device.device_id))
            for probe in usable:
                device = probe.device
                prefix = "★ " if probe.recommended else ""
                self.device_combo.addItem(
                    f"{prefix}{device.device_id}: {device.name} [{device.hostapi}]",
                    device.device_id,
                )
                self._probes[device.device_id] = probe

            rejected = len(probes) - len(usable)
            if not usable:
                self.device_details.setText("No usable microphone device found.")
                self.start_button.setEnabled(False)
                details = "\n".join(
                    f"{p.device.device_id}: {p.device.name}: {p.error}" for p in probes
                )
                QMessageBox.critical(
                    self,
                    "No usable microphone",
                    "LectureVault could not open any input device.\n\n" + details,
                )
            else:
                self.start_button.setEnabled(True)
                self.device_combo.setCurrentIndex(0)
                self._update_device_details()
                self.statusBar().showMessage(
                    f"{len(usable)} usable microphone endpoint(s); {rejected} rejected by preflight."
                )
        except Exception as exc:
            self.device_details.setText(str(exc))
            self.start_button.setEnabled(False)
            QMessageBox.critical(self, "Microphone probe failed", str(exc))
        finally:
            self.refresh_devices_button.setEnabled(True)

    def _update_device_details(self) -> None:
        device_id = self.device_combo.currentData()
        if device_id is None:
            return
        probe = self._probes.get(int(device_id))
        if probe is None:
            return
        device = probe.device
        tags = []
        if probe.recommended:
            tags.append("recommended")
        if device.is_default:
            tags.append("Windows/PortAudio default")
        tag_text = f" ({', '.join(tags)})" if tags else ""
        self.device_details.setText(
            f"USABLE{tag_text} · {probe.sample_rate} Hz · mono PCM16 · {device.hostapi}"
        )

    def _set_recording_controls(self, *, active: bool, paused: bool = False) -> None:
        self.course_combo.setEnabled(not active)
        self.date_edit.setEnabled(not active)
        self.sequence_spin.setEnabled(not active)
        self.device_combo.setEnabled(not active)
        self.refresh_devices_button.setEnabled(not active)
        self.start_button.setEnabled(not active and self.device_combo.count() > 0)
        self.pause_button.setEnabled(active and not paused)
        self.resume_button.setEnabled(active and paused)
        self.stop_button.setEnabled(active)
        self.important_button.setEnabled(active)
        self.unclear_button.setEnabled(active)
        self.exam_button.setEnabled(active)

    def start_recording(self) -> None:
        try:
            course_code, term = self._selected_course()
            qdate = self.date_edit.date()
            lecture_date = date(qdate.year(), qdate.month(), qdate.day())
            device_id = self.device_combo.currentData()
            if device_id is None:
                raise RuntimeError("No usable microphone is selected.")

            session = self.controller.start(
                course_code=course_code,
                term=term,
                lecture_sequence=self.sequence_spin.value(),
                lecture_date=lecture_date,
                device_selector=int(device_id),
            )
            self._paused = False
            self._set_recording_controls(active=True, paused=False)
            self.last_event_label.setText(
                f"Recording {session.lecture_id} with device {session.device.device_id}."
            )
            self.statusBar().showMessage("Recording")
        except Exception as exc:
            QMessageBox.critical(self, "Recording could not start", str(exc))
            self.statusBar().showMessage("Recording start failed")

    def pause_recording(self) -> None:
        try:
            self.controller.pause()
            self._paused = True
            self._set_recording_controls(active=True, paused=True)
            self.last_event_label.setText(
                f"Paused at {_format_duration(self.controller.position_sec)}"
            )
            self.statusBar().showMessage("Paused")
        except Exception as exc:
            QMessageBox.critical(self, "Pause failed", str(exc))

    def resume_recording(self) -> None:
        try:
            self.controller.resume()
            self._paused = False
            self._set_recording_controls(active=True, paused=False)
            self.last_event_label.setText(
                f"Resumed at {_format_duration(self.controller.position_sec)}"
            )
            self.statusBar().showMessage("Recording")
        except Exception as exc:
            QMessageBox.critical(self, "Resume failed", str(exc))

    def add_marker(self, marker_type: MarkerType) -> None:
        try:
            marker = self.controller.add_marker(marker_type)
            self.last_event_label.setText(
                f"{marker.marker_type} marker saved at {_format_duration(marker.timestamp_sec)} "
                f"({marker.timestamp_sec:.3f}s)."
            )
        except Exception as exc:
            QMessageBox.critical(self, "Marker failed", str(exc))

    def stop_recording(self) -> None:
        try:
            finalized = self.controller.stop()
            self._paused = False
            self._set_recording_controls(active=False)
            self.input_meter.setValue(0)
            self.timer_label.setText(_format_duration(finalized.result.duration_sec))
            self.last_event_label.setText(
                f"Saved {finalized.lecture.lecture_id}: "
                f"{finalized.result.duration_sec:.2f}s · {finalized.recording.master_audio_path}"
            )
            self.statusBar().showMessage("Recording safely finalized")
            self._refresh_sequence()
            if self.auto_process_checkbox.isChecked() and self.audio_processor is not None:
                self._start_audio_processing(finalized.lecture.lecture_id)
        except Exception as exc:
            QMessageBox.critical(self, "Stop/finalize failed", str(exc))
            self.statusBar().showMessage("Finalize failed; inspect logs before retrying")

    def _start_audio_processing(self, lecture_id: str) -> None:
        if self._processing_thread is not None and self._processing_thread.isRunning():
            return
        self._set_processing_controls(True)
        self.last_event_label.setText(f"Processing audio for {lecture_id}...")
        self.statusBar().showMessage("Stage 3 audio processing")
        thread = AudioProcessingThread(
            processor=self.audio_processor,
            lecture_id=lecture_id,
            parent=self,
        )
        thread.succeeded.connect(self._audio_processing_succeeded)
        thread.failed.connect(self._audio_processing_failed)
        thread.finished.connect(self._audio_processing_finished)
        self._processing_thread = thread
        thread.start()

    def _set_processing_controls(self, processing: bool) -> None:
        if processing:
            self.course_combo.setEnabled(False)
            self.date_edit.setEnabled(False)
            self.sequence_spin.setEnabled(False)
            self.device_combo.setEnabled(False)
            self.refresh_devices_button.setEnabled(False)
            self.start_button.setEnabled(False)
            self.import_audio_button.setEnabled(False)
            self.auto_process_checkbox.setEnabled(False)
        else:
            self.course_combo.setEnabled(True)
            self.date_edit.setEnabled(True)
            self.sequence_spin.setEnabled(True)
            self.device_combo.setEnabled(True)
            self.refresh_devices_button.setEnabled(True)
            self.auto_process_checkbox.setEnabled(self.audio_processor is not None)
            self.import_audio_button.setEnabled(self.audio_importer is not None)
            self._set_recording_controls(active=False)

    def _audio_processing_succeeded(self, result: AudioProcessingResult) -> None:
        self.last_event_label.setText(
            f"Audio validated · quality={result.quality.status} · "
            f"speech={result.vad.speech_ratio:.1%} · chunks={len(result.chunks.chunks)}"
        )
        self.statusBar().showMessage("Stage 3 audio processing complete")

    def _audio_processing_failed(self, message: str) -> None:
        self.last_event_label.setText("Audio processing failed; recording remains preserved.")
        self.statusBar().showMessage("Stage 3 audio processing failed")
        QMessageBox.critical(
            self,
            "Audio processing failed",
            "The master WAV is preserved. You can inspect the error and retry with "
            f"`lecturevault process-audio --retry`.\n\n{message}",
        )

    def _audio_processing_finished(self) -> None:
        self._set_processing_controls(False)
        if self._processing_thread is not None:
            self._processing_thread.deleteLater()
        self._processing_thread = None

    def import_existing_audio(self) -> None:
        if self.audio_importer is None:
            return
        if self.controller.is_active:
            QMessageBox.warning(self, "Recording active", "Stop the current recording before importing audio.")
            return
        source_path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Existing Recording",
            "",
            "Audio files (*.wav *.m4a *.mp3 *.aac *.flac *.mp4);;All files (*)",
        )
        if not source_path:
            return
        try:
            course_code, term = self._selected_course()
            qdate = self.date_edit.date()
            lecture_date = date(qdate.year(), qdate.month(), qdate.day())
            self._set_processing_controls(True)
            self.last_event_label.setText(f"Importing {source_path}...")
            self.statusBar().showMessage("Stage 3.5 external audio import")
            thread = AudioImportThread(
                importer=self.audio_importer,
                source_path=source_path,
                course_code=course_code,
                term=term,
                lecture_sequence=self.sequence_spin.value(),
                lecture_date=lecture_date,
                process_audio=self.auto_process_checkbox.isChecked(),
                parent=self,
            )
            thread.succeeded.connect(self._audio_import_succeeded)
            thread.failed.connect(self._audio_import_failed)
            thread.finished.connect(self._audio_import_finished)
            self._import_thread = thread
            thread.start()
        except Exception as exc:
            self._set_processing_controls(False)
            QMessageBox.critical(self, "Import could not start", str(exc))

    def _audio_import_succeeded(self, result: ExternalAudioImportResult) -> None:
        processing = result.audio_processing
        extra = ""
        if processing is not None:
            extra = f" · quality={processing.quality.status} · chunks={len(processing.chunks.chunks)}"
        if result.processing_error:
            extra += f" · Stage 3 needs retry: {result.processing_error}"
        self.last_event_label.setText(
            f"Imported {result.lecture.lecture_id} from {result.source_format.upper()}{extra}"
        )
        self.statusBar().showMessage(
            "External audio import complete" if not result.processing_error else "Import complete; Stage 3 processing needs attention"
        )
        self._refresh_sequence()

    def _audio_import_failed(self, message: str) -> None:
        self.last_event_label.setText("External audio import failed; original source was not modified.")
        self.statusBar().showMessage("External audio import failed")
        QMessageBox.critical(self, "Audio import failed", message)

    def _audio_import_finished(self) -> None:
        self._set_processing_controls(False)
        if self._import_thread is not None:
            self._import_thread.deleteLater()
        self._import_thread = None

    def _update_live_metrics(self) -> None:
        if not self.controller.is_active:
            return
        self.timer_label.setText(_format_duration(self.controller.position_sec))
        self.input_meter.setValue(int(round(self.controller.input_level * 100)))

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API name
        if self._import_thread is not None and self._import_thread.isRunning():
            QMessageBox.information(
                self,
                "Audio import is active",
                "Wait for the external audio import to finish before closing LectureVault.",
            )
            event.ignore()
            return
        if self._processing_thread is not None and self._processing_thread.isRunning():
            QMessageBox.information(
                self,
                "Audio processing is active",
                "Wait for Stage 3 audio processing to finish before closing LectureVault.",
            )
            event.ignore()
            return
        if not self.controller.is_active:
            event.accept()
            return

        answer = QMessageBox.question(
            self,
            "Recording is active",
            "A recording is still active. Stop and safely save it before closing?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if answer == QMessageBox.StandardButton.Cancel:
            event.ignore()
            return

        try:
            self.controller.stop()
        except Exception as exc:
            QMessageBox.critical(
                self,
                "Could not safely finalize recording",
                f"The window will remain open.\n\n{exc}",
            )
            event.ignore()
            return
        event.accept()


def run_recorder_gui(
    *,
    app_config: AppConfig,
    courses: list[CourseConfig],
    repository: LectureVaultRepository,
) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    controller = RecorderController(
        app_config=app_config,
        courses=courses,
        repository=repository,
    )
    audio_processor = AudioProcessor(app_config=app_config, repository=repository)
    audio_importer = ExternalAudioImporter(
        app_config=app_config,
        repository=repository,
        audio_processor=audio_processor,
    )
    window = RecorderWindow(
        controller=controller,
        courses=courses,
        audio_processor=audio_processor,
        audio_importer=audio_importer,
    )
    window.show()
    return int(app.exec())
