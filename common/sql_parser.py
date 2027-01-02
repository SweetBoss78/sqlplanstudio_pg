"""PostgreSQL 구문 분석기(libpg_query, BSD)를 불러 Python 구문 트리로 돌려준다. DB·Qt에 의존하지 않는다.

postgast(BSD)에 든 라이브러리의 JSON 출력을 쓴다. protobuf 출력은 중첩이 약 50단계를 넘으면 읽지 못한다.
노드 종류·필드·열거형은 postgast에 든 libpg_query 정의(pg_query_pb2)에서 만들고, 이름은 PostgreSQL 소스와 같다.
위치는 byte가 아니라 글자 단위로 바꿔 준다. 없는 노드·글자·목록은 None.
OSLER for PG V2(osler/sql/parser.py)에서 가져왔고, 구문 트리를 다시 SQL로 바꾸는 deparse_* 함수를 더했다.
"""

from __future__ import annotations

import json
import re
from bisect import bisect_right
from collections.abc import Iterator
from enum import IntEnum
from types import SimpleNamespace
from typing import Any

from google.protobuf.message import DecodeError, Message
from postgast import __version__ as _VERSION, PgQueryError, deparse, parse, scan
from postgast.errors import PgQueryError, check_error
from postgast.keywords import COL_NAME_KEYWORDS, RESERVED_KEYWORDS, TYPE_FUNC_NAME_KEYWORDS
from postgast.native import lib
from postgast.pg_query_pb2 import DESCRIPTOR, Node as _ProtoNode

PARSER_ID = "libpg_query"
QUOTED_KEYWORDS = COL_NAME_KEYWORDS | RESERVED_KEYWORDS | TYPE_FUNC_NAME_KEYWORDS   # 이름으로 쓰려면 따옴표가 필요할 수 있는 말

_STRING, _MESSAGE, _ENUM, _BOOL = 9, 11, 14, 8          # protobuf 필드 형 번호
_POSITIONS = {"location", "stmt_location", "list_start", "list_end", "rexpr_list_start", "rexpr_list_end",
              "name_location"}
_ANY = "Node"                                            # 어떤 노드든 올 수 있는 자리: {"종류": {…}}로 한 겹 싸여 있다
_CONSTANTS = ("ival", "fval", "boolval", "sval", "bsval")


class ParseError(Exception):
    """구문 오류. position = 문제가 된 글자의 위치(0부터), 모르면 None."""

    def __init__(self, message: str, position: int | None = None):
        super().__init__(message if position is None else f"{message}, at index {position}")
        self.position = position


class Node:
    """구문 트리 노드. 종류마다 하위 클래스가 있고 필드 이름은 __slots__에 있다."""

    __slots__ = ()

    def __repr__(self) -> str:
        shown = ", ".join(f"{name}={value!r}" for name in self.__slots__ if (value := getattr(self, name)) is not None)
        return f"<{type(self).__name__} {shown}>"


def _make_enums() -> dict[str, type[IntEnum]]:
    return {kind.name: IntEnum(kind.name, {value.name: value.number for value in kind.values})
            for kind in DESCRIPTOR.enum_types_by_name.values()}


def _make_nodes() -> tuple[dict[str, type[Node]], dict[str, dict[str, tuple]]]:
    """노드 클래스와, 종류별 {필드: (형, 형 이름, 처음 값)}."""
    classes, fields = {}, {}
    for kind in DESCRIPTOR.message_types_by_name.values():
        if kind.name == _ANY:
            continue
        shape = {}
        for field in kind.fields:
            target = field.message_type or field.enum_type
            empty = None if field.is_repeated or field.type in (_STRING, _MESSAGE) else False if field.type == _BOOL else 0
            shape[field.json_name] = (field.type, target.name if target else None, empty)
        slots = ("isnull", "val", "location") if kind.name == "A_Const" else tuple(shape)
        fields[kind.name] = shape
        classes[kind.name] = type(kind.name, (Node,), {"__slots__": slots})
    return classes, fields


_ENUMS = _make_enums()
_CLASSES, _FIELDS = _make_nodes()
ast = SimpleNamespace(Node=Node, **_CLASSES)
enums = SimpleNamespace(**_ENUMS)


class _Characters:
    """UTF-8 byte 위치 → 글자 위치."""

    def __init__(self, text: str):
        self._ends: list[int] = []                       # ASCII가 아닌 글자가 끝나는 byte 위치
        self._extra: list[int] = []                      # 그때까지 더 쓴 byte 수
        if text.isascii():
            return
        extra = 0
        for index, char in enumerate(text):
            code = ord(char)
            if code >= 0x80:
                extra += 1 if code < 0x800 else 2 if code < 0x10000 else 3
                self._ends.append(index + 1 + extra)
                self._extra.append(extra)

    def at(self, position: int) -> int:
        found = bisect_right(self._ends, position)
        return position - self._extra[found - 1] if found else position


class _Builder:
    """JSON → 노드. 깊은 SQL에서 재귀 한도에 걸리지 않도록, 빈 노드를 먼저 만들고 채울 일을 쌓아 둔다."""

    def __init__(self, characters: _Characters):
        self._at = characters.at
        self._waiting: list[tuple[Node, str, dict]] = []

    def build(self, kind: str, data: dict) -> Any:
        root = self._node(kind, data)
        while self._waiting:
            self._fill(*self._waiting.pop())
        return root

    def _node(self, kind: str, data: dict) -> Any:
        """kind 종류의 빈 노드(내용은 나중에 채운다). 목록(List)은 tuple로 푼다."""
        if kind == _ANY:
            if not data:
                return None
            kind, data = next(iter(data.items()))
        if kind == "List":
            return tuple(self._node(_ANY, item) for item in data.get("items", ()))
        node = _CLASSES[kind]()
        self._waiting.append((node, kind, data))
        return node

    def _fill(self, node: Node, kind: str, data: dict) -> None:
        if kind == "A_Const":
            self._fill_constant(node, data)
            return
        for name, (form, target, empty) in _FIELDS[kind].items():
            value = data.get(name)
            if value is None:
                value = empty
            elif form == _MESSAGE:
                value = tuple(self._node(target, item) for item in value) if type(value) is list else self._node(target, value)
            elif form == _ENUM:
                value = _ENUMS[target][value]
            elif name in _POSITIONS:
                value = self._at(value) if value >= 0 else None          # -1 = 위치를 모름
            setattr(node, name, value)

    def _fill_constant(self, node: Any, data: dict) -> None:
        """상수: 값 노드(Integer·Float·Boolean·String·BitString)를 val에 둔다. NULL이면 None."""
        node.isnull = data.get("isnull", False)
        node.location = self._at(data.get("location", 0))
        name = next((name for name in _CONSTANTS if name in data), None)
        node.val = self._node(_FIELDS["A_Const"][name][1], data[name]) if name else None


def parse_tree(text: str) -> dict:
    """libpg_query의 JSON 구문 트리 그대로. 위치는 UTF-8 byte 단위이고, 오류는 parse_sql과 같다."""
    result = lib.pg_query_parse(text.encode("utf-8"))
    try:
        check_error(result)
        return json.loads(result.parse_tree)
    except PgQueryError as error:
        if "stack depth limit" in error.message:
            raise RecursionError(error.message) from None
        position = (error.cursorpos or 0) - 1                             # 이미 글자 단위
        if not 0 <= position < len(text):                                 # 문장 끝에서 난 오류는 가리킬 글자가 없다
            position = None
        raise ParseError(error.message, position) from None
    finally:
        lib.pg_query_free_parse_result(result)


def parse_sql(text: str) -> tuple:
    """문장마다 RawStmt 하나. 문법이 틀리면 ParseError, 중첩이 너무 깊으면 RecursionError."""
    build = _Builder(_Characters(text)).build
    return tuple(build("RawStmt", item) for item in parse_tree(text).get("stmts", ()))


def walk(node: Any) -> Iterator[Node]:
    """node와 그 아래 모든 노드(위에서 아래로, 적힌 순서대로)."""
    waiting = [node]
    while waiting:
        item = waiting.pop()
        if isinstance(item, tuple):
            waiting.extend(reversed(item))
        elif isinstance(item, Node):
            yield item
            waiting.extend(value for name in reversed(item.__slots__)
                           if isinstance(value := getattr(item, name), (Node, tuple)))


def parser_version() -> str:
    return f"postgast-{_VERSION}"


# 구문 트리 → SQL. protobuf 트리는 중첩이 약 50단계를 넘으면 읽지 못하므로(DecodeError), 그때는 원문을 쓴다.

_CONDITION = "SELECT 1 WHERE "


def _messages(message: Message) -> Iterator[Message]:
    yield message
    for field, value in message.ListFields():
        if field.type == _MESSAGE:
            for item in value if field.is_repeated else (value,):
                yield from _messages(item)


def _without_explain(text: str) -> str:
    """앞의 EXPLAIN과 옵션을 떼어 낸 원문."""
    raw = text.encode("utf-8")
    tokens = [token for token in scan(text).tokens if not raw[token.start:token.end].startswith((b"--", b"/*"))]
    words = [raw[token.start:token.end].decode("utf-8").lower() for token in tokens]
    index = 0
    while words[index] == "explain":
        index += 1
        if words[index] == "(" and words[index + 1] not in ("select", "with", "values", "("):
            index = words.index(")", index) + 1
        else:
            while words[index] in ("analyze", "analyse", "verbose"):
                index += 1
    end = tokens[-1].start if words[-1] == ";" else tokens[-1].end
    return raw[tokens[index].start:end].decode("utf-8")


def _proto_tree(text: str) -> Any:
    try:
        return parse(text)
    except PgQueryError:
        parse_tree(text)                                                  # 같은 오류를 위치가 담긴 ParseError로 낸다
        raise


def deparse_statement(text: str) -> str:
    """문장 하나를 다시 쓴 SQL. EXPLAIN은 떼고 안의 문장만 남긴다."""
    try:
        tree = _proto_tree(text)
    except DecodeError:
        return _without_explain(text)
    statement = tree.stmts[0]
    while statement.stmt.WhichOneof("node") == "explain_stmt":
        inner = _ProtoNode()
        inner.CopyFrom(statement.stmt.explain_stmt.query)
        statement.stmt.CopyFrom(inner)
    return deparse(tree)


def drop_text_casts(condition: str, alias: str, columns: Any) -> str:
    """조건식을 다시 쓰면서 columns에 든 컬럼에 바로 붙은 ::text를 없앤다."""
    try:
        tree = _proto_tree(_CONDITION + condition)
    except DecodeError:
        return condition
    for node in list(_messages(tree)):
        if not isinstance(node, _ProtoNode) or node.WhichOneof("node") != "type_cast":
            continue
        cast = node.type_cast
        if cast.arg.WhichOneof("node") != "column_ref":
            continue
        kind = tuple(part.string.sval for part in cast.type_name.names if part.HasField("string"))
        fields = cast.arg.column_ref.fields
        names = [part.string.sval for part in fields if part.HasField("string")]
        if (kind in (("text",), ("pg_catalog", "text")) and not cast.type_name.array_bounds
                and names and len(names) == len(fields)
                and names[-1] in columns and (len(names) == 1 or len(names) == 2 and names[0] == alias)):
            column = _ProtoNode()
            column.CopyFrom(cast.arg)
            node.CopyFrom(column)
    return deparse(tree).removeprefix(_CONDITION)


def deparse_index(definition: str) -> tuple[tuple[str, ...], tuple[str, ...], str]:
    """CREATE INDEX 정의의 (키마다 적힌 글, INCLUDE 컬럼마다 적힌 글, 부분 인덱스 조건)."""
    tree = _proto_tree(definition)
    index = tree.stmts[0].stmt.index_stmt

    def one(item: Any) -> str:
        single = type(tree)()
        single.CopyFrom(tree)
        target = single.stmts[0].stmt.index_stmt
        target.ClearField("index_params")
        target.ClearField("index_including_params")
        target.ClearField("where_clause")
        target.ClearField("options")
        target.idxname, target.access_method, target.unique = "i", "btree", False
        target.nulls_not_distinct, target.table_space = False, ""
        target.relation.schemaname, target.relation.relname = "", "t"
        target.index_params.add().CopyFrom(item)
        return re.fullmatch(r"CREATE INDEX i ON (?:ONLY )?t USING btree \((.*)\)", deparse(single), re.S)[1]

    predicate = ""
    if index.HasField("where_clause"):
        holder = _proto_tree(_CONDITION + "true")
        holder.stmts[0].stmt.select_stmt.where_clause.CopyFrom(index.where_clause)
        predicate = deparse(holder).removeprefix(_CONDITION)
    return tuple(map(one, index.index_params)), tuple(map(one, index.index_including_params)), predicate
