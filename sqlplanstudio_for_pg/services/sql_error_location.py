"""Map an error position in the SQL sent to the DB back to the editor document."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ErrorLocation:
    line: int    # 1-based, as in the editor's line numbers
    column: int  # 1-based character
    offset: int  # index in the document
    line_text: str


def _plain(text: str) -> str:
    # QPlainTextEdit.toPlainText() returns these characters converted.
    return text.replace('\u2029', '\n').replace('\u2028', '\n').replace('\xa0', ' ')


def locate_error(document: str, end: int, sent: str, position: int | None) -> ErrorLocation | None:
    """position is 1-based in sent; end is where the executed SQL ends in document.

    Only the beginning of the SQL changes before it is sent (an EXPLAIN prefix is
    added or replaced), so the distance to the end identifies the same character.
    """
    if position is None or position < 1:
        return None
    rest = _plain(sent[position - 1:])
    offset = end - len(rest)
    if offset < 0 or _plain(document[offset:end]) != rest:
        return None  # In the added prefix, or not the text in the editor.
    start = document.rfind('\n', 0, offset) + 1
    stop = document.find('\n', offset)
    return ErrorLocation(document.count('\n', 0, offset) + 1, offset - start + 1, offset,
                         document[start:stop if stop >= 0 else len(document)])
