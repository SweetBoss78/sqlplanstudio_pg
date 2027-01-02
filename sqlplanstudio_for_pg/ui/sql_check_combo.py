"""Paint checker classification pills in popup rows and the closed combo."""

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QComboBox, QStyle, QStyledItemDelegate, QStyleOptionComboBox, QStylePainter

from common.ui_theme import theme_color


DETAIL_ROLE = int(Qt.ItemDataRole.UserRole) + 1


def _pill_width(metrics, text):
    return metrics.horizontalAdvance(text) + 16


def paint_pill(painter, x, center_y, text, role, *, alpha=28, background_role=None):
    metrics = painter.fontMetrics()
    height = metrics.height() + 6
    width = _pill_width(metrics, text)
    box = QRect(x, center_y - height // 2, width, height)
    color = QColor(theme_color(role))
    background = QColor(theme_color(background_role)) if background_role else QColor(color)
    if background_role is None:
        background.setAlpha(alpha)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(background)
    painter.drawRoundedRect(box, height / 2, height / 2)
    painter.setPen(color)
    painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
    return x + width + 6


def _paint_contents(painter, rect, index):
    data = index.data(DETAIL_ROLE)
    if not data:
        return
    painter.save()
    painter.setClipRect(rect)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    metrics = painter.fontMetrics()
    x = rect.left() + 6
    image = index.data(Qt.ItemDataRole.DecorationRole)
    if image:
        image.paint(painter, QRect(x, rect.center().y() - 9, 18, 18))
        x += 24

    def pill(text, role):
        nonlocal x
        x = paint_pill(painter, x, rect.center().y(), text, role)

    pill(data['level'], 'accent' if data['required'] else 'secondary')
    reserved = sum(_pill_width(metrics, text) + 6 for text, _ in data['types'])
    text_rect = QRect(x, rect.top(), max(0, rect.right() - x - reserved - 6), rect.height())
    painter.setPen(QColor(theme_color('text')))
    painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter,
                     metrics.elidedText(data['text'], Qt.TextElideMode.ElideRight, text_rect.width()))
    x = text_rect.right() + 6
    for text, role in data['types']:
        pill(text, role)
    painter.restore()


class _PillDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        background = 'selection' if option.state & QStyle.StateFlag.State_Selected else 'panel'
        painter.fillRect(option.rect, QColor(theme_color(background)))
        painter.save()
        painter.setFont(option.font)
        _paint_contents(painter, option.rect, index)
        painter.restore()

    def sizeHint(self, option, index):
        hint = super().sizeHint(option, index)
        data = index.data(DETAIL_ROLE)
        if not data:
            return hint
        metrics = option.fontMetrics
        width = (42 + _pill_width(metrics, data['level']) + metrics.horizontalAdvance(data['text'])
                 + sum(_pill_width(metrics, text) + 6 for text, _ in data['types']) + 18)
        return QSize(width, max(hint.height(), metrics.height() + 16))


class ExplanationCombo(QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setItemDelegate(_PillDelegate(self))

    def paintEvent(self, event):
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        rect = self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                                          QStyle.SubControl.SC_ComboBoxEditField, self)
        _paint_contents(painter, rect, self.model().index(self.currentIndex(), self.modelColumn(), self.rootModelIndex()))
