# BillFlow Local · Developer README

This file covers repository structure and developer checks. It intentionally excludes the product overview and operator walkthrough; use the documents below for those.

## Documentation

- [Project summary](summary.md): product purpose and boundaries.
- [User instructions](instructions.md): setup, scanning, review, export, and troubleshooting.
- [34-column CSV format notes](FORMAT.md): draft positions, validation rules, and limitations.

## Development

Use the setup steps in [User instructions](instructions.md) to create `.venv` and install dependencies. From the project root, run:

```bat
.venv\Scripts\python.exe -B -m unittest discover -s tests -v
.venv\Scripts\python.exe -B benchmark.py
```

The tests are offline. The synthetic OCR benchmark requires Tesseract with English data; it runs sample images and compares the recognized fields against answer files in `samples/`. Benchmark results can vary with Tesseract version, language data, and image compression; they are not a production accuracy guarantee.

## Code map

- `app.py`, `start_openai.py`: local and paid-mode launchers.
- `backend/service.py`: loopback HTTP service, request routes, and session/origin checks.
- `backend/extract.py`, `backend/grid.py`, `backend/headings.py`, `backend/ruled.py`, `backend/cellscan.py`: image reading, table geometry, and cell extraction.
- `backend/cloud.py`, `backend/vision.py`: OpenAI integration and local Tesseract/image processing.
- `backend/review.py`, `backend/billing.py`, `backend/money.py`, `backend/linecheck.py`, `backend/crosscheck.py`: review flags and arithmetic checks.
- `backend/master.py`, `backend/memory.py`, `backend/packs.py`: product matching, operator-approved correction memory, and explicit pack rules.
- `backend/pharmabytes.py`, `backend/reference.py`, `backend/recheck.py`: provisional CSV generation, offline format inspection, and saved-scan rechecks.
- `frontend/`: browser interface.
- `tests/`: offline regression suite.
- `samples/`: fictional test and demo data only.

## Legacy updater

`update_billflow_149.py` is a standalone migration helper for older BillFlow Local 1.4.3–1.4.8 folders. It is not needed to run the current application. Close BillFlow and review the updater's instructions before using it on an older copy.
