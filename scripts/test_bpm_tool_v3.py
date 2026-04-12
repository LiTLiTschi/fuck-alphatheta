"""Unit tests for pure helpers in bpm_tool_v3."""
import numpy as np
import pytest

import bpm_tool_v3 as b


def test_module_imports():
    assert b is not None


class TestParseOcrBpm:
    def test_standard_three_digit(self):
        assert b.parse_ocr_bpm("128.45") == "12845"

    def test_two_digit_bpm_with_dot(self):
        assert b.parse_ocr_bpm("99.50") == " 9950"

    def test_single_decimal_digit(self):
        # "128.0" -> int "128", dec "0" padded to "00"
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
        assert "\u00b7" in out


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


class TestStage3Burst:
    def _make_wizard_with_state(self):
        w = b.BPMWizard.__new__(b.BPMWizard)
        w.sct = None
        w.threshold = 150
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
