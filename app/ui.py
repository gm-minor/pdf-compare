from __future__ import annotations

import csv
import json
from collections.abc import Sequence
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from time import perf_counter
from typing import cast

from PySide6.QtCore import QModelIndex, QObject, QPointF, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QBrush, QCloseEvent, QColor, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtPdf import QPdfDocument, QPdfSearchModel
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .pdf_diff import (
    DEFAULT_MAX_CHARS_PER_PAGE,
    DEFAULT_MAX_FILE_SIZE_BYTES,
    DEFAULT_MAX_PAGES,
    ComparisonCancelledError,
    ComparisonResult,
    DiffItem,
    compare_pdf_text,
)

PREVIEW_MAX_FILE_SIZE_BYTES = DEFAULT_MAX_FILE_SIZE_BYTES
APP_VERSION = "0.1.0"


def _preferred_search_result_index(result_pages: Sequence[int], target_page: int | None) -> int:
    if not result_pages:
        return -1
    if target_page is None:
        return 0

    zero_based_page = target_page - 1
    for index, page in enumerate(result_pages):
        if page == zero_based_page:
            return index

    for index, page in enumerate(result_pages):
        if page == target_page:
            return index

    return 0


def _recent_pairs_with_new(
    existing_pairs: Sequence[tuple[str, str]],
    new_pair: tuple[str, str],
    max_items: int = 5,
) -> list[tuple[str, str]]:
    unique_pairs = [pair for pair in existing_pairs if pair != new_pair]
    unique_pairs.insert(0, new_pair)
    return unique_pairs[:max_items]


def _recent_pair_label(pair: tuple[str, str]) -> str:
    path_a, path_b = pair
    return f"A: {Path(path_a).name} | B: {Path(path_b).name}"


def _collapse_visual_whitespace(text: str) -> str:
    return " ".join(text.split())


def _visual_diff_highlight_terms(text_a: str, text_b: str) -> tuple[str, str]:
    if _collapse_visual_whitespace(text_a) == _collapse_visual_whitespace(text_b):
        return "", ""

    matcher = SequenceMatcher(a=text_a, b=text_b, autojunk=False)
    fragments_a: list[str] = []
    fragments_b: list[str] = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue

        fragment_a = text_a[i1:i2].strip()
        fragment_b = text_b[j1:j2].strip()
        if fragment_a:
            fragments_a.append(fragment_a)
        if fragment_b:
            fragments_b.append(fragment_b)

    highlight_a = max(fragments_a, key=len, default="")
    highlight_b = max(fragments_b, key=len, default="")

    return highlight_a, highlight_b


class CompareWorker(QObject):
    finished = Signal()
    succeeded = Signal(object)
    failed = Signal(str)
    cancelled = Signal()
    progress = Signal(str)

    def __init__(
        self,
        path_a: str,
        path_b: str,
        ignore_blank_lines: bool,
        max_pages: int,
        max_chars_per_page: int,
        max_file_size_bytes: int,
    ) -> None:
        super().__init__()
        self.path_a = path_a
        self.path_b = path_b
        self.ignore_blank_lines = ignore_blank_lines
        self.max_pages = max_pages
        self.max_chars_per_page = max_chars_per_page
        self.max_file_size_bytes = max_file_size_bytes
        self._cancel_requested = False

    def request_cancel(self) -> None:
        self._cancel_requested = True

    def _should_cancel(self) -> bool:
        return self._cancel_requested

    def run(self) -> None:
        try:
            result = compare_pdf_text(
                self.path_a,
                self.path_b,
                ignore_blank_lines=self.ignore_blank_lines,
                max_pages=self.max_pages,
                max_chars_per_page=self.max_chars_per_page,
                max_file_size_bytes=self.max_file_size_bytes,
                progress_callback=self.progress.emit,
                should_cancel=self._should_cancel,
            )
            self.succeeded.emit(result)
        except ComparisonCancelledError:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            self.finished.emit()


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("PDF Content Comparator")
        self.resize(1200, 760)

        self.current_row = -1
        self.result: ComparisonResult | None = None
        self.compare_thread: QThread | None = None
        self.compare_worker: CompareWorker | None = None
        self.compare_started_at: float | None = None
        self.compared_path_a: str | None = None
        self.compared_path_b: str | None = None
        self.compared_ignore_blank_lines: bool | None = None
        self.max_pages_limit = DEFAULT_MAX_PAGES
        self.max_chars_per_page_limit = DEFAULT_MAX_CHARS_PER_PAGE
        self.max_file_size_bytes_limit = DEFAULT_MAX_FILE_SIZE_BYTES
        self.recent_pairs: list[tuple[str, str]] = []

        self.file_a_input = QLineEdit()
        self.file_b_input = QLineEdit()
        self.file_a_input.setPlaceholderText("Select first PDF...")
        self.file_b_input.setPlaceholderText("Select second PDF...")

        self.ignore_blank_lines_checkbox = QCheckBox("Ignore blank lines")
        self.ignore_blank_lines_checkbox.setToolTip(
            "Keeps exact matching for all text except blank lines."
        )

        self.compare_button = QPushButton("Compare")
        self.compare_button.clicked.connect(self.compare)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.cancel_compare)
        self.cancel_button.setEnabled(False)
        self.swap_files_button = QPushButton("Swap A/B")
        self.swap_files_button.clicked.connect(self.swap_files)
        self.settings_button = QPushButton("Limits...")
        self.settings_button.clicked.connect(self.configure_limits)

        self.recent_pairs_combo = QComboBox()
        self.recent_pairs_combo.setMinimumWidth(280)
        self.recent_pairs_combo.setEnabled(False)
        self.load_recent_button = QPushButton("Load Recent")
        self.load_recent_button.clicked.connect(self.load_recent_pair)
        self.load_recent_button.setEnabled(False)

        self.prev_diff_button = QPushButton("Previous Difference")
        self.next_diff_button = QPushButton("Next Difference")
        self.prev_diff_button.clicked.connect(self.goto_previous_difference)
        self.next_diff_button.clicked.connect(self.goto_next_difference)

        self.summary_label = QLabel("Choose two PDF files, then click Compare.")
        self.summary_label.setWordWrap(True)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Type", "Page A", "Line A", "Text A", "Page B", "Line B", "Text B"]
        )
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self.update_selected_context)

        self.page_report_table = QTableWidget(0, 5)
        self.page_report_table.setHorizontalHeaderLabels(
            ["Page", "Status", "Diff Rows", "Lines A", "Lines B"]
        )
        self.page_report_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.page_report_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.page_report_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)

        self.unified_view = QPlainTextEdit()
        self.unified_view.setReadOnly(True)

        self.preview_sync_guard = False
        self.preview_doc_a = QPdfDocument(self)
        self.preview_doc_b = QPdfDocument(self)
        self.preview_search_model_a = QPdfSearchModel(self)
        self.preview_search_model_b = QPdfSearchModel(self)
        self.preview_view_a = QPdfView()
        self.preview_view_b = QPdfView()
        self.preview_view_a.setDocument(self.preview_doc_a)
        self.preview_view_b.setDocument(self.preview_doc_b)
        self.preview_search_model_a.setDocument(self.preview_doc_a)
        self.preview_search_model_b.setDocument(self.preview_doc_b)
        self.preview_view_a.setSearchModel(self.preview_search_model_a)
        self.preview_view_b.setSearchModel(self.preview_search_model_b)
        self.preview_search_model_a.modelReset.connect(self._apply_pending_highlight_a)
        self.preview_search_model_b.modelReset.connect(self._apply_pending_highlight_b)
        self.preview_search_model_a.rowsInserted.connect(self._on_preview_rows_inserted_a)
        self.preview_search_model_b.rowsInserted.connect(self._on_preview_rows_inserted_b)
        self.preview_view_a.setPageMode(QPdfView.PageMode.MultiPage)
        self.preview_view_b.setPageMode(QPdfView.PageMode.MultiPage)
        self.preview_view_a.setZoomMode(QPdfView.ZoomMode.FitInView)
        self.preview_view_b.setZoomMode(QPdfView.ZoomMode.FitInView)
        self.preview_zoom_factor = 1.0
        self.preview_zoom_min = 0.4
        self.preview_zoom_max = 3.0
        self.preview_zoom_step = 1.15
        self.preview_zoom_out_button = QPushButton("-")
        self.preview_zoom_in_button = QPushButton("+")
        self.preview_zoom_reset_button = QPushButton("Reset")
        self.preview_zoom_label = QLabel("100%")
        self.preview_zoom_out_button.clicked.connect(self._zoom_out_preview)
        self.preview_zoom_in_button.clicked.connect(self._zoom_in_preview)
        self.preview_zoom_reset_button.clicked.connect(self._reset_preview_zoom)
        self.preview_view_a.verticalScrollBar().valueChanged.connect(self._sync_scroll_a_to_b)
        self.preview_view_b.verticalScrollBar().valueChanged.connect(self._sync_scroll_b_to_a)
        self.preview_diff_a_label = QLabel("PDF A difference focus: none")
        self.preview_diff_b_label = QLabel("PDF B difference focus: none")
        self.pending_highlight_page_a: int | None = None
        self.pending_highlight_page_b: int | None = None
        self.preview_status_label = QLabel(
            "Run a comparison, then select a row to jump both previews to matching pages."
        )
        self.preview_status_label.setWordWrap(True)

        self.shortcut_next_diff = QShortcut(QKeySequence("Ctrl+Down"), self)
        self.shortcut_prev_diff = QShortcut(QKeySequence("Ctrl+Up"), self)
        self.shortcut_zoom_in = QShortcut(QKeySequence("Ctrl+="), self)
        self.shortcut_zoom_out = QShortcut(QKeySequence("Ctrl+-"), self)
        self.shortcut_zoom_reset = QShortcut(QKeySequence("Ctrl+0"), self)
        self.shortcut_next_diff.activated.connect(self.goto_next_difference)
        self.shortcut_prev_diff.activated.connect(self.goto_previous_difference)
        self.shortcut_zoom_in.activated.connect(self._zoom_in_preview)
        self.shortcut_zoom_out.activated.connect(self._zoom_out_preview)
        self.shortcut_zoom_reset.activated.connect(self._reset_preview_zoom)

        layout = QVBoxLayout()
        layout.addWidget(self._build_file_picker_group())
        layout.addWidget(self._build_results_group())

        container = QWidget()
        container.setLayout(layout)
        self.setCentralWidget(container)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.compare_thread is None or not self.compare_thread.isRunning():
            event.accept()
            return

        if self.compare_worker is not None:
            self.compare_worker.request_cancel()
        self.summary_label.setText("Cancelling comparison before closing...")
        self.compare_thread.quit()
        if not self.compare_thread.wait(5_000):
            QMessageBox.warning(
                self,
                "Please wait",
                "Comparison is still shutting down. Please try closing again in a moment.",
            )
            event.ignore()
            return

        event.accept()

    def _build_file_picker_group(self) -> QGroupBox:
        group = QGroupBox("PDF Files")
        grid = QGridLayout()

        self.browse_a_button = QPushButton("Browse...")
        self.browse_b_button = QPushButton("Browse...")
        self.browse_a_button.clicked.connect(lambda: self.pick_file(self.file_a_input))
        self.browse_b_button.clicked.connect(lambda: self.pick_file(self.file_b_input))

        grid.addWidget(QLabel("PDF A"), 0, 0)
        grid.addWidget(self.file_a_input, 0, 1)
        grid.addWidget(self.browse_a_button, 0, 2)

        grid.addWidget(QLabel("PDF B"), 1, 0)
        grid.addWidget(self.file_b_input, 1, 1)
        grid.addWidget(self.browse_b_button, 1, 2)

        controls = QHBoxLayout()
        controls.addWidget(self.compare_button)
        controls.addWidget(self.cancel_button)
        controls.addWidget(self.prev_diff_button)
        controls.addWidget(self.next_diff_button)
        controls.addWidget(self.swap_files_button)
        controls.addWidget(self.settings_button)
        controls.addWidget(self.ignore_blank_lines_checkbox)
        controls.addStretch(1)

        recent_row = QHBoxLayout()
        recent_row.addWidget(QLabel("Recent Pairs"))
        recent_row.addWidget(self.recent_pairs_combo)
        recent_row.addWidget(self.load_recent_button)
        recent_row.addStretch(1)

        wrapper = QVBoxLayout()
        wrapper.addLayout(grid)
        wrapper.addLayout(controls)
        wrapper.addLayout(recent_row)
        group.setLayout(wrapper)
        return group

    def _build_results_group(self) -> QGroupBox:
        group = QGroupBox("Comparison Results")
        self.results_tabs = QTabWidget()
        self.results_tabs.addTab(self.table, "Differences")
        self.results_tabs.addTab(self.page_report_table, "Per-Page Report")
        self.results_tabs.addTab(self.unified_view, "Unified Diff")
        self.preview_tab = self._build_preview_tab()
        self.preview_tab_index = self.results_tabs.addTab(self.preview_tab, "Preview")
        self.results_tabs.setCurrentIndex(self.preview_tab_index)

        layout = QVBoxLayout()
        layout.addWidget(self.summary_label)
        layout.addWidget(self.results_tabs)

        export_row = QHBoxLayout()
        export_button = QPushButton("Export Summary...")
        export_button.clicked.connect(self.export_summary)
        export_row.addWidget(export_button)
        export_row.addStretch(1)
        layout.addLayout(export_row)

        group.setLayout(layout)
        return group

    def _build_preview_tab(self) -> QWidget:
        preview_widget = QWidget()
        layout = QVBoxLayout()
        layout.addWidget(self.preview_status_label)

        zoom_row = QHBoxLayout()
        zoom_row.addWidget(QLabel("Zoom"))
        zoom_row.addWidget(self.preview_zoom_out_button)
        zoom_row.addWidget(self.preview_zoom_in_button)
        zoom_row.addWidget(self.preview_zoom_reset_button)
        zoom_row.addWidget(self.preview_zoom_label)
        zoom_row.addStretch(1)
        layout.addLayout(zoom_row)

        pane_grid = QGridLayout()
        pane_grid.addWidget(QLabel("PDF A Preview"), 0, 0)
        pane_grid.addWidget(QLabel("PDF B Preview"), 0, 1)
        pane_grid.addWidget(self.preview_view_a, 1, 0)
        pane_grid.addWidget(self.preview_view_b, 1, 1)
        pane_grid.addWidget(self.preview_diff_a_label, 2, 0)
        pane_grid.addWidget(self.preview_diff_b_label, 2, 1)
        pane_grid.setColumnStretch(0, 1)
        pane_grid.setColumnStretch(1, 1)

        layout.addLayout(pane_grid)
        preview_widget.setLayout(layout)
        return preview_widget

    def pick_file(self, input_widget: QLineEdit) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select PDF file",
            "",
            "PDF Files (*.pdf)",
        )
        if file_path:
            input_widget.setText(file_path)

    def swap_files(self) -> None:
        path_a = self.file_a_input.text()
        path_b = self.file_b_input.text()
        self.file_a_input.setText(path_b)
        self.file_b_input.setText(path_a)

    def cancel_compare(self) -> None:
        if self.compare_worker is None:
            return

        self.compare_worker.request_cancel()
        self.summary_label.setText("Cancelling comparison...")

    def configure_limits(self) -> None:
        max_pages, accepted_pages = QInputDialog.getInt(
            self,
            "Comparison limits",
            "Max pages per PDF",
            self.max_pages_limit,
            1,
            10_000,
        )
        if not accepted_pages:
            return

        max_chars, accepted_chars = QInputDialog.getInt(
            self,
            "Comparison limits",
            "Max extracted characters per page",
            self.max_chars_per_page_limit,
            1_000,
            5_000_000,
        )
        if not accepted_chars:
            return

        max_file_mb, accepted_file = QInputDialog.getInt(
            self,
            "Comparison limits",
            "Max PDF file size (MB)",
            max(1, self.max_file_size_bytes_limit // (1024 * 1024)),
            1,
            1_024,
        )
        if not accepted_file:
            return

        self.max_pages_limit = max_pages
        self.max_chars_per_page_limit = max_chars
        self.max_file_size_bytes_limit = max_file_mb * 1024 * 1024
        self.summary_label.setText(
            "Limits updated: "
            f"max pages={self.max_pages_limit}, "
            f"max chars/page={self.max_chars_per_page_limit}, "
            f"max file size={max_file_mb} MB."
        )

    def _remember_recent_pair(self, path_a: str, path_b: str) -> None:
        pair = (path_a, path_b)
        self.recent_pairs = _recent_pairs_with_new(self.recent_pairs, pair)
        self.recent_pairs_combo.clear()
        for recent_pair in self.recent_pairs:
            self.recent_pairs_combo.addItem(_recent_pair_label(recent_pair), userData=recent_pair)
        self.recent_pairs_combo.setEnabled(True)
        self.load_recent_button.setEnabled(True)

    def load_recent_pair(self) -> None:
        if self.recent_pairs_combo.count() == 0:
            return

        pair_data = self.recent_pairs_combo.currentData()
        if not isinstance(pair_data, tuple) or len(pair_data) != 2:
            return

        path_a, path_b = pair_data
        self.file_a_input.setText(path_a)
        self.file_b_input.setText(path_b)

    def compare(self) -> None:
        path_a = self.file_a_input.text().strip()
        path_b = self.file_b_input.text().strip()

        if not path_a or not path_b:
            QMessageBox.warning(self, "Missing files", "Please select both PDF files.")
            return

        if not Path(path_a).exists() or not Path(path_b).exists():
            QMessageBox.warning(self, "Invalid file", "One or both file paths are invalid.")
            return

        if not Path(path_a).is_file() or not Path(path_b).is_file():
            QMessageBox.warning(
                self,
                "Invalid file",
                "One or both selected paths are not regular files.",
            )
            return

        self._clear_result_state()
        self.compared_path_a = path_a
        self.compared_path_b = path_b
        self.compared_ignore_blank_lines = self.ignore_blank_lines_checkbox.isChecked()
        self._remember_recent_pair(path_a, path_b)
        self.compare_started_at = perf_counter()
        self._set_comparing_state(True)
        self.summary_label.setText("Comparing documents... (Loading PDF A)")
        self._start_compare_worker(path_a, path_b)

    def _start_compare_worker(self, path_a: str, path_b: str) -> None:
        if self.compare_thread is not None:
            return

        self.compare_thread = QThread(self)
        self.compare_worker = CompareWorker(
            path_a=path_a,
            path_b=path_b,
            ignore_blank_lines=(
                self.compared_ignore_blank_lines
                if self.compared_ignore_blank_lines is not None
                else self.ignore_blank_lines_checkbox.isChecked()
            ),
            max_pages=self.max_pages_limit,
            max_chars_per_page=self.max_chars_per_page_limit,
            max_file_size_bytes=self.max_file_size_bytes_limit,
        )
        self.compare_worker.moveToThread(self.compare_thread)

        self.compare_thread.started.connect(self.compare_worker.run)
        self.compare_worker.succeeded.connect(self._on_compare_success)
        self.compare_worker.cancelled.connect(self._on_compare_cancelled)
        self.compare_worker.failed.connect(self._on_compare_failure)
        self.compare_worker.progress.connect(self._on_compare_progress)
        self.compare_worker.finished.connect(self._on_compare_finished)

        self.compare_worker.finished.connect(self.compare_thread.quit)
        self.compare_worker.finished.connect(self.compare_worker.deleteLater)
        self.compare_thread.finished.connect(self.compare_thread.deleteLater)

        self.compare_thread.start()

    def _on_compare_success(self, result: object) -> None:
        if not isinstance(result, ComparisonResult):
            self._on_compare_failure("Unexpected comparison result type.")
            return

        self.result = result
        self._load_preview_documents(
            self.compared_path_a or "",
            self.compared_path_b or "",
        )
        self.populate_result(result)

    def _on_compare_failure(self, error_message: str) -> None:
        self._clear_result_state()
        QMessageBox.critical(
            self,
            "Comparison failed",
            f"Could not compare the PDFs.\n\nDetails: {error_message}",
        )
        self.summary_label.setText("Comparison failed.")

    def _on_compare_cancelled(self) -> None:
        elapsed = self._comparison_elapsed_seconds()
        self._clear_result_state()
        self.summary_label.setText(f"Comparison cancelled after {elapsed:.1f}s.")

    def _on_compare_progress(self, stage: str) -> None:
        self.summary_label.setText(f"Comparing documents... ({stage})")

    def _comparison_elapsed_seconds(self) -> float:
        if self.compare_started_at is None:
            return 0.0
        return max(0.0, perf_counter() - self.compare_started_at)

    def _on_compare_finished(self) -> None:
        self._set_comparing_state(False)
        self.compare_worker = None
        self.compare_thread = None
        self.compare_started_at = None

    def _set_comparing_state(self, is_comparing: bool) -> None:
        self.compare_button.setEnabled(not is_comparing)
        self.cancel_button.setEnabled(is_comparing)
        self.prev_diff_button.setEnabled(not is_comparing)
        self.next_diff_button.setEnabled(not is_comparing)
        self.ignore_blank_lines_checkbox.setEnabled(not is_comparing)
        self.file_a_input.setEnabled(not is_comparing)
        self.file_b_input.setEnabled(not is_comparing)
        self.browse_a_button.setEnabled(not is_comparing)
        self.browse_b_button.setEnabled(not is_comparing)
        self.swap_files_button.setEnabled(not is_comparing)
        self.settings_button.setEnabled(not is_comparing)
        self.recent_pairs_combo.setEnabled(not is_comparing and bool(self.recent_pairs))
        self.load_recent_button.setEnabled(not is_comparing and bool(self.recent_pairs))

    def _clear_result_state(self) -> None:
        self.result = None
        self.current_row = -1
        self.compared_path_a = None
        self.compared_path_b = None
        self.compared_ignore_blank_lines = None
        self.table.setRowCount(0)
        self.page_report_table.setRowCount(0)
        self.unified_view.clear()
        self.preview_search_model_a.setSearchString("")
        self.preview_search_model_b.setSearchString("")
        self.pending_highlight_page_a = None
        self.pending_highlight_page_b = None
        self.preview_doc_a.close()
        self.preview_doc_b.close()
        self.preview_diff_a_label.setText("PDF A difference focus: none")
        self.preview_diff_b_label.setText("PDF B difference focus: none")
        self.preview_status_label.setText(
            "Run a comparison, then select a row to jump both previews to matching pages."
        )

    def populate_result(self, result: ComparisonResult) -> None:
        self.table.setRowCount(0)
        self.page_report_table.setRowCount(0)
        self.current_row = -1

        for row_index, item in enumerate(result.differences):
            self.table.insertRow(row_index)
            values = [
                item.kind,
                "" if item.page_a is None else str(item.page_a),
                "" if item.line_a is None else str(item.line_a),
                item.text_a,
                "" if item.page_b is None else str(item.page_b),
                "" if item.line_b is None else str(item.line_b),
                item.text_b,
            ]

            for col, value in enumerate(values):
                table_item = QTableWidgetItem(value)
                table_item.setFlags(table_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                table_item.setBackground(self._row_color(item.kind))
                table_item.setForeground(self._readable_text_brush())
                self.table.setItem(row_index, col, table_item)

        self.table.resizeColumnsToContents()
        self._populate_page_report(result)

        self.unified_view.setPlainText(result.unified)
        self.results_tabs.setCurrentIndex(self.preview_tab_index)
        elapsed = self._comparison_elapsed_seconds()

        mode = (
            "blank lines ignored"
            if (
                self.compared_ignore_blank_lines
                if self.compared_ignore_blank_lines is not None
                else self.ignore_blank_lines_checkbox.isChecked()
            )
            else "strict exact mode"
        )
        if result.is_identical:
            self.summary_label.setText(
                f"No differences found. Documents are identical ({mode}). "
                f"Completed in {elapsed:.1f}s."
            )
        else:
            self.summary_label.setText(
                f"Differences found: {len(result.differences)} rows. "
                f"Comparison mode: {mode}. "
                f"Completed in {elapsed:.1f}s. "
                "Use Previous Difference / Next Difference to navigate."
            )
            self.goto_next_difference()

    def _populate_page_report(self, result: ComparisonResult) -> None:
        for row_index, page_report in enumerate(result.page_reports):
            self.page_report_table.insertRow(row_index)
            values = [
                str(page_report.page),
                page_report.status,
                str(page_report.difference_rows),
                str(page_report.line_count_a),
                str(page_report.line_count_b),
            ]
            for col, value in enumerate(values):
                table_item = QTableWidgetItem(value)
                table_item.setFlags(table_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                table_item.setBackground(self._page_status_color(page_report.status))
                table_item.setForeground(self._readable_text_brush())
                self.page_report_table.setItem(row_index, col, table_item)

    def _readable_text_brush(self) -> QBrush:
        # Use a high-contrast dark foreground against the light diff highlight colors.
        return QBrush(QColor(17, 24, 39))

    def _page_status_color(self, status: str) -> QColor:
        if status == "identical":
            return QColor(220, 252, 231)
        if status in {"missing-in-a", "missing-in-b"}:
            return QColor(254, 226, 226)
        return QColor(254, 249, 195)

    def _row_color(self, kind: str) -> QColor:
        if kind == "added":
            return QColor(220, 252, 231)
        if kind == "removed":
            return QColor(254, 226, 226)
        return QColor(254, 249, 195)

    def goto_next_difference(self) -> None:
        row_count = self.table.rowCount()
        if row_count == 0:
            return

        self.current_row += 1
        if self.current_row >= row_count:
            self.current_row = 0
        self.table.selectRow(self.current_row)
        current_item = self.table.item(self.current_row, 0)
        if current_item is not None:
            self.table.scrollToItem(current_item)
        self.update_selected_context()

    def goto_previous_difference(self) -> None:
        row_count = self.table.rowCount()
        if row_count == 0:
            return

        self.current_row -= 1
        if self.current_row < 0:
            self.current_row = row_count - 1
        self.table.selectRow(self.current_row)
        current_item = self.table.item(self.current_row, 0)
        if current_item is not None:
            self.table.scrollToItem(current_item)
        self.update_selected_context()

    def update_selected_context(self) -> None:
        if self.result is None:
            return

        row = self.table.currentRow()
        if row < 0 or row >= len(self.result.differences):
            return

        item = self.result.differences[row]
        self._update_preview_focus(item)

    def _load_preview_documents(self, path_a: str, path_b: str) -> None:
        if not path_a or not path_b:
            return

        if not self._is_preview_file_safe(path_a) or not self._is_preview_file_safe(path_b):
            size_mb = max(1, self.max_file_size_bytes_limit // (1024 * 1024))
            self.preview_status_label.setText(
                "Preview skipped because one or both PDFs exceed the preview safety limit "
                f"({size_mb} MB). Comparison results remain available in the other tabs."
            )
            return

        status_a = self.preview_doc_a.load(path_a)
        status_b = self.preview_doc_b.load(path_b)

        if status_a != QPdfDocument.Error.None_ or status_b != QPdfDocument.Error.None_:
            self.preview_status_label.setText(
                "Preview unavailable for one or both PDFs. "
                "You can still use Differences, Per-Page Report, and Unified Diff."
            )
            return

        self.preview_status_label.setText(
            "Side-by-side preview loaded. Scroll is synchronized; selecting a difference "
            "jumps both panes to related pages and highlights matching text."
        )

    def _is_preview_file_safe(self, path: str) -> bool:
        try:
            return Path(path).stat().st_size <= self.max_file_size_bytes_limit
        except OSError:
            return False

    def _set_preview_zoom(self, factor: float) -> None:
        safe_factor = min(max(factor, self.preview_zoom_min), self.preview_zoom_max)
        self.preview_zoom_factor = safe_factor
        self.preview_view_a.setZoomMode(QPdfView.ZoomMode.Custom)
        self.preview_view_b.setZoomMode(QPdfView.ZoomMode.Custom)
        self.preview_view_a.setZoomFactor(safe_factor)
        self.preview_view_b.setZoomFactor(safe_factor)
        self.preview_zoom_label.setText(f"{int(round(safe_factor * 100))}%")

    def _zoom_in_preview(self) -> None:
        self._set_preview_zoom(self.preview_zoom_factor * self.preview_zoom_step)

    def _zoom_out_preview(self) -> None:
        self._set_preview_zoom(self.preview_zoom_factor / self.preview_zoom_step)

    def _reset_preview_zoom(self) -> None:
        self.preview_zoom_factor = 1.0
        self.preview_view_a.setZoomMode(QPdfView.ZoomMode.FitInView)
        self.preview_view_b.setZoomMode(QPdfView.ZoomMode.FitInView)
        self.preview_zoom_label.setText("100%")

    def _sync_scroll_a_to_b(self, value: int) -> None:
        if self.preview_sync_guard:
            return
        self.preview_sync_guard = True
        self.preview_view_b.verticalScrollBar().setValue(value)
        self.preview_sync_guard = False

    def _sync_scroll_b_to_a(self, value: int) -> None:
        if self.preview_sync_guard:
            return
        self.preview_sync_guard = True
        self.preview_view_a.verticalScrollBar().setValue(value)
        self.preview_sync_guard = False

    def _jump_preview_to_page(self, view: QPdfView, page: int | None) -> None:
        if page is None:
            return

        target_page = max(page - 1, 0)
        page_count = view.document().pageCount()
        if target_page >= page_count:
            return

        view.pageNavigator().jump(target_page, QPointF(0.0, 0.0))

    def _set_preview_highlight(
        self,
        view: QPdfView,
        search_model: QPdfSearchModel,
        search_text: str,
        target_page: int | None,
    ) -> None:
        normalized_text = search_text.strip()
        if not normalized_text:
            self._set_pending_highlight_page(search_model, None)
            search_model.setSearchString("")
            view.setCurrentSearchResultIndex(-1)
            self._set_highlight_match_status(search_model, matched=False)
            return

        self._set_pending_highlight_page(search_model, target_page)
        if search_model.searchString() == normalized_text:
            self._apply_pending_highlight(view, search_model)
            return

        view.setCurrentSearchResultIndex(-1)
        search_model.setSearchString(normalized_text)

    def _set_pending_highlight_page(
        self,
        search_model: QPdfSearchModel,
        target_page: int | None,
    ) -> None:
        if search_model is self.preview_search_model_a:
            self.pending_highlight_page_a = target_page
            return
        self.pending_highlight_page_b = target_page

    def _pending_highlight_page(self, search_model: QPdfSearchModel) -> int | None:
        if search_model is self.preview_search_model_a:
            return self.pending_highlight_page_a
        return self.pending_highlight_page_b

    def _search_result_pages(self, search_model: QPdfSearchModel) -> list[int]:
        pages: list[int] = []
        for row in range(search_model.rowCount(QModelIndex())):
            page_value = search_model.data(
                search_model.index(row, 0),
                cast(int, QPdfSearchModel.Role.Page),
            )
            pages.append(page_value if isinstance(page_value, int) else -1)
        return pages

    def _apply_pending_highlight(self, view: QPdfView, search_model: QPdfSearchModel) -> None:
        result_pages = self._search_result_pages(search_model)
        if not result_pages:
            self._set_highlight_match_status(search_model, matched=False)
            return

        target_page = self._pending_highlight_page(search_model)
        preferred_index = _preferred_search_result_index(result_pages, target_page)
        view.setCurrentSearchResultIndex(preferred_index)
        self._set_highlight_match_status(search_model, matched=True)

    def _set_highlight_match_status(self, search_model: QPdfSearchModel, matched: bool) -> None:
        if search_model is self.preview_search_model_a:
            suffix = "matched" if matched else "no text match"
            base = self.preview_diff_a_label.text().split("|")[0].strip()
            self.preview_diff_a_label.setText(f"{base} | highlight: {suffix}")
            return

        suffix = "matched" if matched else "no text match"
        base = self.preview_diff_b_label.text().split("|")[0].strip()
        self.preview_diff_b_label.setText(f"{base} | highlight: {suffix}")

    def _apply_pending_highlight_a(self) -> None:
        self._apply_pending_highlight(self.preview_view_a, self.preview_search_model_a)

    def _apply_pending_highlight_b(self) -> None:
        self._apply_pending_highlight(self.preview_view_b, self.preview_search_model_b)

    def _on_preview_rows_inserted_a(
        self,
        _parent: QModelIndex,
        _first: int,
        _last: int,
    ) -> None:
        self._apply_pending_highlight_a()

    def _on_preview_rows_inserted_b(
        self,
        _parent: QModelIndex,
        _first: int,
        _last: int,
    ) -> None:
        self._apply_pending_highlight_b()

    def _update_preview_focus(self, item: DiffItem) -> None:
        if self.result is None:
            return

        self._jump_preview_to_page(self.preview_view_a, item.page_a)
        self._jump_preview_to_page(self.preview_view_b, item.page_b)

        highlight_a: str
        highlight_b: str
        if item.kind == "added":
            highlight_a = ""
            highlight_b = item.text_b.strip()
        elif item.kind == "removed":
            highlight_a = item.text_a.strip()
            highlight_b = ""
        else:
            highlight_a, highlight_b = _visual_diff_highlight_terms(item.text_a, item.text_b)

        page_a = "-" if item.page_a is None else str(item.page_a)
        page_b = "-" if item.page_b is None else str(item.page_b)
        line_a = "-" if item.line_a is None else str(item.line_a)
        line_b = "-" if item.line_b is None else str(item.line_b)

        self.preview_diff_a_label.setText(
            f"PDF A focus: page {page_a}, line {line_a}"
        )
        self.preview_diff_b_label.setText(
            f"PDF B focus: page {page_b}, line {line_b}"
        )

        self._set_preview_highlight(
            self.preview_view_a,
            self.preview_search_model_a,
            highlight_a,
            item.page_a,
        )
        self._set_preview_highlight(
            self.preview_view_b,
            self.preview_search_model_b,
            highlight_b,
            item.page_b,
        )

    def export_summary(self) -> None:
        if self.result is None:
            QMessageBox.information(self, "Nothing to export", "Run a comparison first.")
            return

        output_path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Save comparison summary",
            "comparison_summary.txt",
            "Text Files (*.txt);;CSV Files (*.csv);;JSON Files (*.json)",
        )
        if not output_path:
            return

        path = Path(output_path)
        if path.suffix == "":
            if "CSV" in selected_filter:
                path = path.with_suffix(".csv")
            elif "JSON" in selected_filter:
                path = path.with_suffix(".json")
            else:
                path = path.with_suffix(".txt")

        payload = self._build_export_payload()
        try:
            if path.suffix.lower() == ".csv":
                self._export_csv(path, payload)
            elif path.suffix.lower() == ".json":
                self._export_json(path, payload)
            else:
                self._export_text(path, payload)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(
                self,
                "Export failed",
                f"Could not export summary.\n\nDetails: {exc}",
            )
            return

        open_now = QMessageBox.question(
            self,
            "Export complete",
            f"Summary exported successfully to:\n{path}\n\nOpen file now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if open_now == QMessageBox.StandardButton.Yes:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _build_export_payload(self) -> dict[str, object]:
        if self.result is None:
            return {}

        timestamp = datetime.now().isoformat(timespec="seconds")
        comparison_mode = (
            "Ignore blank lines"
            if (
                self.compared_ignore_blank_lines
                if self.compared_ignore_blank_lines is not None
                else self.ignore_blank_lines_checkbox.isChecked()
            )
            else "Strict exact"
        )

        page_reports = [
            {
                "page": report.page,
                "status": report.status,
                "difference_rows": report.difference_rows,
                "line_count_a": report.line_count_a,
                "line_count_b": report.line_count_b,
            }
            for report in self.result.page_reports
        ]
        differences = [
            {
                "index": index,
                "kind": item.kind,
                "page_a": item.page_a,
                "line_a": item.line_a,
                "text_a": item.text_a,
                "page_b": item.page_b,
                "line_b": item.line_b,
                "text_b": item.text_b,
            }
            for index, item in enumerate(self.result.differences, start=1)
        ]

        return {
            "generated_at": timestamp,
            "app_version": APP_VERSION,
            "file_a": self.compared_path_a or self.file_a_input.text().strip(),
            "file_b": self.compared_path_b or self.file_b_input.text().strip(),
            "comparison_mode": comparison_mode,
            "summary": self.summary_label.text(),
            "page_reports": page_reports,
            "differences": differences,
        }

    def _export_text(self, path: Path, payload: dict[str, object]) -> None:
        page_reports = cast(list[dict[str, object]], payload["page_reports"])
        differences = cast(list[dict[str, object]], payload["differences"])
        lines = [
            "PDF Content Comparison Summary",
            "=" * 32,
            f"Generated at: {payload['generated_at']}",
            f"App version: {payload['app_version']}",
            f"File A: {payload['file_a']}",
            f"File B: {payload['file_b']}",
            f"Comparison mode: {payload['comparison_mode']}",
            "",
            str(payload["summary"]),
            "",
            "Per-page report:",
        ]

        for report in page_reports:
            lines.append(
                f"- Page {report['page']}: {report['status']} | "
                f"diff rows={report['difference_rows']} | "
                f"lines A={report['line_count_a']}, lines B={report['line_count_b']}"
            )

        lines.append("")
        lines.append("Detailed differences:")
        for item in differences:
            lines.append(
                f"{item['index']}. {str(item['kind']).upper()} | "
                f"A(p{item['page_a']},l{item['line_a']}): {item['text_a']} | "
                f"B(p{item['page_b']},l{item['line_b']}): {item['text_b']}"
            )

        path.write_text("\n".join(lines), encoding="utf-8")

    def _export_json(self, path: Path, payload: dict[str, object]) -> None:
        path.write_text(json.dumps(payload, ensure_ascii=True, indent=2), encoding="utf-8")

    def _export_csv(self, path: Path, payload: dict[str, object]) -> None:
        page_reports = cast(list[dict[str, object]], payload["page_reports"])
        differences = cast(list[dict[str, object]], payload["differences"])
        with path.open("w", encoding="utf-8", newline="") as file_obj:
            writer = csv.writer(file_obj)
            writer.writerow(["generated_at", payload["generated_at"]])
            writer.writerow(["app_version", payload["app_version"]])
            writer.writerow(["file_a", payload["file_a"]])
            writer.writerow(["file_b", payload["file_b"]])
            writer.writerow(["comparison_mode", payload["comparison_mode"]])
            writer.writerow(["summary", payload["summary"]])
            writer.writerow([])
            writer.writerow(["page_reports"])
            writer.writerow(["page", "status", "difference_rows", "line_count_a", "line_count_b"])
            for report in page_reports:
                writer.writerow(
                    [
                        report["page"],
                        report["status"],
                        report["difference_rows"],
                        report["line_count_a"],
                        report["line_count_b"],
                    ]
                )

            writer.writerow([])
            writer.writerow(["differences"])
            writer.writerow(
                [
                    "index",
                    "kind",
                    "page_a",
                    "line_a",
                    "text_a",
                    "page_b",
                    "line_b",
                    "text_b",
                ]
            )
            for item in differences:
                writer.writerow(
                    [
                        item["index"],
                        item["kind"],
                        item["page_a"],
                        item["line_a"],
                        item["text_a"],
                        item["page_b"],
                        item["line_b"],
                        item["text_b"],
                    ]
                )


def run() -> None:
    app = QApplication([])
    window = MainWindow()
    window.show()
    app.exec()
