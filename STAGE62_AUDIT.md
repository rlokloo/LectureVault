# Stage 6.2 Audit — LLM-assisted Semantic Lexicon Routing

## Motivation

Stage 6.1.2 fixed the strongest PRIMARY-routing error, but rule-based same-evidence canonical selection still produced brittle edge cases such as `Binary Variable Models` vs `Variable Models` and `Box-Jenkins time series method` vs clipped subphrases. Stage 6.2 moves those ambiguous semantic judgments to one optional LLM call while retaining deterministic safety and provenance.

## Architecture

Deterministic layers retained:

- resource/version identity and PRIMARY binding
- candidate extraction
- quality eligibility / acronym validation
- transcript exact/overlap context tier
- evidence provenance
- merge safety guard
- keyword budget and output dedup

LLM layer:

- one structured-output request for eligible candidates, not one request per candidate
- lecture relevance label: HIGH / MEDIUM / LOW / REJECT
- preferred canonical candidate for the same concept
- no new candidate invention
- PRIMARY is evidence, not proof of professor speech

## Cost control

- default model: `gpt-5.6-luna`
- opt-in by default (`--semantic-router llm`)
- content-addressed local cache
- same transcript + lexicon build + PRIMARY bindings + model + prompt -> cache reuse
- cached rerun incurs zero new estimated API cost
- compact evidence excerpts and transcript character cap
- `store=False`

## Failure behavior

Default behavior is fail-soft: semantic API/cache validation failure produces an audit warning and falls back to deterministic Stage 6.1.2 routing. `--semantic-strict` changes this to fail-closed for acceptance testing.

## Verification

Assistant-side full regression:

- 145 passed
- 1 skipped (`PySide6` unavailable in Linux verification environment)
- 0 failed

New tests cover:

- single structured OpenAI request
- local cache reuse with zero incremental estimated cost
- LLM canonical resolution for same-evidence subphrases
- deterministic provenance guard against unrelated LLM merges
- semantic REJECT filtering
- fail-soft deterministic fallback on semantic outage

Production L01 API behavior is **not** claimed verified until the user runs the provided acceptance command with their configured OpenAI key.
