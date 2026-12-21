from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import os

from dotenv import load_dotenv
from web3 import Web3


@dataclass(frozen=True)
class Settings:
    rpc_url: str
    telegram_bot_token: str
    telegram_chat_id: str
    watch_address: str
    alert_threshold_eth: Decimal
    poll_interval_seconds: int
    explorer_base_url: str


def _require_env(name: str) -> str:
    value = (os.getenv(name) or "").strip()
    if not value:
        raise ValueError(f"Missing required environment variable: {name}")
    return value


def load_settings() -> Settings:
    load_dotenv()

    rpc_url = _require_env("RPC_URL")
    if "YOUR_API_KEY" in rpc_url:
        raise ValueError("RPC_URL still contains the YOUR_API_KEY placeholder.")

    bot_token = _require_env("TELEGRAM_BOT_TOKEN")
    if "YOUR_BOT_TOKEN" in bot_token or bot_token.count(":") != 1:
        raise ValueError("TELEGRAM_BOT_TOKEN looks invalid. Check your .env file.")

    chat_id = _require_env("TELEGRAM_CHAT_ID")

    raw_address = _require_env("WATCH_ADDRESS")
    if not Web3.is_address(raw_address):
        raise ValueError(f"Invalid Ethereum address in WATCH_ADDRESS: {raw_address}")
    watch_address = Web3.to_checksum_address(raw_address)

    raw_threshold = os.getenv("ALERT_THRESHOLD_ETH", "0.01").strip()
    try:
        threshold = Decimal(raw_threshold)
    except InvalidOperation as exc:
        raise ValueError(
            f"ALERT_THRESHOLD_ETH must be a number, got: {raw_threshold}"
        ) from exc
    if threshold < 0:
        raise ValueError("ALERT_THRESHOLD_ETH cannot be negative.")

    raw_interval = os.getenv("POLL_INTERVAL_SECONDS", "12").strip()
    try:
        poll_interval = int(raw_interval)
    except ValueError as exc:
        raise ValueError(
            f"POLL_INTERVAL_SECONDS must be an integer, got: {raw_interval}"
        ) from exc
    if poll_interval < 1:
        raise ValueError("POLL_INTERVAL_SECONDS must be at least 1 second.")

    explorer_base_url = (
        os.getenv("EXPLORER_BASE_URL", "https://etherscan.io")
        .strip()
        .rstrip("/")
    )

    return Settings(
        rpc_url=rpc_url,
        telegram_bot_token=bot_token,
        telegram_chat_id=chat_id,
        watch_address=watch_address,
        alert_threshold_eth=threshold,
        poll_interval_seconds=poll_interval,
        explorer_base_url=explorer_base_url,
    )
