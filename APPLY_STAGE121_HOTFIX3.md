# Apply Stage 12.1 Hotfix 3

No schema or package-version change. This hotfix:

- makes pytest always print explicit passed/skipped/failed/error counts;
- prevents the Stage 12.1 lecture-publication step from creating a plain immutable revision when the same target already has an active, completed graph-linked publication for the same resolution run;
- preserves all historical publication and pipeline rows.
