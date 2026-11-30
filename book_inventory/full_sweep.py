"""Local full-sweep pipeline: YOLO book detection -> spine crops -> Tesseract OCR -> V4 resolver -> claim packet.

Run in the environment containing ultralytics, opencv-python and requests. Tesseract CLI must be installed.
"""
from __future__ import annotations
import argparse, json, os, re, subprocess, sys, time, uuid, html
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

def iso_now():
    return datetime.now(timezone.utc).isoformat()

def write_json(path: Path, value: Any):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)

def extract_and_detect(video: Path, out: Path, model_path: str, interval: float, conf: float,
                       max_width: int, ocr_python: str, progress_path: Path):
    try:
        import cv2
        from ultralytics import YOLO
    except ImportError as exc:
        raise RuntimeError("YOLO environment needs ultralytics and opencv-python. Set FNOL_BOOK_PYTHON to that environment's Python.") from exc
    cap=cv2.VideoCapture(str(video))
    if not cap.isOpened(): raise RuntimeError("Could not open uploaded video.")
    fps=cap.get(cv2.CAP_PROP_FPS) or 30
    frame_count=cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
    duration=frame_count/fps if fps else 0
    model=YOLO(model_path)
    out.mkdir(parents=True,exist_ok=True)
    crops=out/"crops"; crops.mkdir(exist_ok=True)
    records=[]; frames=[]; crop_manifest=[]; frame_index=0; sample_index=0
    next_at=0.0
    try:
        while True:
            ok,frame=cap.read()
            if not ok: break
            ts=frame_index/fps
            frame_index+=1
            if ts+1e-6 < next_at: continue
            next_at=ts+interval
            h,w=frame.shape[:2]
            if w>max_width:
                nh=int(h*max_width/w); frame=cv2.resize(frame,(max_width,nh)); h,w=frame.shape[:2]
            frame_name=f"frame_{sample_index:06d}.jpg"
            frame_path=out/frame_name
            cv2.imwrite(str(frame_path),frame,[cv2.IMWRITE_JPEG_QUALITY,90])
            result=model.predict(frame,conf=conf,verbose=False,classes=[73],device="cpu")[0]
            books=[]
            if result.boxes is not None:
                for j,box in enumerate(result.boxes):
                    xyxy=[float(v) for v in box.xyxy[0].tolist()]
                    x1,y1,x2,y2=xyxy
                    x1=max(0,int(x1));y1=max(0,int(y1));x2=min(w,int(x2));y2=min(h,int(y2))
                    if x2-x1<8 or y2-y1<30: continue
                    crop=frame[y1:y2,x1:x2]
                    crop_name=f"book_{sample_index:06d}_{j:03d}.jpg"
                    crop_path=crops/crop_name
                    cv2.imwrite(str(crop_path),crop,[cv2.IMWRITE_JPEG_QUALITY,95])
                    book_id=f"B{len(records)+1:05d}"
                    crop_ref=f"crops/{crop_name}"
                    record={"book_id":book_id,"image":frame_name,"timestamp_seconds":round(ts,3),
                            "bbox":[x1,y1,x2,y2],"confidence":float(box.conf[0]),
                            "ocr":{"selected_orientation":"0","selected_text":[],"all_orientations":{}},
                            "crop_ref":crop_ref}
                    records.append(record)
                    crop_manifest.append({"book_id":book_id,"crop_ref":crop_ref,"crop_path":str(crop_path)})
                    # OCR runs after all sampled frames have been detected.
                    # Keep the live progress title empty until the OCR batch is complete.
                    books.append({"book_id":book_id,"bbox":[x1/w*1000,y1/h*1000,x2/w*1000,y2/h*1000],
                                  "confidence":float(box.conf[0]),"title":""})
            frames.append({"timestamp_s":round(ts,3),"frame_ref":frame_name,"books":books})
            sample_index+=1
            progress={"status":"processing","duration_s":duration,"frames_processed":sample_index,
                      "frames_total_estimate":int(duration/interval)+1 if duration else None,
                      "detections":len(records),"frames":frames}
            write_json(progress_path,progress)
    finally:
        cap.release()
    crop_manifest_path=out/"crops_manifest.json"
    write_json(crop_manifest_path,crop_manifest)
    ocr_output=out/"ocr_text.json"
    ocr_script=Path(__file__).with_name("paddle_ocr_batch.py")
    ocr_proc=subprocess.run([ocr_python,str(ocr_script),"--manifest",str(crop_manifest_path),"--output",str(ocr_output)],
                            capture_output=True,text=True,cwd=str(Path(__file__).resolve().parents[1]))
    (out/"ocr.log").write_text(ocr_proc.stdout+"\\n"+ocr_proc.stderr,encoding="utf-8")
    if ocr_proc.returncode:
        raise RuntimeError("PaddleOCR batch worker failed; see ocr.log: "+ocr_proc.stderr[-1200:])
    ocr_map=json.loads(ocr_output.read_text(encoding="utf-8"))
    title_by_id={}
    for record in records:
        record["ocr"]=ocr_map.get(record["crop_ref"],record["ocr"])
        selected=record["ocr"].get("selected_text") or []
        title_by_id[record["book_id"]]=" ".join(x.get("text","") for x in selected[:2]).strip()
    for frame in frames:
        for book in frame["books"]:
            book["title"]=title_by_id.get(book["book_id"],"")
    write_json(out/"progress.json",{"status":"resolving","duration_s":duration,"frames_processed":len(frames),
      "detections":len(records),"frames":frames})
    write_json(out/"ocr_results.json",records)
    write_json(out/"manifest.json",{"source_video":video.name,"duration_s":duration,"sampling_interval_s":interval,
                                    "frame_count":sample_index,"detection_count":len(records),"created_at":iso_now()})
    return records,frames,duration

def shutil_which(name):
    import shutil
    return shutil.which(name)

def build_claim_packet(resolved: dict, sweep: dict):
    groups=resolved.get("groups",[])
    books=[]; review=[]
    for idx,g in enumerate(groups,1):
        meta=g.get("metadata_resolution",{}); best=meta.get("best_candidate") or {}
        status=meta.get("status","")
        author_names = best.get("authors") or []
        author_text = ", ".join(str(a).strip() for a in author_names if str(a).strip())
        identified = (
            status in ("strong_work_candidate_edition_unverified", "possible_work_candidate_manual_review")
            and bool(str(best.get("title") or "").strip())
            and bool(author_text)
        )
        pricing=g.get("pricing",{}) or {}
        repl=pricing.get("physical_replacement_price") or {}
        used=pricing.get("used_market_price") or {}
        member_ids=g.get("member_book_ids") or []
        detections=[d for d in resolved.get("detections",[]) if d.get("group_id")==g.get("group_id")]
        first=(detections[0].get("detection") or {}) if detections else {}
        frame_ref=first.get("image","")
        book={
          "id":member_ids[0] if member_ids else f"BOOK-{idx:04d}","shelf":"",
          "position":idx,"frame_ref":frame_ref,
          "status":"identified" if identified else "unidentified",
          "title":best.get("title","") if identified else "",
          "author":author_text if identified else "",
          "edition":(g.get("selected_edition") or {}).get("edition", ""),
          "isbn":(
              (g.get("selected_edition") or {}).get("isbn", "")
              if (g.get("selected_edition") or {}).get("verified") is True else ""
          ),
          "spine_height_cm":None,"spine_thickness_cm":None,
          "id_confidence":float(best.get("match_score",0)) if identified else None,
          "replacement_cost":{"amount":repl.get("price"),"source":repl.get("retailer",""),"url":repl.get("source_url",""),
                              "retrieved_at":repl.get("retrieved_at",""),"converted":False},
          "used_value":{"amount":used.get("price"),"source":used.get("retailer",""),"url":used.get("source_url",""),
                        "retrieved_at":used.get("retrieved_at",""),"condition_assumed":used.get("condition","")}
        }
        # The resolver's work-level ISBN list is not an edition ISBN. Leave it blank.
        if not identified:
            continue
        books.append(book)
        if not g.get("selected_edition") or not g.get("selected_edition",{}).get("verified"):
            review.append({"ref_id":book["id"],"reason":"Exact physical edition and ISBN are unverified."})
        if not repl: review.append({"ref_id":book["id"],"reason":"No verified ISBN-linked replacement price source."})
        if not used: review.append({"ref_id":book["id"],"reason":"No verified used-market offer."})
        if not book["frame_ref"]: review.append({"ref_id":book["id"],"reason":"No supporting frame reference."})
    count=len(books); identified=count
    packet={
      "sweep":{"id":sweep.get("id",""),"captured_at":sweep.get("captured_at",""),"device":sweep.get("device",""),
               "duration_s":sweep.get("duration_s"),"country":sweep.get("country",""),"currency":sweep.get("currency","")},
      "room":{"length_m":None,"width_m":None,"height_m":None,"floor_area_m2":None,"wall_area_m2":None,
              "shelved_wall_area_m2":None,"scale_method":"","confidence":None},
      "books":books,"items":[],
      "totals":{"book_count":count,"books_identified":identified,"books_unidentified":count-identified,
                "shelf_run_m":None, "books_replacement_cost":(sum(x["replacement_cost"]["amount"] for x in books if x["replacement_cost"]["amount"] is not None)
                                          if any(x["replacement_cost"]["amount"] is not None for x in books) else None),
                "books_used_value":(sum(x["used_value"]["amount"] for x in books if x["used_value"]["amount"] is not None)
                                    if any(x["used_value"]["amount"] is not None for x in books) else None),
                "items_replacement_cost_low":0,"items_replacement_cost_high":0,
                "excluded_from_totals":sum(1 for x in books if x["replacement_cost"]["amount"] is None)},
      "review_queue":review
    }
    return packet

def render_html(packet: dict):
    esc=lambda x:html.escape(str(x if x is not None else ""))
    rows=[]
    for b in packet["books"]:
        replacement = b.get("replacement_cost") or {}
        used = b.get("used_value") or {}
        replacement_link = (
            f'<a href="{esc(replacement.get("url"))}" target="_blank" rel="noopener">Source</a>'
            if replacement.get("url") else "—"
        )
        used_link = (
            f'<a href="{esc(used.get("url"))}" target="_blank" rel="noopener">Source</a>'
            if used.get("url") else "—"
        )
        replacement_text = " — ".join(str(x) for x in [
            replacement.get("amount"), replacement.get("source"), replacement.get("retrieved_at")
        ] if x)
        used_text = " — ".join(str(x) for x in [
            used.get("amount"), used.get("source"), used.get("condition_assumed")
        ] if x)
        rows.append(
            "<tr>" + "".join(f"<td>{esc(v)}</td>" for v in [
                b["id"], b["title"], b["author"], b["isbn"]
            ]) +
            f"<td>{esc(replacement_text)}<br>{replacement_link}</td>" +
            f"<td>{esc(used_text)}<br>{used_link}</td>" +
            f"<td>{esc(b['frame_ref'])}</td></tr>"
        )
    room=packet["room"]; totals=packet["totals"]
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Book Shelf Sweep Report</title>
<style>body{{font:15px system-ui;max-width:1100px;margin:36px auto;padding:0 20px;color:#20252b}}h1{{margin-bottom:4px}}.muted{{color:#667085}}.stats{{display:flex;gap:12px;flex-wrap:wrap}}.stat{{border:1px solid #ddd;border-radius:10px;padding:14px;min-width:130px}}table{{width:100%;border-collapse:collapse;margin:18px 0}}th,td{{padding:9px;border-bottom:1px solid #ddd;text-align:left;vertical-align:top}}th{{background:#f4f5f7}}.warn{{color:#9a3412}}@media print{{body{{margin:12mm}}}}</style></head><body>
<h1>Book Shelf Sweep Report</h1><p class="muted">Sweep {esc(packet['sweep']['id'])} · {esc(packet['sweep']['captured_at'])} · {esc(packet['sweep']['duration_s'])} seconds</p>
<div class="stats"><div class="stat"><b>{totals['book_count']}</b><br>Books detected</div><div class="stat"><b>{totals['books_identified']}</b><br>Work identified</div><div class="stat"><b>{totals['books_unidentified']}</b><br>Unidentified</div><div class="stat"><b>{totals['excluded_from_totals']}</b><br>Excluded from replacement total</div></div>
<h2>Identified book inventory</h2><table><thead><tr><th>ID</th><th>Title</th><th>Author</th><th>Verified ISBN</th><th>Replacement price / source</th><th>Used price / source</th><th>Evidence frame</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
<h2>Room measurements</h2><p>Length: {esc(room['length_m'])} m · Width: {esc(room['width_m'])} m · Height: {esc(room['height_m'])} m</p><p>Floor area: {esc(room['floor_area_m2'])} m² · Wall area: {esc(room['wall_area_m2'])} m² · Shelved wall area: {esc(room['shelved_wall_area_m2'])} m²</p>
<h2>Totals</h2><p>Books replacement value: {esc(totals['books_replacement_cost'])} {esc(packet['sweep']['currency'])}; used value: {esc(totals['books_used_value'])} {esc(packet['sweep']['currency'])}</p>
<h2>Review queue ({len(packet['review_queue'])})</h2><ul>{''.join(f"<li><b>{esc(x['ref_id'])}</b>: {esc(x['reason'])}</li>" for x in packet['review_queue'])}</ul>
<p class="muted">Unknown values are intentionally blank. Work identification does not establish the exact physical edition or its value.</p></body></html>"""

def run(args):
    video=Path(args.video).resolve(); out=Path(args.output).resolve(); out.mkdir(parents=True,exist_ok=True)
    records,frames,duration=extract_and_detect(video,out,args.model,args.interval,args.conf,args.max_width,args.ocr_python,out/"progress.json")
    resolver_input=out/"ocr_results.json"
    resolver_output=out/"resolved_inventory_v4.json"
    cmd=[sys.executable,"-m","book_inventory.resolver","--input",str(resolver_input),"--output",str(resolver_output),
         "--country",args.country,"--cache",str(out/"catalogue_cache.json"),
         "--providers",os.getenv("FNOL_BOOK_PROVIDERS","open_library"),
         "--max-queries",os.getenv("FNOL_BOOK_MAX_QUERIES","3")]
    if args.prices_csv:cmd += ["--prices-csv",args.prices_csv]
    if args.edition_csv:cmd += ["--edition-csv",args.edition_csv]
    proc=subprocess.run(cmd,capture_output=True,text=True)
    (out/"resolver.log").write_text(proc.stdout+"\n"+proc.stderr,encoding="utf-8")
    if proc.returncode:
        raise RuntimeError("Metadata resolver failed; see resolver.log: "+proc.stderr[-1000:])
    resolved=json.loads(resolver_output.read_text(encoding="utf-8"))
    manifest=json.loads((out/"manifest.json").read_text())
    packet=build_claim_packet(resolved,{"id":out.name,"captured_at":manifest["created_at"],"device":args.device,
      "duration_s":round(duration,3),"country":args.country,"currency":{"IN":"INR","US":"USD","GB":"GBP","CA":"CAD","AU":"AUD"}.get(args.country,"")})
    write_json(out/"claim_packet.json",packet)
    (out/"report.html").write_text(render_html(packet),encoding="utf-8")
    write_json(out/"progress.json",{"status":"completed","duration_s":duration,"frames_processed":len(frames),
      "detections":len(records),"frames":frames,"claim_packet":"claim_packet.json","report":"report.html"})
    return packet

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--video",required=True);p.add_argument("--output",required=True)
    p.add_argument("--model",default=os.getenv("FNOL_BOOK_MODEL","yolo26n.pt"))
    p.add_argument("--interval",type=float,default=1.0);p.add_argument("--conf",type=float,default=.15)
    p.add_argument("--max-width",type=int,default=1280)
    p.add_argument("--ocr-python",default=os.getenv("FNOL_OCR_PYTHON",sys.executable))
    p.add_argument("--country",default="IN");p.add_argument("--device",default="");p.add_argument("--prices-csv",default="")
    p.add_argument("--edition-csv",default="")
    a=p.parse_args()
    try: run(a)
    except Exception as e:
        out=Path(a.output);out.mkdir(parents=True,exist_ok=True)
        write_json(out/"progress.json",{"status":"failed","error":str(e)})
        print(str(e),file=sys.stderr);raise

if __name__=="__main__":main()
