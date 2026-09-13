from lecturevault.stt.merge import conservative_overlap_token_count, merge_chunk_texts


def test_conservative_overlap_removes_only_exact_boundary_repetition():
    left = "Today we discuss weak stationarity and the autocorrelation function"
    right = "weak stationarity and the autocorrelation function is defined next"
    assert conservative_overlap_token_count(left, right, min_tokens=5) == 6

    text, steps = merge_chunk_texts([("C0001", left), ("C0002", right)], min_overlap_tokens=5)
    assert text == "Today we discuss weak stationarity and the autocorrelation function is defined next"
    assert steps[0].removed_prefix_tokens == 6


def test_short_or_approximate_overlap_is_preserved():
    text, steps = merge_chunk_texts(
        [("C0001", "This is stationary"), ("C0002", "stationary process continues")],
        min_overlap_tokens=5,
    )
    assert "stationary stationary" in text
    assert steps[0].removed_prefix_tokens == 0
