"""UI와 독립적인 PostgreSQL 접속 확인. 연결은 결과 반환 전에 닫는다."""

from dataclasses import dataclass
from .i18n import msg
from time import perf_counter

from common.db_profiles import PostgreSQLProfile


@dataclass(frozen=True, slots=True)
class ConnectionTestResult:
    success: bool
    message: str


def test_postgresql_connection(profile: PostgreSQLProfile) -> ConnectionTestResult:
    """입력한 프로필로 인증까지 확인하며 SQL 실행이나 프로필 저장은 하지 않는다."""
    profile.validate()
    try:
        import psycopg
    except ImportError:
        return ConnectionTestResult(False, msg('PostgreSQL 드라이버가 없습니다. requirements.txt의 psycopg[binary]를 설치하세요.'))

    started = perf_counter()
    try:
        with psycopg.connect(
            **profile.connection_parameters(),
            connect_timeout=10,
            autocommit=True,
            options="-c default_transaction_read_only=on -c statement_timeout=10000",
        ):
            pass
    except psycopg.Error as error:
        # 서버 오류 원문에는 접속정보가 포함될 수 있으므로 정해진 안내만 반환한다.
        detail = str(error).lower()
        if error.sqlstate in ("28P01", "28000") or "authentication failed" in detail or "password" in detail:
            message = msg('인증 실패: 사용자와 비밀번호, 서버 인증 설정을 확인하세요.')
        elif error.sqlstate == "3D000" or ("database" in detail and "does not exist" in detail):
            message = msg('데이터베이스를 찾을 수 없습니다. 데이터베이스 이름을 확인하세요.')
        elif "ssl" in detail or "certificate" in detail:
            message = msg('SSL 연결 실패: SSL 모드와 서버 인증서 설정을 확인하세요.')
        elif "timeout" in detail or "timed out" in detail:
            message = msg('접속 시간 초과: 호스트, 포트와 방화벽 설정을 확인하세요.')
        else:
            message = msg('접속 실패: 호스트, 포트, 서버 상태와 접속 허용 설정을 확인하세요.')
        return ConnectionTestResult(False, message)
    return ConnectionTestResult(True, msg('연결 성공 ({p0:.2f}초). 인증 확인 후 연결을 닫았습니다.', p0=perf_counter() - started))
