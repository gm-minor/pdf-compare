from pathlib import Path

import pytest

from app.pdf_diff import (
    ComparisonCancelledError,
    DiffItem,
    TextLine,
    _build_page_reports,
    compare_pdf_text,
    extract_pdf_lines,
)


class _FakePage:
    def __init__(self, text: str | None) -> None:
        self._text = text

    def extract_text(self) -> str | None:
        return self._text


class _FakeReader:
    def __init__(
        self,
        page_texts: list[str | None],
        *,
        is_encrypted: bool = False,
        decrypt_result: int = 1,
    ) -> None:
        self.pages = [_FakePage(text) for text in page_texts]
        self.is_encrypted = is_encrypted
        self._decrypt_result = decrypt_result

    def decrypt(self, _password: str) -> int:
        return self._decrypt_result


def test_page_reports_include_empty_pages_when_total_pages_match() -> None:
    reports = _build_page_reports([], [], total_pages_a=2, total_pages_b=2)

    assert len(reports) == 2
    assert reports[0].status == "identical"
    assert reports[1].status == "identical"
    assert reports[0].difference_rows == 0
    assert reports[1].difference_rows == 0


def test_page_reports_flag_missing_pages_by_page_count() -> None:
    lines_a = [TextLine(page=1, line_number=1, text="A")]
    lines_b = [TextLine(page=1, line_number=1, text="A")]

    reports = _build_page_reports(lines_a, lines_b, total_pages_a=1, total_pages_b=2)

    assert len(reports) == 2
    assert reports[1].status == "missing-in-a"
    assert reports[1].difference_rows >= 1


def test_missing_side_indexes_are_none_for_context_alignment() -> None:
    removed = DiffItem(
        kind="removed",
        text_a="left",
        text_b="",
        page_a=1,
        line_a=3,
        page_b=None,
        line_b=None,
        index_a=5,
        index_b=None,
    )
    added = DiffItem(
        kind="added",
        text_a="",
        text_b="right",
        page_a=None,
        line_a=None,
        page_b=1,
        line_b=4,
        index_a=None,
        index_b=7,
    )

    assert removed.index_b is None
    assert added.index_a is None


def test_extract_pdf_lines_raises_for_missing_file() -> None:
    with pytest.raises(FileNotFoundError):
        extract_pdf_lines("definitely_missing_file.pdf")


def test_extract_pdf_lines_handles_empty_text_layers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pdf_path = tmp_path / "sample.pdf"
    pdf_path.write_text("", encoding="utf-8")

    monkeypatch.setattr(
        "app.pdf_diff.PdfReader",
        lambda _path: _FakeReader([None, "A\n\nB"]),
    )

    lines, total_pages = extract_pdf_lines(pdf_path, ignore_blank_lines=True)

    assert total_pages == 2
    assert [line.text for line in lines] == ["A", "B"]
    assert lines[0].page == 2
    assert lines[0].line_number == 1
    assert lines[1].line_number == 3


def test_extract_pdf_lines_enforces_page_limit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pdf_path = tmp_path / "sample.pdf"
    pdf_path.write_text("", encoding="utf-8")

    monkeypatch.setattr(
        "app.pdf_diff.PdfReader",
        lambda _path: _FakeReader(["p1", "p2", "p3"]),
    )

    with pytest.raises(ValueError, match="exceeding the safety limit"):
        extract_pdf_lines(pdf_path, max_pages=2)


def test_extract_pdf_lines_enforces_char_limit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pdf_path = tmp_path / "sample.pdf"
    pdf_path.write_text("", encoding="utf-8")

    monkeypatch.setattr(
        "app.pdf_diff.PdfReader",
        lambda _path: _FakeReader(["x" * 11]),
    )

    with pytest.raises(ValueError, match="too much text content"):
        extract_pdf_lines(pdf_path, max_chars_per_page=10)


def test_extract_pdf_lines_rejects_encrypted_pdf_without_password(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pdf_path = tmp_path / "locked.pdf"
    pdf_path.write_text("", encoding="utf-8")

    monkeypatch.setattr(
        "app.pdf_diff.PdfReader",
        lambda _path: _FakeReader(["secret"], is_encrypted=True, decrypt_result=0),
    )

    with pytest.raises(ValueError, match="encrypted PDF"):
        extract_pdf_lines(pdf_path)


def test_extract_pdf_lines_rejects_non_file_path(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not a regular file"):
        extract_pdf_lines(tmp_path)


def test_extract_pdf_lines_enforces_file_size_limit(tmp_path: Path) -> None:
    pdf_path = tmp_path / "big.pdf"
    pdf_path.write_bytes(b"x" * 11)

    with pytest.raises(ValueError, match="exceeds safety limit"):
        extract_pdf_lines(pdf_path, max_file_size_bytes=10)


def test_compare_pdf_text_propagates_safety_and_mode_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str | Path, bool, int, int, int]] = []

    def fake_extract(
        pdf_path: str | Path,
        ignore_blank_lines: bool = False,
        max_pages: int = 500,
        max_chars_per_page: int = 200_000,
        max_file_size_bytes: int = 100 * 1024 * 1024,
        should_cancel: object = None,
    ) -> tuple[list[TextLine], int]:
        _ = should_cancel
        calls.append(
            (
                pdf_path,
                ignore_blank_lines,
                max_pages,
                max_chars_per_page,
                max_file_size_bytes,
            )
        )
        return [TextLine(page=1, line_number=1, text="same")], 1

    monkeypatch.setattr("app.pdf_diff.extract_pdf_lines", fake_extract)

    result = compare_pdf_text(
        "a.pdf",
        "b.pdf",
        ignore_blank_lines=True,
        max_pages=12,
        max_chars_per_page=34,
        max_file_size_bytes=56,
    )

    assert len(calls) == 2
    assert calls[0] == ("a.pdf", True, 12, 34, 56)
    assert calls[1] == ("b.pdf", True, 12, 34, 56)
    assert result.is_identical


def test_compare_pdf_text_marks_difference_when_documents_do_not_match(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    responses = [
        ([TextLine(page=1, line_number=1, text="left")], 1),
        ([TextLine(page=1, line_number=1, text="right")], 1),
    ]

    def fake_extract(
        _pdf_path: str | Path,
        ignore_blank_lines: bool = False,
        max_pages: int = 500,
        max_chars_per_page: int = 200_000,
        max_file_size_bytes: int = 100 * 1024 * 1024,
        should_cancel: object = None,
    ) -> tuple[list[TextLine], int]:
        _ = ignore_blank_lines, max_pages, max_chars_per_page, max_file_size_bytes, should_cancel
        return responses.pop(0)

    monkeypatch.setattr("app.pdf_diff.extract_pdf_lines", fake_extract)

    result = compare_pdf_text("a.pdf", "b.pdf")

    assert not result.is_identical
    assert len(result.differences) == 1
    assert result.differences[0].kind == "changed"


def test_compare_pdf_text_reports_progress(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_extract(
        _pdf_path: str | Path,
        ignore_blank_lines: bool = False,
        max_pages: int = 500,
        max_chars_per_page: int = 200_000,
        max_file_size_bytes: int = 100 * 1024 * 1024,
        should_cancel: object = None,
    ) -> tuple[list[TextLine], int]:
        _ = ignore_blank_lines, max_pages, max_chars_per_page, max_file_size_bytes, should_cancel
        return [TextLine(page=1, line_number=1, text="same")], 1

    monkeypatch.setattr("app.pdf_diff.extract_pdf_lines", fake_extract)
    progress_events: list[str] = []

    result = compare_pdf_text("a.pdf", "b.pdf", progress_callback=progress_events.append)

    assert result.is_identical
    assert progress_events == [
        "Loading PDF A...",
        "Loading PDF B...",
        "Computing text differences...",
        "Generating unified diff report...",
    ]


def test_compare_pdf_text_can_be_cancelled(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_extract(
        _pdf_path: str | Path,
        ignore_blank_lines: bool = False,
        max_pages: int = 500,
        max_chars_per_page: int = 200_000,
        max_file_size_bytes: int = 100 * 1024 * 1024,
        should_cancel: object = None,
    ) -> tuple[list[TextLine], int]:
        _ = ignore_blank_lines, max_pages, max_chars_per_page, max_file_size_bytes, should_cancel
        return [TextLine(page=1, line_number=1, text="same")], 1

    monkeypatch.setattr("app.pdf_diff.extract_pdf_lines", fake_extract)

    with pytest.raises(ComparisonCancelledError):
        compare_pdf_text("a.pdf", "b.pdf", should_cancel=lambda: True)
