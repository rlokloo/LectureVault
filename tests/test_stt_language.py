from lecturevault.stt.language import classify_text_language, summarize_chunk_languages


def test_language_classifier_handles_english_korean_and_mixed():
    assert classify_text_language("The autocorrelation function is important.") == "en"
    assert classify_text_language("자기상관함수는 시계열 분석에서 중요합니다.") == "ko"
    assert classify_text_language("이 경우 stationarity assumption이 중요합니다.") == "mixed"
    assert classify_text_language("", detected_languages=("en", "ko")) == "mixed"


def test_language_summary_marks_multi_chunk_code_switching_as_mixed():
    result = summarize_chunk_languages(["en", "ko", "en"])
    assert result["overall"] == "mixed"
    assert result["en_chunks"] == 2
    assert result["ko_chunks"] == 1
