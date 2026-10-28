from __future__ import annotations

from pathlib import Path

try:
    from PySide6.QtCore import QTimer, QUrl, Qt
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout, QWidget
except ImportError as exc:  # pragma: no cover - runtime dependency path
    raise RuntimeError('PySide6 with QtMultimedia is required for the Review Console') from exc


def _fmt_ms(milliseconds: int) -> str:
    total = max(0, int(milliseconds) // 1000)
    minutes, seconds = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


SEEK_STEP_MS = 3_000


def clamp_seek_ms(position_ms: int, delta_ms: int, duration_ms: int) -> int:
    """Clamp relative audio seeking to the loaded recording's boundaries."""
    end = max(0, int(duration_ms))
    return min(end, max(0, int(position_ms) + int(delta_ms)))


class AudioEvidencePlayer(QWidget):
    """Non-destructive master-audio player with evidence-range seeking."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._range_end_ms: int | None = None
        self._loaded_path: Path | None = None
        self._expected_duration_ms = 0

        self.audio_output = QAudioOutput(self)
        self.audio_output.setVolume(0.8)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio_output)
        self.player.positionChanged.connect(self._position_changed)
        self.player.durationChanged.connect(self._duration_changed)

        self.play_button = QPushButton("▶ Play")
        self.play_button.setEnabled(False)
        self.play_button.clicked.connect(self._toggle)
        self.back_three_button = QPushButton("−3s")
        self.back_three_button.setToolTip("Seek backward 3 seconds")
        self.back_three_button.setEnabled(False)
        self.back_three_button.clicked.connect(
            lambda: self._seek_relative(-SEEK_STEP_MS)
        )
        self.forward_three_button = QPushButton("+3s")
        self.forward_three_button.setToolTip("Seek forward 3 seconds")
        self.forward_three_button.setEnabled(False)
        self.forward_three_button.clicked.connect(
            lambda: self._seek_relative(SEEK_STEP_MS)
        )
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.sliderMoved.connect(self.player.setPosition)
        self.time_label = QLabel("00:00:00 / 00:00:00")
        self.evidence_label = QLabel("Evidence: —")
        self.provenance_label = QLabel("Chunk/segment-level evidence range; not an exact sentence timestamp.")
        self.provenance_label.setWordWrap(True)

        row = QHBoxLayout()
        row.addWidget(self.back_three_button)
        row.addWidget(self.play_button)
        row.addWidget(self.forward_three_button)
        row.addWidget(self.slider, 1)
        row.addWidget(self.time_label)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(row)
        layout.addWidget(self.evidence_label)
        layout.addWidget(self.provenance_label)

    @property
    def loaded_path(self) -> Path | None:
        return self._loaded_path

    def load(self, path: str | Path, *, expected_duration_sec: float | None = None) -> None:
        candidate = Path(path).expanduser().resolve()
        if not candidate.is_file():
            raise FileNotFoundError(f"Master audio file not found: {candidate}")
        if expected_duration_sec is not None:
            self._expected_duration_ms = max(0, int(round(float(expected_duration_sec) * 1000)))
        if self._loaded_path == candidate:
            self._render_time(self.player.position())
            return
        self.player.stop()
        self._loaded_path = candidate
        self._range_end_ms = None
        self.evidence_label.setText("Evidence: —")
        self.slider.setRange(0, self._display_duration_ms())
        self._render_time(0)
        self.play_button.setEnabled(True)
        self.back_three_button.setEnabled(True)
        self.forward_three_button.setEnabled(True)
        self.player.setSource(QUrl.fromLocalFile(str(candidate)))

    def clear(self) -> None:
        self.player.stop()
        self.player.setSource(QUrl())
        self._loaded_path = None
        self._range_end_ms = None
        self._expected_duration_ms = 0
        self.slider.setRange(0, 0)
        self.slider.setValue(0)
        self.play_button.setText("▶ Play")
        self.play_button.setEnabled(False)
        self.back_three_button.setEnabled(False)
        self.forward_three_button.setEnabled(False)
        self.time_label.setText("00:00:00 / 00:00:00")
        self.evidence_label.setText("Evidence: —")

    def _display_duration_ms(self) -> int:
        return max(0, int(self.player.duration()), int(self._expected_duration_ms))

    def _render_time(self, position: int) -> None:
        self.time_label.setText(f"{_fmt_ms(position)} / {_fmt_ms(self._display_duration_ms())}")

    def play_range(self, path: str | Path, start_sec: float, end_sec: float) -> None:
        if end_sec < start_sec:
            raise ValueError("Audio evidence end_sec must be >= start_sec")
        self.load(path)
        start_ms = max(0, int(round(float(start_sec) * 1000)))
        self._range_end_ms = max(start_ms, int(round(float(end_sec) * 1000)))
        self.evidence_label.setText(f"Evidence: {_fmt_ms(start_ms)}–{_fmt_ms(self._range_end_ms)}")
        self.player.setPosition(start_ms)
        self.player.play()
        self.play_button.setText("⏸ Pause")

    def pause(self) -> None:
        self.player.pause()
        self.play_button.setText("▶ Play")

    def _toggle(self) -> None:
        if self._loaded_path is None:
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.pause()
        else:
            self._range_end_ms = None
            self.player.play()
            self.play_button.setText("⏸ Pause")

    def _seek_relative(self, delta_ms: int) -> None:
        if self._loaded_path is None:
            return
        duration = self._display_duration_ms()
        if duration <= 0:
            return
        target = clamp_seek_ms(self.player.position(), delta_ms, duration)
        # A manual +3s seek may leave the original evidence envelope. Let the
        # user continue listening instead of instantly pausing at its old end.
        if self._range_end_ms is not None and target >= self._range_end_ms:
            self._range_end_ms = None
        self.player.setPosition(target)

    def _position_changed(self, position: int) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(position)
        self.slider.blockSignals(False)
        self._render_time(position)
        if self._range_end_ms is not None and position >= self._range_end_ms:
            self._range_end_ms = None
            QTimer.singleShot(0, self.pause)

    def _duration_changed(self, duration: int) -> None:
        self.slider.setRange(0, max(0, int(duration), self._expected_duration_ms))
        self._render_time(self.player.position())
