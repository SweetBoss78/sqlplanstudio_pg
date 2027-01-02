"""Side-by-side comparison of two SQL texts or two text execution plans, as rows."""

from dataclasses import dataclass
from difflib import SequenceMatcher
import re


EQUAL, REMOVED, ADDED, CHANGED, METRICS = 'eq', 'del', 'add', 'chg', 'num'
# Lines further apart than this are not paired as "the same line, edited".
_PAIR_DISTANCE = 8
_PAIR_RATIO = .72

_METRICS = re.compile(r'\s*\((?:cost|actual|never)[^)]*\)')
_SUMMARY = re.compile(r'(?:Settings|Planning|Execution|JIT)\b')
_CONDITION = re.compile(r'(?:Cond|Condition|(?<!by )Filter|Key|Output|Settings)$')
_NUMBER = re.compile(r'[\d.]+')
_WORD = re.compile(r'\w+|\s+|[^\w\s]')

Line = tuple[int, str]  # 1-based number and text


@dataclass(frozen=True)
class Row:
    kind: str
    before: Line | None
    after: Line | None


def _opcodes(before, after):
    return SequenceMatcher(None, before, after, autojunk=False).get_opcodes()


def split_lines(text: str) -> list[str]:
    return text.replace('\r\n', '\n').replace('\r', '\n').split('\n') if text else []


def changed_words(before: str, after: str) -> tuple[list[tuple[str, bool]], list[tuple[str, bool]]]:
    """Both lines as (text, changed) pieces."""
    left, right = _WORD.findall(before), _WORD.findall(after)
    pieces = ([], [])
    for tag, a, b, c, d in _opcodes(left, right):
        for side, words in enumerate((left[a:b], right[c:d])):
            if words:
                pieces[side].append((''.join(words), tag != 'equal'))
    return pieces


def _alone(before, after) -> list[Row]:
    return [Row(REMOVED, line, None) for line in before] + [Row(ADDED, None, line) for line in after]


def _nearest_similar(before, after) -> tuple[int, int] | None:
    for distance in range(_PAIR_DISTANCE):
        for i in range(distance + 1):
            j = distance - i
            if i < len(before) and j < len(after):
                left, right = before[i][1].strip(), after[j][1].strip()
                if left and SequenceMatcher(None, left, right).ratio() > _PAIR_RATIO:
                    return i, j
    return None


def _replaced(before, after) -> list[Row]:
    rows = []
    while before and after:
        pair = _nearest_similar(before, after)
        if pair is None:
            break
        i, j = pair
        rows += _alone(before[:i], after[:j])
        rows.append(Row(CHANGED, before[i], after[j]))
        before, after = before[i + 1:], after[j + 1:]
    return rows + _alone(before, after)


def sql_rows(before: str, after: str) -> list[Row]:
    """Compare line by line; a line that only moved in or out is the same line."""
    left, right = (list(enumerate(split_lines(text), 1)) for text in (before, after))
    rows = []
    for tag, a, b, c, d in _opcodes([text.strip() for _n, text in left], [text.strip() for _n, text in right]):
        if tag == 'equal':
            rows += [Row(EQUAL, *pair) for pair in zip(left[a:b], right[c:d])]
        else:
            rows += _replaced(left[a:b], right[c:d])
    return rows


def _nodes(text: str) -> list[list[Line]]:
    """Each plan node, or summary line, with the detail lines below it."""
    nodes = []
    for number, line in enumerate(split_lines(text), 1):
        if not nodes or line.lstrip().startswith('->') or _SUMMARY.match(line):
            nodes.append([])
        nodes[-1].append((number, line))
    return nodes


def _node_name(line: str) -> str:
    name = _METRICS.sub('', line).replace('->', '', 1)
    return ' '.join(re.sub(r'((?:Planning|Execution)(?: Time)?):.*', r'\1', name).split())


def _label(line: str) -> str:
    return line.strip().split(':')[0]


def _detail_kind(before: str, after: str) -> str:
    left, right = before.split(), after.split()
    if left == right:
        return EQUAL
    label = _label(before)
    if label == 'Buffers':
        return METRICS
    # A number inside a condition is part of the query, not a measurement.
    if not _CONDITION.search(label) and _NUMBER.sub('#', ' '.join(left)) == _NUMBER.sub('#', ' '.join(right)):
        return METRICS
    return CHANGED


def plan_rows(before: str, after: str) -> list[Row]:
    """Match nodes by operation and object, then compare what each node reports."""
    left, right = _nodes(before), _nodes(after)
    rows = []
    for tag, a, b, c, d in _opcodes([_node_name(node[0][1]) for node in left],
                                    [_node_name(node[0][1]) for node in right]):
        if tag != 'equal':
            rows += _alone([line for node in left[a:b] for line in node], [line for node in right[c:d] for line in node])
            continue
        for old, new in zip(left[a:b], right[c:d]):
            same = old[0][1].split() == new[0][1].split()
            rows.append(Row(EQUAL if same else METRICS, old[0], new[0]))
            old, new = old[1:], new[1:]
            for part, i, j, k, m in _opcodes([_label(line[1]) for line in old], [_label(line[1]) for line in new]):
                if part == 'equal':
                    rows += [Row(_detail_kind(x[1], y[1]), x, y) for x, y in zip(old[i:j], new[k:m])]
                else:
                    rows += _alone(old[i:j], new[k:m])
    return rows
