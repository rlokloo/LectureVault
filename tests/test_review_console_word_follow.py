"""Stage 12.2 word-follow cues: timing, provenance, cache and UI behavior."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from lecturevault.review_console.word_sync import (
    AudioWord, SyncedWord, WordSync,
    active_word, align_recognized_words, prepare_word_sync,
)


def test_alignment_preserves_original_raw_offsets_with_repeated_tokens():
    raw = "the correlation or the correlation?"
    words = [
        AudioWord(" the", 0, 0.3),
        AudioWord("correlation", 0.3, 0.9),
        AudioWord("or", 1.0, 1.2),
        AudioWord("the", 1.3, 1.5),
        AudioWord("correlation", 1.6, 2.2),
    ]
    result = align_recognized_words(raw, words, segment_start_sec=200, segment_end_sec=210)
    assert result.matched_token_count == 5
    assert result.raw_token_count == 5
    assert [(raw[x.raw_start_char:x.raw_end_char], x.start_ms) for x in result.words] == [
        ("the", 200000), ("correlation", 200300), ("or", 201000),
        ("the", 201300), ("correlation", 201600),
    ]


def test_different_recognized_word_is_not_fake_aligned():
    raw = "the correlation matters here"
    rec = [
        AudioWord("the", 0, .2), AudioWord("autocorrelation", .3, .9),
        AudioWord("matters", 1.0, 1.3), AudioWord("here", 1.4, 1.7),
    ]
    aligned = align_recognized_words(raw, rec, segment_start_sec=10, segment_end_sec=20)
    assert aligned.matched_token_count == 3
    assert "correlation" not in [raw[w.raw_start_char:w.raw_end_char] for w in aligned.words]


def test_no_timing_guessed_in_silent_gaps():
    words = (
        SyncedWord(0, 3, 1000, 1500),
        SyncedWord(4, 10, 4000, 4400),
    )
    assert active_word(words, 1200) == words[0]
    assert active_word(words, 1500) is None
    assert active_word(words, 2400) is None
    assert active_word(words, 4050) == words[1]
    assert active_word(words, 4400) is None


@pytest.mark.parametrize("position", [-1, 0, 100, 99999])
def test_empty_alignment_does_not_produce_highlight(position):
    assert active_word((), position) is None


def test_cache_reuses_estimated_timing_without_reprocessing(tmp_path):
    source = tmp_path / "master.wav"
    source.write_bytes(b"test sound identity")
    counts = {"extract": 0, "recognize": 0}

    def extractor(path, out, start, end):
        counts["extract"] += 1
        assert path == source
        assert (start, end) == (10, 13)
        out.write_bytes(b"clip")

    def recognizer(clip, model, root):
        counts["recognize"] += 1
        assert clip.exists()
        return [AudioWord("Hello", .2, .6), AudioWord("world", .8, 1.2)]

    args = dict(audio_path=source, raw_text="Hello world", start_sec=10,
                end_sec=13, cache_dir=tmp_path / "cache", model="base",
                recognizer=recognizer, clip_extractor=extractor)
    first = prepare_word_sync(**args)
    assert first.cache_used is False
    assert first.matched_token_count == 2
    second = prepare_word_sync(**args)
    assert second.cache_used is True
    assert second.words == first.words
    assert counts == {"extract": 1, "recognize": 1}


def test_cache_is_invalidated_when_raw_text_changes(tmp_path):
    source = tmp_path / "master.wav"
    source.write_bytes(b"audio")
    counts = {"recognize": 0}

    def extractor(path, out, start, end):
        out.write_bytes(b"clip")

    def recognizer(clip, model, root):
        counts["recognize"] += 1
        return [AudioWord("Hello", .1, .3), AudioWord("world", .5, .8)]

    options = dict(audio_path=source, start_sec=10, end_sec=12,
                   cache_dir=tmp_path / "cache", model="base",
                   recognizer=recognizer, clip_extractor=extractor)
    prepare_word_sync(raw_text="Hello world", **options)
    prepare_word_sync(raw_text="Hello, world!", **options)
    assert counts["recognize"] == 2


def test_cache_is_invalidated_when_audio_changes(tmp_path):
    source = tmp_path / "master.wav"
    source.write_bytes(b"first audio")
    counts = {"recognize": 0}

    def extractor(path, out, start, end):
        out.write_bytes(b"clip")

    def recognizer(clip, model, root):
        counts["recognize"] += 1
        return [AudioWord("hello", .1, .5)]

    options = dict(audio_path=source, raw_text="hello", start_sec=10,
                   end_sec=12, cache_dir=tmp_path / "cache", model="base",
                   recognizer=recognizer, clip_extractor=extractor)
    prepare_word_sync(**options)
    source.write_bytes(b"second audio")
    prepare_word_sync(**options)
    assert counts["recognize"] == 2


def test_fails_closed_if_retranscription_disagrees_with_raw(tmp_path):
    source = tmp_path / "master.wav"
    source.write_bytes(b"audio")

    def extractor(path, out, start, end):
        out.write_bytes(b"clip")

    def recognizer(clip, model, root):
        return [AudioWord("completely", .1, .3), AudioWord("different", .4, .8)]

    with pytest.raises(RuntimeError, match="confidence too low"):
        prepare_word_sync(
            audio_path=source, raw_text="these are original raw transcript words",
            start_sec=0, end_sec=3, cache_dir=tmp_path / "cache",
            recognizer=recognizer, clip_extractor=extractor,
        )
    assert not list((tmp_path / "cache").glob("*.json"))


def test_untrusted_cache_offsets_are_not_rendered(tmp_path):
    source = tmp_path / "master.wav"
    source.write_bytes(b"audio")
    calls = {"extract": 0}
    def extractor(path, out, start, end):
        calls["extract"] += 1
        out.write_bytes(b"clip")
    def recognizer(clip, model, root):
        return [AudioWord("hello", .1, .3)]
    opts = dict(audio_path=source, raw_text="hello", start_sec=0,
                end_sec=2, cache_dir=tmp_path / "cache", model="base",
                recognizer=recognizer, clip_extractor=extractor)
    prepare_word_sync(**opts)
    path = next((tmp_path / "cache").glob("*.json"))
    cache = json.loads(path.read_text())
    cache["words"][0]["raw_start_char"] = -17
    path.write_text(json.dumps(cache))
    result = prepare_word_sync(**opts)
    assert result.words[0].raw_start_char == 0
    assert calls["extract"] == 2


def test_word_follow_does_not_modify_raw_text():
    raw = "original the correlation unchanged"
    before = raw
    result = align_recognized_words(
        raw, [AudioWord("original", 0, .2), AudioWord("the", .3, .4),
              AudioWord("correlation", .4, .8), AudioWord("unchanged", .9, 1.2)],
        segment_start_sec=200, segment_end_sec=205,
    )
    assert result.coverage == 1.0
    assert raw == before


def _qt_app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_transcript_has_blue_playback_word_and_yellow_target(monkeypatch):
    _qt_app(monkeypatch)
    from PySide6.QtWidgets import QTextEdit
    from lecturevault.review_console.window import ReviewConsoleWindow
    text = "the correlation and the other correlation"
    target = "the correlation"
    target_start = text.index(target)
    item = SimpleNamespace(
        audio_path="audio.wav", segment_pk="segment", start_sec=10.0,
        end_sec=20.0, segment_text=text,
        raw_text=target, raw_start_char=target_start,
        raw_end_char=target_start+len(target),
    )
    widget = QTextEdit()
    widget.setReadOnly(True)
    widget.setPlainText(text)
    try:
        context = SimpleNamespace(
            raw_text=widget,
            _word_active_key=ReviewConsoleWindow._word_sync_key(item),
            _word_follow_last=None,
            _word_static_selection=None,
            _word_timing_cache={
                ReviewConsoleWindow._word_sync_key(item): WordSync(
                    (SyncedWord(text.rindex("correlation"), text.rindex("correlation")+len("correlation"), 12000, 12400),),
                    7, 1, False,
                )
            },
            _selected_ambiguity=lambda: item,
            _word_sync_key=ReviewConsoleWindow._word_sync_key,
        )
        ReviewConsoleWindow._highlight_ambiguity(context, item)
        ReviewConsoleWindow._update_followed_word(context, 12100)
        selections = widget.extraSelections()
        assert len(selections) == 2
        assert selections[0].format.background().color().name().lower() == "#fff176"
        assert selections[1].format.background().color().name().lower() == "#80d8ff"
        assert selections[1].cursor.selectedText() == "correlation"
        assert selections[1].cursor.selectionStart() == text.rindex("correlation")
        ReviewConsoleWindow._update_followed_word(context, 14000)
        assert len(widget.extraSelections()) == 1
    finally:
        widget.close()
