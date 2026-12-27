"""고정폭 글꼴에서 한글 표시 너비를 반영하는 텍스트 표 포맷."""

from collections.abc import Iterable, Sequence
from .i18n import msg
import unicodedata


def display_width(text: str) -> int:
    """한글 등 전각 문자는 2칸, 결합 문자·서식 문자는 0칸으로 센다."""
    return sum(
        0 if unicodedata.category(character) in ("Mn", "Me", "Cf")
        else 2 if unicodedata.east_asian_width(character) in ("W", "F") else 1
        for character in text
    )


def _cell_lines(value: object) -> list[str]:
    text = "—" if value is None else str(value)
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ").split("\n")


def format_text_table(headers: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    """헤더와 값의 최대 표시 너비로 컬럼을 맞춘다. 여러 줄 값도 보존한다."""
    if not headers:
        return ""
    prepared = [[_cell_lines(value) for value in headers]]
    for row in rows:
        if len(row) != len(headers):
            raise ValueError(msg('텍스트 표의 헤더와 행 컬럼 수가 일치해야 합니다.'))
        prepared.append([_cell_lines(value) for value in row])
    widths = [
        max(display_width(line) for row in prepared for line in row[column])
        for column in range(len(headers))
    ]

    def render(row: list[list[str]]) -> list[str]:
        lines = []
        for line_number in range(max(len(cell) for cell in row)):
            values = [cell[line_number] if line_number < len(cell) else "" for cell in row]
            lines.append(" | ".join(
                value + " " * (width - display_width(value))
                for value, width in zip(values, widths)
            ))
        return lines

    output = render(prepared[0])
    output.append("-+-".join("-" * width for width in widths))
    for row in prepared[1:]:
        output.extend(render(row))
    return "\n".join(output)
