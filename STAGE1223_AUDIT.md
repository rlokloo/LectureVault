# Stage 12.2.3 Audit

Implemented:

- side-effect-free `ObsidianPublisher.prepare()` sharing Stage 11 validation/rendering semantics with real publication;
- read-only semantic publication-run lookup;
- graph-linked Preview selection using the selected pipeline graph / active projection;
- active Stable Anchor publication versus numerically highest historical revision reporting;
- prospective immutable version/path calculation without filesystem writes;
- active concept/relation counts scoped to the selected graph run;
- held-section reporting;
- read-only Concept Note and Lecture Anchor managed-block conflict inspection;
- Preview tab with publication/reuse/anchor/graph metadata and exact Markdown text;
- fully-held resolution handling as non-publishable preview;
- regression tests proving Preview does not create publication rows/artifacts/files or mutate conflict registry state.

Not changed:

- SQLite schema remains v18;
- real publication remains routed through Stage 11/12.1 pipeline paths;
- Preview exposes no Publish button and performs no provider calls;
- Recorder, Transcript Review, Verification Review, audio evidence, and graph extraction semantics are unchanged.
