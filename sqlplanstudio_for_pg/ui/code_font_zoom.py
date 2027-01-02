"""Ctrl +/- adjusts the shared code font from the SQL and execution plan views."""

from PySide6.QtCore import QEvent, QObject, Qt

from common.i18n import tr as common_tr
from .i18n import tr


# Equal is the unshifted plus key on the main keyboard.
_STEPS = {Qt.Key.Key_Plus: 0.5, Qt.Key.Key_Equal: 0.5, Qt.Key.Key_Minus: -0.5}


class CodeFontZoom(QObject):
    """Match keys directly: QShortcut misses the keypad and shifted plus keys."""

    def __init__(self, manager, widgets, show_status, parent) -> None:
        super().__init__(parent)
        self._manager = manager
        self._show_status = show_status
        manager.save_failed.connect(self._save_failed)
        for widget in widgets:
            widget.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            return False
        modifiers = event.modifiers()
        step = _STEPS.get(event.key())
        if (step is None or not modifiers & Qt.KeyboardModifier.ControlModifier
                or modifiers & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier)):
            return False
        event.accept()
        if event.type() == QEvent.Type.KeyPress:
            size = self._manager.adjust_code_size(step)
            self._show_status(tr('ui.code_font_zoom.size', size=f'{size:g}'))
        return True

    def _save_failed(self) -> None:
        self._show_status(common_tr('fonts.save_failed'))
