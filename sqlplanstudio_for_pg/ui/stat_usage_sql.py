"""Column-specific observed SQL, using parser-resolved reference highlights."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QTextCursor, QTextFormat
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QSplitter,QTextEdit

from common.sql_highlighter import SqlSyntaxHighlighter
from common.ui_fonts import set_font_role
from common.ui_theme import on_theme_changed,theme_color,themed_style
from common.ui_panels import panel_header
from .icons import DialogFooter
from .i18n import tr,action
from .table_header_sort import TableHeaderSort


class ColumnSqlDialog(QDialog):
    def __init__(self,target,column,queries,table_factory,parent=None,*,title='Column Usage'):
        super().__init__(parent)
        self._columns=(column,) if isinstance(column,str) else tuple(column)
        caption=', '.join(self._columns)
        self.setWindowTitle(title+' · '+' · '.join(filter(None,(target['nspname']+'.'+target['relname'],caption))))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint,True)
        self.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint,True)
        self.setSizeGripEnabled(True)
        self.resize(1200,760)
        queries=sorted(queries,key=lambda item:(
            -int(item['calls']),int(item['queryid']),
            item.get('selected_operation',{}).get('line',0)))
        self._queries=queries
        self._has_plan=any('selected_operation' in item for item in queries)
        self._selected=None
        layout=QVBoxLayout(self)
        layout.setContentsMargins(12,12,12,12)
        layout.setSpacing(10)
        heading_label=QLabel(' · '.join(filter(None,(target['nspname']+'.'+target['relname'],caption))))
        heading_label.setTextFormat(Qt.TextFormat.PlainText)
        set_font_role(heading_label,'header')
        heading=panel_header()
        heading_layout=QHBoxLayout(heading)
        heading_layout.setContentsMargins(10,0,10,0)
        heading_layout.addWidget(heading_label)
        layout.addWidget(heading)
        help_text=QLabel(tr('stat_usage.plan_help') if self._has_plan else tr('stat_usage.sql_help'))
        help_text.setWordWrap(True)
        set_font_role(help_text,'secondary')
        themed_style(help_text,'color:@secondary@;')
        layout.addWidget(help_text)
        if self._has_plan:
            note=QLabel(tr('stat_usage.compound_hint'))
            note.setWordWrap(True)
            set_font_role(note,'secondary')
            themed_style(note,'color:@secondary@;')
            layout.addWidget(note)
        splitter=QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(6)
        splitter.setChildrenCollapsible(False)
        rows=[[str(item['queryid']),int(item['calls']),
              *([', '.join(map(str,item['selected_operation'].get('operation_lines',
                     (item['selected_operation']['line'],)))),item['selected_operation'].get('operation_count',1),
                 item['selected_operation']['operation']] if self._has_plan else [])] for item in queries]
        self.query_list=table_factory(['Query ID','Calls','Plan Line','Operations','Operation'] if self._has_plan else ['Query ID','Calls'],rows)
        if self._has_plan:
            for row,item in enumerate(queries):
                operation=item['selected_operation']
                self.query_list.item(row,2).setToolTip('Plan Lines: '+', '.join(
                    map(str,operation.get('operation_lines',(operation['line'],)))))
        # Query ID and the first plan line sort as numbers.
        self.query_list.header_sort=TableHeaderSort(self.query_list,[[int(item['queryid']),row[1],
            *([item['selected_operation']['line'],*row[3:]] if self._has_plan else [])] for item,row in zip(queries,rows)])
        self.query_list.setMinimumWidth(250)
        from .plan_input import LineNumberEditor
        self.editor=LineNumberEditor()
        self.editor.setReadOnly(True)
        self.highlighter=SqlSyntaxHighlighter(self.editor.document())
        splitter.addWidget(self.query_list)
        if self._has_plan:
            from PySide6.QtWidgets import QWidget
            code_splitter=QSplitter(Qt.Orientation.Vertical)
            code_splitter.setChildrenCollapsible(False)
            code_splitter.setHandleWidth(6)
            self.plan_editor=LineNumberEditor()
            self.plan_editor.setReadOnly(True)
            for caption,editor in (('SQL',self.editor),('Execution Plan · GENERIC_PLAN',self.plan_editor)):
                page=QWidget()
                page_layout=QVBoxLayout(page)
                page_layout.setContentsMargins(0,0,0,0)
                page_layout.setSpacing(0)
                header=panel_header()
                header_layout=QHBoxLayout(header)
                header_layout.setContentsMargins(10,0,10,0)
                label=QLabel(caption)
                set_font_role(label,'header')
                header_layout.addWidget(label)
                page_layout.addWidget(header)
                page_layout.addWidget(editor,1)
                code_splitter.addWidget(page)
            code_splitter.setSizes([300,300])
            splitter.addWidget(code_splitter)
        else:
            splitter.addWidget(self.editor)
        splitter.setStretchFactor(0,0)
        splitter.setStretchFactor(1,1)
        splitter.setSizes([320,850])
        layout.addWidget(splitter,1)
        self.query_list.currentCellChanged.connect(self._select_query)
        footer=DialogFooter()
        footer.add_button(action('action.close'),self.reject)
        layout.addWidget(footer)
        on_theme_changed(self,self._highlight)
        if queries:
            self.query_list.setCurrentCell(0,0)

    def _select_query(self,row,*_):
        self._selected=self._queries[self.query_list.header_sort.source_row(row)] if 0<=row<len(self._queries) else None
        self.editor.setPlainText(self._selected['query'] if self._selected else '')
        if self._has_plan:
            self.plan_editor.setPlainText(self._selected.get('generic_plan','') if self._selected else '')
        self._highlight()
        if self._selected:
            positions=self._selected.get('locations',{}).get('columns',{})
            spans={span for column in self._columns for span in positions.get(column,())}
            if spans:
                cursor=QTextCursor(self.editor.document())
                cursor.setPosition(min(start for start,_end in spans))
                self.editor.setTextCursor(cursor)
                self.editor.centerCursor()

    def _highlight(self):
        selections=[]
        if self._selected:
            locations=self._selected.get('locations',{})
            table_color=QColor(theme_color('accent'))
            table_color.setAlpha(45)
            column_spans={span for name in self._columns for span in locations.get('columns',{}).get(name,())}
            for spans,column in ((locations.get('tables',()),False),
                (column_spans,True)):
                for start,end in sorted(spans):
                    selection=QTextEdit.ExtraSelection()
                    selection.cursor=QTextCursor(self.editor.document())
                    selection.cursor.setPosition(start)
                    selection.cursor.setPosition(end,QTextCursor.MoveMode.KeepAnchor)
                    if column:
                        selection.format.setForeground(QColor(theme_color('after_fg')))
                        selection.format.setFontWeight(QFont.Weight.Bold)
                    else:
                        selection.format.setBackground(table_color)
                    selections.append(selection)
        self.editor.setExtraSelections(selections)
        if self._has_plan:
            operation=self._selected.get('selected_operation') if self._selected else None
            lines=operation['lines'] if operation else ()
            self.plan_editor.set_selected_operation_lines(lines)
            plan_selections=[]
            for line in lines:
                block=self.plan_editor.document().findBlockByNumber(line-1)
                if not block.isValid():
                    continue
                selection=QTextEdit.ExtraSelection()
                selection.cursor=QTextCursor(block)
                selection.format.setProperty(QTextFormat.Property.FullWidthSelection,True)
                selection.format.setBackground(QColor(theme_color('match_bg')))
                selection.format.setForeground(QColor(theme_color('match_text')))
                plan_selections.append(selection)
            self.plan_editor.setExtraSelections(plan_selections)
            if operation:
                block=self.plan_editor.document().findBlockByNumber(operation['line']-1)
                if block.isValid():
                    self.plan_editor.setTextCursor(QTextCursor(block))
                    self.plan_editor.centerCursor()
