from decimal import Decimal
import html
import logging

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

    def send_message(self, text: str) -> bool:
        payload = {
            "chat_id": self._chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        try:
            response = requests.post(self._endpoint, json=payload, timeout=10)
            if not response.ok:
                logger.error(
                    "Telegram API returned %s: %s",
                    response.status_code,
                    response.text,
                )
                return False
            return True
        except requests.RequestException as exc:
            logger.error("Failed to send Telegram alert: %s", exc)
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
