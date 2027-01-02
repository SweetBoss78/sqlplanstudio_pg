"""Installation, credentials and model guidance for AI profile settings."""
from html import escape

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QFormLayout, QGridLayout, QGroupBox, QLabel, QVBoxLayout, QWidget

from .ai_model_catalog import MODEL_CATALOG_UPDATED
from .i18n import tr
from .ui_theme import on_theme_changed, theme_color


def _paragraph(text):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def _link(title, url):
    label = QLabel()
    label.setWordWrap(True)
    label.setOpenExternalLinks(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
    label.setToolTip(url)
    def refresh():
        label.setText('<a href="' + escape(url, quote=True) + '" style="color:'
                      + theme_color('accent') + ';">' + escape(title) + '</a>')
    refresh()
    on_theme_changed(label, refresh)
    return label


class AIProfileHelp(QWidget):
    def __init__(self, parent=None, *, show_cli=True):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(14)
        self._link_titles = []
        if show_cli:
            group = QGroupBox(tr('ai.settings.guide.cli'))
            form = QFormLayout(group)
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            form.setVerticalSpacing(8)
            form.addRow(self._link_title('Codex CLI'), _link(tr('ai.settings.cli_install_guide'),
                'https://github.com/openai/codex#installing-and-running-codex-cli'))
            form.addRow(self._link_title('Claude Code'), _link(tr('ai.settings.cli_install_guide'),
                'https://code.claude.com/docs/en/setup#install-claude-code'))
            steps = QGridLayout()
            steps.setHorizontalSpacing(8)
            steps.setVerticalSpacing(6)
            # Without stretch, both columns share the width and push the text to the middle.
            steps.setColumnStretch(1, 1)
            for row, key in enumerate(('install', 'login', 'check')):
                steps.addWidget(QLabel(str(row + 1) + '.'), row, 0, Qt.AlignmentFlag.AlignTop)
                steps.addWidget(_paragraph(tr('ai.settings.guide.step.' + key)), row, 1)
            form.addRow(steps)
            form.addRow(_paragraph(tr('ai.settings.cli_usage')))
            layout.addWidget(group)
        self.api_access_group = QGroupBox(tr('ai.api_key_links'))
        form = QFormLayout(self.api_access_group)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setVerticalSpacing(8)
        for title, url in (
            ('OpenAI (GPT)', 'https://platform.openai.com/api-keys'),
            ('DeepSeek', 'https://platform.deepseek.com/api_keys'),
            ('Anthropic (Claude)', 'https://platform.claude.com/settings/keys'),
            ('Google (Gemini)', 'https://aistudio.google.com/apikey'),
            ('OpenRouter', 'https://openrouter.ai/settings/keys'),
            ('Jev (TypeSafe)', 'https://console.typesafe.ai/'),
        ):
            form.addRow(self._link_title(title), _link(tr('ai.settings.guide.open_key_page'), url))
        form.addRow(_paragraph(tr('security.ai_storage')))
        layout.addWidget(self.api_access_group)
        group = QGroupBox(tr('ai.settings.guide.models'))
        form = QVBoxLayout(group)
        form.setSpacing(8)
        form.addWidget(_paragraph(tr('ai.settings.guide.model_roles')))
        form.addWidget(_paragraph(tr('ai.settings.model_hint')))
        form.addWidget(_paragraph(tr('ai.settings.catalog_note', date=MODEL_CATALOG_UPDATED)))
        layout.addWidget(group)
        layout.addStretch()

    def _link_title(self, text):
        label = QLabel(text)
        self._link_titles.append(label)
        return label

    def event(self, event):
        # Fonts are assigned after construction, so align the link columns of
        # both groups whenever this page is laid out again.
        if event.type() in (QEvent.Type.Show, QEvent.Type.LayoutRequest):
            width = max(label.fontMetrics().horizontalAdvance(label.text()) for label in self._link_titles) + 8
            for label in self._link_titles:
                if label.minimumWidth() != width:
                    label.setMinimumWidth(width)
        return super().event(event)
