"""Installation/auth probes and an explicit, small structured-response test."""
from dataclasses import dataclass
import json
import re

from .ai_openrouter import check_key
from .cli_process import CLIProcessError, cli_folder, resolve_cli, run_cli
from .ai_cli import classify_cli_failure as _failure, request_cli_json


@dataclass
class CLICheckResult:
    path: str = ''
    version: str = ''
    installed: bool = False
    authenticated: bool = False
    auth_kind: str = 'unknown'
    model: str = ''
    response: bool = False
    structured: bool = False
    error: str = ''


def check_cli(tool, configured, *, api_key='', model='', cancellation, progress=lambda stage: None):
    result = CLICheckResult(model=model)
    try:
        progress('installation')
        result.path, command = resolve_cli(tool, configured)
        with cli_folder('sqlstudio-cli-check-') as working:
            code, output, errors = run_cli(command+['--version'], cwd=working, cancellation=cancellation)
            match = re.search(r'\b\d+\.\d+(?:\.\d+)?(?:[-+][A-Za-z0-9.-]+)?\b', output+'\n'+errors)
            if code or not match:raise CLIProcessError('version')
            result.installed, result.version = True, match.group(0)
            progress('authentication')
            if tool == 'openrouter':
                check_key(api_key)
                result.auth_kind = 'api_key'
            else:
                auth_args = ['login', 'status'] if tool == 'codex' else ['auth', 'status']
                code, output, errors = run_cli(command+auth_args, cwd=working, cancellation=cancellation)
            if tool == 'codex':
                text = (output+'\n'+errors).lower()
                if code or 'not logged in' in text:
                    raise CLIProcessError(_failure(text, trusted=True) if _failure(text, trusted=True) == 'unsupported' else 'login_required')
                if 'logged in' not in text:raise CLIProcessError('auth_unknown')
                result.auth_kind = 'api_key' if 'api key' in text else 'account' if 'chatgpt' in text else 'unknown'
            elif tool == 'claude':
                try:auth = json.loads(output)
                except ValueError:raise CLIProcessError('auth_unknown' if not code else _failure(errors, trusted=True)) from None
                if not isinstance(auth, dict):raise CLIProcessError('auth_unknown')
                if code or not auth.get('loggedIn'):raise CLIProcessError('login_required')
                result.auth_kind = {'claude.ai': 'account', 'oauth_token': 'account', 'api_key': 'api_key',
                                    'api_key_helper': 'api_key', 'third_party': 'third_party'}.get(auth.get('authMethod'), 'unknown')
            result.authenticated = True
            if not model:return result
            if len(model)>256 or not model.strip() or any(c.isspace() or ord(c)<32 for c in model):
                raise CLIProcessError('model')
            progress('response')
            schema = {'type': 'object', 'properties': {'ok': {'type': 'boolean', 'enum': [True]}},
                      'required': ['ok'], 'additionalProperties': False}
            output = request_cli_json(tool=tool, executable=configured, api_key=api_key, model=model,
                instructions='Connectivity test. Return only the JSON object {"ok":true}.',
                input_text='Return {"ok":true}.', schema_name='cli_connectivity',
                output_schema=schema, cancellation=cancellation, timeout=120,
                max_output_tokens=128)
            result.response = True
            progress('json')
            payload = json.loads(output)
            if not isinstance(payload, dict) or set(payload) != {'ok'} or payload['ok'] is not True:
                raise CLIProcessError('json')
            result.structured = True
    except CLIProcessError as error:
        result.error = str(error)
    except (ValueError, TypeError, OSError):
        result.error = 'json' if result.response else 'response_failed'
    return result
