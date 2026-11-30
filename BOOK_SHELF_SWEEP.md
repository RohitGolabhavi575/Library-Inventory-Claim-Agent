# Book Shelf Inventory Sweep — integrated prototype

This is a local prototype layered onto the reference application. The opening asks the user to point at a bookshelf or upload a shelf recording. The recorded-video workflow uploads the clip to the local backend, processes it frame-by-frame with YOLO (COCO `book`, class 73), crops detected spines, runs Tesseract OCR in 0/90/270-degree orientations, then runs the V4 metadata resolver. The browser polls progress and overlays detections at matching video timestamps. When processing finishes it creates:

- `artifacts/sweeps/<job-id>/claim_packet.json`
- `artifacts/sweeps/<job-id>/report.html`
- frame images, crops, OCR input, resolver output, progress and logs

## Environment

The web server environment needs the reference app dependencies plus `python-multipart`.

The sweep worker environment must contain:
- `ultralytics`
- `opencv-python`
- `requests`

Tesseract OCR must be installed as a system executable (`tesseract` on PATH).

The worker can be the same environment as the server. If YOLO is installed in a separate environment, set `FNOL_BOOK_PYTHON` in `.env` to its absolute interpreter path, e.g.:

```bash
FNOL_BOOK_PYTHON=/home/USER/projects/your-project/.yolo_venv/bin/python
FNOL_BOOK_MODEL=yolo26n.pt
FNOL_BOOK_INTERVAL=1.0
FNOL_BOOK_CONF=0.15
FNOL_BOOK_PROVIDERS=open_library
FNOL_BOOK_MAX_QUERIES=3
```

The V4 resolver is included under `book_inventory/resolver.py`. The full sweep script is `book_inventory/full_sweep.py`.

## Run

```bash
pip install -r requirements.txt
# Ensure FNOL_BOOK_PYTHON points to the YOLO environment if it differs.
python -m uvicorn live_demo.server:app --host 127.0.0.1 --port 4177 --no-proxy-headers
```

Open the app, create a session, choose **Upload sweep**, and select an MP4/MOV/WebM recording (up to 500 MiB; the upload route has a dedicated request-size allowance). Upload completes before playback begins; the backend then processes sampled frames while the video plays. Progress and detections are polled from the local backend.

## Optional sourced pricing

Pricing remains deliberately evidence-gated. To populate offers, supply two CSVs and configure their paths in `.env`:

- `FNOL_BOOK_EDITIONS_CSV`: human-verified `book_id,isbn,format,publisher,edition,verified,notes`
- `FNOL_BOOK_PRICES_CSV`: ISBN-linked retailer rows: `isbn,price,currency,condition,country,retailer,source_url,retrieved_at`

A V4 work-level ISBN list is **not** an exact physical edition. The packet leaves ISBN, edition and pricing blank unless a verified edition/offer exists. Do not put fabricated or placeholder offers in these CSVs.

## Scope and known limitations

- Current detector is generic COCO YOLO `book`, not a spine-specific model. It may miss narrow spines, duplicate detections, and false-positive book-like objects.
- OCR is crop-based and tries three orientations. OCR text is evidence, not ground truth.
- V4 cross-detection grouping is heuristic; same-frame adjacent copies are intentionally not merged unless overlap is high.
- Google Books is disabled by default because this candidate environment previously returned repeated HTTP 429 rate limits. Set `FNOL_BOOK_PROVIDERS=open_library,google_books` to re-enable it, but expect rate-limit failures to be logged. The first version does not measure physical spine dimensions, room geometry, shelf run, or non-book contents. Those values remain null/empty and are flagged for review.
- The packet's book count is the V4 physical-track count, not a guaranteed exact inventory count.
- Metadata requests depend on Open Library/Google Books availability; Google Books 429 errors are recorded without discarding Open Library candidates.
- This is a demonstration prototype, not an insurer-ready valuation system.

## Output contract

`claim_packet.json` contains `sweep`, `room`, `books`, `items`, `totals`, and `review_queue`. Unknown numeric fields are JSON `null`; unknown text fields are empty strings. The HTML report is rendered from the same packet object.
