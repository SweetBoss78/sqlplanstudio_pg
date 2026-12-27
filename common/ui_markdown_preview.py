"""Markdown 문서의 미리보기와 원문을 표시하는 공통 팝업."""

from common.i18n import tr, action as ui_action, enabled, msg

from pathlib import Path
import re

from PyQt6.QtCore import QIODevice, QSaveFile, Qt, QTimer
from PyQt6.QtGui import QTextCursor
from PyQt6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QTabBar, QTabWidget, QVBoxLayout

from .markdown_html import markdown_html
from .ui_native_preview import NativeMarkdownPreview
from .ui_panels import panel_header
from .ui_dialog_footer import DialogFooter
from .ui_fonts import apply_code_font


class MarkdownPreviewDialog(QDialog):
    def __init__(self, title: str, markdown: str, parent=None, *, export_name: str | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(False)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.resize(1100, 750)
        layout = QVBoxLayout(self)
        layout.setSpacing(0)
        header = panel_header()
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(8, 5, 8, 5)
        self._view_tab_bar = QTabBar()
        self._view_tab_bar.setDocumentMode(True)
        self._view_tab_bar.setExpanding(False)
        self._view_tab_bar.setFixedHeight(32)
        header_layout.addWidget(self._view_tab_bar)
        header_layout.addStretch()
        layout.addWidget(header)
        self.tabs = QTabWidget()
        self.tabs.setProperty("attachedBody", True)
        self.preview = NativeMarkdownPreview(self.tabs)
        self.source = QPlainTextEdit()
        self.source.setReadOnly(True)
        self.source.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        apply_code_font(self.source)
        self.tabs.addTab(self.preview, tr('common.markdown_preview.native_preview', fallback='Preview'))
        self.tabs.addTab(self.source, tr('common.markdown_preview.markdown_23e67fce', fallback='Markdown'))
        for index in range(self.tabs.count()):
            self._view_tab_bar.addTab(self.tabs.tabText(index))
        self.tabs.tabBar().hide()
        self._view_tab_bar.currentChanged.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(self._view_tab_bar.setCurrentIndex)
        self.tabs.currentChanged.connect(self._reset_initial_scroll)
        layout.addWidget(self.tabs, 1)
        footer = DialogFooter()
        self.footer = footer
        self.export_status = QLabel()
        self.export_status.setTextFormat(Qt.TextFormat.PlainText)
        self.export_status.setWordWrap(True)
        footer.add_left_widget(self.export_status, stretch=1)
        self.export_md_button = footer.add_button(ui_action('action.export_md', fallback='Export MD'), lambda: self._export("md"))
        self.export_html_button = footer.add_button(ui_action('action.export_html', fallback='Export HTML'), lambda: self._export("html"))
        footer.add_button(ui_action('action.close', fallback='Close'), self.close)
        layout.addWidget(footer)
        self.set_markdown(markdown, export_name=export_name)

    def set_markdown(self, markdown: str, *, export_name: str | None = None) -> None:
        self._markdown = markdown
        export_name = export_name or msg("튜닝결과서")
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", export_name.strip()).rstrip(". ")
        if re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", name, re.IGNORECASE):
            name = "_" + name
        self._export_name = name[:200].rstrip(". ") or msg("튜닝결과서")
        self.export_status.clear()
        self.export_status.setToolTip("")
        self.preview.set_markdown(markdown)
        self.source.setPlainText(markdown)
        self._pending_scroll_reset = {0, 1}
        QTimer.singleShot(0, self._reset_initial_scroll)

    def _export(self, extension: str) -> None:
        label = "MD" if extension == "md" else "HTML"
        title = tr('dialog.export_title', fallback='Export {format}', format=label)
        file_filter = "Markdown (*.md)" if extension == "md" else "HTML (*.html)"
        dialog = QFileDialog(self, title, f"{self._export_name}.{extension}", file_filter)
        if enabled():
            dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setFileMode(QFileDialog.FileMode.AnyFile)
        dialog.setDefaultSuffix(extension)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.export_status.clear()
        self.export_status.setToolTip("")
        path = dialog.selectedFiles()[0]
        content = self._markdown if extension == "md" else markdown_html(self._markdown, embed_source=True)
        data = content.encode("utf-8")
        output = QSaveFile(path)
        if not output.open(QIODevice.OpenModeFlag.WriteOnly):
            QMessageBox.warning(self, title, tr('common.markdown_preview.could_not_save_the_file_13628544', fallback='파일을 저장하지 못했습니다.\n{p0}', p0=output.errorString()))
            return
        if output.write(data) != len(data):
            error = output.errorString()
            output.cancelWriting()
            QMessageBox.warning(self, title, tr('common.markdown_preview.could_not_save_the_file_13628544', fallback='파일을 저장하지 못했습니다.\n{p0}', p0=error))
            return
        if not output.commit():
            QMessageBox.warning(self, title, tr('common.markdown_preview.could_not_save_the_file_13628544', fallback='파일을 저장하지 못했습니다.\n{p0}', p0=output.errorString()))
            return
        self.export_status.setText(tr('common.markdown_preview.saved_1f8fa521', fallback='저장 완료: {p0}', p0=Path(path).name))
        self.export_status.setToolTip(path)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, self._reset_initial_scroll)

    def _reset_initial_scroll(self, index: int | None = None) -> None:
        index = self.tabs.currentIndex() if index is None else index
        if index not in self._pending_scroll_reset:
            return
        view = self.tabs.widget(index)
        if isinstance(view, NativeMarkdownPreview):
            view.reset_scroll()
        else:
            view.moveCursor(QTextCursor.MoveOperation.Start)
            view.verticalScrollBar().setValue(0)
            view.horizontalScrollBar().setValue(0)
        self._pending_scroll_reset.discard(index)
