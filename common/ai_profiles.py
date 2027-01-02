"""API/CLI AI profiles and editable Fast/Deep model IDs; no network requests."""

from dataclasses import asdict, dataclass, field
from pathlib import Path

from .secure_profiles import SecureProfileStore


AI_PROVIDERS = ("GPT", "DEEPSEEK", "CLAUDE", "GEMINI")
SUPPORTED_PROVIDERS = ('GPT', 'DEEPSEEK', 'CLAUDE', 'GEMINI')
from .ai_model_catalog import (
    FAST_MODELS, DEEP_MODELS, CHOICE_MODELS, DEEPSEEK_MODELS,
    CLAUDE_FAST_MODELS, CLAUDE_DEEP_MODELS, GEMINI_FAST_MODELS, GEMINI_DEEP_MODELS,
    models_for_provider, CLI_NAMES,
)
from .i18n import tr, msg


class AIProfileStoreError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class AIProfile:
    id: str
    name: str
    fast_model: str
    deep_model: str
    fast_api_key: str = field(repr=False)
    deep_api_key: str = field(repr=False)
    fast_provider: str = "GPT"
    deep_provider: str = "GPT"
    choice_provider: str = "JEV"
    choice_model: str = "jev-1.13.0"
    choice_api_key: str = field(default="", repr=False)
    execution_mode: str = 'api'
    cli_tool: str = 'codex'
    cli_executable: str = ''
    cli_fast_model: str = ''
    cli_deep_model: str = ''
    cli_api_key: str = field(default='', repr=False)  # OpenRouter

    def validate(self, *, allow_missing_secrets=False) -> None:
        if self.execution_mode not in ('api', 'cli') or self.cli_tool not in CLI_NAMES:
            raise AIProfileStoreError(tr('ai.settings.invalid_execution', fallback='Select API or CLI and a supported CLI tool.'))
        if not isinstance(self.cli_executable, str) or any(ord(c) < 32 for c in self.cli_executable):
            raise AIProfileStoreError(tr('ai.settings.invalid_path', fallback='Enter a valid executable path.'))
        if (not isinstance(self.cli_api_key, str) or any(c.isspace() or ord(c) < 32 for c in self.cli_api_key)
                or (not self.cli_api_key and not allow_missing_secrets
                    and self.execution_mode == 'cli' and self.cli_tool == 'openrouter')):
            raise AIProfileStoreError(tr('ai.settings.invalid_openrouter_key'))
        for name in ("id", "name"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
                raise AIProfileStoreError(msg('AI API명을 올바르게 입력하세요.'))
        if self.fast_provider not in SUPPORTED_PROVIDERS or self.deep_provider not in SUPPORTED_PROVIDERS:
            raise AIProfileStoreError(msg('지원하는 AI Provider는 GPT, DeepSeek, Claude, Gemini입니다.'))
        for mode in ('fast', 'deep'):
            key = getattr(self, f'{mode}_api_key')
            if not isinstance(key, str) or (not key and not allow_missing_secrets and self.execution_mode == 'api') or any(c.isspace() or ord(c) < 32 for c in key):
                raise AIProfileStoreError(msg('{p0} API Key를 올바르게 입력하세요.', p0=mode.title()))
        for mode in ('fast', 'deep'):
            for field_name, required in ((mode + '_model', True),
                                         ('cli_' + mode + '_model', self.execution_mode == 'cli')):
                value = getattr(self, field_name)
                if (not isinstance(value, str) or (required and not value) or len(value) > 256
                        or any(c.isspace() or ord(c) < 32 for c in value)):
                    raise AIProfileStoreError(tr('ai.settings.invalid_model', fallback='Enter a {mode} model ID without whitespace (up to 256 characters).', mode=mode.title()))
        if self.choice_provider != "JEV":
            raise AIProfileStoreError(msg('Choice Provider는 Jev를 선택하세요.'))
        if self.choice_model not in tuple(model_id for _name, model_id in CHOICE_MODELS):
            raise AIProfileStoreError(msg('Choice 모델은 Jev 목록에서 선택하세요.'))
        if not isinstance(self.choice_api_key, str) or any(
            c.isspace() or ord(c) < 32 for c in self.choice_api_key
        ):
            raise AIProfileStoreError(msg('Choice API Key를 올바르게 입력하세요.'))


@dataclass(frozen=True, slots=True)
class AIProfileCatalog:
    profiles: tuple[AIProfile, ...] = ()
    selected_id: str | None = None

    @property
    def selected(self) -> AIProfile | None:
        return next((profile for profile in self.profiles if profile.id == self.selected_id), None)

    def validate(self, *, allow_missing_secrets=False) -> None:
        ids, names = set(), set()
        for profile in self.profiles:
            profile.validate(allow_missing_secrets=allow_missing_secrets)
            if profile.id in ids or profile.name.casefold() in names:
                raise AIProfileStoreError(msg('AI API명 또는 ID가 중복되었습니다.'))
            ids.add(profile.id)
            names.add(profile.name.casefold())
        if self.selected_id is not None and self.selected_id not in ids:
            raise AIProfileStoreError(msg('선택한 AI 프로필이 목록에 없습니다.'))


class AIProfileStore(SecureProfileStore):
    def __init__(self, path: Path, *, credentials=None, migrate_on_load=True) -> None:
        super().__init__(path, label="AI API", error_type=AIProfileStoreError,
                         temporary_prefix=".ai_profiles-",
                         secret_fields=('fast_api_key', 'deep_api_key', 'choice_api_key', 'cli_api_key'),
                         namespace='DBForge/Profiles/AI', credentials=credentials,
                         migrate_on_load=migrate_on_load)

    def _decode(self, data: dict) -> AIProfileCatalog:
        profiles = []
        for saved in data["profiles"]:
            values = dict(saved)
            legacy_provider = values.pop("provider", "GPT")
            legacy_key = values.pop('api_key', '')
            refs = values.get('credential_refs', {})
            for mode in ('fast', 'deep'):
                if not isinstance(refs, dict) or f'{mode}_api_key' not in refs:
                    values.setdefault(f'{mode}_api_key', legacy_key)
            values.setdefault("fast_provider", legacy_provider)
            values.setdefault("deep_provider", legacy_provider)
            profiles.append(values)
        restored = self._restore_profiles({**data, 'profiles': profiles})
        catalog = AIProfileCatalog(tuple(AIProfile(**p) for p in restored), data.get("selected_id"))
        # A copied settings file must remain editable when OS credentials are
        # missing. Each AI operation validates the key for its own mode.
        catalog.validate(allow_missing_secrets=True)
        return catalog

    def _needs_migration(self, data):
        return super()._needs_migration(data) or any(
            'provider' in item or 'api_key' in item or any(key not in item for key in (
                'fast_provider', 'deep_provider', 'choice_provider', 'choice_model'))
            for item in data['profiles'])

    def _encode(self, catalog: AIProfileCatalog) -> dict:
        catalog.validate(allow_missing_secrets=True)
        return {"version": 1, "selected_id": catalog.selected_id, "profiles": [asdict(p) for p in catalog.profiles]}
