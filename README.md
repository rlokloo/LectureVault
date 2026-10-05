# LectureVault

LectureVault is a local-first bilingual AI lecture knowledge management system.
The current implementation baseline is **Stage 11.1 target-scoped Obsidian publication versioning / package version 0.18.1**.

Implemented:

- Stage 0: configuration, SQLite, lecture identity, job state machine;
- Stage 1: Windows microphone recorder core and Lecture Markers;
- Stage 2: PySide6 Recorder GUI and microphone preflight;
- Stage 3: deterministic audio validation, quality analysis, VAD and chunking;
- Stage 3.5: existing audio import, immutable source preservation and canonical WAV;
- Stage 4: multilingual GPT-Transcribe with retry/cache and raw transcript artifacts;
- Stage 5: course-resource scanning, versioned preservation, parsing and provenance blocks;
- Stage 5.5: visual rendering, importance routing and optional multimodal analysis;
- Stage 6: grounded course lexicon, validated acronym aliases, provenance-preserving routing, and lecture-specific keyword selection;
- Stage 6.1: explicit per-lecture PRIMARY resource bindings, cumulative native file picker, and stricter lexicon/STT keyword quality gates;
- Stage 6.2: LLM-assisted semantic relevance and safe canonicalization with deterministic provenance guards, local caching, and closed-evidence-world constraints;
- Stage 6.3: GUI resource-binding acceptance hardening, persistence checks, and safe remove/clear behavior for new and historical lectures.
- Stage 7: precision-first transcript ambiguity detection and resolution over immutable RAW transcripts;
- Stage 7.5: immutable, versioned Canonical Transcript generation from accepted resolution overlays;
- Stage 7.6: selected-sample human Gold Reference evaluation with WER/CER and error analysis;
- Stage 7.7: grounded PRIMARY-notebook CODE_IDENTIFIER detection and resolution support.
- Stage 8.0: grounded-evidence and atomic-claim contract/schema foundation with Canonical/resource provenance guards.
- Stage 8.1: immutable Canonical evidence loading, exact excerpt/span location, segment-local coordinates, and chunk-envelope validation.
- Stage 8.2: LLM-assisted atomic claim extraction with deterministic Canonical excerpt location, PRIMARY-resource context separation, ambiguity gating, overlap-duplicate marking, and content-addressed reuse.
- Stage 8.2.1: character-exact evidence-copy prompt hardening and invocation-vs-source reuse accounting.
- Stage 8.3: versioned concept grouping over immutable atomic claims, with deterministic exact-key seeds, semantic cross-segment merging, concept-class separation, full-membership validation, and Stage 9-ready groups.
- Stage 8.3.1: semantic concept-class hardening that separates claim role from concept class, permits mixed administrative mentions inside substantive concepts, and strengthens note-heading granularity against over-merge.
- Stage 9.1: schema-v11 deterministic bilingual-note foundation with EN/KO paired summaries, complete claim coverage, multilingual source provenance, isolated Korean AI enrichment, and non-merged chunk-level audio evidence for draft previews.
- Stage 9.2: concept-scoped grounded bilingual synthesis with English/Korean alignment over the same claims, Korean-source meaning preservation, academic-only Korean AI enrichment, deterministic coverage validation, per-concept cache/repair, and draft-only materialization.
- Stage 10.1: schema-v12 independent-verification foundation with five verification dimensions, four verdicts, exact evidence mappings, selective section HOLD, AI-only OMIT degradation, and deterministic publication gates.
- Stage 10.2: concept-scoped independent semantic verification over Canonical evidence, Stage 8 claims, Stage 9 EN/KO pairs, exact PRIMARY-bound resource blocks, and AI enrichments, with multilingual alignment checks, per-concept cache/repair, and deterministic publication gating.
- Stage 10.2.1: semantic-policy hardening that structurally separates PRIMARY-resource silence/incompleteness from material qualification mismatch/conflict and permits conservative entailed paraphrases.
- Stage 10.2.2: context-aware claim grounding using bounded Canonical neighboring context plus explicit speaker metadata, while preserving exact evidence spans; adds scope/taxonomy-safe PRIMARY resource classification.
- Stage 10.3: immutable verification-resolution planning, resolved note revisions, targeted concept re-verification, source-result reuse provenance, and final READY/HOLD/warning resolution status.
- Stage 11: verified/resolved Obsidian Markdown publication with HOLD filtering, AI-omission propagation, frontmatter provenance, chunk-level audio evidence, atomic no-overwrite writes, reuse, and user-edit protection.
- Stage 11.1: target-scoped publication versioning so each `(vault_path, lecture_notes_dir)` has an independent v001/v002 namespace while historical publication rows remain immutable.

## Runtime baseline

- Windows
- Git Bash
- Python 3.11
- SQLite
- Canonical notes: Obsidian (later rendering stage)

## Update / test

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
pip install -e ".[dev]"
pytest -ra
```

## Initialize / migrate database

```bash
lecturevault init
```


## Stage 5 — Resource ingestion

Put professor-provided materials under the configured course folder:

```text
courses/time_series_data_analysis/resources/
├── syllabus/         # PDF
├── lecture_slide/    # PDF / PPTX
├── lab_practice/     # IPYNB
├── reference/        # PDF / links.yaml / .url
└── assignment/       # IPYNB / CSV / XLSX / DOCX
```

Ingest the entire course context without week folders:

```bash
lecturevault ingest-resources \
  --course TSDA \
  --term 2026F
```

Inspect the registry:

```bash
lecturevault list-resources --course TSDA --term 2026F
lecturevault show-resource --resource-pk RESOURCE_PK
```

Parsed resources are stored as immutable/versioned source snapshots plus structured
JSON artifacts under `data/resources/`. PDF pages, PPTX slides, notebook cells,
DOCX paragraphs/tables and tabular previews retain provenance locators. External
reference URLs are registered but **not fetched from the web** in Stage 5.

See `APPLY_STAGE5.md` and `STAGE5_AUDIT.md` for the exact acceptance procedure.

## Stage 5.5 — Visual Resource Grounding

LectureVault can render PDF pages and PPTX slides into local PNG evidence, classify whether each page/slide is text-only or visually important, and optionally analyze selected visual evidence using a multimodal model.

```bash
lecturevault ground-visuals --course TSDA --term 2026F
lecturevault list-visuals --resource-pk <RESOURCE_PK>
lecturevault analyze-visuals --resource-pk <RESOURCE_PK> --min-importance VISUAL_CRITICAL --max-visuals 2
```

Multimodal analysis is intentionally opt-in. Original course files and rendered/analysis artifacts remain local; the selected rendered image is sent to the configured API only when `analyze-visuals` is explicitly run.

## Stage 6 — Grounded Course Lexicon

Build a grounded, versioned course technical lexicon from the latest Stage 5 text corpus and optional Stage 5.5 visual support:

```bash
lecturevault build-lexicon --course TSDA --term 2026F
lecturevault list-lexicon --course TSDA --term 2026F --limit 50
lecturevault lexicon-keywords \
  --course TSDA \
  --term 2026F \
  --lecture-id TSDA-2026F-20260910-L01
```

The lexicon is provenance-preserving:

- each term remains linked to resource/version/block evidence;
- exact duplicate resources are deduplicated by SHA-256;
- visual-analysis output may support an existing text-grounded term but cannot create a term by itself;
- written acronym pairs can become validated aliases when grounded evidence supports them;
- malformed, generic, suspicious, or weak acoustic-hint candidates are filtered by deterministic quality rules.

The current extractor baseline is `stage611-v3`.

`transcribe --auto-keywords` remains deterministic and does **not** automatically trigger the paid semantic API. LLM-assisted semantic routing is invoked explicitly through `lexicon-keywords`.

See `APPLY_STAGE6.md`, `STAGE6_AUDIT.md`, `APPLY_STAGE611_V3.md`, and `STAGE611_V3_AUDIT.md`.

## Stage 6.1 — Lecture Resource Binding

The Recorder GUI supports cumulative native Windows file attachments. Repeated `Add Files...` operations preserve earlier selections, including files from different directories.

Attachment behavior:

- native Windows multi-file picker;
- repeated Add operations accumulate selections;
- normalized absolute-path deduplication;
- filename display with full-path tooltip;
- Cancel preserves existing selections;
- Remove Selected removes only chosen items;
- Clear All clears the current lecture selection.

Selected resources become `PRIMARY` evidence for that lecture. Unselected registered course materials remain `COURSE_CONTEXT`.

Existing and historical lectures can be edited from the GUI or CLI:

```bash
lecturevault bind-resources \
  --lecture-id <LECTURE_ID> \
  --file "/c/path/a.pptx" \
  --file "/d/path/b.ipynb"

lecturevault list-lecture-resources \
  --lecture-id <LECTURE_ID>

lecturevault unbind-resource \
  --lecture-id <LECTURE_ID> \
  --resource-pk <RESOURCE_PK>
```

Bindings pin the exact resource version. Existing registered resources are reused when possible; external files are imported/snapshotted and parsed before binding.

Binding changes are metadata operations:

- they do not overwrite preserved source files;
- they do not delete resource/version/block records when a binding is removed;
- they do not mutate raw transcripts;
- they do not rerun STT;
- they do not automatically invoke paid visual analysis.

See `APPLY_STAGE61.md` and `STAGE61_AUDIT.md`.

## Stage 6.2 — LLM-Assisted Semantic Routing

LectureVault uses a hybrid architecture for lecture-specific lexicon routing:

1. deterministic candidate extraction and quality filtering;
2. deterministic resource/version/provenance tracking;
3. transcript/query and PRIMARY-resource context signals;
4. optional LLM semantic relevance and canonical phrase normalization;
5. deterministic provenance guards around all semantic merges.

Run the semantic router explicitly:

```bash
lecturevault lexicon-keywords \
  --course TSDA \
  --term 2026F \
  --lecture-id TSDA-2026F-20260910-L01 \
  --limit 40 \
  --keyword-limit 40 \
  --semantic-router llm \
  --semantic-strict
```

Semantic relevance uses four labels:

- `HIGH`: directly taught, explained, demonstrated, or actively used in the current lecture;
- `MEDIUM`: directly useful to the current lecture and supported by current-lecture evidence;
- `LOW`: peripheral, overview-only, assignment-only, weakly supported, or not sufficiently current;
- `REJECT`: unrelated, future-topic, past-topic, or unsupported for the current lecture.

Only `HIGH` and `MEDIUM` terms are emitted when semantic routing is active. The keyword limit is therefore a **maximum**, not a target that must be filled.

The semantic prompt follows a closed-evidence-world policy. The model must not promote a term solely because general domain knowledge says that it is related to a selected concept. A course-context-only candidate without transcript/query or PRIMARY support cannot be promoted above the allowed evidence ceiling.

Canonicalization is phrase normalization, not ontology mapping. The model may choose only supplied safe canonical options, and deterministic provenance guards prevent unrelated concept merges.

Semantic results are cached locally under:

```text
data/lexicon/semantic_routing/
```

Repeated runs with the same semantic fingerprint reuse the cache unless explicitly forced.

Relevant Stage 6.2 audit milestones are documented in:

- `APPLY_STAGE62.md` / `STAGE62_AUDIT.md`
- `APPLY_STAGE621.md` / `STAGE621_AUDIT.md`
- `APPLY_STAGE622.md` / `STAGE622_AUDIT.md`
- `APPLY_STAGE623.md` / `STAGE623_AUDIT.md`

## Stage 6.3 — GUI Binding Acceptance Hardening

Stage 6.3 hardens the resource-binding GUI and acceptance contract for both new and historical lectures.

The accepted behavior includes:

- cumulative multi-directory file selection;
- normalized-path deduplication;
- Cancel-preserves-selection behavior;
- filename display and full-path tooltips;
- Remove Selected and Clear All controls;
- exact version-pinned PRIMARY bindings;
- persistence after closing and reopening the application;
- safe unbinding without deleting preserved resource data;
- no raw transcript mutation;
- no automatic STT rerun;
- no automatic paid Vision call.

See `APPLY_STAGE63.md` and `STAGE63_AUDIT.md`.

## Stage 6 Final Architecture

Stage 6 intentionally separates deterministic facts from semantic judgment.

Deterministic responsibilities:

- immutable source/resource preservation;
- resource hashes and versions;
- lecture-resource bindings;
- evidence provenance;
- candidate extraction;
- lexicon quality gates;
- alias validation;
- semantic cache identity;
- safety constraints around canonical merges.

LLM responsibilities:

- lecture-specific semantic relevance for ambiguous candidates;
- safe canonical phrase choice within deterministic candidate families.

This keeps LectureVault auditable while using the LLM only where semantic interpretation materially improves routing quality.

## Stage 8.2 — Grounded Atomic Claim Extraction

Stage 8.2 extracts atomic lecture claims from an explicitly pinned immutable Canonical Transcript. The model proposes claim text plus an exact verbatim transcript excerpt; it never supplies trusted character offsets or timestamps. LectureVault Stage 8.1 deterministically resolves the excerpt to global/segment-local character coordinates and preserves only the source chunk time envelope.

PRIMARY resources can be supplied as bounded context for terminology and can be stored only as `RESOURCE_CONTEXT`. A PRIMARY block cannot create a lecture claim when the corresponding transcript excerpt is absent. Pending/raw-preserving ambiguities that occur inside a claim's exact transcript evidence force that claim to `UNCERTAIN` and are stored as meaning-critical dependencies. Exact repeated evidence or claim text across overlapping chunk envelopes is marked with `OVERLAP_DUPLICATE_OF`; Stage 8.2 does not perform fuzzy/semantic deduplication.

Run claim extraction explicitly:

```bash
lecturevault extract-claims \
  --lecture-id TSDA-2026F-20260910-L01 \
  --canonical-pk <CANONICAL_PK> \
  --speaker-role TA \
  --speaker-label "Lab TA"
```

If `--canonical-pk` is omitted, the latest stored Canonical version for that lecture is selected. Speaker role/label are explicit metadata only; LectureVault does not infer speaker identity or perform diarization here. Results are written under `data/claims/atomic/`, while per-segment provider responses use content-addressed cache entries under `data/claims/cache/`. Repeating an identical completed extraction reuses the immutable claim artifact.

`EXTRACTED` means the Stage 8 extraction/evidence invariants passed. It does **not** mean the claim has been independently verified as academically correct; Stage 10 owns support/contradiction verification and the publication gate.

See `APPLY_STAGE82.md`, `STAGE82_AUDIT.md`, and `STAGE8_CONTRACT.md`.


## Stage 9.2 — Grounded Multilingual Bilingual Note Synthesis

Stage 9.2 generates one bilingual draft section per pinned Stage 8 concept group. Each concept is synthesized independently and cached independently. Lecture-derived English/Korean units may use only the grounded atomic claims in that concept; AI general knowledge is isolated to Korean `Additional Explanation — AI` entries for academic concepts.

Korean-source and mixed-source claims are first represented in the English synthesis, then the Korean output is generated against the original supporting claims as well as the aligned English meaning; the prompt explicitly forbids relying on simple back-translation. EN and KO units share the exact same supporting claim set. Every source claim receives exactly one coverage state.

Run the draft generator explicitly with pinned Stage 8 inputs:

```bash
lecturevault generate-note \
  --lecture-id TSDA-2026F-20260910-L01 \
  --claim-run-pk <CLAIM_RUN_PK> \
  --grouping-run-pk <GROUPING_RUN_PK>
```

Provider responses are cached per concept under `data/notes/cache/`. API failures occur before note rows are persisted. After all concept outputs pass deterministic validation, LectureVault writes the Stage 9.1 note tables and materializes `structured_note.json` plus `note_preview.md` under `data/notes/drafts/`. The draft remains `DRAFT_ONLY` until Stage 10 verification.

See `APPLY_STAGE92.md`, `STAGE92_AUDIT.md`, and `STAGE9_CONTRACT.md`.

## Stage 10.1 — Independent Verification Foundation

Stage 10.1 adds schema-v12 versioned verification runs, exact verification-evidence mappings, and deterministic publication gates over completed Stage 9 `DRAFT_ONLY` notes. It separates claim grounding, summary grounding, bilingual translation alignment, PRIMARY-resource consistency, and AI-enrichment verification. Non-supported lecture-derived results selectively hold affected sections; failed AI enrichment can be omitted without rewriting or blocking otherwise grounded lecture content. Semantic verification itself is deferred to Stage 10.2.


## Stage 10.2.1 — Semantic Policy Hardening

Stage 10.2.1 keeps schema v12 and the Stage 10.1/10.2 persistence model unchanged. It hardens verifier semantics in three places:

- PRIMARY-resource comparison now emits one of `DIRECT_AGREEMENT`, `SILENT_OR_INCOMPLETE`, `MATERIAL_QUALIFICATION_MISMATCH`, or `DIRECT_CONFLICT`; LectureVault derives the verdict deterministically. Resource silence maps to `INSUFFICIENT_EVIDENCE` and does not block publication.
- Summary grounding accepts faithful paraphrases and conservative logical/mathematical entailments that introduce no new actor, object, condition, quantity, modality, technical identity, causality, or scope.
- Claim grounding remains strict to the exact Canonical excerpt: plausible speaker metadata or narrowed context not present in that excerpt cannot make a claim fully supported.

The semantic contract/prompt/cache identities are versioned so existing Stage 10.2 completed runs and caches remain immutable and are not reused under the hardened policy.

See `APPLY_STAGE1021.md`, `STAGE1021_AUDIT.md`, and `STAGE10_CONTRACT.md`.


## Stage 10.2.2 — Context-Aware Grounding & Scope-Safe Resource Verification

Stage 10.2.2 keeps schema v12. Exact Canonical CLAIM_SUPPORT excerpts remain immutable provenance, while the independent verifier additionally receives a bounded within-segment `verification_context` (default ±320 chars) for local coreference and explicit speaker role/label metadata already pinned on the atomic claim. These channels are labeled separately so transcript wording is not conflated with metadata. PRIMARY-resource verification also distinguishes `SCOPE_OR_TAXONOMY_DIFFERENCE` from direct conflict; the former maps to informational `INSUFFICIENT_EVIDENCE`, while same-scope qualification mismatches/conflicts remain blocking.

## Stage 10.3 — Verification Resolution & Targeted Re-verification

Stage 10.3 adds schema v13 and turns Stage 10 HOLD findings into explicit, auditable resolution decisions without mutating Stage 8 claims, Stage 9 drafts, or earlier verification runs. Supported actions are `REWRITE_SUMMARY_TO_EVIDENCE`, `ADD_SUPPORTING_CLAIM`, `REVISE_CLAIM_TO_EVIDENCE`, `OMIT_AI_ENRICHMENT`, `ACCEPT_RESOURCE_CONFLICT`, and `KEEP_HOLD`.

A resolved candidate is materialized as a new Stage 9-compatible note revision. Only concepts whose effective claim/summary/support content changed are sent through the Stage 10.2.2 verifier again; unchanged concepts reuse their earlier verification results after deterministic note-ID remapping. `ACCEPT_RESOURCE_CONFLICT` is human-only and produces a final `READY_WITH_WARNINGS` state only when no unrelated blockers remain.

See `APPLY_STAGE103.md`, `STAGE103_AUDIT.md`, and `STAGE10_CONTRACT.md`.

## Stage 11 — Obsidian Publication

Stage 11 publishes completed Stage 10.3 resolved notes as version-safe Obsidian Markdown. Held sections are excluded from the verified body and listed separately under `Held for Review`; AI enrichments omitted by Stage 10 are not rendered. Publication is SHA-tracked: identical intact outputs are reused without a write, while user-edited files are never overwritten and force a new `__vNNN.md` version.

```bash
lecturevault publish-note \
  --lecture-id TSDA-2026F-20260910-L01 \
  --resolution-run-pk <resolution_run_pk> \
  --vault-path "/path/to/ObsidianVault"
```

## Stage 11.2 concept knowledge graph

LectureVault can build a stable academic concept graph from a completed Stage 10.3 resolution run. The internal SQLite graph is the source of truth; Obsidian Concept Notes and wikilinks are a projection for browsing. Held sections, lab procedures, and administrative sections are excluded from verified academic graph construction.

Commands:
- `lecturevault build-concept-graph --lecture-id ... --resolution-run-pk ...`
- `lecturevault list-concepts`
- `lecturevault show-concept --concept-pk ...`
- `lecturevault publish-concept-graph --lecture-id ... --graph-run-pk ... --vault-path ...`

## Stage 12.1 — Resumable E2E Orchestrator

Stage 12.1 adds an artifact-aware orchestration layer without replacing the existing immutable stage processors or the legacy coarse-grained `jobs.state` lifecycle. Each explicit pipeline invocation creates a persistent `pipeline_run`; each stage is tracked in `pipeline_step_runs` with its output identity, reuse flag, provider-call count, review/block status, and failure details. `resume-pipeline` continues the same run from the first non-completed step.

```bash
lecturevault run-pipeline \
  --lecture-id TSDA-2026F-20260910-L01 \
  --vault-path "/path/to/ObsidianVault"

lecturevault show-pipeline \
  --lecture-id TSDA-2026F-20260910-L01

lecturevault resume-pipeline \
  --lecture-id TSDA-2026F-20260910-L01
```

Use `--no-publish` to run through graph construction without writing to Obsidian, and `--stop-after <STEP>` for controlled acceptance/debug runs. Human ambiguity review and unresolved Stage 10.3 verification proposals produce `WAITING_FOR_REVIEW`; `READY_WITH_HELD_SECTIONS` is a non-failure terminal outcome and continues through publication/graph projection, while a full final `HOLD` blocks publication.

The orchestrator reuses the existing processors' immutable artifacts rather than rewriting their cache/input-hash logic. Stage 3/4 reuse additionally validates preserved source identities so downstream runs do not silently accept a transcript whose recording or audio-processing manifest changed.

See `APPLY_STAGE121.md` and `STAGE121_AUDIT.md`.

## Stage 12.2.1 — Review Console Foundation

Stage 12.2.1 adds a separate Review Console without changing the Recorder GUI:

```bash
lecturevault review-console
```

Open a specific lecture directly:

```bash
lecturevault review-console \
  --lecture-id TSDA-2026F-20260910-L01
```

The foundation provides:

- lecture selection and persisted pipeline-run history;
- all 15 Stage 12.1 pipeline steps with status, reuse, attempts, provider calls, and output identity;
- explicit Start Pipeline / Resume Pipeline actions on a background `QThread`;
- current-detector transcript ambiguity review with candidate acceptance, custom resolution, and RAW-preserving rejection;
- non-destructive master-audio playback and segment-range seeking;
- an explicit warning that displayed audio ranges are chunk/segment provenance rather than exact sentence timestamps.

Opening the Review Console is read-only with respect to the LectureVault database and Obsidian Vault. Database initialization remains an explicit prior operation (`lecturevault init` / normal pipeline setup). Review decisions and Start/Resume buttons are the only Stage 12.2.1 mutation paths.

### Stage 12.2.2 Verification Review

`lecturevault review-console` now exposes Stage 10 verification/resolution data in the Verification tab. It distinguishes source and targeted verification, renders grounded lecture/resource evidence, can play independent claim evidence spans, and applies only the resolution-overlay actions allowed for each verification dimension. Completed or ready-for-reverification resolution runs are read-only. Viewing the tab is side-effect free.
## Stage 12.2.3 Publication Preview

`lecturevault review-console` now includes a side-effect-free Preview tab. The preview uses the same Obsidian renderer and publication identity logic as the real publisher but performs only read operations: it does not create publication runs, published-note rows, artifacts, graph selections, anchor updates, or Markdown files.

For lectures with an active concept-graph projection, Preview renders the graph-linked lecture note and distinguishes the Stable Anchor target from the numerically highest historical revision. It also reports the active graph, concept/relation counts, held sections, prospective reuse/version/path, and managed Concept/Anchor conflicts without changing registry status.


## Stage 13.1 — Search Corpus & Deterministic Retrieval

Stage 13.1 introduces an immutable search-corpus snapshot over completed Stage 12 pipeline graph lineages. Search reads SQLite knowledge concepts, final note sections, atomic claims, summaries, typed relations, and evidence directly; Obsidian Markdown is not a search source.

```bash
lecturevault build-search-corpus --course TSDA --term 2026F
lecturevault show-search-corpus --search-corpus-run-pk searchcorpus_...
lecturevault search --course TSDA --term 2026F --query "residual"
lecturevault search --course TSDA --term 2026F --query "잔차가 뭐야?"
```

The corpus selector uses the latest completed pipeline for each lecture and records the graph/resolution/resolved-note/final-verification identities rather than the pipeline-run identity itself. Audit-only reruns that reuse the same immutable graph therefore reuse the same search corpus. Retrieval is provider-free and deterministic: exact English/Korean concept names and aliases are ranked first, then claim/summary lexical matches and verified relation context. One-hop graph expansion is restricted to the graph run selected by the corpus snapshot. Academic HOLD sections, lab procedure sections, and administrative sections remain searchable as separate channels; HOLD content is never used for verified graph traversal.

## Stage 13.2 — Grounded Q&A

Stage 13.2 answers questions only from the immutable Stage 13.1 search-corpus lineage. It reuses the deterministic retriever, then validates the selected final verification resolution before packing citation-eligible claim and relation evidence. AI enrichment is not an answer source, final HOLD sections are not cited, and accepted resource-consistency warnings remain distinct from HOLD.

```bash
lecturevault ask \
  --course TSDA \
  --term 2026F \
  --question "잔차가 뭐야?"
```

Pin a specific corpus or lecture when needed:

```bash
lecturevault ask \
  --search-corpus-run-pk searchcorpus_... \
  --lecture-id TSDA-2026F-20260910-L01 \
  --question "How was residual described in this lecture?"
```

Every request creates a Q&A history row. Identical completed contexts may reuse a prior answer with zero provider calls while preserving a new request record and `reused_from_qa_run_pk`. Use `--no-reuse` to force a new provider run.

```bash
lecturevault list-qa-runs --course TSDA --term 2026F
lecturevault show-qa-run --qa-run-pk qarun_...
```

`ANSWERED` requires exact in-context citation IDs plus a separate grounding-verifier pass for every factual answer unit. `HELD` is reserved for relevant final-resolution HOLD evidence that prevents the requested claim. `ABSTAINED` means the permitted lecture evidence is insufficient; LectureVault does not fill the gap with general model knowledge. Provider/parsing/grounding failures are persisted as failed Q&A runs rather than being relabeled as abstentions.

Stage 13.2 upgrades the additive SQLite schema to v20. Existing Stage 13.1 search corpus rows and historical artifacts are preserved. The existing `lecturevault search` path remains provider-free and uses its read-only bootstrap; it does not initialize or migrate the database.

See `APPLY_STAGE132.md` and `STAGE132_AUDIT.md`.

## Stage 13.3.1 — Query Plan Foundation

Stage 13.3.1 adds an auditable retrieval-plan layer in front of the existing Stage 13.2 grounded-answer path without yet changing evidence selection into multi-hop execution. Every new Q&A request first performs the provider-free Stage 13.1 seed retrieval. Simple single-anchor questions receive a deterministic plan with zero planner calls; comparison or multi-part questions may use a strict structured planner that can select only seed-anchor IDs and the closed LectureVault operation/relation vocabularies.

Exact-repeat completed Stage 13.3.1 requests can reuse before retrieval planning, so repeated complex questions create a new history row with zero planner/answer/verifier provider calls. Planner output is non-evidentiary: only Stage 13.2 citation-eligible evidence can still support answer units.

`lecturevault show-qa-run --qa-run-pk qarun_...` reconstructs the persisted plan mode/version, planner usage, and ordered subquestions before showing the existing answer/citation/grounding history. Invalid structured plans produce persisted `FAILED` runs and retain the planner usage/output needed for audit.

Stage 13.3.1 upgrades the additive SQLite schema to v21. Existing Stage 13.2 Q&A rows are not rewritten. The v21 executor/comparison tables are created as empty forward-compatible audit structures; bounded graph traversal and comparison classification are implemented only in later Stage 13.3 slices.

See `STAGE133_CONTRACT.md`, `STAGE133_IMPLEMENTATION_PLAN.md`, `APPLY_STAGE1331.md`, and `STAGE1331_AUDIT.md`.

## Stage 13.3.2 — Multi-hop Retrieval Executor

Stage 13.3.2 executes the validated Stage 13.3.1 retrieval plan with deterministic, bounded graph traversal. Graph expansion is limited to two hops and remains inside the exact `graph_run_pk` pinned by each search-corpus membership. A relation becomes citation-eligible only when its relation evidence resolves through a supported atomic claim to exact `CLAIM_SUPPORT` evidence; seed-search relations are not implicitly trusted once graph execution is active.

The executor can fetch full section evidence for planned anchors, validate relation provenance, retrieve grounded endpoint sections, and group results by lecture. Every operation is persisted in `grounded_qa_retrieval_steps` and reconstructed by `lecturevault show-qa-run`. Exact-repeat reuse clones the retrieval audit without rerunning retrieval or provider calls.

Stage 13.3.2 bumps LectureVault to 0.26.0 while retaining SQLite schema v21 because the retrieval-step tables were introduced additively in Stage 13.3.1. Cross-lecture variation classification and COMPLETE/PARTIAL/NONE coverage remain deferred to Stage 13.3.3.

See `STAGE133_CONTRACT.md`, `APPLY_STAGE1332.md`, and `STAGE1332_AUDIT.md`.

## Stage 13.3.3 — Cross-Lecture Comparison & Coverage

Stage 13.3.3 bumps LectureVault to 0.27.0 while retaining SQLite schema v21. It adds grounded comparison analysis with `NO_MATERIAL_DIFFERENCE`, `COMPATIBLE_VARIATION`, `DIFFERENT_EMPHASIS`, and `UNRESOLVED_CONFLICT`; exact comparison-evidence bindings; subquestion-aware answer-unit bindings; and `COMPLETE` / `PARTIAL` / `NONE` coverage reporting. Comparison classifications remain analytical metadata and do not replace Stage 10.3 HOLD or lecture evidence. Comparative answer units must cite evidence from every validated comparison side.

## Stage 13.4.1 — Conversational Q&A Session Foundation

LectureVault now supports persistent grounded-Q&A sessions. A session is pinned to a completed search corpus and stores immutable user turns, direct query resolution, and links to the existing grounded Q&A run history. Stage 13.4.1 intentionally does **not** resolve conversational follow-ups yet: every `ask-session` turn uses the current message verbatim and does not treat prior conversation text as evidence.

Commands: `start-qa-session`, `ask-session`, `list-qa-sessions`, `show-qa-session`, `close-qa-session`.

## Stage 13.4.2 — Conversational Follow-up Resolver

Stage 13.4.2 adds bounded conversational query resolution on top of the Stage 13.4.1 session layer. Self-contained session messages remain provider-free `DIRECT` resolutions. Follow-up fragments such as `그럼 L9001에서는?` or `L01이랑 비교하면?` can use up to six prior completed turns to reconstruct one standalone question before the normal grounded retrieval/Q&A pipeline runs again.

Conversation context is **not evidence**. The resolver receives prior user messages, prior resolved questions, and lecture-scope metadata only; prior assistant answer text and citations are deliberately excluded. Every borrowed referent is persisted in `grounded_qa_turn_context_refs`. If a follow-up cannot be resolved safely, the turn is stored as `UNRESOLVED` with a clarification question and no grounded-Q&A run is created.

Stage 13.4.2 bumps LectureVault to 0.29.0 and keeps SQLite schema v22 unchanged. See `APPLY_STAGE1342.md`, `STAGE1342_AUDIT.md`, `STAGE134_CONTRACT.md`, and `STAGE134_IMPLEMENTATION_PLAN.md`.

## Stage 13.4.3 — Conversational Grounding Hardening

Stage 13.4.3 hardens the conversational grounded-Q&A path for study use. Common lecture-only and comparison follow-ups are resolved deterministically with zero resolver-provider calls when the prior topic/lecture can be recovered safely. A user response to an immediately preceding clarification can also be normalized into a standalone question without reusing the prior assistant answer as evidence.

Failed/unresolved turns are excluded from the normal referent chain, prior assistant answer/citation text remains outside resolver context, Korean lecture identifiers followed by postpositions are scoped correctly, and exact-repeat deterministic follow-ups still create immutable session turns while reusing the underlying grounded-Q&A run. Stage 13.4.3 bumps LectureVault to 0.30.0 and keeps SQLite schema v22 unchanged. See `APPLY_STAGE1343.md`, `STAGE1343_AUDIT.md`, `STAGE134_CONTRACT.md`, and `STAGE134_IMPLEMENTATION_PLAN.md`.

## Study-ready GUI observability maintenance (0.30.1)

LectureVault 0.30.1 keeps SQLite schema v22 unchanged and makes Recorder GUI activity observable through the existing logging pipeline. Running `lecturevault gui` from Git Bash now emits structured INFO/ERROR events for GUI startup/shutdown, external-audio import, Stage 3 processing, recording lifecycle, markers, resource preparation/binding, and existing-lecture resource management. The same events are appended to `logs/lecturevault.log`; exception paths retain stack traces in both terminal and file logs.


## Selective lecture purge maintenance (0.30.2)

LectureVault 0.30.2 keeps SQLite schema v22 unchanged and adds an explicit `purge-lectures` maintenance command for cleaning development/test lectures without dropping the whole data store. The command is read-only by default and requires at least one `--keep-lecture-id`. It computes a foreign-key-aware deletion plan, invalidates any immutable Search Corpus containing a purged lecture together with dependent grounded-Q&A/session history, preserves shared course resources/lexicon data, backs up the SQLite database before execution, and moves project-managed files into `data/purge_archive/<timestamp>/` instead of erasing them. Paths outside `data/` (for example an external Obsidian vault) are reported as `external_path_preserved` and are never deleted automatically.

Example dry-run:

```bash
lecturevault purge-lectures \
  --course TSDA \
  --term 2026F \
  --keep-lecture-id TSDA-2026F-20260910-L01
```

After reviewing every `purge_lecture`, row count, contaminated Search Corpus, and file path, repeat the exact command with `--confirm` to execute it. Execution writes a database backup under `data/backups/` and reports the quarantine directory used for moved files.

## Stage 7.3 ambiguity-resolution batching hotfix (0.30.3)

LectureVault 0.30.3 keeps SQLite schema v22 unchanged and hardens Stage 7.3 semantic ambiguity resolution for real lectures with many detected ambiguities. The resolver now partitions one lecture deterministically into bounded batches of at most eight ambiguities, validates every batch against the same closed candidate set, and retries only the batch whose structured response fails strict completeness validation. Successfully validated batches are cached independently, so a later resume reuses prior batches and calls the provider only for batches that did not validate. No ambiguity-resolution rows are persisted until every batch has passed and a final full-set validation confirms that no ambiguity was omitted or duplicated.

Batch progress, cache hits, validation retries, and aggregate provider-call counts are emitted through the normal LectureVault logging pipeline. `ambiguity_resolution.max_ambiguities_per_request` defaults to `8` and `ambiguity_resolution.validation_retries` defaults to `1`. The pipeline audit records the exact semantic provider-call count rather than assuming one call per Stage 7.3 step.
