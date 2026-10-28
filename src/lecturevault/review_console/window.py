from __future__ import annotations

import sys
from collections.abc import Callable

from lecturevault.pipeline.orchestrator import PIPELINE_STEPS
from lecturevault.review_console.service import ReviewConsoleService

try:
    from PySide6.QtCore import QThread, QTimer, Qt, Signal
    from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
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
from lecturevault.review_console.highlight import qt_review_span
from lecturevault.review_console.word_sync import WordSync, playback_cue, prepare_word_sync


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


class WordTimingThread(QThread):
    """Calculate optional local word cues without blocking the GUI."""

    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, *, key: tuple, item, cache_dir, parent=None):
        super().__init__(parent)
        self.key = key
        self.item = item
        self.cache_dir = cache_dir

    def run(self) -> None:
        try:
            result = prepare_word_sync(
                audio_path=self.item.audio_path,
                raw_text=self.item.segment_text,
                start_sec=self.item.start_sec,
                end_sec=self.item.end_sec,
                cache_dir=self.cache_dir,
            )
            self.succeeded.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class ReviewConsoleWindow(QMainWindow):
    def __init__(self, *, service: ReviewConsoleService, initial_lecture_id: str | None = None, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.initial_lecture_id = initial_lecture_id
        self._worker: ActionThread | None = None
        self._ambiguities = ()
        self._verification_items = ()
        self._verification_snapshot = None
        self._preview_snapshot = None
        self._word_timing_thread: WordTimingThread | None = None
        self._word_timing_cache: dict[tuple, WordSync] = {}
        self._word_active_key: tuple | None = None
        self._word_pending_item = None
        self._word_follow_last = None
        self._word_static_selection = None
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
        self.tabs.addTab(self._verification_tab(), "Verification")
        self.tabs.addTab(self._preview_tab(), "Preview")
        layout.addWidget(self.tabs, 1)

        self.audio_player = AudioEvidencePlayer()
        self.audio_player.player.positionChanged.connect(
            self._update_followed_word
        )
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
        self.word_follow_status = QLabel(
            "Yellow = review target. Blue = playback word (estimated, local word timing)."
        )
        self.word_follow_status.setWordWrap(True)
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
        detail_layout.addWidget(self.word_follow_status)
        detail_layout.addLayout(form)
        detail_layout.addLayout(buttons)
        splitter.addWidget(details)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter)
        return widget

    def _verification_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        header = QHBoxLayout()
        self.verification_source = QLabel("Source verification: —")
        self.verification_resolution = QLabel("Resolution: —")
        self.verification_final = QLabel("Final verification/status: —")
        header.addWidget(self.verification_source)
        header.addWidget(self.verification_resolution)
        header.addWidget(self.verification_final)
        header.addStretch(1)
        layout.addLayout(header)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.verification_list = QListWidget()
        self.verification_list.currentRowChanged.connect(self._verification_changed)
        splitter.addWidget(self.verification_list)

        details = QWidget()
        detail_layout = QVBoxLayout(details)
        self.verification_title = QLabel("No verification review item")
        self.verification_title.setWordWrap(True)
        self.verification_rationale = QTextEdit()
        self.verification_rationale.setReadOnly(True)
        self.verification_rationale.setMaximumHeight(120)
        detail_layout.addWidget(self.verification_title)
        detail_layout.addWidget(self.verification_rationale)

        detail_layout.addWidget(QLabel("Evidence"))
        self.verification_evidence_list = QListWidget()
        self.verification_evidence_list.currentRowChanged.connect(self._verification_evidence_changed)
        self.verification_evidence_text = QTextEdit()
        self.verification_evidence_text.setReadOnly(True)
        self.verification_evidence_text.setMaximumHeight(120)
        self.verification_audio_combo = QComboBox()
        self.play_verification_evidence_button = QPushButton("▶ Play Evidence")
        self.play_verification_evidence_button.clicked.connect(self._play_verification_evidence)
        audio_row = QHBoxLayout()
        audio_row.addWidget(self.verification_audio_combo, 1)
        audio_row.addWidget(self.play_verification_evidence_button)
        detail_layout.addWidget(self.verification_evidence_list)
        detail_layout.addWidget(self.verification_evidence_text)
        detail_layout.addLayout(audio_row)

        resolution_form = QFormLayout()
        self.verification_action_combo = QComboBox()
        self.verification_action_combo.currentIndexChanged.connect(self._verification_action_changed)
        self.verification_replacement_en = QTextEdit()
        self.verification_replacement_en.setMaximumHeight(72)
        self.verification_replacement_ko = QTextEdit()
        self.verification_replacement_ko.setMaximumHeight(72)
        self.verification_supporting_claims = QListWidget()
        self.verification_supporting_claims.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.verification_supporting_claims.setMaximumHeight(100)
        resolution_form.addRow("Action", self.verification_action_combo)
        resolution_form.addRow("Replacement / revised text", self.verification_replacement_en)
        resolution_form.addRow("Korean replacement", self.verification_replacement_ko)
        resolution_form.addRow("Supporting claims", self.verification_supporting_claims)
        detail_layout.addLayout(resolution_form)

        decision_row = QHBoxLayout()
        self.apply_verification_button = QPushButton("Apply Decision")
        self.apply_verification_button.clicked.connect(self._apply_verification_resolution)
        self.reject_verification_button = QPushButton("Reject Proposal")
        self.reject_verification_button.clicked.connect(self._reject_verification_resolution)
        self.verification_readonly = QLabel("")
        self.verification_readonly.setWordWrap(True)
        decision_row.addWidget(self.apply_verification_button)
        decision_row.addWidget(self.reject_verification_button)
        decision_row.addWidget(self.verification_readonly, 1)
        detail_layout.addLayout(decision_row)

        splitter.addWidget(details)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter)
        return widget

    def _preview_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        self.preview_status = QLabel("Publication preview: —")
        self.preview_status.setWordWrap(True)
        self.preview_versions = QLabel("Active publication: —")
        self.preview_versions.setWordWrap(True)
        self.preview_graph = QLabel("Concept Graph: —")
        self.preview_graph.setWordWrap(True)
        self.preview_health = QLabel("Projection health: —")
        self.preview_health.setWordWrap(True)
        self.preview_markdown = QTextEdit()
        self.preview_markdown.setReadOnly(True)
        layout.addWidget(self.preview_status)
        layout.addWidget(self.preview_versions)
        layout.addWidget(self.preview_graph)
        layout.addWidget(self.preview_health)
        layout.addWidget(QLabel("Rendered Markdown (read-only)"))
        layout.addWidget(self.preview_markdown, 1)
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
        self._refresh_verification(lecture_id, self.current_run_pk())
        self._refresh_preview(lecture_id, self.current_run_pk())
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
                self._refresh_verification(lecture_id, run_pk)
                self._refresh_preview(lecture_id, run_pk)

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
        self.raw_text.setExtraSelections([])
        self._word_static_selection = None
        self._word_active_key = None
        self._word_follow_last = None
        self.word_follow_status.setText(
            "Yellow = review target. Blue = playback word (estimated)."
        )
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
        self._highlight_ambiguity(item)
        self._word_follow_last = None
        self._word_active_key = None
        key = self._word_sync_key(item)
        if key in self._word_timing_cache:
            self._word_active_key = key
            self._display_word_sync_status(self._word_timing_cache[key])
            self._update_followed_word(self.audio_player.player.position())
        else:
            self.word_follow_status.setText(
                "Yellow = review target. Play Segment to prepare local word follow. "
                "Matched words appear in blue; the timestamps are estimates."
            )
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

    def _highlight_ambiguity(self, item) -> None:
        """Highlight only the immutable span of the selected ambiguity."""
        self.raw_text.setExtraSelections([])
        self._word_static_selection = None
        # Qt can normalize line endings. Never highlight at guessed positions.
        if self.raw_text.toPlainText() != item.segment_text:
            return
        positions = qt_review_span(
            item.segment_text,
            item.raw_text,
            item.raw_start_char,
            item.raw_end_char,
        )
        if positions is None:
            return
        start, end = positions
        cursor = QTextCursor(self.raw_text.document())
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)

        selection = QTextEdit.ExtraSelection()
        selection.cursor = cursor
        selected_format = QTextCharFormat()
        selected_format.setBackground(QColor("#FFF176"))
        selected_format.setForeground(QColor("#202020"))
        selection.format = selected_format
        self._word_static_selection = selection
        self.raw_text.setExtraSelections([selection])

        # Scroll to the occurrence without painting a competing blue selection.
        scroll_cursor = QTextCursor(self.raw_text.document())
        scroll_cursor.setPosition(start)
        self.raw_text.setTextCursor(scroll_cursor)
        self.raw_text.ensureCursorVisible()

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
            self._start_word_follow(item)
        except Exception as exc:
            self._show_error(str(exc))

    @staticmethod
    def _word_sync_key(item) -> tuple:
        return (
            str(item.audio_path), str(item.segment_pk),
            float(item.start_sec), float(item.end_sec), item.segment_text,
        )

    def _display_word_sync_status(self, result: WordSync) -> None:
        if result.words:
            self.word_follow_status.setText(
                f"Word follow: {result.matched_token_count}/{result.raw_token_count} "
                f"RAW words matched ({result.coverage:.0%}; approximate timing). "
                "Blue = timed match; pale blue = short-gap estimate; "
                "yellow = review target. Long or uncertain gaps remain unmarked."
            )
        else:
            self.word_follow_status.setText(
                "Word follow unavailable for this segment; review target remains yellow."
            )

    def _start_word_follow(self, item) -> None:
        key = self._word_sync_key(item)
        if key in self._word_timing_cache:
            self._word_active_key = key
            self._word_follow_last = None
            self._display_word_sync_status(self._word_timing_cache[key])
            self._update_followed_word(self.audio_player.player.position())
            return
        if self._word_timing_thread is not None and self._word_timing_thread.isRunning():
            if self._word_timing_thread.key != key:
                self._word_pending_item = item
                self.word_follow_status.setText(
                    "Word timing is in progress for another segment; "
                    "this segment will be prepared next."
                )
            return
        if not item.audio_path:
            return
        # Avoid extracting the long chunk if the optional local backend
        # has not been installed. Playback itself must still work.
        import importlib.util
        if importlib.util.find_spec("faster_whisper") is None:
            self.word_follow_status.setText(
                "Word follow requires the optional local package: "
                "pip install faster-whisper. Normal audio playback still works."
            )
            return
        self._word_pending_item = None
        self.word_follow_status.setText(
            "Preparing local word timing in the background (one-time model "
            "download may be needed). Audio playback continues. "
            "This does not call OpenAI or modify the RAW transcript."
        )
        cache_dir = (
            self.service.app_config.paths.data_dir
            / "review_console" / "word_follow"
        )
        worker = WordTimingThread(
            key=key, item=item, cache_dir=cache_dir, parent=self,
        )
        worker.succeeded.connect(lambda result, k=key: self._word_sync_ready(k, result))
        worker.failed.connect(lambda message, k=key: self._word_sync_failed(k, message))
        worker.finished.connect(self._word_sync_finished)
        self._word_timing_thread = worker
        worker.start()

    def _word_sync_ready(self, key: tuple, result: WordSync) -> None:
        self._word_timing_cache[key] = result
        selected = self._selected_ambiguity()
        if selected is not None and self._word_sync_key(selected) == key:
            self._word_active_key = key
            self._word_follow_last = None
            self._display_word_sync_status(result)
            self._update_followed_word(self.audio_player.player.position())

    def _word_sync_failed(self, key: tuple, message: str) -> None:
        selected = self._selected_ambiguity()
        if selected is not None and self._word_sync_key(selected) == key:
            self.word_follow_status.setText(
                "Word follow unavailable: " + message
            )
        # Never replace an unavailable alignment with proportional word timing.

    def _word_sync_finished(self) -> None:
        worker = self._word_timing_thread
        if worker is not None:
            worker.deleteLater()
        self._word_timing_thread = None
        pending = self._word_pending_item
        self._word_pending_item = None
        selected = self._selected_ambiguity()
        if (
            pending is not None and selected is not None
            and self._word_sync_key(selected) == self._word_sync_key(pending)
        ):
            QTimer.singleShot(0, lambda: self._start_word_follow(pending))

    def _update_followed_word(self, position_ms: int) -> None:
        item = self._selected_ambiguity()
        if item is None:
            return
        key = self._word_sync_key(item)
        result = self._word_timing_cache.get(key) if key == self._word_active_key else None
        cue = (
            playback_cue(result.words, int(position_ms), item.segment_text)
            if result is not None else None
        )
        word = cue.word if cue is not None else None
        signature = (
            key, word.raw_start_char, word.raw_end_char, cue.estimated
        ) if cue is not None else None
        if signature == self._word_follow_last:
            return
        self._word_follow_last = signature
        selections = [self._word_static_selection] if self._word_static_selection else []
        if word is not None and self.raw_text.toPlainText() == item.segment_text:
            token_text = item.segment_text[word.raw_start_char:word.raw_end_char]
            positions = qt_review_span(
                item.segment_text, token_text, word.raw_start_char,
                word.raw_end_char,
            )
            if positions is not None:
                cursor = QTextCursor(self.raw_text.document())
                cursor.setPosition(positions[0])
                cursor.setPosition(positions[1], QTextCursor.MoveMode.KeepAnchor)
                highlight = QTextEdit.ExtraSelection()
                highlight.cursor = cursor
                fmt = QTextCharFormat()
                fmt.setBackground(QColor(
                    "#B3E5FC" if cue.estimated else "#80D8FF"
                ))
                fmt.setForeground(QColor("#123242"))
                highlight.format = fmt
                selections.append(highlight)
                scroll = QTextCursor(self.raw_text.document())
                scroll.setPosition(positions[0])
                self.raw_text.setTextCursor(scroll)
                self.raw_text.ensureCursorVisible()
        self.raw_text.setExtraSelections(selections)

    def _refresh_preview(self, lecture_id: str, run_pk: str | None) -> None:
        try:
            snapshot = self.service.publication_preview(lecture_id, run_pk)
        except Exception as exc:
            self._clear_preview()
            self.preview_status.setText(f"Publication preview unavailable: {exc}")
            return
        self._preview_snapshot = snapshot
        reuse = "YES" if snapshot.would_reuse else "NO"
        self.preview_status.setText(
            f"Status: {snapshot.publication_status or '—'} · Held: {snapshot.held_section_count} · "
            f"Warnings: {snapshot.warning_count} · Mode: {snapshot.preview_mode} · Would reuse: {reuse}"
        )
        active = "—" if snapshot.active_version is None else (
            f"v{snapshot.active_version:03d} · {snapshot.active_contract_version or 'unknown contract'} · "
            f"{snapshot.active_published_note_pk or '—'}"
        )
        historical = "—" if snapshot.historical_highest_version is None else (
            f"v{snapshot.historical_highest_version:03d} · "
            f"{snapshot.historical_highest_contract_version or 'unknown contract'} · "
            f"{snapshot.historical_highest_published_note_pk or '—'}"
        )
        candidate = "—" if snapshot.candidate_version is None else f"v{snapshot.candidate_version:03d} · {snapshot.candidate_path}"
        self.preview_versions.setText(
            f"Active verified publication: {active}\nHistorical highest revision: {historical}\n"
            f"Preview target: {candidate}\nStable Anchor: {snapshot.anchor_status or '—'} → "
            f"{snapshot.anchor_target_published_note_pk or '—'}"
        )
        held = ", ".join(snapshot.held_section_names) if snapshot.held_section_names else "none"
        self.preview_graph.setText(
            f"Concept Graph: {snapshot.graph_run_pk or '—'} · active concepts={snapshot.active_concept_count} · "
            f"relations={snapshot.active_relation_count}\nHeld sections excluded from verified graph/body: {held}"
        )
        if snapshot.projection_conflicts:
            self.preview_health.setText("Projection health: CONFLICT\n" + "\n".join(snapshot.projection_conflicts))
        elif snapshot.publishable:
            self.preview_health.setText(f"Projection health: OK · {snapshot.reuse_reason}")
        else:
            self.preview_health.setText(f"Publication not available: {snapshot.error_message or snapshot.reuse_reason}")
        self.preview_markdown.setPlainText(snapshot.markdown)

    def _clear_preview(self) -> None:
        self._preview_snapshot = None
        self.preview_status.setText("Publication preview: —")
        self.preview_versions.setText("Active publication: —")
        self.preview_graph.setText("Concept Graph: —")
        self.preview_health.setText("Projection health: —")
        self.preview_markdown.clear()

    def _refresh_verification(self, lecture_id: str, run_pk: str | None) -> None:
        try:
            snapshot = self.service.verification_review(lecture_id, run_pk)
        except Exception as exc:
            self._clear_verification()
            self.verification_title.setText(f"Verification unavailable: {exc}")
            return
        self._verification_snapshot = snapshot
        self._verification_items = snapshot.items
        self.verification_source.setText(f"Source verification: {snapshot.source_verification_run_pk or '—'}")
        resolution_text = snapshot.resolution_run_pk or "—"
        if snapshot.resolution_status:
            resolution_text += f" [{snapshot.resolution_status}]"
        self.verification_resolution.setText(f"Resolution: {resolution_text}")
        final_text = snapshot.targeted_verification_run_pk or "—"
        if snapshot.final_status:
            final_text += f" / {snapshot.final_status}"
        self.verification_final.setText(f"Final verification/status: {final_text}")
        self.verification_list.blockSignals(True)
        self.verification_list.clear()
        for item in snapshot.items:
            action = item.action or "NO_RESOLUTION"
            state = item.approval_state or "—"
            label = f"{item.section_name_en} · {item.dimension} · {item.verdict} · {action} · {state}"
            row = QListWidgetItem(label)
            row.setData(Qt.ItemDataRole.UserRole, item.result_pk)
            self.verification_list.addItem(row)
        self.verification_list.blockSignals(False)
        if snapshot.items:
            self.verification_list.setCurrentRow(0)
        else:
            self._clear_verification_details()

    def _clear_verification(self) -> None:
        self._verification_snapshot = None
        self._verification_items = ()
        self.verification_source.setText("Source verification: —")
        self.verification_resolution.setText("Resolution: —")
        self.verification_final.setText("Final verification/status: —")
        self.verification_list.clear()
        self._clear_verification_details()

    def _clear_verification_details(self) -> None:
        self.verification_title.setText("No verification review item")
        self.verification_rationale.clear()
        self.verification_evidence_list.clear()
        self.verification_evidence_text.clear()
        self.verification_audio_combo.clear()
        self.verification_action_combo.clear()
        self.verification_replacement_en.clear()
        self.verification_replacement_ko.clear()
        self.verification_supporting_claims.clear()
        self.apply_verification_button.setEnabled(False)
        self.reject_verification_button.setEnabled(False)
        self.play_verification_evidence_button.setEnabled(False)
        self.verification_readonly.setText("")

    def _selected_verification(self):
        row = self.verification_list.currentRow()
        if row < 0 or row >= len(self._verification_items):
            return None
        return self._verification_items[row]

    def _verification_changed(self, _row: int) -> None:
        item = self._selected_verification()
        if item is None:
            self._clear_verification_details()
            return
        section = item.section_name_en
        if item.section_name_ko:
            section += f" · {item.section_name_ko}"
        self.verification_title.setText(
            f"{section}\n{item.dimension} · {item.verdict} · severity={item.severity} · basis={item.verification_basis}"
        )
        resolution = ""
        if item.action:
            resolution = f"\n\nResolution: {item.action} · {item.approval_state or '—'}\n{item.resolution_rationale or ''}"
        self.verification_rationale.setPlainText(item.rationale + resolution)
        self.verification_evidence_list.blockSignals(True)
        self.verification_evidence_list.clear()
        for evidence in item.evidence:
            self.verification_evidence_list.addItem(
                f"{evidence.evidence_role} · {evidence.title}"
            )
        self.verification_evidence_list.blockSignals(False)
        self.verification_action_combo.blockSignals(True)
        self.verification_action_combo.clear()
        for action in item.allowed_actions:
            self.verification_action_combo.addItem(action, action)
        if item.action in item.allowed_actions:
            self.verification_action_combo.setCurrentIndex(item.allowed_actions.index(item.action))
        self.verification_action_combo.blockSignals(False)
        self.verification_replacement_en.setPlainText(item.replacement_text or "")
        self.verification_replacement_ko.setPlainText(item.replacement_text_ko or "")
        self.verification_supporting_claims.clear()
        selected = set(item.replacement_supporting_claim_pks)
        for choice in item.supporting_claim_choices:
            row = QListWidgetItem(f"{choice.claim_id} · {choice.claim_text}")
            row.setData(Qt.ItemDataRole.UserRole, choice.claim_pk)
            self.verification_supporting_claims.addItem(row)
            if choice.claim_pk in selected:
                row.setSelected(True)
        self.apply_verification_button.setEnabled(bool(item.editable and item.resolution_pk))
        self.reject_verification_button.setEnabled(bool(item.editable and item.resolution_pk))
        self.verification_action_combo.setEnabled(bool(item.editable))
        self.verification_readonly.setText(
            "" if item.editable else "Read-only: resolution run is READY_FOR_REVERIFY/COMPLETED or no editable proposal exists."
        )
        self._verification_action_changed(self.verification_action_combo.currentIndex())
        if item.evidence:
            self.verification_evidence_list.setCurrentRow(0)
        else:
            self._verification_evidence_changed(-1)

    def _verification_action_changed(self, _index: int) -> None:
        item = self._selected_verification()
        action = self.verification_action_combo.currentData()
        editable = bool(item and item.editable)
        self.verification_replacement_en.setEnabled(editable and action in {"REWRITE_SUMMARY_TO_EVIDENCE", "REVISE_CLAIM_TO_EVIDENCE"})
        self.verification_replacement_ko.setEnabled(editable and action == "REWRITE_SUMMARY_TO_EVIDENCE")
        self.verification_supporting_claims.setEnabled(editable and action == "ADD_SUPPORTING_CLAIM")

    def _verification_evidence_changed(self, row: int) -> None:
        item = self._selected_verification()
        if item is None or row < 0 or row >= len(item.evidence):
            self.verification_evidence_text.clear()
            self.verification_audio_combo.clear()
            self.play_verification_evidence_button.setEnabled(False)
            return
        evidence = item.evidence[row]
        locator = f"\nLocator: {evidence.locator}" if evidence.locator else ""
        self.verification_evidence_text.setPlainText(
            f"Source: {evidence.source_type}\nRole: {evidence.evidence_role}{locator}\n\n{evidence.text}"
        )
        self.verification_audio_combo.clear()
        for span in evidence.audio_spans:
            label = f"{span.segment_id or 'segment'} · {span.start_sec:.3f}s–{span.end_sec:.3f}s · {span.excerpt}"
            self.verification_audio_combo.addItem(label, span)
        self.play_verification_evidence_button.setEnabled(bool(evidence.audio_spans))

    def _play_verification_evidence(self) -> None:
        span = self.verification_audio_combo.currentData()
        if span is None or not span.audio_path:
            return
        try:
            self.audio_player.play_range(span.audio_path, span.start_sec, span.end_sec)
        except Exception as exc:
            self._show_error(str(exc))

    def _apply_verification_resolution(self) -> None:
        item = self._selected_verification()
        if item is None or not item.resolution_pk or not item.editable:
            return
        action = self.verification_action_combo.currentData()
        if not action:
            self._show_error("No resolution action is available for this verification dimension")
            return
        claims = tuple(
            str(row.data(Qt.ItemDataRole.UserRole))
            for row in self.verification_supporting_claims.selectedItems()
        )
        try:
            self.service.apply_verification_resolution(
                resolution_pk=item.resolution_pk,
                action=str(action),
                replacement_text=self.verification_replacement_en.toPlainText(),
                replacement_text_ko=self.verification_replacement_ko.toPlainText(),
                replacement_supporting_claim_pks=claims,
            )
            self.action_status.setText(f"Verification decision applied: {action}")
            self.refresh_current()
        except Exception as exc:
            self._show_error(str(exc))

    def _reject_verification_resolution(self) -> None:
        item = self._selected_verification()
        if item is None or not item.resolution_pk or not item.editable:
            return
        try:
            self.service.reject_verification_resolution(resolution_pk=item.resolution_pk)
            self.action_status.setText("Verification proposal rejected")
            self.refresh_current()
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


    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if self._word_timing_thread is not None and self._word_timing_thread.isRunning():
            QMessageBox.information(
                self,
                "Local word timing in progress",
                "Word timing is still processing. Finish the current local operation "
                "before closing Review Console.",
            )
            event.ignore()
            return
        super().closeEvent(event)


def run_review_console(*, service: ReviewConsoleService, initial_lecture_id: str | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    window = ReviewConsoleWindow(service=service, initial_lecture_id=initial_lecture_id)
    window.show()
    return int(app.exec())
