# PDF Compare App Workspace Instructions

This repository is a Python desktop application for comparing the text content of two PDFs.

## Product Context

- Entry point: `main.py`
- UI layer: `app/ui.py` using `PySide6`
- Comparison engine: `app/pdf_diff.py`
- Tests: `tests/test_pdf_diff.py`
- Packaged desktop app: `dist/PDFComparator.exe`

## Current App Capabilities

- Exact line-by-line comparison of two text-layer PDFs
- Optional ignore-blank-lines mode
- Differences table with added, removed, and changed rows
- Per-page report and unified diff
- Export summary to `.txt`
- Side-by-side PDF preview using `QPdfView`
- Preview is the default results tab
- Multi-page preview for both PDFs
- Synchronized vertical scrolling between previews
- Search-based highlight of the selected diff text in each preview
- Desktop packaging with PyInstaller and `assets/app_icon.ico`

## Engineering Standards

- Prefer small, focused edits over broad refactors.
- Preserve existing behavior unless the task explicitly changes it.
- Keep code typed and MyPy-clean.
- Keep imports Ruff-clean.
- Add or update tests when logic changes.
- Avoid introducing dependencies unless the benefit is clear and justified.
- Keep UI changes consistent with the existing PySide6 structure.

## Python Standards

- Use explicit names and straightforward control flow.
- Prefer dataclasses, literals, and narrow types where they improve correctness.
- Raise clear user-facing errors for invalid PDFs or unsafe inputs.
- Validate filesystem inputs before expensive operations.
- Avoid hidden state drift across async UI flows; snapshot values used by background work.
- Keep security and safety guards in place for page count, file size, and extracted text size.

## UI Standards

- Keep the UI responsive by doing PDF comparison work off the main thread.
- Do not block the UI thread with heavy PDF parsing or rendering work.
- Disable user controls when background work must not race with mutable state.
- Prefer reusable helper methods for preview state, styling, and result-state transitions.
- Keep preview as the primary review surface when changing result-navigation behavior.

## Validation Checklist

Run these after meaningful changes:

- `.\\.venv\\Scripts\\python -m ruff check .`
- `.\\.venv\\Scripts\\python -m mypy app`
- `.\\.venv\\Scripts\\python -m pytest -q`

When packaging changes or UI runtime changes are involved, also verify:

- `.\\.venv\\Scripts\\python main.py`
- `.\\.venv\\Scripts\\python -m PyInstaller --name PDFComparator --windowed --onefile --icon assets\\app_icon.ico main.py`

## Security and Reliability Priorities

- Treat malformed, encrypted, oversized, or non-file PDF inputs defensively.
- Preserve preview safety limits as well as extraction safety limits.
- Prefer deterministic, testable behavior over implicit UI magic.
- Flag regressions in compare/export/preview consistency as high severity.