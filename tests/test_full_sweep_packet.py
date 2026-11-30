import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("full_sweep", ROOT / "book_inventory" / "full_sweep.py")
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)

def sample_resolved():
    candidate = {"title":"Talk Like TED","authors":["Carmine Gallo"],"match_score":0.98}
    group = {
        "group_id":"G0001","member_book_ids":["B00001"],
        "metadata_resolution":{"status":"strong_work_candidate_edition_unverified","best_candidate":candidate},
        "selected_edition":None,
        "pricing":{"physical_replacement_price":None,"used_market_price":None}
    }
    detection = {"book_id":"B00001","group_id":"G0001","detection":{"image":"frame_000000.jpg"}}
    return {"groups":[group],"detections":[detection]}

def test_claim_packet_contract_and_unknowns():
    packet = module.build_claim_packet(sample_resolved(), {
        "id":"test","captured_at":"2026-11-30T12:00:00Z",
        "device":"","duration_s":100.2,"country":"IN","currency":"INR"
    })
    assert set(packet) == {"sweep","room","books","items","totals","review_queue"}
    assert len(packet["books"]) == 1
    assert packet["books"][0]["title"] == "Talk Like TED"
    assert packet["books"][0]["isbn"] == ""
    assert packet["books"][0]["replacement_cost"]["amount"] is None
    assert packet["room"]["floor_area_m2"] is None
    assert packet["totals"]["books_replacement_cost"] is None
    assert packet["totals"]["excluded_from_totals"] == 1
    assert packet["review_queue"]

def test_html_report_is_rendered_from_packet():
    packet = module.build_claim_packet({"groups":[],"detections":[]}, {
        "id":"test","captured_at":"","device":"","duration_s":0,"country":"IN","currency":"INR"
    })
    report = module.render_html(packet)
    assert "<h1>Book Shelf Sweep Report</h1>" in report
    assert "Unknown values are intentionally blank" in report
