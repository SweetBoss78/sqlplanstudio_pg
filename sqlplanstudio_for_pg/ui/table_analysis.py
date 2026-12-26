"""Unified metadata/performance workspace bound to one resolved DB object."""
from PyQt6.QtCore import Qt,QTimer,pyqtSignal
from PyQt6.QtWidgets import QDialog,QHBoxLayout,QLabel,QTabWidget,QVBoxLayout,QWidget

from common.ui_fonts import set_font_role
from common.ui_panels import panel_header,pill_label
from common.ui_theme import themed_style
from .i18n import tr,action
from .icons import DialogFooter
from .object_info import ObjectInfoPanel
from .stat_usage import StatUsagePanel


class TableAnalysisDialog(QDialog):
    reference_info_requested=pyqtSignal(str)
    shutdown_ready=pyqtSignal()

    def __init__(self,profile,info,parent=None,*,initial_tab='basic',snapshot=None):
        super().__init__(parent)
        self._profile,self._info=profile,info
        self._selected_object=info.selected
        self._snapshot=snapshot or {}
        self._performance=None
        self._pending_result=None
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose,True)
        self.setWindowTitle(tr('stat_usage.title')+' · '+info.table_name)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint,True)
        self.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint,True)
        self.setSizeGripEnabled(True)
        self.resize(1200,800)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(12,12,12,12)
        layout.setSpacing(10)
        header=panel_header()
        row=QHBoxLayout(header)
        row.setContentsMargins(10,0,10,0)
        row.setSpacing(10)
        title=QLabel(info.table_name+' · '+profile.name+' / '+profile.database)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setWordWrap(False)
        title.setToolTip(title.text()+'\n'+info.selected.display_name)
        set_font_role(title,'header')
        row.addWidget(title)
        self.partition_badge=pill_label('')
        set_font_role(self.partition_badge,'secondary')
        row.addWidget(self.partition_badge,0,Qt.AlignmentFlag.AlignVCenter)
        row.addStretch()
        self._update_partition_badge(self._snapshot)
        layout.addWidget(header)
        self.tabs=QTabWidget()
        self.tabs.setDocumentMode(True)
        self.basic=ObjectInfoPanel(info,self)
        self.basic.reference_info_requested.connect(self.reference_info_requested.emit)
        if self._snapshot.get('statistics_unavailable'):
            self.basic.progress_label.setText(tr('table_analysis.stats_unavailable'))
        self.tabs.addTab(self.basic,tr('table_analysis.basic'))
        self.performance_page=QWidget()
        self.performance_layout=QVBoxLayout(self.performance_page)
        self.performance_layout.setContentsMargins(0,0,0,0)
        self.tabs.addTab(self.performance_page,tr('table_analysis.performance'))
        self.tabs.currentChanged.connect(self._tab_changed)
        layout.addWidget(self.tabs,1)
        footer=DialogFooter()
        self.close_button=footer.add_button(action('action.close'),self.reject)
        layout.addWidget(footer)
        if info.selected.kind in ('i','I'):
            QTimer.singleShot(0,lambda:self.basic._highlight_word(info.selected.name))
        self.tabs.setCurrentIndex(1 if initial_tab=='performance' else 0)

    def _update_partition_badge(self,data):
        target=data.get('target',{})
        partitioned=target.get('relkind')=='p'
        self.partition_badge.setVisible(partitioned)
        if partitioned:
            count=target.get('partition_count')
            self.partition_badge.setText(tr('stat_usage.partitioned',p0=count) if count is not None
                else tr('table_analysis.partitioned'))
            self.partition_badge.setToolTip(tr('stat_usage.partition_scope'))

    def _tab_changed(self,index):
        if index!=1 or self._performance is not None or self.performance_layout.count():
            return
        target=self._snapshot.get('target',{})
        if target.get('relkind') not in ('r','p','m','f'):
            label=QLabel(tr('table_analysis.no_performance'))
            label.setWordWrap(True)
            themed_style(label,'QLabel {background:@header@;color:@secondary@;padding:12px;}')
            self.performance_layout.addWidget(label)
            self.performance_layout.addStretch()
            return
        self._performance=StatUsagePanel(self._profile,self._info.table_name,self,
            show_heading=False,base_snapshot=self._snapshot)
        self._performance.loaded.connect(self._performance_loaded)
        self._performance.shutdown_ready.connect(self._finish_shutdown)
        self.performance_layout.addWidget(self._performance)

    def _performance_loaded(self,data):
        self._update_partition_badge(data)
        self._select_index()

    def focus_object(self,selected):
        self._selected_object=selected
        if selected.kind in ('i','I'):
            self.basic._highlight_word(selected.name)
            self._select_index()

    def _select_index(self):
        if (self._selected_object.kind in ('i','I') and self._performance is not None
                and hasattr(self._performance,'index_table')):
            tree=self._performance.index_table
            for row in range(tree.topLevelItemCount()):
                item=tree.topLevelItem(row)
                if item.text(0)==self._selected_object.name:
                    tree.setCurrentItem(item)
                    item.setExpanded(True)
                    self._performance.reveal_index(item)
                    break

    def done(self,result):
        self._pending_result=result
        if self._performance is not None and not self._performance.shutdown():
            self.close_button.setEnabled(False)
            return
        super().done(result)

    def _finish_shutdown(self):
        super().done(self._pending_result if self._pending_result is not None else 0)
        self.shutdown_ready.emit()

    def shutdown(self):
        ready=self._performance is None or self._performance.worker is None
        self.reject()
        return ready
