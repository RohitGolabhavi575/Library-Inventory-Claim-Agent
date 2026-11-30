# Submission update (V3)

Built on top of the supplied V2 project. Existing live camera and recorded-video UI
were retained.

## Added

- Per-frame JSONL checkpoints with immediate flush/fsync.
- Resume mode that skips previously successful frames.
- Optional retry of failed frames only (`--resume --retry-failed`).
- Bounded exponential-backoff retries for transient 503, 429 and timeout errors.
- Failure log with frame reference, error category, message and attempts.
- Exact frame selection (`--frame-list`) and smoke-test limit (`--limit`).
- Offline count-metric recomputation from saved predictions (`--evaluate-only`).
- Label Studio annotation structural validator.
- Bundled reviewed annotation export and three-frame smoke-test list.
- Tests for checkpointing, error classification, offline evaluation and annotation validation.

## Validation performed in the packaging environment

- `python -m compileall -q .`: passed.
- Focused benchmark/annotation tests: 5 passed.
- Full existing test discovery was attempted. Three pre-existing application test modules
  could not import because Google ADK / Google Gen AI dependencies are not installed in
  this packaging environment. This is an environment/dependency limitation; those tests
  are not reported as passing.

## Known limitations

- No live Gemini benchmark was run during this packaging step; provider availability is
  intermittent and no inference result is fabricated.
- Count-only frame evaluation is implemented. Rotated IoU, title/author accuracy,
  cross-frame deduplication, pricing, room measurement and final claim packet validation
  remain future work.

## Book shelf full-sweep workflow

- Replaced the generic opening prompt with bookshelf capture/upload instructions.
- Added backend upload/job/status endpoints for recorded shelf sweeps.
- Added local YOLO COCO book-class inference, per-detection spine crops, PaddleOCR multi-orientation batch recognition, and V4 catalogue resolution.
- Added live progress polling and timestamp-aligned detection overlays during recorded-video playback.
- Added contract-shaped `claim_packet.json` and HTML report generation, with unknown edition, ISBN, price, room and geometry fields left empty/null and routed to review.
- Added environment separation for the existing YOLO and PaddleOCR virtual environments.
