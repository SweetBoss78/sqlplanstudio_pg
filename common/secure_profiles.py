"""Profile JSON containing references only; Windows holds the actual secrets."""

import hashlib
import json
from pathlib import Path
import re
from uuid import uuid4

from .credentials import CredentialError, CredentialStore
from .i18n import tr, msg
from .json_profiles import JsonProfileStore


_REFERENCE = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')


class SecureProfileStore(JsonProfileStore):
    def __init__(self, path: Path, *, secret_fields, namespace, credentials=None,
                 migrate_on_load=True, **kwargs):
        super().__init__(path, **kwargs)
        location = hashlib.sha256(str(path.resolve()).casefold().encode('utf-8')).hexdigest()[:24]
        self.credentials = credentials if credentials is not None else CredentialStore(f'{namespace}/{location}')
        self.secret_fields = tuple(secret_fields)
        self.migrate_on_load = migrate_on_load
        self.warnings = []
        self._references = {}
        self._pending_cleanup = set()

    @staticmethod
    def _reference(value):
        if not isinstance(value, str) or not _REFERENCE.fullmatch(value):
            raise ValueError('Invalid credential reference')
        return value

    def _restore_profiles(self, data):
        """Hydrate runtime objects, without placing secrets in the JSON model."""
        pending = data.get('pending_credential_cleanup', [])
        if not isinstance(pending, list):
            raise ValueError('Invalid credential cleanup list')
        self._pending_cleanup = {self._reference(value) for value in pending}
        restored, references = [], {}
        for saved in data[self._collection_key]:
            row = dict(saved)
            if not isinstance(row.get('id'), str) or not row['id']:
                raise ValueError('Invalid profile ID')
            refs = row.pop('credential_refs', {})
            if not isinstance(refs, dict) or set(refs) - set(self.secret_fields):
                raise ValueError('Invalid credential references')
            refs = {field: self._reference(ref) for field, ref in refs.items()}
            missing = False
            for field in self.secret_fields:
                if field in row and field in refs:
                    raise ValueError('Ambiguous credential source')
                if field in refs:
                    secret = self.credentials.get(refs[field])
                    missing |= secret is None
                    row[field] = '' if secret is None else secret
                else:
                    row.setdefault(field, '')
            if missing:
                self.warnings.append(tr('security.missing_credentials',
                    fallback='{name}: 저장된 인증정보가 없습니다. 프로필을 수정하여 다시 입력하세요.',
                    name=str(row.get('name', ''))))
            references[row['id']] = refs
            restored.append(row)
        active = {ref for refs in references.values() for ref in refs.values()}
        if active & self._pending_cleanup:
            raise ValueError('Active credentials cannot be pending deletion')
        # Never allow a reference to be owned by two profiles or fields.
        if sum(len(refs) for refs in references.values()) != len(active):
            raise ValueError('Duplicate credential reference')
        self._references = references
        return restored

    def _needs_migration(self, data):
        return any(set(row) & set(self.secret_fields) for row in data[self._collection_key])

    def load(self):
        self.warnings = []
        catalog = super().load()
        if self.migrate_on_load and self._revision is not None:
            if self._needs_migration(json.loads(self._revision)):
                self.save(catalog)
            else:
                self._cleanup_pending()
        return catalog

    def save(self, catalog):
        document = self._encode(catalog)
        if not self._loaded or self._read() != self._revision:
            raise self._error_type(msg('{p0} 목록이 외부에서 변경되었습니다. 다시 열어 주세요.', p0=msg(self._label)))
        staged, references, protected = [], {}, []
        try:
            for saved in document[self._collection_key]:
                row, refs = dict(saved), {}
                for field in self.secret_fields:
                    secret = row.pop(field, '')
                    if not isinstance(secret, str):
                        raise CredentialError(msg('인증정보 형식이 올바르지 않습니다.'))
                    if not secret:
                        continue
                    previous = self._references.get(row['id'], {}).get(field)
                    if previous and self.credentials.get(previous) == secret:
                        refs[field] = previous
                        continue
                    reference = str(uuid4())
                    staged.append(reference)
                    self.credentials.set(reference, secret)
                    if self.credentials.get(reference) != secret:
                        raise CredentialError(msg('인증정보 저장 확인에 실패했습니다. 기존 설정을 유지합니다.'))
                    refs[field] = reference
                row['credential_refs'] = refs
                references[row['id']] = refs
                protected.append(row)
            old = {ref for refs in self._references.values() for ref in refs.values()}
            active = {ref for refs in references.values() for ref in refs.values()}
            pending = (self._pending_cleanup | old) - active
            document[self._collection_key] = protected
            if pending:
                document['pending_credential_cleanup'] = sorted(pending)
            self._save_payload(document)
        except (OSError, ValueError):
            # Only newly allocated references are touched on failure; the old
            # file and its credentials remain valid even after concurrent edits.
            for reference in staged:
                try:
                    self.credentials.delete(reference)
                except CredentialError:
                    pass
            raise self._error_type(msg('인증정보 또는 설정을 저장하지 못했습니다. 기존 설정을 유지합니다.')) from None
        self._references, self._pending_cleanup = references, pending
        self._cleanup_pending()

    def _cleanup_pending(self):
        if not self._pending_cleanup:
            return
        remaining = set()
        for reference in self._pending_cleanup:
            try:
                self.credentials.delete(reference)
            except CredentialError:
                remaining.add(reference)
        if remaining:
            self.warnings.append(tr('security.cleanup_pending',
                fallback='이전 인증정보 일부를 정리하지 못했습니다. 다음에 다시 시도합니다.'))
        if remaining != self._pending_cleanup:
            document = json.loads(self._revision)
            if remaining:
                document['pending_credential_cleanup'] = sorted(remaining)
            else:
                document.pop('pending_credential_cleanup', None)
            try:
                self._save_payload(document)
                self._pending_cleanup = remaining
            except ValueError:
                # The committed file still lists the old references, so a
                # future load can retry cleanup without losing live secrets.
                self.warnings.append(tr('security.cleanup_pending',
                    fallback='이전 인증정보 일부를 정리하지 못했습니다. 다음에 다시 시도합니다.'))
