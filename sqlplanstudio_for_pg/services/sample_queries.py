"""XML에 저장된 SQL 샘플 목록을 UI와 독립적으로 읽는다."""

from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree
from common.i18n import tr, msg


class SampleQueryError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class SampleQuery:
    id: str
    name: str
    sql: str
    separator_before: bool = False


def load_sample_queries(path: Path) -> tuple[SampleQuery, ...]:
    try:
        root = ElementTree.fromstring(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ElementTree.ParseError) as error:
        raise SampleQueryError(msg('샘플 SQL 파일을 읽을 수 없습니다. {p0}을 확인하세요.', p0=path.name)) from error
    if root.tag != "samples":
        raise SampleQueryError(msg('샘플 SQL XML의 최상위 항목은 samples여야 합니다.'))
    samples = []
    identifiers = set()
    for item in root.findall("sample"):
        identifier = item.get("id", "").strip()
        name = item.get("name", "").strip()
        label_key = item.get('label_key', '').strip()
        if label_key:
            name = tr(label_key, fallback=name)
        else:
            name = msg(name)
        sql = item.findtext("sql", "").strip()
        if not identifier or identifier in identifiers or not name or not sql:
            raise SampleQueryError(msg('샘플 SQL의 id는 고유해야 하며 name과 sql이 필요합니다.'))
        identifiers.add(identifier)
        separator = item.get('separator_before', 'false')
        if separator not in ('true', 'false'):
            raise SampleQueryError('separator_before must be true or false.')
        samples.append(SampleQuery(identifier, name, sql, separator == 'true'))
    if not samples:
        raise SampleQueryError(msg('샘플 SQL 파일에 등록된 샘플이 없습니다.'))
    return tuple(samples)
