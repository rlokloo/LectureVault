# Stage 6.3 — GUI Resource Binding Acceptance Hardening

This overlay targets LectureVault 0.11.4 and bumps the package to 0.11.5.

Changes:
- Existing-lecture resource editor now supports Clear All with explicit relation-only semantics.
- Added `LectureResourceBindingService.unbind_all()`.
- Added Qt regression coverage for cumulative native file picking, multi-directory accumulation, cancel preservation, normalized-path deduplication, filename/path tooltips, Remove Selected, and Clear All.
- Added persistence/immutability regression coverage proving exact version pinning survives service reopen and unbinding preserves resource/version/preserved source/parsed blocks/raw transcript.
- No STT or paid visual-analysis API is invoked by these binding operations.
