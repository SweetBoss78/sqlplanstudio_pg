"""XML 정의에 따른 입력 양식의 열 배치와 XML 편집 창."""

from common.i18n import tr, action as ui_action

from pathlib import Path

from PySide6.QtCore import QDate, QEvent, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QDateEdit, QDialog, QGridLayout, QLabel, QLineEdit,
    QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget, QLayout,
)

from .xml_forms import FORM_CONSTANTS, FormDefinition, XmlFormError, load_form, save_form
from .ui_dialog_footer import DialogFooter
from .ui_fonts import apply_code_font


class _DateInput(QDateEdit):
    """빈 날짜를 자리표시자로 표시하고 달력으로 선택하는 컨트롤."""

    def __init__(self, value: str, placeholder: str) -> None:
        super().__init__()
        self.setDisplayFormat("yyyy-MM-dd")
        self.setCalendarPopup(True)
        self.setMinimumDate(QDate(1, 1, 1))
        self.setSpecialValueText(placeholder or "YYYY-MM-DD")
        self.calendarWidget().installEventFilter(self)
        chosen = QDate.currentDate() if value == "NOW" else QDate.fromString(value, "yyyy-MM-dd")
        self.setDate(chosen if chosen.isValid() else self.minimumDate())

    def value(self) -> str:
        return "" if self.date() == self.minimumDate() else self.date().toString("yyyy-MM-dd")

    def clear(self) -> None:
        self.setDate(self.minimumDate())

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Delete or (
            event.key() == Qt.Key.Key_Backspace and self.lineEdit().selectedText() == self.text()
        ):
            self.clear()
            event.accept()
            return
        super().keyPressEvent(event)

    def stepBy(self, steps: int) -> None:
        if not self.value():
            self.setDate(QDate.currentDate())
        else:
            super().stepBy(steps)

    def eventFilter(self, watched, event) -> bool:
        if (
            event.type() == QEvent.Type.Show and self.calendarPopup()
            and watched is self.calendarWidget() and not self.value()
        ):
            today = QDate.currentDate()
            self.calendarWidget().setCurrentPage(today.year(), today.month())
        return super().eventFilter(watched, event)


class _XmlTemplateDialog(QDialog):
    saved = Signal(object)

    def __init__(self, path: Path, text: str, parent=None, *, locale='en') -> None:
        super().__init__(parent)
        self._path = path
        self._locale = locale
        self.setWindowTitle(tr('common.form.edit_json', fallback='Edit JSON — {name}', name=path.name) if path.suffix == '.json' else tr('common.xml_form.edit_xml_c476092d', fallback='Edit XML — {p0}', p0=path.name))
        self.setModal(True)
        self.resize(1000, 650)
        layout = QVBoxLayout(self)
        layout.setSpacing(0)
        hint = QLabel(
            tr('common.form.json_hint', fallback='Edit labels, tooltips and placeholders by language (en, ko, ja, zh_CN). Keep field IDs and option values stable. Date defaults: NOW or YYYY-MM-DD (empty). Computed defaults: SQLTIME, SQLBUFFERS.') if path.suffix == '.json' else tr('common.xml_form.supported_types_text_combo_and_date_for_date_fie_8cdef66f', fallback='type은 text·combo·date를 지원합니다. date의 default=NOW는 오늘, YYYY-MM-DD는 빈 날짜입니다.\ntext의 default=SQLTIME·SQLBUFFERS는 등록한 Before·After의 실행시간·Buffers 비교값입니다.')
        )
        hint.setWordWrap(True)
        hint.setContentsMargins(0, 0, 0, 8)
        layout.addWidget(hint)
        self.editor = QPlainTextEdit()
        apply_code_font(self.editor)
        self.editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.editor.setPlainText(text)
        self.editor.setAccessibleName(path.name)
        layout.addWidget(self.editor, 1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        footer = DialogFooter()
        footer.add_left_widget(self.status, stretch=1)
        footer.add_button(ui_action('action.save_apply', fallback='Save && Apply'), self._save)
        footer.add_button(ui_action('action.cancel', fallback='취소'), self.reject)
        layout.addWidget(footer)

    def _save(self) -> None:
        try:
            definition = save_form(self._path, self.editor.toPlainText(), locale=self._locale)
        except XmlFormError as error:
            self.status.setText(str(error))
            return
        self.saved.emit(definition)
        self.accept()


class XmlInputForm(QWidget):
    title_changed = Signal(str)

    def __init__(self, path: Path, parent=None, *, locale='en', scrollable=True) -> None:
        super().__init__(parent)
        self._path = path
        self._locale = locale
        self._label_aliases = {}
        self._option_aliases = {}
        self._option_values = {}
        self.title = tr('common.xml_form.basic_information_d9b2c885', fallback='기본정보')
        self._columns = 1
        self._grid: QGridLayout | None = None
        self._labels: dict[str, QLabel] = {}
        self._constant_values: dict[str, str] = {}
        self._constant_fields: dict[str, str] = {}
        self._inputs: dict[str, QLineEdit | QComboBox | _DateInput] = {}
        self._defaults: dict[str, str] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea() if scrollable else None
        if self.scroll is not None:
            self.scroll.setWidgetResizable(True)
            layout.addWidget(self.scroll, 1)
        else:
            body = QWidget()
            self._inline_layout = QVBoxLayout(body)
            self._inline_layout.setContentsMargins(0, 0, 0, 0)
            self._inline_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
            layout.addWidget(body)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.hide()
        layout.addWidget(self.status)
        try:
            self._apply_definition(load_form(path, locale=locale))
        except XmlFormError as error:
            self._show_status(str(error))

    def values(self) -> dict[str, str]:
        return {
            identifier: (
                widget.value() if isinstance(widget, _DateInput) else
                widget.currentText() if isinstance(widget, QComboBox) else widget.text()
            )
            for identifier, widget in self._inputs.items()
        }

    def labeled_values(self) -> tuple[tuple[str, str], ...]:
        values = self.values()
        return tuple((self._labels[identifier].text(), value) for identifier, value in values.items())

    def set_text_value(self, identifier: str, value: str) -> None:
        widget = self._inputs.get(identifier)
        if isinstance(widget, QLineEdit):
            widget.setText(value)

    def reset_to_defaults(self) -> None:
        values = {}
        for identifier, widget in self._inputs.items():
            value = self._defaults.get(identifier, "")
            if identifier in self._constant_fields:
                value = ""
            elif isinstance(widget, _DateInput):
                if value == "NOW":
                    value = QDate.currentDate().toString("yyyy-MM-dd")
                elif value == "YYYY-MM-DD":
                    value = ""
            values[identifier] = value
        self._constant_values.clear()
        self.set_values(values)
        self.status.hide()

    def prepare_labeled_values(self, values: dict[str, str]) -> dict[str, str]:
        """Validate report values against the current form before changing UI."""
        if not any(alias in values for aliases in self._label_aliases.values() for alias in aliases):
            raise ValueError(tr('common.xml_form.the_report_fields_do_not_match_the_current_input_8c8882bb', fallback='보고서의 기본정보와 현재 입력 양식의 항목명이 일치하지 않습니다.'))
        prepared = {}
        for identifier, widget in self._inputs.items():
            label = self._labels[identifier].text()
            fallback = self._defaults.get(identifier, "") if isinstance(widget, QComboBox) else ""
            value = next((values[alias] for alias in self._label_aliases[identifier] if alias in values), fallback)
            if isinstance(widget, QComboBox):
                value = self._option_aliases[identifier].get(value, value)
            if isinstance(widget, QComboBox) and widget.findText(value) < 0:
                raise ValueError(tr('common.form.invalid_option', fallback="{label}: '{value}' is not an option in the current form. Check the template.", label=label, value=value))
            if isinstance(widget, _DateInput) and value:
                date = QDate.fromString(value, "yyyy-MM-dd")
                if not date.isValid() or date.toString("yyyy-MM-dd") != value:
                    raise ValueError(tr('common.xml_form.the_date_must_use_yyyy_mm_dd_format_682cd69f', fallback='{p0}: 날짜는 YYYY-MM-DD 형식이어야 합니다.', p0=label))
            prepared[identifier] = value
        return prepared

    def recognized_report_labels(self) -> set[str]:
        return {alias for aliases in self._label_aliases.values() for alias in aliases}

    def set_values(self, values: dict[str, str]) -> None:
        """Apply values already checked by prepare_labeled_values."""
        for identifier, value in values.items():
            widget = self._inputs.get(identifier)
            if isinstance(widget, _DateInput):
                widget.setDate(QDate.fromString(value, "yyyy-MM-dd") if value else widget.minimumDate())
            elif isinstance(widget, QComboBox):
                widget.setCurrentText(value)
            elif isinstance(widget, QLineEdit):
                widget.setText(value)
                widget.setCursorPosition(0)
            if identifier in self._constant_fields:
                self._constant_values[self._constant_fields[identifier]] = value

    def _apply_definition(self, definition: FormDefinition) -> None:
        previous = self.values()
        for identifier, values in self._option_values.items():
            if identifier in previous:
                previous[identifier] = values.get(previous[identifier], previous[identifier])
        container = QWidget()
        grid = QGridLayout(container)
        grid.setHorizontalSpacing(16)
        inputs = {}
        labels = {}
        constants = {}
        for field in definition.fields:
            value = previous.get(field.id, field.default)
            if field.kind == "text" and field.default in FORM_CONSTANTS:
                constants[field.id] = field.default
                value = self._constant_values.get(field.default, "")
            if field.kind == "combo":
                widget = QComboBox()
                widget.addItems(field.options)
                value = dict(zip(field.option_values, field.options)).get(value, value)
                widget.setCurrentText(value if value in field.options else field.default)
            elif field.kind == "date":
                widget = _DateInput(value, field.placeholder)
            else:
                widget = QLineEdit(value)
                widget.setPlaceholderText(field.placeholder)
            widget.setAccessibleName(field.label)
            widget.setObjectName(field.id)
            widget.setToolTip(field.tooltip)
            label = QLabel(field.label)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setBuddy(widget)
            label.setToolTip(field.tooltip)
            labels[field.id] = label
            inputs[field.id] = widget
        if self.scroll is not None:
            self.scroll.setWidget(container)
        else:
            while self._inline_layout.count():
                item = self._inline_layout.takeAt(0)
                if item.widget() is not None:
                    item.widget().deleteLater()
            self._inline_layout.addWidget(container)
        self._inputs = inputs
        self._defaults = {field.id: field.default for field in definition.fields}
        self._labels = labels
        self._label_aliases = {field.id: tuple(dict.fromkeys((field.label, *field.label_aliases))) for field in definition.fields}
        self._option_aliases = {field.id: dict(field.option_aliases) for field in definition.fields}
        self._option_values = {field.id: dict(zip(field.options, field.option_values)) for field in definition.fields}
        self._constant_fields = constants
        self._grid = grid
        self._reflow()
        self.title = definition.title
        self.setAccessibleName(self.title)
        self.title_changed.emit(self.title)
        self.status.hide()

    def set_constant_values(self, values: dict[str, str]) -> None:
        self._constant_values.update(values)
        for identifier, constant in self._constant_fields.items():
            widget = self._inputs[identifier]
            if isinstance(widget, QLineEdit):
                widget.setText(self._constant_values.get(constant, ""))
                widget.setCursorPosition(0)  # Show a long value from its beginning.

    def set_columns(self, columns: int) -> None:
        if columns not in (1, 2, 3):
            raise ValueError(tr('common.xml_form.the_column_count_must_be_1_2_or_3_454b3272', fallback='열 수는 1, 2, 3 중 하나여야 합니다.'))
        self._columns = columns
        self._reflow()

    def _reflow(self) -> None:
        grid = self._grid
        if grid is None:
            return
        while grid.count():
            grid.takeAt(0)
        for row in range(grid.rowCount()):
            grid.setRowStretch(row, 0)
        for column in range(max(6, grid.columnCount())):
            grid.setColumnStretch(column, 0)
        for index, (identifier, widget) in enumerate(self._inputs.items()):
            row, column = divmod(index, self._columns)
            grid.addWidget(self._labels[identifier], row, column * 2)
            grid.addWidget(widget, row, column * 2 + 1)
        for column in range(self._columns):
            grid.setColumnStretch(column * 2 + 1, 1)
        grid.setRowStretch((len(self._inputs) + self._columns - 1) // self._columns, 1)

    def _show_status(self, text: str) -> None:
        self.status.setText(text)
        self.status.show()

    def edit_template(self) -> None:
        try:
            text = self._path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            text = '{"version": 1, "title": "Basic Information", "fields": []}\n' if self._path.suffix == '.json' else '<?xml version="1.0" encoding="utf-8"?>\n<form title="기본정보">\n</form>\n'
        dialog = _XmlTemplateDialog(self._path, text, self.window(), locale=self._locale)
        dialog.saved.connect(self._template_saved)
        dialog.exec()
        dialog.deleteLater()

    def _template_saved(self, definition: FormDefinition) -> None:
        self._apply_definition(definition)
        self._show_status(tr('common.xml_form.template_saved_and_applied_77dca42d', fallback='양식을 저장하고 반영했습니다.'))
