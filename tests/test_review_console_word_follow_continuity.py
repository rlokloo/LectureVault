"""Short-gap word-follow continuity does not mutate canonical ASR timings."""

from lecturevault.review_console.word_sync import (
    SyncedWord,
    active_word,
    playback_cue,
)


def _pair(text: str, before: str, after: str, *, first=(1000, 1300), second=(2600, 3000)):
    a = text.index(before)
    b = text.index(after, a + len(before))
    return (
        SyncedWord(a, a + len(before), *first),
        SyncedWord(b, b + len(after), *second),
    )


def _cue_word(text, cue):
    return None if cue is None else text[cue.word.raw_start_char:cue.word.raw_end_char]


def test_exact_timed_word_remains_strong_match():
    text = "before long middle after"
    words = _pair(text, "before", "after")
    cue = playback_cue(words, 1150, text)
    assert _cue_word(text, cue) == "before"
    assert cue.estimated is False


def test_bridged_unmatched_words_follow_playhead_without_blink():
    text = "before long middle after"
    words = _pair(text, "before", "after")
    first_gap = playback_cue(words, 1400, text)
    second_gap = playback_cue(words, 2050, text)
    assert _cue_word(text, first_gap) == "long"
    assert _cue_word(text, second_gap) == "middle"
    assert first_gap.estimated and second_gap.estimated
    assert active_word(words, 2050) is None  # cached evidence unchanged
    assert _cue_word(text, playback_cue(words, 2700, text)) == "after"


def test_seek_forward_and_backward_is_stateless():
    text = "alpha beta gamma delta"
    words = _pair(text, "alpha", "delta")
    forward = _cue_word(text, playback_cue(words, 2200, text))
    backward = _cue_word(text, playback_cue(words, 1500, text))
    forward_again = _cue_word(text, playback_cue(words, 2200, text))
    assert forward == "gamma"
    assert backward == "beta"
    assert forward_again == forward


def test_short_boundary_gap_carries_last_anchor_in_pale_blue():
    text = "before after"
    words = _pair(text, "before", "after", second=(1650, 1800))
    cue = playback_cue(words, 1450, text)
    assert _cue_word(text, cue) == "before"
    assert cue.estimated is True


def test_long_silence_is_not_fake_followed():
    text = "before after"
    words = _pair(text, "before", "after", second=(20000, 20400))
    assert playback_cue(words, 6000, text) is None
    assert _cue_word(text, playback_cue(words, 1400, text)) == "before"


def test_long_unaligned_phrase_is_not_guessed():
    text = "a " + " ".join(f"word{i}" for i in range(18)) + " z"
    words = _pair(text, "a", "z", first=(1000, 1200), second=(4000, 4500))
    assert playback_cue(words, 2500, text) is None


def test_unbounded_silence_between_one_missing_word_is_not_guessed():
    text = "first unknown last"
    words = _pair(text, "first", "last", first=(1000, 1300), second=(7000, 7500))
    assert playback_cue(words, 3500, text) is None


def test_empty_and_before_first_word_have_no_anchor():
    text = "first second"
    words = _pair(text, "first", "second")
    assert playback_cue((), 1200, text) is None
    assert playback_cue(words, 100, text) is None


def test_after_final_word_short_carry_only():
    text = "first second"
    words = _pair(text, "first", "second")
    assert _cue_word(text, playback_cue(words, 3140, text)) == "second"
    assert playback_cue(words, 5500, text) is None


def test_original_span_and_word_timestamps_are_unchanged():
    text = "the correlation and another phrase"
    words = _pair(text, "the", "phrase")
    original = tuple(words)
    for pos in (900, 1350, 1700, 2300, 2800, 4000):
        playback_cue(words, pos, text)
    assert words == original
    assert active_word(words, 1700) is None


def test_repeated_tokens_follow_original_char_coordinates():
    text = "the correlation then the correlation"
    first = SyncedWord(0, 3, 1000, 1200)
    last_at = text.rindex("correlation")
    last = SyncedWord(last_at, last_at + len("correlation"), 3200, 3600)
    cue = playback_cue((first, last), 2200, text)
    assert cue is not None and cue.estimated
    assert cue.word.raw_start_char > first.raw_end_char
    assert _cue_word(text, cue) in ("correlation", "then", "the")


def test_qt_estimated_cue_uses_pale_blue_without_dropping_yellow(monkeypatch):
    """Actual Qt selection confirms the approximate cue remains distinguishable."""
    import os
    from types import SimpleNamespace

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QTextEdit
    from lecturevault.review_console.window import ReviewConsoleWindow
    from lecturevault.review_console.word_sync import WordSync

    app = QApplication.instance() or QApplication([])
    text = "before long middle after"
    words = _pair(text, "before", "after")
    widget = QTextEdit()
    widget.setReadOnly(True)
    widget.setPlainText(text)
    item = SimpleNamespace(
        audio_path="recording.wav", segment_pk="segment_1",
        segment_text=text, raw_text="before",
        raw_start_char=0, raw_end_char=6,
        start_sec=0.0, end_sec=20.0,
    )
    key = ReviewConsoleWindow._word_sync_key(item)
    state = SimpleNamespace(
        raw_text=widget,
        _selected_ambiguity=lambda: item,
        _word_sync_key=ReviewConsoleWindow._word_sync_key,
        _word_active_key=key,
        _word_follow_last=None,
        _word_static_selection=None,
        _word_timing_cache={key: WordSync(words, 4, 2, False)},
    )
    try:
        ReviewConsoleWindow._highlight_ambiguity(state, item)
        ReviewConsoleWindow._update_followed_word(state, 1500)
        choices = widget.extraSelections()
        assert len(choices) == 2
        assert choices[0].cursor.selectedText() == "before"
        assert choices[0].format.background().color().name().lower() == "#fff176"
        assert choices[1].cursor.selectedText() == "long"
        assert choices[1].format.background().color().name().lower() == "#b3e5fc"
        ReviewConsoleWindow._update_followed_word(state, 2700)
        choices = widget.extraSelections()
        assert choices[1].cursor.selectedText() == "after"
        assert choices[1].format.background().color().name().lower() == "#80d8ff"
    finally:
        widget.close()
