# Stage 7.3 Audit — Semantic Resolver + Precision-First AUTO Gate

## Contract

Stage 7.3 performs one lecture-level semantic judgment over ambiguities already detected by Stage 7.2.1.
The semantic model may select only supplied verified candidate PKs. It cannot directly modify RAW transcript data.

Resolution statuses:

- `AUTO_RESOLVED`: deterministic AUTO gate and semantic judgment both pass;
- `REVIEW_REQUIRED`: a candidate may be plausible but automatic safety gates do not all pass;
- `UNRESOLVED`: no supplied candidate is safe;
- human statuses remain outside Stage 7.3 and are never overwritten by the resolver.

## Safety invariants

- RAW transcript is immutable.
- No re-STT or audio API call.
- Old detector versions are ignored.
- Current Stage 7.2.1 generator candidates only are selectable.
- `LLM_UNVERIFIED` can never be AUTO_RESOLVED.
- PRIMARY evidence is required for AUTO_RESOLVED by default.
- Confidence cannot override deterministic gates.
- Cache identity is content-addressed over the complete resolver request and model configuration.
- Repeating the same cached resolution is idempotent and does not append duplicate resolution history.
- Zero ambiguities produces a no-op and no API call.

## Assistant fresh-tree verification

Environment note: Linux runtime without PySide6, so the existing GUI test is skipped here. User Windows/Python 3.11 remains authoritative.

```text
192 passed
1 skipped (PySide6 unavailable)
0 failed
```

Dedicated Stage 7.3 tests cover:

- strong verified candidate AUTO_RESOLVED path;
- RAW immutability;
- detector auto-eligibility gate;
- PRIMARY evidence gate;
- competing-candidate margin gate;
- STRONG-vs-PARTIAL semantic support gate;
- UNRESOLVED path;
- LLM_UNVERIFIED persistence and non-automation;
- old-detector isolation;
- semantic-cache reuse and resolution-history idempotence;
- malformed/unknown candidate hard failure;
- no STT runtime dependency;
- zero-ambiguity no-op.
