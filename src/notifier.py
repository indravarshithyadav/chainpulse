from decimal import Decimal
import html
import logging
import time

import requests

logger = logging.getLogger(__name__)


def _short_addr(address: str) -> str:
    if len(address) <= 12:
        return address
    return f"{address[:6]}...{address[-4:]}"


def _format_eth(amount: Decimal) -> str:
    formatted = f"{amount:.8f}".rstrip("0").rstrip(".")
    return formatted if formatted else "0"


class TelegramNotifier:
    def __init__(self, bot_token: str, chat_id: str, explorer_base_url: str) -> None:
        self._endpoint = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        self._chat_id = chat_id
        self._explorer_base_url = explorer_base_url
        self._last_sent_at = 0.0

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_sent_at
        if elapsed < 1.1:
            time.sleep(1.1 - elapsed)

    def send_message(self, text: str, max_retries: int = 3) -> bool:
        payload = {
            "chat_id": self._chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        for attempt in range(1, max_retries + 1):
            self._throttle()
            try:
                response = requests.post(self._endpoint, json=payload, timeout=10)
                self._last_sent_at = time.monotonic()
                if response.ok:
                    logger.info("Telegram message delivered.")
                    return True

                if response.status_code == 429 and attempt < max_retries:
                    try:
                        retry_after = float(
                            response.json()
                            .get("parameters", {})
                            .get("retry_after", 2)
                        )
                    except (ValueError, TypeError):
                        retry_after = 2.0
                    logger.warning(
                        "Telegram rate limit (429). Waiting %.1fs before retry %d/%d.",
                        retry_after,
                        attempt,
                        max_retries,
                    )
                    time.sleep(retry_after + 0.2)
                    continue

                logger.error(
                    "Telegram API returned %s: %s",
                    response.status_code,
                    response.text,
                )
                return False
            except (requests.RequestException, ValueError) as exc:
                logger.error("Failed to send Telegram alert: %s", exc)
                return False
        return False

    def send_startup_message(self, watch_address: str, threshold_eth: Decimal) -> bool:
        addr_url = f"{self._explorer_base_url}/address/{watch_address}"
        message = (
            "<b>ChainPulse is online</b>\n\n"
            f"<b>Watching:</b> <code>{html.escape(watch_address)}</code>\n"
            f"<b>Threshold:</b> {_format_eth(threshold_eth)} ETH\n"
            f'<a href="{html.escape(addr_url)}">View wallet on explorer</a>'
        )
        return self.send_message(message)

    def send_tx_alert(
        self,
        direction: str,
        amount_eth: Decimal,
        from_address: str,
        to_address: str,
        tx_hash: str,
        block_number: int,
    ) -> bool:
        tx_url = f"{self._explorer_base_url}/tx/{tx_hash}"
        badge = {
            "INCOMING": "INCOMING",
            "OUTGOING": "OUTGOING",
            "SELF": "SELF-TRANSFER",
        }.get(direction, direction)

        message = (
            f"<b>ChainPulse Alert | {html.escape(badge)}</b>\n\n"
            f"<b>Amount:</b> {_format_eth(amount_eth)} ETH\n"
            f"<b>From:</b> <code>{html.escape(_short_addr(from_address))}</code>\n"
            f"<b>To:</b> <code>{html.escape(_short_addr(to_address))}</code>\n"
            f"<b>Block:</b> {block_number}\n"
            f"<b>Tx Hash:</b> <code>{html.escape(tx_hash)}</code>\n\n"
            f'<a href="{html.escape(tx_url)}">Open transaction on explorer</a>'
        )
        return self.send_message(message)
