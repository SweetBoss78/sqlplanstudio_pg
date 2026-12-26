"""오브젝트 조회 작업과 독립적인 Text·HTML Preview 창."""

from .i18n import tr, action as ui_action

from datetime import datetime

from PyQt6.QtCore import QEvent, QThread, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QTextCursor, QTextDocument
from common.ui_fonts import apply_code_font
from common.ui_theme import theme_color, themed_style, on_theme_changed
from PyQt6.QtWidgets import QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QTabBar, QTableWidget, QTabWidget, QTextEdit, QVBoxLayout, QWidget

from common.db_objects import DBObject, ObjectInfo, fetch_object_info, lookup_objects
from common.db_profiles import PostgreSQLProfile
from common.text_tables import format_text_table
from common.ui_native_preview import NativeMarkdownPreview
from common.ui_panels import panel_header
from .icons import DialogFooter, apply_button_icon
from .table_header_sort import TableHeaderSort


class ObjectInfoWorker(QThread):
    def __init__(self, profile: PostgreSQLProfile, schema: str | None, name: str, selected: DBObject | None = None, parent=None, *, section_names: tuple[str, ...] | None = None):
        super().__init__(parent)
        self.profile, self.schema, self.name, self.selected = profile, schema, name, selected
        self.section_names = section_names
        self.objects: list[DBObject] = []
        self.info: ObjectInfo | None = None
        self.error = ""

    def run(self) -> None:
        try:
            if self.selected is None:
                self.objects = lookup_objects(self.profile, self.schema, self.name)
            else:
                if getattr(self,'analysis_info',False):
                    from ..services.table_analysis_info import fetch_analysis_info
                    self.info,self.analysis_snapshot=fetch_analysis_info(self.profile,self.selected)
                else:
                    self.info = fetch_object_info(self.profile, self.selected, section_names=self.section_names)
        except ValueError as error:
            self.error = str(error)
        except ImportError:
            self.error = tr('ui.explain_worker.postgresql_driver_not_found_install_psycopg_bina_6e1e9cb9')
        except Exception:
            self.error = tr('ui.object_info.object_lookup_failed_check_the_db_profile_metada_d1e2fd16')


def _object_cell(value: object) -> str:
    if isinstance(value, datetime):
        return value.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    return "—" if value is None else str(value)


def object_documents(info: ObjectInfo) -> tuple[str, str]:
    text_parts, md_parts = [], []
    for section in info.sections:
        rows = [[_object_cell(value) for value in row] for row in section.rows]
        # Text는 긴 정의·주석을 잘라내지 않고 그대로 표시한다.
        text_parts.append(f"[{section.title}]")
        text_parts.append(format_text_table(section.headers, rows))
        if not rows:
            text_parts.append(tr('ui.object_info.none_04917bcf'))
        text_parts.append("")
        md_parts.extend([f"## {section.title}", "| " + " | ".join(section.headers) + " |",
                         "| " + " | ".join("---" for _ in section.headers) + " |"])
        md_parts.extend("| " + " | ".join(_md_cell(value) for value in row) + " |" for row in rows)
        if not rows:
            md_parts.append(tr('ui.object_info.none_ac1604c6'))
        md_parts.append("")
    return "\n".join(text_parts), "\n".join(md_parts)


def _md_cell(value: str) -> str:
    import html
    value = html.escape(value)
    for character in ("\\", "|", "*", "_", "[", "]", "`", "~"):
        value = value.replace(character, "\\" + character)
    return " ".join(value.splitlines())


class ObjectInfoPanel(QWidget):
    reference_info_requested = pyqtSignal(str)

    def __init__(self, info: ObjectInfo, parent=None) -> None:
        super().__init__(parent)
        self._info = info
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(0)
        header = panel_header()
        actions = QHBoxLayout(header)
        actions.setContentsMargins(8, 5, 8, 5)
        actions.setSpacing(12)
        self._view_tab_bar = QTabBar()
        self._view_tab_bar.setObjectName("objectViewTabs")
        self._view_tab_bar.setAccessibleName(tr('ui.object_info.object_view_mode_94d598f4'))
        self._view_tab_bar.setDocumentMode(True)
        self._view_tab_bar.setExpanding(False)
        self._view_tab_bar.setFixedHeight(32)
        actions.addWidget(self._view_tab_bar)
        actions.addStretch()
        reference_group = QFrame()
        reference_group.setObjectName("referenceControls")
        reference_group.setStyleSheet(
            "QFrame#referenceControls { background: transparent; border: none; }"
        )
        reference_layout = QHBoxLayout(reference_group)
        reference_layout.setContentsMargins(0, 0, 0, 0)
        reference_layout.setSpacing(10)
        reference_label = QLabel(tr('ui.object_info.ref_info_0a0f669b'))
        themed_style(reference_label, 'color: @secondary@; background: transparent; border: none;')
        reference_layout.addWidget(reference_label)
        self.set_reference_button = QPushButton(tr('ui.object_info.set_ref_info_4f60a70b'))
        apply_button_icon(self.set_reference_button, 'copy')
        self.set_reference_button.setAutoDefault(False)
        self.set_reference_button.setFixedHeight(32)
        self.set_reference_button.setToolTip(tr('ui.object_info.add_the_selected_object_information_to_report_re_6675f8d2'))
        self._reference_checks = {}
        for name in ("Table", "Index", "Column"):
            checkbox = QCheckBox(tr('object.section.' + name.lower()))
            checkbox.setChecked(name == "Index")
            checkbox.toggled.connect(self._update_reference_button)
            self._reference_checks[name] = checkbox
            reference_layout.addWidget(checkbox)
        reference_layout.addWidget(self.set_reference_button)
        self.set_reference_button.clicked.connect(self._set_reference_info)
        actions.addWidget(reference_group)
        layout.addWidget(header)
        text, markdown = object_documents(info)
        tabs = QTabWidget()
        tabs.setProperty("attachedBody", True)
        self._tabs = tabs
        self._pending_scroll_reset = {0, 1}
        source = QPlainTextEdit()
        source.setReadOnly(True)
        source.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        apply_code_font(source)
        source.setPlainText(text)
        preview = NativeMarkdownPreview(tabs,table_column_limits={
            'Most Common Values':320,'Most Common Freqs':260},
            table_font_role='code',heading_font_role='header')
        self._preview = preview
        preview.word_selected.connect(self._highlight_word)
        self._word_viewports = {source.viewport(): source}
        self._word_source = None
        for viewport in self._word_viewports:
            viewport.installEventFilter(self)
        tabs.addTab(preview, tr('common.markdown_preview.native_preview'))
        tabs.addTab(source, tr('ui.object_info.text_c3328c39'))
        for index in range(tabs.count()):
            self._view_tab_bar.addTab(tabs.tabText(index))
        tabs.tabBar().hide()
        self._view_tab_bar.currentChanged.connect(tabs.setCurrentIndex)
        tabs.currentChanged.connect(self._view_tab_bar.setCurrentIndex)
        preview.set_markdown(markdown)
        # The preview builds one table per section, in the same order.
        for table, section in zip(preview.findChildren(QTableWidget), info.sections):
            table.header_sort = TableHeaderSort(table, section.rows)
        tabs.setCurrentIndex(0)
        tabs.currentChanged.connect(self._reset_initial_scroll)
        layout.addWidget(tabs, 1)
        self.progress_label = QLabel()
        self.progress_label.setTextFormat(Qt.TextFormat.PlainText)
        self.progress_label.setWordWrap(True)
        themed_style(self.progress_label, 'background: transparent; color: @secondary@; border: none;')
        layout.addWidget(self.progress_label)
        self._highlighted_word = ''
        on_theme_changed(self, self._refresh_word_theme)

    def _refresh_word_theme(self):
        self._highlight_word(self._highlighted_word)

    def _update_reference_button(self, _checked: bool) -> None:
        self.set_reference_button.setEnabled(any(checkbox.isChecked() for checkbox in self._reference_checks.values()))

    def _set_reference_info(self) -> None:
        sections = tuple(
            section for section in self._info.sections
            if self._reference_checks[section.title].isChecked()
        )
        if sections:
            text, _markdown = object_documents(ObjectInfo(self._info.selected, self._info.table_name, sections))
            self.reference_info_requested.emit(text)
            self.progress_label.setText(
                tr('ui.object_info.added_information_to_report_references_b585f819', p0=', '.join(section.title for section in sections))
            )

    def eventFilter(self, watched, event) -> bool:
        if (
            event.type() == QEvent.Type.MouseButtonDblClick
            and watched in self._word_viewports
            and event.button() == Qt.MouseButton.LeftButton
        ):
            self._word_source = self._word_viewports[watched]
            # 기본 더블클릭 단어 선택이 끝난 다음 강조 표시를 갱신한다.
            QTimer.singleShot(0, self._highlight_selected_word)
        return super().eventFilter(watched, event)

    def _highlight_selected_word(self) -> None:
        if self._word_source is None:
            return
        word = self._word_source.textCursor().selectedText().strip()
        self._highlight_word(word)

    def _highlight_word(self, word: str) -> None:
        self._highlighted_word = word
        self._preview.highlight_word(word)
        flags = QTextDocument.FindFlag.FindWholeWords | QTextDocument.FindFlag.FindCaseSensitively
        for browser in self._word_viewports.values():
            selections = []
            cursor = QTextCursor(browser.document())
            while word:
                cursor = browser.document().find(word, cursor, flags)
                if cursor.isNull():
                    break
                selection = QTextEdit.ExtraSelection()
                selection.cursor = cursor
                selection.format.setBackground(QColor(theme_color('match_bg')))
                selection.format.setForeground(QColor(theme_color('match_text')))
                selections.append(selection)
            browser.setExtraSelections(selections)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, self._reset_initial_scroll)

    def _reset_initial_scroll(self, index: int | None = None) -> None:
        index = self._tabs.currentIndex() if index is None else index
        if index not in self._pending_scroll_reset:
            return
        browser = self._tabs.widget(index)
        if isinstance(browser, NativeMarkdownPreview):
            browser.reset_scroll()
        else:
            browser.moveCursor(QTextCursor.MoveOperation.Start)
            browser.verticalScrollBar().setValue(0)
            browser.horizontalScrollBar().setValue(0)
        self._pending_scroll_reset.discard(index)


class ObjectInfoDialog(QDialog):
    """Compatibility host for standalone metadata previews."""
    reference_info_requested=pyqtSignal(str)

    def __init__(self,info,parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('ui.object_info.object_1cf7a76d',p0=info.selected.display_name))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint,True)
        self.setSizeGripEnabled(True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose,True)
        self.resize(1100,650)
        layout=QVBoxLayout(self)
        self.panel=ObjectInfoPanel(info,self)
        self.panel.reference_info_requested.connect(self.reference_info_requested.emit)
        layout.addWidget(self.panel,1)
        footer=DialogFooter()
        self.close_button=footer.add_button(ui_action('action.close'),self.reject)
        layout.addWidget(footer)
