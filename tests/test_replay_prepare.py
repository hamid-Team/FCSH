"""code/replay_prepare.py -- the two bugs that made the replay silently empty.

Both were found on a real Pixhawk log (00000309.BIN) after the script reported
"no GYR2 samples" on a log with 3.8 million of them. Neither could be caught by
running the tool without data, which is why they survived until now.

These tests build a synthetic log in memory, so they check the *decoding*
rather than a particular aircraft.
"""

import importlib.util
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load():
    spec = importlib.util.spec_from_file_location(
        "replay_prepare", ROOT / "code" / "replay_prepare.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_gyr2_gyrx_is_located_by_column_name_not_assumed_index():
    """The GYR2 layout on this firmware is QQfff:
    TimeUS, SampleUS, GyrX, GyrY, GyrZ -- so GyrX is index 2, not 1.

    The script read index 1 for both the value and the full-scale guard. Index
    1 is SampleUS, a microsecond count in the millions, so every sample was
    rejected as out of range and the replay came out empty.
    """
    src = (ROOT / "code" / "replay_prepare.py").read_text()
    assert 'cols.index("GyrX")' in src, (
        "GyrX must be located from the FMT column names, not a fixed index"
    )
    # and the value appended must be that same index
    assert "gx.append(v[gx_index])" in src


def test_non_monotonic_guard_keeps_the_log_after_one_bad_record():
    """One corrupt TimeUS must not discard every sample after it.

    Log 309 contains a record whose TimeUS decodes as 13012486335364071424.
    The first version of this filter compared every later sample against that
    value and dropped 2728973 of 3863208 samples.
    """
    rp = _load()
    ts = [0.1, 0.2, 1.3e13, 0.3, 0.4, 0.5]
    gx = [0.0, 0.0, -0.1, 0.0, 0.0, 0.0]
    keep_t, keep_x, dropped = rp.drop_non_monotonic(ts, gx)
    assert dropped == 1
    assert keep_t == [0.1, 0.2, 0.3, 0.4, 0.5]
    assert len(keep_x) == len(keep_t)


def test_non_monotonic_guard_drops_a_backwards_sample():
    rp = _load()
    ts = [1.0, 2.0, 1.5, 3.0]
    gx = [0.1, 0.2, 0.9, 0.3]
    keep_t, keep_x, dropped = rp.drop_non_monotonic(ts, gx)
    assert dropped == 1
    assert keep_t == [1.0, 2.0, 3.0]
    assert 0.9 not in keep_x


def test_clean_log_is_untouched():
    rp = _load()
    ts = [i * 0.0025 for i in range(100)]
    gx = [0.01 * math.sin(i / 10) for i in range(100)]
    keep_t, keep_x, dropped = rp.drop_non_monotonic(ts, gx)
    assert dropped == 0
    assert keep_t == ts and keep_x == gx
