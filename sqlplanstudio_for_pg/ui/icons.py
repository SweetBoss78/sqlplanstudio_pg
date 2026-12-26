"""SQL Plan Studio's local Tabler assets, using the shared icon and footer helpers."""

from pathlib import Path

from common.ui_dialog_footer import DialogFooter as SharedDialogFooter
from common.ui_icons import set_button_icon, tabler_icon
from common.i18n import action_key


ICON_DIR = Path(__file__).resolve().parents[1] / 'resources' / 'tabler'


def icon(name):
    return tabler_icon(name, directory=ICON_DIR)


def apply_button_icon(button, name, *, icon_only=False, tooltip=None, size=18):
    set_button_icon(button, name, icon_only=icon_only, tooltip=tooltip, size=size, directory=ICON_DIR)


class DialogFooter(SharedDialogFooter):
    """Keep the shared footer layout and add recognizable action icons."""

    def add_button(self, text, callback, *, default=False):
        button = super().add_button(text, callback, default=default)
        name = {'action.save': 'device-floppy', 'action.close': 'x', 'action.cancel': 'x',
                'action.apply': 'check', 'action.save_apply': 'device-floppy',
                'action.export_md': 'file-export', 'action.export_html': 'file-export',
                'action.copy_sql': 'copy', 'action.copy_plan': 'copy', 'action.open_folder': 'folder-open'}.get(action_key(text))
        button.setProperty('actionId', action_key(text) or '')
        if name:
            apply_button_icon(button, name)
        return button
