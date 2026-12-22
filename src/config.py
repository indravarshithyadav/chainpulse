from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from web3 import Web3


@dataclass(frozen=True)
class WalletConfig:
    label: str
    address: str  # EIP-55 checksum address
    min_usd: Decimal
    enabled: bool = True


@dataclass(frozen=True)
class Settings:
    rpc_url: str
    telegram_bot_token: str
    telegram_chat_id: str
    wallets: tuple[WalletConfig, ...]
    poll_interval_seconds: int
    log_batch_blocks: int
    enable_erc20_tracking: bool
    price_cache_ttl_seconds: int
    explorer_base_url: str


def _require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(f"Missing required environment variable: {name}")
    lower = value.lower()
    if "your_api_key" in lower or "your_bot_token" in lower:
        raise ValueError(f"Replace placeholder value for {name} in .env")
    return value


def _parse_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    lowered = raw.strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be true/false, got: {raw}")


def _parse_int(name: str, default: int, min_val: int, max_val: int | None = None) -> int:
    raw = os.getenv(name, str(default)).strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got: {raw}") from exc
    if value < min_val:
        raise ValueError(f"{name} must be >= {min_val}, got: {value}")
    if max_val is not None and value > max_val:
        raise ValueError(f"{name} must be <= {max_val}, got: {value}")
    return value


def load_wallets(path_str: str) -> tuple[WalletConfig, ...]:
    path = Path(path_str)
    if not path.is_file():
        raise ValueError(
            f"Wallets file not found: {path}. Copy wallets.example.json to {path} first."
        )

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path}: {exc}") from exc

    if not isinstance(data, list) or not data:
        raise ValueError(f"{path} must contain a non-empty JSON array of wallets.")

    wallets: list[WalletConfig] = []
    seen: set[str] = set()

    for idx, entry in enumerate(data):
        if not isinstance(entry, dict):
            raise ValueError(f"Wallet entry #{idx + 1} in {path} must be an object.")

        label = str(entry.get("label", "")).strip()
        if not label:
            raise ValueError(f"Wallet entry #{idx + 1} in {path} is missing 'label'.")

        raw_addr = str(entry.get("address", "")).strip()
        if not Web3.is_address(raw_addr):
            raise ValueError(f"Invalid EVM address for '{label}': {raw_addr}")
        checksum_addr = Web3.to_checksum_address(raw_addr)
        if checksum_addr.lower() in seen:
            raise ValueError(f"Duplicate wallet address in {path}: {checksum_addr}")
        seen.add(checksum_addr.lower())

        raw_min_usd = entry.get("min_usd", 0)
        if isinstance(raw_min_usd, bool):
            raise ValueError(f"min_usd for '{label}' must be a number, not boolean.")
        try:
            min_usd = Decimal(str(raw_min_usd))
        except InvalidOperation as exc:
            raise ValueError(f"Invalid min_usd for '{label}': {raw_min_usd}") from exc
        if not min_usd.is_finite() or min_usd < 0:
            raise ValueError(f"min_usd for '{label}' must be finite and >= 0.")

        enabled = entry.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ValueError(f"enabled for '{label}' must be true or false.")

        wallets.append(
            WalletConfig(
                label=label,
                address=checksum_addr,
                min_usd=min_usd,
                enabled=enabled,
            )
        )

    active = tuple(w for w in wallets if w.enabled)
    if not active:
        raise ValueError(f"{path} has no enabled wallets.")
    return active


def load_settings() -> Settings:
    load_dotenv()

    rpc_url = _require_env("RPC_URL")
    telegram_bot_token = _require_env("TELEGRAM_BOT_TOKEN")
    telegram_chat_id = _require_env("TELEGRAM_CHAT_ID")
    wallets_file = os.getenv("WALLETS_FILE", "wallets.json").strip() or "wallets.json"
    explorer_base_url = (
        os.getenv("EXPLORER_BASE_URL", "https://etherscan.io").strip().rstrip("/")
    )

    return Settings(
        rpc_url=rpc_url,
        telegram_bot_token=telegram_bot_token,
        telegram_chat_id=telegram_chat_id,
        wallets=load_wallets(wallets_file),
        poll_interval_seconds=_parse_int("POLL_INTERVAL_SECONDS", 12, min_val=1),
        log_batch_blocks=_parse_int("LOG_BATCH_BLOCKS", 3, min_val=1, max_val=10),
        enable_erc20_tracking=_parse_bool("ENABLE_ERC20_TRACKING", True),
        price_cache_ttl_seconds=_parse_int("PRICE_CACHE_TTL_SECONDS", 60, min_val=10),
        explorer_base_url=explorer_base_url,
    )
