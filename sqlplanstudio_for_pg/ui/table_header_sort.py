"""Sort filled tables and trees by clicking a header; a third click restores the given order."""
import re
from decimal import Decimal

from PySide6.QtCore import QObject,Qt
from PySide6.QtWidgets import QTreeWidgetItem


_ARROW_SPACE=36
_RATIO=re.compile(r'[■□\s]*(\d+)/(\d+)')


def _key(value):
    """Comparable key, or None for an empty cell, which always stays at the bottom."""
    if isinstance(value,(int,float,Decimal)):
        return (0,value,0)
    text='' if value is None else str(value).strip()
    if text in ('','—','?','N/A'):
        return None
    ratio=_RATIO.fullmatch(text)
    if ratio:
        matched,total=map(int,ratio.groups())
        return (0,matched/total if total else 0,matched)
    return (1,text.casefold(),0)


def _sorted_rows(keys,column,descending):
    """Row numbers in display order; equal rows keep their original order."""
    rows=list(range(len(keys)))
    if column is None:
        return rows
    filled=[row for row in rows if keys[row][column] is not None]
    filled.sort(key=lambda row:keys[row][column],reverse=descending)
    return filled+[row for row in rows if keys[row][column] is None]


class _HeaderSort(QObject):
    """Header clicks: numbers start with the largest, text with A; then reversed; then restored."""

    def __init__(self,view,header):
        super().__init__(view)
        self._view,self._header=view,header
        self._column,self._descending=None,False
        header.setSectionsClickable(True)
        header.setHighlightSections(False)
        header.setSortIndicatorShown(False)
        model=view.model()
        for column in range(model.columnCount()):
            title=str(model.headerData(column,Qt.Orientation.Horizontal) or '')
            view.setColumnWidth(column,max(view.columnWidth(column),
                header.fontMetrics().horizontalAdvance(title)+_ARROW_SPACE))
        header.sectionClicked.connect(self._clicked)

    def _clicked(self,column):
        first=self._is_numeric(column)
        if column!=self._column:
            self._column,self._descending=column,first
        elif self._descending==first:
            self._descending=not first
        else:
            self._column=None
        self._apply()
        self._header.setSortIndicatorShown(self._column is not None)
        if self._column is not None:
            self._header.setSortIndicator(self._column,
                Qt.SortOrder.DescendingOrder if self._descending else Qt.SortOrder.AscendingOrder)


class TableHeaderSort(_HeaderSort):
    """`values` holds the sort value of every cell, in the table's original row order."""

    def __init__(self,table,values):
        super().__init__(table,table.horizontalHeader())
        # A header click sorts; it must not also select the whole column.
        for signal in (self._header.sectionPressed,self._header.sectionEntered):
            try:
                signal.disconnect()
            except TypeError:
                pass
        self._keys=[[_key(value) for value in row] for row in values]
        self._order=list(range(len(values)))

    def source_row(self,row):
        """Original index of the record shown in this row."""
        return self._order[row]

    def _is_numeric(self,column):
        return any(row[column] and row[column][0]==0 for row in self._keys)

    def _apply(self):
        table,order=self._view,_sorted_rows(self._keys,self._column,self._descending)
        current=table.currentRow()
        selected=self._order[current] if current>=0 and table.selectedItems() else None
        cells={source:[table.takeItem(row,place) for place in range(table.columnCount())]
            for row,source in enumerate(self._order)}
        for row,source in enumerate(order):
            for place,item in enumerate(cells[source]):
                table.setItem(row,place,item)
        self._order=order
        table.clearSelection()
        if selected is not None:
            table.selectRow(order.index(selected))


class SortableTreeItem(QTreeWidgetItem):
    """Tree row with sort values; siblings are ordered by the rank set before sorting."""

    def __init__(self,texts,values):
        super().__init__(texts)
        self.keys=[_key(value) for value in values]
        self.rank=0

    def __lt__(self,other):
        return self.rank<other.rank


class TreeHeaderSort(_HeaderSort):
    """Sort a tree of SortableTreeItem within each parent, keeping expansion and selection."""

    def __init__(self,tree):
        super().__init__(tree,tree.header())
        self._groups=[]
        self._collect([tree.topLevelItem(row) for row in range(tree.topLevelItemCount())])

    def _collect(self,items):
        if items:
            self._groups.append(items)
        for item in items:
            self._collect([item.child(row) for row in range(item.childCount())])

    def _is_numeric(self,column):
        return any(item.keys[column] and item.keys[column][0]==0 for items in self._groups for item in items)

    def _apply(self):
        for items in self._groups:
            for rank,row in enumerate(_sorted_rows([item.keys for item in items],self._column,self._descending)):
                items[row].rank=rank
        self._view.sortItems(0,Qt.SortOrder.AscendingOrder)
