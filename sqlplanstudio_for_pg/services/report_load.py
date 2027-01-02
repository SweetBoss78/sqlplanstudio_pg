"""Read SQLPlanStudio Markdown/HTML reports without executing HTML or SQL."""

import base64
from common.i18n import msg
import binascii
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
import re

from markdown_it import MarkdownIt

from .report_improvements import IMPROVEMENT_SECTIONS, NO_IMPROVEMENT
from .report_markdown import _code, _inline
from .report_language import LANGUAGES, text as report_text, variants


class ReportLoadError(ValueError):
    pass


@dataclass(frozen=True)
class LoadedReport:
    basic_info: dict[str, str]
    rationale: tuple[tuple[str, int], ...]
    causes: tuple[tuple[str, int], ...]
    improvements: tuple[tuple[str, int], ...]
    before_sql: str
    before_plan: str
    after_sql: str
    after_plan: str
    reference_info: str
    # Only reports written by automatic tuning have it.
    ai_tuning: tuple[tuple[str, int], ...] = ()
    # Only when the user compared the results.
    result_check: tuple[tuple[str, int], ...] = ()


class _ReportHTML(HTMLParser):
    """Convert legacy exported article structure back to Markdown."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.markdown_source = None
        self.parts = []
        self.article = False
        self.details = 0
        self.list_depth = 0
        self.items = []
        self.heading = None
        self.heading_text = []
        self.code = None

    def _flush_item(self):
        if self.items and not self.items[-1][2]:
            text, depth, _emitted = self.items[-1]
            self.parts.append("    " * max(0, depth - 1) + "- " + _inline("".join(text)))
            self.items[-1][2] = True

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "meta" and attributes.get("name") == "sqlplanstudio-markdown":
            self.markdown_source = attributes.get("content", "")
        if tag == "article":
            self.article = True
        if not self.article:
            return
        if self.code is not None:
            return
        if tag == "pre":
            self.code = []
        elif tag == "details":
            self.details += 1
        elif tag == "summary" or re.fullmatch(r"h[1-6]", tag):
            self.heading = max(2, self.details + 1) if tag == "summary" else int(tag[1])
            self.heading_text = []
        elif tag in ("ul", "ol"):
            self._flush_item()
            self.list_depth += 1
        elif tag == "li":
            self.items.append([[], self.list_depth, False])
        elif tag == "br":
            self.handle_data(" ")

    def handle_endtag(self, tag):
        if not self.article:
            return
        if self.code is not None:
            if tag == "pre":
                self.parts.append(_code("".join(self.code), "text"))
                self.code = None
            return
        if tag == "summary" or re.fullmatch(r"h[1-6]", tag):
            if self.heading is not None:
                self.parts.append("#" * self.heading + " " + "".join(self.heading_text))
                self.heading = None
        elif tag == "details":
            self.details = max(0, self.details - 1)
        elif tag == "li":
            self._flush_item()
            if self.items:
                self.items.pop()
        elif tag in ("ul", "ol"):
            self.list_depth = max(0, self.list_depth - 1)
        elif tag == "article":
            self.article = False

    def handle_data(self, data):
        if not self.article:
            return
        if self.code is not None:
            self.code.append(data)
        elif self.heading is not None:
            self.heading_text.append(data)
        elif self.items and not self.items[-1][2]:
            self.items[-1][0].append(data)


def _plain_children(children) -> str:
    return "".join(
        " " if child.type in ("softbreak", "hardbreak") else child.content
        for child in children
        if child.type in ("text", "code_inline", "softbreak", "hardbreak")
    )


def _plain(token) -> str:
    return _plain_children(token.children or ())


def _basic_pair(token) -> tuple[str, str] | None:
    children = token.children or []
    opening = next((index for index, child in enumerate(children) if child.type == "strong_open"), None)
    if opening is not None and not _plain_children(children[:opening]).strip():
        closing = next((index for index in range(opening + 1, len(children)) if children[index].type == "strong_close"), None)
        if closing is not None:
            label = _plain_children(children[opening + 1:closing]).strip()
            suffix = _plain_children(children[closing + 1:]).strip()
            if suffix.startswith(":"):
                return label, suffix[1:].strip()
    text = _plain(token).strip()
    if ":" in text:
        label, value = text.split(":", 1)
        return label.strip(), value.strip()
    return None


def _normal_title(title: str) -> str:
    return re.sub(r"\s+", "", re.sub(r"^\s*\d+(?:[-.]\d+)*[.、]?\s*", "", title))


def _improvement_entries(entries):
    sections = {heading: [] for heading in IMPROVEMENT_SECTIONS}
    aliases = {alias: heading for key, heading in zip(('sql_changes', 'indexes', 'other'), IMPROVEMENT_SECTIONS) for alias in variants(key)}
    reference_aliases = {report_text('after_reference', locale=locale, section=report_text('after', locale=locale)) for locale in LANGUAGES}
    current = IMPROVEMENT_SECTIONS[0]
    for text, indent in entries:
        if indent == 1 and text in aliases:
            current = aliases[text]
        elif text.strip() and text not in variants('none'):
            if text in reference_aliases:
                text = report_text('after_reference', section=report_text('after'))
            sections[current].append((text, max(2, indent)))
    result = []
    for heading, items in sections.items():
        result.append((heading, 1))
        result.extend(items or [(NO_IMPROVEMENT, 2)])
    return tuple(result)


def parse_report_markdown(markdown: str) -> LoadedReport:
    titles = {key: {_normal_title(value) for value in variants(key)} for key in (
        'title', 'basic', 'rationale', 'causes', 'improvements', 'before', 'after', 'reference', 'sql', 'plan', 'ai_tuning', 'result_check'
    )}
    tokens = MarkdownIt("js-default").parse(markdown)
    current, side, depth = None, None, 0
    basic = {}
    entries = {key: [] for key in ("rationale", "causes", "improvements", "ai_tuning", "result_check")}
    code = {}
    seen = set()
    report_title = False
    for index, token in enumerate(tokens):
        if token.type == "heading_open" and token.level == 0:
            title = _normal_title(_plain(tokens[index + 1]))
            current = None
            if token.tag == "h1" and title in titles['title']:
                report_title = True
            elif title in titles['basic']:
                current = "basic"
            elif title in titles['rationale']:
                current = "rationale"
            elif title in titles['causes']:
                current = "causes"
            elif title in titles['improvements']:
                current = "improvements"
            elif title in titles['before']:
                side = "before"
            elif title in titles['after']:
                side = "after"
            elif title in titles['reference']:
                current = "reference_info"
            elif title in titles['ai_tuning']:
                current = "ai_tuning"
            elif title in titles['result_check']:
                current = "result_check"
            elif side and title in titles['sql'] | {"개선전SQL", "개선후SQL"}:
                current = side + "_sql"
            elif side and title in titles['plan'] | {"개선전실행계획", "개선후실행계획"}:
                current = side + "_plan"
            if current:
                seen.add(current)
        elif token.type in ("bullet_list_open", "ordered_list_open"):
            depth += 1
        elif token.type in ("bullet_list_close", "ordered_list_close"):
            depth -= 1
        elif token.type == "inline" and depth:
            text = _plain(token).strip()
            if current == "basic":
                pair = _basic_pair(token)
                if pair is not None:
                    label, value = pair
                    if label in basic:
                        raise ReportLoadError(msg('기본정보 항목이 중복되었습니다: {p0}', p0=label))
                    basic[label] = "" if value == "—" else value
            elif current in entries and text:
                entries[current].append((text, max(1, depth)))
        elif token.type in ("fence", "code_block") and current in (
            "before_sql", "before_plan", "after_sql", "after_plan", "reference_info"
        ):
            if current in code:
                raise ReportLoadError(msg('한 영역에 여러 코드 블록이 있어 보고서를 복원할 수 없습니다.'))
            code[current] = token.content.removesuffix("\n")
    required = {"basic", "causes", "improvements", "before_sql", "before_plan", "after_sql", "after_plan", "reference_info"}
    if not report_title or not required.issubset(seen) or not basic:
        raise ReportLoadError(msg('Tuning Booster 튜닝결과서 형식이 아닙니다. 기본정보·분석 내용·개선전후 SQL과 실행계획·참고정보를 확인하세요.'))
    if not (required - {"basic", "causes", "improvements"}).issubset(code):
        raise ReportLoadError(msg('보고서의 SQL·실행계획 또는 참고정보 코드 블록이 누락되었습니다.'))
    return LoadedReport(
        basic, tuple(entries["rationale"]), tuple(entries["causes"]),
        _improvement_entries(entries["improvements"]), **code, ai_tuning=tuple(entries["ai_tuning"]),
        result_check=tuple(entries["result_check"]),
    )


def load_report(path: Path) -> LoadedReport:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as error:
        raise ReportLoadError(msg('보고서 파일을 UTF-8로 읽을 수 없습니다.')) from error
    if path.suffix.lower() in (".html", ".htm"):
        parser = _ReportHTML()
        # The head holds the whole source of newer reports; the page itself is then not needed.
        head, end, page = text.partition('</head>')
        parser.feed(head + end)
        if parser.markdown_source is None:
            parser.feed(page)
        parser.close()
        if parser.markdown_source is not None:
            try:
                text = base64.b64decode(parser.markdown_source, validate=True).decode("utf-8")
            except (ValueError, binascii.Error, UnicodeError) as error:
                raise ReportLoadError(msg('HTML에 포함된 보고서 원문이 손상되었습니다.')) from error
        else:
            text = "\n\n".join(parser.parts)
    elif path.suffix.lower() != ".md":
        raise ReportLoadError(msg('MD 또는 HTML 보고서 파일을 선택하세요.'))
    return parse_report_markdown(text)
