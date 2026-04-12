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
