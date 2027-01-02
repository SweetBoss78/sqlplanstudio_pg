"""Shared display labels for verified initial Checker results."""
from common.ai_model_catalog import CLI_NAMES
from .i18n import tr


def initial_model_label(result):
    if result.get('method') == 'cli':
        provider = CLI_NAMES.get(result.get('provider'), 'CLI')
        return tr('checker.cli.model_label', provider=provider, model=result['model'])
    return tr('checker.jev.model_label', model=result.get('model', 'Jev'))


def initial_confidence_hint(answer):
    if answer.get('confidence_source') == 'model_estimate':
        return tr('checker.cli.confidence_hint')
    if answer.get('choice') == 'skipped':
        return ''
    return tr('checker.jev.confidence_hint')


def initial_verdict_label(answer):
    verdict = answer['choice']
    text = tr('check.choice.' + verdict)
    if verdict == 'skipped':
        return text
    if answer.get('confidence_source') == 'model_estimate':
        return text + ' · ' + tr('checker.cli.confidence', value=f"{answer['confidence']:.1%}")
    probabilities = answer.get('probabilities', {})
    if verdict in probabilities:
        text += f"({probabilities[verdict]:.1%})"
    return text
