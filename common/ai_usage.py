"""Token usage that an AI CLI reports for one run."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """Input includes the cached part and output includes the reasoning part, as they are billed."""
    input: int
    cached: int
    output: int
    reasoning: int | None = None


def _count(values, name):
    value = values.get(name)
    return value if type(value) is int and value >= 0 else 0


def claude_usage(envelope):
    """All models of the run together; None when the CLI reported nothing."""
    models = envelope.get('modelUsage')
    models = [item for item in models.values() if isinstance(item, dict)] if isinstance(models, dict) else []
    if not models:
        return None
    total = lambda name: sum(_count(item, name) for item in models)
    cached = total('cacheReadInputTokens')
    return TokenUsage(total('inputTokens') + total('cacheCreationInputTokens') + cached, cached, total('outputTokens'),
                      total('thinkingTokens') if any('thinkingTokens' in item for item in models) else None)


def codex_usage(events):
    """Usage of the finished turns in the event list of `codex exec --json`."""
    turns = [event['usage'] for event in events
             if event.get('type') == 'turn.completed' and isinstance(event.get('usage'), dict)]
    if not turns:
        return None
    total = lambda name: sum(_count(item, name) for item in turns)
    return TokenUsage(total('input_tokens'), total('cached_input_tokens'), total('output_tokens'),
                      total('reasoning_output_tokens') if any('reasoning_output_tokens' in item for item in turns) else None)
