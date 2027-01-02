"""UI feedback before starting AI workers or displaying progress."""

from PySide6.QtWidgets import QMessageBox

from .ai_preflight import require_ai_mode
from .ai_text import AITextError
from .ai_dispatch import require_ai_request


def ensure_ai_mode(profile, mode, parent=None):
    try:
        require_ai_mode(profile, mode)
    except AITextError as error:
        QMessageBox.information(parent, 'AI Settings', str(error))
        return False
    return True


def ensure_ai_request(profile, mode, parent=None):
    """Fast/Deep preflight for callers using the API/CLI dispatcher."""
    try:
        require_ai_request(profile, mode)
    except AITextError as error:
        QMessageBox.information(parent, 'AI Settings', str(error))
        return False
    return True
