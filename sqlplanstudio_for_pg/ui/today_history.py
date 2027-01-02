"""Measured runs for a selected date, independent of the currently edited SQL."""
from html import escape
import csv

from PySide6.QtCore import (QAbstractAnimation,QDate,QEasingCurve,QEvent,
    QPropertyAnimation,QThread,QSize,Qt,QTimer,Signal)
from PySide6.QtGui import QColor,QPainter,QPen
from PySide6.QtWidgets import (QApplication,QFrame,QHBoxLayout,QLabel,QListWidget,QListWidgetItem,
    QToolButton,QVBoxLayout,QWidget,QSizePolicy,QToolTip,QDateEdit,QListView,QGraphicsOpacityEffect)

from common.ui_theme import on_theme_changed, theme_color, themed_style
from common.ui_icons import TABLER_DIR, svg_icon
from ..services.execution_history import read_analyze_records
from ..services.execution_log import LOG_DIRECTORY
from .i18n import tr
from common.i18n import msg
from .icons import ICON_DIR


def ai_tuning_text(role):
    return msg('AI SQL 튜닝')+' · '+(msg('최종') if role=='Final' else msg('원본'))


class _ContextLabel(QLabel):
    """Keep connection context on one line beside the reserved SQL action."""
    def __init__(self,text):
        super().__init__(text)
        self._full_text=text
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.setText(self.fontMetrics().elidedText(self._full_text,Qt.TextElideMode.ElideRight,self.width()))


class _HistoryCard(QFrame):
    """Compact metrics card with SQL excerpts and single-click review."""
    activated=Signal()

    def __init__(self, record, tags, parent=None,*,latest=False):
        super().__init__(parent)
        self._latest=latest
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName('historyCard')
        tones={tone for _text,tone in tags}
        if len(tones)==2:
            background=f'qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 {theme_color("before_bg")},stop:1 {theme_color("after_bg")})'
        elif tones:
            background=theme_color(next(iter(tones))+'_bg')
        else:
            background=theme_color('panel')
        border=theme_color(next(iter(tones))+'_fg') if len(tones)==1 else theme_color('border')
        self.setStyleSheet(f'''
            QFrame#historyCard {{background:{background};
                border:1px solid {border};border-radius:7px;}}
            QFrame#historyCard:hover {{border-color:{theme_color('accent')};}}
            QLabel {{background:transparent;border:none;padding:0;}}
        ''')
        layout=QVBoxLayout(self)
        layout.setContentsMargins(8,5,8,5)
        layout.setSpacing(2)
        top=QHBoxLayout()
        top.setSpacing(6)
        clock=record.started[11:19] if len(record.started)>19 else record.started
        timestamp=QLabel(clock)
        timestamp.setTextFormat(Qt.TextFormat.PlainText)
        timestamp.setStyleSheet(f'color:{theme_color("secondary")};font-weight:600;')
        top.addWidget(timestamp)
        top.addStretch()
        if record.ai_tuning:
            top.addWidget(self._ai_tag(record.ai_tuning))
        for text,tone in tags:
            tag=QWidget()
            tag.setStyleSheet('background:transparent;border:none;')
            tag_layout=QHBoxLayout(tag)
            tag_layout.setContentsMargins(0,0,0,0)
            tag_layout.setSpacing(3)
            color=theme_color(tone+'_fg')
            flag=QLabel()
            flag.setPixmap(svg_icon(ICON_DIR/'flag.svg',{'#52647b':color,'currentColor':color}).pixmap(12,12))
            tag_layout.addWidget(flag)
            label=QLabel(text)
            label.setStyleSheet(f'color:{color};font-weight:600;')
            tag_layout.addWidget(label)
            top.addWidget(tag)
        layout.addLayout(top)
        chip=QToolButton()
        chip.setText('…')
        chip.setAccessibleName('SQL')
        lines=record.sql.splitlines()
        excerpt='\n'.join(line[:88]+('…' if len(line)>88 else '') for line in lines[:10])
        if len(lines)>10:
            excerpt+='\n…'
        chip.setToolTip('<b>SQL</b><pre>'+escape(excerpt)+'</pre>')
        chip.setStyleSheet(f'QToolButton {{color:{theme_color("secondary")};background:transparent;'
            'border:none;padding:0;min-height:0;min-width:0;font-weight:400;}'
            f'QToolButton:hover {{color:{theme_color("accent")};}}')
        chip.setFixedWidth(20)
        chip.setCursor(Qt.CursorShape.PointingHandCursor)
        chip.clicked.connect(lambda _checked=False:QToolTip.showText(
            chip.mapToGlobal(chip.rect().bottomLeft()),chip.toolTip(),chip))
        schemas=next(csv.reader([record.search_path],skipinitialspace=True),[])
        schema=schemas[0] if schemas else ''
        db=_ContextLabel(' · '.join(value for value in (record.database or record.profile,schema) if value) or '—')
        db.setStyleSheet(f'color:{theme_color("secondary")};font-weight:400;')
        endpoint=':'.join(value for value in (record.host,record.port) if value)
        db.setToolTip('\n'.join(filter(None,(record.started,record.profile,record.database,
            endpoint,record.user,record.search_path,record.explain_options,
            record.execution_options,record.transaction))))
        metrics=QHBoxLayout()
        metrics.setSpacing(12)
        self._metric(metrics,TABLER_DIR/'clock.svg','—' if record.time_ms is None else f'{record.time_ms/1000:,.3f}',
            's',theme_color('before_fg'),'Time (Sec)')
        io_tip='I/O · Buffers\n'+' · '.join(f'{name}: {value:,}' for name,value in
            (('hit',record.hit),('read',record.read)) if value is not None)
        self._metric(metrics,ICON_DIR/'arrows-up-down.svg','—' if record.buffers is None else f'{record.buffers:,}',
            '',theme_color('after_fg'),io_tip)
        metrics.addStretch()
        layout.addLayout(metrics)
        context=QHBoxLayout()
        context.setSpacing(2)
        context.addWidget(db,1)
        context.addWidget(chip)
        layout.addLayout(context)
        chip.raise_()
        for label in self.findChildren(QLabel):
            label.installEventFilter(self)

    @staticmethod
    def _ai_tag(role):
        """Marks a run made by AI tuning: the original or the SQL it chose."""
        color=theme_color('accent')
        tag=QWidget()
        tag.setToolTip(ai_tuning_text(role))
        layout=QHBoxLayout(tag)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(3)
        image=QLabel()
        image.setPixmap(svg_icon(TABLER_DIR/'sparkles.svg',{'#52647b':color,'currentColor':color}).pixmap(13,13))
        layout.addWidget(image)
        label=QLabel('AI '+(msg('최종') if role=='Final' else msg('원본')))
        label.setStyleSheet(f'color:{color};font-weight:700;')
        layout.addWidget(label)
        return tag

    def eventFilter(self,watched,event):
        if (event.type()==QEvent.Type.MouseButtonRelease and event.button()==Qt.MouseButton.LeftButton
                and watched.rect().contains(event.position().toPoint())):
            event.accept()
            self.activated.emit()
            return True
        return super().eventFilter(watched,event)

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            event.accept()
            self.activated.emit()
        else:
            super().mouseReleaseEvent(event)

    def set_latest(self,latest):
        if self._latest!=latest:
            self._latest=latest
            self.update()

    def paintEvent(self,event):
        super().paintEvent(event)
        painter=QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color=QColor(theme_color('accent' if self._latest else 'secondary'))
        if not self._latest:
            color.setAlpha(75)
        pen=QPen(color,2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(2,7,2,self.height()-8)

    def _metric(self, row, path, value, unit, color, tooltip):
        box=QWidget()
        inner=QHBoxLayout(box)
        inner.setContentsMargins(0,0,0,0)
        inner.setSpacing(4)
        image=QLabel()
        image.setPixmap(svg_icon(path,{'#52647b':color,'currentColor':color}).pixmap(16,16))
        inner.addWidget(image)
        number=QLabel(f'<b>{escape(value)}</b>'+(' <small>'+unit+'</small>' if unit else ''))
        number.setStyleSheet(f'color:{color};font-weight:700;')
        inner.addWidget(number)
        box.setToolTip(tooltip)
        row.addWidget(box)


class _HistoryLoader(QThread):
    def __init__(self,directory,day,parent):
        super().__init__(parent)
        self.directory,self.day = directory,day
        self.records,self.error = [],False

    def run(self):
        try:
            self.records=read_analyze_records(self.directory,self.day,self.isInterruptionRequested)
        except Exception:
            # Bad or manually edited history must not terminate the UI thread.
            self.error=True


class TodayHistoryPanel(QFrame):
    DEFAULT_WIDTH = 250
    snapshot_requested = Signal(object,bool)
    preview_requested = Signal(object)
    shutdown_ready = Signal()

    def __init__(self,parent=None,directory=None):
        super().__init__(parent)
        self.directory = directory if directory is not None else LOG_DIRECTORY
        self._worker = None
        self._closing = False
        self._preview_open=False
        self._preview_key=None
        self._preview_timer=QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._open_pending_preview)
        self._preview_click_guard=QTimer(self)
        self._preview_click_guard.setSingleShot(True)
        self._preview_click_guard.setTimerType(Qt.TimerType.PreciseTimer)
        self._signature = None
        self._reload = False
        self._can_register = True
        self._registered = {True:None,False:None}
        self._records = []
        self._loaded_day = None
        self.setMinimumWidth(220)
        themed_style(self,'QFrame#todayHistory {background:@panel@;border-left:1px solid @border@;}')
        self.setObjectName('todayHistory')
        layout=QVBoxLayout(self)
        layout.setContentsMargins(6,6,6,6)
        layout.setSpacing(6)
        row=QHBoxLayout()
        row.setSpacing(4)
        self.previous_day_button=QToolButton()
        self.previous_day_button.setArrowType(Qt.ArrowType.LeftArrow)
        self.previous_day_button.setToolTip(tr('today.previous_day'))
        self.previous_day_button.setAccessibleName(tr('today.previous_day'))
        self.previous_day_button.clicked.connect(lambda _checked=False:self._shift_day(-1))
        row.addWidget(self.previous_day_button)
        self.date_edit=QDateEdit(QDate.currentDate())
        self.date_edit.setDisplayFormat('yyyy-MM-dd')
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setAccessibleName(tr('history.date'))
        self.date_edit.dateChanged.connect(self._date_changed)
        row.addWidget(self.date_edit,1)
        self.next_day_button=QToolButton()
        self.next_day_button.setArrowType(Qt.ArrowType.RightArrow)
        self.next_day_button.setToolTip(tr('today.next_day'))
        self.next_day_button.setAccessibleName(tr('today.next_day'))
        self.next_day_button.clicked.connect(lambda _checked=False:self._shift_day(1))
        for button in (self.previous_day_button,self.next_day_button):
            button.setFixedSize(22,22)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            themed_style(button,'QToolButton {color:@text@;background:transparent;border:none;padding:0;}'
                'QToolButton:hover {background:@hover@;border-radius:4px;}'
                'QToolButton:pressed {background:@selection@;}')
        row.addWidget(self.next_day_button)
        help_button=QToolButton()
        help_button.setText('?')
        help_button.setAccessibleName(tr('today.hint'))
        help_button.setToolTip(tr('today.hint'))
        themed_style(help_button,'QToolButton {color:@secondary@;background:transparent;'
            'border:1px solid @border@;border-radius:9px;padding:0;min-width:18px;min-height:18px;font-weight:700;}')
        refresh=QToolButton()
        refresh.setFixedSize(22,22)
        refresh.setText('↻')
        refresh.setToolTip(tr('history.load'))
        refresh.clicked.connect(lambda:self.refresh(force=True))
        row.addWidget(refresh)
        row.addWidget(help_button)
        layout.addLayout(row)
        separator=QFrame()
        separator.setObjectName('historyHeaderSeparator')
        separator.setFixedHeight(1)
        themed_style(separator,'QFrame#historyHeaderSeparator {background:@border@;border:none;}')
        layout.addWidget(separator)
        self.list=QListWidget()
        self.list.setSpacing(3)
        themed_style(self.list,'QListWidget {background:transparent;border:none;padding:0;} '
            'QListWidget::item {border:none;padding:0;}')
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.viewport().installEventFilter(self)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.list.itemClicked.connect(lambda item:self._preview_record(item.data(Qt.ItemDataRole.UserRole)))
        layout.addWidget(self.list,1)
        self.status=QLabel()
        self.status.setWordWrap(True)
        self.status.hide()
        layout.addWidget(self.status)
        self.timer=QTimer(self)
        self.timer.setInterval(10000)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        on_theme_changed(self,self._populate)
        QTimer.singleShot(0,self.refresh)

    def _shift_day(self,offset):
        if not self._closing:
            self.date_edit.setDate(self.date_edit.date().addDays(offset))

    def _date_changed(self,_date):
        self._preview_timer.stop()
        self._preview_key=None
        self._records=[]
        self._loaded_day=None
        self._signature=None
        self._populate()
        self.status.setText(tr('history.loading'))
        self.status.show()
        self.refresh(force=True)

    def refresh(self,force=False):
        if self._closing:
            return
        day=self.date_edit.date().toPython()
        path=self.directory/(day.strftime('%Y%m%d')+'.md')
        try:
            stat=path.stat()
            signature=(day,stat.st_mtime_ns,stat.st_size)
        except OSError:
            signature=(day,None,None)
        if self._worker:
            self._reload = self._reload or force or signature != self._signature
            return
        if not force and signature == self._signature:
            return
        self._signature=signature
        self._worker=_HistoryLoader(self.directory,day,self)
        self._worker.finished.connect(self._loaded)
        self._worker.start()

    def _loaded(self):
        worker=self._worker
        worker.wait()
        self._worker=None
        if not self._closing:
            if worker.day!=self.date_edit.date().toPython():
                self._reload=True
            else:
                self._update_records(worker.records,
                    animate=not worker.error and self._loaded_day==worker.day)
                self._loaded_day=worker.day if not worker.error else None
                self.status.setText(tr('history.read_error') if worker.error else '')
                self.status.setVisible(worker.error)
        worker.deleteLater()
        if self._closing:
            self.shutdown_ready.emit()
        elif self._reload:
            self._reload=False
            QTimer.singleShot(0,lambda:self.refresh(force=True))

    def _populate(self):
        selected=self.list.currentItem().data(Qt.ItemDataRole.UserRole) if self.list.currentItem() else None
        self.list.clear()
        for row,record in enumerate(self._records):
            item,_card=self._insert_card(record,row)
            if selected==record.key:
                self.list.setCurrentItem(item)
        QTimer.singleShot(0,self._fit_cards)

    def _insert_card(self,record,row):
        item=QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole,record.key)
        tags=[]
        for before,tone in ((True,'before'),(False,'after')):
            if self._registered[before]==record.key:
                tags.append((tr('today.set_before' if before else 'today.set_after'),tone))
        card=_HistoryCard(record,tags,latest=bool(self._records and record.key==self._records[0].key))
        card.setToolTip(tr('history.preview.open_hint'))
        card.activated.connect(lambda key=record.key:self._preview_record(key))
        self.list.insertItem(row,item)
        self.list.setItemWidget(item,card)
        return item,card

    def _preview_record(self,key):
        if (self._closing or not self._can_register or self._preview_open
                or self._preview_click_guard.isActive()):
            return
        # Open on the next event-loop turn, after the first release is handled.
        # Keep suppressing duplicate activations even if the dialog closes quickly.
        self._preview_key=key
        self._preview_click_guard.start(QApplication.doubleClickInterval())
        self._preview_timer.start(0)

    def _open_pending_preview(self):
        key,self._preview_key=self._preview_key,None
        if key is None or self._closing or not self._can_register or not self.isVisible():
            return
        record=next((record for record in self._records if record.key==key),None)
        if record is not None:
            QToolTip.hideText()
            self._preview_open=True
            try:
                self.preview_requested.emit(record)
            finally:
                self._preview_open=False

    def _update_records(self,records,*,animate):
        if records==self._records:
            return
        added=len(records)-len(self._records)
        if added<=0 or records[added:]!=self._records:
            self._records=records
            self._populate()
            return
        # Keep existing widgets and selection intact when new runs are prepended.
        at_top=self.list.verticalScrollBar().value()==self.list.verticalScrollBar().minimum()
        animated_keys={record.key for record in records[:min(added,3)]} if animate and at_top and self.isVisible() else set()
        self._records=records
        for record in reversed(records[:added]):
            _item,card=self._insert_card(record,0)
            if record.key in animated_keys:
                self._fade_card(card)
        for index in range(self.list.count()):
            card=self.list.itemWidget(self.list.item(index))
            if card is not None:
                card.set_latest(index==0)
        self._fit_cards()
        if at_top:
            self.list.scrollToTop()

    @staticmethod
    def _fade_card(card):
        effect=QGraphicsOpacityEffect(card)
        effect.setOpacity(0.0)
        card.setGraphicsEffect(effect)
        animation=QPropertyAnimation(effect,b'opacity',card)
        animation.setDuration(240)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(lambda:card.setGraphicsEffect(None))
        animation.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)

    def _fit_cards(self):
        # viewport excludes the scrollbar; leave a further gap before its track.
        width=max(1,self.list.viewport().width()-2*self.list.spacing()-4)
        for index in range(self.list.count()):
            item=self.list.item(index)
            card=self.list.itemWidget(item)
            if card is not None:
                card.setFixedWidth(width)
                height=card.layout().totalHeightForWidth(width)
                item.setSizeHint(QSize(width,max(card.minimumSizeHint().height(),height,72)))

    def eventFilter(self,watched,event):
        if watched is self.list.viewport() and event.type()==QEvent.Type.Resize:
            QTimer.singleShot(0,self._fit_cards)
        return super().eventFilter(watched,event)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'list'):
            QTimer.singleShot(0,self._fit_cards)

    def set_registration(self,before,key):
        self._registered[before]=key
        self._populate()

    def set_registration_enabled(self,enabled):
        self._can_register=enabled

    def begin_shutdown(self):
        self._closing=True
        self.timer.stop()
        self._preview_timer.stop()
        self._preview_click_guard.stop()
        if self._worker:
            self._worker.requestInterruption()
            return False
        return True
