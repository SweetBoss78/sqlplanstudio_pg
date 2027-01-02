"""Shared AI API profile editor and selector for desktop tools."""

from common.i18n import tr, action as ui_action

from uuid import uuid4

from PySide6.QtCore import Qt
from PySide6.QtGui import QStandardItemModel
from PySide6.QtWidgets import QComboBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QScrollArea, QTabWidget, QVBoxLayout, QWidget

from common.ai_profiles import AI_PROVIDERS, CHOICE_MODELS, DEEP_MODELS, FAST_MODELS, AIProfile, AIProfileCatalog, AIProfileStore, AIProfileStoreError
from common.ai_model_catalog import CLI_NAMES
from common.ai_profiles import SUPPORTED_PROVIDERS, models_for_provider
from common.ui_profile_manager import ProfileManagerDialog
from common.ui_dialog_footer import DialogFooter
from .ui_ai_models import ModelSelector
from .ui_ai_cli_settings import CLISettings
from .ui_ai_profile_help import AIProfileHelp


class AIProfileEditor(QDialog):
    def __init__(self, profile: AIProfile | None, parent=None, *, allow_cli=False) -> None:
        super().__init__(parent)
        self.profile = profile
        self._id = profile.id if profile else str(uuid4())
        self.setWindowTitle(tr('common.ai_profiles.edit_ai_profile_488f99a1', fallback='AI API 수정') if profile else tr('common.ai_profiles.add_ai_profile_e1d11add', fallback='AI API 추가'))
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(780, 780)
        outer = QVBoxLayout(self)
        profile_group = QGroupBox(tr('ai.settings.profile_section'))
        form = QFormLayout(profile_group)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.name_input = QLineEdit(profile.name if profile else "")
        form.addRow(tr('ai.settings.profile_name'), self.name_input)
        self.execution_input = QComboBox(self)
        self.execution_input.addItem(tr('ai.settings.cli_mode', fallback='CLI connection'), 'cli')
        self.execution_input.addItem(tr('ai.settings.api_mode', fallback='API connection'), 'api')
        default_execution = profile.execution_mode if profile else ('cli' if allow_cli else 'api')
        self.execution_input.setCurrentIndex(self.execution_input.findData(default_execution))
        if allow_cli or (profile and profile.execution_mode == 'cli'):
            form.addRow(tr('ai.settings.connection_method'), self.execution_input)
        else:
            self.execution_input.hide()
        outer.addWidget(profile_group)
        self.settings_tabs = QTabWidget()
        outer.addWidget(self.settings_tabs, 1)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)
        self.connection_hint = QLabel()
        self.connection_hint.setWordWrap(True)
        layout.addWidget(self.connection_hint)
        self._add_settings_tab(body, tr('ai.settings.tab.connection'))
        self.fast_model_input = self._model_selector(models_for_provider(profile.fast_provider if profile else 'GPT', 'fast'), profile.fast_model if profile else FAST_MODELS[0][1])
        self.deep_model_input = self._model_selector(models_for_provider(profile.deep_provider if profile else 'GPT', 'deep'), profile.deep_model if profile else DEEP_MODELS[0][1])
        self.fast_provider_input = self._provider_selector(profile.fast_provider if profile else "GPT")
        self.deep_provider_input = self._provider_selector(profile.deep_provider if profile else "GPT")
        self.fast_key_input = self._key_input(profile.fast_api_key if profile else '', tr('ai.fast_key', fallback='Fast API Key'))
        self.deep_key_input = self._key_input(profile.deep_api_key if profile else '', tr('ai.deep_key', fallback='Deep API Key'))
        self.fast_api_group = self._add_model_group(layout, tr('ai.fast_model', fallback='Fast Model'), self.fast_provider_input, self.fast_model_input, self.fast_key_input)
        self.deep_api_group = self._add_model_group(layout, tr('ai.deep_model', fallback='Deep Model'), self.deep_provider_input, self.deep_model_input, self.deep_key_input)
        self.cli_settings = CLISettings(profile, self)
        layout.addWidget(self.cli_settings)
        self.execution_input.currentIndexChanged.connect(self._sync_execution)
        self.cli_settings.tool.currentIndexChanged.connect(self._sync_execution)
        layout.addStretch()
        self._bind_provider('fast')
        self._bind_provider('deep')
        self.choice_provider_input = QComboBox()
        self.choice_provider_input.addItem(tr('common.ai_profiles.jev_typesafe_bddfcc63', fallback='Jev (TypeSafe)'), "JEV")
        self.choice_model_input = self._model_selector(
            CHOICE_MODELS, profile.choice_model if profile else CHOICE_MODELS[0][1], editable=False,
        )
        self.choice_key_input = self._key_input(profile.choice_api_key if profile else '', tr('ai.choice_key', fallback='Choice API Key'))
        self.choice_key_input.setPlaceholderText(tr('common.ai_profiles.jev_typesafe_api_key_optional_e7731784', fallback='Jev / TypeSafe API Key (선택 사항)'))
        checker_page = QWidget()
        checker_layout = QVBoxLayout(checker_page)
        checker_layout.setContentsMargins(12, 12, 12, 12)
        choice_group = self._add_model_group(checker_layout, tr('ai.settings.jev_section'), self.choice_provider_input, self.choice_model_input, self.choice_key_input)
        choice_hint = QLabel(tr('ai.settings.jev_hint'))
        choice_hint.setWordWrap(True)
        choice_group.layout().insertRow(0, choice_hint)
        explanation = QLabel(tr('ai.settings.checker_scope'))
        explanation.setWordWrap(True)
        checker_layout.addWidget(explanation)
        checker_layout.addStretch()
        self._add_settings_tab(checker_page, tr('ai.settings.tab.checker'))
        guide = AIProfileHelp(show_cli=bool(allow_cli or (profile and profile.execution_mode == 'cli')))
        self.api_access_group = guide.api_access_group
        self._add_settings_tab(guide, tr('ai.settings.tab.guide'))
        self._sync_execution()
        footer = DialogFooter()
        self.save_button = footer.add_button(ui_action('action.save', fallback='저장'), self._save, default=True)
        self.cancel_button = footer.add_button(ui_action('action.cancel', fallback='취소'), self.reject)
        self.cli_settings.busy_changed.connect(self._cli_busy)
        outer.addWidget(footer)

    def _add_settings_tab(self, page, title):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(page)
        self.settings_tabs.addTab(scroll, title)

    def _cli_busy(self, busy):
        self.save_button.setEnabled(not busy)
        self.cancel_button.setEnabled(not busy)
        self.execution_input.setEnabled(not busy)

    def done(self, result):
        if not self.cli_settings.busy:
            super().done(result)

    def closeEvent(self, event):
        if self.cli_settings.busy:
            event.ignore()
        else:
            super().closeEvent(event)

    def _sync_execution(self, *_args):
        is_cli = self.execution_input.currentData() == 'cli'
        self.fast_api_group.setVisible(not is_cli)
        self.deep_api_group.setVisible(not is_cli)
        self.cli_settings.setVisible(is_cli)
        if hasattr(self, 'connection_hint'):
            service = 'openrouter' if self.cli_settings.tool.currentData() == 'openrouter' else 'cli'
            self.connection_hint.setText(tr('ai.settings.hint.' + (service if is_cli else 'api')))

    @staticmethod
    def _key_input(value, label):
        field = QLineEdit(value)
        field.setEchoMode(QLineEdit.EchoMode.Password)
        field.setAccessibleName(label)
        field.setToolTip(label)
        return field

    def _bind_provider(self, mode):
        provider = getattr(self, mode + '_provider_input')
        model = getattr(self, mode + '_model_input')
        key = getattr(self, mode + '_key_input')
        current = [provider.currentData()]
        drafts = {}

        def changed():
            drafts[current[0]] = (model.identifier(), key.text())
            selected = provider.currentData()
            options = models_for_provider(selected, mode)
            model_id, api_key = drafts.get(selected, (options[0][1] if options else None, ''))
            model.set_models(options, model_id)
            key.setText(api_key)
            current[0] = selected
            model.setToolTip(self._model_hint(selected, mode))

        provider.currentIndexChanged.connect(lambda _index: changed())
        model.setToolTip(self._model_hint(provider.currentData(), mode))

    @staticmethod
    def _model_hint(provider, mode):
        return tr('ai.settings.model_hint', fallback='Select or enter a model ID')

    @staticmethod
    def _add_model_group(layout, title, provider, model, key):
        box = QGroupBox(title)
        form = QFormLayout(box)
        row = QHBoxLayout()
        row.addWidget(provider)
        row.addWidget(model, 1)
        provider.setToolTip(tr('common.ai_profiles.provider_c2b31c1b', fallback='{p0} Provider', p0=title))
        model.setToolTip(tr('common.ai_profiles.model_61f46802', fallback='{p0} 모델', p0=title))
        form.addRow(tr('common.ai_profiles.provider_model_84e6cb9a', fallback='Provider / Model'), row)
        form.addRow(tr('common.ai_profiles.api_key_47acd202', fallback='API Key'), key)
        layout.addWidget(box)
        return box

    @staticmethod
    def _provider_selector(selected: str) -> QComboBox:
        selector = QComboBox()
        items = QStandardItemModel(selector)
        selector.setModel(items)
        for provider in AI_PROVIDERS:
            name = {'DEEPSEEK': 'DeepSeek', 'CLAUDE': 'Claude', 'GEMINI': 'Gemini'}.get(provider, provider)
            selector.addItem(name if provider in SUPPORTED_PROVIDERS else tr('common.ai_profiles.coming_soon_95205b33', fallback='{p0} (준비 중)', p0=name), provider)
            items.item(selector.count() - 1).setEnabled(provider in SUPPORTED_PROVIDERS)
        selector.setCurrentIndex(selector.findData(selected))
        return selector

    @staticmethod
    def _model_selector(models: tuple, selected: str, *, editable=True) -> QComboBox:
        return ModelSelector(models, selected, editable=editable)

    def _save(self) -> None:
        if self.cli_settings.busy:
            return
        profile = AIProfile(
            id=self._id, name=self.name_input.text().strip(),
            fast_provider=self.fast_provider_input.currentData(), deep_provider=self.deep_provider_input.currentData(),
            fast_api_key=self.fast_key_input.text().strip(), deep_api_key=self.deep_key_input.text().strip(),
            fast_model=self.fast_model_input.identifier(),
            deep_model=self.deep_model_input.identifier(),
            choice_provider=self.choice_provider_input.currentData(),
            choice_model=self.choice_model_input.currentData(),
            choice_api_key=self.choice_key_input.text().strip(),
            execution_mode=self.execution_input.currentData(),
            cli_tool=self.cli_settings.tool.currentData(),
            cli_executable=self.cli_settings.path.text().strip(),
            cli_fast_model=self.cli_settings.fast.identifier(),
            cli_deep_model=self.cli_settings.deep.identifier(),
            cli_api_key=self.cli_settings.api_key.text().strip(),
        )
        try:
            profile.validate(allow_missing_secrets=True)
        except AIProfileStoreError as error:
            QMessageBox.warning(self, tr('common.ai_profiles.check_input_56e1672a', fallback='입력 확인'), str(error))
            return
        self.profile = profile
        self.accept()


class AIProfilesDialog(ProfileManagerDialog):
    def __init__(self, store: AIProfileStore, catalog: AIProfileCatalog, parent=None, *, allow_cli=False) -> None:
        super().__init__(
            store, catalog, title=tr('common.ai_profiles.ai_profiles_9ee4253c', fallback='AI API 관리'), description=tr('common.ai_profiles.double_click_an_ai_profile_to_select_it_fast_dee_0222365b', fallback='사용할 AI API를 더블클릭하세요. Fast/Deep은 GPT, Choice는 Jev로 설정합니다.'),
            editor_factory=lambda profile, parent: AIProfileEditor(profile, parent, allow_cli=allow_cli), details_text=self._profile_details,
            delete_prompt=tr('common.ai_profiles.delete_the_selected_ai_profile_88aeda35', fallback='선택한 AI API 프로필을 삭제하시겠습니까?'), parent=parent,
            allow_copy=True,
        )

    @staticmethod
    def _profile_details(profile: AIProfile | None) -> str:
        if profile is None:
            return tr('common.ai_profiles.no_ai_profiles_found_click_add_to_create_one_0bd3db06', fallback='등록된 AI API가 없습니다. 추가 버튼으로 등록하세요.')
        if profile.execution_mode == 'cli':
            return (f'CLI · {CLI_NAMES[profile.cli_tool]}\nFast: {profile.cli_fast_model}\nDeep: {profile.cli_deep_model}\n'
                    + tr('ai.settings.executable', fallback='Executable') + ': ' + (profile.cli_executable or 'PATH')
                    + '\nJev: ' + profile.choice_model + ' · API Key '
                    + (tr('common.ai_profiles.configured_e848ed6d', fallback='Configured') if profile.choice_api_key
                       else tr('common.ai_profiles.not_configured_363c34c3', fallback='Not configured')) + '\n'
                    + tr('ai.settings.cli_check_hint'))
        return (tr('common.ai_profiles.fast_model_api_key_deep_model_api_key_choice_mod_03d26f6f', fallback='Fast Model: {p0} / {p1} · API Key {p2}\nDeep Model: {p3} / {p4} · API Key {p5}\nChoice Model: {p6} / {p7} · API Key {p8}', p0=profile.fast_provider, p1=profile.fast_model, p2=tr('common.ai_profiles.configured_e848ed6d', fallback='등록됨') if profile.fast_api_key else tr('common.ai_profiles.not_configured_363c34c3', fallback='미등록'), p3=profile.deep_provider, p4=profile.deep_model, p5=tr('common.ai_profiles.configured_e848ed6d', fallback='등록됨') if profile.deep_api_key else tr('common.ai_profiles.not_configured_363c34c3', fallback='미등록'), p6=profile.choice_provider, p7=profile.choice_model, p8=tr('common.ai_profiles.configured_e848ed6d', fallback='등록됨') if profile.choice_api_key else tr('common.ai_profiles.not_configured_363c34c3', fallback='미등록')))
