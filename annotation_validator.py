"""Validate Label Studio book rectangle annotations without calling an LLM."""
from __future__ import annotations
import argparse, json, re
from collections import Counter
from pathlib import Path
from typing import Any


def validate(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("Expected a Label Studio export (top-level array)")
    frames: dict[str, int] = {}
    issues: list[dict[str, Any]] = []
    rotations: list[float] = []
    total = 0
    for task_index, task in enumerate(payload):
        image_ref = str(task.get("data", {}).get("image", ""))
        match = re.search(r"(frame_[^/?]+\.jpg)", image_ref)
        frame = match.group(1) if match else f"task_{task_index}"
        count = 0
        annotations = task.get("annotations", [])
        if not annotations:
            issues.append({"frame_ref": frame, "issue": "no_annotations"})
        for ann in annotations:
            for result in ann.get("result", []):
                if result.get("type") != "rectanglelabels":
                    continue
                value = result.get("value", {})
                labels = value.get("rectanglelabels", [])
                if "book" not in labels:
                    continue
                count += 1
                total += 1
                coords = {key: value.get(key) for key in ("x", "y", "width", "height")}
                bad = []
                for key, number in coords.items():
                    if not isinstance(number, (int, float)):
                        bad.append(f"{key}_not_numeric")
                    elif key in ("width", "height") and number <= 0:
                        bad.append(f"{key}_not_positive")
                    elif key in ("x", "y", "width", "height") and (number < 0 or number > 100):
                        bad.append(f"{key}_outside_0_100")
                rotation = value.get("rotation", 0)
                if not isinstance(rotation, (int, float)):
                    bad.append("rotation_not_numeric")
                else:
                    rotations.append(float(rotation) % 360)
                if bad:
                    issues.append({"frame_ref": frame, "result_id": result.get("id"), "issues": bad, "value": value})
        frames[frame] = frames.get(frame, 0) + count
    return {
        "annotation_file": str(path),
        "frames_annotated": len(frames),
        "book_boxes": total,
        "per_frame_book_box_counts": frames,
        "rotation_degrees": {
            "min": round(min(rotations), 3) if rotations else None,
            "max": round(max(rotations), 3) if rotations else None,
            "non_zero_count": sum(abs(((r + 180) % 360) - 180) > 0.01 for r in rotations),
        },
        "issue_count": len(issues),
        "issues": issues,
        "note": "Structural validation only; it cannot determine whether boxes correctly enclose the real books or whether annotations are semantically complete.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("annotations")
    parser.add_argument("--output", default="artifacts/annotation_validation.json")
    args = parser.parse_args()
    report = validate(Path(args.annotations).expanduser().resolve())
    out = Path(args.output).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "issues"}, indent=2))
    print(f"Full report: {out}")

if __name__ == "__main__":
    main()
