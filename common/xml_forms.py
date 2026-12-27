"""XML 입력 양식 정의의 검증과 저장."""

from dataclasses import dataclass
from .i18n import msg
from datetime import date
from pathlib import Path
import os
import tempfile
from xml.etree import ElementTree


class XmlFormError(ValueError):
    pass


FORM_CONSTANTS = frozenset(("SQLTIME", "SQLBUFFERS"))


@dataclass(frozen=True, slots=True)
class FormField:
    id: str
    label: str
    kind: str
    default: str
    placeholder: str
    tooltip: str
    options: tuple[str, ...] = ()
    label_aliases: tuple[str, ...] = ()
    option_aliases: tuple[tuple[str, str], ...] = ()
    option_values: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class FormDefinition:
    title: str
    fields: tuple[FormField, ...]


def parse_form(text: str) -> FormDefinition:
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as error:
        raise XmlFormError(msg('XML 구문 오류: {p0}', p0=error)) from error
    if root.tag != "form":
        raise XmlFormError(msg('최상위 태그는 form이어야 합니다.'))
    fields = []
    identifiers = set()
    for item in root:
        identifier = item.get("id", "").strip()
        label = item.get("label", "").strip()
        kind = item.get("type", "text").strip()
        if item.tag != "field" or not identifier or not label or identifier in identifiers:
            raise XmlFormError(msg('각 field에 고유한 id와 label이 필요합니다.'))
        if kind not in ("text", "combo", "date"):
            raise XmlFormError(msg('{p0}: type은 text, combo 또는 date여야 합니다.', p0=label))
        if any(child.tag != "option" for child in item):
            raise XmlFormError(msg('{p0}: 하위 태그는 option만 사용할 수 있습니다.', p0=label))
        options = tuple((child.text or "").strip() for child in item)
        if kind == "combo" and (not options or any(not value for value in options) or len(set(options)) != len(options)):
            raise XmlFormError(msg('{p0}: 중복되지 않은 option 값이 필요합니다.', p0=label))
        if kind != "combo" and options:
            raise XmlFormError(msg('{p0}: combo 이외의 항목에는 option을 넣을 수 없습니다.', p0=label))
        default = item.get("default", options[0] if options else "")
        if kind == "combo" and default not in options:
            raise XmlFormError(msg('{p0}: default는 option 중 하나여야 합니다.', p0=label))
        if kind == "date" and default not in ("", "NOW", "YYYY-MM-DD"):
            try:
                if date.fromisoformat(default).isoformat() != default:
                    raise ValueError
            except ValueError as error:
                raise XmlFormError(msg('{p0}: default는 NOW, YYYY-MM-DD, 빈 값 또는 YYYY-MM-DD 형식의 날짜여야 합니다.', p0=label)) from error
        identifiers.add(identifier)
        fields.append(FormField(
            identifier, label, kind, default,
            item.get("placeholder", ""), item.get("tooltip", ""), options,
        ))
    if not fields:
        raise XmlFormError(msg('입력 항목이 하나 이상 필요합니다.'))
    return FormDefinition(root.get("title", "").strip() or msg('기본정보'), tuple(fields))


def load_form(path: Path, *, locale: str = 'en') -> FormDefinition:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise XmlFormError(msg('양식 파일을 읽을 수 없습니다: {p0}', p0=path.name)) from error
    return parse_form_text(path, text, locale=locale)


def parse_form_text(path: Path, text: str, *, locale: str = 'en') -> FormDefinition:
    if path.suffix.lower() == '.json':
        from .json_forms import parse_json_form
        return parse_json_form(text, locale=locale)
    return parse_form(text)


def save_form(path: Path, text: str, *, locale: str = 'en') -> FormDefinition:
    definition = parse_form_text(path, text, locale=locale)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(text)
        os.replace(temporary, path)
    except (OSError, UnicodeError) as error:
        raise XmlFormError(msg('양식을 저장할 수 없습니다. 파일 경로와 쓰기 권한을 확인하세요.')) from error
    finally:
        if temporary is not None and temporary.exists():
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
    return definition
