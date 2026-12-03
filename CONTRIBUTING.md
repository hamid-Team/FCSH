# Contributing

This is a research record, so the rules are stricter than a typical code
repository: **a change must not make a claim that the evidence no longer
supports.**

## The one rule

If you change a number, a figure, or a mechanism, run `make check` and commit
only when it prints `thesis_unified.pdf is the current, clean build.`

## What kinds of change are welcome

| Change                                     | Expected                                            |
| ------------------------------------------ | --------------------------------------------------- |
| Fixing a typographical or factual error    | A `corrected` box, not a silent edit — see below    |
| Adding a source that closes a stated gap   | Update `NOTES/LITERATURE_MAP.md` in the same commit |
| Reproducing a claim with a new measurement | Add the data and its provenance beside it           |
| Fixing a script that lies                  | Highest priority; include the failing case          |

## Retracting a statement

The repository keeps every retracted statement in place. To correct one:

1. Wrap the original in a `corrected` box in the chapter where it appears.
2. Give it the next number in sequence (c24, c25, …).
3. Add it to the errata table in Appendix E.
4. Run `python3 scripts/errata_index.py --check` — it fails on any gap.

Do not delete the original. The record of having been wrong is part of the
result.

## Adding an SDR capture

Captures go in `data/sdr/` with a README row that states:

- what was transmitted (or that nothing was);
- what the noise floor was;
- which feature is the signal you care about, and how you know;
- what the capture does **not** prove.

A capture without a "what it does not prove" line will be rejected.

## Commits

Conventional, scoped, and explaining _why_:

```
scope: what changed

Why it changed, what it now claims, and what was verified.
```

Scopes: `thesis`, `appendix`, `code`, `sdr`, `data`, `figures`, `scripts`,
`docs`, `notes`.
