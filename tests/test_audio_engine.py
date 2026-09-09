from __future__ import annotations

import threading
import time
import wave

from lecturevault.recorder.audio_engine import AudioRecorder, RecordingConfig, RecorderState


class FakeStream:
    def __init__(self, *, config, callback):
        self.config = config
        self.callback = callback
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        def run():
            payload = b"\x00\x00" * self.config.blocksize * self.config.channels
            while not self._stop.is_set():
                self.callback(payload, self.config.blocksize, None, None)
                time.sleep(0.003)
        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)

    def close(self):
        pass


class FakeStreamFactory:
    def open(self, *, config, callback):
        return FakeStream(config=config, callback=callback)


def test_audio_recorder_pause_resume_and_safe_finalize(tmp_path):
    final = tmp_path / "master" / "lecture.wav"
    recorder = AudioRecorder(
        final_path=final,
        temp_dir=tmp_path / "temp",
        config=RecordingConfig(sample_rate=8000, blocksize=80),
        stream_factory=FakeStreamFactory(),
    )

    recorder.start()
    time.sleep(0.03)
    before_pause = recorder.position_sec
    recorder.pause()
    assert recorder.state == RecorderState.PAUSED
    time.sleep(0.02)
    during_pause = recorder.position_sec
    assert during_pause == before_pause
    recorder.resume()
    time.sleep(0.03)
    result = recorder.stop()

    assert recorder.state == RecorderState.STOPPED
    assert result.file_path == final
    assert result.duration_sec > before_pause
    assert result.file_size > 44
    assert len(result.sha256) == 64
    assert not list((tmp_path / "temp").glob("*.part.wav"))

    with wave.open(str(final), "rb") as wav:
        assert wav.getnchannels() == 1
        assert wav.getframerate() == 8000
        assert wav.getsampwidth() == 2
        assert wav.getnframes() > 0
