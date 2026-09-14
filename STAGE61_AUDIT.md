# Stage 6.1 Audit — Resource Binding + Lexicon Quality Gate

## Purpose

Complete the Stage 6 production-quality contract before `stage6-pass`.

## Functional contract

### Lecture resource binding

- Native Windows multi-file selection in the Recorder GUI.
- Repeated Add operations are cumulative; they never implicitly clear prior files.
- Files from different directories can coexist in one selection.
- Normalized absolute path de-duplication.
- Remove Selected and explicitly confirmed Clear All.
- Full path tooltips.
- Selected files become explicit `PRIMARY` resources.
- Unselected registered course resources remain implicit `COURSE_CONTEXT`.
- Binding captures an immutable `resource_version` snapshot, not merely a filename.
- Existing resources are reused by SHA-256.
- New external files reuse Stage 5 parsing/source snapshots and Stage 5.5A visual grounding.
- New corpus content refreshes the deterministic course lexicon once.
- Existing lectures can be edited after recording through GUI or CLI.
- External historical recordings use the same pending PRIMARY selection.

### Lexicon quality gate

- Broad Course Lexicon and STT-eligible keyword list are separate layers.
- Generic administrative/discourse terms are excluded from STT routing.
- Suspicious layout/common-word acronyms are excluded.
- Malformed phrase fragments are excluded.
- Simple singular/plural families are de-duplicated at routing/export time.
- Grounded acronyms and technical phrases remain eligible.
- Exact PRIMARY resource-version evidence receives the strongest routing boost.
- Transcript exact match remains stronger than week/file-name heuristic.
- Visual AI cannot independently create lexicon terms; Stage 5 text grounding remains required.

## Schema

Schema version: **6**

Added table:

```text
lecture_resource_bindings
```

Key fields:

```text
binding_pk
lecture_pk
resource_pk
version_pk
role=PRIMARY
selected_by=USER
created_at
updated_at
```

The `version_pk` pin is essential: future replacement of a professor file must
not silently change which resource version was associated with a past lecture.

## Automated verification

Build-environment result:

```text
62 passed
1 skipped (PySide6 unavailable in isolated environment)
0 failed
```

Expected Windows user environment with PySide6:

```text
63 passed
0 skipped
0 failed
```

## Acceptance criteria

1. Package version is `0.10.0`.
2. `pytest -ra` reports zero failures; skipped tests are explicitly accounted for.
3. Schema migrates v5 -> v6 without changing existing row counts.
4. Repeated GUI Add Files operations preserve earlier selections.
5. Duplicate path selections do not produce duplicate list entries.
6. Selected resources bind to the created lecture as PRIMARY.
7. Existing course resources are reused by hash/version rather than duplicated.
8. A new external resource is parsed, snapshot-preserved, and visually grounded when applicable.
9. Existing lecture bindings can be listed, added, and removed without deleting the resource.
10. Rebuilt `stage61-v1` lexicon removes obvious extraction noise from STT keyword routing.
11. PRIMARY resource evidence receives `primary_resource=...` routing reason.
12. Unselected course resources remain available through lower-priority course context.
13. No private/runtime artifacts are staged by Git.

## Non-goals

- Stage 7 Ambiguity Resolver.
- LLM-based term generation.
- Automatic deletion of registered resources when a binding is removed.
- Uploading private resources to GitHub.
