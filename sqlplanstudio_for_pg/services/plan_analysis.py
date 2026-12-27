"""입력 확인, 원시 파싱, 지표 계산을 연결하는 공개 진입점."""

from ..models import AnalysisError, AnalysisErrorCode, AnalysisInput, AnalysisResult
from common.i18n import msg
from ..parsers import parse_postgresql
from ..parsers.metrics import calculate_metrics


def analyze_plan(source: AnalysisInput) -> AnalysisResult:
    """PostgreSQL 텍스트를 분석한다. DB·UI·외부 API 접근은 하지 않는다.

    SQL은 비어 있어도 된다. 입력 원문과 버전은 결과에 유지하며, 지원하지
    않는 DBMS/형식 및 파싱 오류는 AnalysisError로 호출자에게 전달한다.
    """
    if not isinstance(source, AnalysisInput):
        raise AnalysisError(AnalysisErrorCode.INVALID_PLAN, msg('AnalysisInput 입력이 필요합니다.'))
    if not isinstance(source.dbms, str) or source.dbms.strip().lower() != "postgresql":
        raise AnalysisError(AnalysisErrorCode.UNSUPPORTED_DBMS, msg('지원 DBMS는 postgresql입니다.'))
    if not isinstance(source.sql_text, str) or not isinstance(source.plan_text, str):
        raise AnalysisError(AnalysisErrorCode.INVALID_PLAN, msg('SQL과 실행계획은 문자열이어야 합니다.'))
    if source.version is not None and not isinstance(source.version, str):
        raise AnalysisError(AnalysisErrorCode.INVALID_PLAN, msg('버전은 문자열 또는 None이어야 합니다.'))
    return calculate_metrics(parse_postgresql(source))
