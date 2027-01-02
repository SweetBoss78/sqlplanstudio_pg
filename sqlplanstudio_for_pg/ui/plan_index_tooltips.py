"""Cached index metadata tooltips; never query the DB from the UI."""

import re

from PySide6.QtCore import QObject, QEvent
from PySide6.QtWidgets import QToolTip

from .plan_models import NODE_ID_ROLE, OPERATION_COLUMN
from .top_operations import TOP_OPERATION_COLUMN
from .code_tooltip import code_tooltip_html
from common.db_objects import parse_object_identifier
from ..services.index_key_display import collect_index_access, unused_key_spans


def index_is_used(name, used_indexes, *, schema=None):
    """Compare catalog names with quoted or schema-qualified plan identifiers."""
    try:
        for used in used_indexes:
            used_schema, used_name = parse_object_identifier(used)
            if used_name == name and (not used_schema or not schema or used_schema == schema):
                return True
    except ValueError:
        return False
    return False


def metadata_html(node, index_name=None, *, used_indexes=(), index_access=None):
    entries = node.index_metadata
    if index_name:
        entries = tuple(item for item in entries if item['name'] == index_name)
    if not entries:
        return ''
    title = entries[0]['schema'] + '.' + entries[0]['table']
    parts = [title]
    active_indexes = tuple(used_indexes) or ((node.index_name,) if node.index_name else ())
    highlighted = []
    dimmed = []
    char_offset = len(title) + 1
    line_count = 1
    for item in entries:
        definition = item['definition'].strip() or item['name']
        parts.append(definition)
        count = len(definition.split('\n'))
        if index_is_used(item['name'], active_indexes, schema=item['schema']):
            highlighted.extend(range(line_count, line_count + count))
            columns = access_columns_for(item['name'], index_access or {}, schema=item['schema'])
            dimmed.extend((char_offset + start, char_offset + end)
                          for start, end in unused_key_spans(definition, columns))
        line_count += count
        char_offset += len(definition) + 1
    if index_name and node.index_coverage:
        parts.append('Index Coverage: ' + node.index_coverage)
    return code_tooltip_html('\n'.join(parts), highlight_lines=highlighted, dim_spans=dimmed)


def access_columns_for(name, access, *, schema=None):
    matches = [columns for index, columns in access.items()
               if index_is_used(name, (index,), schema=schema)]
    return set().union(*matches) if matches else None


class PlanIndexTooltips(QObject):
    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        for view in (panel.raw_plan, panel.tree, panel.top_table):
            view.viewport().installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() != QEvent.Type.ToolTip:
            return False
        panel = self.panel
        result = panel._result
        if result is None:
            return False
        node = None
        index_name = None
        if watched is panel.raw_plan.viewport():
            cursor = panel.raw_plan.cursorForPosition(event.pos())
            owner = panel._line_owners.get(cursor.blockNumber() + 1)
            node = next((item for item in result.nodes if item.id == owner), None)
            if node is None or not node.index_metadata:
                return False
            text = cursor.block().text()
            position = cursor.positionInBlock()
            # Qt positions are UTF-16 offsets, unlike Python string indexes.
            position = len(text.encode('utf-16-le')[:position * 2].decode('utf-16-le', errors='ignore'))
            matches = []
            for item in node.index_metadata:
                for name, is_index in ((item['name'], True), (item['table'], False)):
                    for token in (name, '"' + name.replace('"', '""') + '"'):
                        for match in re.finditer(r'(?<![\w$])' + re.escape(token) + r'(?![\w$])', text):
                            if match.start() <= position < match.end():
                                matches.append((is_index, name))
            if not matches:
                return False
            selected = next((name for is_index, name in matches if is_index), None)
            index_name = selected
        else:
            view = panel.tree if watched is panel.tree.viewport() else panel.top_table
            index = view.indexAt(event.pos())
            column = OPERATION_COLUMN if view is panel.tree else TOP_OPERATION_COLUMN
            if not index.isValid() or index.column() != column:
                return False
            if view is panel.tree and panel.operation_details.button_rect(
                    view.visualRect(index)).contains(event.pos()):
                return False
            node_id = index.data(NODE_ID_ROLE)
            node = next((item for item in result.nodes if item.id == node_id), None)
        html = metadata_html(node, index_name,
            used_indexes=tuple(item.index_name for item in result.nodes if item.index_name),
            index_access=collect_index_access(result)) if node else ''
        if not html:
            return False
        QToolTip.showText(event.globalPos(), html, watched)
        return True
