"""The sole source of deployment settings for backend processes."""
import os
import re
import tomllib
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, PositiveInt, SecretStr, ValidationError, field_validator

TEMPLATE = Path(__file__).resolve().parents[1] / "files/config/settings.example.toml"


class SettingsError(Exception):
    pass


def settings_path() -> Path:
    override = os.environ.get("PREPBIT_SETTINGS_FILE")
    if override:
        path = Path(override)
        if not path.is_absolute():
            raise SettingsError("PREPBIT_SETTINGS_FILE must be an absolute path")
        return path
    return Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share")) / "Prepbit/config/settings.toml"


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


def nonempty(value: str) -> str:
    if not value.strip():
        raise ValueError("required")
    return value


def secret(value: SecretStr) -> SecretStr:
    nonempty(value.get_secret_value())
    return value


def absolute_path(value: Path) -> Path:
    if not value.is_absolute():
        raise ValueError("absolute path required")
    return value


Name = Annotated[str, AfterValidator(nonempty)]
Key = Annotated[SecretStr, AfterValidator(secret)]
AbsolutePath = Annotated[Path, AfterValidator(absolute_path)]


def origin(value: str, *, local: bool = False) -> str:
    url = urlsplit(value)
    if not url.hostname or url.username is not None or url.password is not None or url.path not in ("", "/") or url.query or url.fragment:
        raise ValueError("invalid origin")
    if local:
        if url.hostname not in ("localhost", "127.0.0.1", "::1") or url.scheme != "http" or not url.port:
            raise ValueError("loopback origin and explicit port required")
    elif url.scheme != "https":
        raise ValueError("HTTPS required")
    _ = url.port
    return value.rstrip("/")


class Server(Section):
    listen_origin: str
    dev_ui_origin: str

    @field_validator("listen_origin", "dev_ui_origin")
    @classmethod
    def loopback(cls, value: str) -> str:
        return origin(value, local=True)


class Storage(Section):
    sqlite_path: AbsolutePath
    assets_dir: AbsolutePath
    history_days: PositiveInt
    retry_input_hours: PositiveInt


class Sarvam(Section):
    account_ref: Name
    api_key: Key
    base_url: Annotated[str, AfterValidator(origin)]
    chat_model: Name
    speech_model: Name
    speech_language: Annotated[str, Field(pattern=r"^en-[A-Z]{2}$")]
    document_ocr_enabled: bool


class Voice(Section):
    label: Name
    locale: Annotated[str, Field(pattern=r"^en-[A-Z]{2}$")]
    voice_id: Name


class Azure(Section):
    account_ref: Name
    key: Key
    region: Annotated[str, Field(pattern=r"^[a-z0-9-]+$")]
    endpoint_template: str
    default_voice: Name
    audio_format: Literal["riff-24khz-16bit-mono-pcm"]
    voices: dict[str, Voice]

    @field_validator("region", mode="before")
    @classmethod
    def region_identifier(cls, value):
        # Azure also displays region names such as "Central India" in the portal.
        return value.lower().replace(" ", "") if isinstance(value, str) else value

    @property
    def endpoint(self) -> str:
        return self.endpoint_template.replace("{region}", self.region).rstrip("/")


class Limits(Section):
    worker_concurrency: PositiveInt
    provider_timeout_seconds: PositiveInt
    max_job_attempts: PositiveInt
    max_take_seconds: PositiveInt
    chat_input_token_budget: PositiveInt
    chat_output_token_budget: PositiveInt


class Settings(Section):
    local_only: bool = Field(exclude=True)
    server: Server
    storage: Storage
    sarvam: Sarvam
    azure_speech: Azure
    limits: Limits


def load_settings(*, local_only=False) -> Settings:
    try:
        with settings_path().open("rb") as stream:
            values = tomllib.load(stream)
        # Operator-selected local mode never needs provider secrets. Its network
        # gate is enforced by the shared request method for every adapter.
        if local_only:
            replacements = {"sarvam": {"api_key": "offline", "account_ref": "offline"},
                            "azure_speech": {"key": "offline", "account_ref": "offline", "region": "offline"}}
            for section, fields in replacements.items():
                if isinstance(values.get(section), dict):
                    values[section].update(fields)
        settings = Settings.model_validate({**values, "local_only": local_only})
    except ValidationError as exc:
        fields = sorted({".".join(map(str, error["loc"])) for error in exc.errors(include_input=False)})
        raise SettingsError("Invalid settings: " + ", ".join(fields)) from None
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        raise SettingsError("Private settings file missing, unreadable or invalid TOML") from None
    az = settings.azure_speech
    if az.default_voice not in az.voices or any(not re.fullmatch(r"[a-z0-9_-]+", alias) for alias in az.voices):
        raise SettingsError("Invalid settings: azure_speech.voices or azure_speech.default_voice")
    try:
        if "{region}" not in az.endpoint_template:
            raise ValueError
        origin(az.endpoint)
    except ValueError:
        raise SettingsError("Invalid settings: azure_speech.endpoint_template") from None
    if urlsplit(settings.server.listen_origin).port == urlsplit(settings.server.dev_ui_origin).port:
        raise SettingsError("Conflicting settings: server.listen_origin, server.dev_ui_origin")
    return settings
