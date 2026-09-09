from __future__ import annotations

from enum import StrEnum


class JobState(StrEnum):
    CREATED = "CREATED"
    RECORDING = "RECORDING"
    RECORDED = "RECORDED"
    AUDIO_VALIDATING = "AUDIO_VALIDATING"
    AUDIO_VALIDATED = "AUDIO_VALIDATED"
    TRANSCRIBING = "TRANSCRIBING"
    TRANSCRIBED = "TRANSCRIBED"
    AMBIGUITY_ANALYSIS = "AMBIGUITY_ANALYSIS"
    REVIEW_PENDING = "REVIEW_PENDING"
    TRANSCRIPT_REVIEWED = "TRANSCRIPT_REVIEWED"
    NORMALIZING = "NORMALIZING"
    TRANSCRIPT_NORMALIZED = "TRANSCRIPT_NORMALIZED"
    RESOURCE_MATCHING = "RESOURCE_MATCHING"
    RESOURCES_READY = "RESOURCES_READY"
    EXTRACTING = "EXTRACTING"
    EXTRACTED = "EXTRACTED"
    GENERATING = "GENERATING"
    GENERATED = "GENERATED"
    VERIFYING = "VERIFYING"
    VERIFIED = "VERIFIED"
    RENDERING = "RENDERING"
    ARCHIVED = "ARCHIVED"

    BLOCKED_HUMAN_REVIEW = "BLOCKED_HUMAN_REVIEW"
    BLOCKED_CRITICAL_AMBIGUITY = "BLOCKED_CRITICAL_AMBIGUITY"
    BLOCKED_VERIFICATION = "BLOCKED_VERIFICATION"

    FAILED_RECORDING = "FAILED_RECORDING"
    FAILED_AUDIO = "FAILED_AUDIO"
    FAILED_STT = "FAILED_STT"
    FAILED_AMBIGUITY_ANALYSIS = "FAILED_AMBIGUITY_ANALYSIS"
    FAILED_RESOURCE_MATCH = "FAILED_RESOURCE_MATCH"
    FAILED_EXTRACTION = "FAILED_EXTRACTION"
    FAILED_GENERATION = "FAILED_GENERATION"
    FAILED_VERIFICATION = "FAILED_VERIFICATION"
    FAILED_RENDER = "FAILED_RENDER"
    FAILED_UNKNOWN = "FAILED_UNKNOWN"


class JobType(StrEnum):
    LECTURE_PIPELINE = "LECTURE_PIPELINE"
    RESOURCE_INGESTION = "RESOURCE_INGESTION"
    EVALUATION = "EVALUATION"


LINEAR_FLOW = [
    JobState.CREATED,
    JobState.RECORDING,
    JobState.RECORDED,
    JobState.AUDIO_VALIDATING,
    JobState.AUDIO_VALIDATED,
    JobState.TRANSCRIBING,
    JobState.TRANSCRIBED,
    JobState.AMBIGUITY_ANALYSIS,
    JobState.REVIEW_PENDING,
    JobState.TRANSCRIPT_REVIEWED,
    JobState.NORMALIZING,
    JobState.TRANSCRIPT_NORMALIZED,
    JobState.RESOURCE_MATCHING,
    JobState.RESOURCES_READY,
    JobState.EXTRACTING,
    JobState.EXTRACTED,
    JobState.GENERATING,
    JobState.GENERATED,
    JobState.VERIFYING,
    JobState.VERIFIED,
    JobState.RENDERING,
    JobState.ARCHIVED,
]

FAILURE_STATES = {
    JobState.FAILED_RECORDING,
    JobState.FAILED_AUDIO,
    JobState.FAILED_STT,
    JobState.FAILED_AMBIGUITY_ANALYSIS,
    JobState.FAILED_RESOURCE_MATCH,
    JobState.FAILED_EXTRACTION,
    JobState.FAILED_GENERATION,
    JobState.FAILED_VERIFICATION,
    JobState.FAILED_RENDER,
    JobState.FAILED_UNKNOWN,
}

BLOCKED_STATES = {
    JobState.BLOCKED_HUMAN_REVIEW,
    JobState.BLOCKED_CRITICAL_AMBIGUITY,
    JobState.BLOCKED_VERIFICATION,
}

TERMINAL_STATES = {JobState.ARCHIVED, *FAILURE_STATES}


_ALLOWED: dict[JobState, set[JobState]] = {
    state: {next_state} for state, next_state in zip(LINEAR_FLOW, LINEAR_FLOW[1:])
}
_ALLOWED[JobState.ARCHIVED] = set()

# Explicit branch points.
_ALLOWED[JobState.AMBIGUITY_ANALYSIS].update(
    {JobState.BLOCKED_HUMAN_REVIEW, JobState.BLOCKED_CRITICAL_AMBIGUITY}
)
_ALLOWED[JobState.REVIEW_PENDING].add(JobState.BLOCKED_HUMAN_REVIEW)
_ALLOWED[JobState.VERIFYING].add(JobState.BLOCKED_VERIFICATION)

# Every non-terminal working state may fail. Failure states themselves are terminal;
# retry is handled explicitly rather than as an ordinary state transition.
for state in LINEAR_FLOW[:-1]:
    _ALLOWED.setdefault(state, set()).update(FAILURE_STATES)
for state in BLOCKED_STATES:
    _ALLOWED[state] = set()
for state in FAILURE_STATES:
    _ALLOWED[state] = set()


def allowed_transitions(state: JobState) -> frozenset[JobState]:
    return frozenset(_ALLOWED.get(state, set()))


def can_transition(current: JobState, target: JobState) -> bool:
    return target in _ALLOWED.get(current, set())


def validate_transition(current: JobState, target: JobState) -> None:
    if current == target:
        return
    if not can_transition(current, target):
        raise ValueError(f"Invalid job-state transition: {current} -> {target}")


def is_terminal(state: JobState) -> bool:
    return state in TERMINAL_STATES
