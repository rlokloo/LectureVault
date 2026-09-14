# Stage 6.1.1 v3 audit note

Scope is intentionally narrow. This patch does not replace the tokenizer and
does not change the database schema.

## Regression targets

1. `Example-Trigonometric Models` normalizes to `Trigonometric Models`.
2. Same-evidence true ties can prefer a complete technical head such as
   `No Trend Model` over `No Trend`.
3. Exact transcript/query context still overrides that semantic tie-break.
4. Generic assignment/lab wording such as `Python function` is not globally
   blacklisted: it remains eligible/auditable, but without exact/PRIMARY
   evidence it loses the filename-week boost and receives a ranking penalty.
5. Exact context can still promote the generic instructional phrase.

## Existing v2 behavior retained

- uppercase ordinary-word/acronym false-positive hardening
- malformed phrase rejection
- evidence-aware subphrase deduplication
- DES/TES sparse-PDF long-form recovery
- canonical-first keyword budget
- PRIMARY > context > week > score routing hierarchy

## Automated result in assistant environment

`138 passed, 1 skipped, 0 failed`

Skipped: PySide6 GUI test; PySide6 is absent from the assistant environment.
