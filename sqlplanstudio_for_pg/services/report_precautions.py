"""Fixed report cautions shared by the editor and generated report."""

from .report_language import text


def precaution_items(*, locale=None):
    return tuple(text(f'precaution_{number}', locale=locale) for number in range(1, 5))
