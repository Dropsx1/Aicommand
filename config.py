from __future__ import annotations

import os
import re
from dataclasses import dataclass

from dotenv import load_dotenv

_WHITESPACE_RE = re.compile(r"\s+")
_SAFE_SUB_RE = re.compile(r"[^A-Za-z0-9_-]+")
_MULTI_UNDERSCORE_RE = re.compile(r"_{2,}")


def sanitize_sub_id(
    raw: str | None,
    default: str = "organic",
    max_len: int = 64,
) -> str:
    """Normalize a tracking Sub ID to [A-Za-z0-9_-], up to max_len chars."""
    if not raw:
        return default
    cleaned = _WHITESPACE_RE.sub("_", raw.strip())
    cleaned = _SAFE_SUB_RE.sub("", cleaned)
    cleaned = _MULTI_UNDERSCORE_RE.sub("_", cleaned)
    cleaned = cleaned.strip("_-")[:max_len]
    return cleaned or default


def _parse_int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"Environment variable {name} must be an integer, got {raw!r}") from exc


def _parse_redirect_port(default: int = 8080) -> int:
    """Resolve HTTP port with Railway's dynamic PORT taking precedence over REDIRECT_PORT."""
    for name in ("PORT", "REDIRECT_PORT"):
        raw = os.getenv(name, "").strip()
        if raw:
            try:
                port = int(raw)
            except ValueError as exc:
                raise ValueError(f"Environment variable {name} must be an integer, got {raw!r}") from exc
            if not (1 <= port <= 65535):
                raise ValueError(f"Environment variable {name} must be between 1 and 65535, got {port}")
            return port
    return default


def _parse_float_env(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"Environment variable {name} must be a number, got {raw!r}") from exc


def _parse_bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _parse_admin_ids(raw: str) -> tuple[int, ...]:
    ids: list[int] = []
    for part in raw.split(","):
        token = part.strip()
        if not token:
            continue
        try:
            ids.append(int(token))
        except ValueError as exc:
            raise ValueError(f"ADMIN_IDS contains non-integer value: {token!r}") from exc
    return tuple(dict.fromkeys(ids))


def _validate_http_url(name: str, value: str, allow_empty: bool = False) -> str:
    cleaned = value.strip()
    if not cleaned:
        if allow_empty:
            return ""
        raise ValueError(f"{name} is required and must be an http(s) URL")
    if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
        raise ValueError(f"{name} must start with http:// or https://, got {cleaned!r}")
    return cleaned


@dataclass(frozen=True)
class Config:
    bot_token: str
    admin_ids: tuple[int, ...]
    private_channel_id: int | None
    db_path: str
    smartlink_a_url: str
    smartlink_b_url: str
    split_weight_a: int
    redirect_base_url: str
    redirect_host: str
    redirect_port: int
    enable_redirector: bool
    sub1_param: str
    sub2_param: str
    sub3_param: str
    sub4_param: str
    variant_param: str
    hero_image_url: str
    recovery_delay_min: int
    recovery_check_interval_sec: int
    typing_delay_sec: float
    reveal_delay_sec: float
    log_level: str

    def is_admin(self, user_id: int) -> bool:
        return user_id in self.admin_ids


def load_config(require_bot_token: bool = True) -> Config:
    load_dotenv()

    bot_token = os.getenv("BOT_TOKEN", "").strip()
    if require_bot_token and not bot_token:
        raise ValueError("BOT_TOKEN is required in environment or .env")

    private_channel_raw = os.getenv("PRIVATE_CHANNEL_ID", "").strip()
    private_channel_id = int(private_channel_raw) if private_channel_raw else None

    split_weight_a = _parse_int_env("SPLIT_WEIGHT_A", 50)
    if not (0 <= split_weight_a <= 100):
        raise ValueError(f"SPLIT_WEIGHT_A must be between 0 and 100, got {split_weight_a}")

    smartlink_a_url = _validate_http_url(
        "SMARTLINK_A_URL",
        os.getenv("SMARTLINK_A_URL", ""),
        allow_empty=False,
    )
    smartlink_b_url = _validate_http_url(
        "SMARTLINK_B_URL",
        os.getenv("SMARTLINK_B_URL", ""),
        allow_empty=True,
    )
    redirect_base_url = _validate_http_url(
        "REDIRECT_BASE_URL",
        os.getenv("REDIRECT_BASE_URL", ""),
        allow_empty=True,
    ).rstrip("/")
    hero_image_url = _validate_http_url(
        "HERO_IMAGE_URL",
        os.getenv("HERO_IMAGE_URL", ""),
        allow_empty=True,
    )

    recovery_delay_min = _parse_int_env("RECOVERY_DELAY_MIN", 20)
    if recovery_delay_min < 1:
        raise ValueError("RECOVERY_DELAY_MIN must be >= 1")

    recovery_check_interval_sec = _parse_int_env("RECOVERY_CHECK_INTERVAL_SEC", 60)
    if recovery_check_interval_sec < 5:
        raise ValueError("RECOVERY_CHECK_INTERVAL_SEC must be >= 5")

    return Config(
        bot_token=bot_token,
        admin_ids=_parse_admin_ids(os.getenv("ADMIN_IDS", "")),
        private_channel_id=private_channel_id,
        db_path=os.getenv("DB_PATH", "data/funnel.db").strip() or "data/funnel.db",
        smartlink_a_url=smartlink_a_url,
        smartlink_b_url=smartlink_b_url,
        split_weight_a=split_weight_a,
        redirect_base_url=redirect_base_url,
        redirect_host=os.getenv("REDIRECT_HOST", "0.0.0.0").strip() or "0.0.0.0",
        redirect_port=_parse_redirect_port(8080),
        enable_redirector=_parse_bool_env("ENABLE_REDIRECTOR", True),
        sub1_param=os.getenv("SUB1_PARAM", "sub1").strip() or "sub1",
        sub2_param=os.getenv("SUB2_PARAM", "sub2").strip() or "sub2",
        sub3_param=os.getenv("SUB3_PARAM", "sub3").strip() or "sub3",
        sub4_param=os.getenv("SUB4_PARAM", "sub4").strip() or "sub4",
        variant_param=os.getenv("VARIANT_PARAM", "sub5").strip(),
        hero_image_url=hero_image_url,
        recovery_delay_min=recovery_delay_min,
        recovery_check_interval_sec=recovery_check_interval_sec,
        typing_delay_sec=_parse_float_env("TYPING_DELAY_SEC", 1.5),
        reveal_delay_sec=_parse_float_env("REVEAL_DELAY_SEC", 1.2),
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
    )
