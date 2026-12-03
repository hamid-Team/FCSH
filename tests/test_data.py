"""Tests for the data files: structure, provenance, and the CSV captures.

Nothing checked these before, so a malformed capture or a missing provenance
line would have gone unnoticed until a figure looked wrong. The rule enforced
here is the repository's own: every capture states what it does *not* prove.

Run:  pytest tests/test_data.py -v
"""

import csv
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


# ---------------------------------------------------------------------------
# credits.json -- the photo attribution the licence depends on
# ---------------------------------------------------------------------------

REQUIRED_CREDIT_FIELDS = {"author", "build", "file", "licence", "page", "title"}
ALLOWED_LICENCES = {"CC BY-SA 3.0", "CC BY-SA 2.0", "CC0", "CC BY 4.0"}


def test_credits_json_parses():
    path = ROOT / "thesis" / "figures" / "hardware" / "credits.json"
    assert path.exists(), "credits.json is missing"
    json.loads(path.read_text())


def test_every_credit_has_every_field():
    path = ROOT / "thesis" / "figures" / "hardware" / "credits.json"
    credits = json.loads(path.read_text())
    for key, entry in credits.items():
        missing = REQUIRED_CREDIT_FIELDS - set(entry)
        assert not missing, f"{key} is missing {missing}"


def test_every_credit_names_a_recognised_licence():
    path = ROOT / "thesis" / "figures" / "hardware" / "credits.json"
    credits = json.loads(path.read_text())
    for key, entry in credits.items():
        assert entry["licence"] in ALLOWED_LICENCES, (
            f"{key} has licence {entry['licence']!r}, not a known free licence"
        )


def test_every_credited_file_exists():
    path = ROOT / "thesis" / "figures" / "hardware" / "credits.json"
    credits = json.loads(path.read_text())
    for key, entry in credits.items():
        photo = ROOT / "thesis" / "figures" / "hardware" / entry["file"]
        assert photo.exists(), f"{key} credits {entry['file']} which is not on disk"


def test_credits_stay_honest_about_the_build():
    """Every photo must say it is not this aircraft, in some words."""
    path = ROOT / "thesis" / "figures" / "hardware" / "credits.json"
    credits = json.loads(path.read_text())
    for key, entry in credits.items():
        assert "not this" in entry["build"].lower(), (
            f"{key} does not state that the photo is not this build"
        )


# ---------------------------------------------------------------------------
# SDR captures -- every one must carry provenance
# ---------------------------------------------------------------------------


def test_sdr_directory_has_a_readme():
    assert (DATA / "sdr" / "README.md").exists(), (
        "captures without provenance are not acceptable"
    )


def test_sdr_readme_states_what_the_capture_does_not_prove():
    text = (DATA / "sdr" / "README.md").read_text().lower()
    assert "not prove" in text or "does not show" in text, (
        "the provenance README must say what the capture does not establish"
    )


@pytest.mark.parametrize("capture", sorted((DATA / "sdr").glob("*.csv")))
def test_sdr_capture_is_a_parseable_sweep(capture):
    with open(capture) as fh:
        rows = list(csv.reader(fh))
    assert rows, f"{capture.name} is empty"
    first = rows[0]
    assert len(first) >= 7, f"{capture.name} has too few columns"
    # hackrf_sweep rows: date, time, hz_low, hz_high, bin_width, n, dB...
    low, high, width = float(first[2]), float(first[3]), float(first[4])
    assert high > low
    assert 0 < width < (high - low)
    values = [float(x) for x in first[6:] if x not in ("", "-")]
    assert values, f"{capture.name} has no bin values"
    assert all(-120 < v < 20 for v in values), "dB values outside any plausible range"


# ---------------------------------------------------------------------------
# Plotted series -- one header-free numeric series per file
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("series", sorted(DATA.glob("*.dat")))
def test_dat_series_is_numeric_and_rectangular(series):
    lines = [ln for ln in series.read_text().splitlines()
             if ln.strip() and not ln.lstrip().startswith("#")]
    assert lines, f"{series.name} is empty"
    widths = set()
    for ln in lines:
        cols = ln.split()
        widths.add(len(cols))
        for c in cols:
            float(c)  # raises if not numeric
    assert len(widths) == 1, f"{series.name} has ragged rows: widths {widths}"


@pytest.mark.parametrize("series", sorted(DATA.glob("*.dat")))
def test_dat_series_header_names_its_columns(series):
    """A header line, if present, must name one column per field."""
    text = series.read_text().splitlines()
    header = next((ln for ln in text if ln.lstrip().startswith("#")), None)
    if header is None:
        pytest.skip(f"{series.name} has no header comment")
    names = header.lstrip("# ").split()
    data_row = next(ln for ln in text if ln.strip() and not ln.lstrip().startswith("#"))
    assert len(names) == len(data_row.split()), (
        f"{series.name}: header names {len(names)} columns, data has {len(data_row.split())}"
    )
