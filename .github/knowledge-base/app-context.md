# PDF Compare App Knowledge Base

This file is a lightweight reference summary.

Canonical source of truth:

- Product and workflow context: `.github/copilot-instructions.md`
- Python editing rules: `.github/instructions/python-standards.instructions.md`

Use this file only for quick reminders and next-step ideas, not as the primary source of project rules.

## Quick Reminders

- `main.py` starts the application.
- `app/ui.py` owns the PySide6 UI, preview behavior, and export flow.
- `app/pdf_diff.py` owns extraction, diffing, unified diff output, and page reports.
- Preview is the default result tab and uses multi-page side-by-side PDF views.
- Highlighting currently uses PDF text search, not geometric bounding boxes.
- Compare/export/preview state consistency is a correctness requirement.
- PDF safety guards exist for invalid, encrypted, oversized, and malformed inputs.

## Useful Next Areas

- Add UI-level tests around preview behavior and selection-driven navigation.
- Expand regression coverage for compare/export state consistency.