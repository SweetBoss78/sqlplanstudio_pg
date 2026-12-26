"""Relationship between an original verdict and an independent AI review."""

DETAIL_VERDICTS = ('review_needed', 'passed', 'not_applicable', 'insufficient_information')


def review_assessment(original, detail):
    if detail == 'insufficient_information':
        return 'uncertain'
    return 'supported' if original == detail else 'disputed'
