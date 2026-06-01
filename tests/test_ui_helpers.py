from app.pdf_diff import DEFAULT_MAX_FILE_SIZE_BYTES
from app.ui import (
    PREVIEW_MAX_FILE_SIZE_BYTES,
    _preferred_search_result_index,
    _recent_pair_label,
    _recent_pairs_with_new,
    _visual_diff_highlight_terms,
)


def test_preferred_search_result_index_uses_zero_based_page_match() -> None:
    result_pages = [0, 0, 1, 1]

    assert _preferred_search_result_index(result_pages, target_page=2) == 2


def test_preferred_search_result_index_falls_back_to_first_result() -> None:
    result_pages = [4, 4, 5]

    assert _preferred_search_result_index(result_pages, target_page=1) == 0


def test_preferred_search_result_index_returns_negative_one_for_no_results() -> None:
    assert _preferred_search_result_index([], target_page=1) == -1


def test_preview_and_extraction_share_file_size_limit() -> None:
    assert PREVIEW_MAX_FILE_SIZE_BYTES == DEFAULT_MAX_FILE_SIZE_BYTES


def test_recent_pairs_with_new_moves_existing_pair_to_front() -> None:
    existing = [("a.pdf", "b.pdf"), ("c.pdf", "d.pdf")]

    updated = _recent_pairs_with_new(existing, ("c.pdf", "d.pdf"))

    assert updated[0] == ("c.pdf", "d.pdf")
    assert len(updated) == 2


def test_recent_pairs_with_new_respects_max_items() -> None:
    existing = [(f"a{i}.pdf", f"b{i}.pdf") for i in range(6)]

    updated = _recent_pairs_with_new(existing, ("latest-a.pdf", "latest-b.pdf"), max_items=5)

    assert len(updated) == 5
    assert updated[0] == ("latest-a.pdf", "latest-b.pdf")


def test_recent_pair_label_uses_file_names() -> None:
    assert (
        _recent_pair_label(("C:/tmp/alpha.pdf", "C:/tmp/beta.pdf"))
        == "A: alpha.pdf | B: beta.pdf"
    )


def test_visual_diff_highlight_terms_ignores_whitespace_only_changes() -> None:
    left = "Data Protection  Laws means"
    right = "Data Protection Laws means"

    assert _visual_diff_highlight_terms(left, right) == ("", "")


def test_visual_diff_highlight_terms_returns_changed_fragments() -> None:
    left = "The invoice total is $1000."
    right = "The invoice total is $1200."

    assert _visual_diff_highlight_terms(left, right) == ("0", "2")


def test_visual_diff_highlight_terms_handles_insertions() -> None:
    left = "This agreement applies."
    right = "This agreement strictly applies."

    left_term, right_term = _visual_diff_highlight_terms(left, right)

    assert left_term == ""
    assert right_term == "strictly"