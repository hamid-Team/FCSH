# Building this repository

Two independent builds: the document, and the artefacts it quotes. Neither
depends on the other, and both must pass before a change is committed.

## Prerequisites

Exact versions in `toolchain.yaml`. In short:

```bash
# LaTeX (required)
sudo apt install texlive-luatex texlive-latex-extra texlive-science \
                 texlive-pictures latexmk biber

# Python (required, stdlib only for the core scripts)
sudo apt install python3

# Optional, for the parts that need them
sudo apt install plantuml            # redraw figures/diagrams/*.png
sudo apt install hackrf rtl-sdr gnuradio   # code/sdr
```

Check what you have:

```bash
make doctor
```

## The document

```bash
make thesis          # -> thesis/thesis_unified.pdf
# or, when the companions need rebuilding too:
make all-docs        # companions first, thesis last
```

Order matters. `make docs` regenerates `ch_plates_credits.tex`, which leaves
the thesis PDF stale; building the thesis last avoids a spurious "needs a
rebuild" from `check_build.sh`. `make all-docs` does it in the right order.

That runs, in `thesis/sources/`:

```bash
latexmk -lualatex thesis_unified.tex
```

**LuaLaTeX is required.** pdfLaTeX runs out of main memory on the full source
appendix, so there is no fallback engine.

### If you edited `refs.bib`

Clear the biber state first, or new citations silently stay undefined:

```bash
make clean-bib
make thesis
```

### A note on pass counts

After a full clean, latexmk may report `'lualatex' needed too many passes`.
That is not an error: it is the bibliography and cross-references settling.
Run `make thesis` again and it converges.

## The artefacts

```bash
make check           # run every verification gate
make test            # unit suite (pytest + hypothesis) and smoke tests
make coverage        # unit suite with a coverage report
make figures         # re-render thesis/figures/diagrams/*.png from *.puml
make credits         # regenerate sources/ch_plates_credits.tex from credits.json
```

### The test suite

The unit tests need three packages that the LaTeX build does not:

```bash
make test-setup      # creates .venv/ and installs the test group
make test            # uses .venv/ automatically when it exists
```

The dependency list lives in exactly one place, `pyproject.toml`
`[dependency-groups] test` (PEP 735). Both `make test-setup` and the CI
workflow install it with `pip install --group test`, so there is no second
list to fall out of step. `make deps-check` fails if one reappears.

`pip` must be 25.1 or newer to read dependency groups.

Without `.venv/`, `make test` falls back to the system `python3` and the
pytest run is reported as a failure if pytest is missing. That is deliberate:
a suite that did not run must not look green.

## Everything

```bash
make all             # thesis + check + test
```

## What "done" means

A change is done when `make check` exits 0 and prints
`thesis_unified.pdf is the current, clean build.` The gates are described in
`docs/VERIFY.md`; none of them can pass vacuously.
