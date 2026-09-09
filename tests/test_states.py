import pytest

from lecturevault.pipeline.states import JobState, can_transition, validate_transition


def test_linear_transition_allowed():
    assert can_transition(JobState.CREATED, JobState.RECORDING)


def test_illegal_skip_rejected():
    assert not can_transition(JobState.CREATED, JobState.TRANSCRIBING)
    with pytest.raises(ValueError):
        validate_transition(JobState.CREATED, JobState.TRANSCRIBING)


def test_failure_transition_allowed_from_working_state():
    assert can_transition(JobState.TRANSCRIBING, JobState.FAILED_STT)
