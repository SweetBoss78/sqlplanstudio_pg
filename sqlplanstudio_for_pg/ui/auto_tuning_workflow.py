"""Open automatic tuning for the statement at the caret and apply the accepted SQL."""

from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QDialog, QMessageBox

from ..paths import SETTINGS_PATH
from ..services.auto_tuning.rules import RejectedSQL, inspect_select
from ..services.auto_tuning.settings import load_tuning_settings, save_tuning_settings
from ..services.sql_rewrite import SqlRewriteSource
from .auto_tuning_dialog import AutoTuningDialog
from .auto_tuning_report import save_tuning_report
from common.i18n import msg


def _statement(editor):
    position = editor.textCursor().position()
    return SqlRewriteSource.capture_statement(editor.toPlainText(), position, position, position)


def _problem(window, sql):
    """Why tuning cannot start; checked before anything is executed."""
    ai_profile = window.selected_ai_profile
    if ai_profile is None or ai_profile.execution_mode != 'cli':
        return msg('AI SQL 튜닝은 연결 방식이 CLI인 AI 프로필에서 사용할 수 있습니다.\nAI 설정에서 연결 방식을 CLI로 바꾸고 AI 서비스를 선택하세요.')
    if window.selected_connection is None:
        return msg('AI SQL 튜닝에 사용할 DB 접속 프로필을 먼저 선택하세요.')
    try:
        shape = inspect_select(sql.strip().rstrip(';'))
    except RejectedSQL as error:
        return msg('AI SQL 튜닝은 바로 실행할 수 있는 SELECT 문 하나에만 사용할 수 있습니다.\n바인드 변수는 값으로 바꾸고 다시 시도하세요.') + f'\n\n{error}'
    if not shape.tables:
        return msg('SQL에 튜닝할 테이블이 없습니다.')
    return ''


def replacement_text(original, sql):
    """Keep the statement's own terminator; a trailing line comment must not swallow it."""
    if not original.rstrip().endswith(';'):
        return sql
    return sql + ('\n;' if '--' in sql.rsplit('\n', 1)[-1] else ';')


def open_auto_tuning(window):
    if window._closing or window._auto_tuning_dialog is not None:
        return
    editor = window.sql_editor
    try:
        source = _statement(editor)
    except (UnicodeError, ValueError) as error:
        QMessageBox.warning(window, msg('AI SQL 튜닝'), str(error))
        return
    problem = _problem(window, source.full_sql)
    if problem:
        QMessageBox.information(window, msg('AI SQL 튜닝'), problem)
        return
    document, revision = editor.toPlainText(), editor.document().revision()
    dialog = AutoTuningDialog(
        window.selected_ai_profile, window.selected_connection, source.full_sql.strip().rstrip(';').rstrip(),
        load_tuning_settings(SETTINGS_PATH), lambda settings: save_tuning_settings(SETTINGS_PATH, settings),
        editor.font(), window, report_in_use=window.result_page.has_tuning_content(),
        save_report=lambda *report: save_tuning_report(window, *report))
    window._auto_tuning_dialog = dialog
    window._update_execution_controls()
    try:
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        record = dialog.record
    finally:
        window._auto_tuning_dialog = None
        dialog.deleteLater()
        window._update_execution_controls()
    if window._closing:
        window.close()
        return
    if not accepted or record is None:
        return
    if editor.toPlainText() != document or editor.document().revision() != revision:
        window._show_status_message(msg('SQL이 바뀌어 튜닝한 SQL을 적용하지 않았습니다.'))
        return
    cursor = editor.textCursor()
    cursor.setPosition(source.statement_start_utf16)
    cursor.setPosition(source.statement_end_utf16, QTextCursor.MoveMode.KeepAnchor)
    cursor.insertText(replacement_text(source.full_sql, record.attempt.sql))
    editor.setTextCursor(cursor)
    editor.ensureCursorVisible()
    editor.setFocus()
    window._show_status_message(msg('튜닝한 SQL을 적용했습니다. Ctrl+Z로 되돌릴 수 있습니다.'))
