"""접속 프로필 관리와 임시 연결 테스트 화면."""

from common.i18n import tr, action as ui_action

from uuid import uuid4

from PySide6.QtCore import Qt, QThread, QRegularExpression
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QColorDialog, QComboBox, QDialog, QFormLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
)

from common.db_profiles import PostgreSQLProfile, ProfileCatalog, ProfileStore, ProfileStoreError, SSL_MODES, PROFILE_COLORS
from common.db_connection_test import ConnectionTestResult, test_postgresql_connection
from common.ui_profile_manager import ProfileManagerDialog
from common.ui_dialog_footer import DialogFooter


def _profile_color_icon(color):
    swatch = QPixmap(20, 20)
    swatch.fill(Qt.GlobalColor.transparent)
    painter = QPainter(swatch)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(2, 2, 16, 16)
    painter.end()
    icon = QIcon()
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected):
        icon.addPixmap(swatch, mode)
    return icon


class ConnectionTestWorker(QThread):
    def __init__(self, profile: PostgreSQLProfile, parent=None) -> None:
        super().__init__(parent)
        self._profile = profile
        self.result = ConnectionTestResult(False, tr('common.db_connections.the_connection_test_did_not_complete_bd5e785a', fallback='연결 테스트를 완료하지 못했습니다.'))

    def run(self) -> None:
        try:
            self.result = test_postgresql_connection(self._profile)
        except Exception:
            self.result = ConnectionTestResult(False, tr('common.db_connections.connection_test_failed_check_the_connection_deta_5f42113a', fallback='연결 테스트 오류: 입력값과 드라이버 설치 상태를 확인하세요.'))
        finally:
            self._profile = None


class ProfileEditor(QDialog):
    def __init__(self, profile: PostgreSQLProfile | None, parent=None, *, storage_note: str | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr('common.db_connections.edit_postgresql_connection_443a8320', fallback='PostgreSQL 접속 수정') if profile else tr('common.db_connections.add_postgresql_connection_e92058b3', fallback='PostgreSQL 접속 추가'))
        self.resize(480, 360)
        self.profile = profile
        self._test_worker = None
        self._close_pending = False
        self._id = profile.id if profile else str(uuid4())
        layout = QVBoxLayout(self)
        layout.setSpacing(0)
        form = QFormLayout()
        self.form = form
        self.fields = {}
        for name, label, default in (("name", tr('common.db_connections.profile_name_7ee95969', fallback='접속 이름'), ""), ("host", tr('common.db_connections.host_0b666b22', fallback='호스트'), "localhost"),
                                     ("database", tr('common.db_connections.database_37e1e101', fallback='데이터베이스'), "postgres"), ("user", tr('common.db_connections.user_5c50d9e5', fallback='사용자'), ""),
                                     ("password", tr('common.db_connections.password_81973897', fallback='비밀번호'), "")):
            editor = QLineEdit(getattr(profile, name) if profile else default)
            if name == "password":
                editor.setEchoMode(QLineEdit.EchoMode.Password)
            self.fields[name] = editor
            form.addRow(label, editor)
        self.port = QLineEdit(str(profile.port if profile else 5432))
        self.port.setMaxLength(5)
        self.port.setValidator(QRegularExpressionValidator(QRegularExpression("[0-9]{0,5}"), self.port))
        self.port.setPlaceholderText(tr('common.db_connections.1_65535_5da0b5fc', fallback='1~65535'))
        form.addRow(tr('common.db_connections.port_0e807616', fallback='포트'), self.port)
        self.sslmode = QComboBox()
        self.sslmode.addItems(SSL_MODES)
        self.sslmode.setCurrentText(profile.sslmode if profile else "prefer")
        form.addRow(tr('common.db_connections.ssl_mode_1d336a1b', fallback='SSL 모드'), self.sslmode)
        self._color = profile.color if profile else PROFILE_COLORS[0]
        self.color_button = QPushButton()
        self.color_button.setAutoDefault(False)
        self.color_button.clicked.connect(self._choose_color)
        self._refresh_color()
        form.addRow(tr('common.db_connections.color', fallback='Color'), self.color_button)
        layout.addLayout(form)
        note = QLabel(storage_note if storage_note is not None else tr('security.db_storage', fallback='비밀번호는 Windows 자격증명 관리자에 저장합니다. JSON에는 접속정보와 참조 ID만 저장합니다.'))
        note.setWordWrap(True)
        note.setContentsMargins(0, 8, 0, 0)
        layout.addWidget(note)
        self.test_status = QLabel()
        self.test_status.setTextFormat(Qt.TextFormat.PlainText)
        self.test_status.setWordWrap(True)
        footer = DialogFooter()
        self.test_button = QPushButton(ui_action('action.test_connection', fallback='연결 테스트'))
        self.test_button.setFixedHeight(32)
        self.test_button.setAutoDefault(False)
        self.test_button.clicked.connect(self._test_connection)
        footer.add_left_widget(self.test_button)
        footer.add_left_widget(self.test_status, stretch=1)
        self.save_button = footer.add_button(ui_action('action.save', fallback='저장'), self._save, default=True)
        footer.add_button(ui_action('action.cancel', fallback='취소'), self.reject)
        layout.addWidget(footer)
        for field in self.fields.values():
            field.textChanged.connect(self._clear_test_status)
        self.port.textChanged.connect(self._clear_test_status)
        self.sslmode.currentTextChanged.connect(self._clear_test_status)

    def _refresh_color(self):
        self.color_button.setIcon(_profile_color_icon(self._color))
        self.color_button.setText(self._color.upper())

    def _choose_color(self):
        color = QColorDialog.getColor(QColor(self._color), self,
                                     tr('common.db_connections.color', fallback='Color'))
        if color.isValid():
            self._color = color.name().upper()
            self._refresh_color()

    def _clear_test_status(self, *_args) -> None:
        if self._test_worker is None:
            self.test_status.clear()

    def _read_profile(self, *, testing=False) -> PostgreSQLProfile:
        values = {name: widget.text() if name == "password" else widget.text().strip() for name, widget in self.fields.items()}
        if testing and not values["name"]:
            values["name"] = ui_action('action.test_connection', fallback='연결 테스트')
        port_text = self.port.text()
        if not port_text or not port_text.isascii() or not port_text.isdigit() or not 1 <= int(port_text) <= 65535:
            raise ProfileStoreError(tr('common.db_connections.enter_a_port_number_between_1_and_65535_a5606db0', fallback='포트는 1~65535 범위의 숫자로 입력하세요.'))
        profile = PostgreSQLProfile(id=self._id, port=int(port_text), sslmode=self.sslmode.currentText(),
                                    color=self._color, **values)
        profile.validate()
        return profile

    def _set_testing(self, active: bool) -> None:
        for widget in (*self.fields.values(), self.port, self.sslmode, self.color_button, self.test_button,
                       self.save_button):
            widget.setEnabled(not active)

    def _test_connection(self) -> None:
        if self._test_worker is not None:
            return
        try:
            profile = self._read_profile(testing=True)
        except ProfileStoreError as error:
            QMessageBox.warning(self, tr('common.ai_profiles.check_input_56e1672a', fallback='입력 확인'), str(error))
            return
        self._set_testing(True)
        self.test_status.setText(tr('common.db_connections.testing_connection_10_second_connection_timeout__a3bf547b', fallback='연결 테스트 중… (접속 제한 10초, 네트워크 환경에 따라 더 걸릴 수 있습니다.)'))
        self._test_worker = ConnectionTestWorker(profile, self)
        self._test_worker.finished.connect(self._test_finished)
        self._test_worker.start()

    def _test_finished(self) -> None:
        worker = self._test_worker
        worker.wait()
        self.test_status.setText(worker.result.message)
        self._test_worker = None
        worker.deleteLater()
        self._set_testing(False)
        if self._close_pending:
            self.reject()

    def done(self, result: int) -> None:
        if self._test_worker is not None:
            self._close_pending = True
            self.test_status.setText(tr('common.db_connections.the_window_will_close_when_the_connection_test_f_f2b4b60e', fallback='연결 테스트가 끝나면 창을 닫습니다…'))
            return
        super().done(result)

    def closeEvent(self, event) -> None:
        if self._test_worker is not None:
            self.done(QDialog.DialogCode.Rejected)
            event.ignore()
            return
        super().closeEvent(event)

    def _save(self) -> None:
        if self._test_worker is not None:
            return
        try:
            profile = self._read_profile()
        except ProfileStoreError as error:
            QMessageBox.warning(self, tr('common.ai_profiles.check_input_56e1672a', fallback='입력 확인'), str(error))
            return
        self.profile = profile
        self.accept()


class DBConnectionsDialog(ProfileManagerDialog):
    def __init__(self, store: ProfileStore, catalog: ProfileCatalog, parent=None) -> None:
        super().__init__(
            store, catalog, title=tr('common.db_connections.postgresql_connections_78eb6f31', fallback='PostgreSQL 접속 관리'),
            description=tr('common.db_connections.double_click_a_db_profile_to_select_it_test_conn_4f336407', fallback='사용할 DB를 더블클릭하세요. 연결 테스트는 추가·수정 창에서 할 수 있습니다.'),
            editor_factory=ProfileEditor, details_text=self._profile_details,
            delete_prompt=tr('common.db_connections.delete_the_selected_connection_profile_320b4300', fallback='선택한 접속 프로필을 삭제하시겠습니까?'), parent=parent,
            icon_factory=lambda profile: _profile_color_icon(profile.color),
        )

    @staticmethod
    def _profile_details(profile: PostgreSQLProfile | None) -> str:
        if profile is None:
            return tr('common.db_connections.no_db_profiles_found_click_add_to_create_one_20479883', fallback='등록된 DB가 없습니다. 추가 버튼으로 등록하세요.')
        return tr('common.db_connections.user_ssl_269df888', fallback='{p0}:{p1} / {p2}\n사용자: {p3} · SSL: {p4}', p0=profile.host, p1=profile.port, p2=profile.database, p3=profile.user, p4=profile.sslmode)
