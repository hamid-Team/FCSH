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
```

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
make figures         # re-render figures/diagrams/*.png from *.puml
make credits         # regenerate sources/ch_plates_credits.tex from credits.json
make test            # compile and smoke-test every Python script
```

## Everything

```bash
make all             # thesis + check + test
```

## What "done" means

A change is done when `make check` exits 0 and prints
`thesis_unified.pdf is the current, clean build.` The gates are described in
`docs/VERIFY.md`; none of them can pass vacuously.
