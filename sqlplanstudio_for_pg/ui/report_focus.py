"""Temporary large workspace for a report field or comparison, without copies."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QSizePolicy,QVBoxLayout

from .icons import DialogFooter
from .i18n import action


def focus_report_widget(widget,title,parent,*,on_restore=None):
    host=widget.parentWidget()
    host_layout=host.layout()
    position=host_layout.indexOf(widget)
    minimum,maximum=widget.minimumSize(),widget.maximumSize()
    policy=widget.sizePolicy()
    was_hidden=widget.isHidden()
    was_focused=widget.property('reportFocusActive')
    dialog=QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint,True)
    dialog.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint,True)
    dialog.setSizeGripEnabled(True)
    dialog.resize(1120,740)
    layout=QVBoxLayout(dialog)
    layout.setContentsMargins(12,12,12,12)
    host_layout.removeWidget(widget)
    widget.setProperty('reportFocusActive',True)
    widget.setMinimumSize(0,0)
    widget.setMaximumSize(16777215,16777215)
    widget.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
    layout.addWidget(widget,1)
    footer=DialogFooter()
    footer.add_button(action('action.close'),dialog.accept)
    layout.addWidget(footer)
    try:
        widget.show()
        widget.setFocus()
        dialog.exec()
    finally:
        layout.removeWidget(widget)
        widget.setParent(host)
        host_layout.insertWidget(position,widget)
        widget.setMinimumSize(minimum)
        widget.setMaximumSize(maximum)
        widget.setSizePolicy(policy)
        widget.setProperty('reportFocusActive',was_focused)
        widget.setVisible(not was_hidden)
        if on_restore is not None:
            on_restore()
        dialog.deleteLater()
