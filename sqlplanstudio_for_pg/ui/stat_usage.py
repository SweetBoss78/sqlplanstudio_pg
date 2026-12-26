"""Native statistics viewer, with a bounded background read-only lookup."""
from PyQt6.QtCore import QPoint, QThread, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QProgressBar,
    QWidget,QScrollArea,QGroupBox,QFormLayout,QGridLayout,QTableWidget,
    QTableWidgetItem,QHeaderView,QAbstractItemView,QLayout,QFrame,QToolButton,QSizePolicy,QPushButton,QMessageBox)

from common.ui_fonts import set_font_role
from common.ui_theme import themed_style
from common.ui_panels import panel_header,configure_result_body,pill_label
from .fit_content import FitScrollArea,fit_height
from .icons import DialogFooter,apply_button_icon
from .report_section import ReportSectionShortcut
from .stat_usage_access import AccessPathPage,plan_path_table,sql_path_table
from .i18n import tr, action
from .table_header_sort import TableHeaderSort
from ..services.stat_usage import fetch_stat_usage
from ..services.sql_history_usage import analyze_sql_history
from ..services.column_usage import CATEGORIES


USAGE_ABBREVIATIONS={
    'SELECT':'S','WRITE':'WR','FILTER':'F','EQUALITY':'=','RANGE':'><','LIKE':'LK',
    'NULL':'N','JOIN':'J','GROUP BY':'GBY','ORDER BY':'OBY','HAVING':'H',
}


# Column Usage positions; usage categories follow the seek column.
USAGE_COMMENT_COLUMN,USAGE_SQLS_COLUMN,USAGE_SEEK_COLUMN=3,4,6


def _usage_short(value):
    return USAGE_ABBREVIATIONS.get(value,value)


class StatUsageWorker(QThread):
    progress=pyqtSignal(str)

    def __init__(self,profile,identifier,parent,*,history_data=None,base_snapshot=None):
        super().__init__(parent)
        self.profile,self.identifier=profile,identifier
        self.result,self.error=None,''
        self.history_data=history_data
        self.base_snapshot=base_snapshot

    def run(self):
        try:
            if self.history_data is None:
                self.result=fetch_stat_usage(self.profile,self.identifier,self.progress.emit,self.isInterruptionRequested,
                    base_snapshot=self.base_snapshot)
            else:
                self.result=analyze_sql_history(self.profile,self.history_data,self.progress.emit,self.isInterruptionRequested)
        except InterruptedError:
            pass
        except Exception as error:
            self.error=str(error)


def _format(value):
    if value is None:
        return 'N/A'
    if isinstance(value,bool):
        return 'Yes' if value else 'No'
    if isinstance(value,int):
        return f'{value:,}'
    if isinstance(value,float):
        return f'{value:,.3f}'
    return str(value)


def _size(value):
    if value is None:
        return 'N/A'
    for unit in ('B','KiB','MiB','GiB','TiB'):
        if value<1024 or unit=='TiB':
            return f'{value:,.2f} {unit}'
        value/=1024


class StatUsagePanel(QWidget):
    shutdown_ready=pyqtSignal()
    loaded=pyqtSignal(object)

    def __init__(self,profile,identifier,parent=None,*,show_heading=True,base_snapshot=None):
        super().__init__(parent)
        self._closing=False
        self._data=None
        self._profile,self._identifier=profile,identifier
        self._base_snapshot=base_snapshot
        self.sections=[]
        layout=QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(10)
        self.title=QLabel(identifier+' · '+profile.name+' / '+profile.database)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setWordWrap(False)
        self.title.setToolTip(self.title.text())
        set_font_role(self.title,'header')
        heading=panel_header()
        heading_layout=QHBoxLayout(heading)
        heading_layout.setContentsMargins(10,0,10,0)
        heading_layout.addWidget(self.title)
        self.partition_badge=pill_label('')
        set_font_role(self.partition_badge,'secondary')
        self.partition_badge.setSizePolicy(QSizePolicy.Policy.Maximum,QSizePolicy.Policy.Fixed)
        self.partition_badge.hide()
        heading_layout.setSpacing(10)
        heading_layout.addWidget(self.partition_badge,0,Qt.AlignmentFlag.AlignVCenter)
        heading_layout.addStretch()
        layout.addWidget(heading)
        heading.setVisible(show_heading)
        self.status=QLabel(tr('stat_usage.loading'))
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        set_font_role(self.status,'secondary')
        themed_style(self.status,'color:@secondary@;')
        layout.addWidget(self.status)
        self.progress=QProgressBar()
        self.progress.setRange(0,0)
        self.progress.setFixedHeight(5)
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)
        self.notice=QLabel()
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setWordWrap(True)
        themed_style(self.notice,'QLabel {color:@warning_text@;background:@warning_bg@;'
            'border:1px solid @border@;border-radius:4px;padding:6px 8px;}')
        self.notice.hide()
        layout.addWidget(self.notice)
        usage=[_usage_short(name)+' '+('WHERE' if name=='FILTER' else name) for name in CATEGORIES]
        marks=[text.strip() for text in tr('stat_usage.legend_access').split('·')]
        # Lines break between entries, never inside one such as "GBY GROUP BY".
        self.legend=QLabel('\n'.join(' · '.join(text.replace(' ','\u00a0') for text in (title,*entries))
            for title,entries in (('Column Usage',usage),('Access Path',marks))))
        self.legend.setTextFormat(Qt.TextFormat.PlainText)
        self.legend.setWordWrap(True)
        set_font_role(self.legend,'code')
        self.legend.setToolTip('>< = RANGE (<, <=, >, >=, BETWEEN)')
        themed_style(self.legend,'color:@secondary@;background:@header@;border:1px solid @border@;'
            'border-radius:4px;padding:4px 6px;')
        self.legend.hide()
        self.navigation=panel_header()
        self._navigation_layout=QHBoxLayout(self.navigation)
        self._navigation_layout.setContentsMargins(8,4,8,4)
        self._navigation_layout.setSpacing(6)
        self._navigation_layout.addStretch()
        self.analyze_button=QPushButton(tr('stat_usage.analyze_sql'))
        apply_button_icon(self.analyze_button,'search')
        self.analyze_button.setAutoDefault(False)
        self.analyze_button.setToolTip(tr('stat_usage.compound_hint'))
        self.analyze_button.clicked.connect(self._confirm_analysis)
        self._navigation_layout.addWidget(self.analyze_button)
        self.navigation.hide()
        layout.addWidget(self.navigation)
        layout.addWidget(self.legend)
        page=QWidget()
        self._flow=QVBoxLayout(page)
        self._flow.setContentsMargins(0,0,0,0)
        self._flow.setSpacing(10)
        self._flow.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self._flow.addStretch(1)
        self.scroll_area=QScrollArea()
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setWidget(page)
        layout.addWidget(self.scroll_area,1)
        self.retry_button=QPushButton(tr('stat_usage.retry'))
        self.retry_button.clicked.connect(self._retry)
        self.retry_button.hide()
        layout.addWidget(self.retry_button)
        self.worker=StatUsageWorker(profile,identifier,self,base_snapshot=base_snapshot)
        self.worker.progress.connect(self.status.setText)
        self.worker.finished.connect(self._loaded)
        QTimer.singleShot(0,self.worker.start)

    def shutdown(self):
        self._closing=True
        if self.worker is None:
            return True
        self.worker.requestInterruption()
        self.status.setText(tr('stat_usage.stopping'))
        self.setEnabled(False)
        return False

    def _retry(self):
        if self.worker is not None or self._closing:
            return
        self.retry_button.hide()
        self.progress.show()
        self.status.setText(tr('stat_usage.loading'))
        themed_style(self.status,'color:@secondary@;')
        self.worker=StatUsageWorker(self._profile,self._identifier,self,base_snapshot=self._base_snapshot)
        self.worker.progress.connect(self.status.setText)
        self.worker.finished.connect(self._loaded)
        self.worker.start()

    def _loaded(self):
        worker=self.worker
        worker.wait()
        self.worker=None
        self.progress.hide()
        self.analyze_button.setEnabled(True)
        if self._closing:
            self.shutdown_ready.emit()
        elif worker.error:
            self.status.setText(worker.error)
            themed_style(self.status,'color:@danger@;')
            self.retry_button.setVisible(self._data is None)
        elif worker.result:
            if worker.history_data is None:
                self._render(worker.result)
                self.loaded.emit(worker.result)
            else:
                self._data=worker.result
                self._update_summary(worker.result)
                self._render_columns(worker.result)
                self._render_access_paths(worker.result)
        worker.deleteLater()

    def _confirm_analysis(self):
        if self.worker is not None or self._data is None:
            return
        answer=QMessageBox.warning(self,tr('stat_usage.analyze_sql'),tr('stat_usage.analyze_sql_confirm'),
            QMessageBox.StandardButton.Ok|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Ok)
        if answer==QMessageBox.StandardButton.Ok:
            self._analyze_sql_history()

    def _analyze_sql_history(self):
        if self.worker is not None or self._data is None or self._closing:
            return
        self.analyze_button.setEnabled(False)
        themed_style(self.status,'color:@secondary@;')
        self.status.setText(tr('stat_usage.analyze_sql_loading'))
        self.progress.show()
        self.worker=StatUsageWorker(self._profile,self._identifier,self,history_data=self._data)
        self.worker.progress.connect(self.status.setText)
        self.worker.finished.connect(self._loaded)
        self.worker.start()

    def _table(self,headers,rows):
        table=QTableWidget(len(rows),len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True)
        table.setWordWrap(False)
        table.setShowGrid(False)
        table.verticalHeader().hide()
        set_font_role(table,'code')
        set_font_role(table.horizontalHeader(),'header')
        table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        for row,values in enumerate(rows):
            for column,value in enumerate(values):
                item=QTableWidgetItem(_format(value))
                item.setToolTip(_format(value))
                if isinstance(value,(int,float)):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
                table.setItem(row,column,item)
        table.resizeColumnsToContents()
        for column in range(len(headers)):
            table.setColumnWidth(column,min(420,max(75,table.columnWidth(column)+12)))
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        return table

    def _section(self,title,body):
        section=QFrame()
        section.setObjectName('statUsageSection')
        themed_style(section,'QFrame#statUsageSection {border:1px solid @border@;background:@panel@;}')
        layout=QVBoxLayout(section)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(0)
        toggle=QToolButton()
        toggle.setText(title)
        toggle.setCheckable(True)
        toggle.setChecked(True)
        toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        toggle.setArrowType(Qt.ArrowType.DownArrow)
        toggle.setProperty('panelHeader',True)
        set_font_role(toggle,'header')
        toggle.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
        themed_style(toggle,'QToolButton {background:@header@;color:@text@;border:none;'
            'border-bottom:1px solid @border@;padding:5px 10px;text-align:left;font-weight:600;}')
        def expand(checked):
            body.setVisible(checked)
            toggle.setArrowType(Qt.ArrowType.DownArrow if checked else Qt.ArrowType.RightArrow)
        toggle.toggled.connect(expand)
        layout.addWidget(toggle)
        content=QWidget()
        content_layout=QVBoxLayout(content)
        configure_result_body(content,content_layout)
        content_layout.addWidget(body)
        # Collapse the whole inset surface rather than leaving empty margins.
        body=content
        layout.addWidget(body)
        section.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Maximum)
        self._flow.insertWidget(self._flow.count()-1,section)
        index=len(self.sections)
        self.sections.append((toggle,body))
        shortcut=ReportSectionShortcut(title,title+'\n'+tr('report.workspace.nav.hint'))
        shortcut.clicked.connect(lambda _checked=False:self.scroll_to_section(index))
        shortcut.double_clicked.connect(lambda:self.focus_section(index))
        self._navigation_layout.insertWidget(index,shortcut)
        self.navigation.show()

    def focus_section(self,index):
        for number,(toggle,_body) in enumerate(self.sections):
            toggle.setChecked(number==index)
        self.scroll_to_section(index)

    def scroll_to_section(self,index):
        toggle,_body=self.sections[index]
        toggle.setChecked(True)
        def move_to_heading():
            page=self.scroll_area.widget()
            page.layout().activate()
            self.scroll_area.verticalScrollBar().setValue(toggle.mapTo(page,QPoint(0,0)).y())
        QTimer.singleShot(0,move_to_heading)

    def reveal_index(self,item):
        def move_to_item():
            page=self.scroll_area.widget()
            page.layout().activate()
            self.index_table.scrollToItem(item)
            center=self.index_table.viewport().mapTo(page,self.index_table.visualItemRect(item).center())
            self.scroll_area.ensureVisible(0,center.y(),0,60)
        QTimer.singleShot(0,move_to_item)

    def _open_column_sql(self,row,column):
        if column!=USAGE_SQLS_COLUMN or self._data is None:
            return
        row=self.usage_table.header_sort.source_row(row)
        name=self._data['columns'][row]['column']
        queries=[item for item in self._data['statements'] if name in item.get('columns',())]
        if not queries:
            return
        from .stat_usage_sql import ColumnSqlDialog
        dialog=ColumnSqlDialog(self._data['target'],name,queries,self._table,self)
        dialog.exec()
        dialog.deleteLater()

    def _open_path_sql(self,title,columns,queries):
        if not queries:
            return
        from .stat_usage_sql import ColumnSqlDialog
        dialog=ColumnSqlDialog(self._data['target'],columns,queries,self._table,self,title=title)
        dialog.exec()
        dialog.deleteLater()

    def _open_sql_path(self,path):
        self._open_path_sql('Access Path (SQL)',path['columns'],
            [item for item in self._data['statements'] if item['queryid'] in path['queryids']])

    def _open_plan_path(self,group):
        from ..services.access_path_usage import access_path_queries
        self._open_path_sql('CUD' if group['query_class']=='cud' else 'Access Path (PLAN)',group['columns'],
            access_path_queries(self._data['statements'],group['key']))

    def _mark_sql_links(self,table,counts,sql_column=1):
        for row,count in enumerate(counts):
            if count:
                cell=table.item(row,sql_column)
                font=QFont()
                font.setUnderline(True)
                font.setBold(True)
                cell.setFont(font)
                cell.setToolTip(tr('stat_usage.open_sqls'))
        table.setMouseTracking(True)
        table.cellEntered.connect(lambda row,column:table.viewport().setCursor(
            Qt.CursorShape.PointingHandCursor if column==sql_column and counts[table.header_sort.source_row(row)] else Qt.CursorShape.ArrowCursor))

    def _update_summary(self,data):
        if not data['analyzed']:
            self.status.setText(data['collected'].strftime('%Y-%m-%d %H:%M:%S')+' · '+tr('stat_usage.basic_loaded'))
            return
        summary=tr('stat_usage.summary',p0=len(data['statements']),p1=data['candidates'],
                   p2=data['skipped'],p3=data['unresolved'])
        self.status.setText(data['collected'].strftime('%Y-%m-%d %H:%M:%S')+' · '+summary+
            (f" · Generic Plan: {data['plan_count']} / {len(data['statements'])} ("+
             tr('stat_usage.plan_failed',p0=data.get('plan_failed',0))+')' if data.get('plan_count') is not None else ''))

    def _render(self,data):
        self._data=data
        self.legend.show()
        target,stats=data['target'],data['table']
        partitioned=target['relkind']=='p'
        self.partition_badge.setVisible(partitioned)
        if partitioned:
            self.partition_badge.setText(tr('stat_usage.partitioned',p0=target['partition_count']))
            self.partition_badge.setToolTip(tr('stat_usage.partition_scope'))
        self.setWindowTitle(tr('stat_usage.title')+' · '+target['nspname']+'.'+target['relname'])
        self._update_summary(data)
        self.notice.setVisible(bool(data['warnings']))
        if data['warnings']:
            self.notice.setText('\n'.join(data['warnings']))
            self.notice.show()
        overview=QWidget()
        grid=QGridLayout(overview)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        groups=(('Size',('heap_bytes','index_bytes','total_bytes','estimated_rows','estimated_pages')),
            ('Tuples',('n_live_tup','n_dead_tup','n_tup_ins','n_tup_upd','n_tup_del','n_tup_hot_upd','n_mod_since_analyze')),
            ('Scans',('seq_scan','seq_tup_read','idx_scan','idx_tup_fetch')),
            ('Vacuum / Analyze',('last_vacuum','last_autovacuum','last_analyze','last_autoanalyze',
                               'vacuum_count','autovacuum_count','analyze_count','autoanalyze_count')),
            ('Cache / I/O',('heap_blks_hit','heap_blks_read','idx_blks_hit','idx_blks_read','toast_blks_hit','toast_blks_read')))
        for number,(title,keys) in enumerate(groups):
            box=QGroupBox(title)
            form=QFormLayout(box)
            form.setContentsMargins(8,8,8,8)
            form.setHorizontalSpacing(12)
            form.setVerticalSpacing(4)
            form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            for key in keys:
                raw=stats.get(key)
                if key=='estimated_rows':
                    raw=int(raw) if raw is not None and raw>=0 else None
                value=QLabel(_size(raw) if key.endswith('_bytes') else _format(raw))
                value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                set_font_role(value,'code')
                value.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
                themed_style(value,'color:@text@;')
                captions={'heap_bytes':'Table size','index_bytes':'Indexes size','total_bytes':'Total size (incl. TOAST)',
                    'estimated_rows':'Rows (estimate)','estimated_pages':'Pages (estimate)',
                    'n_live_tup':'Live tuples (estimate)','n_dead_tup':'Dead tuples (estimate)',
                    'seq_scan':'Sequential scans','seq_tup_read':'Sequential tuples read',
                    'idx_scan':'Index scans','idx_tup_fetch':'Index tuples fetched'}
                label=QLabel(captions.get(key,key.replace('_',' ')))
                set_font_role(label,'ui')
                label.setToolTip(key)
                themed_style(label,'color:@secondary@;')
                form.addRow(label,value)
            if title=='Cache / I/O':
                hit,read=stats.get('heap_blks_hit'),stats.get('heap_blks_read')
                ratio=QLabel(f'{100*hit/(hit+read):.2f}%' if hit is not None and read is not None and hit+read else 'N/A')
                set_font_role(ratio,'code')
                ratio.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
                form.addRow('Heap hit ratio',ratio)
            grid.addWidget(box,0,number,Qt.AlignmentFlag.AlignTop)
            grid.setColumnStretch(number,1)
        notes=QLabel(tr('stat_usage.notes')+
            ('\n'+tr('stat_usage.partition_scope') if partitioned else '')+
            '\nStats reset: '+_format(stats.get('stats_reset')))
        notes.setWordWrap(True)
        notes.setTextFormat(Qt.TextFormat.PlainText)
        notes.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        set_font_role(notes,'secondary')
        themed_style(notes,'color:@secondary@;')
        grid.addWidget(notes,1,0,1,len(groups))
        grid.setRowStretch(2,1)
        table_scroll=FitScrollArea(overview)
        table_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._section('Table',table_scroll)
        indexes=data['indexes']
        from .stat_usage_indexes import index_statistics_tree
        self.index_table=fit_height(index_statistics_tree(indexes,_format,_size))
        self._section('Indexes',self.index_table)
        usage_page=QWidget()
        self._usage_layout=QVBoxLayout(usage_page)
        self._usage_layout.setContentsMargins(0,0,0,0)
        self.usage_hint=self._hint_label()
        self._usage_layout.addWidget(self.usage_hint)
        self._render_columns(data)
        self._section('Column Usage',usage_page)
        self.access_pages={}
        for key,title,hint in (('sql','Access Path (SQL)','sql_hint'),('plan','Access Path (PLAN)','plan_hint'),('cud','CUD','cud_hint')):
            self.access_pages[key]=AccessPathPage()
            self._section(title,self.access_pages[key])
            self.sections[-1][0].setToolTip(tr('stat_usage.access.'+hint))

    def _hint_label(self):
        label=QLabel(tr('stat_usage.analyze_sql_idle'))
        label.setWordWrap(True)
        set_font_role(label,'secondary')
        themed_style(label,'color:@secondary@;')
        return label

    def _render_columns(self,data):
        old=getattr(self,'usage_table',None)
        if old is not None:
            self._usage_layout.removeWidget(old)
            old.hide()
            old.deleteLater()
        analyzed=data['analyzed']
        self.usage_hint.setVisible(not analyzed)
        def usage_values(item):
            # Blank, not zero, until the recorded SQL has been analyzed.
            if not analyzed:
                return ['']*(3+len(CATEGORIES))
            return [item.get('SQLs',0),item['calls'],item['index_fit']['seek'],
                *[item.get(key,0) for key in CATEGORIES]]
        statistic_keys=('n_distinct','correlation','most_common_values','most_common_freqs')
        rows=[[item['attnum'],item['column'],item.get('metadata',{}).get('data_type'),
            ' '.join((item.get('metadata',{}).get('comment') or '—').split()),*usage_values(item),
            *[item.get('metadata',{}).get(key) for key in statistic_keys]] for item in data['columns']]
        self.usage_table=self._table(['ID','Column','Type','Comment','SQLs','Calls','Seek (Est.)',*map(_usage_short,CATEGORIES),
            'n_distinct','Correlation','Most Common Values','Most Common Freqs'],
            rows)
        self.usage_table.horizontalHeaderItem(USAGE_SEEK_COLUMN).setToolTip(tr('stat_usage.index_fit_hint'))
        for row,item in enumerate(data['columns']):
            if analyzed:
                self.usage_table.item(row,USAGE_SEEK_COLUMN).setToolTip(tr('stat_usage.index_fit_hint')+'\n\n'+item['index_fit']['details'])
        for column,category in enumerate(CATEGORIES,USAGE_SEEK_COLUMN+1):
            self.usage_table.horizontalHeaderItem(column).setToolTip(category)
            self.usage_table.resizeColumnToContents(column)
            self.usage_table.setColumnWidth(column,max(48,self.usage_table.columnWidth(column)+8))
        self.usage_table.setToolTip(tr('stat_usage.scope')+ ('\n'+tr('stat_usage.limited') if data['limited'] else ''))
        self.usage_table.setColumnWidth(0,48)
        self.usage_table.setColumnWidth(USAGE_COMMENT_COLUMN,min(260,self.usage_table.columnWidth(USAGE_COMMENT_COLUMN)))
        for offset,width in ((2,320),(1,260)):
            column=self.usage_table.columnCount()-offset
            self.usage_table.setColumnWidth(column,min(width,self.usage_table.columnWidth(column)))
        self.usage_table.header_sort=TableHeaderSort(self.usage_table,rows)
        self._mark_sql_links(self.usage_table,[item.get('SQLs',0) for item in data['columns']],sql_column=USAGE_SQLS_COLUMN)
        self.usage_table.cellClicked.connect(self._open_column_sql)
        self._usage_layout.addWidget(fit_height(self.usage_table))

    def _render_access_paths(self,data):
        def show(key,items,built,opener,note='',tooltip=''):
            table,sql_column=built
            self._mark_sql_links(table,[item['sqls'] for item in items],sql_column=sql_column)
            table.cellClicked.connect(lambda row,column:opener(items[table.header_sort.source_row(row)]) if column==sql_column else None)
            self.access_pages[key].show_table(table,note,tooltip)
        paths=data['sql_paths']
        notes=[tr('stat_usage.access.'+key,p0=data[name]) for key,name in
            (('sql_failed','sql_failed'),('untraced','sql_untraced')) if data[name]]
        show('sql',paths,sql_path_table(self._table,data),self._open_sql_path,'\n'.join(notes))
        missing=data['plan_failed'] or data['plan_skipped']
        note=tr('stat_usage.access.plan_counts',p0=data['plan_count'],p1=data['plan_failed'],p2=data['plan_skipped']) if missing else ''
        for key,query_class in (('plan','select'),('cud','cud')):
            groups=[group for group in data['compounds'] if group['query_class']==query_class]
            show(key,groups,plan_path_table(self._table,data,groups,writes=key=='cud'),self._open_plan_path,
                note,'\n'.join(data['plan_errors']))


class StatUsageDialog(QDialog):
    """Compatibility host for the standalone performance view."""
    shutdown_ready=pyqtSignal()

    def __init__(self,profile,identifier,parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr('stat_usage.title')+' · '+identifier)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint,True)
        self.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint,True)
        self.setSizeGripEnabled(True)
        self.resize(1140,740)
        self._pending_result=None
        layout=QVBoxLayout(self)
        self.panel=StatUsagePanel(profile,identifier,self)
        self.panel.shutdown_ready.connect(self._finish_shutdown)
        layout.addWidget(self.panel,1)
        footer=DialogFooter()
        self.close_button=footer.add_button(action('action.close'),self.reject)
        layout.addWidget(footer)

    def __getattr__(self,name):
        panel=self.__dict__.get('panel')
        if panel is not None:
            return getattr(panel,name)
        raise AttributeError(name)

    def done(self,result):
        self._pending_result=result
        if self.panel.shutdown():
            super().done(result)

    def _finish_shutdown(self):
        super().done(self._pending_result if self._pending_result is not None else 0)
        self.shutdown_ready.emit()

    def shutdown(self):
        ready=self.panel.worker is None
        self.reject()
        return ready
