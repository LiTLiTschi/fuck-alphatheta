# BPM v3 Training Speed & Coverage Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the per-frame Stage 3 Crucible in `bpm_tool_v3.py` with a silent-burst training loop that pauses between bursts to show BPM range + digit coverage reports, drastically reducing training wall-clock time.

**Architecture:** Stage 3 becomes an alternation between silent sweep bursts (tight capture→hash→OCR→store loop, zero UI) and between-burst coverage reports (BPM histogram + digit grid with ANSI colors). Frame deduplication via `hash(f_bin.tobytes())` skips OCR entirely when the fader isn't moving. User-defined BPM range drives both the histogram buckets and the per-position expected-digit sets used as completion gates.

**Tech Stack:** Python 3, numpy, cv2, mss, pytesseract, win32api, pytest (tests).

**Reference spec:** `scripts/docs/specs/2026-04-12-bpm-v3-training-speed-design.md`

**Target file:** `scripts/bpm_tool_v3.py`

**Test file:** `scripts/test_bpm_tool_v3.py` (new, runnable via `python -m pytest scripts/test_bpm_tool_v3.py -v`)

---

## File Structure

**Files to modify:**
- `scripts/bpm_tool_v3.py` — add module-level helpers, replace `_stage3_crucible` method with three new methods, update `BPMWizard.__init__` and `BPMWizard.run()` wiring.

**Files to create:**
- `scripts/test_bpm_tool_v3.py` — unit tests for pure helper functions (no screen capture needed).

**Files untouched:**
- `scripts/docs/specs/2026-04-12-bpm-v3-training-speed-design.md` (reference only).
- `scripts/docs/specs/2026-04-12-bpm-v3-magic-pixels-design.md` (original design).

---

## Task 1: Create test file scaffolding

**Files:**
- Create: `scripts/test_bpm_tool_v3.py`

- [ ] **Step 1: Create empty test file with imports and a smoke test**

```python
"""Unit tests for pure helpers in bpm_tool_v3."""
import numpy as np
import pytest

import bpm_tool_v3 as b


def test_module_imports():
    assert b is not None
```

- [ ] **Step 2: Run the test**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py -v`
Expected: 1 test passes.

- [ ] **Step 3: Commit**

```bash
git add scripts/test_bpm_tool_v3.py
git commit -m "test: add bpm_tool_v3 test scaffolding"
```

---

## Task 2: `parse_ocr_bpm` module-level helper

Promote the dot-aware OCR parser currently inlined in `_stage3_crucible` to a reusable, tested module-level function.

**Files:**
- Modify: `scripts/bpm_tool_v3.py` (add function after `ocr_frame`, around line 180)
- Modify: `scripts/test_bpm_tool_v3.py` (add tests)

- [ ] **Step 1: Write failing tests**

Append to `scripts/test_bpm_tool_v3.py`:

```python
class TestParseOcrBpm:
    def test_standard_three_digit(self):
        assert b.parse_ocr_bpm("128.45") == "12845"

    def test_two_digit_bpm_with_dot(self):
        assert b.parse_ocr_bpm("99.50") == " 9950"

    def test_single_decimal_digit(self):
        # "128.0" → int "128", dec "0" padded to "00"
        assert b.parse_ocr_bpm("128.0") == "12800"

    def test_no_dot_returns_none(self):
        # Without a dot we cannot tell integer from decimal digits, so we reject.
        assert b.parse_ocr_bpm("12045") is None

    def test_no_dot_short_returns_none(self):
        assert b.parse_ocr_bpm("120") is None

    def test_empty_returns_none(self):
        assert b.parse_ocr_bpm("") is None

    def test_garbage_returns_none(self):
        assert b.parse_ocr_bpm("abc.de") is None

    def test_whitespace_around(self):
        assert b.parse_ocr_bpm("  128.45  ") == "12845"

    def test_multiple_dots_returns_none(self):
        assert b.parse_ocr_bpm("12.3.4") is None
```

- [ ] **Step 2: Run tests — expect failures**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestParseOcrBpm -v`
Expected: all tests fail with `AttributeError: module 'bpm_tool_v3' has no attribute 'parse_ocr_bpm'`.

- [ ] **Step 3: Add `parse_ocr_bpm` to `bpm_tool_v3.py`**

Insert after the existing `ocr_frame` function (around line 180, before `cls`):

```python
def parse_ocr_bpm(ocr_raw):
    """
    Parse a Tesseract OCR string into a 5-character digit label.

    Returns a 5-char string where positions 0-2 are hundreds/tens/ones and
    positions 3-4 are the two decimal digits. Missing integer hundreds digits
    are padded with spaces. Returns None on parse failure.

    Strict: requires an explicit decimal point. Digit-only strings are
    rejected because we cannot tell which characters are integer vs decimal.
    """
    if ocr_raw is None:
        return None
    s = ocr_raw.strip()
    if not s or "." not in s:
        return None

    parts = s.split(".")
    if len(parts) != 2:
        return None
    int_part, dec_part = parts[0].strip(), parts[1].strip()
    if not all(c in "0123456789" for c in int_part):
        return None
    if not all(c in "0123456789" for c in dec_part):
        return None
    if not int_part:
        return None

    int_part = int_part.rjust(3)[-3:]
    dec_part = (dec_part + "00")[:2]
    return int_part + dec_part
```

- [ ] **Step 4: Run tests — expect pass**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestParseOcrBpm -v`
Expected: all 9 tests pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/bpm_tool_v3.py scripts/test_bpm_tool_v3.py
git commit -m "feat: add parse_ocr_bpm helper for OCR string parsing"
```

---

## Task 3: `frame_hash` module-level helper

**Files:**
- Modify: `scripts/bpm_tool_v3.py` (add after `binarize`)
- Modify: `scripts/test_bpm_tool_v3.py` (add tests)

- [ ] **Step 1: Write failing tests**

Append to `scripts/test_bpm_tool_v3.py`:

```python
class TestFrameHash:
    def test_identical_frames_same_hash(self):
        f1 = np.zeros((10, 10), dtype=np.uint8)
        f2 = np.zeros((10, 10), dtype=np.uint8)
        assert b.frame_hash(f1) == b.frame_hash(f2)

    def test_different_frames_different_hash(self):
        f1 = np.zeros((10, 10), dtype=np.uint8)
        f2 = np.zeros((10, 10), dtype=np.uint8)
        f2[5, 5] = 255
        assert b.frame_hash(f1) != b.frame_hash(f2)

    def test_returns_int(self):
        f = np.zeros((10, 10), dtype=np.uint8)
        assert isinstance(b.frame_hash(f), int)
```

- [ ] **Step 2: Run tests — expect failures**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestFrameHash -v`
Expected: `AttributeError: module 'bpm_tool_v3' has no attribute 'frame_hash'`.

- [ ] **Step 3: Add `frame_hash` to `bpm_tool_v3.py`**

Insert after `binarize` (around line 42):

```python
def frame_hash(f_bin):
    """Cheap content hash over a binary frame. Identical pixels → identical hash."""
    return hash(f_bin.tobytes())
```

- [ ] **Step 4: Run tests — expect pass**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestFrameHash -v`
Expected: 3 tests pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/bpm_tool_v3.py scripts/test_bpm_tool_v3.py
git commit -m "feat: add frame_hash helper for frame deduplication"
```

---

## Task 4: `bucket_of` module-level helper

**Files:**
- Modify: `scripts/bpm_tool_v3.py` (add near other helpers, after `parse_ocr_bpm`)
- Modify: `scripts/test_bpm_tool_v3.py` (add tests)

- [ ] **Step 1: Write failing tests**

Append to `scripts/test_bpm_tool_v3.py`:

```python
class TestBucketOf:
    def test_first_bucket(self):
        assert b.bucket_of(60.0, min_bpm=60, bucket_size=10) == 0

    def test_second_bucket(self):
        assert b.bucket_of(70.0, min_bpm=60, bucket_size=10) == 1

    def test_within_bucket(self):
        assert b.bucket_of(65.5, min_bpm=60, bucket_size=10) == 0

    def test_boundary_maps_up(self):
        # 70.0 is the start of bucket 1, not end of 0
        assert b.bucket_of(70.0, min_bpm=60, bucket_size=10) == 1

    def test_below_min_clamps_to_zero(self):
        assert b.bucket_of(55.0, min_bpm=60, bucket_size=10) == 0

    def test_odd_bucket_size(self):
        assert b.bucket_of(67.0, min_bpm=60, bucket_size=5) == 1
        assert b.bucket_of(65.0, min_bpm=60, bucket_size=5) == 1
        assert b.bucket_of(64.99, min_bpm=60, bucket_size=5) == 0
```

- [ ] **Step 2: Run tests — expect failures**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestBucketOf -v`
Expected: `AttributeError: ... 'bucket_of'`.

- [ ] **Step 3: Add `bucket_of` to `bpm_tool_v3.py`**

Insert after `parse_ocr_bpm`:

```python
def bucket_of(bpm, min_bpm, bucket_size):
    """Return the bucket index for a BPM value. Clamps at 0 on the low side."""
    idx = int((bpm - min_bpm) // bucket_size)
    return max(0, idx)
```

- [ ] **Step 4: Run tests — expect pass**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestBucketOf -v`
Expected: 6 tests pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/bpm_tool_v3.py scripts/test_bpm_tool_v3.py
git commit -m "feat: add bucket_of helper for BPM histogram bucketing"
```

---

## Task 5: `expected_digits_for_range` module-level helper

Computes, for a given BPM range, the set of characters that can physically appear at each of the 5 digit positions. Position 0 is hundreds, 1 tens, 2 ones, 3 tenths, 4 hundredths.

**Files:**
- Modify: `scripts/bpm_tool_v3.py` (add after `bucket_of`)
- Modify: `scripts/test_bpm_tool_v3.py` (add tests)

- [ ] **Step 1: Write failing tests**

Append to `scripts/test_bpm_tool_v3.py`:

```python
class TestExpectedDigitsForRange:
    def test_wide_range(self):
        # 60.00 to 200.00: hundreds is " ", "1", "2"; others are 0-9
        exp = b.expected_digits_for_range(60.0, 200.0)
        assert exp[0] == {" ", "1", "2"}
        assert exp[1] == set("0123456789")
        assert exp[2] == set("0123456789")
        assert exp[3] == set("0123456789")
        assert exp[4] == set("0123456789")

    def test_narrow_same_hundreds(self):
        # 120.00 to 150.00: hundreds always "1"; tens is {2,3,4,5}; others 0-9
        exp = b.expected_digits_for_range(120.0, 150.0)
        assert exp[0] == {"1"}
        assert exp[1] == {"2", "3", "4", "5"}
        assert exp[2] == set("0123456789")
        assert exp[3] == set("0123456789")
        assert exp[4] == set("0123456789")

    def test_sub_hundred_only(self):
        # 60.00 to 99.99: hundreds always " "; tens {6,7,8,9}; ones 0-9
        exp = b.expected_digits_for_range(60.0, 99.99)
        assert exp[0] == {" "}
        assert exp[1] == {"6", "7", "8", "9"}
        assert exp[2] == set("0123456789")

    def test_single_integer_value_still_covers_decimals(self):
        # 120.00 to 120.99: only "1", "2", "0" above decimal; 0-9 below
        exp = b.expected_digits_for_range(120.0, 120.99)
        assert exp[0] == {"1"}
        assert exp[1] == {"2"}
        assert exp[2] == {"0"}
        assert exp[3] == set("0123456789")
        assert exp[4] == set("0123456789")
```

- [ ] **Step 2: Run tests — expect failures**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestExpectedDigitsForRange -v`
Expected: `AttributeError: ... 'expected_digits_for_range'`.

- [ ] **Step 3: Add `expected_digits_for_range` to `bpm_tool_v3.py`**

Insert after `bucket_of`:

```python
def expected_digits_for_range(min_bpm, max_bpm):
    """
    Compute the set of characters reachable at each of the 5 digit positions
    over the inclusive BPM range [min_bpm, max_bpm].

    Positions: 0=hundreds, 1=tens, 2=ones, 3=tenths, 4=hundredths.
    Integer values under 100 render the hundreds position as " " (space).

    Iterates 0.01 BPM steps over the range — acceptable since the range is
    at most a few hundred BPM (tens of thousands of iterations, one-time work).
    """
    expected = {i: set() for i in range(5)}
    # iterate in hundredths to cover every possible rendered value
    start = int(round(min_bpm * 100))
    stop = int(round(max_bpm * 100))
    for cents in range(start, stop + 1):
        bpm_int = cents // 100
        hundredths = cents % 100
        hundreds = bpm_int // 100
        tens = (bpm_int // 10) % 10
        ones = bpm_int % 10
        tenths = hundredths // 10
        hundred_d = hundredths % 10

        expected[0].add(str(hundreds) if hundreds > 0 else " ")
        expected[1].add(str(tens))
        expected[2].add(str(ones))
        expected[3].add(str(tenths))
        expected[4].add(str(hundred_d))
    return expected
```

- [ ] **Step 4: Run tests — expect pass**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestExpectedDigitsForRange -v`
Expected: 4 tests pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/bpm_tool_v3.py scripts/test_bpm_tool_v3.py
git commit -m "feat: add expected_digits_for_range helper for coverage gates"
```

---

## Task 6: `colorize` ANSI wrapper

**Files:**
- Modify: `scripts/bpm_tool_v3.py` (add after `expected_digits_for_range`)
- Modify: `scripts/test_bpm_tool_v3.py` (add tests)

- [ ] **Step 1: Write failing tests**

Append to `scripts/test_bpm_tool_v3.py`:

```python
class TestColorize:
    def test_green_at_full_ratio(self):
        out = b.colorize("x", 1.0)
        assert "\x1b[32m" in out  # green
        assert "\x1b[0m" in out  # reset
        assert "x" in out

    def test_green_above_full(self):
        out = b.colorize("x", 1.5)
        assert "\x1b[32m" in out

    def test_yellow_half(self):
        out = b.colorize("x", 0.6)
        assert "\x1b[33m" in out  # yellow
        assert "\x1b[0m" in out

    def test_red_low(self):
        out = b.colorize("x", 0.1)
        assert "\x1b[31m" in out  # red

    def test_red_zero(self):
        out = b.colorize("x", 0.0)
        assert "\x1b[31m" in out
```

- [ ] **Step 2: Run tests — expect failures**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestColorize -v`
Expected: `AttributeError: ... 'colorize'`.

- [ ] **Step 3: Add `colorize` to `bpm_tool_v3.py`**

Insert after `expected_digits_for_range`:

```python
ANSI_RED = "\x1b[31m"
ANSI_YELLOW = "\x1b[33m"
ANSI_GREEN = "\x1b[32m"
ANSI_RESET = "\x1b[0m"


def colorize(text, ratio):
    """Wrap text in an ANSI color based on a 0..∞ coverage ratio."""
    if ratio >= 1.0:
        color = ANSI_GREEN
    elif ratio >= 0.5:
        color = ANSI_YELLOW
    else:
        color = ANSI_RED
    return f"{color}{text}{ANSI_RESET}"
```

- [ ] **Step 4: Run tests — expect pass**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestColorize -v`
Expected: 5 tests pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/bpm_tool_v3.py scripts/test_bpm_tool_v3.py
git commit -m "feat: add ANSI colorize helper"
```

---

## Task 7: `render_coverage_report` pure renderer

Pure function — takes the data, returns a string. No stdin/stdout interaction.

**Files:**
- Modify: `scripts/bpm_tool_v3.py` (add after `colorize`)
- Modify: `scripts/test_bpm_tool_v3.py` (add tests)

- [ ] **Step 1: Write failing tests**

Append to `scripts/test_bpm_tool_v3.py`:

```python
class TestRenderCoverageReport:
    def _make_sample(self, label, bucket, grids=None):
        if grids is None:
            grids = [np.zeros((30, 20), dtype=np.uint8) for _ in range(5)]
        return {"label": label, "bucket": bucket, "bpm": 0.0, "grids": grids}

    def test_report_contains_header_and_sections(self):
        samples = [self._make_sample("12045", 6)]
        expected = b.expected_digits_for_range(60.0, 200.0)
        out = b.render_coverage_report(
            samples=samples,
            expected=expected,
            min_bpm=60.0,
            max_bpm=200.0,
            bucket_size=10,
            target=5,
            agreement=0.87,
            elapsed_s=42,
            burst_num=2,
        )
        # Header
        assert "CRUCIBLE" in out
        assert "Burst 2" in out
        assert "42s" in out or "42 s" in out
        assert "1 samples" in out or "1 sample" in out
        # Sections
        assert "BPM Range Coverage" in out
        assert "Digit Coverage Grid" in out
        assert "87%" in out
        # Key prompts
        assert "SPACE" in out
        assert "ENTER" in out
        assert "TAB" in out

    def test_bpm_buckets_labeled(self):
        samples = []
        expected = b.expected_digits_for_range(60.0, 200.0)
        out = b.render_coverage_report(
            samples=samples, expected=expected,
            min_bpm=60.0, max_bpm=200.0,
            bucket_size=10, target=5,
            agreement=0.0, elapsed_s=0, burst_num=1,
        )
        # First and last buckets should be labeled
        assert "60-" in out
        assert "190-" in out or "200" in out  # last bucket start

    def test_digit_grid_has_five_positions(self):
        samples = []
        expected = b.expected_digits_for_range(60.0, 200.0)
        out = b.render_coverage_report(
            samples=samples, expected=expected,
            min_bpm=60.0, max_bpm=200.0,
            bucket_size=10, target=5,
            agreement=0.0, elapsed_s=0, burst_num=1,
        )
        assert "P0" in out
        assert "P1" in out
        assert "P2" in out
        assert "P3" in out
        assert "P4" in out

    def test_unreachable_cells_shown_as_dot(self):
        samples = []
        # Very narrow range: position 0 should only reach "1"
        expected = b.expected_digits_for_range(120.0, 150.0)
        out = b.render_coverage_report(
            samples=samples, expected=expected,
            min_bpm=120.0, max_bpm=150.0,
            bucket_size=10, target=5,
            agreement=0.0, elapsed_s=0, burst_num=1,
        )
        # The unreachable marker character should appear somewhere
        assert "·" in out
```

- [ ] **Step 2: Run tests — expect failures**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestRenderCoverageReport -v`
Expected: `AttributeError: ... 'render_coverage_report'`.

- [ ] **Step 3: Add `render_coverage_report` to `bpm_tool_v3.py`**

Insert after `colorize`:

```python
UNREACHABLE = "\u00b7"  # ·


def render_coverage_report(
    samples, expected, min_bpm, max_bpm, bucket_size, target, agreement,
    elapsed_s, burst_num,
):
    """
    Build the between-burst coverage report as a single string.
    Does NOT call print() or read stdin — callers handle I/O.
    """
    lines = []
    lines.append("=" * 60)
    lines.append(
        f"  CRUCIBLE  —  Burst {burst_num} complete "
        f"({elapsed_s}s elapsed, {len(samples)} samples)"
    )
    lines.append("=" * 60)
    lines.append("")

    # --- BPM Range Coverage ---
    num_buckets = max(1, int(np.ceil((max_bpm - min_bpm) / bucket_size)))
    bucket_counts = [0] * num_buckets
    for s in samples:
        idx = s["bucket"]
        if 0 <= idx < num_buckets:
            bucket_counts[idx] += 1

    lines.append(f"BPM Range Coverage  (target {target}/bucket):")
    fully_covered = 0
    for i, count in enumerate(bucket_counts):
        lo = min_bpm + i * bucket_size
        hi = lo + bucket_size - 0.01
        ratio = count / target if target > 0 else 0.0
        fill = min(20, int(round(ratio * 20)))
        bar = "#" * fill + "." * (20 - fill)
        pct = int(round(min(ratio, 1.0) * 100))
        label = f"  {int(lo):3d}-{int(hi):3d}  [{bar}] {pct:3d}%  ({count}/{target})"
        lines.append(colorize(label, ratio))
        if ratio >= 1.0:
            fully_covered += 1
    lines.append(f"  Ranges fully covered: {fully_covered}/{num_buckets}")
    lines.append("")

    # --- Digit Coverage Grid ---
    # count samples per (position, digit)
    per_cell = {(p, d): 0 for p in range(5) for d in "0123456789 "}
    for s in samples:
        label = s["label"]
        for p in range(5):
            ch = label[p]
            per_cell[(p, ch)] = per_cell.get((p, ch), 0) + 1

    lines.append("Digit Coverage Grid  (samples per cell; · = unreachable):")
    # Columns: leading " " (for sub-100 BPM) + digits 0-9.
    col_chars = [" "] + list("0123456789")
    header = "       " + "".join(
        f"{'_' if c == ' ' else c:>5}" for c in col_chars
    )
    lines.append(header)

    expected_covered = 0
    expected_total = 0
    for p in range(5):
        row_cells = []
        for d in col_chars:
            if d in expected[p]:
                expected_total += 1
                count = per_cell.get((p, d), 0)
                if count >= target:
                    expected_covered += 1
                ratio = count / target if target > 0 else 0.0
                cell = f"{count:>5d}"
                row_cells.append(colorize(cell, ratio))
            else:
                row_cells.append(f"{UNREACHABLE:>5}")
        lines.append(f"  P{p}:  " + "".join(row_cells))

    lines.append(f"  Expected cells covered: {expected_covered}/{expected_total}")
    lines.append("")

    # --- Agreement ---
    agreement_pct = int(round(agreement * 100))
    lines.append(
        f"Engine vs OCR agreement on stored samples: "
        + colorize(f"{agreement_pct}%", agreement / 0.99)
    )
    lines.append("")
    lines.append("[SPACE] Next burst   [ENTER] Finish   [TAB] Abort")
    return "\n".join(lines)
```

- [ ] **Step 4: Run tests — expect pass**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestRenderCoverageReport -v`
Expected: 4 tests pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/bpm_tool_v3.py scripts/test_bpm_tool_v3.py
git commit -m "feat: add render_coverage_report pure renderer"
```

---

## Task 8: `_gates_pass` and confirmation helpers on `BPMWizard`

These are pure predicates over the wizard state — testable without screen capture.

**Files:**
- Modify: `scripts/bpm_tool_v3.py` (add methods to `BPMWizard`)
- Modify: `scripts/test_bpm_tool_v3.py` (add tests)

- [ ] **Step 1: Write failing tests**

Append to `scripts/test_bpm_tool_v3.py`:

```python
class TestGatesPass:
    def _make_wizard(self):
        # Don't go through __init__ (which creates mss.mss); build a bare object
        w = b.BPMWizard.__new__(b.BPMWizard)
        w.bpm_range = (60.0, 200.0)
        w.bucket_size = 10
        w.target_per_bucket = 5
        w.expected = b.expected_digits_for_range(60.0, 200.0)
        w.samples = []
        return w

    def test_empty_samples_fails(self):
        w = self._make_wizard()
        passed, missing = w._gates_pass(agreement=1.0)
        assert not passed
        assert missing  # some gate is unmet

    def test_low_agreement_fails(self):
        w = self._make_wizard()
        # Stuff enough samples to satisfy coverage gates (synthetic)
        w.samples = self._enough_samples()
        passed, missing = w._gates_pass(agreement=0.5)
        assert not passed
        assert any("agreement" in m.lower() for m in missing)

    def test_all_gates_pass(self):
        w = self._make_wizard()
        w.samples = self._enough_samples()
        passed, missing = w._gates_pass(agreement=1.0)
        assert passed, f"gates should pass, missing: {missing}"

    def _enough_samples(self):
        """Construct a sample list that saturates BPM buckets AND digit cells.
        Uses hardcoded labels (not parse_ocr_bpm) so the test is insensitive
        to parser changes.
        """
        samples = []
        zero_grids = [np.zeros((30, 20), dtype=np.uint8) for _ in range(5)]

        def add(label, bucket, bpm, n=1):
            for _ in range(n):
                samples.append({
                    "label": label, "bucket": bucket, "bpm": bpm,
                    "grids": [g.copy() for g in zero_grids],
                })

        # Saturate each BPM bucket (14 buckets for 60-200 step 10).
        # Fixed label for each bucket — contents don't affect gate 1.
        for bucket_i in range(14):
            lo = 60 + bucket_i * 10
            add("12345", bucket_i, float(lo), n=5)

        # Saturate every (position, digit) cell, including " " at P0.
        for p in range(5):
            for d in "0123456789":
                lab = list("12345")
                lab[p] = d
                add("".join(lab), 0, 123.45, n=5)

        # " " at P0 specifically
        add(" 2345", 0, 60.0, n=5)
        return samples
```

- [ ] **Step 2: Run tests — expect failures**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestGatesPass -v`
Expected: `AttributeError: ... '_gates_pass'`.

- [ ] **Step 3: Add `_gates_pass` method to `BPMWizard`**

Insert inside the `BPMWizard` class (after `capture_bin`, before `run`):

```python
    def _gates_pass(self, agreement):
        """
        Evaluate all three completion gates. Returns (passed, missing_list).
        missing_list is a list of human-readable strings describing unmet gates.
        """
        missing = []

        # Gate 1: every BPM bucket has ≥ target samples
        min_bpm, max_bpm = self.bpm_range
        num_buckets = max(1, int(np.ceil((max_bpm - min_bpm) / self.bucket_size)))
        bucket_counts = [0] * num_buckets
        for s in self.samples:
            idx = s["bucket"]
            if 0 <= idx < num_buckets:
                bucket_counts[idx] += 1
        for i, c in enumerate(bucket_counts):
            if c < self.target_per_bucket:
                lo = min_bpm + i * self.bucket_size
                missing.append(
                    f"BPM bucket {int(lo)}+ has {c}/{self.target_per_bucket} samples"
                )

        # Gate 2: every expected (position, digit) cell has ≥ target samples
        per_cell = {}
        for s in self.samples:
            label = s["label"]
            for p in range(5):
                ch = label[p]
                per_cell[(p, ch)] = per_cell.get((p, ch), 0) + 1
        for p in range(5):
            for d in self.expected[p]:
                count = per_cell.get((p, d), 0)
                if count < self.target_per_bucket:
                    missing.append(
                        f"P{p} digit '{d}' has {count}/{self.target_per_bucket} samples"
                    )

        # Gate 3: agreement ≥ 99%
        if agreement < 0.99:
            missing.append(
                f"Engine-OCR agreement {int(agreement*100)}% < 99%"
            )

        return (len(missing) == 0, missing)
```

- [ ] **Step 4: Run tests — expect pass**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestGatesPass -v`
Expected: 3 tests pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/bpm_tool_v3.py scripts/test_bpm_tool_v3.py
git commit -m "feat: add _gates_pass completion-check method to BPMWizard"
```

---

## Task 9: Wizard state initialization for new Stage 3

Update `BPMWizard.__init__` to add the new state attributes so methods in later tasks can rely on them. Does not change behavior on its own.

**Files:**
- Modify: `scripts/bpm_tool_v3.py` (extend `BPMWizard.__init__`)

- [ ] **Step 1: Locate the current `__init__`**

Read lines 282-288 of `scripts/bpm_tool_v3.py`. Current content:

```python
class BPMWizard:
    def __init__(self):
        self.sct = mss.mss()
        self.threshold = 150
        self.bounds = None  # [x, y, w, h]
        # pattern_history[pos][char] = list of (GRID_H, GRID_W) 0/1 arrays
        self.patterns = {str(i): {} for i in range(5)}
```

- [ ] **Step 2: Extend `__init__` with new state**

Replace with:

```python
class BPMWizard:
    def __init__(self):
        self.sct = mss.mss()
        self.threshold = 150
        self.bounds = None  # [x, y, w, h]
        # pattern_history[pos][char] = list of (GRID_H, GRID_W) 0/1 arrays
        self.patterns = {str(i): {} for i in range(5)}
        # Stage 3 (training speed redesign) state — populated by _stage3_setup
        self.bpm_range = (60.0, 200.0)
        self.bucket_size = 10
        self.target_per_bucket = 5
        self.burst_duration_s = 30
        self.expected = {}
        self.samples = []
```

- [ ] **Step 3: Sanity-check the file still imports**

Run: `cd scripts && python -c "import bpm_tool_v3; print('OK')"`
Expected: `OK`

- [ ] **Step 4: Rerun all existing tests**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py -v`
Expected: all previous tests still pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/bpm_tool_v3.py
git commit -m "refactor: extend BPMWizard state for training speed redesign"
```

---

## Task 10: `_stage3_setup` interactive prompt

Prompts the user for BPM range, bucket size, samples/bucket, and burst duration. Computes `self.expected`. Resets `self.samples`.

Uses stdin via `input()`; not unit-tested interactively. Testability: the defaults path is deterministic — we test that pressing enter on each prompt yields the documented defaults by monkeypatching `input`.

**Files:**
- Modify: `scripts/bpm_tool_v3.py`
- Modify: `scripts/test_bpm_tool_v3.py`

- [ ] **Step 1: Write failing tests**

Append to `scripts/test_bpm_tool_v3.py`:

```python
class TestStage3Setup:
    def _make_wizard(self):
        w = b.BPMWizard.__new__(b.BPMWizard)
        w.samples = [{"stale": True}]
        w.bpm_range = None
        w.bucket_size = None
        w.target_per_bucket = None
        w.burst_duration_s = None
        w.expected = None
        return w

    def test_defaults_on_empty_input(self, monkeypatch, capsys):
        w = self._make_wizard()
        inputs = iter(["", "", "", "", ""])
        monkeypatch.setattr("builtins.input", lambda *a, **k: next(inputs))
        w._stage3_setup()
        assert w.bpm_range == (60.0, 200.0)
        assert w.bucket_size == 10
        assert w.target_per_bucket == 5
        assert w.burst_duration_s == 30
        assert w.samples == []  # reset
        assert 0 in w.expected

    def test_custom_values(self, monkeypatch):
        w = self._make_wizard()
        inputs = iter(["120", "150", "5", "3", "10"])
        monkeypatch.setattr("builtins.input", lambda *a, **k: next(inputs))
        w._stage3_setup()
        assert w.bpm_range == (120.0, 150.0)
        assert w.bucket_size == 5
        assert w.target_per_bucket == 3
        assert w.burst_duration_s == 10
```

- [ ] **Step 2: Run tests — expect failures**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestStage3Setup -v`
Expected: `AttributeError: ... '_stage3_setup'`.

- [ ] **Step 3: Add `_stage3_setup` to `BPMWizard`**

Insert after `_stage2_threshold` (around line 376):

```python
    def _stage3_setup(self):
        """Prompt the user for the BPM range and burst params. Resets samples."""
        print()
        print("=" * 60)
        print("  STAGE 3: CRUCIBLE — setup")
        print("=" * 60)
        print("Configure your training range. Press ENTER for defaults.\n")

        def prompt(msg, default, cast):
            raw = input(f"  {msg} [{default}]: ").strip()
            if not raw:
                return default
            try:
                return cast(raw)
            except ValueError:
                print(f"  (invalid, using default {default})")
                return default

        min_bpm = prompt("Min BPM", 60.0, float)
        max_bpm = prompt("Max BPM", 200.0, float)
        if max_bpm <= min_bpm:
            print("  (max <= min, resetting to 60-200)")
            min_bpm, max_bpm = 60.0, 200.0
        bucket_size = prompt("Bucket size (BPM)", 10, int)
        if bucket_size <= 0:
            print("  (bucket_size must be > 0, using 10)")
            bucket_size = 10
        target = prompt("Samples per bucket", 5, int)
        if target <= 0:
            print("  (target must be > 0, using 5)")
            target = 5
        burst = prompt("Burst duration (s)", 30, int)
        if burst <= 0:
            print("  (burst must be > 0, using 30)")
            burst = 30

        self.bpm_range = (min_bpm, max_bpm)
        self.bucket_size = bucket_size
        self.target_per_bucket = target
        self.burst_duration_s = burst
        self.expected = expected_digits_for_range(min_bpm, max_bpm)
        self.samples = []
```

- [ ] **Step 4: Run tests — expect pass**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestStage3Setup -v`
Expected: 2 tests pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/bpm_tool_v3.py scripts/test_bpm_tool_v3.py
git commit -m "feat: add _stage3_setup interactive prompt"
```

---

## Task 11: `_stage3_burst` silent tight loop

The critical speed path. No prints, no sleeps, no engine rebuild during the loop. Frame-dedup short-circuits OCR when the binary frame is unchanged.

Cannot unit-test the screen capture, but we can test the **inner processing function** in isolation. Refactor the per-frame work into `_process_frame(f_bin)` that takes a binary frame and updates `self.samples`. The burst loop calls it.

**Files:**
- Modify: `scripts/bpm_tool_v3.py`
- Modify: `scripts/test_bpm_tool_v3.py`

- [ ] **Step 1: Write failing tests for `_process_frame`**

Append to `scripts/test_bpm_tool_v3.py`:

```python
class TestStage3Burst:
    def _make_wizard_with_state(self):
        w = b.BPMWizard.__new__(b.BPMWizard)
        w.bpm_range = (60.0, 200.0)
        w.bucket_size = 10
        w.target_per_bucket = 5
        w.burst_duration_s = 30
        w.expected = b.expected_digits_for_range(60.0, 200.0)
        w.samples = []
        return w

    def _synthetic_frame(self):
        # A dummy binary frame — isolate_digits will produce 5 zero spans which
        # slice_digit resizes to a 30x20 zero grid. That's fine for the test.
        f = np.zeros((40, 200), dtype=np.uint8)
        # draw some arbitrary white rectangles so isolate_digits finds spans
        for i, x in enumerate([10, 50, 90, 130, 170]):
            f[5:35, x:x+20] = 255
        return f

    def test_process_frame_with_valid_ocr_appends_sample(self, monkeypatch):
        w = self._make_wizard_with_state()
        monkeypatch.setattr(b, "ocr_frame", lambda f: "128.45")
        f = self._synthetic_frame()
        w._process_frame(f)
        assert len(w.samples) == 1
        s = w.samples[0]
        assert s["label"] == "12845"
        assert s["bpm"] == 128.45
        assert "bucket" in s
        assert len(s["grids"]) == 5

    def test_process_frame_with_invalid_ocr_skips(self, monkeypatch):
        w = self._make_wizard_with_state()
        monkeypatch.setattr(b, "ocr_frame", lambda f: "garbage")
        f = self._synthetic_frame()
        w._process_frame(f)
        assert w.samples == []

    def test_process_frame_with_empty_ocr_skips(self, monkeypatch):
        w = self._make_wizard_with_state()
        monkeypatch.setattr(b, "ocr_frame", lambda f: "")
        f = self._synthetic_frame()
        w._process_frame(f)
        assert w.samples == []

    def test_burst_dedup_short_circuits_ocr(self, monkeypatch):
        """Verify the burst loop skips OCR on unchanged frames."""
        w = self._make_wizard_with_state()
        w.bounds = [0, 0, 100, 40]

        # Return the same synthetic frame every capture.
        constant_frame = self._synthetic_frame()
        monkeypatch.setattr(
            b, "capture_region",
            lambda *a, **k: np.stack([constant_frame] * 4, axis=-1),
        )
        monkeypatch.setattr(b, "binarize", lambda img, t: constant_frame)

        ocr_call_count = {"n": 0}

        def fake_ocr(f):
            ocr_call_count["n"] += 1
            return "128.45"

        monkeypatch.setattr(b, "ocr_frame", fake_ocr)

        # Run a very short burst
        w._stage3_burst(duration_s=0.2)

        # Across hundreds of iterations, OCR should run at most once
        # (the very first non-duplicate frame).
        assert ocr_call_count["n"] <= 1, (
            f"dedup failed: {ocr_call_count['n']} OCR calls on identical frames"
        )
```

- [ ] **Step 2: Run tests — expect failures**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestStage3Burst -v`
Expected: `AttributeError: ... '_process_frame'`.

- [ ] **Step 3: Add `_process_frame` and `_stage3_burst` to `BPMWizard`**

Insert after `_stage3_setup`:

```python
    def _process_frame(self, f_bin):
        """
        OCR-label a single binary frame and append a sample. Called by the
        burst loop. Silent — no prints. Returns True if a sample was added.
        """
        ocr_raw = ocr_frame(f_bin)
        label = parse_ocr_bpm(ocr_raw)
        if label is None:
            return False
        try:
            bpm_val = float(label[:3].replace(" ", "") + "." + label[3:])
        except ValueError:
            return False
        min_bpm, _ = self.bpm_range
        spans = isolate_digits(f_bin, num_digits=5)
        grids = [slice_digit(f_bin, xs, xe) for xs, xe in spans]
        self.samples.append({
            "label": label,
            "bpm": bpm_val,
            "bucket": bucket_of(bpm_val, min_bpm, self.bucket_size),
            "grids": grids,
        })
        return True

    def _stage3_burst(self, duration_s):
        """
        Silent tight capture→hash→OCR→store loop for `duration_s` seconds.
        Returns the number of new samples added this burst.

        NO PRINTS inside the loop. Prints one 'Sweeping...' line before and
        a telemetry line after (iters / dedup hits / OCR calls / new samples).
        Telemetry exposes whether frame dedup is actually saving OCR work —
        if dedup_hits is near zero while iters is high, the hash-based dedup
        is being defeated by pixel jitter and the speed gain is not real.
        """
        print(f"\n  Sweeping for {duration_s}s... (move the tempo fader)")
        start_count = len(self.samples)
        t_end = time.time() + duration_s
        last_hash = None
        iters = 0
        dedup_hits = 0
        ocr_calls = 0
        while time.time() < t_end:
            iters += 1
            raw = capture_region(self.sct, *self.bounds)
            f_bin = binarize(raw, self.threshold)
            h = frame_hash(f_bin)
            if h == last_hash:
                dedup_hits += 1
                continue
            last_hash = h
            ocr_calls += 1
            self._process_frame(f_bin)
        added = len(self.samples) - start_count
        print(
            f"  ...burst complete: iters={iters} dedup_hits={dedup_hits} "
            f"ocr_calls={ocr_calls} new_samples={added}"
        )
        return added
```

- [ ] **Step 4: Run tests — expect pass**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestStage3Burst -v`
Expected: 3 tests pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/bpm_tool_v3.py scripts/test_bpm_tool_v3.py
git commit -m "feat: add _stage3_burst silent capture loop and _process_frame"
```

---

## Task 12: `_stage3_report` between-burst reporter + agreement computation

Runs one engine rebuild over all stored samples, computes agreement, prints the coverage report, waits for a keypress, returns `"next" | "finish" | "abort"`.

The agreement computation is testable in isolation. Split it out.

**Files:**
- Modify: `scripts/bpm_tool_v3.py`
- Modify: `scripts/test_bpm_tool_v3.py`

- [ ] **Step 1: Write failing test for `_compute_agreement`**

Append to `scripts/test_bpm_tool_v3.py`:

```python
class TestComputeAgreement:
    def _make_wizard(self):
        w = b.BPMWizard.__new__(b.BPMWizard)
        w.samples = []
        return w

    def test_empty_samples_returns_zero(self):
        w = self._make_wizard()
        assert w._compute_agreement({}) == 0.0

    def test_perfect_agreement(self):
        w = self._make_wizard()
        # Build a non-trivial grid (half white, half black) so build_magic_pixels
        # exercises both the ON (avg > 0.70) and OFF (avg < 0.30) branches.
        grid = np.zeros((30, 20), dtype=np.uint8)
        grid[:15, :] = 255  # top half white, bottom half black
        w.samples = [
            {"label": "12345",
             "grids": [grid.copy() for _ in range(5)],
             "bpm": 123.45, "bucket": 0},
            {"label": "12345",
             "grids": [grid.copy() for _ in range(5)],
             "bpm": 123.45, "bucket": 0},
        ]
        # Build real magic_pixels from the samples themselves — the engine
        # should match them back perfectly.
        magic = {}
        for p in range(5):
            char_samples = {w.samples[0]["label"][p]: [
                (s["grids"][p] // 255).astype(np.uint8).tolist()
                for s in w.samples
            ]}
            magic[str(p)] = b.build_magic_pixels(char_samples)
        assert w._compute_agreement(magic) == 1.0
```

- [ ] **Step 2: Run test — expect failure**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestComputeAgreement -v`
Expected: `AttributeError: ... '_compute_agreement'`.

- [ ] **Step 3: Add `_compute_agreement` and `_stage3_report` to `BPMWizard`**

Insert after `_stage3_burst`:

```python
    def _compute_agreement(self, magic_pixels):
        """
        Run the engine over every stored sample and compare against OCR labels.
        Returns agreement ratio in [0.0, 1.0]. Empty samples → 0.0.
        """
        if not self.samples:
            return 0.0
        total_positions = 0
        matching_positions = 0
        for s in self.samples:
            label = s["label"]
            for p in range(5):
                pos_magic = magic_pixels.get(str(p), {})
                if not pos_magic:
                    continue
                total_positions += 1
                predicted, _ = match_digit(s["grids"][p], pos_magic)
                if predicted == label[p]:
                    matching_positions += 1
        return matching_positions / total_positions if total_positions else 0.0

    def _stage3_report(self, burst_num, elapsed_s):
        """
        Rebuild magic_pixels, compute agreement, print the coverage report,
        wait for a keypress. Returns one of: "next", "finish", "abort".
        """
        # Rebuild per-position pattern history from stored samples
        pattern_history = {str(p): {} for p in range(5)}
        for s in self.samples:
            for p in range(5):
                ch = s["label"][p]
                if ch not in pattern_history[str(p)]:
                    pattern_history[str(p)][ch] = []
                grid_01 = (s["grids"][p] // 255).astype(np.uint8)
                pattern_history[str(p)][ch].append(grid_01.tolist())

        magic_pixels = {
            str(p): build_magic_pixels(pattern_history[str(p)]) for p in range(5)
        }
        agreement = self._compute_agreement(magic_pixels)

        report = render_coverage_report(
            samples=self.samples,
            expected=self.expected,
            min_bpm=self.bpm_range[0],
            max_bpm=self.bpm_range[1],
            bucket_size=self.bucket_size,
            target=self.target_per_bucket,
            agreement=agreement,
            elapsed_s=elapsed_s,
            burst_num=burst_num,
        )
        cls()
        print(report)

        # stash for the caller
        self._last_magic_pixels = magic_pixels
        self._last_agreement = agreement

        # Wait for keypress
        while True:
            if key_pressed(0x20):  # SPACE
                time.sleep(0.3)
                return "next"
            if key_pressed(0x0D):  # ENTER
                time.sleep(0.3)
                return "finish"
            if key_pressed(0x09):  # TAB
                time.sleep(0.3)
                return "abort"
            time.sleep(0.05)
```

- [ ] **Step 4: Run test — expect pass**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py::TestComputeAgreement -v`
Expected: 2 tests pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/bpm_tool_v3.py scripts/test_bpm_tool_v3.py
git commit -m "feat: add _stage3_report with agreement computation"
```

---

## Task 13: Replace `_stage3_crucible` with the new `_stage3_run` loop orchestration

Replace the entire old `_stage3_crucible` body with the new orchestration. Update `BPMWizard.run` to call `_stage3_run`.

**Files:**
- Modify: `scripts/bpm_tool_v3.py` (replace `_stage3_crucible`, update `run`)

- [ ] **Step 1: Locate current call site in `run`**

Read lines 294-322 of `scripts/bpm_tool_v3.py`. Current line 301 is:

```python
            config = self._stage3_crucible()
```

- [ ] **Step 2: Replace `_stage3_crucible` body with new `_stage3_run`**

Delete the entire existing `_stage3_crucible` method (lines 377-499 currently) and replace it with:

```python
    def _stage3_run(self):
        """
        New Stage 3: setup → (burst → report)* → build config.
        Returns a config dict for Stage 4 or None if aborted.
        """
        self._stage3_setup()
        burst_num = 0
        burst_start_wall = time.time()
        while True:
            burst_num += 1
            self._stage3_burst(self.burst_duration_s)
            elapsed = int(time.time() - burst_start_wall)
            choice = self._stage3_report(burst_num, elapsed)

            if choice == "abort":
                return None

            if choice == "finish":
                passed, missing = self._gates_pass(self._last_agreement)
                if passed:
                    break
                # print warnings, require confirmation
                print()
                print("  WARNING: Not all completion gates are met:")
                for m in missing[:10]:
                    print(f"    - {m}")
                if len(missing) > 10:
                    print(f"    ... and {len(missing) - 10} more")
                print("  Press ENTER again within 3s to force-finish, any other key to continue training.")
                deadline = time.time() + 3.0
                forced = False
                while time.time() < deadline:
                    if key_pressed(0x0D):
                        forced = True
                        time.sleep(0.3)
                        break
                    if key_pressed(0x20) or key_pressed(0x09):
                        time.sleep(0.3)
                        break
                    time.sleep(0.05)
                if forced:
                    break
                # else: fall through to another burst

            # choice == "next": continue the burst loop

        # Build final config from the last computed magic_pixels
        return {
            "bounds": self.bounds,
            "threshold": self.threshold,
            "magic_pixels": self._last_magic_pixels,
        }
```

- [ ] **Step 3: Update the call site in `run`**

First, find the line that resets patterns at the top of the outer loop:

```python
        while True: # Global Restart Loop
            self.patterns = {str(i): {} for i in range(5)}
```

Add a `self.samples = []` reset right after (defensive — the aborted Stage 3
leaves samples on the instance). Then replace the line
`config = self._stage3_crucible()` with:

```python
            config = self._stage3_run()
            if config is None:
                # aborted — restart from Stage 1
                continue
```

- [ ] **Step 4: Sanity-check module still imports**

Run: `cd scripts && python -c "import bpm_tool_v3; print('OK')"`
Expected: `OK`

- [ ] **Step 5: Run all existing tests**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py -v`
Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
git add scripts/bpm_tool_v3.py
git commit -m "feat: wire new Stage 3 orchestration into BPMWizard.run"
```

---

## Task 14: Update TODO.md and final smoke

Mark the training speed work as complete in the local TODO, run the full test suite one last time.

**Files:**
- Modify: `scripts/TODO.md`

- [ ] **Step 1: Read current TODO**

Read: `scripts/TODO.md`

- [ ] **Step 2: Append training speed section**

Replace contents of `scripts/TODO.md` with:

```markdown
# BPM Tool v3 - Magic Pixels Engine

## Implementation

- ~~Core architecture: single-frame capture, dynamic column isolation, uniform grid resize~~
- ~~Stage 1: Define Bounds wizard~~
- ~~Stage 2: Threshold Tuning wizard~~
- ~~Stage 3: Auto-Training Crucible (100% agreement gate)~~
- ~~Stage 4: Reinforcement Audit (ASCII preview + manual override)~~
- ~~Live engine (production run mode)~~
- ~~CLI argument parsing and entry point~~

## Code Review Fixes

- ~~C2: Stage 4 dual capture — added read_bpm_from_frame(), Stage 4 now shares single frame~~
- ~~C3: Crucible off-by-one — exit check now evaluates after appending to ring~~
- ~~I3: OCR padding fragility — now uses dot position to split integer/decimal parts~~
- ~~I5: Bounds validation — Stage 1 rejects zero/negative dimensions~~

## Training Speed & Coverage Redesign

- ~~Helpers: parse_ocr_bpm, frame_hash, bucket_of, expected_digits_for_range, colorize, render_coverage_report~~
- ~~Wizard: _gates_pass, _stage3_setup, _stage3_burst, _stage3_report, _stage3_run~~
- ~~Replaced _stage3_crucible with silent-burst orchestration~~
- ~~Unit tests in scripts/test_bpm_tool_v3.py~~
```

- [ ] **Step 3: Run full test suite**

Run: `cd scripts && python -m pytest test_bpm_tool_v3.py -v`
Expected: all tests pass.

- [ ] **Step 4: Confirm the script still imports cleanly**

Run: `cd scripts && python -c "import bpm_tool_v3; print('OK')"`
Expected: `OK`

- [ ] **Step 5: Commit**

```bash
git add scripts/TODO.md
git commit -m "docs: mark training speed & coverage redesign complete in TODO"
```

---

## Completion Criteria

All tasks above committed. `python -m pytest scripts/test_bpm_tool_v3.py -v` passes. `python scripts/bpm_tool_v3.py --setup` runs Stage 1 → Stage 2 → Stage 3 (new silent burst loop with coverage reports) → Stage 4 → save.

**Manual smoke test (not scripted — requires the user's hardware):**
1. Run `python scripts/bpm_tool_v3.py --setup`
2. Complete Stage 1 bounds and Stage 2 threshold as before
3. At Stage 3 setup, accept the defaults (60-200, bucket 10, target 5, burst 30s)
4. Sweep the tempo fader for the full 30s burst — no terminal output should appear
5. After the burst, a colored coverage report should display
6. Start additional bursts until all three gates pass or force-finish
7. Proceed through Stage 4 and save
