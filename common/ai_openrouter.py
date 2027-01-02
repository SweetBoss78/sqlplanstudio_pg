"""OpenRouter: one API key for many models, run through the installed Claude Code CLI."""

from dataclasses import dataclass
from http.client import HTTPException, HTTPSConnection
import json

from .cli_process import CLIProcessError


HOST = 'openrouter.ai'
MAX_BYTES = 32 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class OpenRouterModel:
    id: str
    input_price: float   # USD per million tokens
    output_price: float
    context: int


def cli_environment(api_key, model, config_directory):
    """Send this one CLI run to OpenRouter; None removes an inherited value.

    The separate configuration directory keeps the user's Claude login and settings out of the run,
    so a wrong key can never fall back to the Claude account.
    """
    return {
        'ANTHROPIC_BASE_URL': f'https://{HOST}/api', 'ANTHROPIC_AUTH_TOKEN': api_key, 'ANTHROPIC_API_KEY': '',
        'CLAUDE_CONFIG_DIR': str(config_directory), 'CLAUDE_CODE_OAUTH_TOKEN': None,
        'CLAUDE_CODE_USE_BEDROCK': None, 'CLAUDE_CODE_USE_VERTEX': None, 'CLAUDE_CODE_USE_FOUNDRY': None,
        'ANTHROPIC_CUSTOM_HEADERS': None, 'ANTHROPIC_MODEL': None, 'ANTHROPIC_SMALL_FAST_MODEL': model,
        'ANTHROPIC_DEFAULT_HAIKU_MODEL': model, 'ANTHROPIC_DEFAULT_SONNET_MODEL': model,
        'ANTHROPIC_DEFAULT_OPUS_MODEL': model, 'CLAUDE_CODE_SUBAGENT_MODEL': model,
        'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC': '1',
    }


def _get(path, *, api_key='', timeout=15, connection_ready=None):
    connection = HTTPSConnection(HOST, timeout=timeout)
    try:
        connection.connect()
        if connection_ready is not None:
            connection_ready(connection)
        connection.request('GET', path, headers={'Authorization': 'Bearer ' + api_key} if api_key else {})
        response = connection.getresponse()
        body = response.read(MAX_BYTES + 1)
    except (OSError, HTTPException):
        raise CLIProcessError('network') from None
    finally:
        if connection_ready is not None:
            connection_ready(None)
        connection.close()
    if response.status in (401, 403):
        raise CLIProcessError('api_key')
    if response.status == 402:
        raise CLIProcessError('credit')
    if response.status == 429:
        raise CLIProcessError('rate_limit')
    if response.status != 200 or len(body) > MAX_BYTES:
        raise CLIProcessError('response_failed')
    try:
        data = json.loads(body)['data']
    except (ValueError, KeyError, TypeError):
        raise CLIProcessError('response_failed') from None
    return data


def check_key(api_key):
    """The CLI retries a rejected key for over a minute, so ask OpenRouter first."""
    if not api_key:
        raise CLIProcessError('api_key')
    data = _get('/api/v1/key', api_key=api_key)
    remaining = data.get('limit_remaining') if isinstance(data, dict) else None
    if isinstance(remaining, (int, float)) and remaining <= 0:
        raise CLIProcessError('credit')


def available_models(*, connection_ready=None):
    """Models that can call tools, which structured answers and AI tuning need."""
    models = []
    data = _get('/api/v1/models', connection_ready=connection_ready)
    for item in data if isinstance(data, list) else ():
        try:
            identifier = item['id']
            if ('tools' not in item.get('supported_parameters', ()) or identifier.startswith('~')
                    or identifier.endswith((':batch', ':tee'))):
                continue
            prices = [float(item['pricing'][kind]) * 1e6 for kind in ('prompt', 'completion')]
            if min(prices) < 0:  # Routers without a fixed price.
                continue
            models.append(OpenRouterModel(identifier, *prices, int(item.get('context_length') or 0)))
        except (KeyError, TypeError, ValueError):
            continue
    if not models:
        raise CLIProcessError('response_failed')
    return tuple(sorted(models, key=lambda model: model.id))
