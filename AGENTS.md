# Recommended Agents for This Project

This repository defines custom agents to speed up feature delivery, quality improvement, and code review for the PDF comparator app.

## Always-On Context

- Workspace instructions: `.github/copilot-instructions.md`
- Python file standards: `.github/instructions/python-standards.instructions.md`

The workspace instructions and file-scoped instructions above are the canonical context sources for agents.
The knowledge base below is reference material only and should not be treated as the primary source of truth.

## Reference Context

- Repository knowledge base: `.github/knowledge-base/app-context.md`

## Agents

- `feature-implementer`: Build or modify app behavior safely and validate with tests/checks.
- `quality-hardener`: Reduce technical debt, improve typing/lint/test coverage, and stabilize behavior.
- `code-reviewer`: Perform risk-first code reviews focused on bugs, regressions, and missing tests.
- `release-packager`: Rebuild and validate the Windows EXE with icon and packaging checks.
- `ui-regression-tester`: Improve and validate preview/UI behavior, state consistency, and interaction quality.

## Suggested Use

1. Use `feature-implementer` when adding UI features or PDF comparison behavior.
2. Use `quality-hardener` after a feature lands or before release.
3. Use `code-reviewer` before merging.
4. Use `release-packager` when rebuilding or shipping the `.exe`.
5. Use `ui-regression-tester` when preview, navigation, scrolling, highlighting, or other UI behavior changes.

## Current Product Scope

- Desktop PDF text comparison app using PySide6
- Exact text diffing with optional blank-line ignore mode
- Differences table, per-page report, and unified diff
- Multi-page side-by-side PDF preview with synchronized scrolling
- Preview-based navigation from selected differences
- Search-based preview highlighting for selected diff text
- Export summary to text file
- Windows packaging with PyInstaller and a custom icon

## Python and Review Expectations

- Keep Ruff, MyPy, and pytest green after meaningful changes.
- Preserve safety checks for file size, page count, extracted text size, and invalid PDF handling.
- Treat compare/export/preview path consistency as a correctness requirement.
- Prefer focused patches and explicit typed code.

## Project Commands

- Setup: `python -m venv .venv`
- Runtime deps: `.\\.venv\\Scripts\\python -m pip install -r requirements.txt`
- Dev deps: `.\\.venv\\Scripts\\python -m pip install -e .[dev]`
- Tests: `.\\.venv\\Scripts\\python -m pytest -q`
- Lint: `.\\.venv\\Scripts\\python -m ruff check .`
- Types: `.\\.venv\\Scripts\\python -m mypy app`
