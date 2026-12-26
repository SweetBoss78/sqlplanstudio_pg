"""다른 Qt 화면에서도 사용할 수 있는 슬라이드 스위치."""

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, pyqtProperty
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QCheckBox
from .ui_theme import theme_color


class SlideSwitch(QCheckBox):
    """체크 상태를 타원 트랙과 움직이는 원으로 표시한다. Space 키도 지원한다."""

    def __init__(self, *, checked: bool = False, always_colored: bool = False, checked_on_left: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._always_colored = always_colored
        self._checked_on_left = checked_on_left
        self.setChecked(checked)
        self._position = self._position_for(checked)
        self.setFixedSize(self.sizeHint())
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._animation = QPropertyAnimation(self, b"knobPosition", self)
        self._animation.setDuration(160)
        self._animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.toggled.connect(self._animate)

    def sizeHint(self) -> QSize:
        return QSize(48, 26)

    def hitButton(self, position) -> bool:
        return self.rect().contains(position)

    @pyqtProperty(float)
    def knobPosition(self) -> float:
        return self._position

    @knobPosition.setter
    def knobPosition(self, value: float) -> None:
        self._position = value
        self.update()

    def _position_for(self, checked: bool) -> float:
        return 0.0 if checked == self._checked_on_left else 1.0

    def _animate(self, checked: bool) -> None:
        self._animation.stop()
        target = self._position_for(checked)
        if not self.isVisible():
            self.knobPosition = target
            return
        self._animation.setStartValue(self._position)
        self._animation.setEndValue(target)
        self._animation.start()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        track = theme_color('active', '#4b7cff') if self.isChecked() or self._always_colored else theme_color('scrollbar', '#aab7c7')
        painter.setBrush(QColor(track if self.isEnabled() else theme_color('disabled', '#dce3ec')))
        painter.drawRoundedRect(QRectF(2, 3, 44, 20), 10, 10)
        painter.setBrush(QColor(theme_color('on_active', '#ffffff')))
        painter.drawEllipse(QRectF(4 + 24 * self._position, 5, 16, 16))
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(theme_color('accent', '#245dff')), 1, Qt.PenStyle.DotLine))
            painter.drawRoundedRect(QRectF(0.5, 0.5, 47, 25), 12, 12)
