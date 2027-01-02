"""Frozen, gently blurred main-window backdrop for the startup card."""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QGraphicsBlurEffect, QLabel, QWidget


class StartupBackdrop(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self._target = window.centralWidget() or window
        # Capture before showing the overlay; never change the main UI's effects.
        snapshot = self._target.grab()
        self.preview = QLabel(self)
        self.preview.setPixmap(snapshot)
        self.preview.setScaledContents(True)
        blur = QGraphicsBlurEffect(self.preview)
        blur.setBlurRadius(5)
        blur.setBlurHints(QGraphicsBlurEffect.BlurHint.QualityHint)
        self.preview.setGraphicsEffect(blur)
        self.tint = QWidget(self)
        self.tint.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.tint.setStyleSheet('background:rgba(15, 23, 42, 65);')
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        window.installEventFilter(self)
        self._fit()

    def _fit(self):
        target = self._target
        self.setGeometry(target.geometry() if target is not self._window else self._window.rect())
        self.preview.setGeometry(self.rect())
        self.tint.setGeometry(self.rect())

    def eventFilter(self, watched, event):
        if watched is self._window and event.type() == QEvent.Type.Resize:
            self._fit()
        return super().eventFilter(watched, event)

    def dismiss(self):
        self._window.removeEventFilter(self)
        self.hide()
        self.deleteLater()
