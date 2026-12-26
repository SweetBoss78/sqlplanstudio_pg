"""Lightweight per-operation details buttons without creating a widget per row."""
from PyQt6.QtCore import QEvent, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (QStyle, QStyledItemDelegate, QStyleOptionButton,
                            QStyleOptionViewItem, QToolTip)

from .code_tooltip import code_tooltip_html
from .i18n import tr
from .plan_models import NODE_ID_ROLE


class OperationDetailsDelegate(QStyledItemDelegate):
    details_requested = pyqtSignal(object, object)
    BUTTON_WIDTH = 26

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pressed_id = None

    @classmethod
    def button_rect(cls, rect):
        height = min(22, max(0, rect.height() - 4))
        return QRect(rect.right() - cls.BUTTON_WIDTH - 2,
                     rect.top() + (rect.height() - height) // 2,
                     cls.BUTTON_WIDTH, height)

    def paint(self, painter, option, index):
        # Draw the complete background, then reserve space for the details button.
        background = QStyleOptionViewItem(option)
        self.initStyleOption(background, index)
        background.text = ''
        style = option.widget.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, background, painter, option.widget)
        text_option = QStyleOptionViewItem(option)
        text_option.rect = option.rect.adjusted(0, 0, -self.BUTTON_WIDTH - 6, 0)
        super().paint(painter, text_option, index)
        button = QStyleOptionButton()
        button.rect = self.button_rect(option.rect)
        button.palette = option.palette
        button.text = '…'
        button.state = QStyle.StateFlag.State_Enabled
        if index.data(NODE_ID_ROLE) == self._pressed_id:
            button.state |= QStyle.StateFlag.State_Sunken
        style.drawControl(QStyle.ControlElement.CE_PushButton, button, painter, option.widget)

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        return QSize(size.width() + self.BUTTON_WIDTH + 6, max(size.height(), 26))

    def editorEvent(self, event, model, option, index):
        if event.type() not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease,
                                QEvent.Type.MouseButtonDblClick):
            return super().editorEvent(event, model, option, index)
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        inside = self.button_rect(option.rect).contains(event.position().toPoint())
        node_id = index.data(NODE_ID_ROLE)
        if event.type() == QEvent.Type.MouseButtonPress and inside:
            self._pressed_id = node_id
            return True
        if event.type() == QEvent.Type.MouseButtonRelease:
            pressed = self._pressed_id
            self._pressed_id = None
            if inside and pressed == node_id:
                self.details_requested.emit(index, event.globalPosition().toPoint())
                return True
        return inside

    def helpEvent(self, event, view, option, index):
        if self.button_rect(option.rect).contains(event.pos()):
            QToolTip.showText(event.globalPos(), tr('plan.operation_details'), view.viewport())
            return True
        return super().helpEvent(event, view, option, index)


def show_operation_details(node, position, viewport):
    # Only this node's original lines: child operations have their own buttons.
    QToolTip.showText(position, code_tooltip_html(node.raw_text), viewport, msecShowTime=30000)
