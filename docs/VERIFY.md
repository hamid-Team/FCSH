# Verification gates

`make check` runs three gates and a build-freshness test. Each one fails
loudly rather than passing on nothing.

| Gate       | Script                            | Proves                                                                                                     | Cannot pass when                                      |
| ---------- | --------------------------------- | ---------------------------------------------------------------------------------------------------------- | ----------------------------------------------------- |
| Build      | `scripts/check_build.sh`          | 0 errors, 0 overfull boxes, 0 missing characters, 0 real undefined references, PDF newer than every source | Any of those is non-zero                              |
| Errata     | `scripts/errata_index.py --check` | 26 retraction boxes, numbered c1–c26 with no gaps                                                          | A box is missing or misnumbered                       |
| Repository | `scripts/verify.sh`               | Parity test (22 checks), Python models import and run                                                      | A check fails; prints **SKIP** if its input is absent |
| Actuation guard | `code/run_actuation_guard.sh` | 33 checks: fail-safe on link loss, policy bounds, zero output when disarmed, bounded increment, authority ramp | any check fails |
| Dependencies | `make deps-check` | the test group is declared only in `pyproject.toml` | a package list reappears in the workflow or a script |
| Import safety | `tests/test_imports.py` | every module imports without hardware, without `sys.exit()`, without blocking | any module fails |
| Unit tests | `tests/` via `make test`          | 216 tests over every module plus the data files; coverage gate at 55 %                                       | Any test fails, or coverage drops below the threshold |

## The one warning that is not a failure

`check_build.sh` reports **21 silent font-shape substitutions** (`T1/lmtt/b/sc`
and friends) separately from real undefined references. These are lmodern
falling back on a shape it does not have; they do not put a `?` in the PDF and
are not errors. The script distinguishes them so that a genuine undefined
reference cannot hide among them.

## What each gate does not prove

- **Build** does not prove the prose is correct — only that it typesets and
  that every `\ref` resolves.
- **Errata** does not prove the corrections are right — only that the index is
  contiguous.
- **Repository** does not prove the models are physically correct — only that
  they run and that the parity test agrees with the firmware.

Correctness of the argument is a reading task. These gates make the mechanical
errors impossible to ship unnoticed.

## Reproducing the checks by hand

```bash
cd thesis/sources && latexmk -lualatex thesis_unified.tex
cd ../.. && bash scripts/check_build.sh
python3 scripts/errata_index.py --check
bash scripts/verify.sh
```

Every one of them prints a line starting `OK`, `FAIL`, `PASS`, or `SKIP`.
A `SKIP` is an honest "could not check", never a pass.
