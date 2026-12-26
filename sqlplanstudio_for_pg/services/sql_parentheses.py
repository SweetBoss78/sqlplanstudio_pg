"""Find SQL parentheses while ignoring quoted text and comments."""

import re


_DOLLAR_QUOTE = re.compile(r'\$(?:[^\W\d]\w*)?\$')


def find_parentheses(sql: str, position: int, *, find_end: bool) -> tuple[int, int] | None:
    """Find nearest '(' to the left, or nearest ')' to the right, then its mate.

    Positions are Python string offsets. Parentheses directly under the cursor
    participate in the search. An unmatched nearest parenthesis returns None.
    """
    openings, closings, stack, pairs = [], [], [], {}
    index, length = 0, len(sql)
    while index < length:
        if sql.startswith('--', index):
            end = sql.find('\n', index + 2)
            index = length if end < 0 else end + 1
            continue
        if sql.startswith('/*', index):
            depth = 1
            index += 2
            while index < length and depth:
                if sql.startswith('/*', index):
                    depth += 1
                    index += 2
                elif sql.startswith('*/', index):
                    depth -= 1
                    index += 2
                else:
                    index += 1
            continue
        character = sql[index]
        if character in ("'", '"'):
            escaped = character == "'" and index > 0 and sql[index - 1] in 'eE' and (
                index < 2 or not (sql[index - 2].isalnum() or sql[index - 2] in '_$')
            )
            index += 1
            while index < length:
                if escaped and sql[index] == '\\':
                    index += 2
                elif sql[index] == character:
                    index += 1
                    if index < length and sql[index] == character:
                        index += 1
                    else:
                        break
                else:
                    index += 1
            continue
        if character == '$' and (index == 0 or not (sql[index - 1].isalnum() or sql[index - 1] in '_$')):
            quote = _DOLLAR_QUOTE.match(sql, index)
            if quote:
                end = sql.find(quote.group(), quote.end())
                index = length if end < 0 else end + len(quote.group())
                continue
        if character == '(':
            openings.append(index)
            stack.append(index)
        elif character == ')':
            closings.append(index)
            if stack:
                start = stack.pop()
                pairs[start] = index
                pairs[index] = start
        index += 1
    position = max(0, min(position, length))
    anchor = next((offset for offset in reversed(openings) if offset <= position), None) if find_end else next(
        (offset for offset in closings if offset >= position), None
    )
    if anchor is None or anchor not in pairs:
        return None
    mate = pairs[anchor]
    return min(anchor, mate), max(anchor, mate)
