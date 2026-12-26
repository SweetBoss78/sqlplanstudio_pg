"""Compatibility imports for the shared AI API profile UI."""

from common.ui_ai_profiles import AIProfileEditor as SharedEditor, AIProfilesDialog as SharedProfilesDialog


class AIProfileEditor(SharedEditor):
    def __init__(self, profile, parent=None):
        super().__init__(profile, parent, allow_cli=True)


class AIProfilesDialog(SharedProfilesDialog):
    def __init__(self, store, catalog, parent=None):
        super().__init__(store, catalog, parent, allow_cli=True)

__all__ = ["AIProfileEditor", "AIProfilesDialog"]
