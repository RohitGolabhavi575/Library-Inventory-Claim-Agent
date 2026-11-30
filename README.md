# Library Inventory Claim Agent

An experimental AI-powered insurance contents inventory system that uses video, computer vision, OCR, and language models to inspect book collections and generate structured inventory evidence for insurance claims.

The project explores how a claimant could record a continuous video sweep of a room or bookshelf and use an AI pipeline to identify visible books, resolve bibliographic information, associate market-price evidence, and prepare a reviewable claim packet.

> **Project status: Experimental / Proof of Concept**
>
> This is an engineering prototype, not a production-ready insurance assessment system. Identification, valuation, and room measurements require validation and, in some cases, human review.

---

## 1. Problem Statement

Preparing an insurance contents claim for a large home library is a tedious manual process.

A claimant may need to:

- Inventory hundreds of books.
- Identify titles, authors, publishers, and editions.
- Determine replacement and used-market values.
- Document evidence supporting each valuation.
- Account for other contents in the room.
- Estimate room dimensions and surface areas.

Manual inventory is time-consuming, while conventional image recognition alone is insufficient for reliable book identification and valuation.

This project explores an AI-assisted workflow that converts recorded visual evidence into a structured, reviewable inventory.

## 2. Project Objectives

The prototype focuses on the following capabilities:

1. **Video-based inspection:** Process a recorded camera sweep and extract representative frames.
2. **Book detection:** Detect visible books and identify candidate book regions.
3. **Spine text extraction:** Apply OCR to book-spine crops to extract visible text.
4. **Bibliographic resolution:** Match extracted text against external bibliographic sources to identify likely books and editions.
5. **Price resolution:** Associate eligible physical-book price evidence with verified editions.
6. **Claim packet generation:** Produce structured inventory data and a human-readable report.
7. **Evidence traceability:** Retain frame references and source information so results can be reviewed.

The system is designed to preserve uncertainty rather than invent information when the available visual evidence is insufficient.

## 3. High-Level Architecture

The pipeline is organized into the following stages:

```text
                Recorded Video
                      |
                      v
              Video Frame Extraction
                      |
                      v
                Book Detection
                      |
                      v
              Bounding Box Cropping
                      |
                      v
                 OCR Processing
                      |
                      v
          Bibliographic Candidate Search
                      |
                      v
             Edition Verification
                      |
                      v
               Price Resolution
                      |
                      v
             Claim Packet Generation
                      |
             +--------+--------+
             |                 |
             v                 v
       claim_packet.json   Human-readable
                            HTML report
```

### Processing stages

| Stage | Responsibility |
|---|---|
| Video processing | Extract frames at configurable time intervals |
| Object detection | Locate visible book regions in frames |
| OCR | Extract text from detected spine regions |
| Bibliographic resolution | Retrieve and rank candidate books and editions |
| Edition verification | Associate a confirmed edition with its ISBN where evidence supports it |
| Price resolution | Match eligible physical-book offers to verified editions |
| Reporting | Generate structured inventory data and a reviewable report |

## 4. Technology Stack

| Component | Technology |
|---|---|
| Programming language | Python |
| Object detection | Ultralytics YOLO |
| Image processing | OpenCV |
| OCR | PaddleOCR |
| Bibliographic lookup | Open Library, Google Books |
| Backend | FastAPI |
| Application server | Uvicorn |
| AI interaction | Google ADK / Gemini |
| Frontend | HTML, CSS, JavaScript |
| Video processing | OpenCV / Python video pipeline |

The system combines deterministic processing with model-assisted interpretation. Totals and structured output should be computed in application code rather than delegated to an LLM.

## 5. Repository Structure

The repository contains the application and supporting inventory-processing components.

```text
Library-Inventory-Claim-Agent/
│
├── book_inventory/
│   ├── full_sweep.py
│   ├── resolver.py
│   └── ...
│
├── live_demo/
│   ├── server.py
│   ├── index.html
│   ├── app.js
│   └── styles.css
│
├── artifacts/
│   └── development_frames/
│
├── books_groundtruth.json
├── prices.csv
├── verified_editions.csv
├── video_pipeline.py
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

*The tree is representative. Update it if the final repository layout differs.*

## 6. Setup and Installation

### Prerequisites

- Python 3.12
- Git
- FFmpeg (if required by your video-processing environment)
- A Google Gemini API key for the live AI interaction components
- Sufficient disk space and memory for video and model processing

### Clone the repository

```bash
git clone https://github.com/RohitGolabhavi575/Library-Inventory-Claim-Agent.git

cd Library-Inventory-Claim-Agent
```

### Create a virtual environment

Using Python 3.12:

```bash
python3.12 -m venv .venv
```

Activate it:

**Linux / WSL**

```bash
source .venv/bin/activate
```

**Windows PowerShell**

```powershell
.venv\Scripts\Activate.ps1
```

### Install dependencies

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Some computer-vision dependencies may require additional system packages or model downloads on first execution.

### Configure environment variables

Create a `.env` file in the project root and populate the required credentials.

Example:

```env
GEMINI_API_KEY=your_gemini_api_key
```

Use `.env.example` as the reference for the actual environment variables required by the application.

**Never commit `.env`, API keys, or other credentials to Git.**

## 7. Running the Application

### Start the live demo server

From the project root:

```bash
python -m uvicorn live_demo.server:app \
    --host 127.0.0.1 \
    --port 4177 \
    --no-proxy-headers
```

Open the application in your browser:

```text
http://127.0.0.1:4177
```

The live demo provides the application interface for interacting with the inspection workflow.

### Recorded video processing

The project also supports an offline development workflow for processing recorded footage.

Example frame extraction:

```bash
python video_pipeline.py /path/to/recording.mp4 \
    --output artifacts/development_frames \
    --interval 1.0
```

This extracts representative frames at one-second intervals and stores the corresponding manifest and frame artifacts.

The extracted frames can then be used for annotation, debugging, and downstream pipeline evaluation.

> The exact command for the full inventory pipeline depends on the arguments supported by the current `full_sweep.py` implementation. Run its help command before using it:
>
> ```bash
> python book_inventory/full_sweep.py --help
> ```

## 8. Dataset and Evaluation

The project uses recorded bookshelf footage and manually prepared ground-truth data to evaluate the inventory pipeline.

### Development data

- Recorded footage of two bookshelf sections in a retail bookstore.
- More than 100 visible books across the recorded shelves.
- Extracted video frames and a frame manifest.
- A manually prepared book ground-truth file.
- Edition verification data and a local price reference CSV.

### Ground truth

`books_groundtruth.json` contains manually collected reference information for selected books.

The ground truth is intended for evaluation. It must not be supplied to the inference pipeline as an input when measuring identification performance.

### Evaluation dimensions

The important evaluation metrics include:

| Metric | Evaluation objective |
|---|---|
| Book detection | Measure how many visible books are detected |
| Inventory count | Compare predicted book count against ground truth |
| Title identification | Measure identification accuracy for legible spines |
| False identification | Track confidently incorrect book matches |
| Edition resolution | Verify whether the correct edition was identified |
| Price accuracy | Compare retrieved prices with reference values |
| Evidence traceability | Confirm that each result can be linked to its source frame and price evidence |

A second recording of the same shelf can help evaluate robustness to camera movement and capture conditions. It does not, by itself, establish generalization to unseen shelves.

## 9. Valuation and Evidence Principles

Price resolution is treated as a separate step from bibliographic identification.

The system should distinguish between:

- A bibliographic candidate.
- A verified edition.
- A physical replacement-price offer.
- A used-market valuation.
- An unresolved valuation requiring review.

A bibliographic record is not proof of a market price.

Likewise, an ebook listing must not be treated as a physical-book replacement offer.

Where available, price records should retain:

- ISBN or edition association.
- Retailer or source name.
- Source URL.
- Currency.
- Retrieval date.
- Condition or offer type.

If an eligible price cannot be established, the system should preserve that uncertainty instead of inventing a value.

## 10. Current Limitations

This is a proof of concept, and several challenges remain.

### Visual identification

- Book spines may be partially hidden, tilted, blurred, or poorly illuminated.
- Similar titles and editions can produce ambiguous OCR results.
- Thin books and tightly packed shelves are difficult to detect reliably.
- ISBNs are generally not visible on book spines; they often require a separate bibliographic resolution step.

### Edition and price verification

- A correct title does not guarantee a correct edition.
- Bibliographic APIs do not necessarily provide reliable local market prices.
- Used-market prices require separate evidence.
- Currency, country, condition, and availability affect valuation.

### Room inventory and geometry

- Retail bookstore footage is useful for book detection but is not a substitute for a complete residential-room recording.
- Reliable floor and wall measurements require suitable geometric evidence and calibration.
- Non-book object inventory and room-area estimation need independent validation.

### Operational constraints

- Large video uploads can be affected by browser, server, or tunnelling limits.
- Live model availability and latency can vary.
- Processing time and resource consumption depend on video length, resolution, and model configuration.

## 11. Future Work

Potential next steps include:

1. Improve book detection for rotated, stacked, and partially occluded books.
2. Introduce multi-frame tracking and duplicate suppression to avoid counting the same book repeatedly.
3. Improve OCR using perspective correction and image enhancement.
4. Strengthen edition matching using title, author, publisher, and ISBN evidence.
5. Integrate reliable country-specific physical-book price sources.
6. Add a structured human-review workflow for uncertain identifications and valuations.
7. Evaluate non-book object detection and classification.
8. Develop a calibrated room-geometry pipeline for floor and wall measurements.
9. Evaluate performance on unseen shelves and residential environments.
10. Produce a reproducible benchmark with documented ground truth and failure cases.

## 12. Engineering Principles

The project follows a few important principles:

- **Evidence over assumptions:** Do not claim an identification or valuation without supporting evidence.
- **Uncertainty is a valid output:** Unknown items should remain unknown rather than being confidently guessed.
- **Separate identification from valuation:** A detected book, a verified edition, and a market price are different things.
- **Deterministic calculations:** Counts, dimensions, and monetary totals should be calculated in code.
- **Traceability:** Results should retain references to the visual and external evidence used to generate them.
- **Human review:** Ambiguous or high-impact results should be reviewable before being used in a claim.

## 13. Disclaimer

This repository is an experimental engineering project developed for learning and evaluation purposes.

It does not provide professional insurance advice, certified valuations, or guaranteed object identification. Outputs should be independently reviewed before being used for an actual insurance claim.

## 14. Author

**Rohit Golabhavi**

GitHub: [@RohitGolabhavi575](https://github.com/RohitGolabhavi575)

Repository: [Library Inventory Claim Agent](https://github.com/RohitGolabhavi575/Library-Inventory-Claim-Agent)

## 15. Some stills of prototype
<img width="960" height="540" alt="Screenshot 2026-12-01 004449" src="https://github.com/user-attachments/assets/8201e693-ab6d-4da3-be2b-1a402ff1e1b3" />
<img width="960" height="540" alt="Screenshot 2026-12-01 004505" src="https://github.com/user-attachments/assets/57490f08-f518-4909-97f8-264f2a8cbe9a" />
<img width="960" height="540" alt="Screenshot 2026-12-01 004530" src="https://github.com/user-attachments/assets/343b2e6f-f1c2-4b73-9bd0-edc03d73bd60" />
<img width="960" height="540" alt="Screenshot 2026-12-01 004002" src="https://github.com/user-attachments/assets/8fea2bc1-02c6-4c00-9a44-a8d158b573ec" />

