from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_STORAGE_PATH = BASE_DIR / "persist" / "storage.json"
ENV_FILES = (
    BASE_DIR / ".env",
    BASE_DIR / "bot.env",  # legacy fallback for older local setups
)

for env_file in ENV_FILES:
    if env_file.exists():
        load_dotenv(env_file, override=False)


def _as_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _as_int(value: str | None, default: int) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _as_ids(value: str | None) -> tuple[int, ...]:
    if not value:
        return ()
    result: list[int] = []
    for raw_item in value.split(","):
        item = raw_item.strip()
        if not item:
            continue
        try:
            result.append(int(item))
        except ValueError:
            continue
    return tuple(result)


def _collect_values(*env_names: str) -> tuple[str, ...]:
    values: list[str] = []
    for env_name in env_names:
        for raw_item in (os.getenv(env_name, "") or "").split(","):
            item = raw_item.strip()
            if item and item not in values:
                values.append(item)
    return tuple(values)


@dataclass(slots=True, frozen=True)
class Settings:
    bot_token: str
    bot_name: str
    crm_chat_id: int
    ideas_channel_url: str
    wait_seconds: int
    bot_enabled_by_default: bool
    assistant_online_by_default: bool
    free_generation_enabled_by_default: bool
    payments_enabled_by_default: bool
    admin_user_ids: tuple[int, ...]
    gemini_api_keys: tuple[str, ...]
    gemini_models: tuple[str, ...]
    gemini_timeout_sec: int
    gemini_image_size: str
    gemini_aspect_ratio: str
    order_close_minutes: int
    order_purge_minutes: int
    housekeeping_interval_sec: int
    card_payment_enabled_by_default: bool
    stars_enabled_by_default: bool
    card_payment_number: str
    card_payment_recipient: str
    telegram_stars_provider_token: str | None
    storage_path: Path


def _as_path(value: str | None, default: Path) -> Path:
    if not value:
        return default
    path = Path(value)
    return path if path.is_absolute() else (BASE_DIR / path).resolve()


settings = Settings(
    bot_token=os.getenv("BOT_TOKEN", "").strip(),
    bot_name=os.getenv("BOT_NAME", "Neiro").strip() or "Neiro",
    crm_chat_id=_as_int(os.getenv("CRM_CHAT_ID"), -5192295862),
    ideas_channel_url=os.getenv("IDEAS_CHANNEL_URL", "https://t.me/neiro_whodg").strip(),
    wait_seconds=_as_int(os.getenv("WAIT_SECONDS"), 75),
    bot_enabled_by_default=_as_bool(os.getenv("BOT_ENABLED_BY_DEFAULT"), True),
    assistant_online_by_default=_as_bool(os.getenv("ASSISTANT_ONLINE_BY_DEFAULT"), True),
    free_generation_enabled_by_default=_as_bool(os.getenv("FREE_GENERATION_ENABLED_BY_DEFAULT"), True),
    payments_enabled_by_default=_as_bool(os.getenv("PAYMENTS_ENABLED_BY_DEFAULT"), False),
    admin_user_ids=_as_ids(os.getenv("ADMIN_USER_IDS")),
    gemini_api_keys=_collect_values("GEMINI_API_KEYS", "GEMINI_API_KEY"),
    gemini_models=_collect_values(
        "GEMINI_MODELS",
    )
    or (
        "gemini-3.1-flash-image-preview",
        "gemini-3-pro-image-preview",
        "gemini-2.5-flash-image",
    ),
    gemini_timeout_sec=_as_int(os.getenv("GEMINI_TIMEOUT_SEC"), 180),
    gemini_image_size=os.getenv("GEMINI_IMAGE_SIZE", "2K").strip() or "2K",
    gemini_aspect_ratio=os.getenv("GEMINI_ASPECT_RATIO", "3:4").strip() or "3:4",
    order_close_minutes=_as_int(os.getenv("ORDER_CLOSE_MINUTES"), 15),
    order_purge_minutes=_as_int(os.getenv("ORDER_PURGE_MINUTES"), 0),
    housekeeping_interval_sec=_as_int(os.getenv("HOUSEKEEPING_INTERVAL_SEC"), 60),
    card_payment_enabled_by_default=_as_bool(os.getenv("CARD_PAYMENT_ENABLED_BY_DEFAULT"), True),
    stars_enabled_by_default=_as_bool(os.getenv("TELEGRAM_STARS_ENABLED_BY_DEFAULT"), False),
    card_payment_number=os.getenv("CARD_PAYMENT_NUMBER", "").strip(),
    card_payment_recipient=os.getenv("CARD_PAYMENT_RECIPIENT", "").strip(),
    telegram_stars_provider_token=os.getenv("TELEGRAM_STARS_PROVIDER_TOKEN") or None,
    storage_path=_as_path(os.getenv("STORAGE_PATH"), DEFAULT_STORAGE_PATH),
)
