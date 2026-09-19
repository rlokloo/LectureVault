# Stage 10.2.2 Audit

- Package: 0.16.3
- SQLite schema: v12 (unchanged)
- Contract: `stage1022-context-aware-grounding-v3`
- Verifier: `stage1022-context-aware-concept-verifier-v3`
- Prompt: `stage1022-context-aware-grounding-v3`
- Cache schema: `stage1022-concept-verification-cache-v3`

## Guarantees added

1. Exact Canonical CLAIM_SUPPORT excerpts remain unchanged and distinct from neighboring context.
2. Verification context is clipped to the same Canonical segment and cannot cross chunk/segment boundaries.
3. Speaker role/label is supplied in a separately labeled metadata channel and omitted when unknown.
4. Context/metadata participate in concept snapshot/cache identity.
5. Resource `SCOPE_OR_TAXONOMY_DIFFERENCE` maps deterministically to non-blocking `INSUFFICIENT_EVIDENCE`.
6. `DIRECT_CONFLICT` is reserved by prompt contract for incompatible claims under the same target/scope/conditions.

## Local verification

Focused Stage 10.1/10.2/10.2.1/10.2.2 tests: 27 passed.
Full regression: 340 passed, 1 skipped (PySide6 unavailable in Linux test environment).
