"""Schema-scoped object browser with typed numeric sorting."""
from PyQt6.QtCore import QThread,QTimer,Qt,pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (QAbstractItemView,QComboBox,QDialog,QHBoxLayout,QHeaderView,
    QLabel,QProgressBar,QPushButton,QTableWidget,QTableWidgetItem,QTabWidget,QVBoxLayout)

from common.db_objects import DBObject
from common.ui_fonts import set_font_role
from common.ui_icons import set_button_icon
from common.ui_panels import panel_header
from common.ui_theme import themed_style
from ..services.object_list import fetch_object_list
from .icons import DialogFooter
from .i18n import tr,action


class _NumericItem(QTableWidgetItem):
    def __init__(self,text,value):
        super().__init__(text)
        self.value=value
        self.setTextAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)

    def __lt__(self,other):
        if isinstance(other,_NumericItem):
            if self.value is None:
                return other.value is not None
            return other.value is not None and self.value<other.value
        return super().__lt__(other)


class _ObjectListWorker(QThread):
    def __init__(self,profile,kind,schema,parent):
        super().__init__(parent)
        self.profile,self.kind,self.schema=profile,kind,schema
        self.result=None
        self.error=False

    def run(self):
        try:
            self.result=fetch_object_list(self.profile,self.kind,self.schema,self.isInterruptionRequested)
        except InterruptedError:
            pass
        except Exception:
            self.error=True


class ObjectListDialog(QDialog):
    shutdown_ready=pyqtSignal()

    def __init__(self,profile,parent=None):
        super().__init__(parent)
        self._profile=profile
        self.worker=None
        self._pending_result=None
        self._cache={}
        self._catalog_loaded=False
        self.selected_table=None
        self.setWindowTitle(tr('object_list.title'))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint,True)
        self.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint,True)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setSizeGripEnabled(True)
        self.resize(1250,760)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(12,12,12,12)
        layout.setSpacing(10)
        header=panel_header()
        row=QHBoxLayout(header)
        row.setContentsMargins(10,0,10,0)
        title=QLabel(profile.name+' / '+profile.database)
        title.setTextFormat(Qt.TextFormat.PlainText)
        set_font_role(title,'header')
        row.addWidget(title)
        row.addStretch()
        row.addWidget(QLabel(tr('object_list.schema')))
        self.schema=QComboBox()
        self.schema.setMinimumWidth(180)
        row.addWidget(self.schema)
        self.refresh=QPushButton()
        set_button_icon(self.refresh,'refresh',icon_only=True,tooltip=tr('object_list.refresh'))
        self.refresh.setAutoDefault(False)
        row.addWidget(self.refresh)
        layout.addWidget(header)
        self.status=QLabel(tr('object_list.loading'))
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        set_font_role(self.status,'secondary')
        themed_style(self.status,'QLabel {color:@secondary@;}')
        layout.addWidget(self.status)
        self.progress=QProgressBar()
        self.progress.setRange(0,0)
        self.progress.setFixedHeight(5)
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)
        self.tabs=QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tables=[]
        for kind,label in (('tables','Table'),('functions','Function')):
            table=QTableWidget()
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
            self.tables.append(table)
            self.tabs.addTab(table,label)
        self.tables[0].cellClicked.connect(self._open_table)
        self.tables[0].setMouseTracking(True)
        self.tables[0].cellEntered.connect(lambda _row,column:self.tables[0].viewport().setCursor(
            Qt.CursorShape.PointingHandCursor if column==0 else Qt.CursorShape.ArrowCursor))
        self.tabs.setTabToolTip(1,tr('object_list.routines_hint'))
        layout.addWidget(self.tabs,1)
        footer=DialogFooter()
        self.close_button=footer.add_button(action('action.close'),self.reject)
        layout.addWidget(footer)
        self.schema.currentIndexChanged.connect(self._load_current)
        self.tabs.currentChanged.connect(self._load_current)
        self.refresh.clicked.connect(lambda:self._load_current(force=True))
        QTimer.singleShot(0,lambda:self._start('schemas',None))

    def _start(self,kind,schema):
        if self.worker is not None or self._pending_result is not None:
            return
        self.schema.setEnabled(False)
        self.tabs.setEnabled(False)
        self.refresh.setEnabled(False)
        self.progress.show()
        self.status.setText(tr('object_list.loading'))
        if kind in ('tables','functions'):
            self.tables[0 if kind=='tables' else 1].setRowCount(0)
        self.worker=_ObjectListWorker(self._profile,kind,schema,self)
        self.worker.finished.connect(self._loaded)
        self.worker.start()

    def _load_current(self,*_,force=False):
        if self.worker is not None or self._pending_result is not None:
            return
        if not self._catalog_loaded:
            self._start('schemas',None)
            return
        schema=self.schema.currentText()
        if not schema:
            self.status.setText(tr('object_list.empty'))
            return
        kind=('tables','functions')[self.tabs.currentIndex()]
        if not force and (schema,kind) in self._cache:
            self._render(kind,self._cache[(schema,kind)])
        else:
            self._start(kind,schema)

    def _loaded(self):
        worker=self.worker
        worker.wait()
        self.worker=None
        self.progress.hide()
        worker.deleteLater()
        if self._pending_result is not None:
            super().done(self._pending_result)
            self.shutdown_ready.emit()
            return
        self.schema.setEnabled(True)
        self.tabs.setEnabled(True)
        self.refresh.setEnabled(True)
        if worker.error:
            self.status.setText(tr('object_list.failed'))
        elif worker.kind=='schemas':
            result=worker.result
            self._catalog_loaded=True
            self.schema.blockSignals(True)
            self.schema.addItems(result['schemas'])
            index=self.schema.findText(result['selected'] or '')
            self.schema.setCurrentIndex(max(0,index))
            self.schema.blockSignals(False)
            self._load_current()
        elif worker.result is not None:
            self._cache[(worker.schema,worker.kind)]=worker.result
            self._render(worker.kind,worker.result)

    def _render(self,kind,records):
        table=self.tables[0 if kind=='tables' else 1]
        sort_column,sort_order=(table.horizontalHeader().sortIndicatorSection(),table.horizontalHeader().sortIndicatorOrder()
            ) if table.property('objectListSchema')==self.schema.currentText() else (0,Qt.SortOrder.AscendingOrder)
        if kind=='tables':
            fields=('relname','relkind','size_bytes','live_tuples','dead_tuples','live_pct','dead_pct',
                    'scans','seq_scans','index_scans','comment')
            headers=['Table','Type','Size (MB)','Live Tuples','Dead Tuples','Live (%)','Dead (%)',
                     'Scans','Seq Scans','Index Scans','Comment']
            numeric=set(fields[2:-1])
            kinds={'r':'Table','p':'Partitioned Table','m':'Materialized View','f':'Foreign Table'}
        else:
            fields=('name','prokind','arguments','returns','language','comment')
            headers=['Function / Procedure','Type','Arguments','Returns','Language','Comment']
            numeric=set()
            kinds={'f':'Function','p':'Procedure','w':'Window Function'}
        table.setSortingEnabled(False)
        table.clear()
        table.setColumnCount(len(fields))
        table.setHorizontalHeaderLabels(headers)
        table.setRowCount(len(records))
        for row,record in enumerate(records):
            for column,key in enumerate(fields):
                value=record.get(key)
                if key in ('relkind','prokind'):
                    value=kinds.get(value,value)
                text=('—' if value is None else f'{value/1048576:,.2f}' if key=='size_bytes'
                      else f'{value:,.2f}' if key in ('live_pct','dead_pct')
                      else f'{value:,}' if key in numeric else str(value))
                item=_NumericItem(text,value) if key in numeric else QTableWidgetItem(text)
                item.setToolTip(text)
                if kind=='tables' and column==0:
                    item.setData(Qt.ItemDataRole.UserRole,DBObject(record['oid'],record['nspname'],record['relname'],record['relkind']))
                    font=QFont()
                    font.setUnderline(True)
                    item.setFont(font)
                    item.setToolTip(tr('object_list.open_hint'))
                table.setItem(row,column,item)
        table.resizeColumnsToContents()
        for column in range(len(fields)):
            table.setColumnWidth(column,min(420,max(80,table.columnWidth(column)+12)))
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.setSortingEnabled(True)
        table.sortItems(max(0,sort_column),sort_order)
        table.setProperty('objectListSchema',self.schema.currentText())
        self.status.setText(tr('object_list.summary',p0=len(records))+' · '+tr('object_list.stats_hint')
                            if kind=='tables' else tr('object_list.summary',p0=len(records)))
        if kind=='tables':
            table.horizontalHeaderItem(2).setToolTip(tr('object_list.size_hint'))
            table.horizontalHeaderItem(7).setToolTip('Seq Scans + Index Scans')

    def _open_table(self,row,column):
        if column!=0 or self.worker is not None:
            return
        self.selected_table=self.tables[0].item(row,0).data(Qt.ItemDataRole.UserRole)
        self.accept()

    def done(self,result):
        self._pending_result=result
        if self.worker is not None:
            self.worker.requestInterruption()
            self.close_button.setEnabled(False)
            self.status.setText(tr('stat_usage.stopping'))
            return
        super().done(result)

    def shutdown(self):
        ready=self.worker is None
        self.reject()
        return ready
