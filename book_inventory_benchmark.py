"""Run a reproducible Gemini book-detection benchmark over extracted video frames.

This is an offline evaluation companion to the reference Live application. It uses
Google Gen AI with the same GOOGLE_API_KEY and a configurable Gemini Flash model,
processes one frame per request, and stores raw structured predictions plus metrics.
It does not modify the source video or the human annotations.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROMPT = """You are a visual inventory examiner. Inspect this single frame from a continuous
camera sweep of bookshelves. Return every distinct physical book whose spine or cover
is visibly present. Do not infer books hidden behind other books. Do not count shelf
labels, signs, posters, reflections, or the same physical book twice in this frame.

For each book return:
- bbox: axis-aligned bounding box [x_min,y_min,x_max,y_max] normalized to 0..1000
  relative to the full image, with origin at top-left.
- title: exact visible title text, or empty string if unreadable/partly occluded.
- author: exact visible author text, or null if unreadable.
- publisher: exact visible publisher text, or null if unreadable.
- spine_readability: one of clear, partial, unreadable.
- orientation: upright, tilted, horizontal, or uncertain.
- confidence: number from 0 to 1 representing confidence that this is a separate book.

Important rules:
1. Count each visible physical book once, even if its spine is tilted.
2. A partially visible book at the image edge still counts if it is clearly a separate book.
3. Do not fabricate missing title or author text. Use an empty string.
4. Do not merge adjacent books into one detection.
5. Boxes should tightly enclose the visible book, not the shelf or neighbouring books.
6. Return valid JSON matching the requested schema, with no prose or markdown.
"""

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "books": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "bbox": {"type": "ARRAY", "items": {"type": "INTEGER"}, "minItems": 4, "maxItems": 4},
                    "title": {"type": "STRING"},
                    "author": {"type": "STRING"},
                    "publisher": {"type": "STRING"},
                    "spine_readability": {"type": "STRING", "enum": ["clear", "partial", "unreadable"]},
                    "orientation": {"type": "STRING", "enum": ["upright", "tilted", "horizontal", "uncertain"]},
                    "confidence": {"type": "NUMBER"},
                },
                "required": ["bbox", "title", "author", "publisher", "spine_readability", "orientation", "confidence"],
            },
        },
        "frame_notes": {"type": "STRING"},
    },
    "required": ["books", "frame_notes"],
}


def load_manifest(path: Path) -> tuple[dict[str, Any], Path]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data.get("frames"), list):
        raise ValueError("Manifest must contain a 'frames' array")
    return data, path.parent


def load_gt_counts(annotation_path: Path | None) -> dict[str, int]:
    if annotation_path is None:
        return {}
    payload = json.loads(annotation_path.read_text(encoding="utf-8"))
    counts: dict[str, int] = {}
    for task in payload if isinstance(payload, list) else []:
        image_ref = str(task.get("data", {}).get("image", ""))
        match = re.search(r"(frame_\d+\.jpg)", image_ref)
        if not match:
            continue
        n = 0
        for annotation in task.get("annotations", []):
            for region in annotation.get("result", []):
                if region.get("type") == "rectanglelabels" and "book" in region.get("value", {}).get("rectanglelabels", []):
                    n += 1
        counts[match.group(1)] = n
    return counts


def _load_project_env() -> None:
    """Load simple KEY=VALUE entries from the project .env without overwriting shell vars."""
    env_path = Path(__file__).resolve().parent / ".env"
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _atomic_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def _load_checkpoint(path: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return rows
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if row.get("frame_ref"):
                rows[row["frame_ref"]] = row
        except json.JSONDecodeError:
            print(f"WARNING: ignoring malformed checkpoint line {line_number}")
    return rows


def _append_checkpoint(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def _classify_error(exc: Exception) -> str:
    message = str(exc).lower()
    if "503" in message or "unavailable" in message or "high demand" in message:
        return "service_unavailable"
    if "429" in message or "resource_exhausted" in message or "rate limit" in message:
        return "rate_limited"
    if "401" in message or "403" in message or "api key" in message or "permission" in message:
        return "authentication_or_permission"
    if "timeout" in message or "deadline" in message:
        return "timeout"
    return "inference_error"


def _retryable(exc: Exception) -> bool:
    return _classify_error(exc) in {"service_unavailable", "rate_limited", "timeout"}


def _selected_frames(frames: list[dict[str, Any]], args: argparse.Namespace) -> list[dict[str, Any]]:
    if args.frame_list:
        requested = {item.strip() for item in Path(args.frame_list).read_text(encoding="utf-8").splitlines() if item.strip() and not item.lstrip().startswith("#")}
        frames = [f for f in frames if f.get("frame_ref") in requested]
        missing = requested - {f.get("frame_ref") for f in frames}
        if missing:
            raise ValueError(f"Frames not found in manifest: {', '.join(sorted(missing))}")
    if args.limit:
        frames = frames[:args.limit]
    return frames


def _build_result(manifest: dict[str, Any], model: str, frame_rows: list[dict[str, Any]]) -> dict[str, Any]:
    successful = [r for r in frame_rows if r.get("status") == "success"]
    annotated = [r for r in successful if r.get("ground_truth_count") is not None]
    errors = [abs(r["count_error"]) for r in annotated]
    latencies = [r["latency_s"] for r in successful if r.get("latency_s") is not None]
    failed = [r for r in frame_rows if r.get("status") != "success"]
    metrics = {
        "frames_selected": len(frame_rows),
        "frames_succeeded": len(successful),
        "frames_failed": len(failed),
        "annotated_frames_evaluated": len(annotated),
        "mean_absolute_count_error": round(sum(errors) / len(errors), 3) if errors else None,
        "exact_count_match_rate": round(sum(e == 0 for e in errors) / len(errors), 4) if errors else None,
        "total_count_bias": sum(r["count_error"] for r in annotated) if annotated else None,
        "mean_latency_s": round(sum(latencies) / len(latencies), 3) if latencies else None,
        "note": "Frame-level count comparison only. It does not measure rotated-box IoU, title/author accuracy, cross-frame deduplication, pricing, room geometry, or end-to-end live latency.",
    }
    return {
        "run_id": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "model": model,
        "source_video": manifest.get("source_video"),
        "source_sha256": manifest.get("source_sha256"),
        "sampling_interval_s": manifest.get("sampling_interval_s"),
        "metrics": metrics,
        "frames": frame_rows,
    }


def run(args: argparse.Namespace) -> dict[str, Any]:
    manifest_path = Path(args.manifest).expanduser().resolve()
    manifest, frame_dir = load_manifest(manifest_path)
    gt_counts = load_gt_counts(Path(args.annotations).expanduser().resolve() if args.annotations else None)
    output_dir = Path(args.output).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_path = output_dir / "frame_checkpoints.jsonl"
    failure_path = output_dir / "failure_log.jsonl"
    prediction_path = output_dir / "gemini_book_predictions.json"

    frames = _selected_frames(manifest["frames"], args)
    existing = _load_checkpoint(checkpoint_path) if args.resume else {}
    if args.retry_failed:
        existing = {k: v for k, v in existing.items() if v.get("status") == "success"}

    pending = [f for f in frames if f["frame_ref"] not in existing]
    print(f"Selected {len(frames)} frame(s); {len(frames) - len(pending)} already checkpointed; {len(pending)} pending.")

    model = args.model or os.getenv("FNOL_VISION_MODEL", "gemini-3.8-flash")
    client = None
    types = None
    if pending:
        _load_project_env()
        try:
            from google import genai
            from google.genai import types as genai_types
        except ImportError as exc:
            raise RuntimeError("Install project requirements first: pip install -r requirements.txt") from exc
        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            raise RuntimeError("GOOGLE_API_KEY is not set in the environment")
        client = genai.Client(api_key=api_key)
        types = genai_types

    for index, entry in enumerate(pending, 1):
        name = entry["frame_ref"]
        image_path = frame_dir / name
        if not image_path.is_file():
            row = {"frame_ref": name, "timestamp_s": entry.get("timestamp_s"), "status": "failed", "error_type": "missing_frame", "error": str(image_path), "ground_truth_count": gt_counts.get(name)}
            existing[name] = row
            _append_checkpoint(checkpoint_path, row)
            _append_checkpoint(failure_path, row)
            print(f"[{index}/{len(pending)}] {name}: missing frame")
            continue

        last_error: Exception | None = None
        for attempt in range(args.max_retries + 1):
            started = time.perf_counter()
            try:
                response = client.models.generate_content(
                    model=model,
                    contents=[PROMPT, types.Part.from_bytes(data=image_path.read_bytes(), mime_type="image/jpeg")],
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=SCHEMA,
                        temperature=0,
                    ),
                )
                elapsed = time.perf_counter() - started
                parsed = json.loads(response.text or "{}")
                books = parsed.get("books", [])
                if not isinstance(books, list):
                    raise ValueError("Response field 'books' is not an array")
                row = {
                    "frame_ref": name,
                    "timestamp_s": entry.get("timestamp_s"),
                    "status": "success",
                    "prediction_count": len(books),
                    "ground_truth_count": gt_counts.get(name),
                    "count_error": (len(books) - gt_counts[name]) if name in gt_counts else None,
                    "latency_s": round(elapsed, 3),
                    "attempts": attempt + 1,
                    "frame_notes": parsed.get("frame_notes", ""),
                    "books": books,
                }
                existing[name] = row
                _append_checkpoint(checkpoint_path, row)
                print(f"[{index}/{len(pending)}] {name}: {len(books)} books, {elapsed:.2f}s (attempt {attempt + 1})")
                last_error = None
                break
            except Exception as exc:
                last_error = exc
                category = _classify_error(exc)
                if attempt < args.max_retries and _retryable(exc):
                    delay = min(args.max_backoff, args.retry_base_delay * (2 ** attempt))
                    print(f"[{index}/{len(pending)}] {name}: {category}; retrying in {delay:.1f}s ({attempt + 1}/{args.max_retries})")
                    time.sleep(delay)
                    continue
                row = {
                    "frame_ref": name,
                    "timestamp_s": entry.get("timestamp_s"),
                    "status": "failed",
                    "ground_truth_count": gt_counts.get(name),
                    "error_type": category,
                    "error": str(exc)[:2000],
                    "attempts": attempt + 1,
                    "latency_s": round(time.perf_counter() - started, 3),
                }
                existing[name] = row
                _append_checkpoint(checkpoint_path, row)
                _append_checkpoint(failure_path, row)
                print(f"[{index}/{len(pending)}] {name}: FAILED ({category}); continuing")
                break
        if args.delay > 0 and index < len(pending):
            time.sleep(args.delay)

    rows = [existing[f["frame_ref"]] for f in frames if f["frame_ref"] in existing]
    result = _build_result(manifest, model, rows)
    _atomic_json(prediction_path, result)
    _atomic_json(output_dir / "benchmark_summary.json", {k: v for k, v in result.items() if k != "frames"})
    print(json.dumps({"predictions": str(prediction_path), "checkpoint": str(checkpoint_path), "failure_log": str(failure_path), "metrics": result["metrics"]}, indent=2))
    return result


def evaluate_saved_predictions(prediction_path: Path, annotation_path: Path, output_path: Path) -> dict[str, Any]:
    """Recompute count-only metrics from saved predictions without making API calls."""
    result = json.loads(prediction_path.read_text(encoding="utf-8"))
    gt = load_gt_counts(annotation_path)
    rows = []
    for row in result.get("frames", []):
        if row.get("status") != "success" or row.get("frame_ref") not in gt:
            continue
        rows.append({"frame_ref": row["frame_ref"], "prediction_count": row.get("prediction_count", len(row.get("books", []))), "ground_truth_count": gt[row["frame_ref"]]})
    errors = [abs(r["prediction_count"] - r["ground_truth_count"]) for r in rows]
    report = {
        "prediction_file": str(prediction_path),
        "annotation_file": str(annotation_path),
        "annotated_frames_evaluated": len(rows),
        "mean_absolute_count_error": round(sum(errors) / len(errors), 3) if errors else None,
        "exact_count_match_rate": round(sum(e == 0 for e in errors) / len(errors), 4) if errors else None,
        "frames": rows,
        "limitations": "Count-only frame-level evaluation. No rotated IoU, identity accuracy, or cross-frame deduplication is calculated.",
    }
    _atomic_json(output_path, report)
    return report

def main() -> None:
    parser = argparse.ArgumentParser(description="Resumable Gemini book-detection benchmark on extracted sweep frames")
    parser.add_argument("--manifest", default="artifacts/development_frames/manifest.json")
    parser.add_argument("--annotations", help="Label Studio export JSON for count-only evaluation")
    parser.add_argument("--output", default="artifacts/book_benchmark")
    parser.add_argument("--model", help="Override FNOL_VISION_MODEL")
    parser.add_argument("--limit", type=int, default=0, help="Process only the first N selected frames; 0 means all")
    parser.add_argument("--frame-list", help="Optional text file containing exact frame filenames, one per line")
    parser.add_argument("--delay", type=float, default=1.0, help="Seconds between frame requests")
    parser.add_argument("--max-retries", type=int, default=2, help="Retries for transient 503/429/timeout failures")
    parser.add_argument("--retry-base-delay", type=float, default=5.0, help="Exponential retry base in seconds")
    parser.add_argument("--max-backoff", type=float, default=30.0, help="Maximum retry wait in seconds")
    parser.add_argument("--resume", action="store_true", help="Reuse successful and failed frame checkpoints; successful frames are never resent")
    parser.add_argument("--retry-failed", action="store_true", help="With --resume, retry failed frames but keep successful checkpoints")
    parser.add_argument("--evaluate-only", action="store_true", help="Recompute count metrics from saved predictions; no API call")
    parser.add_argument("--predictions", help="Saved gemini_book_predictions.json for --evaluate-only")
    parser.add_argument("--evaluation-output", default="artifacts/book_benchmark/offline_evaluation.json")
    args = parser.parse_args()
    if args.max_retries < 0 or args.delay < 0 or args.retry_base_delay < 0 or args.max_backoff < 0:
        parser.error("retry counts and delays must be non-negative")
    if args.evaluate_only:
        if not args.predictions or not args.annotations:
            parser.error("--evaluate-only requires --predictions and --annotations")
        report = evaluate_saved_predictions(Path(args.predictions).resolve(), Path(args.annotations).resolve(), Path(args.evaluation_output).resolve())
        print(json.dumps(report, indent=2))
        return
    run(args)


if __name__ == "__main__":
    main()
