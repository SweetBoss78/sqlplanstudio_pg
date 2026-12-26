"""Metadata needs for the built-in PostgreSQL SQL Checker rules."""

METADATA_REQUIRED = frozenset({'C02', 'J03'})
METADATA_HELPFUL = frozenset({'C03', 'C04', 'C05', 'J06', 'S04', 'Q01'})


def group_checklist_items(config: dict) -> list[tuple[str, list[dict]]]:
    """Use current editable titles; keep new user rules explicitly unclassified."""
    groups = {key: [] for key in ('metadata_required', 'metadata_helpful', 'sql_only', 'unclassified')}
    for section in config['sections']:
        for item in section['items']:
            identifier = item['id']
            if identifier in METADATA_REQUIRED:
                key = 'metadata_required'
            elif identifier in METADATA_HELPFUL:
                key = 'metadata_helpful'
            elif identifier in BUILTIN_SQL_ONLY:
                key = 'sql_only'
            else:
                key = 'unclassified'
            groups[key].append(item)
    return [(key, items) for key, items in groups.items() if items]


BUILTIN_SQL_ONLY = frozenset({
    'C01', 'C06', 'C07', 'C08', 'C09',
    'J01', 'J02', 'J04', 'J05', 'J07',
    'S01', 'S02', 'S03', 'S05', 'S06', 'S07',
    'Q02', 'Q03', 'Q04', 'P01', 'P02', 'N02',
})
