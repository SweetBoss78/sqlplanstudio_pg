"""Size item views to their content, up to what the surrounding page can show at once."""
from PySide6.QtCore import QEvent, QObject, QPoint, QTimer, Qt
from PySide6.QtWidgets import QAbstractItemView, QApplication, QScrollArea, QTableView

_EMPTY_ROW_HEIGHT = 32


_MIN_CAPPED_HEIGHT = 200
_PAGE_MARGIN = 6


def _page_of(view):
    """The outer scroll area that carries this view."""
    page = view.parentWidget()
    while page is not None and (not isinstance(page, QScrollArea) or isinstance(page, FitScrollArea)):
        page = page.parentWidget()
    return page


def _is_vertical(event):
    return not event.modifiers() and abs(event.angleDelta().y()) > abs(event.angleDelta().x())


def _scroll_page(view, event):
    """Give a vertical wheel turn to the page."""
    page = _page_of(view) if _is_vertical(event) else None
    if page is None:
        return False
    QApplication.sendEvent(page.verticalScrollBar(), event)
    return True


def _scroll_capped(view, event):
    """Bring the whole view on screen first, then scroll its rows, then the page again."""
    page = _page_of(view) if _is_vertical(event) else None
    if page is None:
        return False
    turn = event.angleDelta().y()
    top = view.mapTo(page.viewport(), QPoint(0, 0)).y()
    hidden = top + view.height() - page.viewport().height() if turn < 0 else -top
    bar = page.verticalScrollBar()
    if hidden > 0:
        # Stop exactly where the view fits, so its header never slides away.
        step = max(1, round(abs(turn) / 120 * QApplication.wheelScrollLines() * bar.singleStep()))
        bar.setValue(bar.value() + (min(step, hidden) if turn < 0 else -min(step, hidden)))
        return True
    rows = view.verticalScrollBar()
    if rows.value() < rows.maximum() if turn < 0 else rows.value() > rows.minimum():
        return False
    QApplication.sendEvent(bar, event)
    return True


class _FitHeight(QObject):
    """Keep a table or tree as tall as its rows, but never taller than the page can show.

    A longer one scrolls its own rows, so the column header stays in sight.
    """

    def __init__(self, view):
        super().__init__(view)
        self._view = view
        self._page = self._page_viewport = None
        self._capped = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._apply)
        view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        view.verticalScrollBar().setSingleStep(20)
        view.viewport().installEventFilter(self)
        view.installEventFilter(self)
        view.horizontalScrollBar().rangeChanged.connect(self._schedule)
        if isinstance(view, QTableView):
            view.verticalHeader().sectionResized.connect(self._schedule)
            view.horizontalHeader().geometriesChanged.connect(self._schedule)
        else:
            view.header().geometriesChanged.connect(self._schedule)
            view.expanded.connect(self._schedule)
            view.collapsed.connect(self._schedule)
        self._apply()
        self._schedule()

    def eventFilter(self, watched, event):
        if watched is self._view:
            if event.type() == QEvent.Type.Show:
                self._watch_page()
        elif watched is self._page_viewport:
            if event.type() == QEvent.Type.Resize:
                self._schedule()
        elif event.type() == QEvent.Type.Wheel:
            if (_scroll_capped if self._capped else _scroll_page)(self._view, event):
                return True
        return super().eventFilter(watched, event)

    def _watch_page(self):
        page = _page_of(self._view)
        if page is not None and page is not self._page:
            self._page, self._page_viewport = page, page.viewport()
            self._page_viewport.installEventFilter(self)
        self._schedule()

    def _limit(self):
        """Page height left for the view beside its own section heading, notes and margins.

        Summed from the widgets themselves: positions and cached layout sizes lag behind a resize.
        """
        if self._page is None:
            return None
        used, child = 0, self._view
        while child.parentWidget() is not None and child.parentWidget() is not self._page.widget():
            parent = child.parentWidget()
            layout, frame = parent.layout(), parent.contentsMargins()
            margins = layout.contentsMargins()
            used += frame.top() + frame.bottom() + margins.top() + margins.bottom()
            for index in range(layout.count()):
                other = layout.itemAt(index).widget()
                if other is None or other is child or other.isHidden():
                    continue
                used += layout.spacing() + (other.heightForWidth(child.width()) if other.hasHeightForWidth()
                                            else other.sizeHint().height())
            child = parent
        return max(_MIN_CAPPED_HEIGHT, self._page_viewport.height() - used - _PAGE_MARGIN)

    def _schedule(self, *_args):
        self._timer.start(0)

    def _rows_height(self):
        view = self._view
        if isinstance(view, QTableView):
            return view.verticalHeader().length()
        height, index = 0, view.model().index(0, 0)
        while index.isValid():
            height += view.visualRect(index).height() or view.sizeHintForIndex(index).height()
            index = view.indexBelow(index)
        return height

    def _apply(self):
        view = self._view
        header = view.horizontalHeader() if isinstance(view, QTableView) else view.header()
        height = header.sizeHint().height() + (self._rows_height() or _EMPTY_ROW_HEIGHT) + 2 * view.frameWidth()
        bar = view.horizontalScrollBar()
        if bar.maximum() > bar.minimum():
            height += bar.sizeHint().height()
        limit = self._limit()
        self._capped = limit is not None and height > limit
        if self._capped:
            height = limit
        view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if self._capped
                                        else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        if view.minimumHeight() != height or view.maximumHeight() != height:
            view.setFixedHeight(height)


def fit_height(view):
    view._fit_height = _FitHeight(view)
    return view


class FitScrollArea(QScrollArea):
    """Scroll wide content sideways while showing its whole height."""

    def __init__(self, content, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidget(content)
        self.horizontalScrollBar().rangeChanged.connect(lambda *_args: self._fit())
        self._fit()

    def _fit(self):
        content = self.widget()
        if content is None:
            return
        width = max(self.viewport().width(), content.minimumSizeHint().width())
        layout = content.layout()
        height = layout.totalHeightForWidth(width) if layout.hasHeightForWidth() else content.sizeHint().height()
        bar = self.horizontalScrollBar()
        height += 2 * self.frameWidth() + (bar.sizeHint().height() if bar.maximum() > bar.minimum() else 0)
        if self.minimumHeight() != height or self.maximumHeight() != height:
            self.setFixedHeight(height)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def wheelEvent(self, event):
        if not _scroll_page(self, event):
            super().wheelEvent(event)
