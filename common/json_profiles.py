"""프로필 목록의 JSON 읽기, 외부 변경 확인 및 원자적 저장."""

import json
from .i18n import msg
import os
from pathlib import Path
import tempfile
from typing import Generic, TypeVar
from .credentials import CredentialError


CatalogT = TypeVar("CatalogT")


class JsonProfileStore(Generic[CatalogT]):
    def __init__(self, path: Path, *, label: str, error_type: type[ValueError], temporary_prefix: str, collection_key: str = "profiles") -> None:
        self.path = path
        self._label = label
        self._error_type = error_type
        self._temporary_prefix = temporary_prefix
        self._revision: bytes | None = None
        self._loaded = False
        self._collection_key = collection_key

    def _decode(self, data: dict) -> CatalogT:
        raise NotImplementedError

    def _encode(self, catalog: CatalogT) -> dict:
        raise NotImplementedError

    def _read(self) -> bytes | None:
        try:
            return self.path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError:
            raise self._error_type(msg('{p0} 목록 파일을 읽을 수 없습니다.', p0=msg(self._label))) from None

    def load(self) -> CatalogT:
        raw = self._read()
        try:
            data = json.loads(raw) if raw is not None else {"version": 1, self._collection_key: [], "selected_id": None}
            if (
                not isinstance(data, dict) or type(data.get("version")) is not int
                or data["version"] != 1 or not isinstance(data.get(self._collection_key), list)
            ):
                raise ValueError
            if data.get("selected_id") is not None and not isinstance(data["selected_id"], str):
                raise ValueError
            catalog = self._decode(data)
        except CredentialError as error:
            raise self._error_type(str(error)) from None
        except (ValueError, TypeError, UnicodeError, RecursionError):
            raise self._error_type(msg('{p0} 목록의 형식이 잘못되었습니다. 원본 JSON 파일을 확인하세요.', p0=msg(self._label))) from None
        self._revision, self._loaded = raw, True
        return catalog

    def save(self, catalog: CatalogT) -> None:
        payload = self._encode(catalog)
        self._save_payload(payload)

    def _save_payload(self, payload: dict) -> None:
        """Persist an already encoded document with the normal revision checks."""
        if not self._loaded or self._read() != self._revision:
            raise self._error_type(msg('{p0} 목록이 외부에서 변경되었습니다. 창을 닫고 다시 열어 주세요.', p0=msg(self._label)))
        data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.path.parent, prefix=self._temporary_prefix, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        except OSError:
            raise self._error_type(msg('{p0} 목록을 저장할 수 없습니다. 파일 쓰기 권한을 확인하세요.', p0=msg(self._label))) from None
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
        self._revision = data
