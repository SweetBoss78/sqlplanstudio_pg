"""Markdown 문서의 미리보기와 원문을 표시하는 공통 팝업."""

from common.i18n import tr, action as ui_action, enabled, msg

from pathlib import Path
import re

from PySide6.QtCore import QIODevice, QSaveFile, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QPainter, QTextCursor
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QTabBar, QTabWidget, QVBoxLayout, QWidget

from .markdown_html import markdown_html
from .ui_native_preview import NativeMarkdownPreview
from .ui_panels import panel_header
from .ui_dialog_footer import DialogFooter
from .ui_fonts import apply_code_font


def export_file_name(name: str | None) -> str:
    """A safe file name without extension."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", (name or msg("튜닝결과서")).strip()).rstrip(". ")
    if re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", name, re.IGNORECASE):
        name = "_" + name
    return name[:200].rstrip(". ") or msg("튜닝결과서")


def save_bytes(path, data: bytes) -> None:
    """Replace the file only when everything was written; otherwise raise OSError."""
    output = QSaveFile(str(path))
    if not output.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(output.errorString())
    if output.write(data) != len(data):
        error = output.errorString()
        output.cancelWriting()
        raise OSError(error)
    if not output.commit():
        raise OSError(output.errorString())


class _FileLabel(QLabel):
    """One line; a name that is too long loses its middle, so the extension stays visible."""

    def minimumSizeHint(self):
        return QSize(60, super().minimumSizeHint().height())

    def paintEvent(self, _event):
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideMiddle, self.width())
        QPainter(self).drawText(self.rect(), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)


class MarkdownPreviewDialog(QDialog):
    def __init__(self, title: str, markdown: str, parent=None, *, export_name: str | None = None,
                 html_export=None, export_folder=None) -> None:
        """export_folder returns the folder that the save window opens in; it is created when missing."""
        super().__init__(parent)
        self._export_folder = export_folder
        self._html_export = html_export or (lambda text: markdown_html(text, embed_source=True))
        self.setWindowTitle(title)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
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
        self._comparison = None
        layout.addWidget(self.tabs, 1)
        footer = DialogFooter()
        self.footer = footer
        saved = QWidget()
        saved_row = QHBoxLayout(saved)
        saved_row.setContentsMargins(0, 0, 0, 0)
        saved_row.setSpacing(8)
        self.export_status = _FileLabel()
        self.export_status.setTextFormat(Qt.TextFormat.PlainText)
        saved_row.addWidget(self.export_status)
        self.open_file_button = QPushButton(ui_action('action.open_file', fallback='Open File'))
        self.open_folder_button = QPushButton(ui_action('action.open_folder', fallback='Open Folder'))
        for button, folder in ((self.open_file_button, False), (self.open_folder_button, True)):
            button.setAutoDefault(False)
            button.setFixedHeight(32)
            button.clicked.connect(lambda _checked=False, folder=folder: self._open_saved(folder))
            saved_row.addWidget(button)
        saved_row.addStretch(1)
        footer.add_left_widget(saved, stretch=1)
        self.export_md_button = footer.add_button(ui_action('action.export_md', fallback='Export MD'), lambda: self._export("md"))
        self.export_html_button = footer.add_button(ui_action('action.export_html', fallback='Export HTML'), lambda: self._export("html"))
        footer.add_button(ui_action('action.close', fallback='Close'), self.close)
        layout.addWidget(footer)
        self.set_markdown(markdown, export_name=export_name)

    def set_markdown(self, markdown: str, *, export_name: str | None = None) -> None:
        self._markdown = markdown
        self._export_name = export_file_name(export_name)
        self._show_saved(None)
        self.preview.set_markdown(markdown)
        self.source.setPlainText(markdown)
        self._pending_scroll_reset = {self.preview, self.source}
        QTimer.singleShot(0, self._reset_initial_scroll)

    def set_comparison(self, title: str = "", widget=None) -> None:
        """Show a view of the caller's own between the preview and the source; without a widget, remove it."""
        if self._comparison is not None:
            index = self.tabs.indexOf(self._comparison)
            self.tabs.setCurrentIndex(0)
            self.tabs.removeTab(index)
            self._view_tab_bar.removeTab(index)
            self._comparison.deleteLater()
        self._comparison = widget
        if widget is not None:
            self.tabs.insertTab(1, widget, title)
            self._view_tab_bar.insertTab(1, title)

    def _initial_path(self, name: str) -> str:
        if self._export_folder is None:
            return name
        folder = Path(self._export_folder())
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            # The user can still pick another folder in the save window.
            return name
        return str(folder / name)

    def _export(self, extension: str) -> None:
        label = "MD" if extension == "md" else "HTML"
        title = tr('dialog.export_title', fallback='Export {format}', format=label)
        file_filter = "Markdown (*.md)" if extension == "md" else "HTML (*.html)"
        dialog = QFileDialog(self, title, self._initial_path(f"{self._export_name}.{extension}"), file_filter)
        if enabled():
            dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setFileMode(QFileDialog.FileMode.AnyFile)
        dialog.setDefaultSuffix(extension)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self._show_saved(None)
        path = dialog.selectedFiles()[0]
        content = self._markdown if extension == "md" else self._html_export(self._markdown)
        try:
            save_bytes(path, content.encode("utf-8"))
        except OSError as error:
            QMessageBox.warning(self, title, tr('common.markdown_preview.could_not_save_the_file_13628544', fallback='파일을 저장하지 못했습니다.\n{p0}', p0=str(error)))
            return
        self._show_saved(Path(path))

    def _show_saved(self, path: Path | None) -> None:
        """Name the exported file and offer to open it; None hides both."""
        self._saved_path = path
        self.export_status.setText('' if path is None else tr(
            'common.markdown_preview.saved_1f8fa521', fallback='저장 완료: {p0}', p0=path.name))
        self.export_status.setToolTip('' if path is None else str(path))
        self.open_file_button.setVisible(path is not None)
        self.open_folder_button.setVisible(path is not None)

    def _open_saved(self, folder: bool) -> None:
        path = self._saved_path.parent if folder else self._saved_path
        if not path.exists() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.warning(self, self.windowTitle(), tr(
                'common.markdown_preview.could_not_open', fallback='열지 못했습니다.\n{p0}', p0=str(path)))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, self._reset_initial_scroll)

    def _reset_initial_scroll(self, index: int | None = None) -> None:
        index = self.tabs.currentIndex() if index is None else index
        view = self.tabs.widget(index)
        if view not in self._pending_scroll_reset:
            return
        if isinstance(view, NativeMarkdownPreview):
            view.reset_scroll()
        else:
            view.moveCursor(QTextCursor.MoveOperation.Start)
            view.verticalScrollBar().setValue(0)
            view.horizontalScrollBar().setValue(0)
        self._pending_scroll_reset.discard(view)
