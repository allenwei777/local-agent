"""User-owned OpenAI-compatible chat profiles. Network checks require an explicit action."""

import logging
import re
import sqlite3
from hashlib import sha256
from typing import Annotated, Literal
from urllib.parse import urlsplit

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

from app.provider_probe import ProbeError, Progress, probe
from app.store.chat_providers import ChatProviderRepository, RevisionConflict
from app.store.device_credentials import DeviceCredentialError, DeviceCredentialStore

SILICONFLOW_URL = "https://api.siliconflow.cn/v1"
ModelId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


def normalize_base_url(value: str) -> str:
    # Keep the user's routing prefix. Reject URL components that could carry
    # credentials, change the authority or be interpreted differently by clients.
    if not value or not value.isascii() or any(c in value for c in "\\?#%@"):
        raise ValueError("Invalid base URL")
    if any(ord(c) <= 32 or ord(c) == 127 for c in value):
        raise ValueError("Invalid base URL")
    parts = urlsplit(value)
    if not parts.hostname or parts.netloc.endswith(":") or parts.port == 0:
        raise ValueError("Invalid host or port")
    if parts.scheme != "https" and not (
        parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1", "::1"}
    ):
        raise ValueError("HTTPS required outside loopback")
    if not re.fullmatch(r"[/a-zA-Z0-9._~-]*", parts.path) or any(
        segment in {".", ".."} for segment in parts.path.split("/")
    ):
        raise ValueError("Invalid base path")
    if parts.path.rstrip("/").endswith("/chat/completions"):
        raise ValueError("Expected a base URL")
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL as exc:
        raise ValueError("Invalid URL") from exc
    if url.raw_host.decode("ascii") != parts.hostname:
        raise ValueError("Ambiguous host")
    return str(url).rstrip("/")


class ProviderProfile(BaseModel):
    """Only these fields may be persisted or returned to the settings UI."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    display_name: str = Field(min_length=1, max_length=80)
    preset: Literal["siliconflow", "custom"]
    base_url: str = Field(default="", max_length=1024)
    models: list[ModelId] = Field(max_length=100)
    enabled: bool = False

    @model_validator(mode="after")
    def validate_profile(self):
        if self.preset == "siliconflow" and not self.base_url:
            self.base_url = SILICONFLOW_URL
        self.base_url = normalize_base_url(self.base_url)
        if self.preset == "siliconflow" and self.base_url != SILICONFLOW_URL:
            raise ValueError("Use the custom preset for other endpoints")
        if not self.display_name.isprintable() or any(not m.isprintable() for m in self.models):
            raise ValueError("Invalid name")
        if len(set(self.models)) != len(self.models):
            raise ValueError("Duplicate model ID")
        return self


class CredentialWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    api_key: SecretStr | None = Field(default=None, exclude=True, repr=False)
    remember_key: bool | None = Field(default=None, strict=True)

    @field_validator("api_key")
    @classmethod
    def validate_key(cls, key: SecretStr | None):
        if key is not None and not re.fullmatch(r"[!-~]{1,4096}", key.get_secret_value()):
            raise ValueError("Invalid bearer credential")
        return key


class ProviderWrite(CredentialWrite):
    profile: ProviderProfile


class LaunchCredential(CredentialWrite):
    base_url: str
    api_key: SecretStr = Field(exclude=True, repr=False)


_launch_credentials = TypeAdapter(dict[str, LaunchCredential])
log = logging.getLogger(__name__)


class ChatProviders:
    """One instance per app lifespan. Credentials never enter the profile store."""

    def __init__(
        self,
        repo: ChatProviderRepository,
        launch_config: SecretStr | None = None,
        device_store: DeviceCredentialStore | None = None,
    ):
        self.repo = repo
        self.device_store = device_store
        self._keys: dict[str, SecretStr] = {}
        self._launch_keys: set[str] = set()
        if device_store is not None:
            self._load_device_credentials()
        if launch_config is not None:
            self._load_launch_credentials(launch_config)

    @staticmethod
    def _account(key: str, url: str) -> str:
        return key + "/" + sha256(url.encode("ascii")).hexdigest()

    def _load_device_credentials(self):
        for row in self.repo.list_all():
            if not row["remembered"]:
                continue
            key = row["provider_id"]
            profile = self._view(row).get("profile")
            if not profile:
                continue
            try:
                credential = self.device_store.read(self._account(key, profile["base_url"]))
                if credential and re.fullmatch(r"[!-~]{1,4096}", credential):
                    self._keys[key] = SecretStr(credential)
            except DeviceCredentialError:
                log.warning("Local credential store is unavailable for an online provider")

    def _load_launch_credentials(self, launch_config: SecretStr):
        try:
            entries = _launch_credentials.validate_json(launch_config.get_secret_value())
        except ValidationError:
            log.warning("Invalid LOCAL_AGENT_PROVIDER_CREDENTIALS; online credentials were ignored")
            return

        for row in self.repo.list_all():
            key = row["provider_id"]
            entry = entries.get(key)
            if not entry:
                continue
            profile = self._view(row).get("profile")
            if profile and entry.base_url == profile["base_url"]:
                self._keys[key] = entry.api_key
                self._launch_keys.add(key)

    def _set_credential(self, key: str, secret: SecretStr | None):
        self._launch_keys.discard(key)
        if secret is None:
            self._keys.pop(key, None)
        else:
            self._keys[key] = secret

    def set_credential(self, key: str, revision: int, body: CredentialWrite) -> dict:
        row = self.repo.get(key)
        if row["revision"] != revision:
            raise RevisionConflict
        profile = self._view(row).get("profile")
        if not profile:
            raise ProbeError("请先修复服务配置")
        if "api_key" not in body.model_fields_set and body.remember_key is None:
            raise ProbeError("请填写密钥或选择保存方式")
        secret = body.api_key if "api_key" in body.model_fields_set else self._keys.get(key)
        remembered = self._save_device(
            key,
            profile["base_url"],
            profile["base_url"],
            bool(row["remembered"]),
            secret,
            body.remember_key,
        )
        self.repo.set_remembered(key, remembered)
        self._set_credential(key, secret)
        return self._view(self.repo.get(key))

    def _save_device(
        self,
        key: str,
        old_url: str | None,
        url: str | None,
        was_remembered: bool,
        secret: SecretStr | None,
        preference: bool | None,
    ) -> bool:
        if preference is True and not secret:
            raise ProbeError("请先填写 API Key，再保存到此设备")
        remembered = bool(secret) and (
            preference if preference is not None else was_remembered and old_url == url
        )
        if not remembered and not was_remembered:
            return False
        if self.device_store is None:
            raise ProbeError("此环境无法访问系统凭据库")

        if remembered and url and secret:
            self.device_store.write(self._account(key, url), secret.get_secret_value())
        if was_remembered and old_url and (not remembered or old_url != url):
            try:
                self.device_store.remove(self._account(key, old_url))
            except DeviceCredentialError:
                if remembered and url:
                    self.device_store.remove(self._account(key, url))
                raise
        return remembered

    def close(self):
        self._keys.clear()
        self._launch_keys.clear()

    def _view(self, row: sqlite3.Row) -> dict:
        key = row["provider_id"]
        identity = {"provider_id": key, "revision": row["revision"]}
        try:
            profile = ProviderProfile.model_validate_json(row["profile"])
        except ValidationError:
            return {**identity, "status": "invalid", "has_api_key": False}
        status = "disabled"
        if profile.enabled:
            status = "configured" if key in self._keys else "missing_key"
        return {
            **identity,
            "profile": profile.model_dump(),
            "status": status,
            "has_api_key": key in self._keys,
            "credential_storage": (
                "launch"
                if key in self._launch_keys
                else "device"
                if row["remembered"]
                else "memory"
            ),
            "remember_key": bool(row["remembered"]),
        }

    def catalog(self) -> dict:
        return {
            "default_provider": "ollama",
            "device_key_store": self.device_store.name if self.device_store else None,
            "external_providers": [self._view(row) for row in self.repo.list_all()],
        }

    def create(self, body: ProviderWrite) -> dict:
        key = self.repo.create(body.profile.model_dump_json())
        try:
            remembered = self._save_device(
                key, None, body.profile.base_url, False, body.api_key, body.remember_key
            )
            if remembered:
                self.repo.set_remembered(key, True)
        except (ProbeError, DeviceCredentialError):
            self.repo.delete(key, 1)
            raise
        self._set_credential(key, body.api_key)
        return self._view(self.repo.get(key))

    def replace(self, key: str, revision: int, body: ProviderWrite) -> dict:
        row = self.repo.get(key)
        if row["revision"] != revision:
            raise RevisionConflict
        old_url = self._view(row).get("profile", {}).get("base_url")
        url = body.profile.base_url
        writes_key = "api_key" in body.model_fields_set
        if writes_key or body.remember_key is not None or old_url != url:
            secret = body.api_key if writes_key or old_url != url else self._keys.get(key)
            remembered = self._save_device(
                key, old_url, url, bool(row["remembered"]), secret, body.remember_key
            )
            self.repo.replace(key, revision, body.profile.model_dump_json(), remembered)
            self._set_credential(key, secret)
        else:
            self.repo.replace(key, revision, body.profile.model_dump_json())
        return self._view(self.repo.get(key))

    def delete(self, key: str, revision: int):
        row = self.repo.get(key)
        if row["revision"] != revision:
            raise RevisionConflict
        old_url = self._view(row).get("profile", {}).get("base_url")
        self._save_device(key, old_url, None, bool(row["remembered"]), None, False)
        self.repo.delete(key, revision)
        self._set_credential(key, None)

    def resolve(self, key: str, revision: int, model: str | None) -> tuple[str, SecretStr]:
        view = self._view(self.repo.get(key))
        if revision != view["revision"]:
            raise RevisionConflict
        if view["status"] != "configured":
            raise ProbeError("请先启用服务并保存个人密钥")
        profile = view["profile"]
        if model is not None and model not in profile["models"]:
            raise ProbeError("请先保存要测试的模型")
        return profile["base_url"], self._keys[key]

    async def check(
        self, key: str, revision: int, model: str | None, progress: Progress | None = None
    ):
        base_url, secret = self.resolve(key, revision, model)
        result = await probe(base_url, secret, model, progress=progress)
        if self.repo.get(key)["revision"] != revision:
            raise RevisionConflict
        return result
