"""Access path cards: conditions wanted by SQL, paths chosen by plans, and writes."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel,QVBoxLayout,QWidget

from common.ui_fonts import set_font_role
from common.ui_theme import themed_style
from .fit_content import fit_height
from .i18n import tr
from .table_header_sort import TableHeaderSort
from ..services.condition_shape import JOIN,PARAM
from ..services.plan_compound_usage import NO_SCAN


# Same marks as Access Path (PLAN); other value kinds keep a [label].
VALUE_MARKS={'value':PARAM,'join':JOIN}


def _secondary_label(text=''):
    label=QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    set_font_role(label,'secondary')
    themed_style(label,'color:@secondary@;')
    return label


def format_duration(milliseconds):
    if milliseconds<1000:
        return f'{milliseconds:,.1f} ms'
    seconds=milliseconds/1000
    if seconds<60:
        return f'{seconds:,.2f} s'
    minutes,seconds=divmod(int(seconds),60)
    hours,minutes=divmod(minutes,60)
    return f'{hours:,}h {minutes:02d}m' if hours else f'{minutes}m {seconds:02d}s'


def _share(value,total):
    return f'{value*100/total:.2f}%' if total else '—'


def _seek_blocks(matched,total):
    return '■'*matched+'□'*(total-matched)+f' {matched}/{total}'


def _plan_seek(text):
    if '/' in text:
        return _seek_blocks(*map(int,text.split('/')))
    return tr('stat_usage.access.seek_unknown') if text=='?' else '—'


class AccessPathPage(QWidget):
    """One card: an idle hint before the analysis, then notes and a table."""

    def __init__(self,parent=None):
        super().__init__(parent)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        self.hint=_secondary_label(tr('stat_usage.analyze_sql_idle'))
        self.table=None
        layout.addWidget(self.hint)

    def show_table(self,table,note='',tooltip=''):
        if self.table is not None:
            self.layout().removeWidget(self.table)
            self.table.hide()
            self.table.deleteLater()
        self.table=fit_height(table)
        self.table.setVisible(table.rowCount()>0)
        self.hint.setText('\n'.join(filter(None,(note,'' if table.rowCount() else tr('stat_usage.access.empty')))))
        self.hint.setToolTip(tooltip)
        self.hint.setVisible(bool(self.hint.text()))
        self.layout().addWidget(self.table)


def _make_sortable(table,rows,time_column,times):
    """Time and share are shown as text, so both sort by the measured time."""
    values=[[*row[:time_column],time,time,*row[time_column+2:]] for row,time in zip(rows,times)]
    table.header_sort=TableHeaderSort(table,values)
    return table


def _finish(table,headers,right,tips,widths):
    """Apply header tips, number alignment, cell tips and column width limits by header key."""
    places={key:column for column,(key,_title,_tip) in enumerate(headers)}
    for column,(_key,_title,tip) in enumerate(headers):
        if tip:
            table.horizontalHeaderItem(column).setToolTip(tip)
    for key in right:
        for row in range(table.rowCount()):
            table.item(row,places[key]).setTextAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
    for row,values in enumerate(tips):
        for key,tip in values.items():
            if tip:
                table.item(row,places[key]).setToolTip(tip)
    for key,width in widths.items():
        table.setColumnWidth(places[key],min(width,table.columnWidth(places[key])))
    return table


def _measure_headers():
    return [('time',tr('stat_usage.access.time'),tr('stat_usage.access.time_hint')),
        ('share',tr('stat_usage.access.share'),tr('stat_usage.access.share_hint')),
        ('sqls','SQLs',tr('stat_usage.open_path_sqls')),('calls','Calls',tr('stat_usage.access.calls_hint'))]


def _term(term):
    name,operator,value=term
    if not value:
        return f'{name} {operator}'
    return f"{name} {operator} {VALUE_MARKS.get(value) or '['+tr('stat_usage.access.value.'+value)+']'}"


def _path_conditions(path):
    terms=[' AND '.join(map(_term,path['terms']))] if path['terms'] else []
    if path['alternatives']:
        terms.append('OR('+', '.join(map(_term,path['alternatives']))+')')
    return ' · '.join(terms),[f"{_term(term)} ({tr('stat_usage.access.blocked.'+reason)})" for term,reason in path['others']]


def access_path_text(data,limit=20):
    """The slowest paths with a condition, as plain lines; empty when nothing is recorded."""
    lines=[]
    for path in sorted(data['sql_paths'],key=lambda item:-item['exec_time']):
        conditions,others=_path_conditions(path)
        if not conditions and not others:
            continue
        index=tr('stat_usage.access.no_index')
        if path['index']:
            name,matched,total=path['index']
            index=f'{name} ({matched}/{total})'
        lines.append(f"{len(lines)+1}. {path['statement'].upper()} · {conditions or tr('stat_usage.access.no_condition')}\n"
            f"   {tr('stat_usage.access.matched_index')}: {index} · SQLs: {path['sqls']:,} · Calls: {path['calls']:,} · "
            f"Time: {format_duration(path['exec_time'])} ({_share(path['exec_time'],data['total_exec_time'])})"
            +(f"\n   {tr('stat_usage.access.others')}: {', '.join(others)}" if others else ''))
        if len(lines)==limit:
            break
    return '\n'.join(lines)


def sql_path_table(table_factory,data):
    """Return (table, SQLs column)."""
    headers=[('statement',tr('stat_usage.access.statement'),''),
        ('conditions',tr('stat_usage.access.conditions'),tr('stat_usage.access.conditions_hint')),
        ('index',tr('stat_usage.access.matched_index'),tr('stat_usage.access.matched_index_hint')),
        ('seek','Seek',tr('stat_usage.access.sql_seek_hint')),*_measure_headers(),
        ('others',tr('stat_usage.access.others'),tr('stat_usage.access.others_hint'))]
    rows,tips=[],[]
    for path in data['sql_paths']:
        conditions,others=_path_conditions(path)
        index,seek='—','—'
        if path['index']:
            index,matched,total=path['index']
            seek=_seek_blocks(matched,total)
        elif path['equal'] or path['ranged']:
            index=tr('stat_usage.access.no_index')
        rows.append([path['statement'].upper(),conditions or tr('stat_usage.access.no_condition'),index,seek,
            format_duration(path['exec_time']),_share(path['exec_time'],data['total_exec_time']),
            path['sqls'],path['calls'],', '.join(others) or '—'])
        tips.append(dict(others='\n'.join(others)))
    table=table_factory([title for _key,title,_tip in headers],rows)
    _finish(table,headers,('time','share'),tips,dict(conditions=420,others=360))
    return _make_sortable(table,rows,4,[path['exec_time'] for path in data['sql_paths']]),6


def plan_path_table(table_factory,data,groups,*,writes=False):
    """Return (table, SQLs column)."""
    headers=[('index','Index',''),('seek','Seek',tr('stat_usage.seek_hint')),('operation','Operation',''),
        ('index_cond','Index Cond',tr('stat_usage.access.shape_hint')),
        ('filter','Filter',tr('stat_usage.access.shape_hint')),*_measure_headers(),
        ('index_columns','Index Columns',''),('operations','Operations',tr('stat_usage.access.operations_hint'))]
    if writes:
        headers[:0]=[('statement',tr('stat_usage.access.statement'),''),
            ('role',tr('stat_usage.access.role'),tr('stat_usage.access.role_hint'))]
    rows,tips=[],[]
    for group in groups:
        seek=group['index_seek']
        no_scan=group['operation']==NO_SCAN
        rows.append(([group['statement'].upper(),tr('stat_usage.access.role.'+group['role'])] if writes else [])+[
            group['index'] or '—',_plan_seek(seek['seek']),tr('stat_usage.access.no_scan') if no_scan else group['operation'],
            group['index_cond'] or '—',group['filter_cond'] or '—',
            format_duration(group['exec_time']),_share(group['exec_time'],data['total_exec_time']),group['sqls'],group['calls'],
            seek['columns'],group['operations']])
        physical=sorted(group['physical_indexes'])
        tips.append(dict(seek=seek['details'],index_cond='\n'.join(group['index_conditions']),
            filter='\n'.join(group['filters']),index=', '.join(physical[:6])+(' …' if len(physical)>6 else '')))
    table=table_factory([title for _key,title,_tip in headers],rows)
    _finish(table,headers,('time','share'),tips,dict(index_cond=360,filter=360))
    return _make_sortable(table,rows,7 if writes else 5,[group['exec_time'] for group in groups]),9 if writes else 7
