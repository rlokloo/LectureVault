# Stage 4.1 Audit — GPT-Transcribe response-format compatibility

## Live defect

The live GPT-Transcribe endpoint returned HTTP 400 because `verbose_json` is not compatible with the deployed `gpt-transcribe-api-ev3` model. The API explicitly requires `json` or `text`.

## Fix

- Request `response_format="json"`.
- Do not send `timestamp_granularities` for GPT-Transcribe.
- Preserve Stage 3 chunk start/end as authoritative timing envelopes when the provider does not return timed segments.
- Preserve all existing multilingual hints, keyword hints, prompt, chunk caching, retry, model-run, and cost logic.
- Package version bumped from 0.6.0 to 0.6.1.

## Verification

All automated tests pass after the change.
