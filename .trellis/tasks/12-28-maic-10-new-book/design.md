# MAIC-10 Design

## Flow

`New Book manifest (49 HTML) -> source fingerprint -> deterministic parser -> completeness report -> preview revision -> teacher approval -> publish`.

The cache key is `{path, source_sha256, parser_contract, parser_version}`. Each extracted item retains its HTML path and anchor; changed input creates a new revision and never mutates an approved or published revision. The 19 current `did-not-check` files are tagged baseline-preview and cannot auto-publish.

## Failure and rollback

Missing source, duplicate IDs, broken references, order drift, or count differences create a blocker and preserve the last approved revision. Reports must enumerate source counts and omissions/diffs for KP, images, formulas, experiments, examples, practice, and solutions.

## Evidence

Run the MAIC-10 parser/completeness tests and inspect a redacted 49-file manifest, cache hit/miss report, and publish-protection report before handing the approved revision to MAIC-11/12.
