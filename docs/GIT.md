# Git workflow

How changes reach this repository, how CI checks them, and how to recover when
something goes wrong. Everything here is what this project actually does; for
the rules on _what_ may be committed, see `CONTRIBUTING.md`.

---

## The short version

```bash
cd ~/drone_repos_final
make check                      # must pass before anything else
git add -A
git commit -m "scope: what changed"
git push
```

That is the whole loop. The rest of this file is the detail behind it, and the
recovery steps for the four things that have gone wrong in practice.

---

## 1. Remotes and branches

|             |                                      |
| ----------- | ------------------------------------ |
| Repository  | `https://github.com/hamid-Team/FCSH` |
| Remote name | `origin`                             |
| Branch      | `main` (tracking `origin/main`)      |

Check what you have:

```bash
git remote -v
git branch -vv          # the -vv shows the upstream and ahead/behind
```

### First-time setup on a new machine

```bash
git clone https://github.com/hamid-Team/FCSH.git
cd FCSH
make doctor             # confirm the toolchain is present
```

### If your branch is called `master`, not `main`

GitHub's default is `main`. A `master` branch still pushes, but creates a
second branch rather than updating the first:

```bash
git branch -M main              # rename
git push -u origin main         # -u sets the upstream, once
```

---

## 2. Authentication

**Your GitHub password does not work for `git push`.** You need a token.

### With `gh` (already configured here)

```bash
gh auth login
#  GitHub.com -> HTTPS -> Yes (configure git) -> Login with a web browser
#  copy the one-time code, enter it at https://github.com/login/device
```

Check it took:

```bash
gh auth status
```

### Without `gh`: a personal access token

1. https://github.com/settings/tokens -> _Generate new token (classic)_
2. Tick scope **`repo`**
3. Copy it, then paste it as the _password_ when `git push` asks

### If authentication fails

| Message                                           | Cause                          | Fix                                    |
| ------------------------------------------------- | ------------------------------ | -------------------------------------- |
| `Authentication failed`                           | password used instead of token | use the token as the password          |
| `Support for password authentication was removed` | same                           | same                                   |
| `Permission denied (publickey)`                   | SSH URL, no key                | switch to HTTPS (`git remote set-url`) |
| `could not read Username`                         | no credential helper           | `gh auth login`                        |

### Common cause of a failed token setup: a full disk

`gh auth login` writes to `~/.config/gh`. If `/` is full it fails _after_
reporting "Authentication complete", with:

```
mkdir /home/mohammed/.config/gh: no space left on device
```

Check before logging in:

```bash
df -h /
```

---

## 3. Commits

Conventional, scoped, explaining **why**:

```
scope: what changed

Why it changed, what it now claims, and what was verified.
```

| Scope      | Used for                                       |
| ---------- | ---------------------------------------------- |
| `thesis`   | a rebuild of the PDF                           |
| `appendix` | Appendix A–F content                           |
| `code`     | `code/`                                        |
| `sdr`      | `code/sdr/`                                    |
| `data`     | `data/`                                        |
| `figures`  | `thesis/figures/`                              |
| `scripts`  | `scripts/`                                     |
| `docs`     | `docs/` and the top-level Markdown             |
| `tests`    | `tests/`                                       |
| `ci`       | `.github/workflows/`                           |
| `build`    | `Makefile`, `pyproject.toml`, `toolchain.yaml` |

Write the message in a file, not on the command line, when it contains
backticks or `$`:

```bash
git commit -F /tmp/msg.txt
```

Otherwise the shell executes them: a message containing `` `lo` `` runs the
`lo` command and mangles the text.

---

## 4. Before every push

```bash
make check
```

It must end:

```
thesis_unified.pdf is the current, clean build.
```

If you changed `refs.bib`, clear the biber state first or new citations stay
undefined:

```bash
make clean-bib
make thesis
```

**Commit the rebuilt PDF.** The document is tracked, so a commit that changes
sources without the PDF leaves the repository describing something it no
longer contains.

---

## 5. CI

Every push runs `.github/workflows/build.yml` on GitHub:

1. install TeX Live and the Python test group
2. `make thesis` — the 322-page document
3. `make docs` — the tutorial and repository guide
4. `make deps-check` — the test dependencies are declared once
5. the three gates
6. the full test suite
7. upload the PDF as an artifact

About four minutes.

### Reading the result

```bash
gh run list --repo hamid-Team/FCSH --limit 3
```

`✓` is good. On `X`:

```bash
gh run view <RUN_ID> --repo hamid-Team/FCSH --log-failed
```

### What a red run means

It means the repository does not build on a machine that has none of your local
setup. That is the single most useful check the project has, and it has caught
real defects twice:

| Failure                         | Cause                                            | Fix                            |
| ------------------------------- | ------------------------------------------------ | ------------------------------ |
| `File 'biblatex.sty' not found` | `texlive-bibtex-extra` missing from the workflow | add it                         |
| `No module named 'numpy'`       | the workflow's pip list was a second copy        | `pip install --group test`     |
| `FileNotFoundError: 'ip'`       | a linker probed `ip` with no guard               | guard it, report the link down |

### Before adding a dependency

Dependencies are declared **only** in `pyproject.toml` `[dependency-groups]
test`, and installed with `pip install --group test`. Adding a package anywhere
else is what caused the second failure above. `make deps-check` fails if a list
reappears.

---

## 6. Recovering from the things that go wrong

### "No rule to make target"

You are in a subdirectory. The Makefile is at the repository root:

```bash
cd ~/drone_repos_final
make check
```

### "Updates were rejected" / "fetch first"

The remote has commits you do not. Look before deciding:

```bash
git fetch origin
git log --oneline HEAD..origin/main     # what remote has that you don't
git log --oneline origin/main..HEAD     # what you have that it doesn't
```

If you have nothing it lacks and your tree is clean:

```bash
git pull --rebase origin main
```

If you _know_ your history is the correct one (for example you initialised the
GitHub repo with a README you do not want):

```bash
git push --force-with-lease origin main
```

`--force-with-lease` refuses if someone else pushed in the meantime. Prefer it
over `--force`.

### You committed something you should not have

```bash
git show --stat HEAD              # what the last commit contains
```

Fix it while it is still the last commit:

```bash
git rm --cached path/to/file      # stop tracking, keep on disk
git commit --amend --no-edit
```

If it is already pushed and contains a secret, rotating the secret is the only
real fix; rewriting history does not un-publish it.

### The commit message came out mangled

Backticks and `$` were expanded by the shell. Amend it from a file:

```bash
cat > /tmp/msg.txt <<'EOF'
scope: what changed

Body explaining why.
EOF
git commit --amend -F /tmp/msg.txt
git push --force-with-lease origin main
```

### A build left the PDF newer than the sources

```bash
make thesis && git add thesis/thesis_unified.pdf
git commit -m "thesis: rebuild PDF"
```

The PDF embeds a build timestamp, so two builds of the same sources differ by
a few bytes. `check_build.sh` compares sizes and page counts, not bytes.

---

## 7. Ignored files

These are generated and never committed. If one appears in `git status`, the
`.gitignore` has a gap:

```
*.aux *.log *.out *.toc *.lof *.lot *.fls *.fdb_latexmk *.bbl *.blg
*.bcf *.run.xml *-SAVE-ERROR
__pycache__/  .venv/  .coverage
thesis/sources/thesis_unified.pdf
```

Check whether a file is ignored, and by which rule:

```bash
git check-ignore -v path/to/file
```

`make clean` removes all of them and keeps `.venv`.

---

## 8. The companion repository

The Zephyr bench is a **separate** repository, with its own history:

|            |                                                   |
| ---------- | ------------------------------------------------- |
| Repository | `https://github.com/hamid-Team/zephyr-drone-apps` |
| Local copy | `~/zephyr-drone-apps`                             |

The same loop applies: commit there, push there. It has no CI, because it needs
a `west` workspace and a board to build, which a hosted runner does not have.
