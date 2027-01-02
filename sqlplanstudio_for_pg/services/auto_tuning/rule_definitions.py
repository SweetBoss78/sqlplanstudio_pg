"""The default tuning rules: how to change the SQL, and separately when and how to propose an index.

The texts go to the AI. The numbers below also belong to checks of this application, so change both together.
"""

from dataclasses import dataclass


SQL, INDEX = 'sql', 'index'

# index_worthwhile: a proposal must at least halve the time and save this much.
INDEX_TIME_RATIO = 0.5
INDEX_SAVED_MS = 500
# index_limit
INDEX_MAXIMUM = 2


@dataclass(frozen=True, slots=True)
class TuningRule:
    id: str
    text: str
    locked: bool = False
    enabled: bool = True
    group: str = SQL


def _index(rule_id, text):
    return TuningRule(rule_id, text, group=INDEX)


SQL_RULES = (
    TuningRule('no_cud', 'CUD는 절대 실행하지 않는다.', locked=True),
    TuningRule('same_result', 'SQL 변경 전후 결과는 반드시 같아야 한다.', locked=True),
    TuningRule('no_set', 'WORK_MEM이나 병렬 설정 등 SET을 활용한 설정은 고려하지 않는다.'),
    TuningRule('focus_bottleneck', '실행계획에서 가장 많은 부하가 발생한 부분이 SQL의 어느 부분인지 찾아 그 해결에 집중한다.'),
    TuningRule('sql_change_first', 'SQL 변경으로 최대한 접근하면서, 가능하면 SQL 변경량을 최소화한다.'),
    TuningRule('avoid_cross_join_cte', 'CROSS JOIN은 자제한다. LATERAL은 사용할 수 있다. '
               'WITH절은 되도록 자제하지만, SQL 변경량을 최소화하면서 성능에도 도움이 된다면 활용을 검토한다.'),
    TuningRule('mark_changes', "변경한 SQL에는 바꾼 부분마다 '-- > 변경 설명' 주석을 붙여 표시한다."),
    TuningRule('sql_check', 'SQL 점검의 필수 규칙에 걸리는 부분도 함께 점검한다. 성능 문제는 고치고, '
               '고치면 결과가 달라질 수 있는 문제는 바꾸지 않고 주의로 알려 준다.'),
    TuningRule('stop_when_enough', '최대 실행 횟수를 모두 채울 필요는 없다. 충분한 성능이 나오면 거기서 멈춘다.'),
)

INDEX_RULES = (
    # Whether to propose one at all.
    _index('index_suggestion_only', '인덱스는 절대 생성하지 않고 제안만 한다.'),
    _index('index_after_sql', 'SQL 변경과 기존 인덱스 활용을 먼저 검토한다. 그 뒤 가장 좋은 SQL의 실행계획을 보고, 남은 부하를 줄이는 데 필요할 때만 인덱스를 제안한다.'),
    _index('index_worthwhile', '인덱스를 추가하거나 변경하면 튜닝한 SQL의 실행 시간이 절반 이하로 줄고, 줄어드는 시간도 0.5초 이상일 것으로 예상될 때만 제안한다.'),
    _index('index_bottleneck', '실행계획에서 부하가 큰 단계를 직접 줄이는 인덱스만 제안하고, 어느 단계의 부하가 왜 줄어드는지 이유에 적는다.'),
    _index('index_selective', '조건에 맞는 데이터가 많아 테이블의 많은 부분을 읽어야 하면 제안하지 않는다.'),
    # How it may look.
    _index('index_key_order', '키 컬럼은 = 조건 컬럼을 앞에, 범위 조건이나 정렬 컬럼을 뒤에 둔다. 꼭 필요한 컬럼만 넣고 되도록 3개를 넘기지 않는다.'),
    _index('index_no_covering', 'Index Only Scan을 위해 조회 컬럼까지 넣은 인덱스는 제안하지 않는다.'),
    _index('index_no_function', '함수나 계산식을 사용한 인덱스는 제안하지 않는다.'),
    # New index or change of an existing one.
    _index('change_existing_index', '기존 인덱스의 구성을 바꾸는 것으로 충분하면 새 인덱스를 추가하지 않고 기존 인덱스의 변경으로 제안한다. '
           '예: x03(mbr_id)이 있고 (mbr_id, ord_dtm)이 필요하면 x03을 (mbr_id, ord_dtm)으로 변경.'),
    _index('index_append_only', '기존 인덱스의 변경은 기존 컬럼의 구성과 순서를 그대로 두고 맨 뒤에 컬럼을 추가하는 방향으로만 제안한다. 그렇게 할 수 없으면 새 인덱스로 제안한다.'),
    _index('index_limit', '인덱스 제안은 효과가 큰 순서로 최대 2개까지만 한다.'),
)

DEFAULT_RULES = SQL_RULES + INDEX_RULES
