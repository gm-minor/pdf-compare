# PDF Content Comparator (Desktop)

A Python desktop app that lets you select two PDF files and compare their text content exactly (text-layer PDFs only).

## Features

- Select PDF A and PDF B from a desktop UI
- Recent file-pair recall and quick A/B swap
- Exact text comparison (line by line)
- Optional `Ignore blank lines` mode (all other matching remains exact)
- Highlighted differences in-app:
  - Added lines (green)
  - Removed lines (red)
  - Changed lines (yellow)
- Strict per-page comparison report tab
- Unified diff view
- Side-by-side multi-page PDF preview as the default result view
- Synchronized preview scrolling between PDFs
- Search-based preview highlighting for selected diff text
- Shared zoom controls for both previews
- Export summary to `.txt`, `.csv`, or `.json`
- Background comparison worker to keep the UI responsive
- Cancel-in-progress support for long comparisons
- Configurable safety limits (max pages, max chars/page, max file size)
- Safety limits for unusually large or malformed PDFs

## Requirements

- Python 3.10+
- Windows, macOS, or Linux

## Install

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Run

```powershell
python main.py
```

## Build a Windows .exe

Install build tooling:

```powershell
pip install -e .[build]
```

Build single-file executable:

```powershell
pyinstaller --name PDFComparator --windowed --onefile --icon assets\app_icon.ico main.py
```

Output executable location:

- `dist/PDFComparator.exe`

## Developer Quality Checks

Install development tooling:

```powershell
pip install -e .[dev]
```

Run tests:

```powershell
pytest -q
```

Run lint checks:

```powershell
ruff check .
```

Run type checks:

```powershell
mypy app
```

## Notes

- This app compares extracted text only; OCR is intentionally not included.
- PDFs without text layers may produce empty or partial results.
