"""Render coverage tags without contaminating the plan used for parsing/export."""

import re


def set_coverage_text(editor, result=None):
    source = editor.plan_text()
    lines = source.split('\n')
    mapping, positions = {}, {}
    if result is not None:
        for node in result.nodes:
            if not node.index_coverage:
                continue
            number = node.start_line - 1
            if not 0 <= number < len(lines):
                continue
            original = lines[number]
            actual = re.search(r'\((?:actual\s[^)]*|never executed)\)', original)
            offset = actual.end() if actual else len(original)
            tag = ' ' + node.index_coverage
            rendered = original[:offset] + tag + original[offset:]
            mapping[rendered] = original
            positions[number] = (len(original[:offset].encode('utf-16-le')) // 2 + 1,
                                 len(node.index_coverage),
                                 node.index_prefix_count / node.index_key_count < 0.5)
            lines[number] = rendered
    editor._plan_annotation_lines = mapping
    text = '\n'.join(lines)
    if text != editor.toPlainText():
        cursor = editor.textCursor()
        line, column = cursor.blockNumber(), cursor.positionInBlock()
        vertical, horizontal = editor.verticalScrollBar().value(), editor.horizontalScrollBar().value()
        blocked = editor.blockSignals(True)
        try:
            editor.setPlainText(text)
            block = editor.document().findBlockByNumber(line)
            if block.isValid():
                cursor = editor.textCursor()
                cursor.setPosition(block.position() + min(column, block.length() - 1))
                editor.setTextCursor(cursor)
            editor.verticalScrollBar().setValue(vertical)
            editor.horizontalScrollBar().setValue(horizontal)
        finally:
            editor.blockSignals(blocked)
    return positions
