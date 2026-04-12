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
