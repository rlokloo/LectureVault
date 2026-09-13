from pathlib import Path
from types import SimpleNamespace

from lecturevault.stt.base import STTRequest
from lecturevault.stt.openai_transcribe import OpenAITranscribeBackend


class _FakeTranscriptions:
    def __init__(self):
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(
            text="정상성과 stationarity are related.",
            languages=["ko", "en"],
            _request_id="req_test",
        )


class _FakeClient:
    def __init__(self):
        self.transcriptions = _FakeTranscriptions()
        self.audio = SimpleNamespace(transcriptions=self.transcriptions)


def test_openai_backend_forwards_context_keywords_and_language_hints(tmp_path):
    audio = tmp_path / "chunk.wav"
    audio.write_bytes(b"RIFFfake")
    client = _FakeClient()
    backend = OpenAITranscribeBackend(client=client)
    response = backend.transcribe(
        STTRequest(
            audio_path=audio,
            prompt="Time series lecture",
            keywords=("ARIMA", "stationarity"),
            language_hints=("en", "ko"),
        )
    )

    assert response.text.startswith("정상성과")
    assert response.detected_languages == ("ko", "en")
    assert response.request_id == "req_test"
    assert response.timed_segments == ()
    assert client.transcriptions.kwargs["model"] == "gpt-transcribe"
    assert client.transcriptions.kwargs["response_format"] == "json"
    assert "timestamp_granularities" not in client.transcriptions.kwargs
    assert client.transcriptions.kwargs["prompt"] == "Time series lecture"
    assert client.transcriptions.kwargs["keywords"] == ["ARIMA", "stationarity"]
    assert client.transcriptions.kwargs["languages"] == ["en", "ko"]

class _FakeTranscriptionLanguage:
    def __init__(self, code: str):
        self.code = code

    def model_dump(self, mode=None):
        return {"code": self.code}


class _FakeUsage:
    def model_dump(self, mode=None):
        return {
            "type": "tokens",
            "input_tokens": 12,
            "output_tokens": 7,
            "total_tokens": 19,
        }


def test_openai_backend_normalizes_sdk_language_objects_to_json_primitives(tmp_path):
    import json

    audio = tmp_path / "chunk.wav"
    audio.write_bytes(b"RIFFfake")

    class _ObjectTranscriptions:
        def create(self, **kwargs):
            return SimpleNamespace(
                text="한국어와 English가 섞인 강의입니다.",
                languages=[_FakeTranscriptionLanguage("ko"), _FakeTranscriptionLanguage("en")],
                usage=_FakeUsage(),
                _request_id="req_object_language",
            )

    client = SimpleNamespace(audio=SimpleNamespace(transcriptions=_ObjectTranscriptions()))
    backend = OpenAITranscribeBackend(client=client)
    response = backend.transcribe(STTRequest(audio_path=audio, language_hints=("en", "ko")))

    assert response.detected_languages == ("ko", "en")
    assert response.raw_metadata == {
        "languages": [{"code": "ko"}, {"code": "en"}],
        "usage": {
            "type": "tokens",
            "input_tokens": 12,
            "output_tokens": 7,
            "total_tokens": 19,
        },
    }
    # Regression assertion for the real Stage 4.1 failure.
    json.dumps(response.raw_metadata, ensure_ascii=False)
