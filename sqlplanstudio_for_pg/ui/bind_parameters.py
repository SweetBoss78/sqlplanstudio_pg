"""Ask for bind parameter values and write them into the SQL editor before the SQL is run."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QHeaderView, QLabel, QPlainTextEdit,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from common.i18n import msg
from common.ui_theme import themed_style
from ..services.bind_parameters import (AUTO, DATETIME, NUMBER, TEXT, Value, find_parameters, is_valid,
                                        parameter_edits, read_values)
from .auto_tuning_section import Section
from .i18n import action as ui_action
from .icons import DialogFooter, apply_button_icon


NAME, VALUE, KIND, PLACE = range(4)


class BindParametersDialog(QDialog):
    def __init__(self, parameters, parent=None):
        super().__init__(parent)
        self._parameters, self._filling = parameters, False
        self.setWindowTitle(msg('파라미터 입력'))
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.resize(780, min(720, 400 + 38 * len(parameters)))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        heading = QLabel(msg('파라미터 {count}개가 감지되었습니다. 값을 입력하면 SQL 창의 SQL에 채워 넣고 실행합니다.', count=len(parameters)))
        heading.setWordWrap(True)
        layout.addWidget(heading)

        paste = Section(msg('값 한 번에 넣기'))
        self.list_edit = QPlainTextEdit()
        self.list_edit.setFixedHeight(64)
        self.list_edit.setTabChangesFocus(True)
        self.list_edit.setPlaceholderText(msg("예: a, b, 2024-12-30  (콤마로 구분해 순서대로)"))
        self.list_edit.setAccessibleName(msg('값 한 번에 넣기'))
        paste.body.addWidget(self.list_edit)
        self.list_status = QLabel(msg('APM의 값 목록, PostgreSQL 로그의 Parameters, MyBatis 로그의 Parameters를 그대로 붙여 넣을 수 있습니다.'))
        self.list_status.setWordWrap(True)
        paste.body.addWidget(self.list_status)
        layout.addWidget(paste)

        section = Section(msg('파라미터별 값'), inset=0)
        self.table = QTableWidget(len(parameters), 4)
        self.table.setHorizontalHeaderLabels([msg('파라미터'), msg('값'), msg('형식'), msg('사용 위치')])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(PLACE, QHeaderView.ResizeMode.Stretch)
        for column, width in ((NAME, 100), (VALUE, 210), (KIND, 110)):
            self.table.setColumnWidth(column, width)
        self.kinds = []
        for row, parameter in enumerate(parameters):
            for column, text in ((NAME, parameter.label), (VALUE, ''), (PLACE, parameter.context)):
                item = QTableWidgetItem(text)
                if column != VALUE:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    item.setToolTip(text)
                self.table.setItem(row, column, item)
            kind = QComboBox()
            for text, data in ((msg('자동'), AUTO), (msg('문자'), TEXT), (msg('숫자'), NUMBER), (msg('날짜·시각'), DATETIME)):
                kind.addItem(text, data)
            kind.setAccessibleName(f"{parameter.label} {msg('형식')}")
            kind.currentIndexChanged.connect(self._refresh)
            self.table.setCellWidget(row, KIND, kind)
            self.kinds.append(kind)
        section.body.addWidget(self.table)
        layout.addWidget(section, 1)

        self.hint = QLabel()
        self.hint.setWordWrap(True)
        themed_style(self.hint, 'color: @secondary@;')
        layout.addWidget(self.hint)
        footer = DialogFooter()
        footer.add_button(ui_action('action.cancel'), self.reject)
        self.run_button = footer.add_button(msg('실행'), self.accept, default=True)
        apply_button_icon(self.run_button, 'check')
        layout.addWidget(footer)

        self.table.itemChanged.connect(self._refresh)
        self.list_edit.textChanged.connect(self._read_list)
        self._refresh()
        self.list_edit.setFocus()

    def _set_values(self, values):
        self._filling = True
        try:
            for row, value in values.items():
                self.table.item(row, VALUE).setText(value.text)
                self.kinds[row].setCurrentIndex(self.kinds[row].findData(value.kind))
        finally:
            self._filling = False

    def _read_list(self):
        text = self.list_edit.toPlainText()
        if not text.strip():
            return
        values, count = read_values(text, self._parameters)
        self._set_values({row: values.get(row, Value('')) for row in range(len(self._parameters))})
        self.list_status.setText(
            msg('값 {count}개를 읽어 아래에 채웠습니다.', count=count) if count == len(self._parameters) else
            msg('값은 {count}개인데 파라미터는 {parameters}개입니다. 아래에 채워진 값을 확인하세요.',
                count=count, parameters=len(self._parameters)))
        self._refresh()

    def values(self):
        return [Value(self.table.item(row, VALUE).text(), kind.currentData()) for row, kind in enumerate(self.kinds)]

    def _refresh(self, *_):
        if self._filling:
            return
        missing = [parameter.label for parameter, value in zip(self._parameters, self.values()) if not is_valid(value)]
        self.run_button.setEnabled(not missing)
        self.hint.setText(msg('값이 없거나 형식에 맞지 않는 파라미터: {names}', names=', '.join(missing)) if missing else
                          msg('NULL은 값에 NULL이라고 입력하고, 빈 문자열은 형식을 문자로 바꾸고 비워 두세요.'))


def _write_values(editor, begin, length, edits, selected):
    """Replace the parameters in one undo step; begin and the edits count characters, Qt counts UTF-16 units."""
    text = editor.toPlainText()

    def place(cursor, start, end):
        cursor.setPosition(len(text[:start].encode('utf-16-le')) // 2)
        cursor.setPosition(len(text[:end].encode('utf-16-le')) // 2, QTextCursor.MoveMode.KeepAnchor)

    whole, cursor = QTextCursor(editor.document()), QTextCursor(editor.document())
    place(whole, begin, begin + length)
    start, tail = whole.selectionStart(), editor.document().characterCount() - whole.selectionEnd()
    cursor.beginEditBlock()
    for edit_start, edit_end, value in reversed(edits):
        place(cursor, begin + edit_start, begin + edit_end)
        cursor.insertText(value)
    cursor.endEditBlock()
    if selected:
        cursor.setPosition(start)
        cursor.setPosition(editor.document().characterCount() - tail, QTextCursor.MoveMode.KeepAnchor)
        editor.setTextCursor(cursor)


def enter_parameters(window, sql):
    """Fill the parameters of the SQL about to run into the editor. Return False if cancelled."""
    parameters = find_parameters(sql)
    if not parameters:
        return True
    dialog = BindParametersDialog(parameters, window)
    try:
        if dialog.exec() != QDialog.DialogCode.Accepted or window._closing:
            return False
        values = dialog.values()
    finally:
        dialog.deleteLater()
    document, end, selected = window.sql_editor.execution_source
    begin = end - len(sql)
    if window.sql_editor.toPlainText() != document or begin < 0 or document[begin:end] != sql:
        raise ValueError(msg('SQL이 바뀌어 파라미터 값을 채우지 못했습니다. 다시 실행하세요.'))
    _write_values(window.sql_editor, begin, len(sql), parameter_edits(sql, parameters, values), selected)
    return True
