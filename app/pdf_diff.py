from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from difflib import SequenceMatcher, unified_diff
from pathlib import Path
from typing import Literal

from pypdf import PdfReader
from pypdf.errors import PdfReadError

DiffKind = Literal["added", "removed", "changed"]
PageStatus = Literal["identical", "different", "missing-in-a", "missing-in-b"]
DEFAULT_MAX_PAGES = 500
DEFAULT_MAX_CHARS_PER_PAGE = 200_000
DEFAULT_MAX_FILE_SIZE_BYTES = 100 * 1024 * 1024


class ComparisonCancelledError(RuntimeError):
    """Raised when a comparison is cancelled by the caller."""


def _ensure_not_cancelled(should_cancel: Callable[[], bool] | None) -> None:
    if should_cancel is not None and should_cancel():
        raise ComparisonCancelledError("Comparison cancelled by user.")


@dataclass(frozen=True)
class TextLine:
    """A line extracted from a PDF page with position metadata."""

    page: int
    line_number: int
    text: str


@dataclass(frozen=True)
class DiffItem:
    """A single difference between two documents."""

    kind: DiffKind
    text_a: str
    text_b: str
    page_a: int | None
    line_a: int | None
    page_b: int | None
    line_b: int | None
    index_a: int | None
    index_b: int | None


@dataclass(frozen=True)
class PageReport:
    """Strict page-level comparison summary."""

    page: int
    status: PageStatus
    line_count_a: int
    line_count_b: int
    difference_rows: int


@dataclass(frozen=True)
class ComparisonResult:
    """Aggregate comparison output used by the UI."""

    lines_a: list[TextLine]
    lines_b: list[TextLine]
    total_pages_a: int
    total_pages_b: int
    differences: list[DiffItem]
    page_reports: list[PageReport]
    unified: str

    @property
    def is_identical(self) -> bool:
        return len(self.differences) == 0


def extract_pdf_lines(
    pdf_path: str | Path,
    ignore_blank_lines: bool = False,
    max_pages: int = DEFAULT_MAX_PAGES,
    max_chars_per_page: int = DEFAULT_MAX_CHARS_PER_PAGE,
    max_file_size_bytes: int = DEFAULT_MAX_FILE_SIZE_BYTES,
    should_cancel: Callable[[], bool] | None = None,
) -> tuple[list[TextLine], int]:
    """Extract text-layer lines from each page in reading order."""
    _ensure_not_cancelled(should_cancel)

    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF file not found: {path}")
    if not path.is_file():
        raise ValueError(f"PDF path is not a regular file: {path}")

    file_size = path.stat().st_size
    if file_size > max_file_size_bytes:
        raise ValueError(
            f"PDF file size {file_size} bytes exceeds safety limit of "
            f"{max_file_size_bytes} bytes."
        )

    try:
        reader = PdfReader(str(path))
    except PdfReadError as exc:
        raise ValueError(f"Could not read PDF '{path.name}'.") from exc

    if getattr(reader, "is_encrypted", False):
        try:
            decrypt_status = reader.decrypt("")
        except Exception as exc:
            raise ValueError(f"Could not read encrypted PDF '{path.name}'.") from exc

        # Non-zero means successful decrypt for pypdf.
        if decrypt_status == 0:
            raise ValueError(f"Could not read encrypted PDF '{path.name}'.")

    total_pages = len(reader.pages)
    if total_pages > max_pages:
        raise ValueError(
            f"PDF has {total_pages} pages, exceeding the safety limit of {max_pages}."
        )

    extracted: list[TextLine] = []

    for page_index, page in enumerate(reader.pages, start=1):
        _ensure_not_cancelled(should_cancel)

        page_text = page.extract_text() or ""
        if len(page_text) > max_chars_per_page:
            raise ValueError(
                f"Page {page_index} has too much text content for safe processing."
            )

        lines = page_text.splitlines()
        for line_index, line in enumerate(lines, start=1):
            if ignore_blank_lines and line.strip() == "":
                continue
            extracted.append(TextLine(page=page_index, line_number=line_index, text=line))

    return extracted, total_pages


def _pairwise_replace(
    block_a: Iterable[TextLine],
    block_b: Iterable[TextLine],
    start_index_a: int,
    start_index_b: int,
) -> list[DiffItem]:
    """Expand replace blocks into itemized changed/added/removed rows."""
    list_a = list(block_a)
    list_b = list(block_b)
    max_len = max(len(list_a), len(list_b))
    items: list[DiffItem] = []

    for index in range(max_len):
        line_a = list_a[index] if index < len(list_a) else None
        line_b = list_b[index] if index < len(list_b) else None

        if line_a and line_b:
            items.append(
                DiffItem(
                    kind="changed",
                    text_a=line_a.text,
                    text_b=line_b.text,
                    page_a=line_a.page,
                    line_a=line_a.line_number,
                    page_b=line_b.page,
                    line_b=line_b.line_number,
                    index_a=start_index_a + index,
                    index_b=start_index_b + index,
                )
            )
        elif line_a and not line_b:
            items.append(
                DiffItem(
                    kind="removed",
                    text_a=line_a.text,
                    text_b="",
                    page_a=line_a.page,
                    line_a=line_a.line_number,
                    page_b=None,
                    line_b=None,
                    index_a=start_index_a + index,
                    index_b=None,
                )
            )
        elif line_b and not line_a:
            items.append(
                DiffItem(
                    kind="added",
                    text_a="",
                    text_b=line_b.text,
                    page_a=None,
                    line_a=None,
                    page_b=line_b.page,
                    line_b=line_b.line_number,
                    index_a=None,
                    index_b=start_index_b + index,
                )
            )

    return items


def _lines_by_page(lines: list[TextLine]) -> dict[int, list[TextLine]]:
    grouped: dict[int, list[TextLine]] = {}
    for line in lines:
        grouped.setdefault(line.page, []).append(line)
    return grouped


def _build_page_reports(
    lines_a: list[TextLine],
    lines_b: list[TextLine],
    total_pages_a: int,
    total_pages_b: int,
) -> list[PageReport]:
    by_page_a = _lines_by_page(lines_a)
    by_page_b = _lines_by_page(lines_b)

    max_page = max(total_pages_a, total_pages_b)
    reports: list[PageReport] = []

    for page in range(1, max_page + 1):
        if page > total_pages_a:
            page_lines_b = by_page_b.get(page, [])
            reports.append(
                PageReport(
                    page=page,
                    status="missing-in-a",
                    line_count_a=0,
                    line_count_b=len(page_lines_b),
                    difference_rows=max(1, len(page_lines_b)),
                )
            )
            continue

        if page > total_pages_b:
            page_lines_a = by_page_a.get(page, [])
            reports.append(
                PageReport(
                    page=page,
                    status="missing-in-b",
                    line_count_a=len(page_lines_a),
                    line_count_b=0,
                    difference_rows=max(1, len(page_lines_a)),
                )
            )
            continue

        page_lines_a = by_page_a.get(page, [])
        page_lines_b = by_page_b.get(page, [])

        text_a = [line.text for line in page_lines_a]
        text_b = [line.text for line in page_lines_b]

        status: PageStatus
        if text_a == text_b:
            status = "identical"
            diff_rows = 0
        elif not page_lines_a and page_lines_b:
            status = "different"
            diff_rows = len(page_lines_b)
        elif page_lines_a and not page_lines_b:
            status = "different"
            diff_rows = len(page_lines_a)
        else:
            status = "different"
            matcher = SequenceMatcher(a=text_a, b=text_b, autojunk=False)
            diff_rows = 0
            for tag, i1, i2, j1, j2 in matcher.get_opcodes():
                if tag == "equal":
                    continue
                diff_rows += max(i2 - i1, j2 - j1)

        reports.append(
            PageReport(
                page=page,
                status=status,
                line_count_a=len(page_lines_a),
                line_count_b=len(page_lines_b),
                difference_rows=diff_rows,
            )
        )

    return reports


def compare_pdf_text(
    pdf_a: str | Path,
    pdf_b: str | Path,
    ignore_blank_lines: bool = False,
    max_pages: int = DEFAULT_MAX_PAGES,
    max_chars_per_page: int = DEFAULT_MAX_CHARS_PER_PAGE,
    max_file_size_bytes: int = DEFAULT_MAX_FILE_SIZE_BYTES,
    progress_callback: Callable[[str], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> ComparisonResult:
    """Perform exact line-by-line comparison between two text-layer PDFs."""
    if progress_callback is not None:
        progress_callback("Loading PDF A...")

    lines_a, total_pages_a = extract_pdf_lines(
        pdf_a,
        ignore_blank_lines=ignore_blank_lines,
        max_pages=max_pages,
        max_chars_per_page=max_chars_per_page,
        max_file_size_bytes=max_file_size_bytes,
        should_cancel=should_cancel,
    )

    _ensure_not_cancelled(should_cancel)
    if progress_callback is not None:
        progress_callback("Loading PDF B...")

    lines_b, total_pages_b = extract_pdf_lines(
        pdf_b,
        ignore_blank_lines=ignore_blank_lines,
        max_pages=max_pages,
        max_chars_per_page=max_chars_per_page,
        max_file_size_bytes=max_file_size_bytes,
        should_cancel=should_cancel,
    )

    _ensure_not_cancelled(should_cancel)
    if progress_callback is not None:
        progress_callback("Computing text differences...")

    text_a = [line.text for line in lines_a]
    text_b = [line.text for line in lines_b]

    matcher = SequenceMatcher(a=text_a, b=text_b, autojunk=False)
    differences: list[DiffItem] = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        _ensure_not_cancelled(should_cancel)
        if tag == "equal":
            continue
        if tag == "delete":
            for offset, line_a in enumerate(lines_a[i1:i2]):
                differences.append(
                    DiffItem(
                        kind="removed",
                        text_a=line_a.text,
                        text_b="",
                        page_a=line_a.page,
                        line_a=line_a.line_number,
                        page_b=None,
                        line_b=None,
                        index_a=i1 + offset,
                        index_b=None,
                    )
                )
            continue
        if tag == "insert":
            for offset, line_b in enumerate(lines_b[j1:j2]):
                differences.append(
                    DiffItem(
                        kind="added",
                        text_a="",
                        text_b=line_b.text,
                        page_a=None,
                        line_a=None,
                        page_b=line_b.page,
                        line_b=line_b.line_number,
                        index_a=None,
                        index_b=j1 + offset,
                    )
                )
            continue

        differences.extend(_pairwise_replace(lines_a[i1:i2], lines_b[j1:j2], i1, j1))

    page_reports = _build_page_reports(lines_a, lines_b, total_pages_a, total_pages_b)

    _ensure_not_cancelled(should_cancel)
    if progress_callback is not None:
        progress_callback("Generating unified diff report...")

    unified = "\n".join(
        unified_diff(
            text_a,
            text_b,
            fromfile=str(Path(pdf_a).name),
            tofile=str(Path(pdf_b).name),
            lineterm="",
        )
    )

    return ComparisonResult(
        lines_a=lines_a,
        lines_b=lines_b,
        total_pages_a=total_pages_a,
        total_pages_b=total_pages_b,
        differences=differences,
        page_reports=page_reports,
        unified=unified,
    )
