# Stage 4.2 Audit — OpenAI Response Serialization Hotfix

## Scope

- Normalize provider-specific SDK objects before Stage 4 chunk-cache JSON persistence.
- Correctly parse `TranscriptionLanguage.code`.
- Preserve Stage 4.1 request behavior (`response_format=json`).
- No change to audio, Stage 3, or transcript-generation contracts.

## Regression coverage

- Plain string language arrays remain supported.
- SDK object language arrays are converted to language codes.
- Nested SDK/Pydantic-like usage metadata becomes JSON-native data.
- `json.dumps(raw_metadata)` succeeds.
- Existing transcription processor retry/cache tests remain green.

## Local verification

Full test suite: 32 passed in the build environment.

## Known consequence of the already-failed live request

The prior HTTP 200 response was not persisted because serialization failed after the API response returned. Therefore the first chunk must be called again on the next `--retry`. This one retry may incur an additional transcription charge for that chunk. Subsequent successful chunks are cached normally.
