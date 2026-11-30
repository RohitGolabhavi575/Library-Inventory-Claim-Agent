"""Batch PaddleOCR worker for crops created by full_sweep.py."""
from __future__ import annotations
import argparse, json
from pathlib import Path
import cv2

def unpack_prediction(pred):
    raw = getattr(pred, "json", None)
    if callable(raw): raw = raw()
    if raw is None and isinstance(pred, dict): raw = pred
    if isinstance(raw, str):
        try: raw=json.loads(raw)
        except Exception: raw={}
    if isinstance(raw, dict) and "res" in raw and isinstance(raw["res"],dict):
        raw=raw["res"]
    if not isinstance(raw,dict): raw={}
    texts=raw.get("rec_texts") or raw.get("texts") or []
    scores=raw.get("rec_scores") or raw.get("scores") or []
    out=[]
    for i,t in enumerate(texts):
        try: score=float(scores[i]) if i<len(scores) else 0.5
        except Exception: score=0.5
        if str(t).strip(): out.append({"text":str(t).strip(),"confidence":max(0,min(1,score))})
    return out

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--manifest",required=True);ap.add_argument("--output",required=True)
    args=ap.parse_args()
    from paddleocr import PaddleOCR
    ocr=PaddleOCR(lang="en",use_textline_orientation=True)
    manifest=json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    results={}
    for i,entry in enumerate(manifest):
        path=Path(entry["crop_path"])
        image=cv2.imread(str(path))
        if image is None:
            results[entry["crop_ref"]]={"selected_orientation":"0","selected_text":[],"all_orientations":{}}
            continue
        variants={"0":image,"90":cv2.rotate(image,cv2.ROTATE_90_CLOCKWISE),
                  "270":cv2.rotate(image,cv2.ROTATE_90_COUNTERCLOCKWISE)}
        all_orientations={}
        for angle,arr in variants.items():
            try:
                predictions=ocr.predict(input=arr)
                lines=[]
                for pred in predictions or []:
                    lines.extend(unpack_prediction(pred))
                # PaddleOCR can return the same line across several prediction blocks.
                dedup={}
                for line in lines:
                    key=line["text"].strip().lower()
                    if key not in dedup or line["confidence"]>dedup[key]["confidence"]:
                        dedup[key]=line
                all_orientations[angle]=list(dedup.values())
            except Exception as exc:
                all_orientations[angle]=[]
        def quality(lines):
            return sum(max(.05,x["confidence"])*min(len(x["text"]),30) for x in lines)
        selected=max(all_orientations,key=lambda k:quality(all_orientations[k]))
        results[entry["crop_ref"]]={"selected_orientation":selected,
            "selected_text":all_orientations[selected],"all_orientations":all_orientations}
        if (i+1)%10==0:
            print(f"OCR {i+1}/{len(manifest)}",flush=True)
    Path(args.output).write_text(json.dumps(results,indent=2,ensure_ascii=False),encoding="utf-8")

if __name__=="__main__": main()
