"""Model suggestions with exact IDs and lossless custom text editing."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox
from .i18n import tr


class ModelSelector(QComboBox):
    def __init__(self, models, selected='', *, editable=True):
        super().__init__()
        self.setEditable(editable)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setMinimumWidth(180)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(18)
        if editable:
            self.lineEdit().setPlaceholderText(tr('ai.settings.model_hint', fallback='Select or enter a model ID'))
        self.set_models(models, selected)

    def set_models(self, models, selected):
        blocked = self.blockSignals(True)
        self.clear()
        for title, identifier in models:
            self.addItem(identifier if self.isEditable() else f'{title} ({identifier})', identifier)
            self.setItemData(self.count()-1, title, Qt.ItemDataRole.ToolTipRole)
        index = self.findData(selected)
        self.setCurrentIndex(index)
        if self.isEditable() and index < 0:
            self.setEditText(selected or '')
        self.blockSignals(blocked)

    def identifier(self):
        return self.currentText().strip() if self.isEditable() else self.currentData()
