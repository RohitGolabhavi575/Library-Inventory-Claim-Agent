"""Standalone smoke tests; run with python tests/test_video_pipeline_standalone.py."""
import importlib.util
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "video_pipeline.py"
spec = importlib.util.spec_from_file_location("video_pipeline", MODULE_PATH)
video_pipeline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(video_pipeline)


def main():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        print("SKIP: ffmpeg/ffprobe unavailable")
        return
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "sample.mp4"
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
            "-i", "testsrc=size=320x240:rate=10:duration=3", "-pix_fmt", "yuv420p",
            str(source),
        ], check=True)
        result = video_pipeline.extract_frames(source, root / "frames", interval_s=1)
        manifest = json.loads((root / "frames" / "manifest.json").read_text())
        assert result["frame_count"] == 3, result["frame_count"]
        assert manifest["frames"][0]["timestamp_s"] == 0
        assert (root / "frames" / "frame_000002.jpg").is_file()
        assert video_pipeline.probe_video(source)["width"] == 320
    print("PASS: frame extraction, timestamps, manifest and metadata")


if __name__ == "__main__":
    main()
