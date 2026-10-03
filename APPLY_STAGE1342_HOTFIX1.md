# Apply Stage 13.4.2 Hotfix 1

Stage 13.4.2 Hotfix 1 hardens ambiguous/invalid follow-up resolution.

## Scope

- Keep LectureVault at `0.29.0` / schema `v22`.
- Convert invalid follow-up resolver payloads to a safe `UNRESOLVED` turn instead of raising a CLI-visible exception.
- Preserve the raw invalid resolver payload and validation error for audit.
- Do not create a grounded-QA run for the unresolved turn.
- Do not accept invalid context references.

After overlaying the files, reinstall the editable package and run the focused tests from the accompanying audit instructions. No database migration is required.
