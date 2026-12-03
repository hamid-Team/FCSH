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

The **first run takes 15-19 minutes**: it builds a 1.5 GB image with TeX
Live in it. Every run after that takes about **4 minutes**, because the image
is cached and only the build steps re-run.

```
== runner image: fcsh-ci:latest (from ubuntu:24.04)
== building fcsh-ci:latest (first run: 1.5 GB of TeX, 15 min here)
...
== using cached fcsh-ci:latest        # second run onwards
```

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

# build the runner image once (about 15 minutes, 1.6 GB)
docker build -t fcsh-ci:latest -f scripts/Dockerfile.ci scripts/

# run one step in it
docker run --rm -v /tmp/ci-export:/repo -w /repo fcsh-ci:latest make thesis
```

The package list lives in `scripts/Dockerfile.ci`, and is copied from
`.github/workflows/build.yml`. If you change one, change the other: they
describe the same environment.

### Interactive shell, to explore a failure

```bash
docker run --rm -it -v /tmp/ci-export:/repo -w /repo fcsh-ci:latest bash
# everything is already installed; poke at it
```

This is where the cached image earns its keep: an interactive shell opens in
about a second instead of waiting seven minutes for TeX.

---

## Running the Zephyr bench

The companion repository has no CI, because it needs a board. It can still be
compiled in a container if you add the Zephyr SDK, but that is a much larger
image (about 3 GB) and outside this repository's scope.

---

## Disk

The runner image `fcsh-ci:latest` is about **1.6 GB** once built, which is the
TeX Live install. It is built once and reused.

Without the cached image every run would re-install those packages from
scratch — that was the original design, and it made a run take 19 minutes
each time instead of 4. The image is the fix.

Remove it when you no longer need it:

```bash
docker rmi fcsh-ci:latest
```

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

The image needs about 1.6 GB of the host's free space, once. This has caused a real failure here:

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
