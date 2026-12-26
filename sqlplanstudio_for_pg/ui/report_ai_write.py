"""Selected-model report writing with guarded, partial application."""

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QTextCursor, QTextListFormat
from PyQt6.QtWidgets import QInputDialog, QMessageBox

from common.ai_text import AITextError
from common.ai_dispatch import ai_target, ai_mode_labels
from common.ui_ai_worker import AIRequestWorker
from common.ui_ai_preflight import ensure_ai_request
from common.ui_ai_progress import show_ai_progress
from ..services.report_ai_write import ReportWriteSource, write_report_notes
from .i18n import catalog, tr


class ReportWriteWorker(AIRequestWorker):
    def __init__(self, profile, source, parent, *, deep):
        super().__init__(parent)
        self.profile, self.source, self.deep = profile, source, deep
        self.model = ai_target(profile, 'deep' if deep else 'fast').model
        self.result, self.error = None, ''

    def run(self):
        try:
            self.result = write_report_notes(self.profile, self.source, deep=self.deep, **self.request_options)
        except AITextError as error:
            self.error = str(error)
        except Exception:
            self.error = tr('report.ai.failed')
        finally:
            self.finish_request()
            self.profile = None


class ReportAIWriter(QObject):
    busy_changed = pyqtSignal()

    def __init__(self, report, main):
        super().__init__(main)
        self.report, self.main, self.worker = report, main, None
        report.ai_write_button.clicked.connect(self.start)

    @property
    def busy(self):
        return self.worker is not None

    def _source(self):
        r = self.report
        sql_methods = []
        block = r.improvement_method_editor.document().firstBlock().next()
        while block.isValid():
            if r.improvement_method_editor._is_heading(block):
                break
            sql_methods.append(block.text())
            block = block.next()
        return ReportWriteSource(
            r.before.sql_editor.toPlainText(), r.after.sql_editor.toPlainText(),
            r.before.plan_editor.toPlainText(), r.after.plan_editor.toPlainText(),
            r.performance_cause_editor.bullet_items(), tuple(sql_methods), catalog.locale)

    def start(self):
        if self.busy or not self.main._checker_can_restore() or self.main._sql_check_dialog is not None:
            return
        source = self._source()
        if not source.before_sql.strip() or not source.after_sql.strip():
            QMessageBox.information(self.main, tr('report.ai.write'), tr('report.ai.need_sql'))
            return
        profile = self.main.selected_ai_profile
        if profile is None:
            ensure_ai_request(profile, 'fast', self.main)
            return
        modes = ai_mode_labels(profile)
        selected, accepted = QInputDialog.getItem(
            self.main, tr('report.ai.write'), tr('report.ai.choose_model'), modes, 0, False)
        if not accepted:
            return
        deep = selected == modes[1]
        if not ensure_ai_request(profile, 'deep' if deep else 'fast', self.main):
            return
        self.worker = ReportWriteWorker(profile, source, self, deep=deep)
        self.busy_changed.emit()
        show_ai_progress(self.worker, tr('report.ai.working'), model=self.worker.model, parent=self.main)
        self.worker.finished.connect(self._finished)
        self.worker.start()

    def _finished(self):
        worker = self.worker
        worker.wait()
        self.worker = None
        worker.deleteLater()
        self.busy_changed.emit()
        if self.main._closing:
            self.main.close()
            return
        if worker.cancelled:
            return
        if worker.error or worker.result is None:
            QMessageBox.warning(self.main, tr('report.ai.write'), worker.error or tr('report.ai.failed'))
            return
        if self._source() != worker.source:
            QMessageBox.warning(self.main, tr('report.ai.write'), tr('report.ai.changed'))
            return
        causes, methods = worker.result
        self.report.performance_cause_editor.set_bullet_items(causes)
        self._replace_sql_methods(methods)

    def _replace_sql_methods(self, items):
        """Replace only first-section child blocks; leave index/other blocks intact."""
        editor = self.report.improvement_method_editor
        first = editor.document().firstBlock().next()
        last = first
        while last.next().isValid() and not editor._is_heading(last.next()):
            last = last.next()
        cursor = QTextCursor(first)
        cursor.setPosition(last.position() + last.length() - 1, QTextCursor.MoveMode.KeepAnchor)
        cursor.beginEditBlock()
        cursor.removeSelectedText()
        listing = QTextListFormat()
        listing.setStyle(QTextListFormat.Style.ListDisc)
        listing.setIndent(2)
        for index, text in enumerate(items):
            if index:
                cursor.insertBlock()
            cursor.createList(listing)
            cursor.insertText(text)
        cursor.endEditBlock()
