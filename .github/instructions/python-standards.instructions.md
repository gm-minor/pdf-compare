---
applyTo: "main.py,app/**/*.py,tests/**/*.py"
description: "Use when editing Python files in this PDF comparator app. Enforces typed Python, PySide6 safety, testing discipline, and repository-specific best practices."
---

When working in Python files for this repository:

- Keep code compatible with the current project style and validation rules.
- Prefer explicit typing, small helpers, and readable control flow.
- Keep Ruff and MyPy clean without suppressing issues unless unavoidable.
- Add or update tests for behavior changes, safety checks, or bug fixes.
- Preserve PDF safety limits unless there is a clear product decision to change them.
- Treat async UI state carefully: snapshot values used by background work and avoid stale-state bugs.
- In `app/ui.py`, keep the preview tab, synchronized scrolling, and compare-state consistency intact unless intentionally redesigning them.
- In `app/pdf_diff.py`, preserve comparison semantics unless the request explicitly changes them.
- Prefer clear user-facing errors over raw exceptions for invalid PDF handling.