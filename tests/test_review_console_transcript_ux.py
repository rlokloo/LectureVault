"""Stage 12.2 transcript review usability: exact highlighting and audio skips."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
import wave

import pytest

from lecturevault.review_console.highlight import qt_review_span
from lecturevault.review_console.audio import AudioEvidencePlayer, clamp_seek_ms
from lecturevault.review_console.models import AmbiguityReviewItem
from lecturevault.review_console.service import ReviewConsoleService


def test_highlight_uses_exact_second_occurrence():
    text = "the correlation is mentioned; later the correlation is repeated"
    raw = "the correlation"
    start = text.rindex(raw)
    assert start != text.index(raw)
    assert qt_review_span(text, raw, start, start + len(raw)) == (
        start, start + len(raw)
    )


def test_highlight_converts_python_offsets_to_qt_utf16():
    text = "🎙️ preface 🌍 the correlation and analysis"
    raw = "the correlation"
    start = text.index(raw)
    actual = qt_review_span(text, raw, start, start + len(raw))
    assert actual == (
        len(text[:start].encode("utf-16-le")) // 2,
        len(text[:start + len(raw)].encode("utf-16-le")) // 2,
    )
    assert actual[0] > start


@pytest.mark.parametrize(
    "start,end,raw",
    [
        (-1, 3, "the"),
        (0, 100, "the"),
        (4, 4, ""),
        (0, 3, "wrong"),
        (True, 3, "the"),
    ],
)
def test_invalid_or_stale_offsets_do_not_guess(start, end, raw):
    assert qt_review_span("the correlation", raw, start, end) is None


@pytest.mark.parametrize(
    "position,delta,duration,expected",
    [
        (2_000, -3_000, 10_000, 0),
        (2_000, 3_000, 10_000, 5_000),
        (9_000, 3_000, 10_000, 10_000),
        (1_500, -3_000, 0, 0),
        (0, 3_000, 10_000, 3_000),
    ],
)
def test_relative_seek_clamps_to_recording_boundaries(position, delta, duration, expected):
    assert clamp_seek_ms(position, delta, duration) == expected


def test_review_service_exposes_exact_raw_offsets():
    text = "the correlation then the correlation"
    start = text.rindex("the correlation")
    source_item = SimpleNamespace(
        ambiguity_pk="ambig_2", segment_pk="segment_2", segment_id="C0002",
        raw_start_char=start, raw_end_char=start + len("the correlation"),
        raw_text="the correlation", ambiguity_type="TECHNICAL_TERM",
        ambiguity_family="TECHNICAL_TERM", detection_score=.95,
        current_resolution_status=None, current_resolved_text=None,
        candidates=(),
    )
    segment = SimpleNamespace(
        segment_pk="segment_2", start_sec=200, end_sec=410,
        text=text,
    )
    repo = SimpleNamespace(
        get_recording_for_lecture=lambda pk: SimpleNamespace(master_audio_path="file.wav"),
        list_transcript_segments=lambda **kwargs: [segment],
    )
    service = object.__new__(ReviewConsoleService)
    service.repository = repo
    service._lecture = lambda lecture_id: SimpleNamespace(lecture_pk="lecture_2")
    service._transcript_review_service = lambda: SimpleNamespace(
        list_queue=lambda **kwargs: [source_item]
    )

    review_item = service.ambiguity_queue("L03")[0]
    assert isinstance(review_item, AmbiguityReviewItem)
    assert review_item.raw_start_char == start
    assert review_item.raw_end_char == start + len("the correlation")
    assert review_item.segment_text[review_item.raw_start_char:review_item.raw_end_char] == review_item.raw_text


def _qt_app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_transcript_widget_highlights_exact_target_and_scrolls(monkeypatch):
    _qt_app(monkeypatch)
    from PySide6.QtWidgets import QTextEdit
    from lecturevault.review_console.window import ReviewConsoleWindow

    text = ("the correlation is normal. " * 20) + "the correlation"
    start = text.rindex("the correlation")
    widget = QTextEdit()
    try:
        widget.setReadOnly(True)
        widget.setPlainText(text)
        item = SimpleNamespace(
            segment_text=text, raw_text="the correlation",
            raw_start_char=start, raw_end_char=start + len("the correlation"),
        )
        ReviewConsoleWindow._highlight_ambiguity(SimpleNamespace(raw_text=widget), item)
        selections = widget.extraSelections()
        assert len(selections) == 1
        assert selections[0].cursor.selectionStart() == start
        assert selections[0].cursor.selectionEnd() == start + len("the correlation")
        assert selections[0].cursor.selectedText() == "the correlation"
        assert selections[0].format.background().color().name().lower() == "#fff176"
        assert widget.textCursor().position() == start
        assert widget.toPlainText() == text
    finally:
        widget.close()


def test_transcript_widget_does_not_highlight_on_stale_offsets(monkeypatch):
    _qt_app(monkeypatch)
    from PySide6.QtWidgets import QTextEdit
    from lecturevault.review_console.window import ReviewConsoleWindow

    widget = QTextEdit()
    try:
        widget.setPlainText("the correlation the correlation")
        item = SimpleNamespace(
            segment_text=widget.toPlainText(), raw_text="the correlation",
            raw_start_char=1, raw_end_char=16,
        )
        ReviewConsoleWindow._highlight_ambiguity(SimpleNamespace(raw_text=widget), item)
        assert widget.extraSelections() == []
    finally:
        widget.close()


def test_audio_player_seek_buttons_enable_with_source(monkeypatch, tmp_path):
    _qt_app(monkeypatch)
    audio = AudioEvidencePlayer()
    try:
        assert not audio.back_three_button.isEnabled()
        assert not audio.forward_three_button.isEnabled()
        path = tmp_path / "short.wav"
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(8_000)
            handle.writeframes(b"\x00\x00" * 8_000)
        audio.load(path, expected_duration_sec=1)
        assert audio.back_three_button.isEnabled()
        assert audio.forward_three_button.isEnabled()
        audio.clear()
        assert not audio.back_three_button.isEnabled()
        assert not audio.forward_three_button.isEnabled()
    finally:
        audio.close()


def test_audio_seek_moves_exactly_three_seconds_without_playing(monkeypatch):
    _qt_app(monkeypatch)
    audio = AudioEvidencePlayer()
    try:
        class FakePlayer:
            def __init__(self):
                self.pos = 6_000
            def position(self):
                return self.pos
            def duration(self):
                return 10_000
            def setPosition(self, position):
                self.pos = position
        fake_player = FakePlayer()
        audio.player = fake_player
        audio._loaded_path = Path("fake.wav")
        audio._range_end_ms = 8_000
        audio._seek_relative(3_000)
        assert fake_player.pos == 9_000
        assert audio._range_end_ms is None
        audio._seek_relative(-3_000)
        assert fake_player.pos == 6_000
    finally:
        audio.close()
