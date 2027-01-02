"""Keep native Qt tooltip geometry in sync with the configured tooltip font."""

import weakref

from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QLabel

from .ui_app_filters import install_app_filter


def is_tooltip(widget):
    return isinstance(widget, QLabel) and widget.isWindow() and widget.windowType() == Qt.WindowType.ToolTip


class TooltipSizer(QObject):
    def __init__(self, app, font):
        super().__init__(app)
        self.app, self.font = app, font
        self._pending = weakref.WeakSet()
        self._fitting = False
        install_app_filter(app, self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.ToolTip:
            # Qt can reuse an already visible tooltip with new text.
            QTimer.singleShot(0, self.refresh)
        if not self._fitting and event.type() in (QEvent.Type.Show, QEvent.Type.FontChange, QEvent.Type.StyleChange) and is_tooltip(watched):
            self._queue(watched)
        return False

    def refresh(self):
        for widget in self.app.topLevelWidgets():
            if is_tooltip(widget) and widget.isVisible():
                self._queue(widget)

    def _queue(self, widget):
        if widget in self._pending:
            return
        self._pending.add(widget)
        reference = weakref.ref(widget)

        def fit():
            tooltip = reference()
            if tooltip is None:
                return
            self._pending.discard(tooltip)
            try:
                if tooltip.isVisible():
                    self._fit(tooltip)
            except RuntimeError:
                pass  # Qt may delete its transient tooltip before the callback.

        QTimer.singleShot(0, fit)

    def _fit(self, tooltip):
        self._fitting = True
        try:
            tooltip.setFont(self.font())
            tooltip.ensurePolished()
            available = tooltip.screen().availableGeometry().adjusted(8, 8, -8, -8)
            metrics = QFontMetrics(tooltip.font())
            preferred = min(available.width(), max(360, metrics.horizontalAdvance('M') * 48))
            # Preserve a compact single line when it fits, wrapping longer content.
            tooltip.setWordWrap(False)
            natural = tooltip.sizeHint().width()
            width = min(preferred, max(1, natural))
            tooltip.setWordWrap(natural > preferred)
            height = tooltip.heightForWidth(width) if tooltip.wordWrap() else tooltip.sizeHint().height()
            if height + 8 > available.height() and tooltip.wordWrap():
                width = available.width()
                height = tooltip.heightForWidth(width)
            tooltip.resize(width, max(1, height) + 8)
            # Size first, then keep the resulting panel within the visible screen.
            x = max(available.left(), min(tooltip.x(), available.right() - tooltip.width() + 1))
            y = max(available.top(), min(tooltip.y(), available.bottom() - tooltip.height() + 1))
            tooltip.move(x, y)
        finally:
            self._fitting = False
