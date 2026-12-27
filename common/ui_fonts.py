"""시스템 글꼴 및 배포 글꼴을 Qt 애플리케이션에 적용한다."""

from collections.abc import Sequence
from .i18n import msg
from copy import deepcopy
from pathlib import Path

from PyQt6.QtCore import QByteArray, QChar, QEvent, QObject, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication, QHeaderView, QPlainTextEdit, QStatusBar, QTextEdit, QToolButton, QToolTip

from .font_settings import font_families, normalize_fonts
from .ui_settings import read_ui_settings, update_ui_settings
from .ui_tooltips import TooltipSizer, is_tooltip


_manager = None


def font_manager():
    return _manager


def set_font_role(widget, role):
    """Opt-in role; applications without FontManager retain existing fonts."""
    widget.setProperty('fontRole', role)
    if _manager is not None:
        _manager.apply_widget(widget)


def font_for_role(role):
    return _manager.font(role) if _manager is not None else QApplication.font()


def apply_code_font(widget):
    if _manager is None:
        widget.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
    set_font_role(widget, 'code')


def font_css():
    if _manager is None:
        return ''
    from .font_settings import typography_css
    return typography_css(_manager.settings, _manager.locale, _manager.installed)


def enable_fonts(settings_path, *, locale='en'):
    global _manager
    if _manager is None:
        _manager = FontManager(QApplication.instance(), settings_path, locale=locale)
        _manager.apply(_manager.settings)
    return _manager


class FontManager(QObject):
    changed = pyqtSignal()
    save_failed = pyqtSignal()

    def __init__(self, app, settings_path, *, locale='en'):
        super().__init__(app)
        self.app = app
        self.settings_path = Path(settings_path)
        self.locale = locale
        self.installed = tuple(QFontDatabase.families())
        try:
            data = read_ui_settings(self.settings_path).get('fonts')
        except (OSError, ValueError):
            data = None
        self.settings = normalize_fonts(data)
        self._pending = False
        self._applying = False
        self._tooltips = TooltipSizer(app, lambda: self.font('secondary'))
        self._code_size_timer = QTimer(self)
        self._code_size_timer.setSingleShot(True)
        self._code_size_timer.setInterval(500)
        self._code_size_timer.timeout.connect(self._save_code_size)
        app.aboutToQuit.connect(self._flush_code_size)
        app.installEventFilter(self)

    def font(self, role='ui'):
        group, size = {
            'ui': ('ui', 'size'), 'header': ('ui', 'size'),
            'secondary': ('ui', 'secondary_size'), 'code': ('code', 'size'),
            'line_numbers': ('code', 'line_number_size'),
            'document': ('document', 'size'),
            'h1': ('document', 'h1_size'), 'h2': ('document', 'h2_size'), 'h3': ('document', 'h3_size'),
        }.get(role, ('ui', 'size'))
        font = QFont()
        families = font_families(self.settings, group, self.locale, self.installed)
        if not families:
            font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont if group == 'code' else QFontDatabase.SystemFont.GeneralFont)
        else:
            font.setFamilies(families)
        font.setPointSizeF(self.settings[group][size])
        if group == 'code':
            font.setStyleHint(QFont.StyleHint.Monospace)
        font.setBold(role in ('header', 'h1', 'h2', 'h3'))
        return font

    def apply_widget(self, widget):
        if is_tooltip(widget):
            return
        role = widget.property('fontRole')
        if role == 'preserve':
            return
        if not role:
            if isinstance(widget, QHeaderView) or widget.property('sectionTitle'):
                role = 'header'
            elif widget.property('bulletEditor'):
                role = 'document'
            elif isinstance(widget, QPlainTextEdit) or widget.property('codeEditor'):
                role = 'code'
            elif isinstance(widget, QTextEdit):
                role = 'document'
            elif isinstance(widget, QStatusBar) or isinstance(widget.parent(), QStatusBar):
                role = 'secondary'
            else:
                role = 'ui'
        font = self.font(role)
        # Preserve semantic emphasis and underlined text links.
        font.setUnderline(widget.font().underline())
        if role not in ('header', 'h1', 'h2', 'h3'):
            font.setBold(widget.font().bold())
        if isinstance(widget, (QPlainTextEdit, QTextEdit)):
            document = widget.document()
            modified = document.isModified()
            blocked = document.blockSignals(True)
            widget_blocked = widget.blockSignals(True)
            try:
                widget.setFont(font)
                document.setDefaultFont(font)
                document.setModified(modified)
            finally:
                document.blockSignals(blocked)
                widget.blockSignals(widget_blocked)
            widget.viewport().update()
        else:
            widget.setFont(font)
        if isinstance(widget, QHeaderView):
            widget.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        if widget.property('panelHeader') or widget.property('editorHeader'):
            widget.setFixedHeight(max(44, widget.fontMetrics().height() + 24))
        if isinstance(widget, QToolButton) and widget.property('navigationTab'):
            widget.setFixedSize(max(38, widget.fontMetrics().horizontalAdvance(widget.text()) + 18), max(38, widget.fontMetrics().height() + 16))
        widget.updateGeometry()

    def apply(self, settings):
        self.settings = normalize_fonts(settings)
        self._applying = True
        widgets = self.app.allWidgets()
        documents, blocked_widgets = {}, []
        for widget in widgets:
            if isinstance(widget, (QPlainTextEdit, QTextEdit)):
                blocked_widgets.append((widget, widget.blockSignals(True)))
                document = widget.document()
                if id(document) not in documents:
                    documents[id(document)] = (document, document.blockSignals(True), document.isModified())
        try:
            self.app.setFont(self.font())
            QToolTip.setFont(self.font('secondary'))
            for widget in widgets:
                self.apply_widget(widget)
        finally:
            for document, blocked, modified in documents.values():
                document.setModified(modified)
                document.blockSignals(blocked)
            for widget, blocked in blocked_widgets:
                widget.blockSignals(blocked)
            self._applying = False
        self.changed.emit()
        self._tooltips.refresh()

    def save(self, settings):
        settings = normalize_fonts(settings)
        update_ui_settings(self.settings_path, {'fonts': settings})
        self.apply(settings)

    def adjust_code_size(self, delta):
        """Apply a code font step now and save it once repeated steps stop."""
        settings = deepcopy(self.settings)
        code = settings['code']
        size = min(72.0, max(6.0, code['size'] + delta))
        if size != code['size']:
            code['size'] = size
            code['line_number_size'] = min(72.0, max(6.0, code['line_number_size'] + delta))
            self.apply(settings)
            self._code_size_timer.start()
        return size

    def _save_code_size(self):
        # Keep other fonts as stored: the dialog can apply them without saving.
        try:
            stored = normalize_fonts(read_ui_settings(self.settings_path).get('fonts'))
            for key in ('size', 'line_number_size'):
                stored['code'][key] = self.settings['code'][key]
            update_ui_settings(self.settings_path, {'fonts': stored})
        except (OSError, ValueError):
            self.save_failed.emit()

    def _flush_code_size(self):
        if self._code_size_timer.isActive():
            self._code_size_timer.stop()
            self._save_code_size()

    def _refresh_widgets(self):
        self._pending = False
        self._applying = True
        try:
            for widget in self.app.allWidgets():
                self.apply_widget(widget)
        finally:
            self._applying = False

    def eventFilter(self, watched, event):
        if not self._applying and event.type() == QEvent.Type.Polish and not self._pending:
            self._pending = True
            QTimer.singleShot(0, self._refresh_widgets)
        return False


WINDOWS_CODING_FONT_FAMILIES = ("Consolas", "Malgun Gothic")


def apply_system_coding_font(app: QApplication, *, point_size: int = 10) -> None:
    """영문은 Consolas, 지원하지 않는 한글은 맑은 고딕으로 표시한다."""
    font = QFont()
    font.setFamilies(WINDOWS_CODING_FONT_FAMILIES)
    font.setPointSize(point_size)
    font.setStyleHint(QFont.StyleHint.Monospace)
    QFontDatabase.addApplicationFallbackFontFamily(QChar.Script.Script_Hangul, "Malgun Gothic")
    app.setFont(font)


def apply_bundled_font(app: QApplication, paths: Sequence[Path], *, point_size: int = 10) -> str:
    """일반체를 먼저 등록하고 전체 앱의 기본 글꼴로 적용한다. OS에 설치하지 않는다."""
    if not paths:
        raise ValueError(msg('등록할 글꼴 파일이 필요합니다.'))
    family = None
    for path in paths:
        font_id = QFontDatabase.addApplicationFontFromData(QByteArray(path.read_bytes()))
        if font_id < 0:
            raise RuntimeError(msg('내장 글꼴을 등록할 수 없습니다: {p0}', p0=path.name))
        families = QFontDatabase.applicationFontFamilies(font_id)
        if not families:
            raise RuntimeError(msg('내장 글꼴의 글꼴 이름을 확인할 수 없습니다: {p0}', p0=path.name))
        if family is None:
            family = families[0]
    font = QFont(family, point_size)
    font.setStyleHint(QFont.StyleHint.Monospace)
    app.setFont(font)
    return family
