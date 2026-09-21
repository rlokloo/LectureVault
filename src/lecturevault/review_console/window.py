from __future__ import annotations

import sys
from collections.abc import Callable

from lecturevault.pipeline.orchestrator import PIPELINE_STEPS
from lecturevault.review_console.service import ReviewConsoleService

try:
    from PySide6.QtCore import QThread, Qt, Signal
    from PySide6.QtWidgets import (
        QApplication,
        QAbstractItemView,
        QComboBox,
        QFormLayout,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QListWidget,
        QListWidgetItem,
        QMainWindow,
        QMessageBox,
        QPushButton,
        QSplitter,
        QTabWidget,
        QTableWidget,
        QTableWidgetItem,
        QTextEdit,
        QVBoxLayout,
        QWidget,
        QHeaderView,
    )
except ImportError as exc:  # pragma: no cover - runtime dependency path
    raise RuntimeError('PySide6 is required for the Stage 12.2 Review Console') from exc

from lecturevault.review_console.audio import AudioEvidencePlayer


class ActionThread(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, action: Callable[[], object], parent=None) -> None:
        super().__init__(parent)
        self.action = action

    def run(self) -> None:
        try:
            self.succeeded.emit(self.action())
        except Exception as exc:  # pragma: no cover - UI/runtime path
            self.failed.emit(str(exc))


class ReviewConsoleWindow(QMainWindow):
    def __init__(self, *, service: ReviewConsoleService, initial_lecture_id: str | None = None, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.initial_lecture_id = initial_lecture_id
        self._worker: ActionThread | None = None
        self._ambiguities = ()
        self.setWindowTitle("LectureVault Review Console")
        self.resize(1180, 760)
        self._build_ui()
        self.refresh_lectures()

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)

        header = QHBoxLayout()
        self.lecture_combo = QComboBox()
        self.lecture_combo.setMinimumWidth(430)
        self.lecture_combo.currentIndexChanged.connect(self._lecture_changed)
        self.run_combo = QComboBox()
        self.run_combo.setMinimumWidth(320)
        self.run_combo.currentIndexChanged.connect(self._run_changed)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refresh_current)
        self.start_button = QPushButton("Start Pipeline")
        self.start_button.clicked.connect(self._start_pipeline)
        self.resume_button = QPushButton("Resume Pipeline")
        self.resume_button.clicked.connect(self._resume_pipeline)
        header.addWidget(QLabel("Lecture:"))
        header.addWidget(self.lecture_combo, 1)
        header.addWidget(QLabel("Run:"))
        header.addWidget(self.run_combo, 1)
        header.addWidget(self.refresh_button)
        header.addWidget(self.start_button)
        header.addWidget(self.resume_button)
        layout.addLayout(header)

        status_row = QHBoxLayout()
        self.pipeline_status = QLabel("Pipeline: —")
        self.provider_calls = QLabel("Provider calls: —")
        self.action_status = QLabel("")
        self.action_status.setWordWrap(True)
        status_row.addWidget(self.pipeline_status)
        status_row.addWidget(self.provider_calls)
        status_row.addStretch(1)
        status_row.addWidget(self.action_status)
        layout.addLayout(status_row)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._pipeline_tab(), "Pipeline")
        self.tabs.addTab(self._transcript_tab(), "Transcript Review")
        self.tabs.addTab(self._placeholder("Verification review is implemented in Stage 12.2.2."), "Verification")
        self.tabs.addTab(self._placeholder("Side-effect-free publication preview is implemented in Stage 12.2.3."), "Preview")
        layout.addWidget(self.tabs, 1)

        self.audio_player = AudioEvidencePlayer()
        layout.addWidget(self.audio_player)

    def _pipeline_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        self.pipeline_table = QTableWidget(len(PIPELINE_STEPS), 6)
        self.pipeline_table.setHorizontalHeaderLabels(["Step", "Status", "Reused", "Attempts", "API Calls", "Output"])
        self.pipeline_table.verticalHeader().setVisible(False)
        self.pipeline_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.pipeline_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.pipeline_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.pipeline_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.pipeline_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.pipeline_table)
        return widget

    def _transcript_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.ambiguity_list = QListWidget()
        self.ambiguity_list.currentRowChanged.connect(self._ambiguity_changed)
        splitter.addWidget(self.ambiguity_list)

        details = QWidget()
        detail_layout = QVBoxLayout(details)
        self.ambiguity_title = QLabel("No pending ambiguity")
        self.ambiguity_title.setWordWrap(True)
        self.raw_text = QTextEdit()
        self.raw_text.setReadOnly(True)
        self.raw_text.setMaximumHeight(150)
        form = QFormLayout()
        self.candidate_combo = QComboBox()
        self.custom_text = QLineEdit()
        form.addRow("Candidate", self.candidate_combo)
        form.addRow("Custom text", self.custom_text)
        buttons = QHBoxLayout()
        self.accept_candidate_button = QPushButton("Accept Candidate")
        self.accept_candidate_button.clicked.connect(self._accept_candidate)
        self.accept_custom_button = QPushButton("Accept Custom Text")
        self.accept_custom_button.clicked.connect(self._accept_custom)
        self.reject_button = QPushButton("Reject / Keep RAW")
        self.reject_button.clicked.connect(self._reject)
        self.play_segment_button = QPushButton("▶ Play Segment")
        self.play_segment_button.clicked.connect(self._play_segment)
        buttons.addWidget(self.accept_candidate_button)
        buttons.addWidget(self.accept_custom_button)
        buttons.addWidget(self.reject_button)
        buttons.addWidget(self.play_segment_button)
        detail_layout.addWidget(self.ambiguity_title)
        detail_layout.addWidget(self.raw_text)
        detail_layout.addLayout(form)
        detail_layout.addLayout(buttons)
        splitter.addWidget(details)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter)
        return widget

    @staticmethod
    def _placeholder(text: str) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        label = QLabel(text)
        label.setWordWrap(True)
        layout.addWidget(label)
        layout.addStretch(1)
        return widget

    def current_lecture_id(self) -> str | None:
        value = self.lecture_combo.currentData()
        return str(value) if value else None

    def current_run_pk(self) -> str | None:
        value = self.run_combo.currentData()
        return str(value) if value else None

    def refresh_lectures(self) -> None:
        current = self.current_lecture_id() or self.initial_lecture_id
        rows = self.service.list_lectures()
        self.lecture_combo.blockSignals(True)
        self.lecture_combo.clear()
        selected = -1
        for idx, lecture in enumerate(rows):
            label = f"{lecture.lecture_id} · {lecture.lecture_date} · source={lecture.status}"
            self.lecture_combo.addItem(label, lecture.lecture_id)
            if lecture.lecture_id == current:
                selected = idx
        self.lecture_combo.blockSignals(False)
        if rows:
            self.lecture_combo.setCurrentIndex(selected if selected >= 0 else 0)
            self.refresh_current()
        else:
            self._clear_pipeline()
            self._clear_ambiguities()

    def refresh_current(self) -> None:
        lecture_id = self.current_lecture_id()
        if not lecture_id:
            return
        self._refresh_runs(lecture_id)
        self._refresh_ambiguities(lecture_id)
        self._refresh_audio(lecture_id)

    def _refresh_audio(self, lecture_id: str) -> None:
        try:
            source = self.service.lecture_audio_source(lecture_id)
            if source is None:
                self.audio_player.clear()
                return
            self.audio_player.load(
                source.audio_path,
                expected_duration_sec=source.duration_sec,
            )
        except Exception as exc:
            self.audio_player.clear()
            self.audio_player.evidence_label.setText(f"Audio unavailable: {exc}")

    def _lecture_changed(self, _index: int) -> None:
        self.refresh_current()

    def _refresh_runs(self, lecture_id: str) -> None:
        current = self.current_run_pk()
        snapshots = self.service.pipeline_runs(lecture_id)
        self.run_combo.blockSignals(True)
        self.run_combo.clear()
        selected = -1
        for idx, snapshot in enumerate(snapshots):
            run = snapshot.run
            label = f"{run.created_at} · {run.status} · {run.pipeline_run_pk[-8:]}"
            self.run_combo.addItem(label, run.pipeline_run_pk)
            if run.pipeline_run_pk == current:
                selected = idx
        self.run_combo.blockSignals(False)
        if snapshots:
            self.run_combo.setCurrentIndex(selected if selected >= 0 else 0)
            self._render_pipeline(snapshots[selected if selected >= 0 else 0])
        else:
            self._clear_pipeline()

    def _run_changed(self, _index: int) -> None:
        lecture_id = self.current_lecture_id()
        run_pk = self.current_run_pk()
        if lecture_id and run_pk:
            snapshot = self.service.pipeline_snapshot(lecture_id, run_pk)
            if snapshot is not None:
                self._render_pipeline(snapshot)

    def _render_pipeline(self, snapshot) -> None:
        by_name = {item.step_name: item for item in snapshot.steps}
        for row, name in enumerate(PIPELINE_STEPS):
            step = by_name.get(name)
            values = [name, "PENDING", "false", "0", "0", ""]
            if step is not None:
                values = [
                    name,
                    step.status,
                    "true" if bool(step.reused) else "false",
                    str(step.attempt_count),
                    str(step.provider_call_count),
                    f"{step.output_kind or ''} {step.output_pk or ''}".strip(),
                ]
            for col, value in enumerate(values):
                self.pipeline_table.setItem(row, col, QTableWidgetItem(value))
        self.pipeline_status.setText(f"Pipeline: {snapshot.run.status}")
        self.provider_calls.setText(f"Provider calls: {snapshot.provider_call_count}")
        self.resume_button.setEnabled(snapshot.run.status in {"RUNNING", "WAITING_FOR_REVIEW", "BLOCKED", "FAILED"})

    def _clear_pipeline(self) -> None:
        for row, name in enumerate(PIPELINE_STEPS):
            for col, value in enumerate([name, "PENDING", "false", "0", "0", ""]):
                self.pipeline_table.setItem(row, col, QTableWidgetItem(value))
        self.pipeline_status.setText("Pipeline: —")
        self.provider_calls.setText("Provider calls: —")
        self.resume_button.setEnabled(False)

    def _refresh_ambiguities(self, lecture_id: str) -> None:
        items = self.service.ambiguity_queue(lecture_id)
        self.ambiguity_list.blockSignals(True)
        self.ambiguity_list.clear()
        self._ambiguities = items
        for item in items:
            score = "—" if item.detection_score is None else f"{item.detection_score:.3f}"
            row = QListWidgetItem(f"{item.segment_id} · {item.ambiguity_family} · score={score} · {item.raw_text}")
            row.setData(Qt.ItemDataRole.UserRole, item.ambiguity_pk)
            self.ambiguity_list.addItem(row)
        self.ambiguity_list.blockSignals(False)
        if items:
            self.ambiguity_list.setCurrentRow(0)
        else:
            self._clear_ambiguities()

    def _clear_ambiguities(self) -> None:
        self._ambiguities = ()
        self.ambiguity_title.setText("No pending ambiguity")
        self.raw_text.clear()
        self.candidate_combo.clear()
        self.custom_text.clear()
        for button in (self.accept_candidate_button, self.accept_custom_button, self.reject_button, self.play_segment_button):
            button.setEnabled(False)

    def _selected_ambiguity(self):
        row = self.ambiguity_list.currentRow()
        if row < 0 or row >= len(self._ambiguities):
            return None
        return self._ambiguities[row]

    def _ambiguity_changed(self, _row: int) -> None:
        item = self._selected_ambiguity()
        if item is None:
            self._clear_ambiguities()
            return
        self.ambiguity_title.setText(
            f"{item.segment_id} · {item.ambiguity_family} · {item.start_sec:.3f}s–{item.end_sec:.3f}s"
        )
        self.raw_text.setPlainText(item.segment_text)
        self.candidate_combo.clear()
        for candidate in item.candidates:
            self.candidate_combo.addItem(
                f"#{candidate.rank} {candidate.candidate_text} [{candidate.candidate_source}]",
                candidate.candidate_pk,
            )
        self.custom_text.clear()
        self.accept_candidate_button.setEnabled(bool(item.candidates))
        self.accept_custom_button.setEnabled(True)
        self.reject_button.setEnabled(True)
        self.play_segment_button.setEnabled(bool(item.audio_path))

    def _accept_candidate(self) -> None:
        item = self._selected_ambiguity()
        candidate_pk = self.candidate_combo.currentData()
        if item is None or not candidate_pk:
            return
        try:
            self.service.accept_ambiguity_candidate(ambiguity_pk=item.ambiguity_pk, candidate_pk=str(candidate_pk))
            self.refresh_current()
        except Exception as exc:
            self._show_error(str(exc))

    def _accept_custom(self) -> None:
        item = self._selected_ambiguity()
        if item is None:
            return
        text = self.custom_text.text().strip()
        if not text:
            self._show_error("Custom resolved text is empty")
            return
        try:
            self.service.accept_ambiguity_text(ambiguity_pk=item.ambiguity_pk, resolved_text=text)
            self.refresh_current()
        except Exception as exc:
            self._show_error(str(exc))

    def _reject(self) -> None:
        item = self._selected_ambiguity()
        if item is None:
            return
        try:
            self.service.reject_ambiguity(ambiguity_pk=item.ambiguity_pk)
            self.refresh_current()
        except Exception as exc:
            self._show_error(str(exc))

    def _play_segment(self) -> None:
        item = self._selected_ambiguity()
        if item is None or not item.audio_path:
            return
        try:
            self.audio_player.play_range(item.audio_path, item.start_sec, item.end_sec)
        except Exception as exc:
            self._show_error(str(exc))

    def _start_pipeline(self) -> None:
        lecture_id = self.current_lecture_id()
        if not lecture_id:
            return
        answer = QMessageBox.question(
            self,
            "Start pipeline",
            "Start a new pipeline run for this lecture?\n\n"
            "Missing artifacts may invoke configured AI providers and incur usage costs.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._run_background(lambda: self.service.start_pipeline(lecture_id), "Starting pipeline…")

    def _resume_pipeline(self) -> None:
        lecture_id = self.current_lecture_id()
        run_pk = self.current_run_pk()
        if not lecture_id or not run_pk:
            return
        answer = QMessageBox.question(
            self,
            "Resume pipeline",
            "Resume this pipeline run?\n\n"
            "Pending steps may invoke configured AI providers and incur usage costs.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._run_background(lambda: self.service.resume_pipeline(lecture_id, run_pk), "Resuming pipeline…")

    def _run_background(self, action: Callable[[], object], message: str) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._set_busy(True, message)
        worker = ActionThread(action, self)
        worker.succeeded.connect(self._action_succeeded)
        worker.failed.connect(self._action_failed)
        worker.finished.connect(self._worker_finished)
        self._worker = worker
        worker.start()

    def _action_succeeded(self, result: object) -> None:
        status = getattr(result, "status", "completed")
        calls = getattr(result, "provider_call_count", "?")
        self.action_status.setText(f"Action complete: {status}; provider calls={calls}")
        self.refresh_current()

    def _action_failed(self, message: str) -> None:
        self.action_status.setText(f"Action failed: {message}")
        self._show_error(message)
        self.refresh_current()

    def _worker_finished(self) -> None:
        self._worker = None
        self.start_button.setEnabled(True)
        self.refresh_button.setEnabled(True)
        self.lecture_combo.setEnabled(True)
        self.run_combo.setEnabled(True)
        self.refresh_current()

    def _set_busy(self, busy: bool, message: str) -> None:
        self.start_button.setEnabled(not busy)
        if busy:
            self.resume_button.setEnabled(False)
        self.refresh_button.setEnabled(not busy)
        self.lecture_combo.setEnabled(not busy)
        self.run_combo.setEnabled(not busy)
        self.action_status.setText(message)

    def _show_error(self, message: str) -> None:
        QMessageBox.critical(self, "LectureVault Review Console", message)


def run_review_console(*, service: ReviewConsoleService, initial_lecture_id: str | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    window = ReviewConsoleWindow(service=service, initial_lecture_id=initial_lecture_id)
    window.show()
    return int(app.exec())
