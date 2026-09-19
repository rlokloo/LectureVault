# Stage 10 Contract — Independent Verification & Publication Gate

Stage 10 verifies a completed Stage 9 `DRAFT_ONLY` note without silently rewriting lecture content. Stage 8 claims, Stage 9 summary text, translations, and AI enrichments remain immutable inputs; verification is stored as a separate versioned layer.

## Verification dimensions

1. `CLAIM_GROUNDING` — atomic claim vs exact Canonical transcript evidence.
2. `SUMMARY_GROUNDING` — English summary unit vs its exact supporting atomic-claim set.
3. `TRANSLATION_ALIGNMENT` — paired Korean summary vs English summary and the same source claims. Korean-only and mixed-language source claims are valid inputs; Korean verification must preserve the original Korean meaning rather than rely only on back-translation.
4. `RESOURCE_CONSISTENCY` — lecture-derived content vs exact PRIMARY-bound resource versions. PRIMARY material is contextual/consistency evidence, never a substitute for proof of what was spoken.
5. `AI_ENRICHMENT_VERIFICATION` — `Additional Explanation — AI` checked independently from lecture-derived content.

Verdicts are `SUPPORTED`, `PARTIALLY_SUPPORTED`, `CONTRADICTED`, and `INSUFFICIENT_EVIDENCE`.

## Mandatory coverage in v1

A verification run cannot finalize until it contains:

- one `CLAIM_GROUNDING` result for every atomic claim in the pinned Stage 8 claim run;
- one `SUMMARY_GROUNDING` result for every English Stage 9 summary unit;
- one `TRANSLATION_ALIGNMENT` result for every EN/KO summary pair;
- one `AI_ENRICHMENT_VERIFICATION` result for every Stage 9 AI enrichment.

`RESOURCE_CONSISTENCY` is optional when no relevant PRIMARY evidence exists. When a resource-consistency result exists, `PARTIALLY_SUPPORTED` or `CONTRADICTED` is publication-blocking for the affected lecture-derived section. `INSUFFICIENT_EVIDENCE` is informational only because PRIMARY material is not required to cover every spoken claim.

## Evidence rules

- Claim grounding references the exact complete set of Canonical `CLAIM_SUPPORT` evidence rows for the target atomic claim.
- Summary grounding references the exact supporting atomic-claim set already pinned by Stage 9.
- Translation alignment references the exact EN and KO summary units for the target pair.
- Resource consistency must reference an exact PRIMARY `resource_pk/version_pk/block_pk` plus a lecture-derived atomic claim or summary unit.
- AI verification references exactly the target AI enrichment.

No verifier is allowed to invent char offsets, timestamps, resource versions, claim IDs, or note-unit identities.

## Publication gate

Lecture-derived verification is conservative:

- `SUPPORTED` → publication-ready for that target.
- For `CLAIM_GROUNDING`, `SUMMARY_GROUNDING`, and `TRANSLATION_ALIGNMENT`, any verdict other than `SUPPORTED` → affected lecture-derived summary/section is `HOLD`.
- For `RESOURCE_CONSISTENCY`, `PARTIALLY_SUPPORTED` or `CONTRADICTED` → affected section is `HOLD`; `INSUFFICIENT_EVIDENCE` remains informational.
- A failing AI enrichment becomes `OMIT`; it does not by itself block the grounded lecture summary.

Section gates are aggregated into a note gate:

- `READY` — no held lecture-derived sections;
- `READY_WITH_HELD_SECTIONS` — some sections are held, while safe sections remain eligible downstream;
- `HOLD` — every concept section is held.

Stage 11 must not silently publish held sections or omitted AI enrichments.

## Independence

Stage 10 independence means a separate verifier context/prompt/cache/artifact/run identity. Stage 10.1 implements the deterministic foundation. Stage 10.2 adds concept-scoped semantic verification. The verifier receives Stage 9 candidate text and its pinned evidence, but never the Stage 9 generation prompt or reasoning. Using the same model family does not make Stage 9 reasoning available to Stage 10.

## Stage 10.2 concept-scoped verifier

- one independent verifier call per concept in v1;
- every atomic claim is rechecked against its exact Canonical evidence;
- every English summary unit is rechecked against the exact Stage 9 supporting-claim set;
- every Korean summary is aligned against the paired English unit and the original supporting claims, including Korean/mixed source claims directly;
- exact PRIMARY-bound versions are searched deterministically and at most six relevant blocks are supplied per concept by default;
- PRIMARY block aliases returned by the model are deterministically mapped back to exact `resource_pk/version_pk/block_pk` identifiers;
- academic AI enrichments receive `INDEPENDENT_MODEL_CHECK` verdicts and are never treated as lecture-derived content;
- provider calls finish and all responses pass deterministic validation before any verification-result rows are persisted;
- identical completed runs reuse immutable verification artifacts with zero provider calls.

## External knowledge

Stage 10 v1 does not require web retrieval. Canonical transcript, pinned atomic claims, Stage 9 draft, exact PRIMARY resources, and an independent model check are the allowed verification bases. Authoritative external retrieval can be added later without changing the core provenance contract.


## Stage 10.2.1 semantic-policy hardening

Stage 10.2.1 preserves the Stage 10.1 five-dimension/four-verdict storage contract but narrows how semantic verification reaches those verdicts.

### PRIMARY-resource relation contract

The model no longer returns a free-form resource verdict. It returns exactly one relation type, and LectureVault deterministically maps it:

- `DIRECT_AGREEMENT` -> `SUPPORTED`
- `SILENT_OR_INCOMPLETE` -> `INSUFFICIENT_EVIDENCE`
- `MATERIAL_QUALIFICATION_MISMATCH` -> `PARTIALLY_SUPPORTED`
- `DIRECT_CONFLICT` -> `CONTRADICTED`

`SILENT_OR_INCOMPLETE` covers absent detail, subset/general-context coverage, or failure to establish a lecture-specific proposition without disagreement. It is informational and non-blocking. `MATERIAL_QUALIFICATION_MISMATCH` is reserved for cases where both lecture and PRIMARY material address the same proposition but materially differ in scope, frequency, condition, exception, modality, or another meaning-changing qualification.

### Summary entailment contract

A faithful paraphrase or conservative direct semantic/mathematical entailment may be `SUPPORTED` when it adds no new actor, object, condition, quantity, modality, technical identity, causality, or scope. The verifier must not downgrade content solely because an implication is expressed explicitly. Unsupported specificity remains blocking.

### Exact-excerpt attribution contract

`CLAIM_GROUNDING` remains closed to the exact Canonical evidence excerpts attached to the claim. Speaker role, course metadata, neighboring context, PRIMARY resources, or world knowledge cannot fill a missing attribution/context detail.

## Stage 10.2.2 — Context-Aware Grounding & Scope-Safe Resource Verification

Stage 10.2.2 keeps SQLite schema v12 and the Stage 10.1 persistence contract unchanged. It changes only semantic-verifier inputs/policy/cache identity.

Claim grounding now receives three explicitly separated channels:

- `canonical_evidence`: immutable exact Stage 8 CLAIM_SUPPORT excerpt(s); these remain the provenance spans persisted in Stage 10.
- `verification_context`: bounded text before/after each exact excerpt, never crossing its Canonical segment. It may be used only for local coreference resolution (`it`, `this`, `that model`, etc.), never as a replacement evidence span or as a source of unrelated claims.
- `lecture_metadata_evidence`: explicit speaker role/label already pinned on the atomic claim at extraction time. It may support speaker attribution such as TA/professor, but must not be represented as words spoken in the transcript.

The default context radius is 320 characters on each side and is included in semantic cache/input identity.

PRIMARY-resource consistency adds a fifth structured relation:

- `SCOPE_OR_TAXONOMY_DIFFERENCE` → `INSUFFICIENT_EVIDENCE` (INFO, non-blocking)

This relation is used when both lecture and resource statements can reasonably coexist because their taxonomy, decomposition convention, granularity, or scope differs. `DIRECT_CONFLICT` is reserved for incompatible propositions under the same target, scope, and conditions. A broader taxonomy does not contradict a narrower instructional decomposition unless exclusivity under the same scope is actually asserted.

## Stage 10.3 — Verification Resolution & Targeted Re-verification

Stage 10.3 does not weaken Stage 10.2.2 verdict semantics. It records explicit decisions for blocking findings and creates a new immutable resolved note candidate rather than updating Stage 8/9 source rows.

Resolution actions are:

- `REWRITE_SUMMARY_TO_EVIDENCE` — narrow bilingual summary wording to its grounded evidence.
- `ADD_SUPPORTING_CLAIM` — add an already grounded claim from the same concept to the EN/KO support set.
- `REVISE_CLAIM_TO_EVIDENCE` — store an immutable effective-claim wording override for verification; the original Stage 8 claim remains unchanged.
- `OMIT_AI_ENRICHMENT` — omit only the AI addition; lecture-derived content is unaffected.
- `ACCEPT_RESOURCE_CONFLICT` — explicit human decision to retain lecture wording while preserving the PRIMARY-resource conflict as a warning.
- `KEEP_HOLD` — leave the finding unresolved for downstream publication.

Every blocker receives a durable resolution proposal. AI-only omission may be auto-applied. Claim revision and resource-conflict decisions require explicit human action. Summary/support changes require an explicit override before they can be applied.

Applied content/mapping changes are materialized into a new Stage 9-compatible note revision with the same pinned Canonical/claim/grouping provenance. Targeted re-verification then:

1. reuses source verification results for unchanged concepts without provider calls;
2. independently re-verifies only changed concepts using the Stage 10.2.2 context-aware verifier;
3. materializes a complete new verification run over the resolved note revision;
4. computes the final resolution state without erasing accepted-conflict provenance.

Stage 10.3 final states are `READY`, `READY_WITH_WARNINGS`, `READY_WITH_HELD_SECTIONS`, and `HOLD`. `READY_WITH_WARNINGS` is allowed only when accepted resource conflicts remain but no non-accepted publication blocker remains. Accepting one resource conflict never clears other blockers in the same section.
