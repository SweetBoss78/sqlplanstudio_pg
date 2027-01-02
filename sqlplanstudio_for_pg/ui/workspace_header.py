"""Shared navigation/settings header with a centered flat metric panel."""
from PySide6.QtCore import QEvent,QSize,Qt,QTimer
from decimal import Decimal,InvalidOperation
from PySide6.QtWidgets import QFrame,QGridLayout,QHBoxLayout,QLabel

from common.ui_fonts import set_font_role
from common.ui_icons import TABLER_DIR,svg_icon
from common.ui_theme import on_theme_changed,theme_color,themed_style
from .icons import ICON_DIR
from .i18n import tr


def _number(value):
    try:
        number=Decimal(value.replace(',', ''))
        return number if number.is_finite() and number>=0 else None
    except (InvalidOperation,ValueError):
        return None


class _MetricComparison(QFrame):
    """One flat before/after metric, with only the final value emphasized."""
    def __init__(self,unit,icon_path,parent=None,*,icon_role='secondary'):
        super().__init__(parent)
        self._icon_path=icon_path
        self._icon_role=icon_role
        self._change_role='secondary'
        row=QHBoxLayout(self)
        row.setContentsMargins(6,3,6,3)
        row.setSpacing(8)
        self.metric_icon=QLabel()
        self.metric_icon.setFixedSize(18,18)
        self.before_value=QLabel('—')
        self.arrow=QLabel('→')
        self.after_value=QLabel('—')
        self.unit=QLabel(unit)
        self.change=QLabel('—')
        for label in (self.before_value,self.arrow,self.after_value,self.unit,self.change):
            label.setObjectName('snapshotMetricLabel')
            label.setTextFormat(Qt.TextFormat.PlainText)
            set_font_role(label,'ui')
        for label in (self.after_value,self.change):
            font=label.font()
            font.setBold(True)
            label.setFont(font)
        for widget in (self.metric_icon,self.before_value,self.arrow,self.after_value,self.unit,self.change):
            row.addWidget(widget)
        on_theme_changed(self,self._refresh_theme)
        self._refresh_theme()

    def _refresh_theme(self):
        icon_color=theme_color(self._icon_role)
        self.metric_icon.setPixmap(svg_icon(self._icon_path,{'#52647b':icon_color,'currentColor':icon_color}).pixmap(QSize(18,18)))
        for label,role in ((self.before_value,'before_fg'),(self.after_value,'after_fg'),
                           (self.arrow,'secondary'),(self.unit,'secondary')):
            label.setStyleSheet('QLabel#snapshotMetricLabel {color:'+theme_color(role)+';background:transparent;border:none;}')
        self.change.setStyleSheet('QLabel#snapshotMetricLabel {color:'+theme_color(self._change_role)+';background:transparent;border:none;}')

    def set_values(self,before,after,detail):
        old,new=_number(before),_number(after)
        self.before_value.setText(before if old is not None else '—')
        self.after_value.setText(after if new is not None else '—')
        change=None
        if old is not None and new is not None:
            if old>0:
                change=(new-old)/old*100
            elif new==0:
                change=Decimal(0)
        if change is None:
            self.change.setText('—')
            self._change_role='secondary'
        else:
            rounded=round(change,2)
            if rounded<=-100 and new>0:
                # Never show a full reduction while time or buffers remain.
                rounded=Decimal('-99.99')
            self.change.setText(f'{rounded:+.2f}%' if rounded else '0%')
            self._change_role='after_fg' if change<0 else 'danger' if change>0 else 'secondary'
        self.setAccessibleName(detail)
        self.setToolTip(detail)
        for child in self.findChildren(QLabel):
            child.setToolTip(detail)
        self._refresh_theme()


class SnapshotSummaryBar(QFrame):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setObjectName('snapshotScoreboard')
        themed_style(self,'QFrame#snapshotScoreboard {background:qlineargradient(x1:0,y1:0,x2:1,y2:0,'
            'stop:0 @before_bg@,stop:0.5 @panel@,stop:1 @after_bg@);border:1px solid @border@;border-radius:8px;}')
        row=QHBoxLayout(self)
        row.setContentsMargins(0,3,0,3)
        row.setSpacing(8)
        caps=[]
        for role in ('before_fg','after_fg'):
            cap=QFrame()
            cap.setFixedSize(3,24)
            themed_style(cap,f'background:@{role}@;border:none;border-radius:1px;')
            caps.append(cap)
        self.time_metric=_MetricComparison('Time(Sec)',TABLER_DIR/'clock.svg',self,icon_role='before_fg')
        self.io_metric=_MetricComparison('Buffers',ICON_DIR/'arrows-up-down.svg',self,icon_role='after_fg')
        divider=QFrame()
        divider.setFixedSize(1,24)
        themed_style(divider,'background:@border@;border:none;')
        for widget in (caps[0],self.time_metric,divider,self.io_metric,caps[1]):
            row.addWidget(widget)
        self.set_summaries({})

    def set_summaries(self,values):
        before_time,before_io=values.get(True,('?', '?'))
        after_time,after_io=values.get(False,('?', '?'))
        before_label,after_label=tr('label.before'),tr('label.after')
        self.time_metric.set_values(before_time.removesuffix(' Sec').strip(),after_time.removesuffix(' Sec').strip(),
            before_label+' → '+after_label+'\nTime(Sec): '+before_time+' → '+after_time)
        self.io_metric.set_values(before_io.split(' (',1)[0].strip(),after_io.split(' (',1)[0].strip(),
            before_label+' → '+after_label+'\nBuffers: '+before_io+' → '+after_io)


class WorkspaceHeader(QFrame):
    def __init__(self,navigation,settings,summary,parent=None):
        super().__init__(parent)
        self.setObjectName('workspaceTopBar')
        self.navigation,self.settings,self.summary=navigation,settings,summary
        self._wrapped=False
        self._wing_width=-1
        self._layout=QGridLayout(self)
        self._layout.setContentsMargins(10,6,10,6)
        self._layout.setHorizontalSpacing(8)
        self._layout.setVerticalSpacing(6)
        self._layout.setColumnStretch(1,1)
        self._layout.addWidget(navigation,0,0,Qt.AlignmentFlag.AlignLeft)
        self._layout.addWidget(summary,0,1,Qt.AlignmentFlag.AlignCenter)
        self._layout.addWidget(settings,0,2,Qt.AlignmentFlag.AlignRight)
        self._reflow_timer=QTimer(self)
        self._reflow_timer.setSingleShot(True)
        self._reflow_timer.timeout.connect(self._reflow)
        for child in (navigation,settings,summary):
            child.installEventFilter(self)
        self._reflow_timer.start(0)

    def event(self,event):
        if event.type() in (QEvent.Type.LayoutRequest,QEvent.Type.FontChange) and hasattr(self,'_reflow_timer'):
            self._reflow_timer.start(0)
        return super().event(event)

    def eventFilter(self,watched,event):
        if event.type() in (QEvent.Type.LayoutRequest,QEvent.Type.FontChange):
            self._reflow_timer.start(0)
        return super().eventFilter(watched,event)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'_reflow_timer'):
            self._reflow_timer.start(0)

    def minimumSizeHint(self):
        size=super().minimumSizeHint()
        if hasattr(self,'navigation'):
            margins=self._layout.contentsMargins()
            # Do not let the inline summary prevent resizing to the breakpoint.
            size.setWidth(max(self.summary.minimumSizeHint().width(),
                self.navigation.minimumSizeHint().width()+self.settings.minimumSizeHint().width()+
                2*self._layout.horizontalSpacing())+margins.left()+margins.right())
        return size

    def _reflow(self):
        margins=self._layout.contentsMargins()
        wing=max(self.navigation.sizeHint().width(),self.settings.sizeHint().width())
        needed=2*wing+self.summary.sizeHint().width()
        needed+=margins.left()+margins.right()+2*self._layout.horizontalSpacing()
        wrapped=self.width()<needed
        wing_width=0 if wrapped else wing
        if wrapped==self._wrapped and wing_width==self._wing_width:
            return
        self._wrapped=wrapped
        self._wing_width=wing_width
        # Equal left/right zones center the board in the entire window,
        # independently of how many settings buttons are on the right.
        self._layout.setColumnMinimumWidth(0,wing_width)
        self._layout.setColumnMinimumWidth(2,wing_width)
        self._layout.removeWidget(self.summary)
        if wrapped:
            self._layout.addWidget(self.summary,1,0,1,3,Qt.AlignmentFlag.AlignHCenter)
        else:
            self._layout.addWidget(self.summary,0,1,Qt.AlignmentFlag.AlignCenter)
