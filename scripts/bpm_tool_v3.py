"""
BPM Tool v3 — Magic Pixels Engine
Zero-dependency ultra-low-latency BPM reader with adversarial OCR-trained calibration.
"""

import sys, os, json, time, ctypes, argparse, mss, win32api
import numpy as np
import cv2
import pytesseract
from pathlib import Path
from collections import deque

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    ctypes.windll.user32.SetProcessDPIAware()

pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

GRID_H, GRID_W = 30, 20
MAX_ON, MAX_OFF = 30, 30
CRUCIBLE_WINDOW = 50
MAX_PREVIEW_W = 120
CONFIG_FILE = "bpm_config_v3.json"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def capture_region(sct, x, y, w, h):
    """Grab a screen region and return BGRA numpy array."""
    mon = {"top": int(y), "left": int(x), "width": int(w), "height": int(h)}
    return np.array(sct.grab(mon))


def binarize(img_bgra, thresh):
    """Convert BGRA image to binary (0/255) grayscale."""
    gray = cv2.cvtColor(img_bgra, cv2.COLOR_BGRA2GRAY)
    _, b = cv2.threshold(gray, thresh, 255, cv2.THRESH_BINARY)
    return b


def frame_hash(f_bin):
    """Cheap content hash over a binary frame. Identical pixels -> identical hash."""
    return hash(f_bin.tobytes())


def isolate_digits(f_bin, num_digits=5):
    """
    Dynamic column isolation via vertical-axis projection.
    Returns a list of (x_start, x_end) column spans for each digit.
    """
    proj = np.sum(f_bin, axis=0)  # vertical projection
    proj_norm = proj / (f_bin.shape[0] * 255) if f_bin.shape[0] > 0 else proj

    # find connected runs of white above a small threshold
    active = proj_norm > 0.05
    spans = []
    in_span = False
    start = 0
    for i, v in enumerate(active):
        if v and not in_span:
            start = i
            in_span = True
        elif not v and in_span:
            spans.append((start, i))
            in_span = False
    if in_span:
        spans.append((start, len(active)))

    # merge spans that are very close (dot separator etc.)
    merged = []
    for s in spans:
        if merged and s[0] - merged[-1][1] < 3:
            merged[-1] = (merged[-1][0], s[1])
        else:
            merged.append(s)

    # BPM display: expect 3 integer digits + dot + 1-2 decimal digits
    # If we have more spans than expected, try to split wide ones or drop the dot
    # If fewer, pad with equal splits of the full width
    if len(merged) >= num_digits:
        # pick the widest spans; skip very narrow ones (likely the dot)
        by_width = sorted(merged, key=lambda s: s[1] - s[0], reverse=True)
        digit_spans = sorted(by_width[:num_digits], key=lambda s: s[0])
    else:
        # fallback: equal-width splits
        w = f_bin.shape[1]
        cw = w // num_digits
        digit_spans = [(i * cw, (i + 1) * cw) for i in range(num_digits)]

    return digit_spans


def slice_digit(f_bin, x_start, x_end):
    """Slice a digit column from binary frame and resize to uniform grid."""
    col = f_bin[:, x_start:x_end]
    if col.size == 0:
        return np.zeros((GRID_H, GRID_W), dtype=np.uint8)
    resized = cv2.resize(col, (GRID_W, GRID_H), interpolation=cv2.INTER_AREA)
    _, out = cv2.threshold(resized, 128, 255, cv2.THRESH_BINARY)
    return out


def build_magic_pixels(pattern_history):
    """
    Build magic_pixels from accumulated pattern samples.
    pattern_history: dict[char] -> list[np.array (GRID_H x GRID_W) with 0/1 values]
    Returns: dict[char] -> list of [y, x, expected_value(0 or 1)]
    """
    magic = {}
    for char, samples in pattern_history.items():
        if not samples:
            continue
        avg = np.mean(np.array(samples, dtype=np.float32), axis=0)
        y_on, x_on = np.where(avg > 0.70)
        y_off, x_off = np.where(avg < 0.30)

        pixels = []
        # pick up to MAX_ON on-pixels (spread across grid for diversity)
        on_indices = np.arange(len(y_on))
        if len(on_indices) > MAX_ON:
            on_indices = np.linspace(0, len(on_indices) - 1, MAX_ON, dtype=int)
        for j in on_indices:
            pixels.append([int(y_on[j]), int(x_on[j]), 1])

        # pick up to MAX_OFF off-pixels
        off_indices = np.arange(len(y_off))
        if len(off_indices) > MAX_OFF:
            off_indices = np.linspace(0, len(off_indices) - 1, MAX_OFF, dtype=int)
        for j in off_indices:
            pixels.append([int(y_off[j]), int(x_off[j]), 0])

        magic[char] = pixels
    return magic


def match_digit(grid, magic_pixels_for_pos):
    """
    Match a GRID_H x GRID_W binary grid against magic_pixels.
    Returns (best_char, best_score).
    """
    best_char, best_score = "?", 0.0
    grid_01 = (grid // 255).astype(np.uint8)
    for char, pixels in magic_pixels_for_pos.items():
        if not pixels:
            continue
        hits = 0
        for p in pixels:
            y, x, expected = p[0], p[1], p[2]
            if 0 <= y < GRID_H and 0 <= x < GRID_W:
                if grid_01[y, x] == expected:
                    hits += 1
        score = hits / len(pixels)
        if score > best_score:
            best_score = score
            best_char = char
    if best_score < 0.80:
        return "?", best_score
    return best_char, best_score


def ascii_preview(f_bin, max_w=MAX_PREVIEW_W):
    """Render binary frame as ASCII art, respecting max width."""
    h, w = f_bin.shape
    scale = min(1.0, max_w / (w * 2))  # each pixel = 2 chars wide
    if scale < 1.0:
        new_w = int(w * scale)
        new_h = int(h * scale)
        f_bin = cv2.resize(f_bin, (new_w, new_h), interpolation=cv2.INTER_AREA)
        _, f_bin = cv2.threshold(f_bin, 128, 255, cv2.THRESH_BINARY)
    lines = []
    for row in f_bin:
        lines.append("".join("\u2588\u2588" if p > 128 else "  " for p in row))
    return "\n".join(lines)


def ocr_frame(f_bin):
    """Run Tesseract OCR on a binary frame, return cleaned string."""
    raw = pytesseract.image_to_string(
        f_bin, config="--psm 7 -c tessedit_char_whitelist=0123456789."
    ).strip()
    return raw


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


def bucket_of(bpm, min_bpm, bucket_size):
    """Return the bucket index for a BPM value. Clamps at 0 on the low side."""
    idx = int((bpm - min_bpm) // bucket_size)
    return max(0, idx)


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


ANSI_RED = "\x1b[31m"
ANSI_YELLOW = "\x1b[33m"
ANSI_GREEN = "\x1b[32m"
ANSI_RESET = "\x1b[0m"


def colorize(text, ratio):
    """Wrap text in an ANSI color based on a 0..inf coverage ratio."""
    if ratio >= 1.0:
        color = ANSI_GREEN
    elif ratio >= 0.5:
        color = ANSI_YELLOW
    else:
        color = ANSI_RED
    return f"{color}{text}{ANSI_RESET}"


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

    lines.append("Digit Coverage Grid  (samples per cell; " + UNREACHABLE + " = unreachable):")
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


def cls():
    os.system("cls" if os.name == "nt" else "clear")


def wait_key_with_cursor(key_code):
    """Block until key is pressed, return cursor position."""
    while not (win32api.GetAsyncKeyState(key_code) & 0x8000):
        time.sleep(0.01)
    pos = win32api.GetCursorPos()
    time.sleep(0.4)
    return pos


def key_pressed(vk):
    return bool(win32api.GetAsyncKeyState(vk) & 0x8000)


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

class BPMEngine:
    def __init__(self, config_path=None):
        self.sct = mss.mss()
        self.config = None
        if config_path and os.path.exists(config_path):
            with open(config_path, "r") as f:
                self.config = json.load(f)

    def read_bpm_from_frame(self, f_bin, config=None):
        """
        Evaluate a pre-captured binary frame using magic_pixels.
        Returns (bpm_string, avg_confidence, digit_list).
        """
        cfg = config or self.config
        if not cfg:
            return "???.??", 0.0, ["?"] * 5

        spans = isolate_digits(f_bin, num_digits=5)

        digits = []
        scores = []
        for i, (xs, xe) in enumerate(spans):
            grid = slice_digit(f_bin, xs, xe)
            pos_key = str(i)
            if pos_key in cfg["magic_pixels"]:
                char, score = match_digit(grid, cfg["magic_pixels"][pos_key])
            else:
                char, score = "?", 0.0
            digits.append(char)
            scores.append(score)

        integer_part = "".join(digits[:3]).replace(" ", "")
        decimal_part = "".join(digits[3:])
        bpm_str = f"{integer_part}.{decimal_part}" if integer_part else "???.??"
        avg_conf = sum(scores) / len(scores) if scores else 0.0
        return bpm_str, avg_conf, digits

    def read_bpm(self, config=None):
        """
        Capture screen and read BPM in one shot.
        Returns (bpm_string, avg_confidence, digit_list).
        """
        cfg = config or self.config
        if not cfg:
            return "???.??", 0.0, ["?"] * 5

        bounds = cfg["bounds"]
        raw = capture_region(self.sct, *bounds)
        f_bin = binarize(raw, cfg["threshold"])
        return self.read_bpm_from_frame(f_bin, cfg)

    def run_live(self, write_path=None, interval_ms=20, max_jump=5.0):
        """Production loop — reads BPM and optionally writes to file."""
        print(f"[*] Magic Pixels Engine Active | Polling: {interval_ms}ms | Max Jump: {max_jump}")
        last_valid = 0.0
        try:
            while True:
                bpm_str, conf, _ = self.read_bpm()
                if "?" not in bpm_str:
                    try:
                        val = float(bpm_str)
                        if last_valid == 0 or abs(val - last_valid) <= max_jump:
                            print(f"\rBPM: {bpm_str}  ({int(conf * 100)}%)    ", end="", flush=True)
                            if write_path:
                                with open(write_path, "w") as f:
                                    f.write(bpm_str)
                            last_valid = val
                    except ValueError:
                        pass
                time.sleep(interval_ms / 1000.0)
        except KeyboardInterrupt:
            print("\n[*] Stopped.")


# ---------------------------------------------------------------------------
# Wizard
# ---------------------------------------------------------------------------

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

    def capture_bin(self):
        """Capture the bounded region and binarize."""
        raw = capture_region(self.sct, *self.bounds)
        return binarize(raw, self.threshold)

    def _gates_pass(self, agreement):
        """
        Evaluate all three completion gates. Returns (passed, missing_list).
        missing_list is a list of human-readable strings describing unmet gates.
        """
        missing = []

        # Gate 1: every BPM bucket has >= target samples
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

        # Gate 2: every expected (position, digit) cell has >= target samples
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

        # Gate 3: agreement >= 99%
        if agreement < 0.99:
            missing.append(
                f"Engine-OCR agreement {int(agreement*100)}% < 99%"
            )

        return (len(missing) == 0, missing)

    def run(self, output_file):
        """Run the full 4-stage calibration wizard."""
        while True:
            self.patterns = {str(i): {} for i in range(5)}

            self._stage1_bounds()
            self._stage2_threshold()
            config = self._stage3_crucible()
            config = self._stage4_audit(config)

            # Offer final save or restart
            cls()
            print("ALL STAGES COMPLETE")
            print("[ENTER] Save & Exit  |  [TAB] Scrap & Restart")
            while True:
                engine = BPMEngine()
                engine.config = config
                bpm, conf, _ = engine.read_bpm()
                print(f"\rLive Test: {bpm}  ({int(conf * 100)}%)   ", end="", flush=True)
                if key_pressed(0x0D):  # ENTER
                    with open(output_file, "w") as f:
                        json.dump(config, f, indent=2)
                    print(f"\n[*] Saved to {output_file}")
                    return
                if key_pressed(0x09):  # TAB
                    time.sleep(0.4)
                    break
                time.sleep(0.05)

    # --- Stage 1 -----------------------------------------------------------

    def _stage1_bounds(self):
        while True:
            cls()
            print("=" * 60)
            print("  STAGE 1: DEFINE BOUNDS")
            print("=" * 60)
            print("\nHover cursor over TOP-LEFT corner of BPM display, press [S]")
            p1 = wait_key_with_cursor(ord("S"))
            print(f"  Top-Left locked: {p1}")

            print("Hover cursor over BOTTOM-RIGHT corner, press [E]")
            p2 = wait_key_with_cursor(ord("E"))
            print(f"  Bottom-Right locked: {p2}")

            x, y = p1[0], p1[1]
            w, h = p2[0] - p1[0], p2[1] - p1[1]

            if w <= 0 or h <= 0:
                print("\n  Invalid bounds — width and height must be positive. Try again.")
                time.sleep(1.0)
                continue

            self.bounds = [x, y, w, h]
            print(f"\n  Region: {w}x{h} at ({x},{y})")
            time.sleep(0.5)
            return

    # --- Stage 2 -----------------------------------------------------------

    def _stage2_threshold(self):
        time.sleep(0.3)
        while True:
            cls()
            print("=" * 60)
            print(f"  STAGE 2: THRESHOLD TUNING  [{self.threshold}]")
            print("=" * 60)
            print("[UP/DOWN] Adjust  |  [ENTER] Lock\n")

            f = self.capture_bin()
            print(ascii_preview(f))

            if key_pressed(0x0D):  # ENTER
                time.sleep(0.4)
                return
            if key_pressed(0x26):  # UP
                self.threshold = min(255, self.threshold + 2)
            if key_pressed(0x28):  # DOWN
                self.threshold = max(0, self.threshold - 2)
            time.sleep(0.08)

    # --- Stage 3 -----------------------------------------------------------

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
        Silent tight capture->hash->OCR->store loop for `duration_s` seconds.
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

    def _compute_agreement(self, magic_pixels):
        """
        Run the engine over every stored sample and compare against OCR labels.
        Returns agreement ratio in [0.0, 1.0]. Empty samples -> 0.0.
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

    def _stage3_crucible(self):
        """
        Auto-Training Crucible: OCR and magic_pixels must reach 100% agreement
        over a rolling window of CRUCIBLE_WINDOW frames before advancing.
        """
        time.sleep(0.3)
        agreement_ring = deque(maxlen=CRUCIBLE_WINDOW)
        total_trained = 0

        while True:
            cls()
            agree_count = sum(agreement_ring)
            ring_len = len(agreement_ring)
            pct = int(agree_count / ring_len * 100) if ring_len else 0

            print("=" * 60)
            print("  STAGE 3: THE CRUCIBLE  (100% Agreement Gate)")
            print("=" * 60)
            print(f"\n  Rolling window: {agree_count}/{ring_len}  ({pct}%)")
            print(f"  Patterns trained: {total_trained}")
            print(f"\n  Sweep the tempo fader slowly...")
            print(f"  [TAB] Force-advance (skip gate)  |  Auto-advances at 100%\n")

            # --- single frame capture ---
            f_bin = self.capture_bin()
            spans = isolate_digits(f_bin, num_digits=5)

            # --- OCR reads the frame ---
            ocr_raw = ocr_frame(f_bin)

            # Use dot position to split integer/decimal parts properly
            # Expected format: up to 3 integer digits + "." + 2 decimal digits
            ocr_valid = False
            ocr_clean = ""
            if "." in ocr_raw:
                parts = ocr_raw.split(".")
                if len(parts) == 2:
                    int_part = parts[0].strip()
                    dec_part = parts[1].strip()
                    # pad integer to 3 chars (leading spaces), decimal to 2 chars
                    int_part = int_part.rjust(3)[:3]
                    dec_part = (dec_part + "0")[:2]
                    ocr_clean = int_part + dec_part
                    ocr_valid = len(ocr_clean) == 5 and all(
                        c in " 0123456789" for c in ocr_clean
                    )
            elif ocr_raw.strip().isdigit():
                # no dot found — treat all digits as integer part
                digits_only = ocr_raw.strip()
                if 3 <= len(digits_only) <= 5:
                    ocr_clean = digits_only.rjust(5)[:5]
                    ocr_valid = all(c in " 0123456789" for c in ocr_clean)

            if ocr_valid:
                # --- engine evaluates same frame ---
                grids = []
                for i, (xs, xe) in enumerate(spans):
                    grids.append(slice_digit(f_bin, xs, xe))

                # build current config to test engine
                current_magic = {}
                for pos in range(5):
                    current_magic[str(pos)] = build_magic_pixels(
                        self.patterns[str(pos)]
                    )

                engine_digits = []
                for i, grid in enumerate(grids):
                    if current_magic[str(i)]:
                        char, _ = match_digit(grid, current_magic[str(i)])
                    else:
                        char = "?"
                    engine_digits.append(char)

                engine_str = "".join(engine_digits)
                ocr_str = ocr_clean
                frame_agrees = engine_str == ocr_str

                print(f"  OCR:    [{ocr_str}]")
                print(f"  Engine: [{engine_str}]")
                print(f"  Match:  {'YES' if frame_agrees else 'NO — training...'}")

                if not frame_agrees:
                    # train: add each digit grid under the OCR label
                    for i in range(5):
                        char = ocr_str[i]
                        grid_01 = (grids[i] // 255).astype(np.uint8)
                        if char not in self.patterns[str(i)]:
                            self.patterns[str(i)][char] = []
                        self.patterns[str(i)][char].append(grid_01.tolist())
                        total_trained += 1

                agreement_ring.append(1 if frame_agrees else 0)
            else:
                print(f"  OCR returned invalid: '{ocr_raw}' — skipping frame")

            # --- check exit conditions (after appending current result) ---
            current_len = len(agreement_ring)
            current_agree = sum(agreement_ring)
            if current_len >= CRUCIBLE_WINDOW and current_agree == CRUCIBLE_WINDOW:
                print(f"\n  *** 100% AGREEMENT ACHIEVED — Gate passed! ***")
                time.sleep(1.0)
                break

            if key_pressed(0x09):  # TAB: force advance
                print("\n  [!] Force-advancing past crucible.")
                time.sleep(0.4)
                break

            time.sleep(0.08)

        # build final config from trained patterns
        magic_pixels = {}
        for pos in range(5):
            magic_pixels[str(pos)] = build_magic_pixels(self.patterns[str(pos)])

        return {
            "bounds": self.bounds,
            "threshold": self.threshold,
            "magic_pixels": magic_pixels,
        }

    # --- Stage 4 -----------------------------------------------------------

    def _stage4_audit(self, config):
        """
        Reinforcement Audit: live ASCII preview with manual digit override.
        """
        time.sleep(0.3)
        cursor = 0
        user_override = [None] * 5  # None = accept engine, else forced char
        char_cycle = list(" 0123456789")

        engine = BPMEngine()
        engine.config = config

        while True:
            cls()
            print("=" * 60)
            print("  STAGE 4: REINFORCEMENT AUDIT")
            print("=" * 60)
            print("[LEFT/RIGHT] Select digit  |  [UP/DOWN] Override value")
            print("[TAB] Rebuild engine with overrides  |  [ENTER] Accept & Finish\n")

            # single frame — shared between preview and engine
            f_bin = self.capture_bin()
            spans = isolate_digits(f_bin, num_digits=5)

            # engine evaluates the same frame
            bpm_str, conf, engine_digits = engine.read_bpm_from_frame(f_bin, config)

            # ASCII preview
            print(ascii_preview(f_bin))
            print()

            # digit display
            display = []
            for i in range(5):
                d = user_override[i] if user_override[i] is not None else engine_digits[i]
                marker = f"[{d}]" if i == cursor else f" {d} "
                display.append(marker)
            display.insert(3, ".")
            print(f"  Digits: {''.join(display)}    Engine: {bpm_str} ({int(conf * 100)}%)")

            # key handling
            if key_pressed(0x0D):  # ENTER
                time.sleep(0.4)
                return config
            if key_pressed(0x25):  # LEFT
                cursor = max(0, cursor - 1)
                time.sleep(0.15)
            if key_pressed(0x27):  # RIGHT
                cursor = min(4, cursor + 1)
                time.sleep(0.15)
            if key_pressed(0x26):  # UP
                current = user_override[cursor] or engine_digits[cursor]
                idx = char_cycle.index(current) if current in char_cycle else 0
                user_override[cursor] = char_cycle[(idx + 1) % len(char_cycle)]
                time.sleep(0.15)
            if key_pressed(0x28):  # DOWN
                current = user_override[cursor] or engine_digits[cursor]
                idx = char_cycle.index(current) if current in char_cycle else 0
                user_override[cursor] = char_cycle[(idx - 1) % len(char_cycle)]
                time.sleep(0.15)

            if key_pressed(0x09):  # TAB: rebuild with overrides
                for i in range(5):
                    if user_override[i] is not None:
                        grid = slice_digit(f_bin, spans[i][0], spans[i][1])
                        grid_01 = (grid // 255).astype(np.uint8)
                        char = user_override[i]
                        if char not in self.patterns[str(i)]:
                            self.patterns[str(i)][char] = []
                        self.patterns[str(i)][char].append(grid_01.tolist())

                # rebuild magic_pixels
                magic_pixels = {}
                for pos in range(5):
                    magic_pixels[str(pos)] = build_magic_pixels(
                        self.patterns[str(pos)]
                    )
                config = {
                    "bounds": self.bounds,
                    "threshold": self.threshold,
                    "magic_pixels": magic_pixels,
                }
                engine.config = config
                user_override = [None] * 5
                print("\n  Engine rebuilt with overrides!")
                time.sleep(0.5)

            time.sleep(0.05)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    p = argparse.ArgumentParser(description="BPM Tool v3 — Magic Pixels Engine")
    p.add_argument("--setup", action="store_true", help="Run calibration wizard")
    p.add_argument("--config", default=CONFIG_FILE, help="Config file path")
    p.add_argument("--write-bpm", help="Write BPM value to this file path")
    p.add_argument("--interval", type=int, default=20, help="Polling interval in ms")
    p.add_argument("--max-jump", type=float, default=5.0, help="Max BPM jump filter")
    args = p.parse_args()

    if args.setup:
        BPMWizard().run(args.config)
    else:
        BPMEngine(args.config).run_live(args.write_bpm, args.interval, args.max_jump)
