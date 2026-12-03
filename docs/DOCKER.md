# Docker

How this repository's CI is reproduced on this machine.

**Why bother.** CI runs on a machine with none of your local packages. Every CI
failure in this project was found by reproducing the workflow in a container
rather than guessing from the red badge:

| Failure                                 | Would a local `make check` have caught it? |
| --------------------------------------- | ------------------------------------------ |
| `File 'biblatex.sty' not found`         | no — the host has it, from another package |
| `No module named 'numpy'`               | no — the host venv had it                  |
| `FileNotFoundError: 'no such file: ip'` | no — the host has `iproute2`               |

A green local run says the repository is consistent with _this machine_. A
green container run says it is consistent with the _runner_.

---

## The one command

```bash
./scripts/ci-in-docker.sh
```

That exports the tree, starts `ubuntu:24.04`, installs the same packages the
workflow installs, and runs the ten CI steps:

```
  OK    Build the thesis
  OK    Build companion documents
  OK    Dependencies declared once
  OK    Gate 1 -- build
  OK    Gate 2 -- errata
  OK    Gate 3 -- repository
  OK    Install test dependencies
  OK    Unit tests with coverage
  OK    Compile and smoke-test
  OK    PDF artifact present
== all 10 steps passed
```

Takes about four minutes the first time, under two afterwards (the image and
apt cache are reused).

| Flag         | Effect                                                 |
| ------------ | ------------------------------------------------------ |
| `--worktree` | export the working tree, including uncommitted changes |
| `--keep`     | leave the export on disk for inspection                |
| `--help`     | usage                                                  |

---

## Why `git archive` and not a copy

The script exports with `git archive HEAD`, not `cp -a`. This matters:

> A copy of the working directory carries the built PDF, `.aux` files and
> `.venv`. Any of those can make a build succeed that would fail in a real
> clone — which is exactly what happens on the runner.

`--worktree` uses `tar` with the same exclusions when you need to test
uncommitted work.

---

## The underlying recipe

The script wraps this, but the raw form is useful when you want to run one
step:

```bash
# export the committed tree
mkdir -p /tmp/ci-export && git -C ~/drone_repos_final archive HEAD | tar -x -C /tmp/ci-export

# run one step in the runner's environment
docker run --rm -v /tmp/ci-export:/repo -w /repo ubuntu:24.04 bash -c '
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
    texlive-luatex texlive-latex-extra texlive-science texlive-pictures \
    texlive-fonts-recommended texlive-bibtex-extra latexmk biber poppler-utils \
    make python3-venv g++ >/dev/null
  make thesis
'
```

The package list is copied from `.github/workflows/build.yml`. If you change
one, change the other — they are the same environment.

### Interactive shell, to explore a failure

```bash
docker run --rm -it -v /tmp/ci-export:/repo -w /repo ubuntu:24.04 bash
# then install what you need and poke at it
```

---

## Running the Zephyr bench

The companion repository has no CI, because it needs a board. It can still be
compiled in a container if you add the Zephyr SDK, but that is a much larger
image (about 3 GB) and outside this repository's scope.

---

## Disk

The `ubuntu:24.04` image is 119 MB. Each run installs about 1.5 GB of packages
**inside the container**, which is discarded with `--rm` — the host does not
grow.

What _can_ accumulate is the export in `/tmp`. The script removes it on exit,
including the files the root container wrote:

```
.venv  .hypothesis  __pycache__  .pytest_cache  .coverage  *.aux  *.log  *.toc
```

`.hypothesis` is the one that catches people: pytest-hypothesis writes its
example database as root, and a cleanup that only removes `.venv` leaves it
behind. If an export leaks anyway, remove it with `sudo`:

```bash
sudo rm -rf /tmp/ci-export-*
```

### When the host disk is full

`apt-get install` inside the container needs roughly 1.5 GB of the host's
free space. This has caused a real failure here:

```
mkdir /home/mohammed/.config/gh: no space left on device
```

Check before a long run:

```bash
df -h /
docker system prune -a --volumes    # reclaim images you no longer need
```

---

## When it is worth running

| Situation                              | Run it?                                   |
| -------------------------------------- | ----------------------------------------- |
| You changed the workflow file          | **yes** — nothing else tests it           |
| You added a Python dependency          | **yes** — the runner's list is what fails |
| A CI run is red and you cannot see why | **yes** — reproduce, do not guess         |
| You changed only thesis prose          | no — `make check` is enough               |
| You changed a figure                   | no                                        |

---

## What it does not prove

The container is not GitHub's runner. It is `ubuntu:24.04` with the same
packages; the runner may have a different TeX Live point release, a different
CPU, and no GPU. A green container run makes a red CI run unlikely, not
impossible. When they disagree, the CI run is the truth — read its log:

```bash
gh run view <RUN_ID> --repo hamid-Team/FCSH --log-failed
```
