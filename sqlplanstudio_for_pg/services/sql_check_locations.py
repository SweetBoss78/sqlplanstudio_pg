"""Resolve AI SQL excerpts against the original text without trusting line numbers."""

import re


# Keep quoted strings, identifiers, dollar strings and comments intact. Only
# whitespace between tokens may differ; literal contents are never normalized.
_TOKENS = re.compile(
    r'(?P<tag>\$(?:[A-Za-z_][A-Za-z_0-9]*)?\$)[\s\S]*?(?P=tag)'
    r"|'(?:''|\\.|[^'])*'|\"(?:\"\"|[^\"])*\"|--[^\n]*|/\*[\s\S]*?\*/"
    r'|[^\W\d][\w$]*|\d+(?:\.\d+)?|::|>=|<=|<>|!=|\|\||->>|->|[^\s]',
    re.UNICODE,
)


def resolve_location(sql: str, location: dict) -> dict:
    lines = sql.splitlines()
    explanation = location.get("explanation")
    improvement = location.get("improvement")
    excerpt = location.get("sql_excerpt")
    result = {
        "start_line": None, "end_line": None,
        "sql_excerpt": excerpt.strip() if isinstance(excerpt, str) else "",
        "explanation": explanation.strip() if isinstance(explanation, str) else "",
        "improvement": improvement.strip() if isinstance(improvement, str) else "",
        "location_status": "unresolved",
    }
    if not result["sql_excerpt"]:
        return result
    excerpt = result["sql_excerpt"].replace("\r\n", "\n")
    # Models sometimes include a code fence or the line prefixes from the input.
    if excerpt.startswith("```") and excerpt.endswith("```"):
        excerpt = "\n".join(excerpt.splitlines()[1:-1])
    variants = [excerpt]
    numbered_lines = excerpt.splitlines()
    if numbered_lines and all(re.match(r"^\s*\d+\s*[:|]\s?", line) for line in numbered_lines):
        variants.append("\n".join(re.sub(r"^\s*\d+\s*[:|]\s?", "", line) for line in numbered_lines))
    tokens = list(_TOKENS.finditer("\n".join(lines)))
    source_values = [token.group() for token in tokens]
    start, end = location.get("start_line"), location.get("end_line")
    try:
        start = int(start) if type(start) in (int, str) else None
        end = int(end) if type(end) in (int, str) else None
    except ValueError:
        start = end = None
    candidates = set()
    normalized_sql = "\n".join(lines)
    for variant in variants:
        values = [token.group() for token in _TOKENS.finditer(variant)]
        if not values:
            continue
        for index in range(len(tokens) - len(values) + 1):
            if source_values[index:index + len(values)] == values:
                first, last = tokens[index].start(), tokens[index + len(values) - 1].end()
                candidates.add((first, last))
    matching_range = [pair for pair in candidates if start is not None and end is not None
                      and 1 <= start <= end <= len(lines)
                      and start <= normalized_sql.count("\n", 0, pair[0]) + 1
                      and normalized_sql.count("\n", 0, pair[1]) + 1 <= end]
    matches = matching_range if len(matching_range) == 1 else list(candidates)
    if len(matches) != 1:
        return result
    first, last = matches[0]
    actual_start = normalized_sql.count("\n", 0, first) + 1
    actual_end = normalized_sql.count("\n", 0, last) + 1
    result.update(start_line=actual_start, end_line=actual_end,
                  sql_excerpt=normalized_sql[first:last],
                  location_status="verified" if (start, end) == (actual_start, actual_end) else "corrected")
    return result
