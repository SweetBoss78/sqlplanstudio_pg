"""Run a CLI AI that may use only this application's own tools."""

import json
from pathlib import Path

from .ai_cli import MAX_BYTES, CLIRequestControl, _json, classify_cli_failure
from .ai_openrouter import check_key, cli_environment
from .ai_usage import claude_usage, codex_usage
from .cli_process import CLIProcessError, cli_folder, resolve_cli, run_cli
from .mcp_tool_server import MCPToolServer


SERVER = 'sqlplanstudio'
TOKEN_VARIABLE = 'SQLPLANSTUDIO_TOOL_TOKEN'


def _claude_arguments(server, working, tools, *, model, output_schema, reasoning_effort, max_turns, timeout):
    # The token stays out of the command line, which other processes can read.
    config = working / 'mcp.json'
    config.write_text(json.dumps({'mcpServers': {SERVER: {
        'type': 'http', 'url': server.url,
        # Otherwise the CLI gives up on any call that takes longer than 60 seconds.
        'timeout': int(timeout * 1000),
        'headers': {'Authorization': 'Bearer ' + server.token}}}}), encoding='utf-8')
    return ['-p', '--disable-slash-commands', '--settings', '{"disableAllHooks":true}',
            '--model', model, '--effort', reasoning_effort,
            '--output-format', 'json', '--json-schema', json.dumps(output_schema, ensure_ascii=False),
            '--tools', '', '--strict-mcp-config', '--mcp-config', str(config),
            '--allowedTools', ','.join(f'mcp__{SERVER}__{name}' for name in tools),
            '--permission-mode', 'default', '--max-turns', str(max_turns),
            '--no-session-persistence', '--setting-sources', 'user']


# Codex has no switch for "only these tools", so everything else it offers is turned off by name.
# "apps" matters most: it exposes the services connected to the user's ChatGPT account.
CODEX_OFF = ('apps', 'plugins', 'computer_use', 'browser_use', 'browser_use_external', 'in_app_browser',
             'image_generation', 'goals', 'hooks', 'view_image', 'sleep_tool', 'shell_tool', 'tool_suggest',
             'workspace_dependencies')


def _codex_run(server, working, result_path, *, model, output_schema, reasoning_effort, timeout):
    schema_path = working / 'schema.json'
    schema_path.write_text(json.dumps(output_schema, ensure_ascii=False), encoding='utf-8')
    mcp = f'mcp_servers.{SERVER}.'
    settings = {**{f'features.{name}': False for name in CODEX_OFF},
                'approval_policy': 'never', 'agents.enabled': False, 'web_search': 'disabled',
                'model_reasoning_effort': reasoning_effort,
                mcp + 'url': server.url, mcp + 'bearer_token_env_var': TOKEN_VARIABLE,
                mcp + 'default_tools_approval_mode': 'approve', mcp + 'tool_timeout_sec': int(timeout)}
    arguments = []
    for name, value in settings.items():
        arguments += ['-c', f'{name}={json.dumps(value)}']
    # Ignoring config.toml also leaves out the user's own MCP servers; the login is still used.
    arguments += ['exec', '--ignore-user-config', '--ignore-rules', '--sandbox', 'read-only',
                  '--skip-git-repo-check', '--ephemeral', '--json', '--model', model,
                  '--output-schema', str(schema_path), '--output-last-message', str(result_path), '-']
    return arguments, {TOKEN_VARIABLE: server.token}


def _codex_events(output):
    events = []
    for line in output.splitlines():
        try:
            event = _json(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _codex_errors(events):
    """Only the CLI's own error messages; other events contain SQL and plans that could mislead."""
    messages = []
    for event in events:
        if event.get('type') in ('error', 'turn.failed'):
            error = event.get('error')
            message = error.get('message') if isinstance(error, dict) else event.get('message')
            if message:
                messages.append('ERROR: ' + ' '.join(str(message).split()))
    return '\n'.join(messages)


def run_cli_agent(*, tool, executable='', api_key='', model, prompt, tools, call, output_schema,
                  reasoning_effort='medium', timeout=900, max_turns=60, cancellation=None, on_usage=None):
    """Return the final structured answer after the AI has finished using the tools.

    on_usage receives the TokenUsage of the run, also when the run failed but reported it.
    """
    if tool not in ('claude', 'codex', 'openrouter'):
        raise CLIProcessError('unsupported')
    if len(prompt.encode('utf-8')) > MAX_BYTES:
        raise CLIProcessError('input_limit')
    control = CLIRequestControl(cancellation)
    _path, command = resolve_cli(tool, executable)
    if tool == 'openrouter':
        check_key(api_key)
    with MCPToolServer(SERVER, tools, call) as server, \
            cli_folder('sqlstudio-ai-agent-') as working:
        result_path = None
        if tool == 'codex':
            result_path = Path(working) / 'result.json'
            arguments, environment = _codex_run(server, Path(working), result_path, model=model,
                output_schema=output_schema, reasoning_effort=reasoning_effort, timeout=timeout)
        else:
            arguments = _claude_arguments(server, Path(working), tools, model=model,
                output_schema=output_schema, reasoning_effort=reasoning_effort, max_turns=max_turns,
                timeout=timeout)
            environment = (cli_environment(api_key, model, Path(working) / 'config')
                           if tool == 'openrouter' else None)
        code, output, errors = run_cli(command + arguments, cwd=working, cancellation=control,
                                       input_text=prompt, timeout=timeout, max_bytes=MAX_BYTES,
                                       environment=environment)
        usage = None
        if result_path is not None:
            events = _codex_events(output)
            usage, output = codex_usage(events), _codex_errors(events)
            if not code and result_path.is_file():
                if result_path.stat().st_size > MAX_BYTES:
                    raise CLIProcessError('output_limit')
                output = result_path.read_text(encoding='utf-8-sig')
        else:
            try:
                usage = claude_usage(_json(output))
            except (ValueError, AttributeError):
                pass  # The answer itself is checked below.
        if usage is not None and on_usage is not None:
            on_usage(usage)
    if control.is_set():
        raise CLIProcessError('cancelled')
    if code:
        raise CLIProcessError(classify_cli_failure(output + '\n' + errors, tool=tool))
    try:
        envelope = _json(output)
        if tool == 'codex':
            envelope = {'structured_output': envelope}
        if envelope.get('is_error') or envelope.get('subtype', 'success') != 'success':
            raise CLIProcessError(classify_cli_failure(json.dumps(envelope), tool=tool))
        answer = envelope.get('structured_output')
        if answer is None:
            answer = _json(envelope.get('result', ''))
        if not isinstance(answer, dict):
            raise ValueError
    except (ValueError, AttributeError):
        raise CLIProcessError('json') from None
    return answer
