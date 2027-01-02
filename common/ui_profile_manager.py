"""DB 및 AI 프로필의 공통 목록 관리 화면."""

from common.i18n import tr, action as ui_action

from dataclasses import replace
from typing import Callable
from uuid import uuid4

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout

from .ui_dialog_footer import DialogFooter
from .ui_panels import panel_header


class ProfileManagerDialog(QDialog):
    def __init__(
        self, store, catalog, *, title: str, description: str,
        editor_factory: Callable, details_text: Callable, delete_prompt: str, parent=None,
        icon_factory: Callable | None = None, allow_copy=False,
    ) -> None:
        super().__init__(parent)
        self.store, self.catalog = store, catalog
        self._editor_factory = editor_factory
        self._details_text = details_text
        self._delete_prompt = delete_prompt
        self._icon_factory = icon_factory
        self.setWindowTitle(title)
        self.resize(650, 470)
        layout = QVBoxLayout(self)
        layout.setSpacing(0)
        warnings = getattr(store, 'warnings', [])
        description_label = QLabel('\n'.join([description, *warnings]))
        description_label.setTextFormat(Qt.TextFormat.PlainText)
        description_label.setWordWrap(True)
        description_label.setContentsMargins(0, 0, 0, 8)
        layout.addWidget(description_label)
        header = panel_header()
        actions = QHBoxLayout(header)
        actions.setContentsMargins(10, 5, 10, 5)
        actions.setSpacing(8)
        actions.addWidget(QLabel(tr('common.profile_manager.profiles_124a913a', fallback='등록된 프로필')))
        actions.addStretch()
        copy = ((ui_action('action.duplicate'), self._copy),) if allow_copy else ()
        for title, action in ((ui_action('action.add', fallback='추가'), self._add), *copy, (ui_action('action.edit', fallback='수정'), self._edit), (ui_action('action.delete', fallback='삭제'), self._delete)):
            button = QPushButton(title)
            button.setAutoDefault(False)
            button.setFixedHeight(32)
            button.clicked.connect(action)
            actions.addWidget(button)
        layout.addWidget(header)
        self.list = QListWidget()
        layout.addWidget(self.list, 1)
        self.details = QLabel()
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setWordWrap(True)
        self.details.setContentsMargins(0, 8, 0, 0)
        layout.addWidget(self.details)
        footer = DialogFooter()
        footer.add_button(ui_action('action.close', fallback='Close'), self.reject)
        layout.addWidget(footer)
        self.list.currentRowChanged.connect(self._details)
        self.list.itemDoubleClicked.connect(lambda _item: self._use())
        self._refresh(catalog.selected_id)

    def _current(self):
        item = self.list.currentItem()
        profile_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        return next((profile for profile in self.catalog.profiles if profile.id == profile_id), None)

    def _refresh(self, selected_id=None) -> None:
        self.list.clear()
        for profile in self.catalog.profiles:
            suffix = tr('common.profile_manager.selected_7f4e767b', fallback='  [사용 중]') if profile.id == self.catalog.selected_id else ""
            item = QListWidgetItem(profile.name + suffix)
            if self._icon_factory is not None:
                item.setIcon(self._icon_factory(profile))
            item.setData(Qt.ItemDataRole.UserRole, profile.id)
            self.list.addItem(item)
            if profile.id == selected_id:
                self.list.setCurrentItem(item)
        if self.list.currentRow() < 0 and self.list.count():
            self.list.setCurrentRow(0)
        self._details()

    def _details(self, _row=None) -> None:
        self.details.setText(self._details_text(self._current()))

    def _commit(self, catalog, focus=None) -> bool:
        try:
            self.store.save(catalog)
        except ValueError as error:
            QMessageBox.warning(self, tr('common.profile_manager.save_error_424e75d1', fallback='저장 오류'), str(error))
            return False
        self.catalog = catalog
        self._refresh(focus)
        return True

    def _add(self) -> None:
        editor = self._editor_factory(None, self)
        if editor.exec() == QDialog.DialogCode.Accepted:
            self._commit(replace(self.catalog, profiles=(*self.catalog.profiles, editor.profile)), editor.profile.id)

    def _copy(self) -> None:
        current = self._current()
        if current is None:
            return
        names, number = {p.name.casefold() for p in self.catalog.profiles}, 2
        while f'{current.name} ({number})'.casefold() in names:
            number += 1
        editor = self._editor_factory(replace(current, id=str(uuid4()), name=f'{current.name} ({number})'), self)
        if editor.exec() == QDialog.DialogCode.Accepted:
            self._commit(replace(self.catalog, profiles=(*self.catalog.profiles, editor.profile)), editor.profile.id)

    def _edit(self) -> None:
        current = self._current()
        if current is None:
            return
        editor = self._editor_factory(current, self)
        if editor.exec() == QDialog.DialogCode.Accepted:
            profiles = tuple(editor.profile if p.id == current.id else p for p in self.catalog.profiles)
            self._commit(replace(self.catalog, profiles=profiles), current.id)

    def _delete(self) -> None:
        current = self._current()
        if current is None:
            return
        answer = QMessageBox.question(
            self, tr('common.profile_manager.delete_profile_1dfa916f', fallback='프로필 삭제'), self._delete_prompt,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        selected = None if current.id == self.catalog.selected_id else self.catalog.selected_id
        self._commit(replace(self.catalog, profiles=tuple(p for p in self.catalog.profiles if p.id != current.id), selected_id=selected))

    def _use(self) -> None:
        current = self._current()
        if current and self._commit(replace(self.catalog, selected_id=current.id), current.id):
            self.accept()
