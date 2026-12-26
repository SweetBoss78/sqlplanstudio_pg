"""Validate only the credentials required by an AI operation."""

from .ai_text import AITextError, require_api_key
from .i18n import tr


def require_ai_mode(profile, mode):
    if mode not in ('fast', 'deep', 'choice'):
        raise ValueError('Unknown AI mode')
    if profile is None:
        raise AITextError(tr('ai.preflight.missing_profile', fallback='Select an AI profile in AI Settings first.'))
    if mode != 'choice' and getattr(profile, 'execution_mode', 'api') == 'cli':
        raise AITextError(tr('ai.settings.cli_unsupported_feature', fallback='This feature does not support CLI execution yet. Select an API profile.'))
    require_api_key(getattr(profile, mode + '_api_key', None),
                    'Choice (Jev)' if mode == 'choice' else mode.title() + ' AI')
