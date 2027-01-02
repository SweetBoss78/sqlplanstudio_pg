"""Index statistics with expandable physical partition indexes."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QAbstractItemView,QHeaderView,QTreeWidget

from common.ui_fonts import set_font_role
from .i18n import tr
from .table_header_sort import SortableTreeItem,TreeHeaderSort


def index_statistics_tree(indexes,format_value,format_size):
    tree=QTreeWidget()
    # (key, header); the first groups follow OSLER's INDEX card, then the scan counters.
    columns=(('index','Index'),('key_columns','Key Columns'),('include','INCLUDE'),('size_bytes','Size'),('idx_scan','Scans'),
        ('kind','PK / Unique'),('method','Method'),('predicate','Partial Condition'),('valid','Valid'),
        ('idx_tup_read','Tuples read'),('idx_tup_fetch','Tuples fetch'),
        ('idx_blks_hit','Blocks hit'),('idx_blks_read','Blocks read'),('definition','Index Definition'))
    fields=tuple(key for key,_title in columns)
    tree.setHeaderLabels([title for _key,title in columns])
    tree.setAlternatingRowColors(True)
    tree.setUniformRowHeights(True)
    tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    tree.setExpandsOnDoubleClick(False)
    set_font_role(tree,'code')
    set_font_role(tree.header(),'header')
    tree.header().setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)

    def described(index):
        structure=index.get('structure')
        return dict(index,kind='PK' if index['primary'] else 'Unique' if index['unique'] else '—',
            key_columns=structure['key_text'] if structure else index['columns'],
            include=', '.join(structure['include']) or '—' if structure else '—',
            method=structure['method'] if structure else 'N/A',
            predicate=structure['predicate'] or '—' if structure else 'N/A')

    def add(index,parent=None):
        index=described(index)
        values=[format_size(index[key]) if key=='size_bytes' else format_value(index[key]) for key in fields]
        if parent is not None:
            values[0]=index['schema']+'.'+index['index']
        item=SortableTreeItem(values,[values[0],*(index[key] for key in fields[1:])])
        for column,key in enumerate(fields):
            item.setToolTip(column,values[column])
            if isinstance(index[key],(int,float)) and not isinstance(index[key],bool):
                item.setTextAlignment(column,Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
        if parent is None:
            tree.addTopLevelItem(item)
        else:
            parent.addChild(item)
            item.setToolTip(0,index.get('partition','')+'\n'+values[0])
        children=index.get('children',())
        for child in children:
            add(child,item)
        if children:
            font=QFont()
            font.setWeight(QFont.Weight.DemiBold)
            font.setUnderline(True)
            item.setFont(0,font)
            item.setToolTip(0,tr('stat_usage.index_children',p0=len(children)))
        return item

    for index in indexes:
        add(index)
    def toggle(item,column):
        if column==0 and item.childCount():
            item.setExpanded(not item.isExpanded())
    tree.itemClicked.connect(toggle)
    tree.setMouseTracking(True)
    tree.itemEntered.connect(lambda item,column:tree.viewport().setCursor(
        Qt.CursorShape.PointingHandCursor if column==0 and item.childCount() else Qt.CursorShape.ArrowCursor))
    for column in range(len(fields)):
        tree.resizeColumnToContents(column)
        tree.setColumnWidth(column,min(420,max(75,tree.columnWidth(column)+12)))
    tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    tree.header_sort=TreeHeaderSort(tree)
    return tree
