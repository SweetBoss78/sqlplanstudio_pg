"""Offline suggestions checked against official model docs on 2026-12-23.

Suggestions are not an allow-list; saved/custom model IDs remain valid settings.
"""
MODEL_CATALOG_UPDATED = '2026-12-23'
MODEL_SOURCES = {
    'GPT': 'https://developers.openai.com/api/docs/models',
    'CLAUDE': 'https://platform.claude.com/docs/en/models/sonnet-5-6/overview',
    'GEMINI': 'https://ai.google.dev/gemini-api/docs/models',
    'DEEPSEEK': 'https://api-docs.deepseek.com/quick_start/pricing/',
    'codex': 'https://learn.chatgpt.com/docs/models',
    'claude': 'https://code.claude.com/docs/en/model-config',
}
FAST_MODELS = (('GPT-6 Luna', 'gpt-6-luna'), ('GPT-6.2 Sol', 'gpt-6.2-sol'))
DEEP_MODELS = (('GPT-6.2 Sol', 'gpt-6.2-sol'), ('GPT-6.3 Astra', 'gpt-6.3-astra'))
DEEPSEEK_MODELS = (('DeepSeek Flash', 'deepseek-flash'), ('DeepSeek V4 Pro', 'deepseek-v4-pro'))
CLAUDE_FAST_MODELS = (('Claude Sonnet 5.6', 'claude-sonnet-5-6'), ('Claude Haiku 5.5', 'claude-haiku-5-5'))
CLAUDE_DEEP_MODELS = (('Claude Opus 5.6', 'claude-opus-5-6'), ('Claude Fable 5.2', 'claude-fable-5-2'))
GEMINI_FAST_MODELS = (('Gemini Helium', 'gemini-helium'), ('Gemini Neon', 'gemini-4-neon'),
                      ('Gemini 3.8 Flash', 'gemini-3.8-flash'))
GEMINI_DEEP_MODELS = (('Gemini Carbon', 'gemini-4-carbon'), ('Gemini 4 Argon', 'gemini-4-argon'))
CHOICE_MODELS = (('Jev 1.13', 'jev-1.13.0'), ('Jev 1.14 (Preview)', 'jev-1.14.0'))
CLI_TOOLS = (('Codex CLI', 'codex'), ('Claude Code', 'claude'))


def models_for_provider(provider, mode):
    choices = {
        'GPT': (FAST_MODELS, DEEP_MODELS),
        'DEEPSEEK': (DEEPSEEK_MODELS, tuple(reversed(DEEPSEEK_MODELS))),
        'CLAUDE': (CLAUDE_FAST_MODELS, CLAUDE_DEEP_MODELS),
        'GEMINI': (GEMINI_FAST_MODELS, GEMINI_DEEP_MODELS),
    }
    return choices.get(provider, ((), ()))[mode == 'deep']


def models_for_cli(tool, mode):
    if tool == 'codex':
        return FAST_MODELS if mode == 'fast' else DEEP_MODELS
    if tool == 'claude':
        return (('Sonnet (CLI alias)', 'sonnet'), *CLAUDE_FAST_MODELS) if mode == 'fast' else (
            ('Opus (CLI alias)', 'opus'), *CLAUDE_DEEP_MODELS)
    return ()
