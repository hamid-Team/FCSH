#!/usr/bin/env bash
# verify.sh -- check that this repository is internally consistent.
#
# Runs without hardware. Anything that cannot be checked here says so and
# exits SKIP rather than passing vacuously: a green result on nothing is worse
# than no result, which is one of the lessons the thesis itself records.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

fail=0
pass() { printf '  \033[32mPASS\033[0m  %s\n' "$1"; }
bad()  { printf '  \033[31mFAIL\033[0m  %s\n' "$1"; fail=1; }
skip() { printf '  \033[33mSKIP\033[0m  %s\n' "$1"; }

echo "== repository layout =="
for f in thesis/thesis_unified.pdf thesis/thesis_unified_tutorial.pdf \
         thesis/thesis_unified_tutorial.tex thesis/repository_guide.pdf \
         thesis/repository_guide.tex README.md \
         thesis/sources/thesis_unified.tex code/mrac_math.cpp data; do
    if [ -e "$f" ]; then pass "$f"; else bad "$f missing"; fi
done

echo
echo "== thesis sources =="
n_ch=$(ls thesis/sources/ch_unified_*.tex 2>/dev/null | wc -l)
if [ "$n_ch" -ge 20 ]; then pass "$n_ch chapter files present"
else bad "only $n_ch chapter files"; fi

echo
echo "== PDF page counts =="
if command -v pdfinfo >/dev/null; then
    pages=$(pdfinfo thesis/thesis_unified.pdf | awk '/^Pages/{print $2}')
    if [ "${pages:-0}" -ge 200 ]; then pass "thesis is $pages pages"
    else bad "thesis is only $pages pages"; fi
else
    skip "pdfinfo not installed"
fi

echo
echo "== parity test (no hardware) =="
if command -v g++ >/dev/null; then
    if out=$(cd code && ./run_mrac_parity.sh 2>&1); then
        if echo "$out" | grep -q "0 failures"; then
            pass "MRAC parity: $(echo "$out" | grep -o '[0-9]* checks, 0 failures')"
        else
            bad "parity output did not report 0 failures"
        fi
    else
        bad "parity test failed to build or run"
        echo "$out" | tail -5 | sed 's/^/        /'
    fi
else
    skip "g++ not installed"
fi

echo
echo "== replay test =="
replay=$(find . -maxdepth 2 -name '*replay*400hz*.txt' 2>/dev/null | head -1)
if [ -n "$replay" ]; then
    if (cd code && ./run_mrac_replay.sh "$ROOT/${replay#./}" >/dev/null 2>&1); then
        pass "replay against $replay"
    else
        bad "replay failed"
    fi
else
    skip "no replay data file; generate one with code/replay_prepare.py"
fi

echo
echo "== actuation guard (the four safety questions) =="
if command -v g++ >/dev/null; then
    if out=$(cd code && ./run_actuation_guard.sh 2>&1); then
        if echo "$out" | grep -q "0 failures"; then
            pass "actuation guard: $(echo "$out" | grep -o '[0-9]* checks, 0 failures')"
        else
            bad "actuation guard did not report 0 failures"
        fi
    else
        bad "actuation guard test failed"
        echo "$out" | tail -5 | sed 's/^/        /'
    fi
else
    skip "g++ not installed"
fi

echo
echo "== hardware suite (no part required) =="
if command -v python3 >/dev/null && [ -d hardware ]; then
    runner="python3 -m pytest"
    [ -x .venv/bin/python ] && runner=".venv/bin/python -m pytest"
    # ROS Jazzy installs a pytest plugin (launch_testing) that fails to load
    # without `lark`, and autoloading it makes pytest exit non-zero before a
    # single test runs -- the gate then reports "hardware suite failed" for an
    # environment fault. Allowlist only what the project actually uses
    # (pytest-cov, for `--cov`) and block autoload of everything else.
    PYTEST_ENV="PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTEST_PLUGINS=pytest_cov"
    if out=$(env $PYTEST_ENV $runner hardware/ -q 2>&1); then
        pass "hardware suite: $(echo "$out" | grep -oE '[0-9]+ passed' | head -1)"
    else
        if echo "$out" | grep -q "No module named pytest"; then
            skip "pytest not installed (make test-setup)"
        else
            bad "hardware suite failed"
            echo "$out" | tail -5 | sed 's/^/        /'
        fi
    fi
else
    skip "no hardware/ directory or no python3"
fi

echo
echo "== python models =="
if command -v python3 >/dev/null; then
    for s in propulsion_sizing.py hover_analysis.py; do
        if python3 "code/$s" >/dev/null 2>&1; then pass "$s runs"
        else bad "$s exited non-zero"; fi
    done
    # motor_mixing.py is MicroPython (imports `machine`) and cannot run on a PC;
    # syntax-check it instead of claiming a pass it did not earn.
    if python3 -c "import ast,sys; ast.parse(open('code/motor_mixing.py').read())" 2>/dev/null; then
        pass "motor_mixing.py parses (MicroPython; runs on a Pico)"
    else
        bad "motor_mixing.py has a syntax error"
    fi
else
    skip "python3 not installed"
fi

# Every closure in OPEN_WORK.md must carry a date and some evidence: a status
# column that can be set to Closed without proof is a check that cannot fail.
if command -v python3 >/dev/null 2>&1; then
    if python3 scripts/check_openwork.py >/tmp/openwork.txt 2>&1; then
        pass "$(tail -1 /tmp/openwork.txt | sed 's/^PASS  //')"
    else
        while IFS= read -r line; do echo "      $line"; done < /tmp/openwork.txt
        fail "OPEN_WORK.md has a closure with no date or no evidence"
    fi
    rm -f /tmp/openwork.txt
else
    skip "python3 not installed"
fi

# The near-surface thrust model: monotone, bounded, and invalid where the
# theory is invalid. A wrong value here is silent in the telemetry.
if command -v python3 >/dev/null 2>&1; then
    if python3 scripts/check_proximity.py >/tmp/prox.txt 2>&1; then
        pass "$(tail -1 /tmp/prox.txt | sed 's/^PASS  //')"
    else
        while IFS= read -r line; do echo "      $line"; done < /tmp/prox.txt
        fail "proximity model check failed"
    fi
    rm -f /tmp/prox.txt
else
    skip "python3 not installed"
fi

# A committed parameter backup must be complete, not a summary. A 26-value
# health report was once saved as "params_before_flash" and could restore nothing.
if command -v python3 >/dev/null 2>&1; then
    if out=$(python3 scripts/check_param_backups.py 2>&1); then
        last=$(printf '%s\n' "$out" | tail -1)
        case "$last" in
            SKIP*) skip "$(printf '%s' "$last" | sed 's/^SKIP  //')" ;;
            *)     pass "$(printf '%s' "$last" | sed 's/^PASS  //')" ;;
        esac
    else
        printf '%s\n' "$out" | sed 's/^/      /'
        fail "parameter backup check failed"
    fi
else
    skip "python3 not installed"
fi

# Every module the tests import must be in the repository: a test that is not
# committed has never run in CI. Also catches tracked .py files left empty by an
# interrupted checkout.
if command -v python3 >/dev/null 2>&1; then
    if python3 scripts/check_tracked_imports.py >/tmp/tracked_imports.txt 2>&1; then
        pass "tests import only tracked modules, and no tracked .py is empty"
    else
        while IFS= read -r line; do echo "      $line"; done < /tmp/tracked_imports.txt
        fail "tests import an untracked module, or a tracked .py is empty"
    fi
    rm -f /tmp/tracked_imports.txt
else
    skip "python3 not installed"
fi

echo
if [ "$fail" -eq 0 ]; then
    echo "All checks passed."
    exit 0
else
    echo "One or more checks failed."
    exit 1
fi
