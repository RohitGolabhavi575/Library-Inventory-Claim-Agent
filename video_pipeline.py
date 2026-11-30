"""Deterministic video ingestion utilities for offline development and evaluation.

Requires ffmpeg and ffprobe on PATH. Does not call an LLM and never alters the
source video. Frames are timestamped so later predictions can cite evidence.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _run(command: list[str]) -> str:
    result = subprocess.run(command, check=True, capture_output=True, text=True)
    return result.stdout


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def probe_video(video: Path) -> dict[str, Any]:
    raw = _run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate",
        "-of", "json", str(video),
    ])
    data = json.loads(raw)
    streams = data.get("streams", [])
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    return {
        "duration_s": float(data.get("format", {}).get("duration", 0)),
        "size_bytes": int(data.get("format", {}).get("size", 0)),
        "codec": video_stream.get("codec_name"),
        "width": video_stream.get("width"),
        "height": video_stream.get("height"),
        "frame_rate": video_stream.get("r_frame_rate"),
    }


def extract_frames(
    video_path: str | Path,
    output_dir: str | Path,
    interval_s: float = 1.0,
    max_width: int = 1280,
    jpeg_quality: int = 2,
) -> dict[str, Any]:
    """Extract one frame every interval_s seconds and write a timestamp manifest."""
    video = Path(video_path).expanduser().resolve()
    output = Path(output_dir).expanduser().resolve()
    if not video.is_file():
        raise FileNotFoundError(f"Video not found: {video}")
    if interval_s <= 0:
        raise ValueError("interval_s must be greater than zero")
    if max_width < 1:
        raise ValueError("max_width must be positive")
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise RuntimeError("ffmpeg and ffprobe must both be installed and available on PATH")

    output.mkdir(parents=True, exist_ok=True)
    existing_frames = list(output.glob("frame_*.jpg"))
    if existing_frames:
        raise FileExistsError(
            f"Output directory already contains {len(existing_frames)} frame(s): {output}. "
            "Choose a fresh output directory or remove the old extracted frames first."
        )
    metadata = probe_video(video)
    pattern = output / "frame_%06d.jpg"
    vf = f"fps=1/{interval_s},scale='min({max_width},iw)':-2"
    _run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(video),
        "-vf", vf, "-q:v", str(jpeg_quality), "-start_number", "0",
        str(pattern),
    ])

    frames = sorted(output.glob("frame_*.jpg"))
    manifest_frames = []
    seen_hashes: set[str] = set()
    for index, frame in enumerate(frames):
        digest = _sha256_file(frame)
        timestamp = index * interval_s
        manifest_frames.append({
            "frame_ref": frame.name,
            "timestamp_s": round(timestamp, 3),
            "sha256": digest,
            "exact_duplicate": digest in seen_hashes,
        })
        seen_hashes.add(digest)

    manifest = {
        "source_video": video.name,
        "source_sha256": _sha256_file(video),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "sampling_interval_s": interval_s,
        "metadata": metadata,
        "frame_count": len(frames),
        "frames": manifest_frames,
    }
    manifest_path = output / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return {"manifest_path": str(manifest_path), **manifest}


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract timestamped frames from a recorded sweep")
    parser.add_argument("video", help="Path to source video")
    parser.add_argument("--output", default="artifacts/frames", help="Output directory")
    parser.add_argument("--interval", type=float, default=1.0, help="Seconds between frames (default: 1)")
    parser.add_argument("--max-width", type=int, default=1280)
    args = parser.parse_args()
    result = extract_frames(args.video, args.output, args.interval, args.max_width)
    print(json.dumps({k: v for k, v in result.items() if k != "frames"}, indent=2))


if __name__ == "__main__":
    main()
