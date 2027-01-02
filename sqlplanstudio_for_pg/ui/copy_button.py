"""Copy a whole editor to the clipboard and say so on the button."""

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QPushButton

from common.i18n import msg

from .icons import apply_button_icon


class CopyButton(QPushButton):
    def __init__(self, editor, name, parent=None):
        super().__init__(msg('복사'), parent)
        self._editor = editor
        apply_button_icon(self, 'copy')
        self.setAutoDefault(False)
        self.setAccessibleName(f'{name} {msg("복사")}')
        self.setToolTip(self.accessibleName())
        # Changing to the longer text must not move the button.
        self.setText(msg('복사됨'))
        self.setMinimumWidth(self.sizeHint().width())
        self.setText(msg('복사'))
        self._reset = QTimer(self)
        self._reset.setSingleShot(True)
        self._reset.setInterval(1500)
        self._reset.timeout.connect(lambda: self.setText(msg('복사')))
        self.clicked.connect(self._copy)
        editor.textChanged.connect(self._refresh)
        self._refresh()

    def _refresh(self):
        self.setEnabled(not self._editor.document().isEmpty())

    def _copy(self):
        QApplication.clipboard().setText(self._editor.toPlainText())
        self.setText(msg('복사됨'))
        self._reset.start()
