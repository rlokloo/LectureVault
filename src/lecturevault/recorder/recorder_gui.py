from __future__ import annotations

from datetime import date
from pathlib import Path
import logging
import sys

from lecturevault.audio.importer import ExternalAudioImporter, ExternalAudioImportResult
from lecturevault.audio.processor import AudioProcessor, AudioProcessingResult
from lecturevault.config import AppConfig, CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.resources.binding import (
    LectureResourceBindingService,
    PreparedLectureResource,
)
from lecturevault.resources.selection import ResourceSelectionModel, normalized_path_key

from .controller import RecorderController
from .device_manager import DeviceProbeResult
from .markers import MarkerType

LOGGER = logging.getLogger(__name__)

try:
    from PySide6.QtCore import QDate, QThread, QTimer, Qt, Signal
    from PySide6.QtGui import QCloseEvent
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QComboBox,
        QDateEdit,
        QDialog,
        QDialogButtonBox,
        QFileDialog,
        QFormLayout,
        QGridLayout,
        QGroupBox,
        QHBoxLayout,
        QListWidget,
        QListWidgetItem,
        QLabel,
        QMainWindow,
        QMessageBox,
        QProgressBar,
        QPushButton,
        QSpinBox,
        QInputDialog,
        QAbstractItemView,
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
        LOGGER.info(
            "GUI audio import started | source=%s | course=%s/%s | sequence=%s | date=%s | process_audio=%s",
            self.source_path,
            self.course_code,
            self.term,
            self.lecture_sequence,
            self.lecture_date.isoformat(),
            self.process_audio,
        )
        try:
            result = self.importer.import_audio(
                source_path=self.source_path,
                course_code=self.course_code,
                term=self.term,
                lecture_sequence=self.lecture_sequence,
                lecture_date=self.lecture_date,
                process_audio=self.process_audio,
            )
            LOGGER.info(
                "GUI audio import completed | lecture_id=%s | format=%s | processing_error=%s",
                result.lecture.lecture_id,
                result.source_format,
                bool(result.processing_error),
            )
            self.succeeded.emit(result)
        except Exception as exc:  # pragma: no cover - hardware/UI path
            LOGGER.exception("GUI audio import failed | source=%s", self.source_path)
            self.failed.emit(str(exc))


class AudioProcessingThread(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, *, processor: AudioProcessor, lecture_id: str, parent=None) -> None:
        super().__init__(parent)
        self.processor = processor
        self.lecture_id = lecture_id

    def run(self) -> None:
        LOGGER.info("GUI Stage 3 processing started | lecture_id=%s", self.lecture_id)
        try:
            result = self.processor.process(lecture_id=self.lecture_id)
            LOGGER.info(
                "GUI Stage 3 processing completed | lecture_id=%s | quality=%s | speech_ratio=%.6f | chunks=%s",
                self.lecture_id,
                result.quality.status,
                result.vad.speech_ratio,
                len(result.chunks.chunks),
            )
            self.succeeded.emit(result)
        except Exception as exc:  # pragma: no cover - exercised in hardware/UI path
            LOGGER.exception("GUI Stage 3 processing failed | lecture_id=%s", self.lecture_id)
            self.failed.emit(str(exc))


class ResourcePreparationThread(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        *,
        service: LectureResourceBindingService,
        course_code: str,
        term: str,
        paths: tuple[str, ...],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.course_code = course_code
        self.term = term
        self.paths = paths

    def run(self) -> None:
        LOGGER.info(
            "GUI resource preparation started | course=%s/%s | file_count=%s",
            self.course_code,
            self.term,
            len(self.paths),
        )
        try:
            prepared = self.service.prepare_files(
                course_code=self.course_code,
                term=self.term,
                paths=self.paths,
            )
            LOGGER.info(
                "GUI resource preparation completed | course=%s/%s | prepared_count=%s",
                self.course_code,
                self.term,
                len(prepared),
            )
            self.succeeded.emit(prepared)
        except Exception as exc:  # pragma: no cover - GUI / filesystem path
            LOGGER.exception(
                "GUI resource preparation failed | course=%s/%s | file_count=%s",
                self.course_code,
                self.term,
                len(self.paths),
            )
            self.failed.emit(str(exc))



class LecturePipelineThread(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, *, service, lecture_id: str, parent=None):
        super().__init__(parent)
        self.service = service
        self.lecture_id = lecture_id

    def run(self) -> None:
        try:
            LOGGER.info(
                "GUI lecture pipeline starting | lecture_id=%s",
                self.lecture_id,
            )
            result = self.service.start_pipeline(self.lecture_id)
            self.succeeded.emit(result)
        except Exception as exc:
            LOGGER.exception(
                "GUI lecture pipeline failed | lecture_id=%s",
                self.lecture_id,
            )
            self.failed.emit(str(exc))


class ExistingLectureResourceDialog(QDialog):
    """Small post-recording editor for explicit PRIMARY resource bindings."""

    def __init__(
        self,
        *,
        service: LectureResourceBindingService,
        lecture_id: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.lecture_id = lecture_id
        LOGGER.info("GUI existing-lecture resource editor opened | lecture_id=%s", lecture_id)
        self.setWindowTitle(f"Lecture Resources — {lecture_id}")
        self.setMinimumWidth(680)
        layout = QVBoxLayout(self)
        note = QLabel(
            "Explicit bindings are PRIMARY evidence for this lecture. Removing a binding "
            "does not delete the underlying course resource."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        layout.addWidget(self.list_widget)
        row = QHBoxLayout()
        self.add_button = QPushButton("+ Add Files…")
        self.remove_button = QPushButton("Remove Selected")
        self.clear_all_button = QPushButton("Clear All")
        self.add_button.clicked.connect(self._add)
        self.remove_button.clicked.connect(self._remove)
        self.clear_all_button.clicked.connect(self._clear_all)
        row.addWidget(self.add_button)
        row.addWidget(self.remove_button)
        row.addWidget(self.clear_all_button)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._reload()

    def _reload(self) -> None:
        self.list_widget.clear()
        for item in self.service.list_bound(self.lecture_id):
            label = item.resource.file_name or item.resource.file_path_or_url
            widget_item = QListWidgetItem(f"{label}  [{item.resource.resource_type}]")
            widget_item.setData(Qt.ItemDataRole.UserRole, item.resource.resource_pk)
            widget_item.setToolTip(
                f"resource_pk={item.resource.resource_pk}\nversion_pk={item.version.version_pk}\n"
                f"source={item.resource.file_path_or_url}"
            )
            self.list_widget.addItem(widget_item)

    def _add(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Add Resources to Existing Lecture",
            "",
            "Supported lecture resources (*.pdf *.pptx *.ipynb *.docx *.csv *.xlsx);;All files (*)",
        )
        if not paths:
            return
        try:
            self.service.prepare_and_bind(lecture_id=self.lecture_id, paths=paths)
            LOGGER.info(
                "GUI resources bound to existing lecture | lecture_id=%s | file_count=%s",
                self.lecture_id,
                len(paths),
            )
            self._reload()
        except Exception as exc:
            LOGGER.exception("GUI resource binding failed | lecture_id=%s", self.lecture_id)
            QMessageBox.critical(self, "Could not bind resources", str(exc))

    def _remove(self) -> None:
        selected = self.list_widget.selectedItems()
        if not selected:
            return
        try:
            for item in selected:
                resource_pk = item.data(Qt.ItemDataRole.UserRole)
                if resource_pk:
                    self.service.unbind(lecture_id=self.lecture_id, resource_pk=str(resource_pk))
            LOGGER.info(
                "GUI resource bindings removed | lecture_id=%s | binding_count=%s",
                self.lecture_id,
                len(selected),
            )
            self._reload()
        except Exception as exc:
            LOGGER.exception("GUI resource unbind failed | lecture_id=%s", self.lecture_id)
            QMessageBox.critical(self, "Could not remove resource binding", str(exc))

    def _clear_all(self) -> None:
        if self.list_widget.count() == 0:
            return
        answer = QMessageBox.question(
            self,
            "Clear lecture resource bindings",
            "Remove all PRIMARY bindings from this lecture?\n\n"
            "The registered resources, preserved files, parsed blocks, and lexicon evidence "
            "will not be deleted.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.service.unbind_all(lecture_id=self.lecture_id)
            LOGGER.info("GUI all resource bindings removed | lecture_id=%s", self.lecture_id)
            self._reload()
        except Exception as exc:
            LOGGER.exception("GUI clear resource bindings failed | lecture_id=%s", self.lecture_id)
            QMessageBox.critical(self, "Could not clear resource bindings", str(exc))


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
        resource_binding_service: LectureResourceBindingService | None = None,
        pipeline_config: AppConfig | None = None,
        pipeline_repository: LectureVaultRepository | None = None,
    ) -> None:
        super().__init__()
        self.controller = controller
        self.courses = courses
        self.audio_processor = audio_processor
        self.audio_importer = audio_importer
        self.resource_binding_service = resource_binding_service
        self._probes: dict[int, DeviceProbeResult] = {}
        self._paused = False
        self._processing_thread: AudioProcessingThread | None = None
        self._import_thread: AudioImportThread | None = None
        self._resource_thread: ResourcePreparationThread | None = None
        self._resource_selection = ResourceSelectionModel()
        self._prepared_resources: dict[str, PreparedLectureResource] = {}
        self._resource_errors: dict[str, str] = {}

        self.pipeline_config = pipeline_config
        self.pipeline_repository = pipeline_repository
        self._pipeline_thread: LecturePipelineThread | None = None
        self._pipeline_service = None
        self._review_console_window = None

        self._ready_lecture_id: str | None = None
        self._resources_bound_for_lecture = False
        self._stage3_failed = False
        self._pipeline_started_lectures: set[str] = set()

        LOGGER.info(
            "Recorder GUI window initialized | course_count=%s | audio_processor=%s | audio_importer=%s | resource_binding=%s",
            len(courses),
            audio_processor is not None,
            audio_importer is not None,
            resource_binding_service is not None,
        )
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
        self.course_combo.currentIndexChanged.connect(self._course_changed)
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

        resources_group = QGroupBox("Current lecture resources")
        resources_layout = QVBoxLayout(resources_group)
        resources_help = QLabel(
            "Files selected here become PRIMARY evidence for this lecture. "
            "Other registered course resources remain available as lower-priority course context."
        )
        resources_help.setWordWrap(True)
        resources_layout.addWidget(resources_help)

        self.resource_list = QListWidget()
        self.resource_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.resource_list.setMinimumHeight(120)
        resources_layout.addWidget(self.resource_list)

        resource_buttons = QHBoxLayout()
        self.add_resource_button = QPushButton("+ Add Files…")
        self.remove_resource_button = QPushButton("Remove Selected")
        self.clear_resources_button = QPushButton("Clear All")
        self.manage_existing_resources_button = QPushButton("Manage Existing Lecture…")
        self.add_resource_button.clicked.connect(self.add_resource_files)
        self.remove_resource_button.clicked.connect(self.remove_selected_resources)
        self.clear_resources_button.clicked.connect(self.clear_resources)
        self.manage_existing_resources_button.clicked.connect(self.manage_existing_lecture_resources)
        resource_buttons.addWidget(self.add_resource_button)
        resource_buttons.addWidget(self.remove_resource_button)
        resource_buttons.addWidget(self.clear_resources_button)
        resource_buttons.addWidget(self.manage_existing_resources_button)
        resources_layout.addLayout(resource_buttons)

        self.resource_status_label = QLabel("0 primary resources selected")
        self.resource_status_label.setWordWrap(True)
        resources_layout.addWidget(self.resource_status_label)
        layout.addWidget(resources_group)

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

        pipeline_group = QGroupBox("Lecture processing")
        pipeline_layout = QVBoxLayout(pipeline_group)

        self.process_lecture_button = QPushButton(
            "Start Lecture Processing..."
        )
        self.process_lecture_button.setEnabled(False)
        self.process_lecture_button.clicked.connect(
            self.start_lecture_processing
        )
        pipeline_layout.addWidget(self.process_lecture_button)

        self.pipeline_status_label = QLabel(
            "Register audio and bind PRIMARY resources first."
        )
        self.pipeline_status_label.setWordWrap(True)
        pipeline_layout.addWidget(self.pipeline_status_label)
        layout.addWidget(pipeline_group)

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

    def _course_changed(self) -> None:
        self._refresh_sequence()
        # Preserve the user's selected file list when changing courses. The
        # files are re-resolved into the new course instead of being silently
        # deleted, matching the accumulative attachment contract.
        if len(self._resource_selection) > 0 and self.resource_binding_service is not None:
            self._prepared_resources.clear()
            self._resource_errors.clear()
            self._refresh_resource_list()
            self._prepare_resource_paths(self._resource_selection.paths())

    def _refresh_sequence(self) -> None:
        if self.course_combo.count() == 0:
            return
        try:
            course_code, term = self._selected_course()
            self.sequence_spin.setValue(self.controller.next_sequence(course_code, term))
        except Exception as exc:
            self.statusBar().showMessage(f"Could not determine next sequence: {exc}")

    def _refresh_resource_list(self) -> None:
        selected_keys = {
            normalized_path_key(item.data(Qt.ItemDataRole.UserRole))
            for item in self.resource_list.selectedItems()
            if item.data(Qt.ItemDataRole.UserRole)
        }
        self.resource_list.clear()
        ready = 0
        for selected in self._resource_selection.items():
            key = normalized_path_key(selected.path)
            prepared = self._prepared_resources.get(key)
            error = self._resource_errors.get(key)
            if error:
                prefix = "⚠"
            elif prepared is not None:
                prefix = "✓"
                ready += 1
            else:
                prefix = "…"
            item = QListWidgetItem(f"{prefix} {selected.display_name}")
            item.setData(Qt.ItemDataRole.UserRole, selected.path)
            tooltip = selected.path
            if prepared is not None:
                tooltip += f"\nPRIMARY resource: {prepared.resource_pk}\nVersion: {prepared.version_pk}"
            if error:
                tooltip += f"\nError: {error}"
            item.setToolTip(tooltip)
            self.resource_list.addItem(item)
            if key in selected_keys:
                item.setSelected(True)
        total = len(self._resource_selection)
        if total == 0:
            self.resource_status_label.setText("0 primary resources selected")
        elif ready == total:
            self.resource_status_label.setText(
                f"{total} primary resource(s) ready · selections persist until you remove them"
            )
        else:
            failed = len(self._resource_errors)
            self.resource_status_label.setText(
                f"{total} selected · {ready} ready · {failed} failed/pending"
            )
        self._update_start_enabled()

    def _update_start_enabled(self) -> None:
        if self.controller.is_active:
            return
        preparing = self._resource_thread is not None and self._resource_thread.isRunning()
        all_ready = all(
            normalized_path_key(path) in self._prepared_resources
            for path in self._resource_selection.paths()
        ) and not self._resource_errors
        self.start_button.setEnabled(
            self.device_combo.count() > 0 and not preparing and all_ready
        )

    def add_resource_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Add Lecture Resources",
            "",
            "Supported lecture resources (*.pdf *.pptx *.ipynb *.docx *.csv *.xlsx);;All files (*)",
        )
        if not paths:
            return
        added = self._resource_selection.add_paths(paths)
        self._refresh_resource_list()
        if added:
            self._prepare_resource_paths(tuple(item.path for item in added))

    def _prepare_resource_paths(self, paths: tuple[str, ...]) -> None:
        if not paths:
            return
        if self.resource_binding_service is None:
            for path in paths:
                self._resource_errors[normalized_path_key(path)] = "Resource binding service unavailable"
            self._refresh_resource_list()
            return
        if self._resource_thread is not None and self._resource_thread.isRunning():
            QMessageBox.information(
                self,
                "Resources are being prepared",
                "Wait for the current resource preparation to finish, then add more files. "
                "Existing selections have not been removed.",
            )
            return
        course_code, term = self._selected_course()
        self.add_resource_button.setEnabled(False)
        self.start_button.setEnabled(False)
        self.course_combo.setEnabled(False)
        self.statusBar().showMessage("Preparing lecture resources")
        self._resource_thread_paths = tuple(paths)
        thread = ResourcePreparationThread(
            service=self.resource_binding_service,
            course_code=course_code,
            term=term,
            paths=tuple(paths),
            parent=self,
        )
        thread.succeeded.connect(self._resource_prepare_succeeded)
        thread.failed.connect(self._resource_prepare_failed)
        thread.finished.connect(self._resource_prepare_finished)
        self._resource_thread = thread
        thread.start()

    def _resource_prepare_succeeded(self, prepared) -> None:
        for item in prepared:
            key = normalized_path_key(item.path)
            # File may have been removed while a prior batch was being prepared.
            if key not in {normalized_path_key(path) for path in self._resource_selection.paths()}:
                continue
            self._prepared_resources[key] = item
            self._resource_errors.pop(key, None)
        self._refresh_resource_list()
        self.statusBar().showMessage("Lecture resources ready")

    def _resource_prepare_failed(self, message: str) -> None:
        for path in getattr(self, "_resource_thread_paths", ()):  # keep failed files visible
            key = normalized_path_key(path)
            if key not in self._prepared_resources:
                self._resource_errors[key] = message
        self._refresh_resource_list()
        self.statusBar().showMessage("Lecture resource preparation failed")
        QMessageBox.critical(self, "Lecture resource preparation failed", message)

    def _resource_prepare_finished(self) -> None:
        self.add_resource_button.setEnabled(not self.controller.is_active)
        self.course_combo.setEnabled(not self.controller.is_active)
        if self._resource_thread is not None:
            self._resource_thread.deleteLater()
        self._resource_thread = None
        self._resource_thread_paths = ()
        self._update_start_enabled()

    def remove_selected_resources(self) -> None:
        paths = [
            item.data(Qt.ItemDataRole.UserRole)
            for item in self.resource_list.selectedItems()
            if item.data(Qt.ItemDataRole.UserRole)
        ]
        if not paths:
            return
        self._resource_selection.remove_paths(paths)
        for path in paths:
            key = normalized_path_key(path)
            self._prepared_resources.pop(key, None)
            self._resource_errors.pop(key, None)
        self._refresh_resource_list()

    def clear_resources(self) -> None:
        if len(self._resource_selection) == 0:
            return
        answer = QMessageBox.question(
            self,
            "Clear lecture resources",
            "Remove all files from the current lecture-resource selection?\n\n"
            "The registered course resources themselves will not be deleted.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._resource_selection.clear()
        self._prepared_resources.clear()
        self._resource_errors.clear()
        self._refresh_resource_list()

    def manage_existing_lecture_resources(self) -> None:
        if self.resource_binding_service is None:
            return
        lecture_id, ok = QInputDialog.getText(
            self,
            "Manage Existing Lecture Resources",
            "Lecture ID:",
        )
        if not ok or not lecture_id.strip():
            return
        lecture_id = lecture_id.strip()
        LOGGER.info("GUI manage existing lecture requested | lecture_id=%s", lecture_id)
        try:
            # Validate before opening the editor.
            self.resource_binding_service.list_bound(lecture_id)
            dialog = ExistingLectureResourceDialog(
                service=self.resource_binding_service,
                lecture_id=lecture_id,
                parent=self,
            )
            dialog.exec()
        except Exception as exc:
            LOGGER.exception("GUI existing-lecture resource editor failed | lecture_id=%s", lecture_id)
            QMessageBox.critical(self, "Could not open lecture resources", str(exc))

    def _current_prepared_resources(self) -> tuple[PreparedLectureResource, ...]:
        output: list[PreparedLectureResource] = []
        for path in self._resource_selection.paths():
            item = self._prepared_resources.get(normalized_path_key(path))
            if item is None:
                raise RuntimeError(
                    "One or more selected lecture resources are not ready. "
                    "Wait for preparation or remove the failed item."
                )
            output.append(item)
        return tuple(output)

    def _bind_current_resources(self, lecture_id: str) -> int:
        if self.resource_binding_service is None:
            return 0
        prepared = self._current_prepared_resources()
        if not prepared:
            return 0
        bindings = self.resource_binding_service.bind_prepared(
            lecture_id=lecture_id,
            prepared=prepared,
        )
        return len(bindings)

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
        self.add_resource_button.setEnabled(not active)
        self.remove_resource_button.setEnabled(not active)
        self.clear_resources_button.setEnabled(not active)
        self.manage_existing_resources_button.setEnabled(not active)
        if not active:
            self._update_start_enabled()
        else:
            self.start_button.setEnabled(False)
        self.pause_button.setEnabled(active and not paused)
        self.resume_button.setEnabled(active and paused)
        self.stop_button.setEnabled(active)
        self.important_button.setEnabled(active)
        self.unclear_button.setEnabled(active)
        self.exam_button.setEnabled(active)

    def start_recording(self) -> None:
        try:
            if self._resource_thread is not None and self._resource_thread.isRunning():
                raise RuntimeError("Lecture resources are still being prepared.")
            if self._resource_errors:
                raise RuntimeError("Resolve or remove failed lecture resources before recording.")
            prepared = self._current_prepared_resources()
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
            bound_count = 0
            if prepared and self.resource_binding_service is not None:
                try:
                    bound_count = len(
                        self.resource_binding_service.bind_prepared(
                            lecture_id=session.lecture_id,
                            prepared=prepared,
                        )
                    )
                except Exception as bind_exc:
                    # Never sacrifice the newly started audio capture because a
                    # metadata binding failed. The user can bind it later via CLI.
                    QMessageBox.warning(
                        self,
                        "Recording started, resource binding needs attention",
                        f"Audio recording is active, but LectureVault could not bind the selected resources.\n\n{bind_exc}",
                    )
            self._ready_lecture_id = session.lecture_id
            self._resources_bound_for_lecture = (
                bool(prepared) and bound_count == len(prepared)
            )
            self._stage3_failed = False
            self._update_pipeline_button()

            self._paused = False
            self._set_recording_controls(active=True, paused=False)
            self.last_event_label.setText(
                f"Recording {session.lecture_id} with device {session.device.device_id} · "
                f"PRIMARY resources={bound_count}."
            )
            self.statusBar().showMessage("Recording")
            LOGGER.info(
                "GUI recording started | lecture_id=%s | device_id=%s | primary_resources=%s",
                session.lecture_id,
                session.device.device_id,
                bound_count,
            )
        except Exception as exc:
            LOGGER.exception("GUI recording start failed")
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
            LOGGER.info("GUI recording paused | position_sec=%.3f", self.controller.position_sec)
        except Exception as exc:
            LOGGER.exception("GUI recording pause failed")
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
            LOGGER.info("GUI recording resumed | position_sec=%.3f", self.controller.position_sec)
        except Exception as exc:
            LOGGER.exception("GUI recording resume failed")
            QMessageBox.critical(self, "Resume failed", str(exc))

    def add_marker(self, marker_type: MarkerType) -> None:
        try:
            marker = self.controller.add_marker(marker_type)
            self.last_event_label.setText(
                f"{marker.marker_type} marker saved at {_format_duration(marker.timestamp_sec)} "
                f"({marker.timestamp_sec:.3f}s)."
            )
            LOGGER.info(
                "GUI marker saved | type=%s | timestamp_sec=%.3f",
                marker.marker_type,
                marker.timestamp_sec,
            )
        except Exception as exc:
            LOGGER.exception("GUI marker save failed | type=%s", marker_type.value)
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
            LOGGER.info(
                "GUI recording finalized | lecture_id=%s | duration_sec=%.3f | path=%s",
                finalized.lecture.lecture_id,
                finalized.result.duration_sec,
                finalized.recording.master_audio_path,
            )
            self._ready_lecture_id = finalized.lecture.lecture_id
            self._refresh_sequence()
            self._update_pipeline_button()
            if self.auto_process_checkbox.isChecked() and self.audio_processor is not None:
                self._start_audio_processing(finalized.lecture.lecture_id)
        except Exception as exc:
            LOGGER.exception("GUI recording finalize failed")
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
            self.add_resource_button.setEnabled(False)
            self.remove_resource_button.setEnabled(False)
            self.clear_resources_button.setEnabled(False)
            self.manage_existing_resources_button.setEnabled(False)
        else:
            self.course_combo.setEnabled(True)
            self.date_edit.setEnabled(True)
            self.sequence_spin.setEnabled(True)
            self.device_combo.setEnabled(True)
            self.refresh_devices_button.setEnabled(True)
            self.auto_process_checkbox.setEnabled(self.audio_processor is not None)
            self.import_audio_button.setEnabled(self.audio_importer is not None)
            self.add_resource_button.setEnabled(True)
            self.remove_resource_button.setEnabled(True)
            self.clear_resources_button.setEnabled(True)
            self.manage_existing_resources_button.setEnabled(True)
            self._set_recording_controls(active=False)

    def _audio_processing_succeeded(self, result: AudioProcessingResult) -> None:
        self.last_event_label.setText(
            f"Audio validated · quality={result.quality.status} · "
            f"speech={result.vad.speech_ratio:.1%} · chunks={len(result.chunks.chunks)}"
        )
        self.statusBar().showMessage("Stage 3 audio processing complete")

    def _audio_processing_failed(self, message: str) -> None:
        self._stage3_failed = True
        LOGGER.error("GUI Stage 3 processing reported failure | error=%s", message)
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
        self._update_pipeline_button()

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
            LOGGER.info("GUI audio import cancelled by user")
            return
        LOGGER.info("GUI audio import selected | source=%s", source_path)
        self._ready_lecture_id = None
        self._resources_bound_for_lecture = False
        self._stage3_failed = False
        self._update_pipeline_button()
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
            LOGGER.exception("GUI audio import could not start | source=%s", source_path)
            self._set_processing_controls(False)
            QMessageBox.critical(self, "Import could not start", str(exc))

    def _audio_import_succeeded(self, result: ExternalAudioImportResult) -> None:
        bound_count = 0
        if self.resource_binding_service is not None:
            try:
                bound_count = self._bind_current_resources(result.lecture.lecture_id)
            except Exception as exc:
                QMessageBox.warning(
                    self,
                    "Audio imported, resource binding needs attention",
                    f"The recording was imported successfully, but its selected resources were not bound.\n\n{exc}",
                )
        processing = result.audio_processing
        extra = ""
        if processing is not None:
            extra = f" · quality={processing.quality.status} · chunks={len(processing.chunks.chunks)}"
        if result.processing_error:
            extra += f" · Stage 3 needs retry: {result.processing_error}"
        self.last_event_label.setText(
            f"Imported {result.lecture.lecture_id} from {result.source_format.upper()} · "
            f"PRIMARY resources={bound_count}{extra}"
        )
        self.statusBar().showMessage(
            "External audio import complete" if not result.processing_error else "Import complete; Stage 3 processing needs attention"
        )
        LOGGER.info(
            "GUI external audio import visible-complete | lecture_id=%s | format=%s | primary_resources=%s | stage3_error=%s",
            result.lecture.lecture_id,
            result.source_format,
            bound_count,
            result.processing_error or "",
        )
        selected_count = len(self._resource_selection.paths())
        self._ready_lecture_id = result.lecture.lecture_id
        self._resources_bound_for_lecture = (
            selected_count > 0
            and bound_count == selected_count
        )
        self._stage3_failed = bool(result.processing_error)
        self._refresh_sequence()
        self._update_pipeline_button()

    def _audio_import_failed(self, message: str) -> None:
        LOGGER.error("GUI external audio import reported failure | error=%s", message)
        self.last_event_label.setText("External audio import failed; original source was not modified.")
        self.statusBar().showMessage("External audio import failed")
        QMessageBox.critical(self, "Audio import failed", message)

    def _audio_import_finished(self) -> None:
        self._set_processing_controls(False)
        if self._import_thread is not None:
            self._import_thread.deleteLater()
        self._import_thread = None
        self._update_pipeline_button()

    def _update_live_metrics(self) -> None:
        if not self.controller.is_active:
            return
        self.timer_label.setText(_format_duration(self.controller.position_sec))
        self.input_meter.setValue(int(round(self.controller.input_level * 100)))


    def _update_pipeline_button(self) -> None:
        if not hasattr(self, "process_lecture_button"):
            return

        busy = (
            self.controller.is_active
            or any(
                thread is not None and thread.isRunning()
                for thread in (
                    self._processing_thread,
                    self._import_thread,
                    self._resource_thread,
                    self._pipeline_thread,
                )
            )
        )

        ready = (
            self.pipeline_config is not None
            and self.pipeline_repository is not None
            and self._ready_lecture_id is not None
            and self._resources_bound_for_lecture
            and not self._stage3_failed
            and self._ready_lecture_id
                not in self._pipeline_started_lectures
            and not busy
        )

        self.process_lecture_button.setEnabled(bool(ready))

        if ready:
            self.pipeline_status_label.setText(
                f"Ready to process: {self._ready_lecture_id}"
            )

    def start_lecture_processing(self) -> None:
        self._update_pipeline_button()
        if not self.process_lecture_button.isEnabled():
            QMessageBox.warning(
                self,
                "Lecture not ready",
                "Finish audio registration and PRIMARY resource "
                "binding before starting the pipeline.",
            )
            return

        lecture_id = self._ready_lecture_id
        assert lecture_id is not None
        assert self.pipeline_config is not None
        assert self.pipeline_repository is not None

        configured = self.pipeline_config.obsidian.vault_path
        initial_dir = (
            str(Path(configured).expanduser())
            if configured is not None
            else str(Path.home())
        )

        vault = QFileDialog.getExistingDirectory(
            self,
            "Choose Obsidian Vault for this lecture",
            initial_dir,
        )
        if not vault:
            return

        answer = QMessageBox.question(
            self,
            "Start Lecture Processing",
            f"Lecture: {lecture_id}\n"
            f"Obsidian Vault: {vault}\n\n"
            "The pipeline may invoke OpenAI APIs and incur costs. "
            "Human Review may be required before publication.\n\n"
            "Start processing?",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        from lecturevault.review_console.service import ReviewConsoleService

        self._pipeline_service = ReviewConsoleService(
            app_config=self.pipeline_config,
            course_configs=tuple(self.courses),
            repository=self.pipeline_repository,
            vault_path=Path(vault),
        )

        thread = LecturePipelineThread(
            service=self._pipeline_service,
            lecture_id=lecture_id,
            parent=self,
        )
        thread.succeeded.connect(self._pipeline_succeeded)
        thread.failed.connect(self._pipeline_failed)
        thread.finished.connect(self._pipeline_finished)

        self._pipeline_started_lectures.add(lecture_id)
        self._pipeline_thread = thread
        self._set_processing_controls(True)
        self.process_lecture_button.setEnabled(False)
        self.pipeline_status_label.setText(
            f"Processing {lecture_id}..."
        )
        thread.start()

    def _pipeline_succeeded(self, result) -> None:
        self.pipeline_status_label.setText(
            f"Pipeline {result.status}: {result.pipeline_run_pk}"
        )
        LOGGER.info(
            "GUI pipeline result | run=%s | status=%s",
            result.pipeline_run_pk,
            result.status,
        )

        if result.status == "WAITING_FOR_REVIEW":
            from lecturevault.review_console.window import (
                ReviewConsoleWindow,
            )
            self._review_console_window = ReviewConsoleWindow(
                service=self._pipeline_service,
                initial_lecture_id=self._ready_lecture_id,
            )
            self._review_console_window.show()
        else:
            QMessageBox.information(
                self,
                "Lecture Pipeline",
                f"Pipeline status: {result.status}\n"
                f"Run: {result.pipeline_run_pk}",
            )

    def _pipeline_failed(self, message: str) -> None:
        self.pipeline_status_label.setText(
            "Pipeline failed. Existing artifacts are preserved."
        )
        QMessageBox.critical(
            self,
            "Lecture Pipeline Failed",
            message
            + "\n\nInspect the existing run in Review Console "
              "before starting another run.",
        )

    def _pipeline_finished(self) -> None:
        self._set_processing_controls(False)
        if self._pipeline_thread is not None:
            self._pipeline_thread.deleteLater()
        self._pipeline_thread = None
        self._update_pipeline_button()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API name
        if self._pipeline_thread is not None and self._pipeline_thread.isRunning():
            QMessageBox.information(
                self,
                "Lecture pipeline is running",
                "The pipeline is still processing. Keep LectureVault "
                "open until the current operation finishes.",
            )
            event.ignore()
            return
        if self._resource_thread is not None and self._resource_thread.isRunning():
            QMessageBox.information(
                self,
                "Lecture resources are being prepared",
                "Wait for resource preparation to finish before closing LectureVault.",
            )
            event.ignore()
            return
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
            LOGGER.info("Recorder GUI window closing | active_recording=false")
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
        LOGGER.info("Recorder GUI window closing after safe finalize | active_recording=false")
        event.accept()


def run_recorder_gui(
    *,
    app_config: AppConfig,
    courses: list[CourseConfig],
    repository: LectureVaultRepository,
) -> int:
    LOGGER.info(
        "Recorder GUI event loop starting | project_root=%s | log_file=%s",
        app_config.paths.project_root,
        app_config.paths.logs_dir / app_config.logging.file_name,
    )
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
    resource_binding_service = LectureResourceBindingService(
        app_config=app_config,
        repository=repository,
        courses=courses,
    )
    window = RecorderWindow(
        controller=controller,
        courses=courses,
        audio_processor=audio_processor,
        audio_importer=audio_importer,
        resource_binding_service=resource_binding_service,
        pipeline_config=app_config,
        pipeline_repository=repository,
    )
    window.show()
    exit_code = int(app.exec())
    LOGGER.info("Recorder GUI event loop exited | exit_code=%s", exit_code)
    return exit_code
