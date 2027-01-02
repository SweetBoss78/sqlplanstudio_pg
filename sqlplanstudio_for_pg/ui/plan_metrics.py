"""Shared icon metrics for plan results and immutable history snapshots."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout,QLabel,QWidget
from common.ui_theme import theme_color,on_theme_changed,themed_style
from common.ui_icons import TABLER_DIR,svg_icon
from .icons import ICON_DIR
from .i18n import tr


def gap_notes(node):
    """What to know when reading this step's own time, or an empty list."""
    notes=[]
    if node.op_name.startswith(('CTE Scan','Parallel CTE Scan')):
        notes.append(tr('plan.gap.cte_scan'))
    if node.parallel_loops:
        notes.append(tr('plan.gap.parallel'))
    return notes


def raw_metric_tooltips(node):
    """Use the same exclusive metrics as the Raw bars and Grid Op columns."""
    def number(value,precision=None):
        return '—' if value is None else f'{value:,.{precision}f}' if precision is not None else f'{value:,}'
    milliseconds=node.exclusive_end_ms
    time=('Op.Time: '+number(milliseconds,3)+' ms'+
          (' ('+number(milliseconds/1000,6)+' sec)' if milliseconds is not None else '')+
          '\nTime %: '+(number(node.exclusive_share*100,1)+'%' if node.exclusive_share is not None else '—'))
    if milliseconds is None:
        time = 'Op.Time: ' + tr('explain.settings.not_measured')
    else:
        time = '\n'.join([time,*gap_notes(node)])
    buffers=('Op.Buffers: '+number(node.exclusive_buffers)+
             '\nHit: '+number(node.exclusive_buffers_hit)+' · Read: '+number(node.exclusive_buffers_read)+
             '\nBuffers %: '+(number(node.exclusive_buffers_share*100,1)+'%' if node.exclusive_buffers_share is not None else '—'))
    return time,buffers


class PlanMetricsSummary(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        row=QHBoxLayout(self)
        row.setContentsMargins(0,0,0,0)
        row.setSpacing(5)
        self.time_icon,self.io_icon=QLabel(),QLabel()
        self.time_value,self.io_value=QLabel(),QLabel()
        dot=QLabel('·')
        themed_style(dot,'color:@secondary@;')
        for label in (self.time_icon,self.io_icon):
            label.setFixedSize(16,16)
        for label in (self.time_value,self.io_value):
            label.setTextFormat(Qt.TextFormat.PlainText)
        self.time_icon.setToolTip('Time(Sec)')
        self.io_icon.setToolTip('I/O (Buffers)')
        for widget in (self.time_icon,self.time_value,dot,self.io_icon,self.io_value):
            row.addWidget(widget)
        on_theme_changed(self,self._refresh_icons)
        self._refresh_icons()
        self.clear()

    def _refresh_icons(self):
        for label,path,role in ((self.time_icon,TABLER_DIR/'clock.svg','before_fg'),
                                (self.io_icon,ICON_DIR/'arrows-up-down.svg','after_fg')):
            label.setPixmap(svg_icon(path,{'#52647b':theme_color(role),'currentColor':theme_color(role)}).pixmap(16,16))

    def clear(self):
        self.time_value.clear()
        self.io_value.clear()
        self.hide()

    def set_metrics(self,seconds,total,hit,read):
        self.time_value.setText(seconds+'s' if seconds!='—' else seconds)
        self.io_value.setText(f'{total} (hit: {hit}, read: {read})')
        detail=tr('ui.plan_result.time_sec_buffers_hit_read_82b731e5',p0=seconds,p1=total,p2=hit,p3=read)
        self.setToolTip(detail)
        self.setAccessibleName(detail)
        self.time_value.setToolTip('Time(Sec): '+seconds)
        self.io_value.setToolTip('I/O (Buffers): '+self.io_value.text())
        self.show()


