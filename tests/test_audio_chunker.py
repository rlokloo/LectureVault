from lecturevault.audio.chunker import build_chunk_plan
from lecturevault.audio.vad import SpeechInterval


def test_chunk_plan_overlaps_and_respects_byte_cap():
    plan = build_chunk_plan(
        duration_sec=600.0,
        sample_rate=48000,
        channels=1,
        sample_width_bytes=2,
        speech_intervals=(SpeechInterval(0.0, 600.0),),
        target_duration_sec=210.0,
        overlap_sec=10.0,
        max_chunk_bytes=22_000_000,
    )
    assert len(plan.chunks) >= 3
    assert plan.effective_duration_sec <= 210.0
    assert abs(plan.chunks[1].source_start_sec - (plan.chunks[0].source_end_sec - 10.0)) < 1e-6
