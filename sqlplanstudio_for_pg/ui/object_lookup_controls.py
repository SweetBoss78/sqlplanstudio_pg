"""Shared compact object search controls for SQL and report headers."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout,QLabel,QLineEdit,QPushButton,QSizePolicy,QWidget

from common.ui_theme import themed_style
from .i18n import tr
from .icons import apply_button_icon


class ObjectLookupControls(QWidget):
    def __init__(self,parent=None,*,show_list=False):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Fixed,QSizePolicy.Policy.Maximum)
        row=QHBoxLayout(self)
        row.setContentsMargins(8,0,8,0)
        row.setSpacing(4)
        label=QLabel(tr('ui.plan_result.obj_cdb8f90a'))
        row.addWidget(label,0,Qt.AlignmentFlag.AlignVCenter)
        row.addSpacing(6)
        self.input=QLineEdit()
        self.input.setFixedWidth(150)
        self.input.setAccessibleName(tr('ui.plan_result.object_name_e98303a4'))
        label.setBuddy(self.input)
        row.addWidget(self.input,0,Qt.AlignmentFlag.AlignVCenter)
        self.search_button=self._button('search',tr('stat_usage.title'))
        row.addWidget(self.search_button,0,Qt.AlignmentFlag.AlignVCenter)
        self.list_button=self._button('list',tr('object_list.title')) if show_list else None
        if self.list_button is not None:
            row.addWidget(self.list_button,0,Qt.AlignmentFlag.AlignVCenter)

    @staticmethod
    def _button(name,hint):
        button=QPushButton()
        apply_button_icon(button,name,icon_only=True,tooltip=hint)
        button.setFixedSize(30,30)
        button.setAutoDefault(False)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        themed_style(button,'QPushButton {border:none;background:transparent;padding:0;}'
            'QPushButton:hover {border:none;background:@hover@;}'
            'QPushButton:pressed {border:none;background:@selection@;}'
            'QPushButton:disabled {border:none;background:transparent;}')
        return button

    def set_available(self,available,*,editable=True):
        self.input.setEnabled(editable)
        self.search_button.setEnabled(available)
        if self.list_button is not None:
            self.list_button.setEnabled(available)
