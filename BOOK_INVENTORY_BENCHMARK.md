# Book inventory benchmark mode

This repository's original Live app is an insurance FNOL conversation demo. Its
camera path streams JPEG frames to Gemini Live, but it does not create a validated,
item-level book inventory. Do not treat a conversational description as a count.

`book_inventory_benchmark.py` is a reproducible offline benchmark companion. It
uses the same `GOOGLE_API_KEY`, defaults to the repository's Gemini Flash model
(`gemini-3.8-flash`), and sends extracted frames individually with a strict JSON
schema. It records per-frame book detections, readable spine text, confidence,
latency, source frame, and timestamp. It does not alter the source recording.

## Run

```bash
# 1. Extract frames from the clean sweep
python video_pipeline.py /path/to/clean_sweep.mp4 \
  --output artifacts/evaluation_frames --interval 1.0

# 2. Run Gemini on all extracted frames
python book_inventory_benchmark.py \
  --manifest artifacts/evaluation_frames/manifest.json \
  --output artifacts/book_benchmark

# 3. Optional: compare per-frame counts on frames with Label Studio annotations
python book_inventory_benchmark.py \
  --manifest artifacts/development_frames/manifest.json \
  --annotations /path/to/book_annotations_rotated.json \
  --output artifacts/development_benchmark
```

Install dependencies in the active project environment with `pip install -r
requirements.txt`; set `GOOGLE_API_KEY` in the environment (or export it after
loading the project's `.env`). `FNOL_VISION_MODEL` can override the model.

## Interpretation and limitations

- The annotation comparison currently reports **count-only** metrics on frames
  present in the Label Studio export. It does not claim box-IoU, book identity,
  title accuracy, or cross-frame unique-book accuracy.
- Gemini's own annotations are not independent ground truth. Manually review a
  held-out subset before making accuracy claims.
- Each frame is an independent request. This is a repeatable visual benchmark,
  not a production multi-frame tracker and not the Live WebSocket latency.
- Repeated books across frames are expected. Do not sum frame counts to obtain
  unique inventory count; cross-frame tracking/deduplication is a separate stage.
- Price, edition resolution, physical dimensions, room geometry, and non-book
  contents are outside this benchmark.

## Resumable runs and offline evaluation (updated)

The benchmark runner now checkpoints each frame immediately to `frame_checkpoints.jsonl`.
A successful frame is not submitted again when `--resume` is used. Failed frames are
written to `failure_log.jsonl`; transient 503/429/timeout failures receive bounded
exponential-backoff retries. Other failures are recorded and the run continues.

### Smoke test only three frames

```bash
python book_inventory_benchmark.py \
  --manifest artifacts/development_frames/manifest.json \
  --annotations evaluation/book_annotations_rotated.json \
  --output artifacts/smoke_benchmark \
  --limit 3 --max-retries 1 --delay 1
```

### Select exact frames

Create a text file with one manifest filename per line (comments beginning with `#`
are ignored), then run:

```bash
python book_inventory_benchmark.py \
  --manifest artifacts/development_frames/manifest.json \
  --annotations evaluation/book_annotations_rotated.json \
  --frame-list evaluation/smoke_frames.txt \
  --output artifacts/smoke_benchmark
```

### Resume after interruption

```bash
python book_inventory_benchmark.py \
  --manifest artifacts/development_frames/manifest.json \
  --annotations evaluation/book_annotations_rotated.json \
  --output artifacts/full_benchmark --resume
```

This reuses successful and failed checkpoints. To retry only failed frames while
retaining successful ones, add `--retry-failed`:

```bash
python book_inventory_benchmark.py \
  --manifest artifacts/development_frames/manifest.json \
  --annotations evaluation/book_annotations_rotated.json \
  --output artifacts/full_benchmark --resume --retry-failed
```

The runner is deliberately sequential by default. Avoid increasing concurrency to
work around provider overload; it can worsen rate pressure. Retry limits are bounded.

### Evaluate saved predictions without Gemini

```bash
python book_inventory_benchmark.py --evaluate-only \
  --predictions artifacts/full_benchmark/gemini_book_predictions.json \
  --annotations evaluation/book_annotations_rotated.json \
  --evaluation-output artifacts/full_benchmark/offline_evaluation.json
```

### Validate annotation structure without Gemini

```bash
python annotation_validator.py evaluation/book_annotations_rotated.json \
  --output artifacts/annotation_validation.json
```

The validator checks Label Studio structure, numeric geometry fields, positive box
sizes, coordinate ranges, and rotation metadata. It cannot verify visual correctness.

### Output and metric boundaries

- `frame_checkpoints.jsonl`: append-only per-frame checkpoint records.
- `failure_log.jsonl`: append-only inference failures with error category and details.
- `gemini_book_predictions.json`: consolidated result for the selected frames.
- `benchmark_summary.json`: aggregate status and count-only metrics.
- `offline_evaluation.json`: count metrics recomputed from saved predictions and labels.

Only successful frames with matching annotations contribute to count metrics. These
are frame-level counts, not unique-book inventory counts. The benchmark does not
currently calculate rotated IoU, title/author accuracy, cross-frame identity matching,
pricing accuracy, room geometry accuracy, or complete claim-packet accuracy.
