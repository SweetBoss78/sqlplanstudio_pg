"""Configuration-only eligibility for Jev/CLI initial SQL Checker verdicts.

No CLI probes, credentials loading, network calls or profile writes occur here.
Availability describes configuration, not successful authentication or access.
"""
from dataclasses import dataclass

from common.ai_dispatch import ai_target
from common.ai_profiles import AIProfile, CHOICE_MODELS, CLI_NAMES
from common.ai_text import AITextError, require_api_key
from common.i18n import tr


_REASONS = {
    'missing_profile': 'Select an AI profile in AI Settings (top AI profile button) first.',
    'invalid_jev_provider': 'Select Jev as the initial-verdict API provider.',
    'invalid_jev_model': 'Select a supported Jev model in AI Settings (top AI profile button).',
    'missing_jev_key': 'Configure the Jev API key in AI Settings (top AI profile button).',
    'invalid_jev_key': 'Check the format of the Jev API key in AI Settings (top AI profile button).',
    'cli_mode_required': 'Select CLI connection in the current AI profile to use CLI checking.',
    'invalid_cli_tool': 'Select Codex CLI, Claude Code or OpenRouter in AI Settings (top AI profile button).',
    'missing_openrouter_key': 'Enter the OpenRouter API key in AI Settings (top AI profile button).',
    'invalid_cli_path': 'Check the CLI executable path in AI Settings (top AI profile button).',
    'invalid_cli_model': 'Enter a valid CLI Fast model ID in AI Settings (top AI profile button).',
}


@dataclass(frozen=True, slots=True)
class CheckMethodAvailability:
    method: str
    available: bool
    provider: str = ''
    model: str = ''
    reason_code: str = ''

    @property
    def reason(self) -> str:
        if not self.reason_code:
            return ''
        return tr('checker.method.unavailable.' + self.reason_code,
                  fallback=_REASONS[self.reason_code])


@dataclass(frozen=True, slots=True)
class CheckerMethods:
    jev: CheckMethodAvailability
    cli: CheckMethodAvailability

    @property
    def options(self) -> tuple[CheckMethodAvailability, ...]:
        return self.jev, self.cli

    @property
    def default_method(self) -> str | None:
        # Choose only before a request; never use this as failure fallback.
        # CLI availability already requires the selected profile to use CLI mode.
        if self.cli.available:
            return 'cli'
        return next((option.method for option in self.options if option.available), None)

    def get(self, method: str) -> CheckMethodAvailability:
        if method not in ('jev', 'cli'):
            raise ValueError('Unknown SQL Checker initial-verdict method')
        return getattr(self, method)


def _jev_method(profile: AIProfile) -> CheckMethodAvailability:
    def unavailable(code):
        return CheckMethodAvailability('jev', False, reason_code=code)

    if profile.choice_provider != 'JEV':
        return unavailable('invalid_jev_provider')
    if profile.choice_model not in {identifier for _name, identifier in CHOICE_MODELS}:
        return unavailable('invalid_jev_model')
    key = profile.choice_api_key
    if not isinstance(key, str) or not key.strip():
        return unavailable('missing_jev_key')
    try:
        require_api_key(key, 'Jev')
    except AITextError:
        return unavailable('invalid_jev_key')
    return CheckMethodAvailability('jev', True, provider='JEV', model=profile.choice_model)


def _cli_method(profile: AIProfile) -> CheckMethodAvailability:
    def unavailable(code):
        return CheckMethodAvailability('cli', False, reason_code=code)

    if getattr(profile, 'execution_mode', 'api') != 'cli':
        return unavailable('cli_mode_required')
    if profile.cli_tool not in CLI_NAMES:
        return unavailable('invalid_cli_tool')
    if (not isinstance(profile.cli_executable, str)
            or any(ord(c) < 32 for c in profile.cli_executable)):
        return unavailable('invalid_cli_path')
    try:
        target = ai_target(profile, 'fast')
    except AITextError:
        return unavailable('invalid_cli_model')
    if profile.cli_tool == 'openrouter' and not profile.cli_api_key:
        return unavailable('missing_openrouter_key')
    return CheckMethodAvailability('cli', True, provider=target.provider, model=target.model)


def checker_methods(profile: AIProfile | None) -> CheckerMethods:
    """Return independent, secret-free Jev and CLI availability snapshots.

    Jev depends only on its own API configuration. CLI requires CLI mode and
    its Fast configuration; missing Jev, Fast/Deep API keys or a Deep model do
    not prevent CLI initial checking. Empty executable means PATH discovery
    at request time. Installation, login and model access are not probed here.
    """
    if profile is None:
        return CheckerMethods(*(CheckMethodAvailability(method, False, reason_code='missing_profile')
                                for method in ('jev', 'cli')))
    return CheckerMethods(_jev_method(profile), _cli_method(profile))


def require_checker_method(profile: AIProfile | None, method: str) -> CheckMethodAvailability:
    """Recheck the selected method before execution without changing selection."""
    selected = checker_methods(profile).get(method)
    if not selected.available:
        raise AITextError(selected.reason)
    return selected
