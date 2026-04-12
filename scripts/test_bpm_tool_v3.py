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
