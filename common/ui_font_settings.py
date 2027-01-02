"""Font settings editor with per-role, mixed-language previews."""

from copy import deepcopy

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import (
    QDialog, QDoubleSpinBox, QFontComboBox, QFormLayout, QLabel, QPlainTextEdit,
    QScrollArea, QTabWidget, QVBoxLayout, QWidget,
)

from .i18n import tr, action
from .font_settings import DEFAULT_FONTS, font_families
from .ui_dialog_footer import DialogFooter
from .ui_fonts import set_font_role


class FontSettingsDialog(QDialog):
    def __init__(self, manager, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.setWindowTitle(tr('fonts.title'))
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(780, 680)
        self.setMinimumSize(600, 460)
        self.controls = {}
        self.previews = {}
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        for group in ('ui', 'code', 'document'):
            page = QWidget()
            form = QFormLayout(page)
            self.controls[group] = {}
            for key in DEFAULT_FONTS[group]:
                if key in ('latin', 'ko', 'ja', 'zh_CN'):
                    control = QFontComboBox()
                    control.setSizeAdjustPolicy(QFontComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                    control.setMinimumContentsLength(18)
                    control.currentFontChanged.connect(self._update_previews)
                else:
                    control = QDoubleSpinBox()
                    control.setRange(6, 72)
                    control.setDecimals(1)
                    control.setSingleStep(0.5)
                    control.setSuffix(' pt')
                    control.valueChanged.connect(self._update_previews)
                control.setAccessibleName(tr('fonts.' + key))
                self.controls[group][key] = control
                form.addRow(tr('fonts.' + key), control)
            preview = QPlainTextEdit()
            preview.setReadOnly(True)
            preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
            preview.setMinimumHeight(135)
            preview.setPlainText('Tuning Booster 0123456789\nSELECT customer_id FROM orders;\n한국어: 주문 조회  日本語: 注文検索  中文: 订单查询')
            set_font_role(preview, 'preserve')
            self.previews[group] = preview
            form.addRow(tr('fonts.preview'), preview)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            self.tabs.addTab(scroll, tr('fonts.group.' + group))
        layout.addWidget(self.tabs, 1)
        hint = QLabel(tr('fonts.hint'))
        hint.setWordWrap(True)
        set_font_role(hint, 'secondary')
        layout.addWidget(hint)
        self.status = QLabel()
        set_font_role(self.status, 'secondary')
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        footer = DialogFooter()
        footer.add_left_widget(self.status, stretch=1)
        footer.add_button(action('fonts.defaults'), self._defaults)
        footer.add_button(action('action.apply'), self._apply)
        footer.add_button(action('action.save'), self._save)
        footer.add_button(action('action.close'), self.close)
        layout.addWidget(footer)
        self._populate(manager.settings)

    def _populate(self, settings):
        for group, controls in self.controls.items():
            for key, control in controls.items():
                control.blockSignals(True)
                if isinstance(control, QFontComboBox):
                    families = font_families(settings, group, self.manager.locale, self.manager.installed)
                    chosen = settings[group][key]
                    if chosen.casefold() not in {family.casefold() for family in self.manager.installed}:
                        chosen = families[0] if families else QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont).family()
                    control.setCurrentFont(QFont(chosen))
                else:
                    control.setValue(settings[group][key])
                control.blockSignals(False)
        self._update_previews()

    def _settings(self):
        settings = deepcopy(DEFAULT_FONTS)
        for group, controls in self.controls.items():
            for key, control in controls.items():
                settings[group][key] = control.currentFont().family() if isinstance(control, QFontComboBox) else control.value()
        return settings

    def _update_previews(self, *_args):
        settings = self._settings()
        for group, preview in self.previews.items():
            font = QFont()
            font.setFamilies(font_families(settings, group, self.manager.locale, self.manager.installed))
            font.setPointSizeF(settings[group]['size'])
            preview.setFont(font)

    def _defaults(self):
        self._populate(deepcopy(DEFAULT_FONTS))
        self.status.setText(tr('fonts.defaults_ready'))

    def _apply(self):
        self.manager.apply(self._settings())
        self.status.setText(tr('fonts.applied'))

    def _save(self):
        try:
            self.manager.save(self._settings())
        except (OSError, ValueError):
            self.status.setText(tr('fonts.save_failed'))
            return
        self.status.setText(tr('fonts.saved'))
