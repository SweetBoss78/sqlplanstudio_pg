"""Readable, escaped result details with per-rule learning links."""

from html import escape
import re

from common.ui_theme import theme_color
from .i18n import tr
from .sql_check_fonts import document_html, role_style


def detail_html(item, group, verdict, choices, context=''):
    def paragraph(text):
        return escape(text).replace('\n', '<br>')

    def section(title, content):
        return '<hr><h3>' + escape(title) + '</h3>' + content

    impacts = ' / '.join(tr('checklist.performance' if value == '성능' else 'checklist.correctness')
                         for value in item['impact_types'])
    labels = {choice['label']: (choice['id'], tr('check.choice.' + choice['id'])) for choice in choices}
    color = theme_color('accent')
    parts = ['<h2>' + escape(item['id'] + '. ' + item['title']) + '</h2>',
             '<p><b>' + escape(tr('check.group.' + group)) + ' · ' + escape(impacts) + '</b></p>',
             '<p>' + escape(tr('checklist.required_input')) + ': ' + paragraph(item['required_input']) + '</p>']
    if item.get('learning_url'):
        parts.insert(1, '<p><b>' + escape(tr('checker.learning_resources')) + '</b>: '
                     + '<a style="color:' + color + ';" href="' + escape(item['learning_url'], quote=True)
                     + '">' + escape(tr('checker.open_rule')) + '</a></p>')
    question = item['question']
    sql_start = re.search(r'(?m)^(?:SELECT\b|WITH\b|EXPLAIN\b|INSERT\b|-- DDL:)', question, re.I)
    if sql_start:
        question, sql = question[:sql_start.start()].rstrip(), question[sql_start.start():]
    else:
        sql = ''
    parts.append(section(tr('ui.checklist_table.question_2ab096e7'), '<p>' + paragraph(question) + '</p>'))
    if sql:
        parts.append('<pre style="' + role_style('code')
                     + 'white-space:pre-wrap;">' + escape(sql) + '</pre>')
    rows = []
    for option in item['options']:
        identifier, label = labels[option['key']]
        active = identifier == verdict
        background = theme_color('selection') if active else theme_color('panel')
        rows.append('<tr><td bgcolor="' + background + '"><b>' + escape(label)
                    + '</b></td><td bgcolor="' + background + '">' + paragraph(option['description']) + '</td></tr>')
    parts.append(section(tr('checker.criteria' if verdict else 'ui.checklist_table.review_criteria_8eeb0bbb'), '<table width="100%" cellspacing="2" cellpadding="8">' + ''.join(rows) + '</table>'))
    if not item.get('auto_check', True):
        parts.append(section(tr('ui.checklist_table.exclusion_reason_d77af76c'), '<p>' + paragraph(item['skip_reason']) + '</p>'))
    if context:
        parts.append(section(tr('checklist.context'), '<p>' + paragraph(context) + '</p>'))
    return document_html(''.join(parts))
