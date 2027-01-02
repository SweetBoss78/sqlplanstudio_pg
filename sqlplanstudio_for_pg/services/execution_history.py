"""Read structured Analyze snapshots from the existing daily Markdown log."""
from dataclasses import dataclass
from datetime import date
import hashlib
import re

from common.db_query import split_explain_sql
from ..models import AnalysisInput
from .plan_analysis import analyze_plan


def split_entries(lines):
    """Yield complete log entries, ignoring headings inside fenced SQL/plan text."""
    title, body, fence = '', [], ''
    for line in lines:
        if fence:
            if re.fullmatch(r'`{'+str(len(fence))+r',}\s*',line.strip()):
                fence = ''
        elif match := re.match(r'^(`{3,})',line):
            fence = match[1]
        elif re.match(r'^## \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d+ — (Execute|Analyze|Plan)\s*$',line):
            if title:
                yield title,''.join(body).rstrip()
            title, body = line[3:].strip(), []
        if title:
            body.append(line)
    if title and not fence:
        yield title,''.join(body).rstrip()


@dataclass(frozen=True)
class AnalyzeRecord:
    key: str
    started: str
    profile: str
    database: str
    search_path: str
    sql: str
    plan: str
    time_ms: float | None
    buffers: int | None
    hit: int | None
    read: int | None
    host: str = ''
    port: str = ''
    user: str = ''
    explain_options: str = ''
    execution_options: str = ''
    transaction: str = ''
    ai_tuning: str = ''  # 'Original' or 'Final' when AI tuning ran it.


def parse_analyze_record(title, content):
    fields, sections = {}, {}
    heading, fence, body = '', '', []
    for line in content.splitlines(keepends=True):
        if fence:
            if re.fullmatch(r'`{'+str(len(fence))+r',}\s*',line.strip()):
                sections[heading] = ''.join(body).rstrip('\r\n')
                fence,body = '',[]
            else:
                body.append(line)
        elif match := re.match(r'^(`{3,})',line):
            fence = match[1]
        elif line.startswith('### '):
            heading = line[4:].strip()
        elif line.startswith('- ') and ': ' in line:
            key,value = line[2:].strip().split(': ',1)
            fields[key] = value
    if fields.get('Status') != 'Completed' or not sections.get('SQL') or not sections.get('Execution Plan'):
        return None
    # Explicit Execute of EXPLAIN ANALYZE is also a complete measured plan.
    if fields.get('Operation') not in ('Analyze','Execute'):
        return None
    plan = sections['Execution Plan']
    try:
        sql = split_explain_sql(sections['SQL'])[1]
        result = analyze_plan(AnalysisInput(sql,plan))
    except ValueError:
        return None
    meta = result.meta
    if meta.execution_time_ms is None:
        from common.db_explain import explain_execution_options
        try:
            if not explain_execution_options(sections['SQL'])['analyze']:
                return None
        except ValueError:
            return None
    identity = '\0'.join((fields.get('Started',title),fields.get('DB Profile',''),sql,plan))
    return AnalyzeRecord(hashlib.sha256(identity.encode('utf-8')).hexdigest(),
        fields.get('Started',title.split(' — ')[0]),fields.get('DB Profile',''),
        fields.get('Database',''),fields.get('Search Path','DB default'),sql,plan,
        meta.execution_time_ms,meta.total_buffers,meta.total_buffers_hit,meta.total_buffers_read,
        fields.get('Host',''),fields.get('Port',''),fields.get('User',''),fields.get('EXPLAIN Options',''),
        fields.get('Execution Options',''),fields.get('Transaction',''),
        fields.get('AI Tuning',''))


def read_analyze_records(directory, day=None, interrupted=lambda:False):
    path = directory / ((day or date.today()).strftime('%Y%m%d')+'.md')
    records = []
    try:
        with path.open(encoding='utf-8') as file:
            for title,content in split_entries(file):
                if interrupted():
                    break
                record = parse_analyze_record(title,content)
                if record is not None:
                    records.append(record)
    except FileNotFoundError:
        pass
    return list(reversed(records))
