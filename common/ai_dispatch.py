"""Profile-aware Fast/Deep dispatch. Jev Choice keeps its separate API path."""
from dataclasses import dataclass

from .ai_text import AITextError, request_ai_text, require_api_key
from .i18n import tr


@dataclass(frozen=True, slots=True)
class AITarget:
    execution_mode: str
    provider: str
    model: str
    executable: str = ''


def ai_target(profile, mode='fast'):
    """Resolve the actual model without probing CLI, loading keys, or networking."""
    if mode not in ('fast', 'deep'):
        raise ValueError('Only Fast and Deep use this dispatcher; Jev remains separate.')
    if profile is None:
        raise AITextError(tr('ai.preflight.missing_profile'))
    execution = getattr(profile, 'execution_mode', 'api')
    if execution == 'cli':
        provider = getattr(profile, 'cli_tool', '')
        model = getattr(profile, 'cli_'+mode+'_model', '')
        executable = getattr(profile, 'cli_executable', '')
        if (provider not in ('codex', 'claude') or not isinstance(executable, str)
                or any(ord(c)<32 for c in executable)):
            raise AITextError(tr('ai.settings.invalid_execution'))
    elif execution == 'api':
        provider, model = getattr(profile, mode+'_provider'), getattr(profile, mode+'_model')
        executable = ''
        if provider not in ('GPT', 'DEEPSEEK', 'CLAUDE', 'GEMINI'):
            raise AITextError(tr('ai.settings.invalid_execution'))
    else:
        raise AITextError(tr('ai.settings.invalid_execution'))
    if (not isinstance(model, str) or not model or len(model)>256
            or any(c.isspace() or ord(c)<32 for c in model)):
        raise AITextError(tr('ai.settings.invalid_model', mode=mode.title()))
    return AITarget(execution, provider, model, executable)


def require_ai_request(profile, mode='fast'):
    """Preflight for services migrated to request_profile_text (stage 6)."""
    target = ai_target(profile, mode)
    if target.execution_mode == 'api':
        require_api_key(getattr(profile, mode+'_api_key', None), mode.title()+' AI')
    return target


def ai_mode_labels(profile):
    """Model chooser labels reflect CLI models as well as API models."""
    labels = []
    for mode in ('fast', 'deep'):
        target = ai_target(profile, mode)
        provider = {'codex': 'Codex CLI', 'claude': 'Claude Code'}.get(target.provider, target.provider)
        labels.append(f'{mode.title()} · {provider} · {target.model}')
    return labels


def request_profile_text(profile, *, mode='fast', **request):
    """Same JSON-string contract as request_ai_text, with no API fallback.

    Callers pass task arguments only (instructions/input/schema/cancellation).
    Transport, executable, credentials and model come exclusively from profile.
    """
    if {'provider', 'api_key', 'model', 'tool', 'executable'} & request.keys():
        raise TypeError('Transport and model arguments must come from the AI profile.')
    target = require_ai_request(profile, mode)
    if target.execution_mode == 'api':
        return request_ai_text(provider=target.provider, model=target.model,
                              api_key=getattr(profile, mode+'_api_key'), **request)
    from .ai_cli import request_cli_json
    from .cli_process import CLIProcessError
    try:
        return request_cli_json(tool=target.provider, executable=target.executable,
                                model=target.model, **request)
    except CLIProcessError as error:
        raise AITextError(tr('ai.cli_check.error.'+str(error))) from None
