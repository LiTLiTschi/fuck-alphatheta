# BPM v3 — Training Speed & Coverage Design

## Problem

Stage 3 (the Crucible) in `bpm_tool_v3.py` is too slow in practice. The current loop performs a full `cls` + ASCII preview render, OCR, engine rebuild, and engine match on every frame, sleeping between iterations. Waiting for 50 agreeing frames under these conditions takes several minutes of active sweeping, which broke the user's flow.

The magic_pixels algorithm itself is *not* the bottleneck and is **not** being changed in this design. The bottleneck is training orchestration and OCR-driven labeling throughput.

## Goals

1. Drastically reduce wall-clock time to reach a trained engine.
2. Give the user actionable feedback *between* sweeps about what to sweep next.
3. Honor user-defined BPM range so training covers only what matters for their use case.
4. Keep the magic_pixels config format (`bpm_config_v3.json`) unchanged.

## Non-Goals

- Async OCR with a worker thread. Silent-burst + frame dedup is the first pass. Async only revisits this if measurement shows it's still too slow.
- Any change to the magic_pixels algorithm (pixel selection, thresholds, match scoring).
- Changes to Stage 1, Stage 2, Stage 4, or the live production engine.

## Core Model: Silent Burst + Between-Burst Feedback

Stage 3 is restructured from a single long-running loop into an *alternation*:

1. **Silent sweep burst** (default 30s): a tight loop that captures frames, deduplicates via hash, runs OCR on unique frames, parses the BPM, and appends labeled samples to a flat list. **Nothing is printed during the burst.** No `cls`, no previews, no heartbeat. The user sweeps the fader while the program stays silent.

2. **Pause and report**: when the burst timer elapses, the loop breaks. The program then rebuilds magic_pixels from all accumulated samples, computes engine-vs-OCR agreement on stored samples, and prints a dual coverage report with ANSI colors. The user chooses to start another burst, finish, or abort.

3. **Loop until all completion gates pass** (see below), or user explicitly finishes.

Between-burst work can be as expensive as needed — the user is paused. In-burst work must be as cheap as possible — every instruction competes with OCR throughput.

## Speed Mechanics

### Silent Burst Loop

The burst loop performs exactly the following work per iteration:

```
t_start = time.time()
while time.time() - t_start < duration:
    raw = capture_region(...)
    f_bin = binarize(raw, threshold)
    h = frame_hash(f_bin)
    if h == last_hash:
        continue  # no OCR, no store
    last_hash = h
    ocr_raw = ocr_frame(f_bin)
    parsed = parse_ocr_bpm(ocr_raw)  # returns 5-char digit string or None
    if parsed is None:
        continue
    bpm_val = float(parsed[:3].replace(" ", "") + "." + parsed[3:])
    samples.append({
        "grids": [slice_digit(f_bin, xs, xe) for xs, xe in isolate_digits(f_bin)],
        "label": parsed,
        "bpm": bpm_val,
        "bucket": bucket_of(bpm_val, min_bpm, bucket_size),
    })
```

No `print`, no `cls`, no `time.sleep`. The only I/O per iteration is the `mss` screen grab and (on non-duplicate frames) the Tesseract call.

### Frame Deduplication

`frame_hash(f_bin)` uses `hash(f_bin.tobytes())` — Python's built-in hash over the raw byte buffer of the binary frame. Identical frames (fader not moving) short-circuit before OCR. This is the single biggest expected win: when the user pauses the fader, OCR idles completely.

### OCR Parser Promotion

The dot-aware parser currently inlined in the old Stage 3 is promoted to a module-level helper `parse_ocr_bpm(ocr_raw) -> str | None` returning a 5-character digit string (`"12045"` meaning `120.45`) or `None` on parse failure. This keeps the burst loop tight and centralizes the OCR padding logic fixed in the previous review.

### No Per-Frame Engine Rebuild

The burst loop does not evaluate or rebuild the engine. Only the between-burst reporter rebuilds magic_pixels (once) and runs the engine (once per stored sample, in a single batch).

## Coverage Model

### User-Defined BPM Range

At the start of Stage 3, the wizard prompts for:

- `min_bpm` and `max_bpm` (defaults: `60.00` and `200.00`)
- `bucket_size` in BPM (default: `10`)
- `target_per_bucket` (default: `5`)
- `burst_duration_s` (default: `30`)

These govern both the coverage display and the completion gates.

### Expected Digits Per Position

Given `min_bpm` and `max_bpm`, the wizard computes `expected[pos] -> set[str]`: the set of characters that can physically appear at each of the 5 digit positions within the range. For `60.00` to `200.00` this yields:

- `expected[0] = {" ", "1", "2"}` (hundreds — space for 2-digit BPMs, depending on device rendering)
- `expected[1] = {"0".."9"}`
- `expected[2] = {"0".."9"}`
- `expected[3] = {"0".."9"}`
- `expected[4] = {"0".."9"}`

Digit-grid cells outside the expected set are rendered as `·` (unreachable) and do not count toward completion.

### Dual Coverage Display

Between bursts, the reporter prints:

```
============================================================
  CRUCIBLE  —  Burst 2 complete (42s elapsed, 284 samples)
============================================================

BPM Range Coverage  (target 5/bucket):
   60- 69  [####################] 100%
   70- 79  [##############......]  70%
   80- 89  [####................]  20%
   90- 99  [....................]   0%
  100-109  [####################] 100%
  ...
  Ranges fully covered: 8/14

Digit Coverage Grid  (samples per cell; · = unreachable):
         0    1    2    3    4    5    6    7    8    9
  P0:    ·   45    8    ·    ·    ·    ·    ·    ·    ·
  P1:   12    8    3    4    6    5    7    4    5    6
  P2:    7    5    3    4    6    8    2    5    4    6
  P3:    6    4    5    7    3    5    4    6    5    4
  P4:    8    4    6    5    3    7    4    5    6    4
  Expected cells covered: 41/43

Engine vs OCR agreement on stored samples: 87%

[SPACE] Next burst   [ENTER] Finish   [TAB] Abort
```

**Colors** (ANSI escape codes):
- Green: ratio ≥ 1.0 (target fully met)
- Yellow: 0.5 ≤ ratio < 1.0
- Red: ratio < 0.5

Applied per-row to both the BPM bars and per-cell to the digit grid.

### Completion Gates

All three must hold for auto-advance:

1. Every BPM bucket has `≥ target_per_bucket` samples.
2. Every expected `(position, digit)` cell has `≥ target_per_bucket` samples.
3. Engine-vs-OCR agreement on all stored samples is `≥ 99%`.

If the user presses `ENTER` while any gate is unmet, the reporter prints a warning listing the failing gates ("P1 digit '7' has 2/5 samples") and requires a confirmation keypress before advancing to Stage 4. `TAB` aborts Stage 3 entirely and returns control to the outer wizard `run()` loop, which scraps all patterns and restarts from Stage 1 (same behavior as the existing abort path).

## Data Structures

Held on `BPMWizard`:

- `bpm_range: tuple[float, float]`
- `bucket_size: int`
- `target_per_bucket: int`
- `burst_duration_s: int`
- `expected: dict[int, set[str]]`
- `samples: list[dict]` — flat list; each entry:
  - `grids: list[np.ndarray]` — the 5 binary digit slices (already sliced at capture time so the burst doesn't re-walk the frame later)
  - `label: str` — 5-character OCR-derived label
  - `bpm: float` — parsed BPM value
  - `bucket: int` — precomputed bucket index

The bucket index is precomputed at insert time (one integer op) so the between-burst report can partition the sample list cheaply. Everything heavier — BPM histograms, digit grids, engine agreement — is computed at report time, not maintained incrementally during the burst.

## Module-Level Helpers

New helpers added to `bpm_tool_v3.py`:

- `frame_hash(f_bin) -> int` — `hash(f_bin.tobytes())`
- `parse_ocr_bpm(ocr_raw) -> str | None` — dot-aware parser, returns 5-char digit string
- `expected_digits_for_range(min_bpm, max_bpm) -> dict[int, set[str]]`
- `bucket_of(bpm, min_bpm, bucket_size) -> int`
- `colorize(text, ratio) -> str` — ANSI wrap based on 0..∞ ratio
- `render_coverage_report(samples, expected, bpm_range, bucket_size, target, agreement) -> str`

## Replaced Methods on `BPMWizard`

The existing `_stage3_crucible` is replaced by three methods:

- `_stage3_setup()` — prompts for range/bucket/target/burst and computes `expected`.
- `_stage3_burst(duration_s)` — the silent tight loop. Returns the number of new samples added.
- `_stage3_report() -> str` — rebuilds magic_pixels, evaluates agreement, prints the coverage report, and returns one of `"next"`, `"finish"`, `"abort"` based on the user's keypress.

`run()` calls these in a loop:

```
self._stage3_setup()
while True:
    self._stage3_burst(self.burst_duration_s)
    choice = self._stage3_report()
    if choice == "abort":
        return "abort"  # bubbles up; outer run() restarts from Stage 1
    if choice == "finish":
        if self._gates_pass() or self._confirm_incomplete():
            break
    # choice == "next": continue the loop
```

## Config File Format

Unchanged. `bpm_config_v3.json` still contains `{bounds, threshold, magic_pixels}`. The coverage metadata (samples, buckets, expected sets) is ephemeral — it only exists during calibration and is discarded when the wizard saves.

## Explicitly Out of Scope (YAGNI)

- Async OCR worker thread.
- Any change to the magic_pixels pixel-selection or match-scoring algorithm.
- Changes to Stage 1, 2, 4, or the live engine.
- Persisting raw training samples across calibration sessions.
- A GUI — everything stays terminal-based.
