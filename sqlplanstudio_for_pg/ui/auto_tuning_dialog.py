"""Automatic SQL tuning: choose rules and limits, watch the AI work, then review and apply."""

from html import escape
from pathlib import Path
import time

from PySide6.QtCore import QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QProgressBar, QPushButton, QSpinBox, QSplitter, QStackedWidget, QTabWidget, QTextBrowser,
                               QVBoxLayout, QWidget)

from common.ai_dispatch import ai_mode_labels, ai_target
from common.sql_highlighter import SqlSyntaxHighlighter
from common.ui_ai_preflight import ensure_ai_request
from common.ui_panels import panel_header
from common.ui_theme import theme_color, themed_style
from ..services.auto_tuning.session import SAME, UNVERIFIED, Limits
from ..services.auto_tuning.settings import TuningSettings
from ..services.report_location import (FOLDER_NAME, default_report_folder, default_report_name,
                                        past_report_folder, prepare_report_folder)
from .auto_tuning_report import TuningRecord
from .auto_tuning_prepare import PreparationDialog
from .auto_tuning_rules import TuningRuleList
from .auto_tuning_section import Section, StepHeading, divider
from .auto_tuning_view import AttemptTable, buffers_text, explanation_html, index_html, journal_html, time_text, usage_text
from ..services.auto_tuning.history_log import FINAL, append_history
from .auto_tuning_worker import AutoTuningWorker, ai_error_text
from common.i18n import msg
from .i18n import action as ui_action
from .icons import DialogFooter, apply_button_icon
from .plan_input import LineNumberEditor
from .sql_rewrite_diff import SqlRewriteDiff
from .sql_toolbar_style import style_primary_action


class AutoTuningDialog(QDialog):
    """accept() means: put record.attempt.sql into the editor. Reports are written from inside the window."""

    def __init__(self, ai_profile, db_profile, sql, settings, save_settings, font, parent=None, *,
                 report_in_use=False, save_report=None):
        super().__init__(parent)
        self.setWindowTitle(msg('AI SQL 튜닝'))
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setModal(True)
        self.setObjectName('autoTuning')
        themed_style(self, 'QDialog#autoTuning { background: @app@; }')
        available = self.screen().availableGeometry()
        self.resize(min(1240, available.width() - 40), min(920, available.height() - 60))
        self.ai_profile, self.db_profile, self.sql = ai_profile, db_profile, sql
        self._save_settings, self._code_font = save_settings, font
        self.outcome = self.selected_attempt = None
        self.record = None
        self._report_in_use, self._save_report = report_in_use, save_report
        # Attempt number -> the HTML report made from it.
        self._report_paths = {}
        self._report_target = None
        self._worker = self._preparation = self._material = None
        self._close_pending = False
        self._attempts, self._steps = {}, []
        self._started = 0.
        layout = QVBoxLayout(self)
        layout.setSpacing(0)
        header = panel_header()
        row = QHBoxLayout(header)
        self.step_label = StepHeading((msg('설정'), msg('자료 준비'), msg('AI 튜닝'), msg('결과 확인')))
        row.addWidget(self.step_label)
        row.addStretch()
        row.addWidget(QLabel(msg('조회만 합니다. 데이터와 인덱스는 변경하지 않습니다.')))
        layout.addWidget(header)
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_settings(settings))
        self.pages.addWidget(self._build_run())
        layout.addWidget(self.pages, 1)
        footer = DialogFooter()
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        footer.add_left_widget(self.status, stretch=1)
        self.back_button = footer.add_button(msg('다시 튜닝'), self._show_settings)
        self.start_button = footer.add_button(msg('시작'), self._start)
        self.apply_button = footer.add_button(msg('SQL 창에 적용'), self._apply)
        self.apply_button.setToolTip(msg('선택한 SQL을 SQL 창에 넣고 닫습니다. DB와 튜닝 결과서는 바뀌지 않습니다.'))
        self.cancel_button = footer.add_button(msg('중지'), self._cancel)
        self.close_button = footer.add_button(ui_action('action.close'), self.reject)
        layout.addWidget(footer)
        # The one next action of each step stands out.
        style_primary_action(self.start_button, 'sparkles')
        style_primary_action(self.apply_button, 'check')
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._tick)
        self._show_settings()

    # -- settings --------------------------------------------------------

    def _build_settings(self, settings):
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 12, 0, 10)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(12)
        source = Section(msg('튜닝할 SQL'), inset=0)
        self.sql_view = LineNumberEditor()
        self.sql_view.setReadOnly(True)
        self.sql_view.setFont(self._code_font)
        self.sql_view.setFrameShape(LineNumberEditor.Shape.NoFrame)
        self._highlighter = SqlSyntaxHighlighter(self.sql_view.document())
        self.sql_view.setPlainText(self.sql)
        source.body.addWidget(self.sql_view, 1)
        splitter.addWidget(source)
        right = QWidget()
        areas = QVBoxLayout(right)
        areas.setContentsMargins(0, 0, 0, 0)
        areas.setSpacing(12)
        areas.addWidget(self._build_guidance(settings), 1)
        areas.addWidget(self._build_run_options(settings))
        areas.addWidget(self._build_limits(settings.limits))
        splitter.addWidget(right)
        splitter.setSizes([460, 700])
        column.addWidget(splitter)
        return page

    def _build_guidance(self, settings):
        """Everything the AI is told: the lasting rules, then a request for this run."""
        section = Section(msg('AI가 지킬 규칙'), inset=0)
        self.rule_list = TuningRuleList(settings.rules)
        section.actions.insertWidget(1, self.rule_list.selector)
        for button in self.rule_list.buttons:
            section.add_action(button)
        section.body.setSpacing(0)
        section.body.addWidget(self.rule_list, 1)
        section.body.addWidget(divider())
        extra = QVBoxLayout()
        extra.setContentsMargins(10, 8, 10, 10)
        extra.setSpacing(4)
        label = QLabel(msg('이번에만 추가할 요청'))
        extra.addWidget(label)
        self.request = QPlainTextEdit()
        self.request.setPlaceholderText(msg('예) 서브쿼리를 조인으로 바꿔 줘. 인덱스는 제안하지 마.'))
        self.request.setFixedHeight(52)
        label.setBuddy(self.request)
        extra.addWidget(self.request)
        section.body.addLayout(extra)
        return section

    def _build_run_options(self, settings):
        section = Section(msg('실행 설정'))
        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.addRow(msg('접속 DB'), QLabel(f'{self.db_profile.name} · {self.db_profile.database}'))
        self.model = QComboBox()
        self.model.addItems(ai_mode_labels(self.ai_profile))
        self.model.setCurrentIndex(int(settings.deep))
        form.addRow(msg('AI 모델'), self.model)
        self.use_past = QCheckBox(msg('기존 튜닝 결과서 참고'))
        self.use_past.setToolTip(msg('아래 폴더에 있는 튜닝 결과서의 파일명과 저하 원인을 AI에 알려 주고, 원인이 비슷하면 열어 보게 합니다.\n열어 본 결과서의 SQL과 개선 내용도 AI 서비스로 전송됩니다.'))
        self.use_past.setChecked(settings.use_past_reports)
        form.addRow(msg('참고 자료'), self.use_past)
        self.past_folder = QLineEdit(settings.past_folder or str(default_report_folder()))
        self.past_folder.setToolTip(msg('이 폴더에 바로 있는 HTML과 MD 결과서만 찾습니다. 하위 폴더는 찾지 않습니다.'))
        past_line = self._folder_line(self.past_folder, msg('참고할 튜닝 결과서 폴더'))
        form.addRow(msg('참고 폴더'), past_line)
        self.use_past.toggled.connect(lambda shown: form.setRowVisible(past_line, shown))
        form.setRowVisible(past_line, settings.use_past_reports)
        self.auto_report = QCheckBox(msg('튜닝 결과서 자동 생성'))
        self.auto_report.setToolTip(msg('튜닝이 끝나면 가장 좋은 SQL로 튜닝 결과서를 작성하고, 아래 폴더에 HTML 파일로 저장합니다.'))
        self.auto_report.setChecked(settings.auto_report)
        form.addRow(msg('결과서'), self.auto_report)
        self.report_folder = QLineEdit(settings.report_folder or str(default_report_folder()))
        self.report_folder.setToolTip(msg('비워 두면 프로그램이 있는 폴더 아래의 {name} 폴더에 저장합니다.', name=FOLDER_NAME))
        folder_line = self._folder_line(self.report_folder, msg('튜닝 결과서 저장 폴더'))
        form.addRow(msg('저장 폴더'), folder_line)
        self._suggested_name = default_report_name()
        self.report_name = QLineEdit(self._suggested_name)
        self.report_name.setMaxLength(150)
        self.report_name.setPlaceholderText(self._suggested_name)
        self.report_name.setToolTip(msg('같은 이름의 파일이 있으면 덮어쓰지 않고 뒤에 번호를 붙입니다.'))
        name_line = QHBoxLayout()
        name_line.setSpacing(6)
        name_line.addWidget(self.report_name, 1)
        name_line.addWidget(QLabel('.html'))
        form.addRow(msg('파일명'), name_line)
        self._report_form = form, (folder_line, name_line)
        self.auto_report.toggled.connect(self._show_report_location)
        self._show_report_location(settings.auto_report)
        section.body.addLayout(form)
        return section

    def _show_report_location(self, shown):
        form, rows = self._report_form
        for row in rows:
            form.setRowVisible(row, shown)

    def _folder_line(self, field, title):
        field.setCursorPosition(0)
        field.setPlaceholderText(str(default_report_folder()))
        browse = QPushButton(msg('폴더 선택'))
        browse.setAutoDefault(False)
        browse.clicked.connect(lambda _checked=False: self._choose_folder(field, title))
        line = QHBoxLayout()
        line.setSpacing(6)
        line.addWidget(field, 1)
        line.addWidget(browse)
        return line

    def _choose_folder(self, field, title):
        start = self._folder(field)
        while not start.is_dir() and start != start.parent:
            start = start.parent
        chosen = QFileDialog.getExistingDirectory(self, title, str(start))
        if chosen:
            field.setText(str(Path(chosen)))
            field.setCursorPosition(0)

    def _folder(self, field):
        text = field.text().strip().strip('"')
        return Path(text) if text else default_report_folder()

    def _suggest_name(self):
        """A new time for every run, unless the user typed a name."""
        if self.report_name.text().strip() in ('', self._suggested_name):
            self._suggested_name = default_report_name()
            self.report_name.setText(self._suggested_name)
            self.report_name.setPlaceholderText(self._suggested_name)

    def _prepare_report_location(self):
        """Checked before the tuning, so that a long run does not end without its report."""
        folder = self._folder(self.report_folder)
        try:
            if not folder.is_absolute():
                raise OSError(msg('드라이브부터 전체 경로를 입력하세요.'))
            prepare_report_folder(folder)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, msg('AI SQL 튜닝'), msg(
                '이 폴더에 결과서를 저장할 수 없습니다. 다른 폴더를 선택하세요.\n{path}', path=folder) + f'\n\n{error}')
            return False
        self._suggest_name()
        name = self.report_name.text().strip()
        self._report_target = folder, name[:-5].rstrip() if name.lower().endswith('.html') else name
        return True

    def _build_limits(self, limits):
        """A summary is always shown; the inputs open on request."""
        section = Section(msg('실행 제한'))
        self.limits_button = QPushButton()
        self.limits_button.setAutoDefault(False)
        section.add_action(self.limits_button)
        self.limits_summary = QLabel()
        self.limits_summary.setWordWrap(True)
        section.body.addWidget(self.limits_summary)
        self.limits_form = QWidget()
        form = QFormLayout(self.limits_form)
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(16)
        self.limit_inputs = {}
        for key, label, low, high, suffix, hint in (
            ('candidates', msg('수정안 최대 횟수'), 1, 20, msg(' 번'), msg('AI가 만들어 실행해 볼 수 있는 수정 SQL의 개수입니다.')),
            ('repeats', msg('SQL마다 측정 횟수'), 1, 5, msg(' 번'), msg('여러 번 실행해 가장 빠른 값을 씁니다.')),
            ('analyses', msg('부분 확인 최대 횟수'), 0, 50, msg(' 번'), msg('AI가 원인을 찾으려고 SQL 일부를 실행해 보는 횟수입니다.')),
            ('statement_seconds', msg('1회 실행 제한'), 1, 3600, msg(' 초'), msg('넘으면 멈추고 예상 실행계획(EXPLAIN)만 사용합니다. 이때 결과는 비교하지 못합니다.')),
            ('total_seconds', msg('AI 작업 전체 제한'), 30, 7200, msg(' 초'), msg('넘으면 그때까지 시도한 것 중에서 고릅니다.')),
        ):
            box = QSpinBox()
            box.setRange(low, high)
            box.setSuffix(suffix)
            box.setValue(int(getattr(limits, key)))
            box.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            box.setFixedWidth(92)
            box.setAccessibleName(label)
            box.valueChanged.connect(self._show_maximum)
            self.limit_inputs[key] = box
            line = QHBoxLayout()
            line.setSpacing(10)
            line.addWidget(box)
            note = QLabel(hint)
            note.setWordWrap(True)
            themed_style(note, 'color: @secondary@;')
            line.addWidget(note, 1)
            form.addRow(label, line)
        section.body.addWidget(self.limits_form)
        self.maximum_label = QLabel()
        self.maximum_label.setWordWrap(True)
        themed_style(self.maximum_label, 'background: @warning_bg@; color: @warning_text@; '
                     'border: 1px solid @warning@; padding: 6px 10px;')
        section.body.addWidget(self.maximum_label)
        self.limits_button.clicked.connect(lambda: self._open_limits(self.limits_form.isHidden()))
        self._open_limits(False)
        self._show_maximum()
        return section

    def _open_limits(self, opened):
        self.limits_button.setText(msg('접기') if opened else msg('변경'))
        self.limits_form.setVisible(opened)
        self.limits_summary.setVisible(not opened)

    def _limits(self):
        return Limits(**{key: box.value() for key, box in self.limit_inputs.items()})

    def _show_maximum(self, *_):
        limits = self._limits()
        self.maximum_label.setText(msg('이 DB에서 SQL을 최대 {count}번 실행합니다. 한 번에 최대 {seconds}초까지 걸릴 수 있습니다.',
                                       count=limits.maximum_executions, seconds=limits.statement_seconds))
        self.limits_summary.setText(msg(
            '수정안 {candidates}번 · SQL마다 측정 {repeats}번 · 부분 확인 {analyses}번 · 1회 {seconds}초 · 전체 {total}초',
            candidates=limits.candidates, repeats=limits.repeats, analyses=limits.analyses,
            seconds=limits.statement_seconds, total=limits.total_seconds))

    def settings(self):
        return TuningSettings(self.rule_list.rules(), self._limits(), self.model.currentIndex() == 1,
                              self.auto_report.isChecked(),
                              self._saved_folder(self.report_folder), self.use_past.isChecked(),
                              self._saved_folder(self.past_folder))

    def _saved_folder(self, field):
        folder = self._folder(field)
        return '' if folder == default_report_folder() else str(folder)

    def _check_past_folder(self, settings):
        """A wrong folder is told now; one without reports yet only means there is nothing to consult."""
        folder = past_report_folder(settings)
        if folder is None or folder == default_report_folder() or folder.is_absolute() and folder.is_dir():
            return True
        QMessageBox.warning(self, msg('AI SQL 튜닝'), msg('참고할 튜닝 결과서 폴더를 찾을 수 없습니다. 다른 폴더를 선택하세요.\n{path}', path=folder))
        return False

    # -- progress and result ---------------------------------------------

    def _build_run(self):
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 12, 0, 10)
        column.setSpacing(10)
        self.headline = QLabel()
        self.headline.setTextFormat(Qt.TextFormat.PlainText)
        self.headline.setWordWrap(True)
        self.headline.setProperty('sectionTitle', True)
        column.addWidget(self.headline)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        column.addWidget(self.progress)
        self.notice = QLabel()
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setWordWrap(True)
        themed_style(self.notice, 'background: @warning_bg@; color: @warning_text@; '
                     'border: 1px solid @warning@; padding: 6px 10px;')
        column.addWidget(self.notice)
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(12)
        attempts = Section(msg('시도한 SQL'), inset=0)
        self.table = AttemptTable()
        self.table.setFrameShape(AttemptTable.Shape.NoFrame)
        self.table.currentCellChanged.connect(self._select_row)
        attempts.body.addWidget(self.table)
        splitter.addWidget(attempts)
        self.tabs = QTabWidget()
        self.journal, self.explanation, self.indexes = QTextBrowser(), QTextBrowser(), QTextBrowser()
        self.diff_page = QWidget()
        self.diff_layout = QVBoxLayout(self.diff_page)
        self.diff_layout.setContentsMargins(0, 0, 0, 0)
        details = self.details = Section(msg('선택한 SQL 상세'))
        details.body.addWidget(self.tabs)
        splitter.addWidget(details)
        splitter.setSizes([210, 460])
        column.addWidget(splitter, 1)
        column.addWidget(self._build_report_line())
        return page

    def _build_report_line(self):
        """One line that says whether the selected SQL has a report, with the one thing to do about it."""
        self.report_line = QFrame()
        self.report_line.setObjectName('reportLine')
        themed_style(self.report_line, 'QFrame#reportLine { background: @panel@; border: 1px solid @button_border@; '
                     'border-radius: 4px; }')
        row = QHBoxLayout(self.report_line)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(12)
        self.report_text = QLabel()
        self.report_text.setTextFormat(Qt.TextFormat.RichText)
        self.report_text.setWordWrap(True)
        self.report_text.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse
                                                 | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        self.report_text.linkActivated.connect(lambda _link: self._open_report())
        row.addWidget(self.report_text, 1)
        self.make_report_button = QPushButton(msg('결과서 만들기'))
        apply_button_icon(self.make_report_button, 'file-export')
        self.make_report_button.setAutoDefault(False)
        self.make_report_button.setFixedHeight(32)
        self.make_report_button.clicked.connect(self._make_report)
        row.addWidget(self.make_report_button)
        return self.report_line

    def _show_report_line(self):
        attempt = self.selected_attempt
        self.report_line.setVisible(self.outcome is not None and self._worker is None)
        if self.outcome is None:
            return
        path = self._report_paths.get(attempt.number) if attempt is not None else None
        self.make_report_button.setVisible(attempt is not None and path is None)
        self.report_text.setToolTip(str(path or ''))
        if path is not None:
            # A file name may have no spaces to wrap at and would widen the window.
            name = escape(path.name).replace('_', '_\u200b')
            self.report_text.setText(
                f'<span style="color:{theme_color("success")}">✔</span> ' + escape(msg('튜닝 결과서가 파일로 만들어졌습니다.'))
                + f' &nbsp;<a href="report" style="color:{theme_color("accent")}"><b>{name}</b></a> &nbsp;'
                + escape(msg('← 클릭해서 확인')))
        elif attempt is None:
            self.report_text.setText(escape(
                msg('더 빠른 SQL을 찾지 못해 튜닝 결과서를 만들지 않았습니다.') if self.outcome.best is None else
                msg('선택한 SQL은 적용하거나 결과서로 만들 수 없습니다. 위 목록에서 다른 SQL을 선택하세요.')))
        else:
            self.report_text.setText(escape(
                msg('튜닝 결과서를 아직 만들지 않았습니다.') if attempt is self.outcome.best else
                msg('선택한 #{number}의 튜닝 결과서는 아직 없습니다.', number=attempt.number)))

    def _refresh(self):
        running, page = self._worker is not None, self.pages.currentIndex()
        self.step_label.set_current(0 if page == 0 else 3 if not running else 1 if self._preparation is not None else 2)
        self.start_button.setVisible(page == 0)
        self.back_button.setVisible(page == 1 and not running)
        self.apply_button.setVisible(page == 1 and not running and (
            self.selected_attempt is not None or self.outcome is not None and self.outcome.best is not None))
        self.apply_button.setEnabled(self.selected_attempt is not None)
        self._show_report_line()
        self.cancel_button.setVisible(running)
        self.close_button.setVisible(not running)
        self.progress.setVisible(running)
        # While the AI works, the window only shows: everything but scrolling and stopping is off.
        self.table.setSelectionMode(AttemptTable.SelectionMode.NoSelection if running
                                    else AttemptTable.SelectionMode.SingleSelection)
        self.details.title.setText(msg('AI 진행 내용') if running else msg('선택한 SQL 상세'))
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus if running else Qt.FocusPolicy.StrongFocus)
        self.journal.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction if running
                                             else Qt.TextInteractionFlag.TextBrowserInteraction)

    def _show_settings(self):
        self.pages.setCurrentIndex(0)
        self._suggest_name()
        self.status.clear()
        self._refresh()

    def _start(self):
        settings = self.settings()
        if not ensure_ai_request(self.ai_profile, 'deep' if settings.deep else 'fast', self):
            return
        if not self._check_past_folder(settings):
            return
        if settings.auto_report and not self._prepare_report_location():
            return
        # Asked now, so that nothing waits for an answer when the tuning ends.
        if settings.auto_report and self._report_in_use and not self._ask(
                msg('튜닝 결과서에 이미 작성한 내용이 있습니다.\n튜닝이 끝나면 개선 전·후, 병목 원인, 개선 내용, AI 튜닝 과정을 이번 결과로 바꿀까요?\n'
                    '나머지 항목은 그대로 둡니다.')):
            return
        try:
            self._save_settings(settings)
        except OSError:
            self.status.setText(msg('설정을 저장하지 못했습니다. 이번 튜닝에는 적용됩니다.'))
        self.rule_list.set_rules(settings.rules)
        self._used = (settings, ai_target(self.ai_profile, 'deep' if settings.deep else 'fast').model,
                      self.request.toPlainText())
        self.outcome = self.selected_attempt = None
        self._report_paths = {}
        self._attempts, self._steps = {}, []
        self.table.setRowCount(0)
        self.table.set_baseline()
        self.journal.clear()
        self.notice.hide()
        self.tabs.clear()
        self.tabs.addTab(self.journal, msg('AI 판단 과정'))
        self._material = None
        self.headline.setText(msg('AI에 보낼 자료를 준비하고 있습니다.'))
        self.cancel_button.setEnabled(True)
        self._started = time.monotonic()
        self._worker = AutoTuningWorker(self.ai_profile, self.db_profile, self.sql, settings,
                                        self.request.toPlainText(), self)
        self._worker.progressed.connect(self._progressed)
        self._worker.finished.connect(self._finished)
        self.pages.setCurrentIndex(1)
        self._preparation = PreparationDialog(settings.limits.statement_seconds, self.reject, self,
                                              past_reports=settings.use_past_reports)
        self._preparation.open()
        self._refresh()
        self._tick()
        self._clock.start()
        self._worker.start()

    def _tick(self):
        text = msg('{seconds}초 지남', seconds=int(time.monotonic() - self._started))
        self.status.setText(text)
        if self._preparation is not None:
            self._preparation.status.setText(text)

    def _end_preparation(self):
        if self._preparation is not None:
            dialog, self._preparation = self._preparation, None
            dialog.done(0)
            dialog.deleteLater()

    def _progressed(self, name, value):
        if self._preparation is not None:
            self._preparation.progressed(name, value)
        if name == 'baseline_done':
            self.table.set_baseline(value)
        elif name == 'ai_started':
            self._material = value
            self._end_preparation()
            if self.cancel_button.isEnabled():
                self.headline.setText(msg('AI가 튜닝 계획을 세우고 있습니다.'))
            self._refresh()
            self._show_journal()
        elif name in ('step', 'step_done'):
            if name == 'step':
                self._steps.append(value)
                self.headline.setText(msg('AI의 판단에 따라 SQL을 확인하고 있습니다.'))
            elif self._steps:
                self._steps[-1] = value
                self.headline.setText(msg('AI가 결과를 보고 다음 방법을 정하고 있습니다.'))
            self._show_journal()
        elif name in ('attempt', 'attempt_done'):
            self._attempts[value.number] = value
            self.table.set_attempt(value)
        elif name == 'final_check':
            self.headline.setText(msg('AI 추천 SQL의 결과를 원본과 한 번 더 비교하고 있습니다.'))

    def _show_journal(self):
        self.journal.setHtml(journal_html(self._steps, self._attempts.values(), self._material,
                                          waiting=self._worker is not None))
        bar = self.journal.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _cancel(self):
        if self._worker is not None:
            self.cancel_button.setEnabled(False)
            self.headline.setText(msg('중지하고 있습니다.'))
            if self._preparation is not None:
                self._preparation.stopping()
            self._worker.request_cancel()

    def _finished(self):
        worker, self._worker = self._worker, None
        self._clock.stop()
        self._end_preparation()
        worker.wait()
        outcome, error, cancelled = worker.result, worker.error, worker.cancelled
        worker.deleteLater()
        if self._close_pending:
            super().reject()
            return
        if outcome is None:
            self._show_settings()
            if cancelled:
                self.status.setText(msg('AI SQL 튜닝을 중지했습니다.'))
            else:
                QMessageBox.warning(self, msg('AI SQL 튜닝'), error)
            return
        self.status.setText(msg('{seconds}초 걸림', seconds=int(time.monotonic() - self._started))
                            + ' · ' + usage_text(outcome.usage))
        self._show_outcome(outcome)

    def _show_outcome(self, outcome):
        self.outcome = outcome
        best = outcome.best
        self._attempts = {item.number: item for item in outcome.attempts}
        self._steps = list(outcome.steps)
        for item in outcome.attempts:
            self.table.set_attempt(item, best=item is best, needs_index=outcome.needs_index)
        if best is None:
            self.headline.setText(msg('원본보다 확실히 빠르면서 결과가 같은 SQL을 찾지 못했습니다.'))
        else:
            self.headline.setText(msg(
                'AI 추천 (인덱스 필요): #{number}   Time {before} → {after} · Buffers {before_buffers} → {after_buffers}'
                if outcome.needs_index else
                'AI 추천: #{number}   Time {before} → {after} · Buffers {before_buffers} → {after_buffers}',
                number=best.number, before=time_text(outcome.baseline), after=time_text(best.measurement),
                before_buffers=buffers_text(outcome.baseline), after_buffers=buffers_text(best.measurement)))
        notices = []
        if outcome.ai_error:
            notices.append(ai_error_text(outcome.ai_error) + ' ' + msg('그때까지 시도한 것 중에서 골랐습니다.'))
        if best is not None and best.comparison == UNVERIFIED:
            notices.append(msg('AI 추천 SQL의 결과를 원본과 비교하지 못했습니다. 적용하기 전에 직접 확인하세요.'))
        if outcome.needs_index:
            notices.append(msg('SQL만 바꾸면 빨라지지 않습니다. AI 인덱스 제안의 인덱스를 함께 적용해야 효과가 있습니다.'))
        if outcome.weak_evidence == ('empty',):
            notices.append(msg('원본 결과가 0건이라 결과가 같다는 확인이 약합니다. 데이터가 나오는 조건으로 다시 확인하세요.'))
        elif outcome.weak_evidence:
            notices.append(msg('값이 모두 비어 있어 확인이 약한 컬럼: {names}', names=', '.join(outcome.weak_evidence)))
        if best is not None and self._used[0].auto_report and (problem := self._create_report(best)):
            notices.append(problem)
        self.notice.setText('\n'.join(notices))
        self.notice.setVisible(bool(notices))
        self.indexes.setHtml(index_html(outcome))
        self._show_journal()
        self.tabs.insertTab(0, self.diff_page, msg('SQL 비교'))
        self.tabs.insertTab(1, self.explanation, msg('AI 설명'))
        count = len(outcome.index_suggestions)
        self.tabs.insertTab(2, self.indexes, msg('AI 인덱스 제안') + (f' ({count})' if count else ''))
        self.tabs.setCurrentIndex(0 if best is not None else 1)
        self.table.setCurrentCell(best.number if best is not None else 0, 0)
        self._select_row(self.table.currentRow())
        self._refresh()

    def _create_report(self, attempt):
        """Write the attempt into the report and save it; returns a problem to show, if any."""
        try:
            self._report_paths[attempt.number] = self._save_report(
                TuningRecord(self.sql, self.outcome, attempt, *self._used), *self._report_target)
        except OSError as error:
            return msg('튜닝 결과서 파일을 저장하지 못했습니다. 튜닝 결과서 화면에서 다시 저장하세요.') + f' ({error})'
        finally:
            # Replacing the old content was agreed to, and it is this run's own now.
            self._report_in_use = False
        return ''

    def _make_report(self):
        attempt = self.selected_attempt
        if attempt is None or self._worker is not None or attempt.number in self._report_paths:
            return
        if self._report_in_use and not self._ask(
                msg('튜닝 결과서에 이미 작성한 내용이 있습니다.\n개선 전·후, 병목 원인, 개선 내용, AI 튜닝 과정을 이번 결과로 바꿀까요?\n'
                    '나머지 항목은 그대로 둡니다.')):
            return
        if not self._prepare_report_location():
            self._choose_folder(self.report_folder, msg('튜닝 결과서 저장 폴더'))
            return
        if problem := self._create_report(attempt):
            QMessageBox.warning(self, msg('AI SQL 튜닝'), problem)
        self._refresh()

    def _open_report(self):
        path = self._report_paths.get(self.selected_attempt.number) if self.selected_attempt is not None else None
        if path is not None and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.warning(self, msg('AI SQL 튜닝'), msg('튜닝 결과서를 열지 못했습니다: {path}', path=path))

    def _select_row(self, row, *_):
        if self.outcome is None:
            return
        attempt = self._attempts.get(row)
        usable = attempt is not None and attempt.measurement is not None and attempt.comparison in (SAME, UNVERIFIED)
        self.selected_attempt = attempt if usable else None
        self.explanation.setHtml(explanation_html(self.outcome, attempt))
        while self.diff_layout.count():
            self.diff_layout.takeAt(0).widget().deleteLater()
        sql = attempt.sql if attempt is not None else self.sql
        self.diff_layout.addWidget(SqlRewriteDiff(self.sql, sql, self._code_font, self.diff_page))
        self._refresh()

    # -- leaving ---------------------------------------------------------

    def _ask(self, text):
        return QMessageBox.question(self, msg('AI SQL 튜닝'), text) == QMessageBox.StandardButton.Yes

    def _apply(self):
        attempt = self.selected_attempt
        if attempt is None or self._worker is not None:
            return
        if attempt.comparison == UNVERIFIED and not self._ask(
                msg('이 SQL은 결과가 원본과 같은지 확인하지 못했습니다. 그래도 적용할까요?')):
            return
        best = self.outcome.best
        if best is None or attempt.number != best.number:  # The best one is already in the history.
            append_history(self.db_profile, attempt.sql, attempt.measurement, FINAL)
        self.record = TuningRecord(self.sql, self.outcome, attempt, *self._used)
        self.accept()

    def shutdown(self):
        """The application is closing: stop the work and close without questions."""
        self._close_pending = True
        if self._worker is None:
            super().reject()
        else:
            self._cancel()

    def reject(self):
        if self._worker is not None:
            if self._ask(msg('튜닝이 진행 중입니다. 중지할까요?')):
                self._cancel()
            return
        if self.outcome is not None and self.outcome.best is not None and not self._report_paths and not self._ask(
                msg('튜닝 결과를 적용하지 않고 닫을까요? 결과는 저장되지 않습니다.')):
            return
        super().reject()
