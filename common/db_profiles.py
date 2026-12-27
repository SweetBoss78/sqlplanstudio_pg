"""DB에 접속하지 않고 PostgreSQL 접속 프로필을 JSON으로 관리한다."""

from dataclasses import asdict, dataclass, field
from .i18n import msg
from pathlib import Path
import re

from .secure_profiles import SecureProfileStore


SSL_MODES = ("prefer", "disable", "allow", "require", "verify-ca", "verify-full")
PROFILE_COLORS = ('#3B82F6', '#10B981', '#F59E0B')


class ProfileStoreError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class PostgreSQLProfile:
    id: str
    name: str
    host: str
    port: int
    database: str
    user: str
    password: str = field(default="", repr=False)
    sslmode: str = "prefer"
    color: str = PROFILE_COLORS[0]

    def validate(self) -> None:
        for name in ("id", "name", "host", "database", "user"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
                raise ProfileStoreError(msg('이름, 호스트, 데이터베이스, 사용자 정보를 올바르게 입력하세요.'))
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ProfileStoreError(msg('포트는 1~65535 범위여야 합니다.'))
        if not isinstance(self.password, str) or self.sslmode not in SSL_MODES:
            raise ProfileStoreError(msg('비밀번호 또는 SSL 설정 형식이 올바르지 않습니다.'))
        if not isinstance(self.color, str) or not re.fullmatch(r'#[0-9A-Fa-f]{6}', self.color):
            raise ProfileStoreError('Invalid DB profile color.')

    def connection_parameters(self) -> dict:
        """향후 DB 실행 계층에서 사용할 인자. 이 함수 자체는 접속하지 않는다."""
        return dict(host=self.host, port=self.port, dbname=self.database,
                    user=self.user, password=self.password, sslmode=self.sslmode)


@dataclass(frozen=True, slots=True)
class ProfileCatalog:
    profiles: tuple[PostgreSQLProfile, ...] = ()
    selected_id: str | None = None

    @property
    def selected(self) -> PostgreSQLProfile | None:
        return next((p for p in self.profiles if p.id == self.selected_id), None)

    def validate(self) -> None:
        ids, names = set(), set()
        for profile in self.profiles:
            profile.validate()
            if profile.id in ids or profile.name.casefold() in names:
                raise ProfileStoreError(msg('접속 이름 또는 ID가 중복되었습니다.'))
            ids.add(profile.id)
            names.add(profile.name.casefold())
        if self.selected_id is not None and self.selected_id not in ids:
            raise ProfileStoreError(msg('선택한 접속 프로필이 목록에 없습니다.'))


class ProfileStore(SecureProfileStore):
    def __init__(self, path: Path, *, credentials=None, migrate_on_load=True) -> None:
        super().__init__(path, label="DB 접속", error_type=ProfileStoreError,
                         temporary_prefix=".db_connections-", secret_fields=('password',),
                         namespace='DBForge/Profiles/DB', credentials=credentials,
                         migrate_on_load=migrate_on_load)

    def _decode(self, data: dict) -> ProfileCatalog:
        catalog = ProfileCatalog(tuple(PostgreSQLProfile(**p) for p in self._restore_profiles(data)), data.get("selected_id"))
        catalog.validate()
        return catalog

    def _encode(self, catalog: ProfileCatalog) -> dict:
        catalog.validate()
        return {"version": 1, "selected_id": catalog.selected_id, "profiles": [asdict(p) for p in catalog.profiles]}
