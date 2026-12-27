"""Windows Credential Manager adapter. No plaintext fallback."""

import ctypes
from .i18n import msg
from ctypes import wintypes
import sys


class CredentialError(ValueError):
    pass


class _Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR),
    ]


class CredentialStore:
    def __init__(self, namespace: str = "DBForge/ActivityMonitor/DB"):
        self.namespace = namespace

    def _target(self, reference):
        if not isinstance(reference, str) or not reference or any(c not in "0123456789abcdef-" for c in reference):
            raise CredentialError(msg('자격증명 참조 형식이 올바르지 않습니다.'))
        return f"{self.namespace}/{reference}"

    @staticmethod
    def _api():
        if sys.platform != "win32":
            raise CredentialError(msg('이 환경의 OS 보안 저장소를 지원하지 않습니다. 평문으로 저장하지 않습니다.'))
        try:
            api = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
            api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(_Credential))]
            api.CredReadW.restype = wintypes.BOOL
            api.CredWriteW.argtypes = [ctypes.POINTER(_Credential), wintypes.DWORD]
            api.CredWriteW.restype = wintypes.BOOL
            api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
            api.CredDeleteW.restype = wintypes.BOOL
            api.CredFree.argtypes = [ctypes.c_void_p]
            api.CredFree.restype = None
            return api
        except (OSError, AttributeError):
            raise CredentialError(msg('OS 보안 저장소를 사용할 수 없습니다. 로그인 환경을 확인하고 다시 입력하세요.')) from None

    def get(self, reference: str) -> str | None:
        api, target = self._api(), self._target(reference)
        pointer = ctypes.POINTER(_Credential)()
        if not api.CredReadW(target, 1, 0, ctypes.byref(pointer)):
            if ctypes.get_last_error() == 1168:
                return None
            raise CredentialError(msg('OS 보안 저장소에서 인증정보를 읽을 수 없습니다. 다시 입력하세요.'))
        try:
            value = pointer.contents
            return ctypes.string_at(value.CredentialBlob, value.CredentialBlobSize).decode("utf-16-le")
        except UnicodeError:
            raise CredentialError(msg('저장된 인증정보를 읽을 수 없습니다. 비밀번호를 다시 입력하세요.')) from None
        finally:
            api.CredFree(pointer)

    def set(self, reference: str, secret: str):
        if not isinstance(secret, str):
            raise CredentialError(msg('인증정보 형식이 올바르지 않습니다.'))
        raw = secret.encode("utf-16-le")
        if len(raw) > 2560:
            raise CredentialError(msg('인증정보가 OS 보안 저장소 허용 길이를 초과합니다.'))
        api = self._api()
        buffer = (ctypes.c_ubyte * max(1, len(raw)))()
        if raw:
            ctypes.memmove(buffer, raw, len(raw))
        value = _Credential()
        value.Type, value.TargetName = 1, self._target(reference)
        value.CredentialBlobSize, value.CredentialBlob = len(raw), buffer
        value.Persist, value.UserName = 2, "DBForge"
        try:
            if not api.CredWriteW(ctypes.byref(value), 0):
                raise CredentialError(msg('OS 보안 저장소에 인증정보를 저장할 수 없습니다. 평문으로 저장하지 않습니다.'))
        finally:
            ctypes.memset(buffer, 0, len(buffer))

    def delete(self, reference: str):
        api = self._api()
        if not api.CredDeleteW(self._target(reference), 1, 0) and ctypes.get_last_error() != 1168:
            raise CredentialError(msg('OS 보안 저장소의 인증정보를 정리하지 못했습니다.'))
